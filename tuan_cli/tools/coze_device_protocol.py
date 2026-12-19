"""深度融入 - Coze 设备命令协议 + tree-sitter 原生 shell 语法绑定 (参考 main.js)。

能力参考:
- ``.decompiler/src/coze/main/main.js``: ``coze_claw_push_server_DesktopCommandType`` 枚举、
  CUA 分发 (runCuaBashTool / handleCuaTask / parseCuaBashParams)、
  ``device:connect-agent`` (execute @coze/bridge npm 安装 + bridge guardian 保活)、
  ``devtools:file:read|write|edit|upload`` (DesktopCommandType 驱动)。
- ``H:\\Coze\\versions\\1.1.46\\resources\\app.asar.unpacked\\node_modules\\tree-sitter-{bash,batch,powershell}\\
  prebuilds\\win32-x64\\*.node`` + ``koffi\\build\\koffi\\win32_x64\\koffi.node`` +
  ``resources\\tree-sitter\\web-tree-sitter.wasm``。

能力面:
1. **DesktopCommandType** (参考枚举): Bash=1/ReadFile=2/WriteFile=3/EditFile=4/
   UploadFile=5/CuaTool=6/CuaBash=7/BuaBash=8 + handler 分发表 + CUA 分发错误码
   (400 INVALID_PAYLOAD / 404 UNSUPPORTED / 409 CONCURRENT_BUSY / 500 EXECUTION_FAILED)。
2. **connect-agent**: ``device:connect-agent`` 执行 ``@coze/bridge`` npm 安装
   (registry 白名单 npmjs/npmmirror, dist-tag latest, 10min 超时) + bridge guardian 保活。
3. **tree-sitter 原生 shell 语法**: bash/batch/powershell 原生 .node 解析器 + koffi FFI +
   web-tree-sitter.wasm (可加载原生 AST, 非正则)。

工具: ``coze_device_protocol_catalog`` / ``coze_connect_agent_catalog`` /
``coze_tree_sitter_status``。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_COZE_RESOURCES = Path(r"H:\Coze\versions\1.1.46\resources")

# 参考 main.js: coze_claw_push_server_DesktopCommandType (1-8)
_DESKTOP_COMMAND_TYPES = {
    "Bash": 1, "ReadFile": 2, "WriteFile": 3, "EditFile": 4,
    "UploadFile": 5, "CuaTool": 6, "CuaBash": 7, "BuaBash": 8,
}
# 参考 handler 分发表 (main.js:90385-90392)
_HANDLER_DISPATCH = {
    "Bash": "handleBash", "BuaBash": "handleBash", "ReadFile": "handleReadFile",
    "WriteFile": "handleWriteFile", "EditFile": "handleEditFile",
    "UploadFile": "handleUploadFile", "CuaTool": "handleCuaTask",
    "CuaBash": "handleCuaTask",
}
# 参考 CUA 分发错误码 (main.js: runCuaBashTool / createFailedCuaToolResult)
_CUA_ERROR_CODES = {
    "invalid_payload": 400, "unsupported": 404,
    "concurrent_busy": 409, "execution_failed": 500,
}
_CUA_BASH_TOOL_NAME = "runBash"
_CONNECT_AGENT = {
    "channel": "device:connect-agent",
    "package": "@coze/bridge",
    "registry_whitelist": ["npmjs", "npmmirror"],
    "dist_tag": "latest",
    "timeout_minutes": 10,
    "guardian": "startBridgeGuardian (心跳保活)",
    "sandbox_request": "createConnectAgentSandboxRequest (沙箱 shell 执行器)",
}


def _coze_resources_dir() -> Optional[Path]:
    env = os.environ.get("TUAN_COZE_RESOURCES")
    p = Path(env).expanduser() if env else _COZE_RESOURCES
    return p if p.is_dir() else None


def coze_device_protocol_catalog(ctx: ToolContext) -> str:
    """Coze 设备命令协议面 (参考 DesktopCommandType + handler + CUA 分发)。"""
    return json.dumps({
        "desktop_command_types": _DESKTOP_COMMAND_TYPES,
        "handler_dispatch": _HANDLER_DISPATCH,
        "cua_error_codes": _CUA_ERROR_CODES,
        "cua_bash_tool_name": _CUA_BASH_TOOL_NAME,
        "devtools_channels": ["devtools:file:read", "devtools:file:write",
                              "devtools:file:edit", "devtools:file:upload",
                              "devtools:run-bash"],
        "connect_agent": _CONNECT_AGENT,
    }, ensure_ascii=False, indent=2)


def coze_connect_agent_catalog(ctx: ToolContext) -> str:
    """Coze device:connect-agent 桥接协议 (参考 main.js @coze/bridge 安装 + 保活)。"""
    return json.dumps(_CONNECT_AGENT, ensure_ascii=False, indent=2)


# tree-sitter 原生 shell 语法绑定
_TREE_SITTER_GRAMMARS = {
    "bash": "tree-sitter-bash",
    "batch": "tree-sitter-batch",
    "powershell": "tree-sitter-powershell",
}


def coze_tree_sitter_status(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze tree-sitter 原生 shell 语法绑定状态 (参考 node_modules + wasm 探测)。"""
    rt = _coze_resources_dir()
    if not rt:
        return json.dumps({"available": False, "resources_dir": None}, ensure_ascii=False)
    unpacked = rt / "app.asar.unpacked"
    grammar_status: dict[str, Any] = {}
    for lang, pkg in _TREE_SITTER_GRAMMARS.items():
        node = (unpacked / "node_modules" / pkg / "prebuilds" / "win32-x64" /
                f"tree-sitter-{lang}.node")
        grammar_status[lang] = {"package": pkg, "native": node.exists(),
                                "path": str(node) if node.exists() else None}
    koffi = unpacked / "node_modules" / "koffi" / "build" / "koffi" / "win32_x64" / "koffi.node"
    wasm = rt / "tree-sitter" / "web-tree-sitter.wasm"
    report = {
        "available": any(g["native"] for g in grammar_status.values()),
        "grammars": grammar_status,
        "koffi_ffi": koffi.exists(),
        "web_wasm": wasm.exists(),
    }
    return json.dumps(report, ensure_ascii=False, indent=2 if verbose else None)


_TOOL_SPECS = [
    ("coze_device_protocol_catalog", coze_device_protocol_catalog,
     "Coze 设备命令协议面 (参考 DesktopCommandType 1-8 + handler 分发表 + CUA 分发错误码)。",
     {}),
    ("coze_connect_agent_catalog", coze_connect_agent_catalog,
     "Coze device:connect-agent 桥接协议 (参考 @coze/bridge npm 安装 + guardian 保活)。",
     {}),
    ("coze_tree_sitter_status", coze_tree_sitter_status,
     "Coze tree-sitter 原生 shell 语法绑定状态 (bash/batch/powershell .node + koffi + wasm)。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
]


class CozeDeviceProtocolPlugin(Plugin):
    """参考 Coze 设备命令协议 + tree-sitter 原生 shell 语法绑定。"""

    name = "deep_integration.coze_device_protocol"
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
                handler=handler, group="coze_device_protocol",
            ))


__all__ = [
    "CozeDeviceProtocolPlugin",
    "coze_device_protocol_catalog", "coze_connect_agent_catalog",
    "coze_tree_sitter_status",
]
