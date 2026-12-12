"""PATH 包装器: 让 sh / zsh / "脚本里 exec 一个二进制" 也过 Tuan。

bash 侧有 BASH_ENV 钩子; 但 `sh`(dash) 不读 ENV, zsh 只对交互 shell 读 ZDOTDIR。
所以再加一层: 在 PATH 最前面放一组同名包装脚本 (`rm` / `curl` / `git` ...), 它们
先问代理, 拒绝就 exit 126, 允许才 exec 真正的二进制。

这不是"更聪明的识别", 而是把**执行点**收进同一个裁决: 只要命令最终要落到这些
高危二进制之一, 无论外面套的是哪个 shell、写的是相对名还是脚本变量展开, 都会
经过这里。边界(绝对路径 / 静态链接 / 已运行进程内的语言 API)写在文档里。
"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

# 包装哪些名字: 选"一次误用就不可逆"的那批, 不追求全覆盖(全覆盖会拖慢日常)
WRAPPED = (
    "rm", "rmdir", "unlink", "dd", "shred", "wipefs", "fdisk", "sfdisk", "parted",
    "mkfs", "mkfs.ext4", "mkfs.xfs", "chmod", "chown", "chgrp", "mount", "umount",
    "sudo", "su", "doas", "ssh", "scp", "rsync", "curl", "wget", "nc", "ncat",
    "socat", "telnet", "git", "docker", "podman", "kubectl", "helm", "terraform",
    "systemctl", "service", "crontab", "at", "iptables", "nft", "useradd",
    "userdel", "passwd", "chpasswd", "insmod", "modprobe", "shutdown", "reboot",
    "poweroff", "halt", "kill", "pkill", "python", "python3", "node", "perl",
    "ruby", "php", "npm", "pnpm", "yarn", "pip", "pip3",
    # shell 自身也包: `sh -c "a; b"` 的 b 不会被内层包装器救回来, 只有在外层
    # 整条判定才能停住; 不带 -c 的 (跑脚本文件) 直接放行, 不制造误杀。
    "bash", "sh", "dash", "zsh", "ksh",
    # env 能一次清空所有 guard 变量 (env -i bash), 必须在执行点拦住
    "env",
)


def _pythonpath_prefix() -> str:
    """包装器调用 ``python -m tuan_cli.guard.wrap`` 时所需的 PYTHONPATH。

    ``sys.executable`` 可能属于另一个环境 (如系统 Python), 而 ``tuan_cli``
    只在源码树 / 某个 venv 的 site-packages 里。子进程的 cwd 通常是用户的
    工作区 (临时目录), 从那里 `-m tuan_cli` 会 ModuleNotFoundError —— 实测
    委派脚本第一条命令就被判 DENY G-UNREADABLE。这里把包所在目录显式前置。
    """
    return str(Path(__file__).resolve().parent.parent.parent)


def wrapper_text(real: str, python: str) -> str:
    pkg_root = shlex.quote(_pythonpath_prefix())
    return (
        "#!/bin/sh\n"
        "# tuan-guard PATH 包装器 (自动生成)\n"
        f'TUAN_GUARD_REAL={shlex.quote(real)}\n'
        f'TUAN_GUARD_PY={shlex.quote(python)}\n'
        f'TUAN_GUARD_PKG={pkg_root}\n'
        'if [ -z "$TUAN_GUARD_PORT" ] || [ -z "$TUAN_GUARD_TOKEN" ]; then\n'
        '  exec "$TUAN_GUARD_REAL" "$@"\n'   # 没有代理环境 = 不是被委派的子进程, 原样放行
        "fi\n"
        # 保证 python 能在任意 cwd 下 import 到 tuan_cli
        'export PYTHONPATH="$TUAN_GUARD_PKG${PYTHONPATH:+:$PYTHONPATH}"\n'
        'exec "$TUAN_GUARD_PY" -m tuan_cli.guard.wrap "$TUAN_GUARD_REAL" "$@"\n'
    )


def bin_dir() -> Path:
    from .broker import runtime_dir

    return runtime_dir() / "bin"


def install_wrappers() -> Path:
    """生成包装器目录 (幂等)。返回目录绝对路径, 供 guard_env 放进 PATH 最前。"""
    import shutil

    d = bin_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    python = sys.executable or "/usr/bin/env python3"
    seen = set()
    for name in WRAPPED:
        real = shutil.which(name, path=os.pathsep.join(
            p for p in os.environ.get("PATH", "/usr/bin:/bin").split(os.pathsep) if p != str(d)
        ))
        if not real or real in seen:
            continue
        seen.add(real)
        fp = d / name
        text = wrapper_text(os.path.realpath(real), python)
        try:
            if not fp.exists() or fp.read_text(encoding="utf-8") != text:
                fp.write_text(text, encoding="utf-8")
                os.chmod(fp, 0o700)
        except OSError:
            continue
    return d


_SHELLS = ("bash", "sh", "dash", "zsh", "ksh", "ash", "busybox")


def _prog_key(path: str) -> str:
    """可执行文件名 → 小写程序键 (去掉 Windows 扩展名)。

    Windows 上 ``shutil.which("bash")`` 解析到 ``bash.exe``; 旧实现用
    ``os.path.basename(real) == "bash"`` 比较, ``.exe`` 后缀导致内联脚本
    被当成普通命令整体预检 —— ``bash -c "a; git push -f"`` 里安全的前半段
    也被拒绝, 与 BASH_ENV 逐条裁决的设计相悖。
    """
    name = os.path.basename(path or "").lower()
    for suffix in (".exe", ".cmd", ".bat", ".com"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    if not args:
        print("[tuan-guard] 包装器用法: wrap <real> <args...>", file=sys.stderr)
        return 126
    real, rest = args[0], args[1:]
    # shell 只拦 -c 的内联脚本: 脚本文件由 Tuan 的"未审执行"判据管, 在 PATH 层
    # 一律拦会把 `bash scripts/build.sh` 全部误杀。
    prog = _prog_key(real)
    if prog in _SHELLS:
        inline = any(t.startswith("-") and not t.startswith("--") and "c" in t[1:]
                     for t in rest)
        if not inline:
            os.execv(real, [real] + rest)
        if prog == "bash":
            # bash 有 BASH_ENV 钩子, 逐条判更准 (`bash -c "a; b"` 里 b 危险时,
            # a 已经被执行过、有副作用, 整条拒会把正常脚本全废掉)。
            os.execv(real, [real] + rest)
    # 裁决用「用户实际输入的命令名」而不是 PATH 解析后的绝对路径:
    # 用户写的是 `rm -rf build`, 包装器把它解析成 /usr/bin/rm 或
    # D:\Git\usr\bin\rm.exe; 若把绝对路径交给策略, 会被判成
    # E-UNREVIEWED-EXEC「执行工作区外未审的程序」, 所有经 PATH 的正常
    # 工具 (rm/git/curl...) 一律被拒。执行仍然用 real 绝对路径。
    cmd = shlex.join([_prog_key(real) or os.path.basename(real)] + rest)
    try:
        from .client import check_command

        ok, msg = check_command(cmd, os.getcwd())
    except Exception as exc:  # noqa: BLE001
        print(f"[tuan-guard] 无法联系审批代理 ({type(exc).__name__}); 按拒绝处理", file=sys.stderr)
        return 126
    if not ok:
        print(f"[tuan-guard] {msg}", file=sys.stderr)
        print("[tuan-guard] 该命令已被 Tuan 拦截 (与用哪个模型无关)", file=sys.stderr)
        print("[tuan-guard] 怎么办: 改成工作区内等价写法, 或 tuan safe inherit run --command '<命令>' 在隔离里跑, 或回到 Tuan 会话人工确认一次", file=sys.stderr)
        return 126
    try:
        os.execv(real, [real] + rest)
    except OSError as exc:
        print(f"[tuan-guard] 执行失败: {exc}", file=sys.stderr)
        return 127
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
