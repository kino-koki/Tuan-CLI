# -*- coding: utf-8 -*-
"""恢复凭证防重放：同一份证据不许反复用来摘掉制动器。

v85 的 ``verify_recovery`` 是纯函数：同一份 ``evidence`` + 同一个
``reviewer`` 反复调用永远 ``granted=True``；``PostureBudget.recover``
每次签发都清空窗口、一步回 normal。没有 nonce、没有会话绑定、没有
已签发凭证链 —— 于是**一份旧凭证可以重放**：新的失血窗口只要种类
相同，把上次的 evidence 再交一遍就能再次解除全部制动。

本模块把"签发"变成一次性消费：

- ``nonce`` = 当前失血窗口的可复核指纹（由调用方传入的事件序列压成，
  含 kind / 时间戳 / 权重；不是随机数，离线可重算）；
- ``consume(receipt_digest, nonce, ...)`` 对 ``(digest, nonce)`` 查重，
  重复判 ``replay=True`` 并拒绝；首次签发写 sha256 链
  (``seq / prev_hash / hash``)，``verify()`` 离线复核篡改/断链/乱序；
- ``attest_recovery()`` 组合 ``RecoveryProbe.collect()``、
  ``recovery_receipt.verify_recovery()`` 与 ``consume()``，给
  ``PostureBudget.recover`` 单一出口，并如实返回 ``sources`` /
  ``unavailable`` / ``override_rejected`` / ``replay``。

诚实边界：nonce 由调用方如实提供窗口事件，本模块不自己取时钟、
不证明凭证对应的子系统真的健康（那是 RecoveryProbe 的职责）；
链是进程内账本，不落盘、不跨进程持久。

用法::

    led = ReceiptLedger()
    check = attest_recovery(kinds, reviewer="kino-koki", reason="复核",
                            probe=probe, nonce=window_nonce, ledger=led)
    check.granted, check.replay, check.sources
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from . import recovery_receipt as rr
from .recovery_probe import AUTOMATED_FIELDS


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class Attestation:
    granted: bool = False
    replay: bool = False
    missing: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()
    sources: dict[str, str] | None = None
    unavailable: tuple[str, ...] = ()
    override_rejected: tuple[str, ...] = ()
    receipt_digest: str = ""
    nonce: str = ""
    evidence_digest: str = ""
    chain_ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"granted": self.granted, "replay": self.replay,
                "missing": list(self.missing), "unknown": list(self.unknown),
                "sources": dict(self.sources or {}),
                "unavailable": list(self.unavailable),
                "override_rejected": list(self.override_rejected),
                "receipt_digest": self.receipt_digest,
                "nonce": self.nonce, "evidence_digest": self.evidence_digest,
                "chain_ok": self.chain_ok,
                "note": "granted 表示证据齐备且凭证未被重放; 不等于子系统已修好"}


def window_nonce(events: Any) -> str:
    """把失血窗口事件压成稳定指纹（离线可重算，不是随机数）。"""
    rows: list[dict[str, Any]] = []
    for e in (events or []):
        if isinstance(e, dict):
            rows.append({k: e.get(k) for k in
                         ("kind", "at", "weight", "detail")})
        else:
            rows.append({"kind": str(getattr(e, "kind", "")),
                         "at": float(getattr(e, "at", 0) or 0),
                         "weight": float(getattr(e, "weight", 0) or 0),
                         "detail": str(getattr(e, "detail", "") or "")})
    return _sha(rows)[:16]


class ReceiptLedger:
    """已签发恢复凭证链；只读复核 + 一次性消费。"""
    name = "receipt_ledger"

    def __init__(self) -> None:
        self.chain: list[dict[str, Any]] = []
        self.stats = {"consumes": 0, "granted": 0, "replay": 0}

    def _seen(self, digest: str, nonce: str) -> bool:
        return any(r["receipt_digest"] == digest and r["nonce"] == nonce
                   for r in self.chain)

    def consume(self, receipt_digest: str, *, nonce: str,
                bleed_kinds: Any, reviewer: str = "") -> bool:
        """首次签发写链返回 True；同 (digest, nonce) 重放返回 False。"""
        self.stats["consumes"] += 1
        if self._seen(receipt_digest, nonce):
            self.stats["replay"] += 1
            return False
        body: dict[str, Any] = {
            "seq": len(self.chain) + 1,
            "receipt_digest": str(receipt_digest or ""),
            "nonce": str(nonce or ""),
            "bleed_kinds": [str(k) for k in (bleed_kinds or [])],
            "reviewer": str(reviewer or "")}
        prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
        body["prev_hash"] = prev
        body["hash"] = _sha({"prev": prev, **{k: v for k, v in
                                               body.items()
                                               if k != "prev_hash"}})
        self.chain.append(body)
        self.stats["granted"] += 1
        return True

    def verify(self) -> dict[str, Any]:
        """离线复核链：seq / prev / hash / digest 非空。"""
        prev = "0" * 64
        for i, r in enumerate(self.chain):
            if not isinstance(r, dict):
                return {"ok": False, "reason": "non-dict at %d" % i}
            if int(r.get("seq", -1)) != i + 1:
                return {"ok": False, "reason": "seq gap at %d" % i}
            if str(r.get("prev_hash", "")) != prev:
                return {"ok": False, "reason": "prev break at %d" % i}
            if not str(r.get("receipt_digest", "")):
                return {"ok": False, "reason": "empty digest at %d" % i}
            body = {k: v for k, v in r.items() if k not in ("hash",
                                                             "prev_hash")}
            if _sha({"prev": prev, **body}) != r["hash"]:
                return {"ok": False, "reason": "hash mismatch at %d" % i}
            prev = str(r["hash"])
        return {"ok": True, "records": len(self.chain),
                "head": prev[:16],
                "note": "链内复核; 与 recovery_receipt 的证据规则互补"}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "chain": [dict(x) for x in self.chain],
                "verify": self.verify(),
                "note": "进程内账本, 不落盘/不跨进程"}


def attest_recovery(bleed_kinds: Any, *, reviewer: str = "",
                    reason: str = "", probe: Any = None,
                    caller_evidence: dict[str, Any] | None = None,
                    nonce: str = "", ledger: Any = None) -> Attestation:
    """组合自动证据 + 规则核对 + 防重放消费，给恢复链单一出口。"""
    snap = probe.collect(caller_evidence=caller_evidence) \
        if probe is not None else None
    evidence = (snap.evidence if snap is not None
                else (dict(caller_evidence)
                      if isinstance(caller_evidence, dict) else {}))
    check = rr.verify_recovery(bleed_kinds, evidence,
                               reviewer=reviewer, reason=reason)
    digest = check.receipt.digest if check.receipt is not None else ""
    base = {"missing": check.missing, "unknown": check.unknown,
            "sources": (snap.sources if snap is not None else {}),
            "unavailable": (snap.unavailable if snap is not None else ()),
            "override_rejected": (snap.override_rejected
                                  if snap is not None else ()),
            "receipt_digest": digest, "nonce": str(nonce or ""),
            "evidence_digest": _sha(evidence)[:16]}
    if not check.granted:
        return Attestation(False, False, chain_ok=True, **base)
    if ledger is None:
        # 无账本时保持 v85 行为 (向后兼容已有调用点)
        return Attestation(True, False, chain_ok=True, **base)
    chain_ok = bool(ledger.verify()["ok"])
    ok = ledger.consume(digest, nonce=str(nonce or ""),
                        bleed_kinds=bleed_kinds, reviewer=reviewer)
    return Attestation(ok, not ok, chain_ok=chain_ok,
                       **base)


def report() -> dict[str, Any]:
    return {"name": "recovery_attestation",
            "probe_fields": list(AUTOMATED_FIELDS),
            "rules": rr.report()["rules"],
            "note": "自动证据 + 规则核对 + 一次性凭证消费; 不证明子系统已修好"}
