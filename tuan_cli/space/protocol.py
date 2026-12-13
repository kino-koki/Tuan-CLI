# -*- coding: utf-8 -*-
"""协作协议修「真」(方案 E)。

对照 core/collaboration_protocol.py 的五个硬伤:
* 假路由: write() 永远 recipient="*", 靠 "[→planner]" 字符串前缀模拟 -> 本模块
  recipient 落到协议字段, 支持 agent id / role:xxx / "*" 广播, 未匹配进死信队列;
* 有损审计: 超 1 万条截到 5 千 -> 本模块 message 表全量保留;
* 内存易失: dict+Lock -> SQLite WAL, 重启可恢复;
* 消息缺身份: 每条带 agent_id + policy_version + trace_id(贯穿 planner/worker/acceptor);
* 冲突选边: 交给 conflict.py 的三方合并 + 人工仲裁队列, 不在此处处理。

消息类型沿用仓库 MessageType 的取值(result/artifact/feedback/request/dependency/
conflict/status/progress/error), 另加 mention/interrupt 支持「人作为 human 角色
可被 @、可打断」(方案 B)。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from .schema import SpaceDB, _j

MSG_TYPES = ("result", "artifact", "feedback", "request", "dependency",
             "conflict", "status", "progress", "error", "mention", "interrupt")
PRIORITIES = ("low", "normal", "high", "urgent")


@dataclass
class Message:
    msg_type: str
    sender: str
    recipient: str
    key: str = ""
    value: Any = ""
    priority: str = "normal"
    depends_on: list[str] = field(default_factory=list)
    trace_id: str = ""
    agent_id: str = ""
    policy_version: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    msg_id: str = ""
    timestamp: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        if self.msg_type not in MSG_TYPES:
            raise ValueError("unknown msg_type: %s" % self.msg_type)
        if self.priority not in PRIORITIES:
            raise ValueError("unknown priority: %s" % self.priority)
        if not self.recipient:
            raise ValueError("recipient 必填; 广播显式写 '*'")


class SpaceProtocol:
    """结构化通信, 状态全在 SQLite。"""

    def __init__(self, db: SpaceDB, space_id: str) -> None:
        self.db, self.sid = db, space_id

    # ---- 花名册: 成员来自 member 表, 不是「谁说过话谁就是成员」 ----------
    def roster(self) -> list[dict[str, Any]]:
        return self.db.all("SELECT id,name,role,status FROM member WHERE space_id=? ORDER BY joined",
                           (self.sid,))

    def add_member(self, member_id: str, name: str,
                   role: str = "agent") -> None:
        with self.db.tx():
            self.db.c.execute(
                "INSERT OR REPLACE INTO member(space_id,id,name,role,status,joined) "
                "VALUES(?,?,?,?,'active',?)", (self.sid, member_id, name, role, time.time()))
            self.db.emit(self.sid, "member.joined", {"id": member_id, "role": role})

    def resolve_recipients(self, recipient: str) -> list[str]:
        """真路由解析: 具体 id / role:xxx / 广播 '*'。绝不解析 value 内容。"""
        if recipient == "*":
            return [m["id"] for m in self.roster()]
        if recipient.startswith("role:"):
            want = recipient[5:]
            return [m["id"] for m in self.roster() if m["role"] == want]
        hit = self.db.one("SELECT id FROM member WHERE space_id=? AND id=?",
                          (self.sid, recipient))
        return [hit["id"]] if hit else []

    def subscribe(self, member_id: str, key: str) -> None:
        self.db.c.execute(
            "INSERT OR IGNORE INTO subscription(space_id,member_id,key,created) "
            "VALUES(?,?,?,?)", (self.sid, member_id, key, time.time()))

    # ---- 发送: 定向投递 + 死信 + 全量历史 -------------------------------
    def send(self, m: Message) -> dict[str, Any]:
        """返回投递结果; 未匹配接收者进死信, 不静默广播。"""
        m.msg_id = m.msg_id or self.db.uid("msg-")
        value = m.value if isinstance(m.value, str) else _j(m.value)
        targets = self.resolve_recipients(m.recipient)
        with self.db.tx():
            self.db.c.execute(
                "INSERT INTO message(space_id,msg_id,msg_type,sender,recipient,key,value,"
                "priority,depends_on,version,timestamp,trace_id,agent_id,policy_version,metadata) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (self.sid, m.msg_id, m.msg_type, m.sender, m.recipient, m.key, value,
                 m.priority, _j(m.depends_on), 0, m.timestamp, m.trace_id,
                 m.agent_id, m.policy_version, _j(m.metadata)))
            if not targets:
                dl = self.db.uid("dl-")
                self.db.c.execute(
                    "INSERT INTO dead_letter(id,space_id,msg_id,sender,recipient,reason,value,created) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (dl, self.sid, m.msg_id, m.sender, m.recipient,
                     "unmatched_recipient", value, m.timestamp))
                self.db.emit(self.sid, "message.dead_letter",
                             {"msg_id": m.msg_id, "recipient": m.recipient})
                return {"ok": False, "dead_letter": dl, "reason": "unmatched_recipient",
                        "msg_id": m.msg_id, "delivered": []}
            self.db.emit(self.sid, "message.sent",
                         {"msg_id": m.msg_id, "recipient": m.recipient,
                          "delivered": targets, "trace_id": m.trace_id})
        return {"ok": True, "msg_id": m.msg_id, "delivered": targets,
                "dead_letter": None}

    def inbox(self, member_id: str, since_seq: int = 0) -> list[dict[str, Any]]:
        """只取广播 + 定向到该成员(或其 role)的消息; 不做字符串解析。"""
        rows = self.db.all(
            "SELECT * FROM message WHERE space_id=? AND seq>? AND "
            "(recipient='*' OR recipient=? OR recipient=?) ORDER BY seq",
            (self.sid, since_seq, member_id, "role:" + self._role_of(member_id)))
        out = []
        for r in rows:
            d = dict(r)
            d["depends_on"] = _loads(d["depends_on"])
            d["metadata"] = _loads(d["metadata"])
            out.append(d)
        return out

    def _role_of(self, member_id: str) -> str:
        x = self.db.one("SELECT role FROM member WHERE space_id=? AND id=?",
                        (self.sid, member_id))
        return x["role"] if x else ""

    def messages(self, trace_id: str | None = None,
                 limit: int = 100000) -> list[dict[str, Any]]:
        sql = "SELECT * FROM message WHERE space_id=?"
        args: list[Any] = [self.sid]
        if trace_id:
            sql += " AND trace_id=?"
            args.append(trace_id)
        sql += " ORDER BY seq LIMIT ?"
        args.append(limit)
        return self.db.all(sql, args)

    def dead_letters(self) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM dead_letter WHERE space_id=? ORDER BY created", (self.sid,))

    # ---- 黑板: 读写同一张 kb 表, CAS 版本 --------------------------------
    def write(self, key: str, value: Any, by: str,
              expected_version: int | None = None) -> dict[str, Any]:
        """CAS 写。expected_version 不匹配 -> version_conflict(不丢更新)。

        同 key 异 sender 且值不同 -> 交 conflict.py 做三方合并, 协议层只登记。
        """
        v = value if isinstance(value, str) else _j(value)
        with self.db.tx():
            cur = self.db.one("SELECT * FROM kb WHERE space_id=? AND key=?", (self.sid, key))
            ver = cur["version"] if cur else 0
            if expected_version is not None and ver != expected_version:
                return {"ok": False, "reason": "version_conflict",
                        "current_version": ver, "expected": expected_version}
            if cur is None:
                self.db.c.execute(
                    "INSERT INTO kb(space_id,key,value,version,updated_by,updated_at) "
                    "VALUES(?,?,?,1,?,?)", (self.sid, key, v, by, time.time()))
            else:
                self.db.c.execute(
                    "UPDATE kb SET value=?,version=version+1,updated_by=?,updated_at=? "
                    "WHERE space_id=? AND key=?", (v, by, time.time(), self.sid, key))
            self.db.emit(self.sid, "kb.write", {"key": key, "by": by,
                                                "version": ver + 1})
        return {"ok": True, "version": ver + 1}

    def read(self, key: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM kb WHERE space_id=? AND key=?", (self.sid, key))

    def kb_all(self) -> dict[str, Any]:
        return {r["key"]: r["value"] for r in
                self.db.all("SELECT key,value FROM kb WHERE space_id=?", (self.sid,))}


def _loads(s: str) -> Any:
    import json
    try:
        return json.loads(s)
    except Exception:
        return {}
