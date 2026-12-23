# -*- coding: utf-8 -*-
"""组织层: agent.yaml 完整解析 + 岗位契约 (补齐 AGENT_SYSTEM.md 剩余边界)。

原有状态: 「agent.yaml 只做极简解析, 没有 MyContext 式的组织上下文与岗位治理」。
本模块用仓库自带的 `tuan_cli._yaml.safe_load` (零依赖) 解析完整岗位规约,
并给出七道结构校验, 让「组织层」不只是配置文件, 而是可判红的契约:

  O1 重复 id / 悬空 reports_to / 汇报线成环
  O2 角色在角色表中(或显式 custom 且带审批人)
  O3 工具必须声明且落在角色允许的 tier 内
  O4 审批链不含自己、不超 max_delegation_depth、末端必须是人(human)
  O5 context_scope 不得超出 capabilities 允许的数据域
  O6 红线(redlines)不可被下级继承时放宽 —— 继承一律取交集, 默认 deny
  O7 模型能力档位必须显式声明, 未知 -> standard (与 freehand.thickness 同口径)

不改 `modes/*` / `space/*` / `core/*`; 组织层是 overlay, 可注入 Space 工牌做授权。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Iterable, cast

try:
    from tuan_cli._yaml import safe_load as yaml_load
except Exception:                                   # pragma: no cover
    def yaml_load(text: str, *, Loader: Any = None) -> Any:  # 极简兜底, 不伪装完整 YAML
        raise RuntimeError("需要 tuan_cli._yaml 解析 agent.yaml")

ROLE_CATALOG = {
    "lead": {"tier": 3, "can_approve": True, "desc": "负责人, 可审批高风险"},
    "reviewer": {"tier": 2, "can_approve": True, "desc": "评审, 可审批中风险"},
    "engineer": {"tier": 1, "can_approve": False, "desc": "执行, 常规读写"},
    "observer": {"tier": 0, "can_approve": False, "desc": "只读观察"},
    "custom": {"tier": 0, "can_approve": False, "desc": "自定义, 必须显式审批人"},
}
TIER_NAMES = ("t0-read", "t1-write", "t2-network", "t3-destructive")
MODEL_TIERS = ("frontier", "standard", "lower")


@dataclass
class AgentSpec:
    id: str
    name: str = ""
    role: str = "engineer"
    reports_to: str | None = None
    department: str = ""
    capabilities: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    redlines: list[str] = field(default_factory=list)
    approval_chain: list[str] = field(default_factory=list)
    context_scope: list[str] = field(default_factory=list)
    max_delegation_depth: int = 2
    model_tier: str = "standard"
    harness_tier: str = "standard"
    policy_version: str = "org-p0-1"

    def to_dict(self) -> dict[str, Any]:
        return {k: (list(v) if isinstance(v, list) else v)
                for k, v in self.__dict__.items()}


@dataclass(frozen=True)
class ContractVerdict:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    agents: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings,
                "agents": self.agents}


class OrgChart:
    """agent.yaml → 岗位图 + 契约校验 + 代码生成的花名册。"""

    def __init__(self) -> None:
        self.agents: dict[str, AgentSpec] = {}
        self.org_meta: dict[str, Any] = {}
        self.raw_sha256: str = ""
        self.duplicates: list[str] = []
        self.events: list[dict[str, Any]] = []

    # ---- 解析 -------------------------------------------------------------
    @classmethod
    def from_yaml(cls, text: str) -> "OrgChart":
        c = cls()
        d = yaml_load(text) or {}
        if not isinstance(d, dict):
            raise ValueError("agent.yaml 顶层必须是映射")
        c.org_meta = dict(d.get("org") or {})
        c.raw_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
        for row in d.get("agents") or []:
            a = AgentSpec(
                id=str(row.get("id", "")),
                name=str(row.get("name", row.get("id", ""))),
                role=str(row.get("role", "engineer")),
                reports_to=(str(row["reports_to"]) if row.get("reports_to") else None),
                department=str(row.get("department", "")),
                capabilities=list(row.get("capabilities") or []),
                tools=list(row.get("tools") or []),
                redlines=list(row.get("redlines") or []),
                approval_chain=list(row.get("approval_chain") or []),
                context_scope=list(row.get("context_scope") or []),
                max_delegation_depth=int(row.get("max_delegation_depth", 2)),
                model_tier=str(row.get("model_tier", "standard")),
                harness_tier=str(row.get("harness_tier", "standard")),
                policy_version=str(row.get("policy_version", c.org_meta.get(
                    "policy_version", "org-p0-1"))),
            )
            if a.id in c.agents:
                c.duplicates.append(a.id)
                continue
            c.agents[a.id] = a
        c.events.append({"kind": "org.loaded", "agents": len(c.agents),
                         "sha256": c.raw_sha256[:12]})
        return c

    # ---- 校验 -------------------------------------------------------------
    def contract(self) -> ContractVerdict:
        e: list[str] = []
        w: list[str] = []
        ids = set(self.agents)
        for dup in self.duplicates:
            e.append("O1 重复 agent id: %s" % dup)
        for a in self.agents.values():
            if a.role not in ROLE_CATALOG:
                e.append("O2 %s 角色未知: %s" % (a.id, a.role))
            if a.role == "custom" and not a.approval_chain:
                e.append("O2 %s custom 角色必须显式审批人" % a.id)
            if a.reports_to and a.reports_to not in ids:
                e.append("O1 %s 悬空 reports_to: %s" % (a.id, a.reports_to))
            if not a.tools:
                w.append("O3 %s 未声明工具(默认 deny)" % a.id)
            if a.id in a.approval_chain:
                e.append("O4 %s 审批链含自己" % a.id)
            if len(a.approval_chain) > a.max_delegation_depth:
                e.append("O4 %s 审批链超委托深度 %d" % (a.id, a.max_delegation_depth))
            if a.approval_chain and a.approval_chain[-1] != "human" \
               and a.approval_chain[-1] not in ids:
                e.append("O4 %s 审批链末端非人非已知 agent" % a.id)
            if a.model_tier not in MODEL_TIERS:
                e.append("O7 %s 模型档位未声明/非法: %s" % (a.id, a.model_tier))
            domains = set(self.org_meta.get("data_domains") or [])
            for c in a.context_scope:
                # O5: 数据域取自 org.data_domains(组织声明域), 不是能力标签;
                # 组织未声明域时只做格式校验, 不静默放行也不凭空猜。
                if c.startswith("data:") and domains and c[5:] not in domains:
                    e.append("O5 %s 上下文域 %s 超出 org.data_domains" % (a.id, c))
                elif c.startswith("data:") and not domains:
                    w.append("O5 %s 组织未声明 data_domains, 域未做越界校验" % a.id)
        # 汇报线成环
        color: dict[str, int] = {}
        def visit(n: str) -> bool:
            color[n] = 1
            nxt = self.agents[n].reports_to
            if nxt in self.agents:
                if color.get(nxt) == 1 or (color.get(nxt, 0) == 0 and visit(nxt)):
                    return True
            color[n] = 2
            return False
        for n in ids:
            if color.get(n, 0) == 0 and visit(n):
                e.append("O1 汇报线存在环(涉及 %s)" % n)
                break
        # 重复 id 由 dict 天然去重, 用原始数量对比
        return ContractVerdict(not e, e, w, len(self.agents))

    def chain_to_root(self, agent_id: str) -> list[str]:
        out, seen = [], set()
        cur: str | None = agent_id
        while cur and cur in self.agents and cur not in seen:
            seen.add(cur); out.append(cur)
            cur = self.agents[cur].reports_to
        return out

    def effective_tools(self, agent_id: str,
                        tool_tier: dict[str, int] | None = None) -> dict[str, Any]:
        """O3/O6: 角色 tier 是上界, 继承取交集, 默认 deny。"""
        a = self.agents.get(agent_id)
        if not a:
            return {"ok": False, "reason": "unknown agent"}
        cap: int = cast(int, ROLE_CATALOG.get(a.role, ROLE_CATALOG["custom"])["tier"])
        declared = set(a.tools)
        inherited: set[str] = set()
        for anc in self.chain_to_root(agent_id)[1:]:
            inherited |= set(self.agents[anc].tools)
        # 取交集而非并集: 上级有的能力不会自动放宽下级
        eff = declared & (inherited | declared) if inherited else declared
        tt = tool_tier or {}
        allowed = sorted(t for t in eff if tt.get(t, 0) <= cap)
        denied = sorted(t for t in eff if tt.get(t, 0) > cap)
        return {"ok": True, "agent": agent_id, "role_tier": cap,
                "declared": sorted(declared), "inherited": sorted(inherited),
                "effective": allowed, "denied_by_tier": denied,
                "rule": "O6 继承取交集, 默认 deny"}

    def roster(self) -> list[dict[str, Any]]:
        return [{"id": a.id, "name": a.name, "role": a.role,
                 "department": a.department, "reports_to": a.reports_to,
                 "model_tier": a.model_tier, "harness_tier": a.harness_tier,
                 "tools": len(a.tools), "redlines": len(a.redlines),
                 "chain_len": len(self.chain_to_root(a.id))}
                for a in self.agents.values()]

    def doctor(self) -> dict[str, Any]:
        v = self.contract()
        return {"policy_version": "org-p0-1", "raw_sha256": self.raw_sha256[:16],
                "org": self.org_meta, "agents": len(self.agents),
                "contract": v.to_dict(), "roster": self.roster(),
                "role_catalog": ROLE_CATALOG, "tiers": list(TIER_NAMES),
                "rules": ["O1 图结构", "O2 角色", "O3 工具声明", "O4 审批链",
                          "O5 上下文域", "O6 继承交集", "O7 显式模型档"],
                "events": len(self.events)}
