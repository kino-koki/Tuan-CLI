"""深度融入第五轮 - ZCode Browser Use SDK 协议 (参考 browser-use-plugin)。

能力参考:
- ``G:\\ZCODE\\resources\\glm\\packages\\browser-use-plugin\\docs\\api.json``
  (version=11, entrypoints / semantics / types / objects)
- ``G:\\ZCODE\\resources\\glm\\packages\\browser-use-plugin\\scripts\\browser-client.mjs``
  (2223 行, RPC method 常量)

能力面 (纯目录/校验器, 可离线; 语义执行需 ZCode browser-use 会话):
1. **42 个 RPC method**: navigate / back / forward / reload / snapshot / screenshot /
   click / double-click / type / press / scroll / hover / select / check / drag /
   evaluate / elementInfo / getState / newTab / activateTab / list / listUserTabs /
   close / getDialog / handleDialog / playwright / playwrightWaitForTimeout /
   recordingStart|Status|Cancel / claimTab / finalize / finalizeTabs /
   markDeliverable / markHandoff / nameSession / browserViewportSet /
   browserVisibilityGet|Set / cua* / domCua*。
2. **入口点**: ``agent.browsers.get(id)`` / ``getDefault()`` / ``getForUrl(url)``;
   backend 优先级 iab → preferred extension → extension → cdp。
3. **语义契约**: success 直返 payload / failure 抛 BrowserCommandError;
   goto() 仅 http:/https:/about:blank; 文件 scheme 仅作 backend 提示。
4. **CUAAPI**: click / double_click / drag / keypress / move / scroll / type /
   downloadMedia (iab 不支持) + DomCUAAPI.get_visible_dom。
5. **录制工件**: BrowserRecordingArtifact {path, mimeType:video/webm, width, height,
   fps, durationMs, frameCount}; job status running|completed|failed|cancelled;
   phase preparing|capturing|finalizing|completed|failed|cancelled。

工具: ``zcode_browser_use_catalog`` / ``zcode_browser_use_rpc`` /
``zcode_browser_use_validate`` / ``zcode_browser_use_recording``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_PLUGIN = Path(r"G:\ZCODE\resources\glm\packages\browser-use-plugin")

# 参考 browser-client.mjs RPC method 常量 (42)
_RPC_METHODS = [
    "activateTab", "back", "browserViewportSet", "browserVisibilityGet",
    "browserVisibilitySet", "check", "claimTab", "click", "close", "cuaDrag",
    "cuaKeypress", "cuaScroll", "domCuaScroll", "drag", "elementInfo", "evaluate",
    "finalize", "finalizeTabs", "forward", "getDialog", "getState", "handleDialog",
    "hover", "list", "listUserTabs", "markDeliverable", "markHandoff", "nameSession",
    "navigate", "newTab", "playwright", "playwrightWaitForTimeout", "press",
    "recordingCancel", "recordingStart", "recordingStatus", "reload", "screenshot",
    "scroll", "select", "snapshot", "type",
]

# 参考 api.json entrypoints + backend 优先级
_ENTRYPOINTS = [
    'agent.browsers.get("iab")', "agent.browsers.getDefault()",
    "agent.browsers.getForUrl(url)",
]
_BACKEND_ORDER = ["iab", "preferred extension", "extension", "cdp"]

# 参考 semantics (api.json)
_SEMANTICS = {
    "success": "High-level SDK methods return the payload directly.",
    "failure": "High-level SDK methods throw BrowserCommandError with code, command, and raw result.",
    "discovery": "list() returns only backends reported by the host registry; the facade does not synthesize availability.",
    "selection": "get() accepts an exact runtime browser id or a backend type alias. getDefault() prefers iab, preferred extension, extension, then cdp. getForUrl() also considers local targets and existing tabs.",
    "navigationUrl": "goto() accepts http:, https:, and exact about:blank. file: can be a backend-selection hint but is not directly navigable; other about:* and non-web schemes are rejected.",
}

# 参考 CUAAPI / DomCUAAPI
_CUA_API = {
    "cua": ["click", "double_click", "drag", "keypress", "move", "scroll", "type",
            "downloadMedia (iab 不支持)"],
    "dom_cua": ["get_visible_dom()"],
}

# 参考 BrowserRecordingArtifact
_RECORDING = {
    "artifact_fields": ["path", "mimeType", "width", "height", "fps", "durationMs",
                        "frameCount"],
    "mime_type": "video/webm",
    "job_status": ["running", "completed", "failed", "cancelled"],
    "phase": ["preparing", "capturing", "finalizing", "completed", "failed", "cancelled"],
    "unsupported_backends": {
        "finalizeTabs": ["iab", "cdp"], "claimTab": ["iab", "cdp"],
        "recording": ["extension", "cdp"], "user.history": ["iab"],
        "file_chooser": ["iab"],
    },
}

# 参考 dialog 类型
_DIALOG_TYPES = ["alert", "confirm", "prompt", "beforeunload"]

# 参考 Playwright locator API 动作 (semantic 引擎)
_PLAYWRIGHT_ACTIONS = [
    "click", "double-click", "hover", "check", "fill", "type", "press", "select",
    "scroll", "upload", "wait", "snapshot",
]


def _plugin_dir() -> Optional[Path]:
    return _PLUGIN if _PLUGIN.is_dir() else None


def _load_semantics() -> dict[str, Any]:
    p = _PLUGIN / "docs" / "api.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return {"version": d.get("version"), "entrypoints": d.get("entrypoints"),
                "semantics": d.get("semantics")}
    except (OSError, json.JSONDecodeError):
        return {}


def zcode_browser_use_catalog(ctx: ToolContext) -> str:
    """ZCode Browser Use SDK 目录 (参考 browser-use-plugin: 42 RPC + 语义契约)。"""
    return json.dumps({
        "plugin_dir": str(_plugin_dir()) if _plugin_dir() else None,
        "rpc_methods": _RPC_METHODS,
        "rpc_count": len(_RPC_METHODS),
        "entrypoints": _ENTRYPOINTS,
        "backend_order": _BACKEND_ORDER,
        "semantics": _SEMANTICS,
        "api": _load_semantics(),
        "cua": _CUA_API,
        "recording": _RECORDING,
        "dialog_types": _DIALOG_TYPES,
        "playwright_actions": _PLAYWRIGHT_ACTIONS,
    }, ensure_ascii=False, indent=2)


def zcode_browser_use_rpc(ctx: ToolContext, method: str = "") -> str:
    """查询单个 Browser Use RPC method 语义 (参考 browser-client.mjs)。"""
    method = (method or "").strip()
    if not method:
        return json.dumps(_RPC_METHODS, ensure_ascii=False, indent=2)
    if method not in _RPC_METHODS:
        return f"[错误] 未知 RPC method '{method}' ({len(_RPC_METHODS)} 个已知)。"
    kind = "playwright" if method in ("playwright", "playwrightWaitForTimeout") else \
        "tab" if method in ("newTab", "activateTab", "claimTab", "finalize",
                            "finalizeTabs", "markDeliverable", "markHandoff",
                            "nameSession", "list", "listUserTabs", "close") else \
        "recording" if method.startswith("recording") else \
        "dialog" if method in ("getDialog", "handleDialog") else \
        "cua" if method.startswith("cua") or method.startswith("domCua") else "browser"
    return json.dumps({"method": method, "kind": kind,
                       "transport": "RPC (browser-client.mjs)",
                       "in_semantics": method in json.dumps(_SEMANTICS)},
                      ensure_ascii=False, indent=2)


def zcode_browser_use_validate(ctx: ToolContext, method: str = "", action: str = "") -> str:
    """校验 Browser Use 命令 (method 白名单 + Playwright action 白名单)。"""
    method = (method or "").strip()
    action = (action or "").strip()
    errors: list[str] = []
    if method and method not in _RPC_METHODS:
        errors.append(f"未知 method '{method}'")
    if action and action not in _PLAYWRIGHT_ACTIONS:
        errors.append(f"未知 playwright action '{action}'")
    return json.dumps({
        "valid": not errors,
        "method": method,
        "action": action,
        "errors": errors,
        "known_method_count": len(_RPC_METHODS),
    }, ensure_ascii=False, indent=2)


def zcode_browser_use_recording(ctx: ToolContext) -> str:
    """Browser Use 录制工件/任务模型 (参考 api.json BrowserRecordingArtifact)。"""
    return json.dumps(_RECORDING, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("zcode_browser_use_catalog", zcode_browser_use_catalog,
     "ZCode Browser Use SDK 目录 (参考 browser-use-plugin): 42 RPC method + 入口点 + "
     "backend 优先级 + 语义契约 + CUA/DomCUA + 录制工件。", {}),
    ("zcode_browser_use_rpc", zcode_browser_use_rpc,
     "查询单个 Browser Use RPC method 语义 (参考 browser-client.mjs)。",
     {"method": "RPC method 名 (如 navigate/snapshot/click/recordingStart)"}),
    ("zcode_browser_use_validate", zcode_browser_use_validate,
     "校验 Browser Use 命令 (method 白名单 + Playwright action 白名单)。",
     {"method": "RPC method 名", "action": "Playwright action (如 click/type/press)"}),
    ("zcode_browser_use_recording", zcode_browser_use_recording,
     "Browser Use 录制工件/任务模型 (参考 api.json BrowserRecordingArtifact)。", {}),
]


class ZCodeBrowserUsePlugin(Plugin):
    """参考 ZCode browser-use-plugin (语义浏览器 SDK 协议目录)。"""

    name = "deep_integration.zcode_browser_use"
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
                handler=handler, group="zcode_browser_use",
            ))


__all__ = [
    "ZCodeBrowserUsePlugin",
    "zcode_browser_use_catalog", "zcode_browser_use_rpc",
    "zcode_browser_use_validate", "zcode_browser_use_recording",
]
