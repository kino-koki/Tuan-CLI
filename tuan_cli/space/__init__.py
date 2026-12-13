# -*- coding: utf-8 -*-
"""协作空间 (Space) —— 多智能体系统从「黑板」到「空间」的地基。

把《优化.docx》里方案 A+E 的核心落成 opt-in 包 ``tuan_cli/space``:

    方案 A  SpaceDB    SQLite WAL, 六张主表 + 黑板/消息/冲突/触发器/共创表,
                       跨进程锁 + 重启可恢复 + CLI/Web 并发写
    方案 E  protocol   recipient 真路由 + 死信队列 + 全量消息 + trace_id
            conflict   三方合并, 失败进人工仲裁队列, 两版都保留
    方案 B  identity   agent.yaml 工牌 + 规则号授权 + human 可 @/可打断
    方案 C  triggers   事件订阅/幂等/「触发≠决定」/复用现有效应层
    方案 D  cocreate   region 注解 → patch → 合并 → 预览 → 人确认 → 回滚

不改 core/swarm.py、core/collaboration_protocol.py、core/orchestrator.py 的
既有裁决路径; 不碰 API 契约快照 / README 数字 / 十语种 key 三条资产。
"""
from __future__ import annotations

import os
import time
from typing import Any, Iterable

from .schema import SCHEMA_VERSION, SpaceDB
from .protocol import Message, SpaceProtocol
from .conflict import ConflictResolver
from .identity import AgentCard, IdentityPlane, POLICY_VERSION
from .triggers import TriggerRegistry
from .cocreate import CoCreate

try:                                     # 复用 ECS 做任务执行的后果判定
    from tuan_cli.ecs import ECS as _ECS
    _HAS_ECS = True
except Exception:                        # pragma: no cover
    _HAS_ECS = False

TASK_STATES = ("assigned", "running", "done", "accepted", "failed")


class Space:
    """统一入口: 空间 + 花名册 + 工牌 + 协议 + 冲突 + 触发器 + 共创。"""

    def __init__(self, name: str = "default", db_path: str | os.PathLike = ":memory:",
                 space_id: str | None = None) -> None:
        self.db = SpaceDB(db_path)
        if space_id:
            self.sid = self.db.create_space(name, space_id)
        else:
            # 重启语义: 同名空间已存在则复用其 id, 否则新建。
            # 否则每次构造都生成新 space_id, 黑板/花名册/消息全部读不到。
            old = self.db.one("SELECT id FROM space WHERE name=? ORDER BY created LIMIT 1", (name,))
            self.sid = old["id"] if old else self.db.create_space(name)
        self.proto = SpaceProtocol(self.db, self.sid)
        self.conflicts = ConflictResolver(self.db, self.sid, self.proto)
        self.identity = IdentityPlane(self.db, self.sid, self.proto)
        self.triggers = TriggerRegistry(self.db, self.sid)
        self.cocreate = CoCreate(self.db, self.sid)
        # 协调者是真花名册成员(role=system), 不是「从消息里猜出来的」,
        # 也不该让 worker 回给它的 status 变成死信。
        self.proto.add_member("coordinator", "Coordinator", "system")
        self.ecs = _ECS(session=self.sid) if _HAS_ECS else None
        if self.ecs:
            self.ecs.register_tool("shell", ["command"],
                                   ["exec", "read", "write", "delete", "net", "persist"])

    # ---- 花名册与工牌 ----------------------------------------------------
    def add_member(self, member_id: str, name: str, role: str = "agent") -> None:
        self.proto.add_member(member_id, name, role)

    def enroll(self, agent_id: str, card: AgentCard) -> None:
        self.identity.enroll(agent_id, card)

    # ---- 任务全链路: 指派 -> 执行 -> 验收, 一条 trace_id 串到底 ------------
    def assign(self, task_id: str, title: str, assignee: str,
               depends: Iterable[str] = (), acceptance: str = "",
               trace_id: str = "") -> dict[str, Any]:
        """成员来自 member 表, 不再「谁说过话谁就是成员」。"""
        if not self.db.one("SELECT id FROM member WHERE space_id=? AND id=?", (self.sid, assignee)):
            return {"ok": False, "reason": "assignee 不在花名册"}
        tr = trace_id or self.db.uid("tr-")
        with self.db.tx():
            self.db.c.execute(
                "INSERT OR REPLACE INTO task(space_id,id,title,assignee,state,depends,"
                "trace_id,acceptance,created,updated) VALUES(?,?,?,?,'assigned',?,?,?,?,?)",
                (self.sid, task_id, title, assignee,
                 __import__("json").dumps(list(depends)), tr, acceptance, time.time(), time.time()))
            self.db.emit(self.sid, "task.assigned",
                         {"id": task_id, "assignee": assignee, "trace_id": tr})
        self.proto.send(Message(msg_type="request", sender="coordinator",
                               recipient=assignee, key=task_id, value=title,
                               trace_id=tr, policy_version=POLICY_VERSION))
        return {"ok": True, "task_id": task_id, "trace_id": tr}

    def execute(self, task_id: str, command: str = "",
                provider: str = "", tool: str = "", target: str = "") -> dict[str, Any]:
        """执行前: 工牌授权 + ECS 效应判定(若可用) + 协议状态消息。"""
        t = self.db.one("SELECT * FROM task WHERE space_id=? AND id=?", (self.sid, task_id))
        if not t:
            return {"ok": False, "reason": "task not found"}
        auth = self.identity.authorize(t["assignee"], t["assignee"], provider, tool, target)
        if not auth["ok"]:
            self.proto.send(Message(msg_type="error", sender="policy",
                                   recipient=t["assignee"], key=task_id,
                                   value=auth.get("rule", "") + " " + auth.get("reason", ""),
                                   trace_id=t["trace_id"], policy_version=POLICY_VERSION))
            return {"ok": False, "stage": "authorize", "verdict": auth,
                    "trace_id": t["trace_id"]}
        ecs_v = None
        if self.ecs and command:
            ecs_v = self.ecs.submit("shell", {"command": command})
            if ecs_v.action.value in ("deny",):
                return {"ok": False, "stage": "ecs",
                        "verdict": ecs_v.action.value, "trace_id": t["trace_id"]}
        with self.db.tx():
            self.db.c.execute("UPDATE task SET state='running',updated=? WHERE space_id=? AND id=?",
                              (time.time(), self.sid, task_id))
        self.proto.send(Message(msg_type="status", sender=t["assignee"],
                               recipient="coordinator", key=task_id, value="running",
                               trace_id=t["trace_id"], agent_id=t["assignee"],
                               policy_version=POLICY_VERSION))
        return {"ok": True, "stage": "running", "trace_id": t["trace_id"],
                "ecs": ecs_v.action.value if ecs_v else None,
                "policy_version": POLICY_VERSION}

    def accept(self, task_id: str, acceptor: str = "human",
               passed: bool = True, note: str = "") -> dict[str, Any]:
        """人验收(不只是 approve/deny 的命令级粒度)。"""
        t = self.db.one("SELECT * FROM task WHERE space_id=? AND id=?", (self.sid, task_id))
        if not t:
            return {"ok": False, "reason": "task not found"}
        state = "accepted" if passed else "failed"
        with self.db.tx():
            self.db.c.execute("UPDATE task SET state=?,updated=? WHERE space_id=? AND id=?",
                              (state, time.time(), self.sid, task_id))
            self.db.emit(self.sid, "task.accepted",
                         {"id": task_id, "by": acceptor, "state": state,
                          "trace_id": t["trace_id"]})
        self.proto.send(Message(msg_type="feedback", sender=acceptor,
                               recipient=t["assignee"], key=task_id,
                               value=note or state, trace_id=t["trace_id"]))
        return {"ok": True, "state": state, "trace_id": t["trace_id"], "acceptor": acceptor}

    def trace(self, trace_id: str) -> dict[str, Any]:
        """一条任务从指派→执行→验收全链路可追溯。"""
        return {"trace_id": trace_id,
                "tasks": self.db.all("SELECT * FROM task WHERE space_id=? AND trace_id=?",
                                     (self.sid, trace_id)),
                "messages": self.proto.messages(trace_id),
                "audit": [r for r in self.db.all(
                    "SELECT * FROM audit WHERE space_id=? ORDER BY seq", (self.sid,))
                    if trace_id in r["payload"]]}

    # ---- 看板 / 体检 -----------------------------------------------------
    def board(self) -> dict[str, Any]:
        return {
            "space_id": self.sid, "schema": SCHEMA_VERSION,
            "roster": self.proto.roster(),
            "agents": [{**r, "capabilities": __import__("json").loads(r["capabilities"]),
                        "data_scope": __import__("json").loads(r["data_scope"]),
                        "budget": __import__("json").loads(r["budget"])}
                       for r in self.db.all("SELECT * FROM agent WHERE space_id=?", (self.sid,))],
            "tasks": self.db.all("SELECT * FROM task WHERE space_id=? ORDER BY created", (self.sid,)),
            "threads": self.db.all("SELECT * FROM thread WHERE space_id=? ORDER BY created", (self.sid,)),
            "kb": self.proto.kb_all(),
            "conflicts": self.conflicts.conflicts(),
            "arbitration": self.conflicts.queue(),
            "dead_letters": self.proto.dead_letters(),
            "triggers": self.triggers.records(),
            "messages": len(self.proto.messages()),
        }

    def doctor(self) -> dict[str, Any]:
        b = self.board()
        return {"schema": SCHEMA_VERSION, "space_id": self.sid,
                "storage": self.db.doctor(self.sid),
                "planes": {"capability": "identity(工牌+规则号)",
                           "communication": "protocol(真路由+全量消息)",
                           "conflict": "3way-merge+arbitration",
                           "scheduling": "task(指派/执行/验收)",
                           "triggers": "event+idempotent+human-gate",
                           "cocreate": "region→patch→preview→apply→rollback"},
                "counts": {"members": len(b["roster"]), "agents": len(b["agents"]),
                           "tasks": len(b["tasks"]), "messages": b["messages"],
                           "conflicts": len(b["conflicts"]),
                           "arbitration": len(b["arbitration"]),
                           "dead_letters": len(b["dead_letters"]),
                           "trigger_fires": len(b["triggers"])},
                "ecs_linked": bool(self.ecs),
                "honest_boundary": "Orchestrator 的 DAG/恢复语义未重写; "
                                   "TeamGroup(共享凭证)与 Space(协作)语义未合并, "
                                   "建议后续把 TeamGroup 更名 Vault/KeyRing; "
                                   "Office 区域定位未实现",
                "unchanged_assets": ["API 契约快照", "README 数字机器生成+CI 校验", "十语种 key 零漂移门禁"]}


__all__ = ["Space", "SpaceDB", "SpaceProtocol", "Message", "ConflictResolver",
           "IdentityPlane", "AgentCard", "TriggerRegistry", "CoCreate", "SCHEMA_VERSION"]
