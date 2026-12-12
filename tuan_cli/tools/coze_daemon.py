"""深度融入 - Coze coze-daemon 服务控制工具 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\coze-daemon\\coze-daemon.exe
  (Go 编写的桌面守护进程, 负责 Coze 桌面运行时的设备身份 / Frontier 隧道 /
   沙箱检查 / 健康心跳)。其 CLI 面 (--help) 提供:
     Commands: version / status / stop
     Options : -account-id, -check-sandbox, -coze-dir, -device-id-file, -env,
               -environment-type, -frontier-url, -handshake-url, -hardware-did,
               -health-interval, -log-dir, -log-file, -port, -private-code,
               -reassembly-timeout, -tunnel-http-base
   主进程 IPC (main.js) 经 runtime:ensure / doctor / getStatus / reset /
   diagnostics 调用该守护进程, 控制其生命周期与诊断。

本模块把该守护进程的 CLI 面暴露为 tuan Agent 工具 (纯 subprocess 直调):
  - coze_daemon_status       -> 守护进程状态 (status)
  - coze_daemon_version      -> 构建版本 (version)
  - coze_daemon_stop         -> 停止守护进程 (stop)
  - coze_daemon_check_sandbox-> 平台沙箱检查 (-check-sandbox, 输出 JSON)
  - coze_daemon_diagnostics  -> 诊断信息 (doctor / status + 版本聚合)
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# coze-daemon 可执行文件默认路径 (随 Coze 1.1.46 安装布局); 可用环境变量覆盖。
_DEFAULT_DAEMON = Path(r"H:\Coze\versions\1.1.46\resources\coze-daemon\coze-daemon.exe")


def _daemon_exe() -> Optional[Path]:
    """定位 coze-daemon 可执行文件 (环境变量优先, 再探测默认路径与 PATH)。"""
    env = os.environ.get("TUAN_COZE_DAEMON")
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    if _DEFAULT_DAEMON.exists():
        return _DEFAULT_DAEMON
    found = shutil.which("coze-daemon")
    return Path(found) if found else None


def _run_daemon(exe: Path, args: list[str], timeout: float = 30.0) -> tuple[int, str]:
    """运行 coze-daemon 并返回 (exit_code, stdout+stderr)。"""
    try:
        proc = subprocess.run(
            [str(exe), *args],
            capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return 124, f"[超时] coze-daemon 执行超过 {timeout}s: {args}"
    except OSError as exc:
        return 1, f"[错误] 无法启动 coze-daemon: {exc}"
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


def coze_daemon_status(ctx: ToolContext) -> str:
    """查询 Coze 桌面守护进程状态 (coze-daemon status)。"""
    exe = _daemon_exe()
    if not exe:
        return "[不可用] 未检测到 coze-daemon.exe (设置 TUAN_COZE_DAEMON 指向可执行文件)。"
    code, out = _run_daemon(exe, ["status"])
    return out or (f"[退出码 {code}]" if code else "")


def coze_daemon_version(ctx: ToolContext) -> str:
    """查询 Coze 桌面守护进程构建版本 (coze-daemon version)。"""
    exe = _daemon_exe()
    if not exe:
        return "[不可用] 未检测到 coze-daemon.exe (设置 TUAN_COZE_DAEMON 指向可执行文件)。"
    code, out = _run_daemon(exe, ["version"])
    return out or (f"[退出码 {code}]" if code else "")


def coze_daemon_stop(ctx: ToolContext) -> str:
    """停止 Coze 桌面守护进程 (coze-daemon stop)。"""
    exe = _daemon_exe()
    if not exe:
        return "[不可用] 未检测到 coze-daemon.exe (设置 TUAN_COZE_DAEMON 指向可执行文件)。"
    code, out = _run_daemon(exe, ["stop"])
    return out or (f"[退出码 {code}]" if code else "")


def coze_daemon_start(ctx: ToolContext, account_id: str = "",
                      private_code: str = "", env: str = "",
                      log_file: str = "") -> str:
    """启动 Coze 桌面守护进程 (参考 coze-daemon 启动选项, 后台分离运行)。

    coze-daemon 无子命令时以前台守护进程运行; 本工具用 DETACHED_PROCESS 分离,
    立即返回并报 PID, 不阻塞 Agent。可选账户 ID / 私钥 / 环境 / 日志文件。
    """
    exe = _daemon_exe()
    if not exe:
        return "[不可用] 未检测到 coze-daemon.exe (设置 TUAN_COZE_DAEMON 指向可执行文件)。"
    args: list[str] = []
    if account_id:
        args += ["-account-id", account_id]
    if private_code:
        args += ["-private-code", private_code]
    if env:
        args += ["-env", env]
    if log_file:
        args += ["-log-file", log_file]
    try:
        if os.name == "nt":  # Windows: 分离新建进程组
            creation = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            creation |= getattr(subprocess, "DETACHED_PROCESS", 0)
            proc = subprocess.Popen(
                [str(exe), *args],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, creationflags=creation,
                close_fds=True,
            )
        else:
            proc = subprocess.Popen(
                [str(exe), *args],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, start_new_session=True, close_fds=True,
            )
    except OSError as exc:
        return f"[错误] 无法启动 coze-daemon: {exc}"
    return json.dumps({"started": True, "pid": proc.pid,
                       "executable": str(exe), "args": args}, ensure_ascii=False)


def coze_daemon_check_sandbox(ctx: ToolContext) -> str:
    """检查平台沙箱状态 (coze-daemon -check-sandbox, 输出 JSON)。"""
    exe = _daemon_exe()
    if not exe:
        return "[不可用] 未检测到 coze-daemon.exe (设置 TUAN_COZE_DAEMON 指向可执行文件)。"
    code, out = _run_daemon(exe, ["-check-sandbox"])
    return out or (f"[退出码 {code}]" if code else "")


def coze_daemon_diagnostics(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze 守护进程诊断聚合 (版本 + 状态 + 沙箱)。"""
    exe = _daemon_exe()
    if not exe:
        return "[不可用] 未检测到 coze-daemon.exe (设置 TUAN_COZE_DAEMON 指向可执行文件)。"
    report: dict[str, Any] = {"executable": str(exe), "exists": exe.exists()}
    report["version"] = _run_daemon(exe, ["version"])[1]
    report["status"] = _run_daemon(exe, ["status"])[1]
    report["sandbox"] = _run_daemon(exe, ["-check-sandbox"])[1]
    if verbose:
        return json.dumps(report, ensure_ascii=False, indent=2)
    return json.dumps(report, ensure_ascii=False)


# ---------------------------------------------------------------- 工具注册

_TOOL_SPECS = [
    ("coze_daemon_status", coze_daemon_status,
     "Coze 守护进程状态 (参考 coze-daemon.exe status): 查询 Coze 桌面运行时守护进程健康状态。",
     {}),
    ("coze_daemon_version", coze_daemon_version,
     "Coze 守护进程版本 (参考 coze-daemon.exe version): 返回构建版本。",
     {}),
    ("coze_daemon_stop", coze_daemon_stop,
     "Coze 守护进程停止 (参考 coze-daemon.exe stop): 停止本地 Coze 桌面守护进程。",
     {}),
    ("coze_daemon_start", coze_daemon_start,
     "Coze 守护进程启动 (参考 coze-daemon 启动选项): 后台分离启动守护进程, 返回 PID。",
     {"account_id": "可选 Coze 账户 ID (-account-id)",
      "private_code": "可选 Coze PAT (-private-code)",
      "env": "可选非生产环境 PPE/BOE (-env)",
      "log_file": "可选日志文件路径 (-log-file)"}),
    ("coze_daemon_check_sandbox", coze_daemon_check_sandbox,
     "Coze 平台沙箱检查 (参考 coze-daemon.exe -check-sandbox): 输出平台沙箱状态 JSON。",
     {}),
    ("coze_daemon_diagnostics", coze_daemon_diagnostics,
     "Coze 守护进程诊断 (参考 coze-daemon): 聚合版本/状态/沙箱 JSON。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
]


class CozeDaemonPlugin(Plugin):
    """参考 Coze coze-daemon 守护进程控制 (Python 重写)。"""

    name = "deep_integration.coze_daemon"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [],
                },
                handler=handler, group="coze_daemon",
            ))


__all__ = [
    "CozeDaemonPlugin",
    "coze_daemon_status", "coze_daemon_version", "coze_daemon_stop",
    "coze_daemon_start", "coze_daemon_check_sandbox", "coze_daemon_diagnostics",
]
