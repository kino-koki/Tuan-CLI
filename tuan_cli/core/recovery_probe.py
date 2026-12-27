# -*- coding: utf-8 -*-
"""恢复证据自动采集：v85 的凭证别再靠调用方自己填 ``True``。

``recovery_receipt.verify_recovery`` 只校验调用方**如实提供**的证据
结构与取值；诚实边界里写得很清楚「不能代替真的去探测子系统」。于是
v85 看似把"写一句 reason"换成了"填一串 True"，门槛提高了，但
**证据来源仍然没有任何核验** —— 只要构造
``{"audit_write_ok": True, "guard_wired": True, ...}`` 就能把制动器
摘掉。对 safety-first harness，这是恢复链上最后一个可 spoof 的环节。

本模块把可自动核验的字段改成**从真实只读传感器采集**：

- ``audit_write_ok / audit_replay_count / audit_drop_count`` ←
  ``core/runtime_posture`` 的累积计数（与 ingest_runtime_signals 同源）；
- ``isolation_backend`` ← ``effective_isolation_backend()``；
- ``evidence_chain_ok`` ← 调用方注入的 ``chain_ok`` 只读探针；
- ``guard_wired`` ← 调用方注入的 ``guard_ok`` 只读探针；
- ``sink_clearance_ok`` ← ``SinkClearance.current()`` (v98, 绑定当前
  失败窗口的一次性凭证；调用方填 ``True`` 不得覆盖自动采集)；
- 无法自动探测的 CUA 维度（freshness/perception_health/capability/
  probe_ok）如实标 ``caller_supplied``，允许调用方补但**不假装是
  自动采集**，且拒绝调用方覆盖自动字段（``override_rejected``）。

``attest_recovery()`` 组合「自动证据 + 调用方补充 + 防重放凭证」给出
单一出口；``RecoveryProbe.collect()`` 只观测、不改配置、不联网、
不落盘、探测失败记 ``unavailable`` 而不是伪造健康。

用法::

    p = RecoveryProbe()
    snap = p.collect()
    snap.evidence, snap.sources, snap.unavailable
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

#: 可自动核验的证据字段（调用方不得覆盖）
AUTOMATED_FIELDS: tuple[str, ...] = (
    "audit_write_ok", "audit_replay_count", "audit_drop_count",
    "isolation_ok", "evidence_chain_ok", "guard_wired",
    # v98: 证据 sink 解除凭证 (调用方不得伪造 True)
    "sink_clearance_ok")


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


@dataclass(frozen=True)
class ProbeSnapshot:
    evidence: dict[str, Any]
    sources: dict[str, str]
    unavailable: tuple[str, ...] = ()
    override_rejected: tuple[str, ...] = ()
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"evidence": dict(self.evidence),
                "sources": dict(self.sources),
                "unavailable": list(self.unavailable),
                "override_rejected": list(self.override_rejected),
                "digest": self.digest,
                "note": "自动字段来自真实只读探测; caller_supplied 不假装自动采集"}


class RecoveryProbe:
    """只读恢复证据采集器；可选注入 chain_ok / guard_ok 探针。"""

    name = "recovery_probe"

    def __init__(self, *, chain_ok: Any = None, guard_ok: Any = None,
                 cfg: Any = None, bus: Any = None,
                 clearance_ok: Any = None) -> None:
        self._chain_ok = chain_ok
        self._guard_ok = guard_ok
        self._clearance_ok = clearance_ok
        self.cfg = cfg
        self.bus = bus
        self.stats = {"collects": 0, "automated": 0,
                      "unavailable": 0, "override_rejected": 0,
                      "caller_supplied": 0}

    def _runtime(self) -> Any | None:
        try:
            from . import runtime_posture as rp
            return rp
        except Exception:  # noqa: BLE001 - 探测不可用不阻断恢复链
            return None

    def collect(self, *, caller_evidence: dict[str, Any] | None = None
                ) -> ProbeSnapshot:
        """采集一次证据快照；失败字段如实记 unavailable。"""
        self.stats["collects"] += 1
        ev: dict[str, Any] = {}
        src: dict[str, str] = {}
        unavailable: list[str] = []
        caller = dict(caller_evidence) if isinstance(caller_evidence,
                                                     dict) else {}
        # 调用方试图覆盖自动字段 -> 拒绝并计数 (不静默采信)
        overrides = tuple(sorted(k for k in caller
                                 if k in AUTOMATED_FIELDS))
        if overrides:
            self.stats["override_rejected"] += len(overrides)
        rp = self._runtime()
        if rp is None:
            unavailable.extend(AUTOMATED_FIELDS)
        else:
            try:
                fails = int(rp.audit_failures() or 0)
                ev["audit_write_ok"] = fails == 0
                src["audit_write_ok"] = "runtime_posture.audit_failures"
            except Exception:  # noqa: BLE001
                unavailable.append("audit_write_ok")
            for field, fn, tag in (
                    ("audit_replay_count", rp.audit_replayed,
                     "runtime_posture.audit_replayed"),
                    ("audit_drop_count", rp.audit_dropped,
                     "runtime_posture.audit_dropped")):
                try:
                    ev[field] = int(fn() or 0)
                    src[field] = tag
                except Exception:  # noqa: BLE001
                    unavailable.append(field)
            try:
                # cfg 未注入时走无参调用: 与 runtime_posture 默认 _config()
                # 同语义, 也兼容 monkeypatch 的无参探测桩。
                backend, avail, _prefer = (
                    rp.effective_isolation_backend(self.cfg)
                    if self.cfg is not None
                    else rp.effective_isolation_backend())
                ev["isolation_ok"] = (bool(avail)
                                      and backend not in ("local", "unknown"))
                src["isolation_ok"] = (
                    "runtime_posture.effective_isolation_backend")
            except Exception:  # noqa: BLE001
                unavailable.append("isolation_ok")
        for field, probe, tag in (
                ("evidence_chain_ok", self._chain_ok, "dossier.verify"),
                ("guard_wired", self._guard_ok, "execution_gate.guard_ok"),
                ("sink_clearance_ok", self._clearance_ok,
                 "sink_clearance.current")):
            if probe is None:
                unavailable.append(field)
                continue
            try:
                val = probe()
                ev[field] = bool(val.ok if hasattr(val, "ok") else val)
                src[field] = tag
            except Exception:  # noqa: BLE001
                unavailable.append(field)
        # 无法自动探测的字段: 允许调用方补, 但来源如实标 caller_supplied
        for k, v in caller.items():
            if k in AUTOMATED_FIELDS:
                continue
            ev[k] = v
            src[k] = "caller_supplied"
            self.stats["caller_supplied"] += 1
        self.stats["automated"] += len([k for k in ev
                                        if k in AUTOMATED_FIELDS])
        self.stats["unavailable"] += len(unavailable)
        body = {"evidence": ev, "sources": src,
                "unavailable": sorted(unavailable),
                "override_rejected": list(overrides)}
        return ProbeSnapshot(ev, src, tuple(sorted(unavailable)),
                             overrides, _sha(body))

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "automated_fields": list(AUTOMATED_FIELDS),
                "stats": dict(self.stats),
                "note": "只观测, 不改配置/不联网/不落盘; 失败记 unavailable"}
