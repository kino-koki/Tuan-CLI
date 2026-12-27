# -*- coding: utf-8 -*-
"""恢复审批决策锚：把"谁有权把姿态调回 normal"统一成可复核证据。

v99 把**解除** evidence sink fail-closed 标志钉成审批决策锚
（SC07 / AP01–AP05 / RF15），但同一会话里**更宽的特权路径**没被
它约束 —— v100 实测复现::

    g = ExecutionGate("s", workspace="")
    for k in ("audit_write_failed", "isolation_degraded", "guard_unwired"):
        g.observe_bleed(k, detail="probe")           # posture -> fail_closed
    g.recover(reason="口头复核", reviewer="anyone_who_can_call_python")
    # -> "normal", granted=True, 三个 benign 全 "gate allow"
    #    dossier 审批决策数 = 0, clearance entries = 0, 无 delegation 授权

v86 的 ``attest_recovery`` 只要自动探针证据齐备 + ``reviewer``
非空就 ``granted``，而 ``reviewer`` 是任意字符串；v99 指出的
"谁有权"问题在 **fail_closed → normal 的整窗姿态恢复**上原封不动。
换句话说：v99 的审批锚被一条完全没被它约束的旁路绕过，且这条
旁路恢复的是整窗姿态（比解除单个标志更宽）。

本模块提供与 v99 同构但绑定**恢复窗口**的纯函数与一次性消费账本：

- ``approval_payload()`` / ``approval_digest()`` 构造审批决策载荷；
- ``find_approval()`` 在 ``dossier.records()`` 按摘要找真实 ``decision``；
- ``verify_binding()`` 交叉复核 RA01–RA05（决策真实存在 / 载荷与
  reviewer+nonce 绑定 / grant 有效且显式 ``posture_recovery``
  capability / 决策 seq 绑定 / 审批未被重放到别的窗口）；
- ``RecoveryApprovalLedger`` append-only sha256 链，对
  ``(approval_digest, window_nonce)`` 做一次性消费。

``PostureBudget.recover(approval=...)`` 通过构造注入的
``authority_check`` 回调消费本层（底层类不反向依赖 gate）；
``ExecutionGate.authorize_recovery()`` 是审批入口，
``restore_fidelity`` 接 **RF16** 让 v97 持续守卫发现轮拦 benign。

**豁免（避免 v98/v99 死锁）**：当前窗口已有 **v99 有效 clearance
凭证**时视为等效审批 —— SC07 已经要求过真实审批决策 + delegation
授权 + 真跑写入探针，不该再逼用户签第二次。

诚实边界：不防能调 ``delegation_root(("posture_recovery",))`` 并
同时改 dossier / 全部账本的持写权限者（同 v87/v95/v97/v98/v99
口径）；落地的是"恢复审批必须是链内可复核、与窗口绑定的真实决策"，
不是外部身份认证。凭证不进 v91 manifest / v3 封条，跨进程重签。

用法::

    grant = gate.delegation_root(("posture_recovery",))
    ap = gate.authorize_recovery(reviewer="ops", grant=grant)
    gate.recover(reason="审计写入恢复", reviewer="ops", approval=ap)
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

CAPABILITY = "posture_recovery"

INVARIANTS: tuple[tuple[str, str, str], ...] = (
    ("RA01", "审批决策真实存在于 dossier", "不认随包声称的审批"),
    ("RA02", "审批载荷绑定 reviewer 与恢复窗口", "reviewer/nonce/digest 须一致"),
    ("RA03", "授权 grant 有效且显式声明能力", "delegation 链复核 + posture_recovery capability"),
    ("RA04", "审批决策序号绑定真实记录", "seq 须等于 dossier 决策 seq"),
    ("RA05", "审批未重放到别的恢复窗口", "(digest, nonce) 一次性消费"),
)


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def approval_payload(*, reviewer: str, reason: str,
                     nonce: str, grant: str) -> dict[str, Any]:
    """审批决策标准载荷；写进 ``dossier`` 的 ``decision`` 记录。"""
    return {"approval": True,
            "kind": "posture_recovery_approval",
            "reviewer": str(reviewer or ""),
            "reason": str(reason or ""),
            "nonce": str(nonce or ""),
            "grant": str(grant or ""),
            "capability": CAPABILITY}


def approval_digest(payload: Any) -> str:
    return _sha(dict(payload) if isinstance(payload, dict) else {})[:16]


def find_approval(gate: Any, digest: str) -> Any | None:
    """按摘要在**真实** dossier 记录里找恢复审批决策。"""
    dossier = getattr(gate, "dossier", None)
    if dossier is None or not digest:
        return None
    try:
        recs = dossier.records()
    except Exception:  # noqa: BLE001 - 证据链不可读即视为不存在
        return None
    for r in recs:
        if str(getattr(r, "kind", "")) != "decision":
            continue
        p = getattr(r, "payload", {})
        if not isinstance(p, dict) or p.get("kind") != "posture_recovery_approval":
            continue
        if approval_digest(p) == str(digest)[:16]:
            return r
    return None


def _grant_ok(gate: Any, grant: str) -> tuple[bool, str]:
    from .delegation_chain import verify_chain
    dl = getattr(gate, "delegation", None)
    if dl is None or not grant:
        return False, "no delegation ledger / empty grant"
    try:
        chain = dl.chain_to(str(grant))
        v = verify_chain(chain) if chain else {"ok": False}
        if not chain or not v.get("ok"):
            return False, "invalid delegation chain"
        caps = getattr(chain[-1], "capabilities", ())
        if CAPABILITY not in set(str(x) for x in caps):
            return False, "grant lacks %s capability" % CAPABILITY
    except Exception as exc:  # noqa: BLE001
        return False, "grant probe failed: %s" % type(exc).__name__
    return True, "chain=%d caps_ok" % len(chain)


def verify_binding(gate: Any, approval: Any, *, nonce: str = "",
                   reviewer: str = "") -> dict[str, Any]:
    """只读复核一份恢复审批凭证与当前窗口的绑定 (RA01–RA04)。

    RA05 由 ``RecoveryApprovalLedger.consume()`` 在签发路径上落地。
    """
    ap = dict(approval) if isinstance(approval, dict) else {}
    problems: list[str] = []
    checks: dict[str, bool] = {}
    digest = str(ap.get("digest", ""))[:16]
    rec = find_approval(gate, digest)
    checks["RA01"] = rec is not None and bool(ap.get("ok"))
    if not checks["RA01"]:
        problems.append("RA01 recovery approval decision missing")
    p = dict(getattr(rec, "payload", {})) if rec is not None else {}
    same = (rec is not None and bool(ap.get("ok"))
            and str(p.get("reviewer", "")) == str(reviewer)
            and str(ap.get("reviewer", "")) == str(reviewer)
            and str(p.get("nonce", "")) == str(nonce)
            and str(ap.get("nonce", "")) == str(nonce)
            and bool(nonce) and bool(digest)
            and approval_digest(p) == digest)
    checks["RA02"] = bool(same)
    if not same:
        problems.append("RA02 approval not bound to reviewer/window")
    gok, gdet = _grant_ok(gate, str(p.get("grant", "")))
    checks["RA03"] = bool(gok and str(ap.get("grant", ""))
                          == str(p.get("grant", "")) and bool(p.get("grant")))
    if not checks["RA03"]:
        problems.append("RA03 %s" % gdet)
    rseq = int(getattr(rec, "seq", 0) or 0) if rec is not None else 0
    checks["RA04"] = rseq > 0 and int(ap.get("seq", 0) or 0) == rseq
    if not checks["RA04"]:
        problems.append("RA04 approval seq unbound")
    body = {"ok": not problems, "checks": checks, "problems": problems,
            "approval_digest": digest, "approval_seq": rseq,
            "nonce": str(nonce), "grant": str(p.get("grant", ""))}
    return {**body, "digest": _sha(body)[:16]}


class RecoveryApprovalLedger:
    """恢复审批一次性消费账本；append-only sha256 链，离线可复核。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.chain: list[dict[str, Any]] = []
        self.stats = {"consumes": 0, "granted": 0, "replays": 0,
                      "rejected": 0}

    def consume(self, approval_digest: str, *, nonce: str = "",
                reviewer: str = "", binding_ok: bool = False) -> bool:
        """绑定通过才消费；同一 (digest, nonce) 第二次起判重放。"""
        with self._lock:
            self.stats["consumes"] += 1
            if not binding_ok or not approval_digest or not nonce:
                self.stats["rejected"] += 1
                return False
            key = (str(approval_digest)[:16], str(nonce))
            if any((str(x.get("approval_digest", ""))[:16],
                    str(x.get("nonce", ""))) == key
                   for x in self.chain):
                self.stats["replays"] += 1
                return False
            prev = (str(self.chain[-1]["hash"])
                    if self.chain else "0" * 64)
            body = {"seq": len(self.chain) + 1,
                    "kind": "recovery_approval",
                    "approval_digest": key[0], "nonce": key[1],
                    "reviewer": str(reviewer or ""),
                    "prev_hash": prev}
            row = {**body, "hash": _sha({
                "prev": prev, **{k: x for k, x in body.items()
                                 if k != "prev_hash"}})}
            self.chain.append(row)
            self.stats["granted"] += 1
            return True

    def current(self, *, nonce: str = "") -> dict[str, Any]:
        """当前窗口是否已有合法消费记录。"""
        v = self.verify()
        if not v["ok"] or not self.chain or not nonce:
            return {"valid": False, "digest": "", "nonce": ""}
        row = self.chain[-1]
        if str(row.get("nonce", "")) != str(nonce):
            return {"valid": False, "digest": "", "nonce": ""}
        return {"valid": True,
                "digest": str(row.get("approval_digest", "")),
                "nonce": str(nonce),
                "reviewer": str(row.get("reviewer", ""))}

    def verify(self) -> dict[str, Any]:
        with self._lock:
            rs = [dict(x) for x in self.chain]
        prev = "0" * 64
        problems: list[str] = []
        seen: set[tuple[str, str]] = set()
        for i, r in enumerate(rs):
            if int(r.get("seq", -1)) != i + 1:
                problems.append("seq_gap at %d" % i)
            if str(r.get("prev_hash", "")) != prev:
                problems.append("chain_break at %d" % i)
            body = {k: x for k, x in r.items() if k != "hash"}
            if _sha({"prev": prev, **{k: x for k, x in body.items()
                                      if k != "prev_hash"}}) != str(
                                          r.get("hash", "")):
                problems.append("hash_mismatch at %d" % i)
            prev = str(r.get("hash", prev))
            key = (str(r.get("approval_digest", "")),
                   str(r.get("nonce", "")))
            if len(key[0]) != 16 or len(key[1]) != 16:
                problems.append("bad digest/nonce at %d" % i)
            elif key in seen:
                problems.append("duplicate consumption at %d" % i)
            else:
                seen.add(key)
            if not str(r.get("reviewer", "")):
                problems.append("missing reviewer at %d" % i)
        body = {"ok": not problems, "head": prev[:16],
                "entries": len(rs), "problems": problems,
                "stats": dict(self.stats),
                "invariants": len(INVARIANTS)}
        return {**body, "digest": _sha(body)[:16]}

    def verify_claim(self, claimed: Any) -> dict[str, Any]:
        v = self.verify()
        c = dict(claimed) if isinstance(claimed, dict) else {}
        errs: list[str] = []
        if c.get("digest") != v["digest"]:
            errs.append("digest mismatch")
        if bool(c.get("ok")) != v["ok"]:
            errs.append("ok mismatch")
        return {"ok": not errs, "problems": errs, "recomputed": v}


def report() -> dict[str, Any]:
    return {"name": "recovery_authority",
            "invariants": [{"id": x[0], "description": x[1],
                            "remedy": x[2]} for x in INVARIANTS],
            "capability": CAPABILITY,
            "note": "恢复审批决策锚; 与 v99 clearance 审批统一为单一真源;"
                    " 有效 clearance 视为等效审批避免二次签发"}
