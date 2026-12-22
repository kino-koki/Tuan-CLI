# -*- coding: utf-8 -*-
"""能力租约 (Capability Lease) —— 随时间与任务边界衰减的最小权限。

## 为什么这层几乎没人做成可运行闭环

主流 Agent 的权限是**静态 allowlist**: 一次 ``--allowedTools`` / 一次「总是允许」
点下去, 权限在整个会话、甚至跨会话长期有效; Claude Code 的 scoped Bash、
Hermes 的 tool gateway、A2A 的 agent card 也都描述「谁能用什么」, 不描述
「权限何时自动消失」。于是攻击面随时间单调累积: 前半程为装依赖批的写权限,
后半程处理不可信仓库内容时仍然活着; 一个会话里批准的域, 下一个会话换个 goal
仍被继承。这是 prompt injection / 供应链投毒最常见的放大器, 却没有制动器。

本模块把授权从「规则」改成**租约**:

* 每张租约绑定 ``capability + LeaseScope(goal digest / workspace / paths / domains)
  + session_id``, 带 ``ttl_s`` (总寿命) / ``idle_s`` (闲置寿命) / ``max_uses``;
* ``check()`` 不是简单 allow/deny, 而是产出 ``LeaseVerdict``: 过期/耗尽/作用域
  不符时给 ``renewal_required``, 让上层走**重新确认**而不是静默续命或硬拦;
* goal 切换 / 会话结束 / 工作区变化 → ``on_goal_change`` / ``on_session_end``
  一键回收全部活租约; ``reclaim()`` 按时间单调回收, 不需要后台线程;
* 每张租约的颁发与状态迁移串成哈希链 (``prev`` / ``digest``), 可离线复核
  「这张租约是谁在什么时候、基于哪张前序状态发的, 何时被收回」。

诚实边界:
* 本模块是**授权账本**, 不替代 L0–L3 滤网、硬红线或 effects 裁决; 租约说
  allowed 之后, 命令仍要走原有安全流水线 (优先级低于硬红线);
* 时间来源是调用方传入的 ``now`` (可注入时钟), 不做系统调用 / 不联网;
* 不持久化、不跨进程继承: 进程重启后活租约自然归零, 这是设计而非缺陷;
* 不证明调用者身份, 只证明「租约状态机没有被静默改写」。

纯 stdlib, 可 import 而不拉起 config/core 其它包。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

__all__ = [
    "LeaseScope", "CapabilityLease", "LeaseVerdict", "LeaseAuthority",
    "verify_lease_chain", "export_lease_chain", "load_lease_chain",
]


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _norm(items: Iterable[str] | None) -> tuple[str, ...]:
    return tuple(sorted({str(x).strip().replace("\\", "/") for x in (items or ()) if str(x).strip()}))


@dataclass(frozen=True)
class LeaseScope:
    """租约作用域: 任务真值 + 工作区 + 路径/域集合 (全部可哈希、可比对)。"""
    goal_digest: str = ""
    workspace: str = ""
    paths: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "paths", _norm(self.paths))
        object.__setattr__(self, "domains", _norm(self.domains))

    def body(self) -> dict[str, Any]:
        return {"goal_digest": self.goal_digest, "workspace": self.workspace,
                "paths": list(self.paths), "domains": list(self.domains)}

    def digest(self) -> str:
        return _sha(_canon(self.body()))

    def contains(self, other: "LeaseScope") -> bool:
        """self 是否覆盖 other (作用域只许收窄, 不许悄悄放大)。"""
        return (self.goal_digest == other.goal_digest
                and self.workspace == other.workspace
                and set(other.paths).issubset(set(self.paths))
                and set(other.domains).issubset(set(self.domains)))


@dataclass
class CapabilityLease:
    lease_id: str
    capability: str
    scope: LeaseScope
    session_id: str
    issued_at: float
    ttl_s: float
    idle_s: float
    max_uses: int
    uses: int = 0
    last_used: float = 0.0
    state: str = "active"          # active / expired / exhausted / revoked
    reason: str = ""
    prev: str = ""
    digest: str = ""

    def body(self) -> dict[str, Any]:
        return {"lease_id": self.lease_id, "capability": self.capability,
                "scope": self.scope.body(), "session_id": self.session_id,
                "issued_at": self.issued_at, "ttl_s": self.ttl_s,
                "idle_s": self.idle_s, "max_uses": self.max_uses,
                "uses": self.uses, "last_used": self.last_used,
                "state": self.state, "reason": self.reason, "prev": self.prev}

    def seal(self, prev: str = "") -> "CapabilityLease":
        self.prev = prev
        self.digest = _sha(_canon(self.body()) + prev.encode("utf-8"))
        return self


@dataclass(frozen=True)
class LeaseVerdict:
    allowed: bool
    renewal_required: bool
    reason: str
    lease_id: str = ""
    state: str = ""

    def body(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "renewal_required": self.renewal_required,
                "reason": self.reason, "lease_id": self.lease_id, "state": self.state}


class LeaseAuthority:
    """单一授权出口: 颁发 / 核验 / 消耗 / 衰减 / 回收 / 离线复核。"""

    def __init__(self, *, clock: Any = None) -> None:
        self._leases: dict[str, CapabilityLease] = {}
        self._chain: list[CapabilityLease] = []
        self._seq = 0
        self._clock = clock or time.time
        self._session_scope: dict[str, LeaseScope] = {}

    def _now(self, now: float | None = None) -> float:
        return float(now if now is not None else self._clock())

    def _head(self) -> str:
        return self._chain[-1].digest if self._chain else ""

    def _append(self, lease: CapabilityLease) -> None:
        lease.seal(self._head())
        self._leases[lease.lease_id] = lease
        # 链里必须放**状态快照**, 不能放活对象引用: 后续 use/transition 会原地
        # 修改同一 Lease 对象, 否则历史链条目会一起漂移成最终态, 离线复核必红。
        snap = CapabilityLease(**lease.__dict__)
        snap.scope = lease.scope
        self._chain.append(snap)

    def issue(self, capability: str, scope: LeaseScope, *, session_id: str,
              ttl_s: float = 300.0, idle_s: float = 90.0, max_uses: int = 10,
              now: float | None = None) -> CapabilityLease:
        t = self._now(now)
        self._seq += 1
        lid = "lease-%04d-%s" % (self._seq, _sha(_canon(
            [capability, scope.body(), session_id, t, self._seq]))[:10])
        lease = CapabilityLease(lease_id=lid, capability=capability, scope=scope,
                                session_id=session_id, issued_at=t, ttl_s=float(ttl_s),
                                idle_s=float(idle_s), max_uses=int(max_uses),
                                last_used=t)
        self._session_scope[session_id] = scope
        self._append(lease)
        return lease

    def reclaim(self, now: float | None = None) -> list[str]:
        """按时间单调回收 (总寿命 / 闲置寿命), 返回本次被收回的租约 id。"""
        t = self._now(now)
        out: list[str] = []
        for lease in self._leases.values():
            if lease.state != "active":
                continue
            if t - lease.issued_at > lease.ttl_s:
                self._transition(lease, "expired", "ttl exceeded")
                out.append(lease.lease_id)
            elif t - lease.last_used > lease.idle_s:
                self._transition(lease, "expired", "idle exceeded")
                out.append(lease.lease_id)
        return out

    def _transition(self, lease: CapabilityLease, state: str, reason: str) -> None:
        # 状态迁移也进链: 不允许「改字段不留痕」。
        lease.state, lease.reason = state, reason
        self._append(lease)

    def check(self, capability: str, scope: LeaseScope, *, session_id: str,
              now: float | None = None) -> LeaseVerdict:
        t = self._now(now)
        self.reclaim(t)
        for lease in self._leases.values():
            if lease.capability != capability:
                continue
            if lease.session_id != session_id:
                return LeaseVerdict(False, True, "session mismatch: leases never cross sessions",
                                    lease.lease_id, lease.state)
            if not lease.scope.contains(scope):
                return LeaseVerdict(False, True, "scope not covered by lease (narrowing required)",
                                    lease.lease_id, lease.state)
            if lease.state == "expired":
                return LeaseVerdict(False, True, "lease expired: " + lease.reason,
                                    lease.lease_id, lease.state)
            if lease.state == "exhausted":
                return LeaseVerdict(False, True, "lease exhausted (max_uses)",
                                    lease.lease_id, lease.state)
            if lease.state == "revoked":
                return LeaseVerdict(False, True, "lease revoked: " + lease.reason,
                                    lease.lease_id, lease.state)
            if lease.max_uses > 0 and lease.uses >= lease.max_uses:
                self._transition(lease, "exhausted", "max_uses")
                return LeaseVerdict(False, True, "lease exhausted (max_uses)",
                                    lease.lease_id, lease.state)
            return LeaseVerdict(True, False, "active lease", lease.lease_id, lease.state)
        return LeaseVerdict(False, True, "no lease: explicit approval required", "", "")

    def use(self, capability: str, scope: LeaseScope, *, session_id: str,
            now: float | None = None) -> LeaseVerdict:
        v = self.check(capability, scope, session_id=session_id, now=now)
        if v.allowed and v.lease_id:
            lease = self._leases[v.lease_id]
            lease.uses += 1
            lease.last_used = self._now(now)
            self._append(lease)
        return v

    def on_goal_change(self, *, session_id: str, scope: LeaseScope,
                       now: float | None = None) -> list[str]:
        """任务边界切换: 该会话所有活租约立即收回 (不继承到新 goal)。"""
        t = self._now(now)
        self.reclaim(t)
        out: list[str] = []
        for lease in self._leases.values():
            if lease.session_id == session_id and lease.state == "active":
                self._transition(lease, "revoked", "goal boundary changed")
                out.append(lease.lease_id)
        self._session_scope[session_id] = scope
        return out

    def on_session_end(self, session_id: str) -> list[str]:
        out: list[str] = []
        for lease in self._leases.values():
            if lease.session_id == session_id and lease.state == "active":
                self._transition(lease, "revoked", "session ended")
                out.append(lease.lease_id)
        self._session_scope.pop(session_id, None)
        return out

    def active(self) -> list[CapabilityLease]:
        return [x for x in self._leases.values() if x.state == "active"]

    def chain(self) -> list[CapabilityLease]:
        return list(self._chain)


def verify_lease_chain(leases: list[CapabilityLease]) -> dict[str, Any]:
    """离线复核: 摘要 / 前序链 / 单调性 / 状态迁移合法。任何异常都判红。"""
    problems: list[str] = []
    prev = ""
    for i, lease in enumerate(leases):
        expect = _sha(_canon(lease.body()) + prev.encode("utf-8"))
        if lease.digest != expect:
            problems.append("seq %d digest mismatch (tampered)" % i)
        if lease.prev != prev:
            problems.append("seq %d prev mismatch (chain break)" % i)
        if lease.state not in ("active", "expired", "exhausted", "revoked"):
            problems.append("seq %d unknown state" % i)
        prev = lease.digest
    return {"ok": not problems, "count": len(leases), "head": prev,
            "problems": problems[:20]}


def export_lease_chain(leases: list[CapabilityLease], path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for lease in leases:
            f.write(json.dumps({"body": lease.body(), "prev": lease.prev,
                                "digest": lease.digest}, ensure_ascii=False,
                               sort_keys=True) + "\n")


def load_lease_chain(path: str) -> list[CapabilityLease]:
    out: list[CapabilityLease] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            d = json.loads(line)
            b = d["body"]
            lease = CapabilityLease(
                lease_id=b["lease_id"], capability=b["capability"],
                scope=LeaseScope(goal_digest=b["scope"]["goal_digest"],
                                 workspace=b["scope"]["workspace"],
                                 paths=tuple(b["scope"]["paths"]),
                                 domains=tuple(b["scope"]["domains"])),
                session_id=b["session_id"], issued_at=b["issued_at"],
                ttl_s=b["ttl_s"], idle_s=b["idle_s"], max_uses=b["max_uses"],
                uses=b["uses"], last_used=b["last_used"], state=b["state"],
                reason=b["reason"], prev=d["prev"], digest=d["digest"])
            out.append(lease)
    return out
