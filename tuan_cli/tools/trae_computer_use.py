"""深度融入第五轮 - Trae Computer Use MCP 工具目录 (参考 @byted-solo/computer-use-mcp)。

能力参考:
- ``F:\\Trae CN\\resources\\app\\extensions\\byted-solo.builtin-mcp\\node_modules\\
  @byted-solo\\computer-use-mcp\\dist\\chunk-SXYGOCEW.js`` (工具目录 + safety/能力)
- ``chunk-3Q2AJ3RU.js`` (element/AX + grounding + recorded-step)

能力面 (纯目录/校验器, 可离线; 实际执行依赖 Trae computer-use 原生运行时):
1. **23 工具**: click / drag / scroll / type_text / press_key / select_text /
   set_value / get_value / menu / perform_action / grounding / launch_app /
   list_apps / get_app_state / clipboard / batch / request_permissions_gui /
   verify_recorded_step / resolve_recorded_step / screenshot / check_permissions /
   open_app / get_app_state。
2. **safety 分类**: observe / mutate / launch; **requiredCapability**: element /
   menu / permissions。
3. **batch 步骤联合**: click / scroll / drag / type_text / press_key /
   perform_action / set_value / wait; delayMs 默认 50。
4. **grounding 路由**: fallback_reason enum target_not_exposed | visual_only |
   unstable_or_stale_tree | ambiguous_tree | ax_action_failed + ax_target。
5. **get_app_state 语义**: AX UI 树 + 首次全量 / 后续 no_change / diff。

工具: ``trae_computer_use_catalog`` / ``trae_computer_use_tool`` /
``trae_computer_use_safety`` / ``trae_computer_use_batch`` /
``trae_computer_use_grounding``。
"""

from __future__ import annotations

import json
from typing import Any

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

# 参考 chunk-SXYGOCEW.js: 工具目录 (23)
_TOOLS = [
    {"name": "click", "title": "Click", "safety": "mutate",
     "requiredCapability": "element"},
    {"name": "drag", "title": "Drag", "safety": "mutate",
     "requiredCapability": "element"},
    {"name": "scroll", "title": "Scroll", "safety": "mutate",
     "requiredCapability": "element"},
    {"name": "type_text", "title": "Type Text", "safety": "mutate",
     "requiredCapability": "element"},
    {"name": "press_key", "title": "Press Key", "safety": "mutate",
     "requiredCapability": "element"},
    {"name": "select_text", "title": "Select Text", "safety": "mutate",
     "requiredCapability": "element"},
    {"name": "set_value", "title": "Set Value", "safety": "mutate",
     "requiredCapability": "element"},
    {"name": "get_value", "title": "Get Value", "safety": "observe",
     "requiredCapability": "element"},
    {"name": "menu", "title": "Menu", "safety": "mutate",
     "requiredCapability": "menu"},
    {"name": "perform_action", "title": "Perform Action", "safety": "mutate",
     "requiredCapability": "element"},
    {"name": "grounding", "title": "Grounding", "safety": "observe",
     "requiredCapability": "element"},
    {"name": "launch_app", "title": "Launch App", "safety": "launch"},
    {"name": "list_apps", "title": "List Apps", "safety": "observe"},
    {"name": "get_app_state", "title": "Get App State", "safety": "observe",
     "requiredCapability": "element"},
    {"name": "clipboard", "title": "Clipboard", "safety": "observe"},
    {"name": "batch", "title": "Batch", "safety": "mutate"},
    {"name": "request_permissions_gui", "title": "Request Permissions GUI",
     "safety": "launch", "requiredCapability": "permissions"},
    {"name": "verify_recorded_step", "title": "Verify Recorded Step",
     "safety": "observe"},
    {"name": "resolve_recorded_step", "title": "Resolve Recorded Step",
     "safety": "observe"},
    {"name": "screenshot", "title": "Screenshot", "safety": "observe"},
    {"name": "check_permissions", "title": "Check Permissions", "safety": "observe"},
    {"name": "open_app", "title": "Open App", "safety": "launch"},
    {"name": "get_app_state", "title": "Get App State", "safety": "observe",
     "requiredCapability": "element"},
]

# 参考 batch 步骤联合 (L332)
_BATCH_ACTIONS = ["click", "scroll", "drag", "type_text", "press_key",
                  "perform_action", "set_value", "wait"]
_BATCH_DEFAULT_DELAY_MS = 50

# 参考 grounding 路由 (chunk-3Q2AJ3RU.js L30)
_GROUNDING_FALLBACK = ["target_not_exposed", "visual_only", "unstable_or_stale_tree",
                       "ambiguous_tree", "ax_action_failed"]
_AX_TARGET_FIELDS = ["name", "role", "match", "ancestor", "action"]
_AX_TARGET_MATCH = ["exact", "contains"]

# 参考 get_app_state 语义 (chunk-3Q2AJ3RU.js L8)
_APP_STATE_SEMANTICS = (
    "首观察返回完整 AX UI 树; 后续未变化/部分变化返回 compact no_change 或 diff 数据; "
    "需 diff 应用到前一次观察。每次交互前必须先调用一次。每个 UI 元素带 element_id。"
)

# 参考 perform_action 平台动作 (win32 uia / mac ax)
_PERFORM_ACTIONS = {
    "win32_uia": ["invoke", "set_focus", "toggle", "select", "expand", "collapse",
                  "scroll_into_view"],
    "mac_ax": ["AXPress", "AXShowMenu", "AXIncrement", "AXDecrement", "AXRaise"],
}

# 参考 locked-use 遥测事件字段
_LOCKED_USE_FIELDS = [
    "schema_version", "event_id", "event_timestamp_ms", "action", "operation_id",
    "runtime_instance_id", "generation", "session_id", "turn_id", "message_id",
    "native_version", "platform", "arch", "lock_state_before", "lock_state_after",
    "result", "duration_ms", "guardian_ready", "failure_code",
]


def _tools_by_name() -> dict[str, dict[str, Any]]:
    return {t["name"]: t for t in _TOOLS}


def trae_computer_use_catalog(ctx: ToolContext) -> str:
    """Trae Computer Use MCP 工具目录 (参考 chunk-SXYGOCEW.js: 23 工具)。"""
    return json.dumps({
        "tool_count": len(_TOOLS),
        "tools": _TOOLS,
        "safety_levels": ["observe", "mutate", "launch"],
        "capabilities": ["element", "menu", "permissions"],
        "batch": {"actions": _BATCH_ACTIONS, "default_delay_ms": _BATCH_DEFAULT_DELAY_MS},
        "grounding": {"fallback_reasons": _GROUNDING_FALLBACK,
                      "ax_target_fields": _AX_TARGET_FIELDS,
                      "ax_target_match": _AX_TARGET_MATCH},
        "app_state_semantics": _APP_STATE_SEMANTICS,
        "perform_actions": _PERFORM_ACTIONS,
        "locked_use_fields": _LOCKED_USE_FIELDS,
        "source": "@byted-solo/computer-use-mcp (dist)",
    }, ensure_ascii=False, indent=2)


def trae_computer_use_tool(ctx: ToolContext, name: str = "") -> str:
    """查询单个 Computer Use 工具 (参考工具目录)。"""
    name = (name or "").strip()
    if not name:
        return json.dumps([t["name"] for t in _TOOLS], ensure_ascii=False, indent=2)
    t = _tools_by_name().get(name)
    if not t:
        return f"[错误] 未知工具 '{name}' ({len(_TOOLS)} 个已知)。"
    return json.dumps(t, ensure_ascii=False, indent=2)


def trae_computer_use_safety(ctx: ToolContext, level: str = "") -> str:
    """按 safety 级别筛选工具 (observe/mutate/launch)。"""
    level = (level or "").strip()
    if not level:
        return json.dumps({"safety_levels": ["observe", "mutate", "launch"]},
                          ensure_ascii=False, indent=2)
    if level not in ("observe", "mutate", "launch"):
        return f"[错误] 未知级别 '{level}' (observe|mutate|launch)。"
    hits = [t for t in _TOOLS if t["safety"] == level]
    return json.dumps({"level": level, "count": len(hits),
                       "tools": [t["name"] for t in hits]}, ensure_ascii=False, indent=2)


def trae_computer_use_batch(ctx: ToolContext, action: str = "") -> str:
    """校验/列出 batch 步骤动作 (参考 L332 联合)。"""
    action = (action or "").strip()
    if not action:
        return json.dumps({"actions": _BATCH_ACTIONS,
                           "default_delay_ms": _BATCH_DEFAULT_DELAY_MS},
                          ensure_ascii=False, indent=2)
    return json.dumps({"action": action, "valid": action in _BATCH_ACTIONS,
                       "known_actions": _BATCH_ACTIONS}, ensure_ascii=False, indent=2)


def trae_computer_use_grounding(ctx: ToolContext, fallback_reason: str = "") -> str:
    """grounding 路由校验 (参考 fallback_reason 枚举 + ax_target)。"""
    reason = (fallback_reason or "").strip()
    if not reason:
        return json.dumps({"fallback_reasons": _GROUNDING_FALLBACK,
                           "ax_target_fields": _AX_TARGET_FIELDS,
                           "ax_target_match": _AX_TARGET_MATCH},
                          ensure_ascii=False, indent=2)
    return json.dumps({"fallback_reason": reason,
                       "valid": reason in _GROUNDING_FALLBACK,
                       "ax_target_required": reason != "visual_only",
                       "known": _GROUNDING_FALLBACK}, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("trae_computer_use_catalog", trae_computer_use_catalog,
     "Trae Computer Use MCP 工具目录 (参考 chunk-SXYGOCEW.js): 23 工具 + safety/capability "
     "+ batch 联合 + grounding 路由 + locked-use 遥测字段。", {}),
    ("trae_computer_use_tool", trae_computer_use_tool,
     "查询单个 Computer Use 工具 (参考工具目录)。", {"name": "工具名 (如 batch/menu)"}),
    ("trae_computer_use_safety", trae_computer_use_safety,
     "按 safety 级别筛选工具 (observe/mutate/launch)。", {"level": "observe|mutate|launch"}),
    ("trae_computer_use_batch", trae_computer_use_batch,
     "校验/列出 batch 步骤动作 (参考 L332 联合: click/scroll/drag/type_text/press_key/"
     "perform_action/set_value/wait, delayMs 默认 50)。", {"action": "batch 步骤动作"}),
    ("trae_computer_use_grounding", trae_computer_use_grounding,
     "grounding 路由校验 (参考 fallback_reason 枚举 + ax_target)。",
     {"fallback_reason": "target_not_exposed|visual_only|unstable_or_stale_tree|"
                         "ambiguous_tree|ax_action_failed"}),
]


class TraeComputerUsePlugin(Plugin):
    """参考 Trae @byted-solo/computer-use-mcp (工具目录 + AX/grounding 语义)。"""

    name = "deep_integration.trae_computer_use"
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
                handler=handler, group="trae_computer_use",
            ))


__all__ = [
    "TraeComputerUsePlugin",
    "trae_computer_use_catalog", "trae_computer_use_tool",
    "trae_computer_use_safety", "trae_computer_use_batch",
    "trae_computer_use_grounding",
]
