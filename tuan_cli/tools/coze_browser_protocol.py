"""深度融入 - Coze 浏览器语义运行时协议面 (参考 browser-runtime worker/injected/recorder)。

能力参考 (H:/Coze/versions/1.1.46/resources/app.asar.unpacked/main/browser-runtime/):
- ``browser-runtime-worker.js`` (7232 行): 进程级 JSON-RPC 引擎协议 v3.0.0
- ``coze-browser-injected.js`` (334KB): 注入式语义 DOM 快照 (aria) 引擎
- ``coze-browser-recorder-injected.js`` (71KB): 页面录制器动作 wire 协议

能力面 (均只读目录/模型, 可离线校验):
1. **Worker RPC v3.0.0**: 18 方法 (status/capabilities/tabs.list|new|get|selected|attach|detach|
   activate|close / tab.goto|back|forward|reload / browser.step / tab.screenshot /
   dialog.accept|dismiss); 握手 ``browser-runtime-init``→``browser-runtime-ready|error``;
   20 个错误码; 45 个 CDP 方法白名单; 写分类 ``WRITE_METHODS``(11)/``WORKSPACE_WRITE_METHODS``(4);
   11 个 Playwright 命令; 步骤超时 15s。
2. **aria 语义引擎**: ``ariaSnapshot`` 模式 default|ai|codegen|autoexpect; AriaNode 字段
   role/name/description/checked/disabled/expanded/level/selected/children/box/refs/props/
   iframeRefs/iframeDepths; ``[ref=eN]`` 定位令牌。
3. **录制器 wire**: 模式机 none|standby|inspecting|recording|recording-inspecting|
   assertingVisibility|assertingText|assertingValue|assertingSnapshot; 动作 wire 键
   name|selector|ref|ariaSnapshot|position|button|modifiers|clickCount|key|text|options|signals。

工具: ``coze_browser_protocol_catalog`` / ``coze_browser_aria_catalog`` /
``coze_browser_recorder_catalog`` / ``coze_browser_runtime_version``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_BROWSER_RUNTIME = Path(
    r"H:\Coze\versions\1.1.46\resources\app.asar.unpacked\main\browser-runtime"
)

_PROTOCOL_VERSION = "3.0.0"

# 参考 browser-runtime-worker.js: COZE_BROWSER_RPC_METHODS (18)
_RPC_METHODS = [
    "status", "capabilities",
    "tabs.list", "tabs.new", "tabs.get", "tabs.selected", "tabs.attach", "tabs.detach",
    "tabs.activate", "tabs.close",
    "tab.goto", "tab.back", "tab.forward", "tab.reload",
    "browser.step", "tab.screenshot", "dialog.accept", "dialog.dismiss",
]

# 参考 COZE_BROWSER_ERROR_CODES (20)
_ERROR_CODES = {
    "invalidRequest": "INVALID_REQUEST", "protocolMismatch": "PROTOCOL_MISMATCH",
    "unauthorized": "UNAUTHORIZED", "capabilityExpired": "CAPABILITY_EXPIRED",
    "capabilityRevoked": "CAPABILITY_REVOKED", "contextMismatch": "CONTEXT_MISMATCH",
    "notSupported": "NOT_SUPPORTED", "unsupportedCapability": "UNSUPPORTED_CAPABILITY",
    "tabNotFound": "TAB_NOT_FOUND", "strictModeViolation": "STRICT_MODE_VIOLATION",
    "targetNotActionable": "TARGET_NOT_ACTIONABLE", "timeout": "TIMEOUT",
    "cancelled": "CANCELLED", "rateLimited": "RATE_LIMITED",
    "runtimeUnavailable": "RUNTIME_UNAVAILABLE", "staleSnapshotRef": "STALE_SNAPSHOT_REF",
    "actionDispatchFailed": "ACTION_DISPATCH_FAILED",
    "observationInconsistent": "OBSERVATION_INCONSISTENT",
    "engineUnavailable": "ENGINE_UNAVAILABLE", "internal": "INTERNAL_ERROR",
}

# 参考 kAllowedCdpMethods (45)
_CDP_WHITELIST = [
    "Accessibility.enable", "Accessibility.disable", "Accessibility.getFullAXTree",
    "Accessibility.getPartialAXTree",
    "DOM.enable", "DOM.disable", "DOM.describeNode", "DOM.getContentQuads",
    "DOM.getDocument", "DOM.getFrameOwner", "DOM.querySelector", "DOM.resolveNode",
    "DOM.scrollIntoViewIfNeeded", "DOM.setFileInputFiles",
    "Emulation.setFocusEmulationEnabled",
    "Input.dispatchKeyEvent", "Input.dispatchMouseEvent", "Input.synthesizeScrollGesture",
    "Input.insertText",
    "Log.disable", "Log.enable",
    "Network.disable", "Network.enable", "Network.getResponseBody",
    "Page.addScriptToEvaluateOnNewDocument", "Page.captureScreenshot",
    "Page.createIsolatedWorld", "Page.disable", "Page.enable", "Page.getFrameTree",
    "Page.getLayoutMetrics", "Page.handleJavaScriptDialog", "Page.navigate",
    "Page.removeScriptToEvaluateOnNewDocument", "Page.setLifecycleEventsEnabled",
    "Page.stopLoading",
    "Runtime.addBinding", "Runtime.callFunctionOn", "Runtime.disable", "Runtime.enable",
    "Runtime.evaluate", "Runtime.getProperties", "Runtime.releaseObject",
    "Runtime.releaseObjectGroup", "Runtime.runIfWaitingForDebugger",
]

# 参考 WRITE_METHODS / WORKSPACE_WRITE_METHODS / PLAYWRIGHT_COMMANDS
_WRITE_METHODS = ["tabs.new", "tabs.attach", "tabs.detach", "tabs.activate", "tabs.close",
                  "tab.goto", "tab.back", "tab.forward", "tab.reload",
                  "dialog.accept", "dialog.dismiss"]
_WORKSPACE_WRITE_METHODS = ["tabs.new", "tabs.attach", "tabs.detach", "tabs.activate"]
_PLAYWRIGHT_COMMANDS = ["snapshot", "click", "hover", "fill", "type", "press",
                        "scroll", "check", "select", "wait", "upload"]

# 参考 coze-browser-injected.js: ariaSnapshot 模式 + AriaNode 字段
_ARIA_MODES = ["default", "ai", "codegen", "autoexpect"]
_ARIA_NODE_FIELDS = ["role", "name", "description", "checked", "disabled", "expanded",
                     "level", "selected", "children", "box", "refs", "props",
                     "iframeRefs", "iframeDepths"]

# 参考 coze-browser-recorder-injected.js: 模式机 + 动作 wire 键
_RECORDER_MODES = ["none", "standby", "inspecting", "recording", "recording-inspecting",
                   "assertingVisibility", "assertingText", "assertingValue",
                   "assertingSnapshot"]
_RECORDER_ACTION_KEYS = ["name", "selector", "ref", "ariaSnapshot", "position",
                         "button", "modifiers", "clickCount", "key", "text",
                         "options", "signals"]
_RECORDER_ACTION_NAMES = ["click", "check", "uncheck", "fill", "select", "press",
                          "type", "hover", "scroll", "drag"]


def _runtime_dir() -> Optional[Path]:
    import os
    env = os.environ.get("TUAN_COZE_BROWSER_RUNTIME")
    p = Path(env).expanduser() if env else _BROWSER_RUNTIME
    return p if p.is_dir() else None


def coze_browser_protocol_catalog(ctx: ToolContext) -> str:
    """Coze 浏览器运行时 Worker RPC 协议面目录 (参考 browser-runtime-worker.js v3.0.0)。"""
    rt = _runtime_dir()
    return json.dumps({
        "protocol_version": _PROTOCOL_VERSION,
        "runtime_dir": str(rt) if rt else None,
        "rpc_methods": _RPC_METHODS,
        "write_methods": _WRITE_METHODS,
        "workspace_write_methods": _WORKSPACE_WRITE_METHODS,
        "error_codes": _ERROR_CODES,
        "cdp_whitelist": _CDP_WHITELIST,
        "playwright_commands": _PLAYWRIGHT_COMMANDS,
        "step_timeout_ms": 15000,
        "handshake": ["browser-runtime-init", "browser-runtime-ready", "browser-runtime-error"],
        "transport": "socket_path (config.socketPath) + MessagePort",
    }, ensure_ascii=False, indent=2)


def coze_browser_aria_catalog(ctx: ToolContext) -> str:
    """Coze 浏览器注入式 aria 语义引擎模型 (参考 coze-browser-injected.js)。"""
    rt = _runtime_dir()
    return json.dumps({
        "snapshot_modes": _ARIA_MODES,
        "aria_node_fields": _ARIA_NODE_FIELDS,
        "ref_token_format": "[ref=eN]",
        "selector_generators": ["generateSelector", "generateSelectorSimple"],
        "snapshot_apis": ["generateAriaTree", "renderAriaTree", "ariaSnapshot",
                          "ariaSnapshotForRecorder",
                          "getAllElementsMatchingExpectAriaTemplate"],
        "injected_file": str(rt / "coze-browser-injected.js") if rt else None,
    }, ensure_ascii=False, indent=2)


def coze_browser_recorder_catalog(ctx: ToolContext) -> str:
    """Coze 浏览器录制器动作 wire 协议模型 (参考 coze-browser-recorder-injected.js)。"""
    rt = _runtime_dir()
    return json.dumps({
        "recorder_modes": _RECORDER_MODES,
        "action_wire_keys": _RECORDER_ACTION_KEYS,
        "action_names": _RECORDER_ACTION_NAMES,
        "delegate_protocol": ["recordAction", "performAction", "setMode",
                              "setOverlayState", "elementPicked"],
        "recorder_file": str(rt / "coze-browser-recorder-injected.js") if rt else None,
    }, ensure_ascii=False, indent=2)


def coze_browser_runtime_version(ctx: ToolContext) -> str:
    """Coze 浏览器语义运行时协议版本 (参考 browser-runtime-worker.js)。"""
    rt = _runtime_dir()
    files = {
        "worker": bool(rt and (rt / "browser-runtime-worker.js").exists()),
        "injected": bool(rt and (rt / "coze-browser-injected.js").exists()),
        "recorder": bool(rt and (rt / "coze-browser-recorder-injected.js").exists()),
        "cli": bool(rt and (rt / "coze-browser-cli.js").exists()),
    }
    return json.dumps({
        "protocol_version": _PROTOCOL_VERSION,
        "runtime_dir": str(rt) if rt else None,
        "files": files,
    }, ensure_ascii=False)


# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str] 契约。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("coze_browser_protocol_catalog", coze_browser_protocol_catalog,
     "Coze 浏览器运行时 Worker RPC 协议面目录 (参考 worker.js v3.0.0): 18 方法 + "
     "45 CDP 白名单 + 写分类 + 20 错误码。", {}),
    ("coze_browser_aria_catalog", coze_browser_aria_catalog,
     "Coze 浏览器注入式 aria 语义引擎模型 (参考 injected.js): 快照模式 default|ai|"
     "codegen|autoexpect + AriaNode 字段 + [ref=eN] 令牌。", {}),
    ("coze_browser_recorder_catalog", coze_browser_recorder_catalog,
     "Coze 浏览器录制器动作 wire 协议模型 (参考 recorder-injected.js): 9 模式机 + "
     "12 动作 wire 键 + 委托协议。", {}),
    ("coze_browser_runtime_version", coze_browser_runtime_version,
     "Coze 浏览器语义运行时协议版本 (参考 worker.js): v3.0.0 + 文件探测。", {}),
]


class CozeBrowserProtocolPlugin(Plugin):
    """参考 Coze 浏览器语义运行时协议面 (RPC v3.0.0 + aria + recorder)。"""

    name = "deep_integration.coze_browser_protocol"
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
                handler=handler, group="coze_browser_protocol",
            ))


__all__ = [
    "CozeBrowserProtocolPlugin",
    "coze_browser_protocol_catalog", "coze_browser_aria_catalog",
    "coze_browser_recorder_catalog", "coze_browser_runtime_version",
]
