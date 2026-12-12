"""把"需要兜底"的命令改走隔离执行 —— 这是"疏"的那条路。

拦截只是最后一道防线: 真正让 agent 继续干活的方式, 是把动作放进一个
**只能看见该看见的东西** 的命名空间里跑。Linux 上用 bubblewrap:

  - 只读挂整个根 (可执行、可读依赖, 但写不进去);
  - 可写只开工作区 (外加调用方显式给的 writable_roots);
  - /tmp 用独立 tmpfs, 不污染宿主;
  - 默认 unshare 网络 (需要出网时显式 --net)。

拿不到 bwrap 时不假装隔离: 明确返回"不可用", 由调用方决定拒绝或人工放行。
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field


@dataclass
class IsolationPlan:
    """一次隔离执行的完整参数 (纯数据, 方便测试与审计)。"""

    argv: list[str] = field(default_factory=list)
    backend: str = "none"
    reason: str = ""


def build_bwrap_argv(
    command: str,
    cwd: str,
    *,
    writable_roots: list[str] | None = None,
    allow_net: bool = False,
    bwrap: str | None = None,
) -> IsolationPlan:
    """构造 bwrap 参数。command 交给 ``sh -c``, 与用户原本的写法一致。"""
    exe = bwrap or shutil.which("bwrap")
    if not exe:
        return IsolationPlan([], "none", "本机没有 bubblewrap (装 bwrap 后可用)")
    root = os.path.abspath(cwd or ".")
    roots = [root]
    for r in writable_roots or []:
        p = os.path.abspath(os.path.expanduser(r))
        if p not in roots:
            roots.append(p)
    argv = [
        exe,
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--chdir", root,
    ]
    for r in roots:
        if r == "/" or r == os.path.abspath(os.sep):
            # 工作区就是根: 只读挂载已覆盖, 不能再 bind 成可写 (那等于没隔离)。
            # Windows 上 `os.path.abspath("/")` 会解析成当前盘符根 (`C:\`),
            # 只比较字面量 `"/"` 会漏判, 导致驱动器根被 bind 成可写。
            continue
        if os.path.isdir(r):
            argv += ["--bind", r, r]
    if not allow_net:
        argv += ["--unshare-net"]
    argv += ["--die-with-parent", "--", "sh", "-c", command]
    return IsolationPlan(argv, "bwrap", "")


def available() -> bool:
    """只做"装了没有"的判断; 真跑一次由 run() 负责。"""
    if not shutil.which("bwrap"):
        return False
    if os.uname().sysname != "Linux":  # pragma: no cover - 非 Linux 直接不可用
        return False
    return True


def run(
    command: str,
    cwd: str,
    *,
    writable_roots: list[str] | None = None,
    allow_net: bool = False,
    timeout: float = 120.0,
) -> tuple[int, str]:
    """在隔离里跑一条命令, 返回 (exit_code, 说明)。"""
    plan = build_bwrap_argv(command, cwd, writable_roots=writable_roots, allow_net=allow_net)
    if plan.backend == "none":
        return 2, plan.reason
    try:
        proc = subprocess.run(plan.argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"隔离执行超时 ({timeout:.0f}s)"
    except OSError as exc:
        return 2, f"隔离执行失败: {exc}"
    detail = (proc.stderr or proc.stdout or "").strip()
    return proc.returncode, detail[-2000:]


def describe(command: str, cwd: str, **kwargs: object) -> str:
    """给人看的等价命令 (可直接复制到终端)。"""
    plan = build_bwrap_argv(command, cwd, **kwargs)  # type: ignore[arg-type]
    if plan.backend == "none":
        return plan.reason
    return " ".join(shlex.quote(a) for a in plan.argv)
