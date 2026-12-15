# -*- coding: utf-8 -*-
"""效应契约沙箱 (ECS) —— 三份契约的数据模型。

传统沙箱回答「这个 syscall 能不能过」；ECS 回答三个问题：
    声明契约  这次操作声称会产生哪些效应?  -> EffectManifest
    预算契约  本次会话累计允许造成多大爆炸半径? -> Budget
    证明契约  实际效应是否被声明覆盖?        -> Certificate / ProofVerdict

全部 frozen dataclass, 纯标准库, 不引入第三方依赖。
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

#: 六类效应, 与 tuan_cli.effects.model.EffectKind 一一对应
EFFECT_KINDS = ("exec", "read", "write", "delete", "net", "persist")
POLICY_VERSION = "ecs-p0-1"


class Verdict(str, Enum):
    """ECS 统一裁决。rewrite 是相对 OS 沙箱多出来的第三种裁决。"""
    ALLOW = "allow"
    REWRITE = "rewrite"
    ASK = "ask"
    ISOLATE = "isolate"
    DENY = "deny"


@dataclass(frozen=True)
class Effect:
    """效应清单里的一条: 类型 + 目标 + 方向 + 字节 + 可逆性。"""
    kind: str                      # exec/read/write/delete/net/persist
    target: str = ""
    direction: str = ""            # net: inbound / outbound
    bytes: int = 0                 # 估计字节, 0 = 未知(按保守值计)
    reversible: bool = True        # 是否已是可逆形式
    dynamic: bool = False          # 目标含变量/通配 -> 保守判越界
    note: str = ""

    def __post_init__(self) -> None:
        if self.kind not in EFFECT_KINDS:
            raise ValueError("unknown effect kind: %s" % self.kind)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "target": self.target,
                "direction": self.direction, "bytes": self.bytes,
                "reversible": self.reversible, "dynamic": self.dynamic,
                "note": self.note}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Effect":
        return Effect(kind=str(d.get("kind", "exec")),
                      target=str(d.get("target", "")),
                      direction=str(d.get("direction", "")),
                      bytes=int(d.get("bytes", 0) or 0),
                      reversible=bool(d.get("reversible", True)),
                      dynamic=bool(d.get("dynamic", False)),
                      note=str(d.get("note", "")))


@dataclass(frozen=True)
class EffectManifest:
    """声明契约: 模型提交的是一份「效应合同」, 不是「申请执行命令」。"""
    effects: tuple[Effect, ...] = ()
    command: str = ""
    session: str = ""
    policy_version: str = POLICY_VERSION
    opaque: bool = False           # 无法静态判定 -> fail-closed
    unparsed: bool = False         # 分词失败, 根本没读懂
    notes: tuple[str, ...] = ()

    def canonical(self) -> str:
        """归一化序列化, 用于证书哈希; 键序固定, 不受 dict 顺序影响。"""
        return json.dumps({"effects": [e.to_dict() for e in self.effects],
                           "command": " ".join(self.command.split()),
                           "policy": self.policy_version,
                           "opaque": self.opaque, "unparsed": self.unparsed},
                          ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical().encode("utf-8")).hexdigest()

    def by_kind(self, kind: str) -> list[Effect]:
        return [e for e in self.effects if e.kind == kind]

    def kinds(self) -> set[str]:
        return {e.kind for e in self.effects}

    def has_irreversible(self) -> bool:
        return any(not e.reversible for e in self.effects)

    def to_dict(self) -> dict[str, Any]:
        return {"effects": [e.to_dict() for e in self.effects],
                "command": self.command, "session": self.session,
                "policy_version": self.policy_version,
                "opaque": self.opaque, "unparsed": self.unparsed,
                "notes": list(self.notes), "digest": self.digest()}


#: 预算维度 —— 单调递增, 模型不可充值
BUDGET_DIMS = ("write_files", "write_bytes", "delete_bytes", "net_targets",
               "net_bytes", "exec_seconds", "cost_usd", "scope_outside")

DEFAULT_BUDGET: dict[str, int] = {
    "write_files": 256, "write_bytes": 64 * 1024 * 1024,
    "delete_bytes": 16 * 1024 * 1024, "net_targets": 8,
    "net_bytes": 32 * 1024 * 1024, "exec_seconds": 3600,
    "cost_usd": 20, "scope_outside": 0,
}


@dataclass(frozen=True)
class Budget:
    """预算契约: 会话级累计上限。只增不减, 提高只能由人操作。"""
    limits: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_BUDGET))
    used: dict[str, int] = field(default_factory=lambda: {k: 0 for k in BUDGET_DIMS})

    def remaining(self, dim: str) -> int:
        return max(0, int(self.limits.get(dim, 0)) - int(self.used.get(dim, 0)))

    def exceeded_by(self, delta: dict[str, int]) -> list[str]:
        return [d for d, v in delta.items()
                if d in BUDGET_DIMS and int(self.used.get(d, 0)) + int(v) > int(self.limits.get(d, 0))]

    def to_dict(self) -> dict[str, Any]:
        return {"limits": dict(self.limits), "used": dict(self.used),
                "remaining": {d: self.remaining(d) for d in BUDGET_DIMS}}


@dataclass(frozen=True)
class Certificate:
    """证明契约 · 执行前证书。

    cert = H(归一化命令 || 效应清单 || 策略版本 || 会话ID)
    写入 append-only 事件总线; 执行后拿它做差分校验。
    """
    cert_id: str
    session: str
    manifest_digest: str
    policy_version: str
    issued_at: float
    cert_hash: str

    @staticmethod
    def issue(manifest: EffectManifest, session: str) -> "Certificate":
        cid = uuid.uuid4().hex[:16]
        ts = time.time()
        raw = "|".join([manifest.command.strip(), manifest.digest(),
                        manifest.policy_version, session, cid, "%.6f" % ts])
        return Certificate(cert_id=cid, session=session,
                           manifest_digest=manifest.digest(),
                           policy_version=manifest.policy_version,
                           issued_at=ts,
                           cert_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest())

    def to_dict(self) -> dict[str, Any]:
        return {"cert_id": self.cert_id, "session": self.session,
                "manifest_digest": self.manifest_digest,
                "policy_version": self.policy_version,
                "issued_at": self.issued_at, "cert_hash": self.cert_hash}


@dataclass(frozen=True)
class ProofVerdict:
    """证明契约 · 执行后差分结论。fail-closed: 任何不符即越界。"""
    ok: bool
    declared: tuple[str, ...]      # 声明覆盖的效应键
    observed: tuple[str, ...]      # 三源证据交叉得到的实际效应键
    undeclared: tuple[str, ...]    # 实际 ⊆ 声明 之外的部分 -> 清单说谎/被绕过
    evidence: tuple[str, ...] = ()
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "declared": list(self.declared),
                "observed": list(self.observed),
                "undeclared": list(self.undeclared),
                "evidence": list(self.evidence), "reason": self.reason}


@dataclass(frozen=True)
class ECSVerdict:
    """submit() 的统一出口。六平面裁决 + 污点 + 三契约一次给齐。"""
    action: Verdict
    manifest: EffectManifest
    certificate: Certificate | None
    budget: Budget
    delta: dict[str, int]
    reasons: tuple[str, ...] = ()
    rewrite: "Rewrite | None" = None
    tainted: bool = False
    tier: str = ""                 # 执行面当前档位, doctor 如实报告
    needs_human: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.action.value, "manifest": self.manifest.to_dict(),
                "certificate": self.certificate.to_dict() if self.certificate else None,
                "budget": self.budget.to_dict(), "delta": dict(self.delta),
                "reasons": list(self.reasons),
                "rewrite": self.rewrite.to_dict() if self.rewrite else None,
                "tainted": self.tainted, "tier": self.tier,
                "needs_human": self.needs_human}


@dataclass(frozen=True)
class Rewrite:
    """效应面「改写」裁决: 把破坏性效应改写成语义等价的可逆效应。"""
    rule: str
    original: str
    rewritten: str
    reason: str
    reversible_target: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"rule": self.rule, "original": self.original,
                "rewritten": self.rewritten, "reason": self.reason,
                "reversible_target": self.reversible_target}
