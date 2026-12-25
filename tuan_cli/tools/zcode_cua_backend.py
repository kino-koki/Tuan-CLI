"""深度融入 - ZCode 原生 Windows CUA 后端操作目录 (Python 重写)。

能力参考: G:\\ZCODE\\resources\\tools\\cua-helper\\
  runtime-manifest.json (包元数据) + dist/windows-helper.js (Node 助手, 1.35MB)
  + build/Release/ax_native.node (原生采集/输入加速)。

ZCode 的 computer-use 原生后端 (`@zcode/zcode-cua` v0.6.5) 是一个 broker 驱动的
Windows 助手: 通过命名管道 (WINDOWS_DEV_CONTROL_PROTOCOL = "zcode-cua-windows-dev/v1")
接收控制消息 (ready / transport_ready / error / shutdown), 并暴露一组输入/采集
操作 (method): click / double-click / hover / move / drag / scroll /
press_key_to_app / type_text_to_app / foreground_event / window_event /
ax_press / cg_event / foreground_send_input, 以及 capture (屏幕采集) 等。

`tuan_cli/tools/zcode_cua.py` 已融入「检测」(版本/平台/addon 存在性)。
本模块补充「操作目录」——把该原生后端能做的输入/采集面纯 Python 目录化,
供 Agent 决定是否走原生加速后端及其操作形状。纯静态, 无运行时依赖。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ---- 控制协议 (对齐 windows-helper.js) ----
WINDOWS_DEV_CONTROL_PROTOCOL = "zcode-cua-windows-dev/v1"
_CONTROL_MESSAGE_TYPES = ("ready", "transport_ready", "error", "shutdown")

# ---- 输入/采集操作目录 (对齐 windows-helper.js 的 method/kind) ----
_OPERATIONS: dict[str, dict[str, Any]] = {
    "click": {"family": "input", "delivery": "foreground|window",
              "params": ["point", "button", "modifiers"],
              "description": "左键点击 (默认 foreground_event, 可 window_event)"},
    "double-click": {"family": "input", "delivery": "foreground|window",
                     "params": ["point"], "description": "双击"},
    "hover": {"family": "input", "delivery": "foreground|window",
              "params": ["point"], "description": "悬停"},
    "move": {"family": "input", "delivery": "foreground",
             "params": ["point"], "description": "移动指针到点"},
    "drag": {"family": "input", "delivery": "foreground|window",
             "params": ["path", "modifiers"], "description": "拖拽 (起止路径)"},
    "scroll": {"family": "input", "delivery": "foreground|window",
               "params": ["point", "deltaX", "deltaY"], "description": "滚动"},
    "press_key_to_app": {"family": "input", "delivery": "window",
                         "params": ["key", "modifiers"],
                         "description": "按键到目标应用 (ax_press)"},
    "type_text_to_app": {"family": "input", "delivery": "window",
                         "params": ["text"], "description": "输入文本到目标应用"},
    "foreground_event": {"family": "input", "delivery": "foreground",
                         "params": ["input"], "description": "前台事件注入 (foreground_send_input)"},
    "window_event": {"family": "input", "delivery": "window",
                     "params": ["pid", "window_id", "input"],
                     "description": "窗口事件注入 (SendInput 定向)"},
    "ax_press": {"family": "input", "delivery": "ax",
                 "params": ["pid"], "description": "AX 按键注入"},
    "cg_event": {"family": "input", "delivery": "cg",
                 "params": ["point"], "description": "CG 事件注入 (跨平台兼容)"},
    "capture": {"family": "capture", "delivery": "n/a",
                "params": ["window_id", "format"], "description": "屏幕/窗口采集 (capture)"},
}

# 生命周期/阶段 kind (对齐 windows-helper.js 的 enqueue 面)。
_LIFECYCLE_KINDS = ("capture", "begin-turn", "terminal", "close",
                    "settled", "failed", "interrupted")


def _catalog() -> dict[str, Any]:
    return {
        "source": "G:\\ZCODE\\resources\\tools\\cua-helper (参考 windows-helper.js + runtime-manifest.json)",
        "package": "@zcode/zcode-cua",
        "version": "0.6.5",
        "control_protocol": WINDOWS_DEV_CONTROL_PROTOCOL,
        "control_message_types": list(_CONTROL_MESSAGE_TYPES),
        "operations": _OPERATIONS,
        "lifecycle_kinds": list(_LIFECYCLE_KINDS),
        "native_addon": "build/Release/ax_native.node",
        "entry": "dist/windows-helper.js",
    }


# ---------------------------------------------------------------- 工具面

def zcode_cua_backend_catalog(ctx: ToolContext, verbose: bool = True) -> str:
    """ZCode 原生 Windows CUA 后端操作目录 (参考 windows-helper.js): 输入/采集面。"""
    return json.dumps(_catalog(), ensure_ascii=False, indent=2 if verbose else None)


def zcode_cua_backend_operation(ctx: ToolContext, method: str = "") -> str:
    """查询 ZCode CUA 后端某个操作 (参考 method 面): 参数/投递/描述。"""
    if not method:
        return json.dumps({"methods": sorted(_OPERATIONS.keys())}, ensure_ascii=False)
    if method in _OPERATIONS:
        return json.dumps({"method": method, **_OPERATIONS[method]},
                          ensure_ascii=False, indent=2)
    return json.dumps({"found": False, "method": method,
                       "known": sorted(_OPERATIONS.keys())}, ensure_ascii=False)


def zcode_cua_backend_protocol(ctx: ToolContext, verbose: bool = True) -> str:
    """ZCode CUA 后端控制协议目录 (参考 zcode-cua-windows-dev/v1): 消息/生命周期。"""
    return json.dumps({
        "control_protocol": WINDOWS_DEV_CONTROL_PROTOCOL,
        "control_message_types": list(_CONTROL_MESSAGE_TYPES),
        "lifecycle_kinds": list(_LIFECYCLE_KINDS),
        "shutdown_semantics": "broker 经 shutdown 消息或父进程退出触发安全退出 (SIGINT/SIGTERM)",
        "ready_semantics": "助手启动成功后回 ready{socketPath,pid}, broker 经命名管道驱动",
    }, ensure_ascii=False, indent=2 if verbose else None)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("zcode_cua_backend_catalog", zcode_cua_backend_catalog,
     "ZCode 原生 Windows CUA 后端操作目录 (参考 windows-helper.js): 输入/采集 method 面。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("zcode_cua_backend_operation", zcode_cua_backend_operation,
     "ZCode CUA 后端操作查询 (参考 method 面): 查询 click/drag/capture/... 参数与投递。",
     {"method": "操作名 (click/drag/scroll/type_text_to_app/capture/...)"}),
    ("zcode_cua_backend_protocol", zcode_cua_backend_protocol,
     "ZCode CUA 后端控制协议目录 (参考 zcode-cua-windows-dev/v1): 消息/生命周期。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
]


class ZCodeCuaBackendPlugin(Plugin):
    """参考 ZCode 原生 Windows CUA 后端操作目录 (Python 重写)。"""

    name = "deep_integration.zcode_cua_backend"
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
                handler=handler, group="zcode_cua_backend",
            ))


__all__ = [
    "ZCodeCuaBackendPlugin",
    "zcode_cua_backend_catalog", "zcode_cua_backend_operation",
    "zcode_cua_backend_protocol",
]
