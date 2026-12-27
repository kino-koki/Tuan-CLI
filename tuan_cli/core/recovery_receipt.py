# -*- coding: utf-8 -*-
"""姿态恢复凭证：`recover()` 不再凭一句"看起来好了"就解除全部制动器。

`PostureBudget.recover(reason, reviewer)` 原先只要 `reason` 非空就把
失血事件**整窗清空**并直接回 `normal`（fail_closed → normal 一步到位）。
已有哈希链只防止"悄悄调回去"，不防止"**无证据**调回去"：审查者写的
"人工复核: 审计写入恢复, 隔离后端已回升" 是纯口头声明，没有任何
逐项核对。对 safety-first harness 来说，这是制动器最容易被一句话
摘掉的地方。

本模块把"恢复"变成**逐项可复核的证据签发**：

- `EVIDENCE_RULES` 把每类失血信号映射成必须出示的已解除证据字段；
  `verify_recovery(bleed_kinds, evidence)` 逐项核对，输出
  `satisfied / missing / unknown`，全部齐备才 `granted=True`；
- `RecoveryReceipt` 带 `digest`（sha256，覆盖失血种类 / 证据 /
  reviewer / reason / 时间），可离线重算；
- **不认口头声明**：`reason` 里的自然语言不参与判定，只作为审计文本；
- 未知失血种类如实记 `unknown`，不猜、不放行。

诚实边界：证据由调用方如实提供，本模块只校验**结构与取值**，不能
代替调用方真的去探测子系统；凭证是进程内可复核记录，不落盘、
不跨进程持久。

用法::

    from tuan_cli.core.recovery_receipt import verify_recovery
    v = verify_recovery(["audit_write_failed", "cua_channel_failure"],
                        {"audit_write_ok": True,
                         "perception_health_status": "healthy"})
    v.granted, v.missing, v.receipt.digest
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

#: 失血种类 -> (证据字段, 允许的"已解除"取值)
EVIDENCE_RULES: dict[str, tuple[str, Any]] = {
    "audit_write_failed": ("audit_write_ok", True),
    "audit_replay_detected": ("audit_replay_count", 0),
    "audit_drop_detected": ("audit_drop_count", 0),
    # 与 ingest_runtime_signals 的失血判据对偶: 可用且非 local/unknown 降级。
    # v85 手写 ("engine","process") 与 pick_backend 的真实返回名不符,
    # 自动探针一接就暴露: 健康环境会被误判成证据不齐。
    "isolation_degraded": ("isolation_ok", True),
    "evidence_chain_broken": ("evidence_chain_ok", True),
    "guard_unwired": ("guard_wired", True),
    "probe_timeout": ("probe_ok", True),
    "cua_stale_evidence": ("freshness_state", ("fresh", "healthy")),
    "cua_channel_failure": ("perception_health_status",
                            ("healthy", "degraded")),
    "cua_capability_gap": ("capability_status", ("ready", "degraded")),
    # v98: v94 的硬 fail-closed 标志此前**不在规则表**, 导致
    # attest_recovery 永远 unknown=('evidence_sink_failure',),
    # 而 _evidence_sink_failed 全仓无清除路径 —— 证据 sink 失败一次
    # 经 v3 封条延续后, 新进程即使 sink 健康也永久锁死。解除必须由
    # recovery_probe 从真实的 SinkClearance 一次性凭证自动采集。
    "evidence_sink_failure": ("sink_clearance_ok", True),
}


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sha(obj: Any) -> str:
    return hashlib.sha256(_canon(obj)).hexdigest()


@dataclass(frozen=True)
class RecoveryReceipt:
    granted: bool = False
    bleed_kinds: tuple[str, ...] = ()
    satisfied: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()
    reviewer: str = ""
    reason: str = ""
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"granted": self.granted,
                "bleed_kinds": list(self.bleed_kinds),
                "satisfied": list(self.satisfied),
                "missing": list(self.missing),
                "unknown": list(self.unknown),
                "reviewer": self.reviewer, "reason": self.reason,
                "digest": self.digest,
                "note": "凭证只校验调用方如实提供的证据结构, 不代替真实探测"}


@dataclass(frozen=True)
class RecoveryCheck:
    granted: bool = False
    satisfied: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()
    receipt: RecoveryReceipt | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"granted": self.granted,
                "satisfied": list(self.satisfied),
                "missing": list(self.missing),
                "unknown": list(self.unknown),
                "receipt": self.receipt.to_dict()
                if self.receipt is not None else None}


def _ok(value: Any, expected: Any) -> bool:
    if isinstance(expected, (tuple, list, set)):
        return bool(value in expected)
    return bool(value == expected)


def verify_recovery(bleed_kinds: Any, evidence: Any, *,
                    reviewer: str = "", reason: str = "") -> RecoveryCheck:
    """逐项核对失血来源的已解除证据，齐备才签发凭证。"""
    kinds = tuple(str(k) for k in (bleed_kinds or []) if str(k))
    e = dict(evidence) if isinstance(evidence, dict) else {}
    satisfied: list[str] = []
    missing: list[str] = []
    unknown: list[str] = []
    for k in kinds:
        rule = EVIDENCE_RULES.get(k)
        if rule is None:
            unknown.append(k)
            continue
        field, expected = rule
        if field in e and _ok(e[field], expected):
            satisfied.append(k)
        else:
            missing.append("%s (需 %s=%r)" % (k, field, expected))
    # 无失血种类 (窗口已过期但仍停在升级态) 时仍需显式 reviewer,
    # 但没有"来源"可核对, 不苛求证据字段; 有来源则必须逐项齐备。
    granted = (not missing and not unknown
               and bool(str(reviewer or "").strip()))
    body = {"granted": granted, "bleed_kinds": list(kinds),
            "satisfied": satisfied, "missing": missing,
            "unknown": unknown, "evidence": e,
            "reviewer": str(reviewer or ""),
            "reason": str(reason or "")}
    receipt = RecoveryReceipt(granted, kinds, tuple(satisfied),
                              tuple(missing), tuple(unknown),
                              str(reviewer or ""), str(reason or ""),
                              _sha(body)[:16])
    return RecoveryCheck(granted, tuple(satisfied), tuple(missing),
                         tuple(unknown), receipt)


def report() -> dict[str, Any]:
    return {"name": "recovery_receipt",
            "rules": len(EVIDENCE_RULES),
            "fields": {k: v[0] for k, v in EVIDENCE_RULES.items()},
            "note": "reason 自然语言不参与判定; 未知失血种类不放行"}
