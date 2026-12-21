# -*- coding: utf-8 -*-
"""岗位治理: MyContext 组织上下文 + 工具 tiering + 审批链 + 空间工牌联动。

对应缺口:
  AGENT_SYSTEM.md  「agent.yaml 只做极简解析, 没有 MyContext 式的组织上下文与岗位治理」
  BACKENDS.md      「375 工具 tiering 属于后续 backlog」
  FREEHAND.md      「组织层仍属后续范围」

设计口径与前几轮一致:
  * 工具 tier 由**显式声明的 effect schema** 派生, 未声明则 fail-closed 判最严 t3,
    不靠工具名猜(呼应 ECS 的「效应 schema 强制」)。
  * 工具继承取**交集**(上级能力不自动放宽下级); 红线继承取**并集**(上级红线向下传递)。
  * MyContext 是结构化上下文 + 一段短描述文本, 不含工作流规则(呼应 thin 档位 A1)。
  * 与 Space/KeyRing 联动是 opt-in 注入, 不修改它们的既有裁决路径。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from .schema import OrgChart, ROLE_CATALOG, TIER_NAMES

try:
    from tuan_cli.effects.parse import analyze as effect_analyze
    _HAS_EFFECTS = True
except Exception:
    _HAS_EFFECTS = False

# 效应 → 最低 tier (t0 只读 / t1 写 / t2 出网与安装 / t3 破坏性)
EFFECT_TIER = {"exec": 0, "read": 0, "write": 1, "net": 2, "persist": 2,
               "delete": 3, "privilege": 3}
VALID_EFFECTS = frozenset(EFFECT_TIER)
TIERS_BY_RISK = tuple(TIER_NAMES)


class ToolTiering:
    """工具清单 → tier 分级; 分级只认显式 effect schema, 缺声明判 t3 并报缺口。"""

    def __init__(self, declarations: dict[str, Iterable[str]] | None = None) -> None:
        self.declarations = {k: tuple(v) for k, v in (declarations or {}).items()}
        self.gaps: list[str] = []
        self.events: list[dict[str, Any]] = []

    @classmethod
    def from_spec(cls, spec: dict[str, Any]) -> "ToolTiering":
        return cls({k: v.get("effects", []) for k, v in (spec or {}).items()})

    def tier_of(self, tool: str) -> int:
        eff = self.declarations.get(tool)
        if not eff:
            if tool not in self.gaps:
                self.gaps.append(tool)
            return 3                       # fail-closed: 未声明 = 最严
        unknown = set(eff) - VALID_EFFECTS
        if unknown or getattr(self, "_opaque", False):
            return 3
        return max(EFFECT_TIER.get(e, 3) for e in eff)

    def cross_check(self, tool: str, command: str) -> dict[str, Any]:
        """用 effects.parse 对代表命令做一次交叉核对(不一致判红, 不静默采信声明)。"""
        if not _HAS_EFFECTS:
            return {"ok": True, "checked": False, "reason": "effects 不可用, 仅采信声明"}
        try:
            es = effect_analyze(command)
            kinds = {getattr(e.kind, "value", str(e.kind)) for e in es.effects}
            declared = set(self.declarations.get(tool, ()))
            opaque = bool(getattr(es, "opaque", False))
            missing = kinds - declared
            return {"ok": not opaque and not missing, "checked": True,
                    "declared": sorted(declared), "observed": sorted(kinds),
                    "underdeclared": sorted(missing), "opaque": opaque,
                    "rule": "" if (not opaque and not missing) else "ORG-T1"}
        except Exception as exc:
            return {"ok": False, "checked": True, "reason": str(exc), "rule": "ORG-T1"}

    def matrix(self) -> dict[str, dict[str, Any]]:
        return {t: {"tier": self.tier_of(t), "tier_name": TIER_NAMES[self.tier_of(t)],
                    "effects": list(self.declarations.get(t, ())),
                    "declared": t in self.declarations,
                    "policy": "未声明 -> t3 fail-closed"}
                for t in sorted(self.declarations or {})}

    def doctor(self) -> dict[str, Any]:
        m = self.matrix()
        counts = {n: sum(1 for x in m.values() if x["tier_name"] == n) for n in TIER_NAMES}
        return {"tools": len(m), "counts": counts, "gaps": sorted(self.gaps),
                "matrix": m, "effect_to_tier": EFFECT_TIER,
                "source": "注入的 effect schema 声明(代码生成, 不硬编码 375)",
                "cross_check_with_effects": _HAS_EFFECTS,
                "rule": "ORG-T1 显式 schema 与 effects.parse 交叉核对, 不一致判红",
                "events": len(self.events)}


@dataclass(frozen=True)
class MyContext:
    """给一个 agent 的「我是谁 / 能用什么 / 红线 / 找谁批」结构化上下文。"""
    agent_id: str
    policy_version: str = "org-p0-1"

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


class Governance:
    """组织层运行时: 生成 MyContext, 判工具/审批, 可选接 Space 工牌。"""

    def __init__(self, chart: OrgChart, tiering: ToolTiering | None = None,
                 space=None, vault=None) -> None:
        self.chart, self.tiering = chart, tiering or ToolTiering()
        self.space, self.vault = space, vault
        self.events: list[dict[str, Any]] = []

    # ---- MyContext --------------------------------------------------------
    def context(self, agent_id: str) -> dict[str, Any]:
        a = self.chart.agents.get(agent_id)
        if not a:
            return {"ok": False, "rule": "ORG-C0", "reason": "unknown agent"}
        chain = self.chart.chain_to_root(agent_id)
        eff = self.chart.effective_tools(agent_id,
                                        {t: v["tier"] for t, v in self.tiering.matrix().items()})
        # 红线向下传递: 并集, 不是交集
        redlines: set[str] = set(a.redlines)
        for anc in chain[1:]:
            redlines |= set(self.chart.agents[anc].redlines)
        role = ROLE_CATALOG.get(a.role, ROLE_CATALOG["custom"])
        approver = a.approval_chain[-1] if a.approval_chain else (
            chain[1] if len(chain) > 1 else "human")
        d = {
            "ok": True, "agent_id": agent_id, "policy_version": a.policy_version,
            "identity": {"name": a.name, "role": a.role, "department": a.department,
                         "role_tier": role["tier"], "can_approve": role["can_approve"]},
            "reporting_line": chain,
            "approval_chain": list(a.approval_chain), "escalates_to": approver,
            "allowed_tools": eff["effective"], "denied_by_tier": eff["denied_by_tier"],
            "declared_tools": eff["declared"],
            "redlines": sorted(redlines),
            "redline_inheritance": "并集(上级红线向下传递)",
            "tool_inheritance": "交集(上级能力不自动放宽下级)",
            "capabilities": list(a.capabilities), "context_scope": list(a.context_scope),
            "model_tier": a.model_tier, "harness_tier": a.harness_tier,
            "max_delegation_depth": a.max_delegation_depth,
            "sha256": hashlib.sha256(json.dumps(
                {"id": agent_id, "tools": eff["effective"], "redlines": sorted(redlines)},
                sort_keys=True).encode()).hexdigest()[:16],
        }
        d["descriptive_text"] = self._text(d)
        self.events.append({"kind": "mycontext", "agent": agent_id, "ts": time.time()})
        return d

    @staticmethod
    def _text(d: dict[str, Any]) -> str:
        """短描述性上下文: 只陈述事实, 不写工作流/行为规则。"""
        i = d["identity"]
        return ("You are %s (%s) in %s. Reporting line: %s. "
                "Tools available: %s. Redlines in effect: %s. "
                "Escalation goes to %s. Context scope: %s. "
                "Model tier %s, harness tier %s, policy %s." % (
                    d["agent_id"], i["role"], i["department"] or "unassigned",
                    " -> ".join(d["reporting_line"]),
                    ", ".join(d["allowed_tools"]) or "none",
                    ", ".join(d["redlines"]) or "none",
                    d["escalates_to"], ", ".join(d["context_scope"]) or "none",
                    d["model_tier"], d["harness_tier"], d["policy_version"]))

    # ---- 工具与审批裁决 ---------------------------------------------------
    def authorize_tool(self, agent_id: str, tool: str,
                       effects_declared: Iterable[str] | None = None) -> dict[str, Any]:
        c = self.context(agent_id)
        if not c.get("ok"):
            return c
        tier = self.tiering.tier_of(tool)
        cap = c["identity"]["role_tier"]
        if tool not in self.tiering.declarations:
            return {"ok": False, "rule": "ORG-T0", "reason": "工具未声明 effect schema, fail-closed"}
        if tier > cap:
            return {"ok": False, "rule": "ORG-T3",
                    "reason": "tier %s 超过角色上界 %s" % (TIER_NAMES[tier], TIER_NAMES[cap])}
        if tool not in c["allowed_tools"]:
            return {"ok": False, "rule": "ORG-T2",
                    "reason": "工具不在 MyContext 允许集合(组织层默认 deny)"}
        return {"ok": True, "agent": agent_id, "tool": tool,
                "tier": TIER_NAMES[tier], "role_tier": TIER_NAMES[cap],
                "mycontext_sha": c["sha256"]}

    def approval_for(self, agent_id: str, risk_tier: int) -> dict[str, Any]:
        a = self.chart.agents.get(agent_id)
        if not a:
            return {"ok": False, "rule": "ORG-A0", "reason": "unknown agent"}
        chain = list(a.approval_chain) or (self.chart.chain_to_root(agent_id)[1:] or ["human"])
        if chain[-1] != "human" and chain[-1] in self.chart.agents:
            chain = chain + ["human"]
        if len(chain) > a.max_delegation_depth + 1:
            return {"ok": False, "rule": "ORG-A1", "reason": "审批链超委托深度"}
        need_human = risk_tier >= 2 or not ROLE_CATALOG.get(
            a.role, ROLE_CATALOG["custom"])["can_approve"]
        return {"ok": True, "agent": agent_id, "risk_tier": risk_tier,
                "chain": chain, "human_required": need_human,
                "note": "触发≠决定: 高风险仍走人 gate(呼应 space.triggers)"}

    def link_space(self, space=None, vault=None) -> dict[str, Any]:
        """opt-in 联动: 工牌/grant 与组织层 effective_tools 取交集。"""
        self.space, self.vault = space or self.space, vault or self.vault
        if not self.space:
            return {"linked": False, "reason": "未注入 Space"}
        try:
            # IdentityPlane 无 roster(); Space.board() 才是花名册的公开入口
            board = self.space.board()
            roster = board.get("agents") or []
        except Exception as exc:
            return {"linked": False, "reason": str(exc),
                    "rule": "ORG-S0 Space 花名册不可读"}
        matches = []
        for m in roster:
            mid = str(m.get("agent_id") or m.get("id") or "")
            if mid in self.chart.agents:
                eff = self.context(mid)["allowed_tools"]
                space_tools = list(m.get("capabilities") or m.get("tools") or [])
                matches.append({"member": mid, "space_tools": space_tools,
                                "org_tools": eff,
                                "effective": sorted(set(space_tools) & set(eff))})
        return {"linked": True, "members": len(roster), "matched": matches,
                "vault_linked": bool(self.vault),
                "rule": "ORG-S1 工牌与组织层取交集, 不互相放宽"}

    def doctor(self) -> dict[str, Any]:
        ctxs = [self.context(a) for a in self.chart.agents]
        return {"policy_version": "org-p0-1",
                "chart": self.chart.doctor(),
                "tiering": self.tiering.doctor(),
                "mycontext": {"generated": len(ctxs),
                              "with_redlines": sum(1 for c in ctxs if c.get("redlines")),
                              "sample_text": ctxs[0].get("descriptive_text", "") if ctxs else ""},
                "space_linked": bool(self.space), "vault_linked": bool(self.vault),
                "rules": ["ORG-T0 schema 缺失", "ORG-T1 交叉核对", "ORG-T2 默认 deny",
                          "ORG-T3 角色上界", "ORG-A1 委托深度", "ORG-S1 工牌交集"],
                "events": len(self.events),
                "honest": "组织层是 overlay; 未改 modes/*, space/*, core/* 与默认姿态"}
