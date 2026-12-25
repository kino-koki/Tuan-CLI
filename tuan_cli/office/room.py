# -*- coding: utf-8 -*-
"""协作空间 / 工作群 —— 多人与数字员工在同一空间共同推进项目。

对齐千问办公 2.0「协作」的本地等价能力:
  - 人 + 数字员工组成花名册 (SpaceProtocol.member, 不再靠消息猜成员)
  - 多个会话并行 (Vault.sessions / of_thread)
  - @定向消息 (SpaceProtocol.resolve_recipients 真路由, 不解析文本前缀)
  - 任务管理与指派 (TeamRuntime.open_run/next_wave/assign)
  - 梳理进展 / 总结共识 / 创建并跟进待办 (确定性汇总, 不调模型、不臆造)
  - 关联信息源上下文 (SourceHub.context_block)

不含 IM 实时群连接 / 云端常驻执行, 见 CLOUD_EXCLUDED。
"""
from __future__ import annotations

import json
import time
from typing import Any, Iterable

from tuan_cli.space.protocol import Message
from tuan_cli.space.team import TeamRuntime

POLICY = "office-room-p1"


class Room:
    """一个协作空间 = Space + TeamRuntime + 消息路由 + 会话。"""

    def __init__(self, space: Any, sources: Any, vault: Any,
                 name: str = "") -> None:
        self.space, self.sources, self.vault = space, sources, vault
        self.db, self.sid = space.db, space.sid
        self.name = name or space.db.one("SELECT name FROM space WHERE id=?", (space.sid,))["name"]
        self.team = TeamRuntime(space)

    # ---- 花名册 ----------------------------------------------------------
    def join(self, member_id: str, name: str, role: str = "human",
             digital: bool = False) -> dict[str, Any]:
        self.space.add_member(member_id, name, role)
        with self.db.tx():
            self.db.c.execute("INSERT OR REPLACE INTO of_member"
                              "(space_id,member_id,digital,joined) VALUES(?,?,?,?)",
                              (self.sid, member_id, int(digital), time.time()))
            self.db.emit(self.sid, "office.member_joined",
                         {"id": member_id, "role": role, "digital": digital})
        return {"ok": True, "member_id": member_id, "digital": digital}

    def members(self) -> list[dict[str, Any]]:
        digi = {r["member_id"]: r["digital"] for r in
                self.db.all("SELECT * FROM of_member WHERE space_id=?", (self.sid,))}
        return [{**m, "digital": bool(digi.get(m["id"], 0))}
                for m in self.space.proto.roster()]

    # ---- 会话 / 消息 ------------------------------------------------------
    def parallel_sessions(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = self.vault.sessions()
        return rows

    def new_session(self, topic: str, doc_ids: Iterable[str] = (),
                    owner: str = "human") -> dict[str, Any]:
        out: dict[str, Any] = self.vault.start_thread(topic, doc_ids, owner)
        return out

    def post(self, sender: str, text: str, recipient: str = "*",
             priority: str = "normal", trace_id: str = "") -> dict[str, Any]:
        """@定向走真路由; recipient 可为 id / role:xxx / '*'。"""
        m = Message(msg_type="status", sender=sender, recipient=recipient,
                    key="room:chat", value=text, priority=priority,
                    trace_id=trace_id or self.db.uid("tr-"), policy_version=POLICY)
        out = self.space.proto.send(m)
        return {**out, "targets": out.get("delivered", []),
                "note": "recipient 由花名册解析, 不从 value 文本猜"}

    def mention(self, sender: str, text: str, target: str,
                trace_id: str = "") -> dict[str, Any]:
        """群内 @ 某人/某数字员工 -> 定向投递(首批触发场景之一)。"""
        return self.post(sender, text, recipient=target, priority="high", trace_id=trace_id)

    def inbox(self, member_id: str, since_seq: int = 0) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = self.space.proto.inbox(member_id, since_seq)
        return rows

    # ---- 任务 ------------------------------------------------------------
    def open_run(self, goal: str, tasks: Iterable[dict[str, Any]],
                 run_id: str = "") -> dict[str, Any]:
        return self.team.open_run(goal, tasks, run_id)

    def next_wave(self, run_id: str) -> dict[str, Any]:
        return self.team.next_wave(run_id).to_dict()

    def complete(self, run_id: str, wave: int,
                 results: dict[str, str] | None = None) -> dict[str, Any]:
        return self.team.complete_wave(run_id, wave, results)

    def resume(self, run_id: str) -> dict[str, Any]:
        return self.team.resume(run_id)

    def digest(self, run_id: str = "") -> dict[str, Any]:
        """梳理进展 / 共识 / 待办 —— 确定性汇总, 每条都带来源 seq 或 task id。"""
        msgs = self.db.all("SELECT seq,sender,recipient,value,timestamp FROM message "
                           "WHERE space_id=? AND key='room:chat' ORDER BY seq", (self.sid,))
        tasks = self.db.all("SELECT * FROM task WHERE space_id=? ORDER BY created", (self.sid,))
        waves = self.db.all("SELECT * FROM team_wave WHERE space_id=? ORDER BY wave", (self.sid,))
        if run_id:
            waves = [w for w in waves if w["run_id"] == run_id]
        progress = [{"source": "msg#%s" % m["seq"], "by": m["sender"],
                     "text": m["value"][:200]} for m in msgs[-20:]]
        todos = [{"source": "task:" + t["id"], "title": t["title"],
                  "assignee": t["assignee"], "state": t["state"]}
                 for t in tasks if t["state"] not in ("done", "accepted")]
        consensus = [{"source": "task:" + t["id"], "text": t["title"],
                      "acceptor": "human", "state": t["state"]}
                     for t in tasks if t["state"] == "accepted"]
        with self.db.tx():
            self.db.emit(self.sid, "office.digest",
                         {"progress": len(progress), "todos": len(todos),
                          "consensus": len(consensus), "run": run_id})
        return {"policy": POLICY, "space": self.name,
                "context": self.sources.context_block()[:1500],
                "progress": progress, "consensus": consensus, "todos": todos,
                "waves": [{"wave": w["wave"], "task": w["task_id"], "state": w["state"]}
                          for w in waves],
                "note": "确定性汇总(消息/任务表), 不调模型、不臆造结论; 每条带来源"}

    def doctor(self) -> dict[str, Any]:
        return {"policy": POLICY, "name": self.name,
                "members": len(self.members()),
                "digital_workers": sum(1 for m in self.members() if m["digital"]),
                "parallel_sessions": len(self.parallel_sessions()),
                "linked_sources": len(self.sources.list_sources()),
                "messages": len(self.space.proto.messages()),
                "runs": self.team.doctor()["runs"],
                "im_realtime": "excluded (cloud required)"}


__all__ = ["Room", "POLICY"]
