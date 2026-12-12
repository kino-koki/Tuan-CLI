"""Python 侧客户端: 给子进程注入"去问 Tuan"的全部环境。

注入什么、为什么:
- ``BASH_ENV`` → 非交互 bash 一启动就装 DEBUG 钩子 (见 shim.py);
- ``TUAN_GUARD_PORT/HOST/TOKEN`` → 钩子知道该问谁、凭什么;
- ``TUAN_GUARD_DIR`` → 命令落地文件目录 (0700);
- ``TUAN_GUARD_PREFILTER`` → 轻量预筛开关;
- ``TUAN_GUARD_FAILCLOSED`` → 连不上时默认拒绝 (1)。

**不注入** Tuan 自己的 shell 工具: 它已经在进程内过完整护栏, 再套一层钩子
只会让同一条命令被判两次、并放大延迟。
"""

from __future__ import annotations

import os
import socket
import time
from pathlib import Path
from typing import Any, Mapping


def _dir() -> Path:
    from .broker import runtime_dir

    return runtime_dir()


def _uid() -> str:
    """跨平台用户标识: POSIX 用 uid, Windows 用用户名 (无 os.getuid)。"""
    if os.name == "nt":
        return os.environ.get("USERNAME", "default")
    return str(os.getuid())


def guard_dir() -> Path:
    """钩子写命令文件的地方 (0700, 只放当前用户的临时命令)。

    Windows 上不能用 ``Path("/tmp")``: 它表示「当前盘符根目录下的 tmp」
    (``\\tmp``), 而 Git Bash 的 ``/tmp`` 映射到 ``%TEMP%`` —— 两边根本不是
    同一个目录, 钩子写出的命令文件代理读不到 (G-UNREADABLE / G-BAD-PATH)。
    改用 ``tempfile.gettempdir()`` 让 Python 与 MSYS 都落到同一位置。
    """
    raw = os.environ.get("TUAN_GUARD_DIR")
    if raw:
        p = Path(raw)
    elif os.name == "nt":
        import tempfile
        p = Path(tempfile.gettempdir()) / f"tuan-guard-{_uid()}"
    else:
        p = Path("/tmp") / f"tuan-guard-{_uid()}"
    try:
        p.mkdir(parents=True, exist_ok=True)
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def check_command(command: str, cwd: str = "", *, timeout: float = 3.0,
                  runtime: Mapping[str, Any] | None = None) -> tuple[bool, str]:
    """同步问一次代理。返回 (allowed, 说明)。

    连不上/超时/响应异常一律 ``(False, ...)`` —— 与 shell 侧同一套失败语义。
    """
    from .broker import ensure_broker

    rt = dict(runtime or ensure_broker())
    host = rt.get("host") or "127.0.0.1"
    port = int(rt.get("port") or 0)
    token = str(rt.get("token") or "")
    if not port or not token:
        return False, "DENY G-NO-BROKER 没有可用的审批代理"

    f = guard_dir() / f"py.{os.getpid()}.{int(time.time() * 1000)}"
    try:
        f.write_text(command, encoding="utf-8")
    except OSError as exc:
        return False, f"DENY G-WRITE-FAIL 无法写出待判命令: {type(exc).__name__}"
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.sendall(f"CHECK {token} {f} {cwd or os.getcwd()}\n".encode())
            data = s.recv(4096).decode("utf-8", "replace").strip()
    except (OSError, socket.timeout) as exc:
        return False, f"DENY G-UNREACHABLE 代理不可达: {type(exc).__name__}"
    finally:
        try:
            f.unlink()
        except OSError:
            pass
    if data.startswith("ALLOW"):
        return True, data
    return False, data or "DENY G-EMPTY 代理返回空响应"


def guard_env(
    base: Mapping[str, str] | None = None,
    *,
    ask_policy: str | None = None,
    allow_hosts: list[str] | None = None,
    writable_roots: list[str] | None = None,
    failclosed: bool = True,
    prefilter: str = "danger",
) -> dict[str, str]:
    """返回一份可直接传给 ``subprocess`` 的环境变量。

    代理起不来时**不抛异常**: 返回带 ``TUAN_GUARD_PORT=""`` 的环境, 由调用方
    或钩子按 fail-closed 处理 —— 不能在"起代理失败"时静默降级成"不检查"。
    """
    from .broker import ensure_broker
    from .shim import install_shim

    env = dict(base if base is not None else os.environ)
    try:
        from .wrap import install_wrappers

        rt = ensure_broker(
            ask_policy=ask_policy,
            allow_hosts=allow_hosts,
            writable_roots=writable_roots,
            allow_dirs=[str(guard_dir())],
        )
        shim = install_shim()
        wbin = install_wrappers()
    except Exception:  # noqa: BLE001
        env["TUAN_GUARD_PORT"] = ""
        env["TUAN_GUARD_ERROR"] = "1"
        return env

    guard_dir_env = str(guard_dir())
    if os.name == "nt":
        # BASH_ENV 钩子在 Git Bash / MSYS 里执行: 反斜杠会被当成转义符,
        # 写临时命令文件时路径失效 (代理读不到 → G-UNREADABLE 整条拒绝)。
        # 正斜杠在 bash 与 Python 里都能正确打开同一路径。
        guard_dir_env = guard_dir_env.replace("\\", "/")
    shim_env = str(shim)
    if os.name == "nt":
        shim_env = shim_env.replace("\\", "/")
    env.update({
        "TUAN_GUARD_HOST": str(rt.get("host") or "127.0.0.1"),
        "TUAN_GUARD_PORT": str(rt.get("port") or ""),
        "TUAN_GUARD_TOKEN": str(rt.get("token") or ""),
        "TUAN_GUARD_DIR": guard_dir_env,
        "TUAN_GUARD_PREFILTER": prefilter,
        "TUAN_GUARD_FAILCLOSED": "1" if failclosed else "0",
        # BASH_ENV 只影响"这个子进程里新起的非交互 bash"; 父 shell 不受影响
        "BASH_ENV": shim_env,
        # 挡住"脚本自己 unset BASH_ENV 再跑"的最省事写法: 记一条审计而不是发疯
        "TUAN_GUARD_SESSION": "1",
    })
    # PATH 层包装: 覆盖 sh/zsh/"脚本里 exec 二进制"这些 BASH_ENV 到不了的地方
    path = env.get("PATH", "")
    env["PATH"] = str(wbin) + (os.pathsep + path if path else "")
    env["TUAN_GUARD_WRAP_DIR"] = str(wbin)
    return env


def install_shim() -> Path:
    from .shim import install_shim as _install

    return _install()
