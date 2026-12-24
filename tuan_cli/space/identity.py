# -*- coding: utf-8 -*-
"""给 Agent 发「工牌」(方案 B)。

agent.yaml 声明 identity/role/capabilities/data_scope/budget/approval_policy;
把 TeamGroup 的 grant 从「成员→provider」扩成「成员→agent→provider+工具+数据域」;
每条协作消息带 agent_id + 策略版本 + trace_id(在 protocol.Message 已实现);
人作为 human 角色可被 @、可打断; 越权调用被策略拒绝并给出**规则号**。

规则号(稳定, 进审计便于事后追责):
    AGT-001 agent 未注册 / 工牌缺失
    AGT-002 member 未在该 agent 的 grant 内
    AGT-003 provider 未授权
    AGT-004 tool 不在 capabilities
    AGT-005 data_scope 越界
    AGT-006 budget 超额(单调计数)
    AGT-007 approval_policy 要求人工确认
    AGT-008 grant 已过期
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from .schema import SpaceDB
from .protocol import Message, SpaceProtocol

RULES = {
    "AGT-001": "agent 未注册 / 工牌缺失",
    "AGT-002": "member 未在该 agent 的 grant 内",
    "AGT-003": "provider 未授权",
    "AGT-004": "tool 不在 capabilities",
    "AGT-005": "data_scope 越界",
    "AGT-006": "budget 超额(单调计数)",
    "AGT-007": "approval_policy 要求人工确认",
    "AGT-008": "grant 已过期",
}
POLICY_VERSION = "agent-id-p0-1"


@dataclass(frozen=True)
class AgentCard:
    """数字员工工牌。字段与文档 agent.yaml 对齐。"""
    identity: str
    role: str
    capabilities: tuple[str, ...] = ()
    data_scope: tuple[str, ...] = ()
    budget: dict[str, int] = field(default_factory=lambda: {"tokens": 100000, "tools": 200})
    approval_policy: str = "auto"     # auto / confirm / read-only
    provider: str = ""
    model: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"identity": self.identity, "role": self.role,
                "capabilities": list(self.capabilities), "data_scope": list(self.data_scope),
                "budget": dict(self.budget), "approval_policy": self.approval_policy,
                "provider": self.provider, "model": self.model,
                "policy_version": POLICY_VERSION}

    @staticmethod
    def from_yaml(path: str | os.PathLike) -> "AgentCard":
        """读 agent.yaml。仓库有 _yaml.py 兼容层, 但工牌只需极简键, 用 JSON/键值解析。"""
        txt = open(path, encoding="utf-8").read()
        try:
            d = json.loads(txt)
        except Exception:
            d = {}
            for line in txt.splitlines():
                if ":" in line and not line.strip().startswith("#"):
                    k, v = line.split(":", 1)
                    v = v.strip().strip("'\"")
                    d[k.strip()] = [x.strip() for x in v.split(",")] if "," in v else v
        def tup(k: str) -> tuple[str, ...]:
            v = d.get(k, [])
            return tuple(v) if isinstance(v, (list, tuple)) else ((v,) if v else ())
        return AgentCard(identity=str(d.get("identity", "")), role=str(d.get("role", "worker")),
                         capabilities=tup("capabilities"), data_scope=tup("data_scope"),
                         budget=d.get("budget") if isinstance(d.get("budget"), dict) else {"tokens": 100000, "tools": 200},
                         approval_policy=str(d.get("approval_policy", "auto")),
                         provider=str(d.get("provider", "")), model=str(d.get("model", "")))


class IdentityPlane:
    def __init__(self, db: SpaceDB, space_id: str, proto: SpaceProtocol) -> None:
        self.db, self.sid, self.proto = db, space_id, proto

    def enroll(self, agent_id: str, card: AgentCard) -> None:
        with self.db.tx():
            self.db.c.execute(
                "INSERT OR REPLACE INTO agent(space_id,id,identity,role,capabilities,"
                "data_scope,budget,approval_policy,provider,model,policy_version) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (self.sid, agent_id, card.identity, card.role,
                 json.dumps(list(card.capabilities), ensure_ascii=False),
                 json.dumps(list(card.data_scope), ensure_ascii=False),
                 json.dumps(card.budget, ensure_ascii=False), card.approval_policy,
                 card.provider, card.model, POLICY_VERSION))
            self.db.emit(self.sid, "agent.enrolled", card.to_dict())

    def card(self, agent_id: str) -> AgentCard | None:
        r = self.db.one("SELECT * FROM agent WHERE space_id=? AND id=?", (self.sid, agent_id))
        if not r:
            return None
        return AgentCard(identity=r["identity"], role=r["role"],
                         capabilities=tuple(json.loads(r["capabilities"])),
                         data_scope=tuple(json.loads(r["data_scope"])),
                         budget=json.loads(r["budget"]),
                         approval_policy=r["approval_policy"],
                         provider=r["provider"] or "", model=r["model"] or "")

    def grant(self, member_id: str, agent_id: str, provider: str,
              tools: Iterable[str], data_scope: Iterable[str],
              ttl: float = 90 * 86400) -> None:
        """成员→agent→provider + 工具 + 数据域, 复用 TeamGroup 的 TTL/验签语义思路。"""
        now = time.time()
        with self.db.tx():
            self.db.c.execute(
                "INSERT OR REPLACE INTO grant(space_id,member_id,agent_id,provider,tools,"
                "data_scope,issued_at,expires) VALUES(?,?,?,?,?,?,?,?)",
                (self.sid, member_id, agent_id, provider,
                 json.dumps(sorted(set(tools)), ensure_ascii=False),
                 json.dumps(sorted(set(data_scope)), ensure_ascii=False), now, now + ttl))
            self.db.emit(self.sid, "grant.issued",
                         {"member": member_id, "agent": agent_id, "provider": provider})

    def authorize(self, member_id: str, agent_id: str, provider: str = "",
                  tool: str = "", target: str = "",
                  cost: dict[str, int] | None = None) -> dict[str, Any]:
        """越权必拒并给规则号; 通过时扣单调预算。"""
        card = self.card(agent_id)
        if card is None:
            return self._deny("AGT-001", agent_id=agent_id)
        g = self.db.one(
            "SELECT * FROM grant WHERE space_id=? AND member_id=? AND agent_id=? "
            "AND (provider=? OR provider='*') ORDER BY expires DESC LIMIT 1",
            (self.sid, member_id, agent_id, provider))
        if not g:
            return self._deny("AGT-002", agent_id=agent_id)
        if time.time() > g["expires"]:
            return self._deny("AGT-008", agent_id=agent_id)
        if provider and provider != g["provider"] and g["provider"] != "*":
            return self._deny("AGT-003", agent_id=agent_id)
        allow_tools = set(json.loads(g["tools"]))
        if tool and tool not in allow_tools:
            return self._deny("AGT-004", agent_id=agent_id, tool=tool)
        scopes = json.loads(g["data_scope"])
        if target and scopes and not any(target.startswith(s.rstrip("*")) for s in scopes):
            return self._deny("AGT-005", agent_id=agent_id, target=target)
        over = self._budget_over(agent_id, cost or {"tools": 1})
        if over:
            return self._deny("AGT-006", agent_id=agent_id, over=over)
        if card.approval_policy in ("confirm", "read-only"):
            return {"ok": False, "needs_human": True, "rule": "AGT-007",
                    "reason": RULES["AGT-007"], "agent_id": agent_id,
                    "policy_version": POLICY_VERSION}
        self._budget_commit(agent_id, cost or {"tools": 1})
        return {"ok": True, "rule": "", "agent_id": agent_id,
                "policy_version": POLICY_VERSION, "trace_fields":
                ["agent_id", "policy_version", "trace_id"]}

    def _deny(self, rule: str, **kw: Any) -> dict[str, Any]:
        d = {"ok": False, "needs_human": False, "rule": rule,
             "reason": RULES[rule], "policy_version": POLICY_VERSION}
        d.update(kw)
        with self.db.tx():
            self.db.emit(self.sid, "identity.denied", d)
        return d

    def _budget_over(self, agent_id: str, cost: dict[str, int]) -> list[str]:
        over = []
        for dim, v in cost.items():
            cur = self.db.one("SELECT used FROM budget_usage WHERE space_id=? AND agent_id=? AND dim=?",
                              (self.sid, agent_id, dim))
            card = self.card(agent_id)
            lim = card.budget.get(dim, 0) if card else 0
            if (cur["used"] if cur else 0) + v > lim:
                over.append(dim)
        return over

    def _budget_commit(self, agent_id: str, cost: dict[str, int]) -> None:
        for dim, v in cost.items():
            self.db.c.execute(
                "INSERT INTO budget_usage(space_id,agent_id,dim,used) VALUES(?,?,?,?) "
                "ON CONFLICT(space_id,agent_id,dim) DO UPDATE SET used=used+excluded.used",
                (self.sid, agent_id, dim, v))

    def budget_view(self, agent_id: str) -> dict[str, Any]:
        card = self.card(agent_id)
        used = {r["dim"]: r["used"] for r in self.db.all(
            "SELECT dim,used FROM budget_usage WHERE space_id=? AND agent_id=?", (self.sid, agent_id))}
        return {"agent_id": agent_id, "limits": card.budget if card else {},
                "used": used, "remaining": {k: max(0, v - used.get(k, 0))
                                            for k, v in (card.budget if card else {}).items()}}

    # ---- 人作为 human 角色: 可 @、可打断 ---------------------------------
    def mention(self, sender: str, human_id: str, note: str,
                trace_id: str = "") -> dict[str, Any]:
        return self.proto.send(Message(msg_type="mention", sender=sender,
                                      recipient=human_id, value=note,
                                      trace_id=trace_id, policy_version=POLICY_VERSION))

    def interrupt(self, sender: str, target: str, reason: str,
                  trace_id: str = "") -> dict[str, Any]:
        return self.proto.send(Message(msg_type="interrupt", sender=sender,
                                      recipient=target, value=reason,
                                      priority="urgent", trace_id=trace_id,
                                      policy_version=POLICY_VERSION))
