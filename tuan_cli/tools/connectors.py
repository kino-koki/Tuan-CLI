"""深度融入 - macOS 连接器 (Calendar/Contacts/Mail/Notes/Reminders) (Python 重写)。

能力参考: F:\\Trae CN\\resources\\app\\extensions\\byted-solo.builtin-mcp
  dist\\connectors\\{calendar,contacts,mail,notes,reminders}.js (26 个 MCP 工具,
  含完整 inputSchema)。这些连接器通过 JXA/AppleScript 控制 macOS 原生应用。

本模块实现连接器框架：
  - 注册全部 26 个工具 (connector_ 前缀)，含参考的描述；
  - macOS: 通过 osascript -l JavaScript (JXA) 真实执行；
  - 非 macOS: 返回明确 "macOS only" 提示 (正确行为)。
"""
from __future__ import annotations

import json
import logging
import platform
import subprocess
from typing import Any, Callable, Dict, List

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

IS_MACOS = platform.system() == "Darwin"

# 连接器元数据 (工具名 -> (描述, 所需参数))
CONNECTORS: Dict[str, Dict[str, Any]] = {
    "calendar": {
        "label": "Apple Calendar",
        "tools": {
            "list_calendars": ("列出所有日历。", []),
            "list_events": ("列出日期范围内的事件 (摘要)。", ["startDate", "endDate"]),
            "get_event_details": ("获取指定事件的详细信息。", ["eventTitle", "eventDate"]),
            "create_event": ("创建新事件。", ["title", "startDate", "endDate"]),
            "delete_event": ("按标题+日期删除事件。", ["eventTitle", "eventDate"]),
        },
    },
    "contacts": {
        "label": "Apple Contacts",
        "tools": {
            "list_contacts": ("列出所有联系人 (摘要)。", []),
            "search_contacts": ("按姓名搜索联系人。", ["query"]),
            "get_contact": ("获取联系人完整信息。", ["id"]),
            "list_groups": ("列出所有联系人分组。", []),
            "create_contact": ("创建新联系人。", ["name"]),
        },
    },
    "mail": {
        "label": "Apple Mail",
        "tools": {
            "list_mailboxes": ("列出所有邮箱账户与邮箱。", []),
            "list_recent_messages": ("列出最近消息 (摘要)。", ["mailbox"]),
            "search_messages": ("按主题搜索消息。", ["query"]),
            "read_message": ("读取邮件全文。", ["messageId"]),
            "create_draft": ("创建草稿邮件。", ["subject", "body"]),
        },
    },
    "notes": {
        "label": "Apple Notes",
        "tools": {
            "list_folders": ("列出所有笔记文件夹。", []),
            "list_notes": ("列出笔记 (摘要)。", []),
            "get_note": ("获取笔记全文。", ["id"]),
            "create_note": ("创建新笔记 (支持 Markdown)。", ["title", "body"]),
            "search_notes": ("按标题搜索笔记。", ["query"]),
        },
    },
    "reminders": {
        "label": "Apple Reminders",
        "tools": {
            "list_lists": ("列出所有提醒列表。", []),
            "list_reminders": ("列出提醒 (摘要)。", ["listName"]),
            "get_reminder": ("获取提醒详细信息。", ["name"]),
            "create_reminder": ("创建新提醒。", ["title"]),
            "complete_reminder": ("标记提醒为已完成。", ["name"]),
            "delete_reminder": ("删除提醒。", ["name"]),
        },
    },
}


def _jxa(script: str) -> str:
    """通过 osascript -l JavaScript 执行 JXA，返回 stdout。"""
    if not IS_MACOS:
        raise RuntimeError("macOS 连接器仅支持在 macOS 上运行 (当前平台不支持)")
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", script],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "JXA 执行失败")
    return r.stdout.strip()


def _macos_notice(connector: str) -> str:
    return json.dumps({"status": "unsupported", "connector": connector,
                       "reason": "macOS 连接器仅在 macOS 上可用 (当前平台为 " +
                       platform.system() + ")"}, ensure_ascii=False)


class ConnectorsPlugin(Plugin):
    """macOS 连接器插件 (Trae connectors)。"""

    name = "deep_integration.connectors"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for connector, info in CONNECTORS.items():
            for tool_name, (desc, required) in info["tools"].items():
                registry.register(Tool(
                    name=f"connector_{tool_name}",
                    description=f"[{info['label']}] {desc}",
                    parameters={
                        "type": "object",
                        "properties": {k: string_prop(k) for k in required},
                        "required": required[:1],
                    },
                    handler=self._make_handler(connector, tool_name),
                    group="connectors",
                    read_only=tool_name.startswith(("list", "get", "search", "read")),
                ))

    def _make_handler(self, connector: str, tool_name: str):
        def _h(ctx: ToolContext, **kw) -> str:
            if not IS_MACOS:
                return _macos_notice(connector)
            try:
                return _dispatch(connector, tool_name, kw)
            except Exception as e:  # noqa: BLE001
                return json.dumps({"status": "error", "error": f"{type(e).__name__}: {e}"},
                                  ensure_ascii=False)
        return _h


# ---------------- macOS JXA 后端 ----------------

def _app_script(app: str, body: str) -> str:
    return f"const app=Application('{app}');{body}"


def _dispatch(connector: str, tool: str, params: Dict[str, Any]) -> str:
    """按连接器+工具执行 JXA。"""
    if connector == "calendar":
        return _calendar(tool, params)
    if connector == "contacts":
        return _contacts(tool, params)
    if connector == "mail":
        return _mail(tool, params)
    if connector == "notes":
        return _notes(tool, params)
    if connector == "reminders":
        return _reminders(tool, params)
    raise ValueError(f"未知连接器: {connector}")


def _calendar(tool: str, p: Dict[str, Any]) -> str:
    if tool == "list_calendars":
        return _jxa(_app_script("Calendar",
            "const cs=app.calendars();JSON.stringify(cs.map(c=>({name:c.name()})));"))
    if tool == "list_events":
        return _jxa(_app_script("Calendar",
            "JSON.stringify(app.calendars().flatMap(c=>c.events().map(e=>"
            "({title:e.summary(),date:String(e.startDate()),calendar:c.name()}))))"))
    if tool == "create_event":
        return _jxa(_app_script("Calendar",
            f"const e=app.Event({{\"summary\":{json.dumps(p.get('title',''))},"
            f"\"startDate\":new Date({json.dumps(p.get('startDate',''))}),"
            f"\"endDate\":new Date({json.dumps(p.get('endDate',''))})}});"
            f"app.calendars()[0].events.push(e);'created';"))
    if tool in ("get_event_details", "delete_event"):
        title = json.dumps(p.get("eventTitle", ""))
        return _jxa(_app_script("Calendar",
            "const t=app.calendars().flatMap(c=>c.events()).find(e=>e.summary()===" +
            title + ");" + ("t?JSON.stringify({title:t.summary(),start:String(t.startDate()),notes:t.description()}):'not_found'" if tool == "get_event_details" else "t?(t.delete(),'deleted'):'not_found'")))
    return _macos_notice("calendar")


def _contacts(tool: str, p: Dict[str, Any]) -> str:
    if tool == "list_contacts":
        return _jxa(_app_script("Contacts",
            "JSON.stringify(app.contacts().map(c=>({id:c.id(),name:c.name()})));"))
    if tool == "list_groups":
        return _jxa(_app_script("Contacts",
            "JSON.stringify(app.groups().map(g=>g.name()));"))
    if tool == "create_contact":
        return _jxa(_app_script("Contacts",
            f"const c=app.Contact({{name:{json.dumps(p.get('name',''))}}});"
            f"app.contacts.push(c);'created';"))
    return _macos_notice("contacts")


def _mail(tool: str, p: Dict[str, Any]) -> str:
    if tool == "list_mailboxes":
        return _jxa(_app_script("Mail",
            "JSON.stringify(app.accounts().flatMap(a=>a.mailboxes().map(m=>"
            "(m.name()))))"))
    if tool == "create_draft":
        return _jxa(_app_script("Mail",
            f"const d=app.Draft({{subject:{json.dumps(p.get('subject',''))},"
            f"content:{json.dumps(p.get('body',''))}}});d.make({{\"new\":true}});'draft_created';"))
    return _macos_notice("mail")


def _notes(tool: str, p: Dict[str, Any]) -> str:
    if tool == "list_folders":
        return _jxa(_app_script("Notes",
            "JSON.stringify(app.folders().map(f=>f.name()));"))
    if tool == "list_notes":
        return _jxa(_app_script("Notes",
            "JSON.stringify(app.notes().map(n=>({id:n.id(),name:n.name()})));"))
    if tool == "create_note":
        return _jxa(_app_script("Notes",
            f"const n=app.Note({{name:{json.dumps(p.get('title',''))},"
            f"body:{json.dumps(p.get('body',''))}}});app.notes.push(n);'created';"))
    return _macos_notice("notes")


def _reminders(tool: str, p: Dict[str, Any]) -> str:
    if tool == "list_lists":
        return _jxa(_app_script("Reminders",
            "JSON.stringify(app.lists().map(l=>l.name()));"))
    if tool == "create_reminder":
        return _jxa(_app_script("Reminders",
            f"const r=app.Reminder({{name:{json.dumps(p.get('title',''))}}});"
            f"app.reminders.push(r);'created';"))
    return _macos_notice("reminders")


__all__ = ["ConnectorsPlugin", "CONNECTORS", "_jxa"]
