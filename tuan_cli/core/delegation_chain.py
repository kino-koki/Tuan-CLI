# -*- coding: utf-8 -*-
"""委托链单调收窄证明 (Delegation Monotonic Narrowing) —— 子 Agent 权限传递的可复核边界。

## 为什么这层几乎没人做成可运行闭环

多 Agent 已成标配 (Claude Code subagents / A2A / MCP / Swarm), 但「父 Agent 把
权限交给子 Agent」这一步几乎都是**隐式且不受约束**的: 子 Agent 继承父的
工具面, 甚至可以再委派、换个 prompt 就把作用域放大; A2A 的 Agent Card 描述
能力, 不证明「这条委派链上没有扩权」; MCP 的 tool 列表也无传递性约束。
于是提示注入只要骗到一个低权限子 Agent 去「再委派一次」, 就能沿链爬回高权限。

本模块把委派做成**单调、有界、可离线复核**的证明链:

* 每次 ``delegate`` 生成一张 ``DelegationGrant``: 子能力集合必须是父的**子集**
  (``⊆``), depth 严格 +1, agent_id 不得出现在祖先链 (防循环委托), 超过
  ``max_depth`` 拒绝; 每条 grant 带 ``parent`` 哈希与自身 ``digest``;
* 任何扩权 / 跨根 / 循环 / 超深 / 重放 / 篡改 / 断链都在 ``verify_chain`` 里
  判红, 且判据只用 stdlib 可重算的 sha256 + 集合包含, 不信任 harness;
* ``export_chain`` / ``load_chain`` 产出 JSONL, 第三方可离线复核
  「最深那层到底被收窄到什么程度」;
* 与 :mod:`capability_lease` 的租约作用域正交: 这里管**能力集合的传递**,
  租约管**单次授权的寿命**。

诚实边界:
* 证明的是「委派账本没被静默改写」, 不证明子 Agent 运行时没绕开账本;
  真执行仍须过原安全流水线与统一入口 (本模块不新增进程出口);
* 能力名是字符串标识, 集合语义为精确匹配, 不做模式/路径推理;
* 纯内存账本, 不跨进程继承, 不联网, 不执行子进程。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Iterable

__all__ = ["DelegationGrant", "DelegationDenial", "DelegationLedger",
           "verify_chain", "export_chain", "load_chain"]


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _caps(items: Iterable[str] | None) -> frozenset[str]:
    return frozenset(str(x).strip() for x in (items or ()) if str(x).strip())


@dataclass(frozen=True)
class DelegationGrant:
    agent_id: str
    capabilities: frozenset[str]
    depth: int
    parent: str
    purpose: str = ""
    seq: int = 0
    digest: str = ""

    def body(self) -> dict[str, Any]:
        return {"agent_id": self.agent_id, "capabilities": sorted(self.capabilities),
                "depth": self.depth, "parent": self.parent, "purpose": self.purpose,
                "seq": self.seq}

    def sealed(self) -> "DelegationGrant":
        d = _sha(_canon(self.body()))
        return DelegationGrant(agent_id=self.agent_id, capabilities=self.capabilities,
                               depth=self.depth, parent=self.parent,
                               purpose=self.purpose, seq=self.seq, digest=d)


@dataclass(frozen=True)
class DelegationDenial:
    reason: str
    agent_id: str = ""
    offending: tuple[str, ...] = ()

    def body(self) -> dict[str, Any]:
        return {"reason": self.reason, "agent_id": self.agent_id,
                "offending": list(self.offending)}


class DelegationLedger:
    """单一委派出口: 根授权 → 逐层收窄 → 哈希链 → 离线复核。"""

    def __init__(self, *, max_depth: int = 4) -> None:
        self._max_depth = int(max_depth)
        self._grants: list[DelegationGrant] = []
        self._by_digest: dict[str, DelegationGrant] = {}
        self._denials: list[DelegationDenial] = []

    @property
    def denials(self) -> list[DelegationDenial]:
        return list(self._denials)

    def _deny(self, reason: str, agent_id: str = "",
              offending: Iterable[str] = ()) -> DelegationDenial:
        d = DelegationDenial(reason, agent_id, tuple(sorted(offending)))
        self._denials.append(d)
        return d

    def root(self, capabilities: Iterable[str], *, agent_id: str = "root",
             purpose: str = "session root") -> DelegationGrant:
        g = DelegationGrant(agent_id=agent_id, capabilities=_caps(capabilities),
                            depth=0, parent="", purpose=purpose, seq=0).sealed()
        self._grants.append(g)
        self._by_digest[g.digest] = g
        return g

    def delegate(self, parent_digest: str, capabilities: Iterable[str], *,
                 agent_id: str, purpose: str = "") -> DelegationGrant | DelegationDenial:
        parent = self._by_digest.get(parent_digest)
        if parent is None:
            return self._deny("unknown parent digest (forged or replayed)", agent_id)
        want = _caps(capabilities)
        extra = want - parent.capabilities
        if extra:
            return self._deny("capability escalation: child not subset of parent",
                              agent_id, extra)
        if parent.depth + 1 > self._max_depth:
            return self._deny("max delegation depth exceeded", agent_id)
        # 祖先链检查: 循环委托 / 自我委派
        cur: DelegationGrant | None = parent
        seen: list[str] = []
        while cur is not None:
            if cur.agent_id == agent_id:
                return self._deny("cycle or self delegation", agent_id)
            seen.append(cur.digest)
            cur = self._by_digest.get(cur.parent) if cur.parent else None
        g = DelegationGrant(agent_id=agent_id, capabilities=want,
                            depth=parent.depth + 1, parent=parent_digest,
                            purpose=purpose, seq=len(self._grants)).sealed()
        if g.digest in self._by_digest:
            return self._deny("duplicate grant (replay)", agent_id)
        self._grants.append(g)
        self._by_digest[g.digest] = g
        return g

    def chain_to(self, digest: str) -> list[DelegationGrant]:
        """从根到指定 grant 的祖先链 (含自身), 断链返回空。"""
        out: list[DelegationGrant] = []
        cur = self._by_digest.get(digest)
        while cur is not None:
            out.append(cur)
            cur = self._by_digest.get(cur.parent) if cur.parent else None
        return list(reversed(out))

    def grants(self) -> list[DelegationGrant]:
        return list(self._grants)

    def deepest(self) -> int:
        return max((g.depth for g in self._grants), default=-1)


def verify_chain(grants: list[DelegationGrant], *, max_depth: int = 4) -> dict[str, Any]:
    """离线复核: 摘要 / 前序 / 单调收窄 / 深度 / 循环 / 重放 / 乱序。"""
    problems: list[str] = []
    by_digest: dict[str, DelegationGrant] = {}
    for i, g in enumerate(grants):
        expect = _sha(_canon(g.body()))
        if g.digest != expect:
            problems.append("seq %d digest mismatch (tampered)" % i)
        if g.depth < 0 or g.depth > max_depth:
            problems.append("seq %d depth out of range" % i)
        if g.depth == 0 and g.parent != "":
            problems.append("seq %d root must have empty parent" % i)
        if g.depth > 0:
            p = by_digest.get(g.parent)
            if p is None:
                problems.append("seq %d parent missing (chain break / reorder)" % i)
            else:
                if g.depth != p.depth + 1:
                    problems.append("seq %d depth not parent+1" % i)
                if not g.capabilities.issubset(p.capabilities):
                    problems.append("seq %d capability escalation" % i)
                # 祖先 agent_id 去重
                cur: DelegationGrant | None = p
                while cur is not None:
                    if cur.agent_id == g.agent_id:
                        problems.append("seq %d cycle in delegation chain" % i)
                        break
                    cur = by_digest.get(cur.parent) if cur.parent else None
        if g.digest in by_digest:
            problems.append("seq %d duplicate digest (replay)" % i)
        by_digest[g.digest] = g
    return {"ok": not problems, "count": len(grants),
            "head": grants[-1].digest if grants else "",
            "deepest": max((g.depth for g in grants), default=-1),
            "problems": problems[:20]}


def export_chain(grants: list[DelegationGrant], path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for g in grants:
            f.write(json.dumps({"body": g.body(), "digest": g.digest},
                               ensure_ascii=False, sort_keys=True) + "\n")


def load_chain(path: str) -> list[DelegationGrant]:
    out: list[DelegationGrant] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            d = json.loads(line)
            b = d["body"]
            out.append(DelegationGrant(agent_id=b["agent_id"],
                                       capabilities=frozenset(b["capabilities"]),
                                       depth=b["depth"], parent=b["parent"],
                                       purpose=b["purpose"], seq=b["seq"],
                                       digest=d["digest"]))
    return out
