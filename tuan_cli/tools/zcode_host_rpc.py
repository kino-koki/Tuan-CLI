"""深度融入第五轮 - ZCode host v4 RPC 协议 (参考 out/host/index.js)。

能力参考: ``F:\\Tuan-CLI\\.decompiler\\src\\zcode\\out\\host\\index.js``
(方法常量对象 ``Da`` + v4 端点全表)。

能力面 (纯目录/校验器, 可离线):
1. **v4 端点全表** (~35 个): ``v4/conversation/*`` (frame/resync/subscribe/unsubscribe/
   usage/inputPrediction/contextComposition/contextCompositionChanged/fileChanges/
   fileRewindPreview/plans/rowsRange/attachmentRead|Stat/backgroundBashOutput/
   offPeakControl/workflowRuns/workflowRunEvents/workflowRunNodeResult/
   workflowRunArtifactData|Read|Artifacts/WorkflowRunWorkspace)、
   ``v4/telemetry/*`` (event/local-ttft/model-request-metrics)、
   ``v4/cua/permission-observation``、``v4/plugin-ui/tool-result``、
   ``v4/offPeak/lifecycle``、``v4/attachment/*`` (begin/chunk/commit/abort/read/
   previewSource)、``v4/command``、``v4/commands/query``、
   ``v4/storage/sessionData/{measure,deletionPreview,deletionExecute}``、
   ``v4/sessionsIndex/reconcile``、``v4/controller/{resync,subscribe,unsubscribe}``。
2. **offPeak 生命周期状态机**: ``saturated | drained | closed``;
   {connectionId, state} / {workId}。
3. **后端 URL 常量**: ``https://open.bigmodel.cn/api/anthropic``。

工具: ``zcode_host_rpc_catalog`` / ``zcode_host_rpc_method`` /
``zcode_host_rpc_validate`` / ``zcode_host_offpeak_machine``。
"""

from __future__ import annotations

import json

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

# 参考 host/index.js Da 常量对象 (核心 RPC 方法)
_CORE_METHODS = {
    "offPeakLifecycle": "v4/offPeak/lifecycle",
    "conversationFrame": "v4/conversation/frame",
    "conversationTelemetryFact": "v4/telemetry/event",
    "localTtftFacts": "v4/telemetry/local-ttft",
    "cuaPermissionObservation": "v4/cua/permission-observation",
    "pluginUiToolResult": "v4/plugin-ui/tool-result",
    "conversationContextCompositionChanged": "v4/conversation/contextCompositionChanged",
    "modelRequestMetrics": "v4/telemetry/model-request-metrics",
}

# 参考 host/index.js v4 端点全表
_V4_ENDPOINTS = [
    # conversation
    "v4/conversation/frame", "v4/conversation/resync", "v4/conversation/subscribe",
    "v4/conversation/unsubscribe", "v4/conversation/usage",
    "v4/conversation/inputPrediction", "v4/conversation/contextComposition",
    "v4/conversation/contextCompositionChanged", "v4/conversation/fileChanges",
    "v4/conversation/fileRewindPreview", "v4/conversation/plans",
    "v4/conversation/rowsRange", "v4/conversation/attachmentRead",
    "v4/conversation/attachmentStat", "v4/conversation/backgroundBashOutput",
    "v4/conversation/offPeakControl",
    "v4/conversation/workflowRuns", "v4/conversation/workflowRunEvents",
    "v4/conversation/workflowRunNodeResult", "v4/conversation/workflowRunArtifactData",
    "v4/conversation/workflowRunArtifactRead", "v4/conversation/workflowRunArtifacts",
    "v4/conversation/workflowRunWorkspace",
    # telemetry
    "v4/telemetry/event", "v4/telemetry/local-ttft", "v4/telemetry/model-request-metrics",
    # cua / plugin-ui / offpeak
    "v4/cua/permission-observation", "v4/plugin-ui/tool-result",
    "v4/offPeak/lifecycle",
    # attachment / command / controller / storage
    "v4/attachment/begin", "v4/attachment/chunk", "v4/attachment/commit",
    "v4/attachment/abort", "v4/attachment/read", "v4/attachment/previewSource",
    "v4/command", "v4/commands/query",
    "v4/controller/resync", "v4/controller/subscribe", "v4/controller/unsubscribe",
    "v4/storage/sessionData/measure", "v4/storage/sessionData/deletionPreview",
    "v4/storage/sessionData/deletionExecute", "v4/sessionsIndex/reconcile",
    "v4/connection/flow",
]

# 参考 offPeak 生命周期状态机 (zod enum saturated|drained|closed)
_OFFPEAK_STATES = ["saturated", "drained", "closed"]
_OFFPEAK_TRANSITIONS = {
    "saturated": ["drained", "closed"],
    "drained": ["saturated", "closed"],
    "closed": ["saturated"],
}

# 参考 host/index.js 后端 URL 常量
_BACKEND_URL = "https://open.bigmodel.cn/api/anthropic"


def zcode_host_rpc_catalog(ctx: ToolContext) -> str:
    """ZCode host v4 RPC 协议目录 (参考 out/host/index.js 方法常量)。"""
    return json.dumps({
        "core_methods": _CORE_METHODS,
        "v4_endpoints": _V4_ENDPOINTS,
        "endpoint_count": len(_V4_ENDPOINTS),
        "offpeak_states": _OFFPEAK_STATES,
        "backend_url": _BACKEND_URL,
        "source": "out/host/index.js (Da 常量对象)",
    }, ensure_ascii=False, indent=2)


def zcode_host_rpc_method(ctx: ToolContext, key: str = "") -> str:
    """查询单个 host RPC 方法 (参考 Da 常量对象)。"""
    key = (key or "").strip()
    if not key:
        return json.dumps(_CORE_METHODS, ensure_ascii=False, indent=2)
    if key in _CORE_METHODS:
        return json.dumps({"key": key, "endpoint": _CORE_METHODS[key]},
                          ensure_ascii=False, indent=2)
    if key in _V4_ENDPOINTS:
        return json.dumps({"endpoint": key, "is_v4_endpoint": True},
                          ensure_ascii=False, indent=2)
    return f"[错误] 未知 RPC key/endpoint '{key}'。"


def zcode_host_rpc_validate(ctx: ToolContext, endpoint: str = "") -> str:
    """校验 v4 端点是否在白名单 (参考 host/index.js 端点表)。"""
    endpoint = (endpoint or "").strip()
    if not endpoint:
        return "[错误] 请提供 endpoint。"
    known = endpoint in _V4_ENDPOINTS or endpoint in _CORE_METHODS.values()
    return json.dumps({"endpoint": endpoint, "valid": known,
                       "known_endpoint_count": len(_V4_ENDPOINTS)},
                      ensure_ascii=False, indent=2)


def zcode_host_offpeak_machine(ctx: ToolContext, state: str = "",
                               next_state: str = "") -> str:
    """offPeak 生命周期状态机 (参考 zod enum + 转移表)。"""
    state = (state or "").strip()
    next_state = (next_state or "").strip()
    if not state:
        return json.dumps({
            "states": _OFFPEAK_STATES,
            "transitions": _OFFPEAK_TRANSITIONS,
            "initial": "saturated",
        }, ensure_ascii=False, indent=2)
    if state not in _OFFPEAK_STATES:
        return f"[错误] 未知 state '{state}' ({', '.join(_OFFPEAK_STATES)})。"
    if next_state:
        allowed = _OFFPEAK_TRANSITIONS[state]
        return json.dumps({
            "from": state, "to": next_state,
            "valid": next_state in allowed,
            "allowed": allowed,
        }, ensure_ascii=False, indent=2)
    return json.dumps({
        "state": state,
        "allowed_next": _OFFPEAK_TRANSITIONS[state],
    }, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("zcode_host_rpc_catalog", zcode_host_rpc_catalog,
     "ZCode host v4 RPC 协议目录 (参考 out/host/index.js): 8 核心方法常量 + "
     "45 v4 端点 + offPeak 状态机 + 后端 URL。", {}),
    ("zcode_host_rpc_method", zcode_host_rpc_method,
     "查询单个 host RPC 方法/端点 (参考 Da 常量对象)。",
     {"key": "RPC key (如 conversationFrame) 或 v4 endpoint"}),
    ("zcode_host_rpc_validate", zcode_host_rpc_validate,
     "校验 v4 端点是否在白名单 (参考 host/index.js 端点表)。",
     {"endpoint": "v4 endpoint (如 v4/conversation/frame)"}),
    ("zcode_host_offpeak_machine", zcode_host_offpeak_machine,
     "offPeak 生命周期状态机 (参考 zod enum saturated|drained|closed + 转移表)。",
     {"state": "当前状态 (可选)", "next_state": "目标状态 (可选)"}),
]


class ZCodeHostRpcPlugin(Plugin):
    """参考 ZCode host v4 RPC 协议 (方法常量 + offPeak 状态机)。"""

    name = "deep_integration.zcode_host_rpc"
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
                handler=handler, group="zcode_host_rpc",
            ))


__all__ = [
    "ZCodeHostRpcPlugin",
    "zcode_host_rpc_catalog", "zcode_host_rpc_method",
    "zcode_host_rpc_validate", "zcode_host_offpeak_machine",
]
