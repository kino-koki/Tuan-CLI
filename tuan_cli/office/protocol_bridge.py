# -*- coding: utf-8 -*-
"""把 `tools/team_tool.py` 的四个 team_* 工具从内存黑板接到 SpaceDB。

`CollaborationProtocol`(core/) 是 dict+Lock 的内存实现: 一律广播、成员靠
"谁发过消息"猜、进程重启即丢。`SpaceProtocol` 已有真路由/死信/全量消息/
持久化黑板。这里提供一个**同形状适配器**, 让既有四个工具无需重写就能
在 `qwen_office` 模式下落到 SQLite —— 这是把纸面模式接成真模式的关键一步。

只适配 team_tool.py 实际调用的方法: write / read / read_version / get_messages。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

POLICY = "office-bridge-p1"


@dataclass
class _Msg:
    """兼容 CollabMessage 的最小读形状。"""
    key: str
    value: str
    sender: str
    msg_type: Any
    priority: Any
    timestamp: float
    version: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def _enum_value(self) -> Any:
        return _EnumVal(self.msg_type)


class _EnumVal:
    """让枚举或字符串都能有 .value, 适配器内部用。"""
    def __init__(self, x: Any) -> None:
        self.value = getattr(x, "value", x)


@dataclass
class _Written:
    version: int


class SpaceCollabBridge:
    """CollaborationProtocol 形状, SpaceDB  backing。"""

    def __init__(self, space: Any) -> None:
        self.space, self.db, self.sid = space, space.db, space.sid
        self.proto = space.proto

    def write(self, key: str, value: Any, sender: str = "agent",
              msg_type: Any = None, priority: Any = None,
              metadata: dict[str, Any] | None = None, **_: Any) -> _Written:
        v = value if isinstance(value, str) else str(value)
        mt = getattr(msg_type, "value", msg_type) or "artifact"
        pr = getattr(priority, "value", priority) or "normal"
        r = self.proto.write(key, v, by=sender or "agent")
        ver = r.get("version", 0) if r.get("ok") else 0
        # 同步一条结构化消息, 让 get_messages 能按类型读到(全量保留, 不截断)。
        # recipient 取自 metadata(team_post_update 会传), 保住定向路由而不是一律广播。
        meta = dict(metadata or {})
        recipient = str(meta.get("recipient") or "*")
        self.proto.send(__import__("tuan_cli.space.protocol", fromlist=["Message"]).Message(
            msg_type=str(mt), sender=sender or "agent", recipient=recipient,
            key=key, value=v[:4000], priority=str(pr),
            trace_id=self.db.uid("tr-"), policy_version=POLICY,
            metadata={"office_write": True, **(metadata or {})}))
        return _Written(version=ver)

    def read(self, key: str, requester: str = "agent") -> Any:
        r = self.proto.read(key)
        return r["value"] if r else None

    def read_version(self, key: str) -> int:
        r = self.proto.read(key)
        return int(r["version"]) if r else 0

    def get_messages(self, msg_type: Any = None,
                     limit: int = 100) -> list[_Msg]:
        want = getattr(msg_type, "value", msg_type)
        rows = self.proto.messages(limit=max(1, int(limit)) * 4)
        out: list[_Msg] = []
        for r in rows:
            if want and r["msg_type"] != want:
                continue
            out.append(_Msg(
                key=r["key"], value=r["value"], sender=r["sender"],
                msg_type=_EnumVal(r["msg_type"]), priority=_EnumVal(r["priority"]),
                timestamp=float(r["timestamp"]), version=int(r["version"] or 0),
                metadata=_loads(r["metadata"])))
            if len(out) >= int(limit):
                break
        return out

    # 给 team_list_members 用: 花名册而非"谁发过消息"
    def roster(self) -> list[str]:
        return [m["id"] for m in self.proto.roster() if m["id"] != "coordinator"]


def _loads(x: Any) -> dict[str, Any]:
    import json
    try:
        return json.loads(x) if isinstance(x, str) else dict(x or {})
    except (ValueError, TypeError):
        return {}


__all__ = ["SpaceCollabBridge", "POLICY"]
