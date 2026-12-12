"""深度融入 - Trae 飞书/微信 IM 机器人桥 (参考 cloudide.icube-im-bridge)。

能力参考: ``F:\\Trae CN\\resources\\app\\extensions\\cloudide.icube-im-bridge\\
{dist/extension.js, dist/bridges/feishu-bridge-process.cjs (2.5MB),
dist/bridges/wx-bridge-process.cjs, package.json}``。

能力面 (均只读目录, 离线可用):
1. **飞书 (Lark OpenAPI)**: ``open-apis/im/v1/messages`` (POST), 事件
   ``bot_p2p_chat_entered_v1`` / ``application.bot.menu_v6`` / ``card.action.trigger`` /
   ``im.chat.access_event``; 另见 acs/v1 + admin/v1 端点组。
2. **微信 (iLink ``openclaw-weixin``)**: 斜杠命令 ``/echo`` ``/toggle-debug`` ``/clear``。
3. **命令面**: ``icube.imBridge.feishu|wx.{login,stop,reply,replyCard,push,unbind,
   streamStart,streamUpdate,streamEnd,streamAbort,uploadFile,checkBound,pause,resume,
   interaction,updateReaction,getEvents,sessionBind.login|confirm|cancel|unbind,
   getSessionBotBinding,listSessionBotBindings,resolveSessionByAppId,getWorkspaceBot,
   getSessionBindEvents}`` + ``getEnabled``。
4. **子进程 IPC**: ``_process.send({command,payload})`` 双向桥。

工具: ``trae_im_bridge_catalog`` / ``trae_im_bridge_endpoints``。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_BRIDGE_DIR = Path(
    r"F:\Trae CN\resources\app\extensions\cloudide.icube-im-bridge\dist\bridges"
)

# 参考 extension.js 命令常量面
_BASE_COMMANDS = [
    "login", "stop", "reply", "replyCard", "push", "unbind", "streamStart",
    "streamUpdate", "streamEnd", "streamAbort", "uploadFile", "checkBound", "pause",
    "resume", "interaction", "updateReaction", "getEvents",
    "sessionBind.login", "sessionBind.confirm", "sessionBind.cancel", "sessionBind.unbind",
    "getSessionBotBinding", "listSessionBotBindings", "resolveSessionByAppId",
    "getWorkspaceBot", "getSessionBindEvents",
]

# 参考 feishu-bridge-process.cjs: 确认的 Lark 端点
_LARK_ENDPOINTS = {
    "im": ["POST open-apis/im/v1/messages", "im.chat.access_event"],
    "acs": ["open-apis/acs/v1/access_records", "open-apis/acs/v1/access_records/",
            "open-apis/acs/v1/devices", "open-apis/acs/v1/rule_external",
            "open-apis/acs/v1/rule_external/device_bind", "open-apis/acs/v1/users/",
            "open-apis/acs/v1/users", "open-apis/acs/v1/visitors",
            "open-apis/acs/v1/visitors/"],
    "admin": ["open-apis/admin/v1/admin_dept_stats", "open-apis/admin/v1/admin_user_stats",
              "open-apis/admin/v1/audit_infos", "open-apis/admin/v1/badges",
              "open-apis/admin/v1/badges/", "open-apis/admin/v1/badge_images"],
    "events": ["bot_p2p_chat_entered_v1", "application.bot.menu_v6",
               "card.action.trigger", "im.chat.access_event"],
}

_WX_BRIDGE = {
    "sdk": "openclaw-weixin (iLink)",
    "slash_commands": ["/echo", "/toggle-debug", "/clear"],
    "channel": "wx-bridge-process.cjs",
}


def _bridge_files() -> dict[str, bool]:
    return {
        "feishu": (Path(_BRIDGE_DIR) / "feishu-bridge-process.cjs").exists(),
        "wx": (Path(_BRIDGE_DIR) / "wx-bridge-process.cjs").exists(),
        "extension": (Path(_BRIDGE_DIR).parent / "extension.js").exists(),
    }


def trae_im_bridge_catalog(ctx: ToolContext) -> str:
    """Trae 飞书/微信 IM 机器人桥目录 (参考 icube-im-bridge 命令面 + 子进程桥)。"""
    return json.dumps({
        "bridge_dir": str(_BRIDGE_DIR),
        "files": _bridge_files(),
        "feishu": {"commands": [f"icube.imBridge.feishu.{c}" for c in _BASE_COMMANDS],
                   "lark": _LARK_ENDPOINTS,
                   "process": "feishu-bridge-process.cjs (子进程 IPC)"},
        "wx": {"commands": [f"icube.imBridge.wx.{c}" for c in _BASE_COMMANDS],
               "sdk": _WX_BRIDGE["sdk"],
               "slash_commands": _WX_BRIDGE["slash_commands"],
               "process": "wx-bridge-process.cjs"},
        "ipc": "_process.send({command,payload}) 双向桥",
        "session_binding": ["会话绑定 (sessionBind.*)", "工作区 bot (getWorkspaceBot)",
                            "按 appId 解析 (resolveSessionByAppId)"],
    }, ensure_ascii=False, indent=2)


def trae_im_bridge_endpoints(ctx: ToolContext, platform: str = "") -> str:
    """查询 Trae IM 桥某平台的端点/命令面 (参考 icube-im-bridge)。"""
    platform = (platform or "").lower()
    if platform and platform not in ("feishu", "wx"):
        return "[错误] platform 仅支持 feishu|wx。"
    result: dict[str, object] = {}
    if platform in ("", "feishu"):
        result["feishu"] = {"commands": [f"icube.imBridge.feishu.{c}" for c in _BASE_COMMANDS],
                            "lark": _LARK_ENDPOINTS}
    if platform in ("", "wx"):
        result["wx"] = {"commands": [f"icube.imBridge.wx.{c}" for c in _BASE_COMMANDS],
                        "sdk": _WX_BRIDGE["sdk"],
                        "slash_commands": _WX_BRIDGE["slash_commands"]}
    return json.dumps(result, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("trae_im_bridge_catalog", trae_im_bridge_catalog,
     "Trae 飞书/微信 IM 机器人桥目录 (参考 icube-im-bridge: feishu Lark OpenAPI + "
     "wx iLink + 子进程 IPC + 会话绑定)。", {}),
    ("trae_im_bridge_endpoints", trae_im_bridge_endpoints,
     "查询 Trae IM 桥某平台的端点/命令面 (参考 icube-im-bridge)。",
     {"platform": "feishu|wx"}),
]


class TraeImBridgePlugin(Plugin):
    """参考 Trae 飞书/微信 IM 机器人桥 (cloudide.icube-im-bridge)。"""

    name = "deep_integration.trae_im_bridge"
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
                handler=handler, group="trae_im_bridge",
            ))


__all__ = [
    "TraeImBridgePlugin",
    "trae_im_bridge_catalog", "trae_im_bridge_endpoints",
]
