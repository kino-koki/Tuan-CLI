"""深度融入 - Trae 原生浏览器控制桥 (参考 modules/browser-bridge)。

能力参考: ``F:\\Trae CN\\resources\\app\\modules\\browser-bridge\\browser-bridge.exe``
(Rust 二进制, ``VERSION``=0.2.0, 源路径 ``apps\\icube_server_rs\\modules\\browser-bridge\\
src\\{main,security}.rs``)。

能力面:
1. **TCP 监听** ``127.0.0.1:19234`` (``Server listening on TCP 127.0.0.1:19234``)。
2. **鉴权协议**: ``browser-bridge-xor-mask-key`` XOR 掩码 + ``_auth.timestamp`` /
   ``_auth.nonce`` / ``_auth.signature`` HMAC 签名; 未认证请求 → ``Received request before
   auth, closing connection``; 签名不匹配 → ``HMAC signature mismatch``。
3. **帧协议**: JSON ``{method, id}`` + ``heartbeat``; Chrome channel
   (``Chrome channel closed``)。stdin 关闭即退出。

工具: ``trae_browser_bridge_status`` / ``trae_browser_bridge_auth_catalog`` /
``trae_browser_bridge_probe`` (启动 + 端口连通性探测 + 终止, 标记 dangerous)。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
from pathlib import Path
from typing import Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_DEFAULT_BIN = Path(r"F:\Trae CN\resources\app\modules\browser-bridge\browser-bridge.exe")
_TCP_HOST = "127.0.0.1"
_TCP_PORT = 19234
_VERSION_FILE = "VERSION"

# 参考 main.rs / security.rs 协议面
_BRIDGE_PROTOCOL = {
    "binary": "browser-bridge.exe (Rust)",
    "version": "0.2.0",
    "listen": "TCP 127.0.0.1:19234",
    "auth": {
        "xor_mask_key": "browser-bridge-xor-mask-key",
        "fields": ["_auth.timestamp", "_auth.nonce", "_auth.signature"],
        "signature": "HMAC (server-side verify)",
        "errors": ["Received request before auth, closing connection",
                   "HMAC signature mismatch"],
    },
    "frames": ["{method, id}", "heartbeat"],
    "channels": ["Chrome channel"],
    "exit": "stdin 关闭即退出",
    "source_paths": ["apps\\icube_server_rs\\modules\\browser-bridge\\src\\main.rs",
                     "apps\\icube_server_rs\\modules\\browser-bridge\\src\\security.rs"],
}


def _bridge_exe() -> Optional[Path]:
    env = os.environ.get("TUAN_TRAE_BROWSER_BRIDGE")
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    return _DEFAULT_BIN if _DEFAULT_BIN.exists() else None


def _version_txt(exe: Path) -> Optional[str]:
    vf = exe.parent / _VERSION_FILE
    try:
        return vf.read_text(encoding="utf-8").strip() if vf.exists() else None
    except OSError:
        return None


def _tcp_open(host: str = _TCP_HOST, port: int = _TCP_PORT, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def trae_browser_bridge_status(ctx: ToolContext) -> str:
    """Trae 原生浏览器控制桥状态 (探测 browser-bridge.exe + VERSION + TCP 端口)。"""
    exe = _bridge_exe()
    if not exe:
        return json.dumps({
            "available": False,
            "hint": "未检测到 browser-bridge.exe (设置 TUAN_TRAE_BROWSER_BRIDGE)",
            "listen": f"TCP {_TCP_HOST}:{_TCP_PORT}",
        }, ensure_ascii=False)
    return json.dumps({
        "available": True,
        "executable": str(exe),
        "version": _version_txt(exe),
        "listen": f"TCP {_TCP_HOST}:{_TCP_PORT}",
        "tcp_open": _tcp_open(),
        "protocol": _BRIDGE_PROTOCOL,
    }, ensure_ascii=False)


def trae_browser_bridge_auth_catalog(ctx: ToolContext) -> str:
    """Trae 浏览器桥鉴权协议目录 (参考 security.rs: XOR 掩码 + HMAC 签名)。"""
    return json.dumps(_BRIDGE_PROTOCOL, ensure_ascii=False, indent=2)


def trae_browser_bridge_probe(ctx: ToolContext, timeout: float = 4.0,
                            terminate: bool = True) -> str:
    """启动 browser-bridge.exe 并探测 TCP 127.0.0.1:19234 连通性 (真实进程委派)。"""
    exe = _bridge_exe()
    if not exe:
        return "[不可用] 未检测到 browser-bridge.exe (设置 TUAN_TRAE_BROWSER_BRIDGE)。"
    proc: Optional[subprocess.Popen] = None
    before = _tcp_open()
    try:
        proc = subprocess.Popen(
            [str(exe)], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace",
        )
    except OSError as exc:
        return f"[错误] 无法启动 browser-bridge.exe: {exc}"
    import time
    deadline = time.time() + max(1, min(timeout, 20))
    opened = before
    output: list[str] = []
    while time.time() < deadline:
        if _tcp_open():
            opened = True
            break
        time.sleep(0.25)
        if proc.poll() is not None:
            break
    try:
        if proc.stdout:
            output.append((proc.stdout.read() or "")[:1200])
    except (OSError, ValueError):
        pass
    alive = proc.poll() is None
    if alive and terminate:
        try:
            proc.kill()
        except OSError:
            pass
    return json.dumps({
        "started": alive,
        "terminated": (not alive) and terminate,
        "before_tcp_open": before,
        "after_tcp_open": opened,
        "port": _TCP_PORT,
        "output": "\n".join(output).strip()[:600],
    }, ensure_ascii=False)


_TOOL_SPECS = [
    ("trae_browser_bridge_status", trae_browser_bridge_status,
     "Trae 原生浏览器控制桥状态 (参考 modules/browser-bridge): 二进制 + VERSION + TCP 端口。",
     {}),
    ("trae_browser_bridge_auth_catalog", trae_browser_bridge_auth_catalog,
     "Trae 浏览器桥鉴权协议目录 (参考 security.rs: XOR 掩码 + HMAC 签名 + 帧协议)。", {}),
    ("trae_browser_bridge_probe", trae_browser_bridge_probe,
     "启动 browser-bridge.exe 并探测 TCP 19234 连通性 (真实进程委派 + 自动终止)。",
     {"timeout": "探测超时秒数 (默认 4)", "terminate": "探测后是否终止进程 (默认 true)"}),
]


class TraeBrowserBridgePlugin(Plugin):
    """参考 Trae 原生浏览器控制桥 (browser-bridge.exe, TCP+HMAC+XOR 鉴权)。"""

    name = "deep_integration.trae_browser_bridge"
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
                handler=handler, group="trae_browser_bridge",
                dangerous=(tool_name == "trae_browser_bridge_probe"),
            ))


__all__ = [
    "TraeBrowserBridgePlugin",
    "trae_browser_bridge_status", "trae_browser_bridge_auth_catalog",
    "trae_browser_bridge_probe",
]
