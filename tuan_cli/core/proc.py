"""proc —— subprocess 工业级增强: 进程组隔离 + 超时整树清理。

背景: 裸 `subprocess.run(cmd, shell=True, timeout=...)` 超时只杀 shell 本身,
孙进程 (pytest 的 worker、mypy 的 daemon 等) 变孤儿, 反复超时积累失控进程。

本模块统一替代 verify_loop / codedev.verify / code_edit.verify_loop 的执行点:
- POSIX: `start_new_session=True` 使子进程成为新进程组组长, 超时后 `killpg(SIGKILL)`。
- Windows: 超时后 `taskkill /F /T /PID` 按父子关系整树清理。
"""

from __future__ import annotations

import logging
import os
import re
import signal
import subprocess
import sys
from typing import Any, Dict, Optional

log = logging.getLogger(__name__)


def normalize_shell_command(cmd: str | list[str]) -> str | list[str]:
    """把 shell 字符串中的裸 python/py 重写为当前解释器路径。

    在 Windows 上，`python` 可能落到 Microsoft Store 的 App Execution Alias，
    而不是项目虚拟环境中的解释器；直接用 `shell=True` 时会出现 9009 或
    "command not found"。使用 `sys.executable` 让所有子进程统一走当前 venv。
    """
    if not isinstance(cmd, str):
        return cmd
    s = cmd.strip()
    if not s:
        return cmd
    m = re.match(r'^(?P<exe>python(?:3(?:\.\d+)?)?\.exe|python(?:3(?:\.\d+)?)?|py(?:\.exe)?)(?P<rest>\s+.*)?$', s, flags=re.IGNORECASE)
    if not m:
        return cmd
    exe = sys.executable or "python"
    rest = m.group("rest") or ""
    return f'"{exe}"{rest}'


def _kill_process_tree(proc: subprocess.Popen) -> None:
    """终止整棵进程树, 不抛异常 (best-effort)。"""
    if proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, timeout=10,
            )
        else:
            # start_new_session=True → proc.pid 即进程组 id
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    except Exception as exc:  # noqa: BLE001
        log.debug("进程树清理失败: %s", exc)
        try:
            proc.kill()
        except Exception as exc:  # noqa: BLE001
            log.warning("_kill_process_tree(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)


def run_with_tree_kill(
    cmd: str | list[str],
    *,
    cwd: Optional[str] = None,
    timeout: float,
    capture_output: bool = True,
    text: bool = True,
    shell: bool = False,
    env: Optional[dict[str, str]] = None,
    errors: Optional[str] = None,
) -> subprocess.CompletedProcess:
    """执行命令; 超时/异常时整树清理后重抛 (语义与 subprocess.run 一致)。"""
    if shell and isinstance(cmd, str):
        cmd = normalize_shell_command(cmd)
    # 子进程 OS 级出网强制 (Internet OFF 时): net_gate 的 socket 钩子只管当前
    # Python 进程, 原生子进程不走钩子。这里给 argv 加平台自带的 netns/Seatbelt
    # 前缀, 让「没开启就连不出去」对 curl/git/pip/node 等二进制同样成立。
    # 只改 argv 与 shell 标志, 不动 cwd/env/timeout/进程组语义; 不该包装时
    # wrap_argv 返回 None, 行为逐字不变。详见 tuan_cli/child_guard.py。
    try:
        from ..child_guard import wrap_argv
        _guarded = wrap_argv(cmd, shell=shell, cwd=cwd)
        if _guarded is not None:
            cmd, shell = _guarded, False
    except Exception as exc:  # 宽异常兜底 (fail-closed 提示): 包装器异常不掀翻执行
        log.debug("child_guard 包装失败 (按原路径执行, doctor 会显示): %s", exc)
    kwargs: dict[str, Any] = dict(cwd=cwd, text=text, env=env, errors=errors)
    if capture_output:
        kwargs["stdout"] = subprocess.PIPE
        kwargs["stderr"] = subprocess.PIPE
    if sys.platform != "win32":
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, shell=shell, **kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        raise
    return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)


def popen_new_session(cmd: str | list[str], **kwargs: Any) -> subprocess.Popen:
    """以独立进程组启动子进程 (POSIX start_new_session; Windows 兼容)。

    配合 ``wait_with_tree_kill`` 使用: 超时可按进程组整树清理, 不留孤儿孙进程。
    沙箱/后台命令等不捕获输出的场景用它替代裸 Popen。
    """
    if sys.platform != "win32":
        kwargs["start_new_session"] = True
    # 与 run_with_tree_kill 同一强制口径: 后台/长驻子进程也不能绕过 Internet 总闸
    try:
        from ..child_guard import wrap_argv
        _guarded = wrap_argv(cmd, shell=bool(kwargs.get("shell", False)),
                             cwd=kwargs.get("cwd"))
        if _guarded is not None:
            cmd = _guarded
            kwargs["shell"] = False
    except Exception as exc:  # 宽异常兜底 (fail-closed 提示)
        log.debug("child_guard 包装失败 (popen): %s", exc)
    return subprocess.Popen(cmd, **kwargs)


def wait_with_tree_kill(proc: subprocess.Popen, timeout: float) -> Optional[int]:
    """等待子进程结束; 超时则整树清理并返回 None (不抛异常)。

    ``proc`` 须以独立进程组启动 (见 ``popen_new_session``), 否则 POSIX 的
    ``killpg`` 无法按组清理; Windows 走 taskkill /T 按父子关系递归。
    """
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception as exc:  # noqa: BLE001
                log.warning("wait_with_tree_kill(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            proc.wait()
        return None
