# -*- coding: utf-8 -*-
"""封条单调守卫 + 恢复动作账本：合法封条不该是免费的洗白券。

v91 把 v87 封条与 v89 注册表接起来后，仍留着一条**合法的绕行路径**，
实测可复现（不是假想问题）::

    old = seal_gate(normal_gate)["seal"]     # 上次会话一切正常
    gate.observe_bleed("audit_write_failed") # 本会话已 fail_closed
    ...
    gate.restore_from_seal(old)              # v87 原样覆盖 _posture/_events
    gate.before_tool("probe", ...)           # -> gate allow

``restore_gate`` 把 ``posture._events`` / ``_posture`` **整体覆盖**成封条
值，且 ``verify_seal`` 只校验 digest —— 一份密码学上完全合法、只是
**更旧更松**的封条，就能把当前会话的全部失血证据抹掉、制动器一步
回到 normal，且同一封条可无限重放。v86 的 ``receipt_ledger`` 防的是
"恢复凭证重放"，v91 的 manifest 防的是"新账本没落地证据"，都不覆盖
**封条本身的单调性**。

本模块给三层：

1. ``SealSequence`` —— 已接受封条的单调序号链 (seq / digest /
   created_at / posture / head)，sha256 可离线复核。可选原子落盘，
   不自动落盘；读时复核链，损坏如实返回 ok=False。
2. ``guard_restore(seal, *, current_posture, sequence, ... )`` ——
   纯判定，三条可证伪规则：
   * ``seal_replay`` —— 同一 digest 已接受过；
   * ``seal_rollback`` —— created_at 早于最新已接受封条；
   * ``seal_downgrade_attempt`` —— 当前姿态**严于**封条姿态
     (fail_closed > degraded > normal)，即"拿旧 normal 洗白当前
     fail_closed"。命中任一即拒绝，**不覆盖当前姿态**，可选喂回失血。
   合法场景（当前 normal、封条 degraded/fail_closed 的 v87 延续；
   或同等级重启续跑）照常放行。
3. ``RestoreLedger`` —— 每次恢复**尝试**都写账（含被拒的），
   记录 before/after 姿态、decision、命中规则、封条 digest；
   ``verify()`` 离线复核链 + 决策一致性，``digest`` 绑定真实序列，
   ``verify_claim()`` 防随包结论被改写。被拦下来的洗白尝试也有证据，
   不是"悄悄拒绝就算了"。

诚实边界：默认进程内账本，不自动落盘、不后台线程；落盘文件只做
链内自洽复核，**不带 MAC/签名**，不防持写权限者直接替换整个文件；
判定只看声明的姿态/序号/摘要，不证明封条内容真实、不替代 v86 的
逐项真实证据；跨进程单调性需调用方把 ``SealSequence`` 落盘并显式
载入，模块不替用户决定路径。

用法::

    from tuan_cli.core.seal_sequence import SealSequence, guard_restore
    seq = SealSequence()
    v = guard_restore(seal, current_posture="fail_closed", sequence=seq)
    v["allowed"], v["rules"]
    seq.accept(seal, decision=v)
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from typing import Any

_RANKS = {"normal": 0, "degraded": 1, "fail_closed": 2}
_RULES = ("seal_replay", "seal_rollback", "seal_downgrade_attempt")
_REMEDIES = {
    "seal_replay": "同一封条已接受过, 拒绝重复 restore; 须显式开新会话纪元",
    "seal_rollback": "封条早于最新已接受终态, 不得用旧封条回滚姿态",
    "seal_downgrade_attempt": "当前姿态严于封条姿态, 旧封条不得洗白制动器",
}
_DECISIONS = ("accepted", "rejected")


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def posture_rank(value: Any) -> int:
    """姿态严度；未知取值按最严处理 (保守，不给未知降级空间)。"""
    return _RANKS.get(str(value), 2)


class SealSequence:
    """已接受封条的单调序号链；可选原子落盘 (显式 opt-in)。"""

    name = "seal_sequence"

    def __init__(self) -> None:
        self.chain: list[dict[str, Any]] = []
        self.stats = {"accepted": 0, "load_failures": 0,
                      "save_failures": 0}

    @property
    def seen(self) -> set[str]:
        return {str(r.get("digest", "")) for r in self.chain}

    @property
    def latest(self) -> dict[str, Any]:
        return dict(self.chain[-1]) if self.chain else {}

    @property
    def head(self) -> str:
        return str(self.chain[-1].get("hash", ""))[:16] if self.chain else ""

    def accept(self, seal: Any) -> dict[str, Any]:
        """登记一份**已放行**的封条；返回新记录。"""
        s = seal if isinstance(seal, dict) else {}
        body: dict[str, Any] = {
            "seq": len(self.chain) + 1,
            "digest": str(s.get("digest", ""))[:16],
            "posture": str(s.get("posture", "")),
            "created_at": float(s.get("created_at", 0) or 0),
            "session_id": str(s.get("session_id", "")),
            "manifest_chains": len(
                (s.get("ledger_manifest") or {}).get("chains", {}))
            if isinstance(s.get("ledger_manifest"), dict) else 0,
        }
        prev = str(self.chain[-1].get("hash", "")) if self.chain else "0" * 64
        body["prev_hash"] = prev
        body["hash"] = _sha({"prev": prev, **{k: v for k, v in
                                               body.items()
                                               if k != "prev_hash"}})
        self.chain.append(body)
        self.stats["accepted"] += 1
        return dict(body)

    def verify(self) -> dict[str, Any]:
        """离线复核 seq/prev/hash 与字段白名单；digest 绑定真实序列。"""
        prev = "0" * 64
        problems: list[str] = []
        seen: set[str] = set()
        for i, r in enumerate(self.chain):
            if not isinstance(r, dict):
                problems.append("non_dict at %d" % i)
                continue
            if int(r.get("seq", -1)) != i + 1:
                problems.append("seq_gap at %d" % i)
            if str(r.get("prev_hash", "")) != prev:
                problems.append("chain_break at %d" % i)
            body = {k: v for k, v in r.items() if k not in
                    ("hash", "prev_hash")}
            if _sha({"prev": prev, **body}) != str(r.get("hash", "")):
                problems.append("hash_mismatch at %d" % i)
            prev = str(r.get("hash", prev))
            d = str(r.get("digest", ""))
            if d in seen:
                problems.append("duplicate_digest at %d" % i)
            seen.add(d)
            if str(r.get("posture", "")) not in _RANKS:
                problems.append("unknown_posture at %d" % i)
            if not isinstance(r.get("created_at"), (int, float)):
                problems.append("bad created_at at %d" % i)
        rows = [{"seq": int(r.get("seq", 0)),
                 "digest": str(r.get("digest", "")),
                 "posture": str(r.get("posture", "")),
                 "created_at": r.get("created_at", 0)}
                for r in self.chain if isinstance(r, dict)]
        digest = _sha({"ok": not problems, "problems": problems,
                       "rows": rows, "head": prev[:16]})[:16]
        return {"ok": not problems, "problems": problems,
                "entries": len(self.chain), "head": prev[:16],
                "digest": digest,
                "note": "单调序号链; 不证明封条内容真实"}

    def save(self, path: str) -> dict[str, Any]:
        """显式原子落盘；链不自洽时拒绝写, 不把坏链包装成完整文件。"""
        v = self.verify()
        if not v["ok"]:
            return {"ok": False, "reason": "chain not verifiable",
                    "problems": v["problems"]}
        target = os.path.abspath(os.path.expanduser(str(path)))
        parent = os.path.dirname(target)
        try:
            os.makedirs(parent, exist_ok=True)
            body = {"version": 1, "chain": [dict(x) for x in self.chain],
                    "digest": v["digest"]}
            fd, tmp = tempfile.mkstemp(dir=parent, prefix=".seq-",
                                       suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(body, fh, ensure_ascii=False, sort_keys=True,
                          indent=2)
            os.replace(tmp, target)
            return {"ok": True, "path": target, "digest": v["digest"]}
        except Exception as exc:  # noqa: BLE001 - 落盘失败不影响内存账本
            self.stats["save_failures"] += 1
            return {"ok": False, "reason": type(exc).__name__}

    def load(self, path: str) -> dict[str, Any]:
        """显式载入并复核；损坏文件如实拒绝, 不伪造健康。"""
        target = os.path.abspath(os.path.expanduser(str(path)))
        try:
            with open(target, "r", encoding="utf-8") as fh:
                body = json.load(fh)
        except Exception as exc:  # noqa: BLE001
            self.stats["load_failures"] += 1
            return {"ok": False, "reason": type(exc).__name__}
        if (not isinstance(body, dict) or body.get("version") != 1
                or not isinstance(body.get("chain"), list)):
            self.stats["load_failures"] += 1
            return {"ok": False, "reason": "bad sequence file"}
        old = list(self.chain)
        self.chain = [dict(x) for x in body["chain"]]
        v = self.verify()
        if not v["ok"] or str(body.get("digest", "")) != v["digest"]:
            self.chain = old
            self.stats["load_failures"] += 1
            return {"ok": False, "reason": "sequence file not verifiable",
                    "problems": v["problems"]}
        return {"ok": True, "entries": len(self.chain),
                "digest": v["digest"], "path": target}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "verify": self.verify(),
                "note": "显式 opt-in 落盘; 默认进程内"}


def guard_restore(seal: Any, *, current_posture: str,
                  sequence: SealSequence,
                  bleed_sink: Any = None) -> dict[str, Any]:
    """恢复前的单调性守卫；命中任一规则即拒绝, **不改当前姿态**。

    纯判定 (除可选失血回调外无副作用)；``SealSequence.accept`` 由调用方
    在放行后显式执行，保证"先拦后记"不被倒置。
    """
    from .session_seal import verify_seal
    check = verify_seal(seal)
    s = seal if isinstance(seal, dict) else {}
    digest = str(s.get("digest", ""))[:16]
    sealed_p = str(s.get("posture", ""))
    cur_p = str(current_posture)
    rules: list[str] = []
    if not check.ok:
        # 损坏封条仍由 v87 restore_gate 走 seal_corrupt 路径
        return {"allowed": False, "rules": ("seal_corrupt",),
                "remedies": ("封条复核失败, 由 restore_gate 记 seal_corrupt",),
                "seal_ok": False, "digest": digest,
                "current_posture": cur_p, "sealed_posture": sealed_p,
                "seq": len(sequence.chain),
                "note": "损坏封条不放行、不当成健康证明"}
    if digest and digest in sequence.seen:
        rules.append("seal_replay")
    latest = sequence.latest
    if latest:
        try:
            if float(s.get("created_at", 0) or 0) < float(
                    latest.get("created_at", 0) or 0):
                rules.append("seal_rollback")
        except (TypeError, ValueError):
            rules.append("seal_rollback")
    if posture_rank(cur_p) > posture_rank(sealed_p):
        rules.append("seal_downgrade_attempt")
    allowed = not rules
    if rules and bleed_sink is not None:
        try:
            bleed_sink("seal_monotonic_violation",
                       detail=";".join(rules)[:180])
        except Exception:  # noqa: BLE001 - 证据层异常不阻断主链
            pass
    return {"allowed": allowed,
            "rules": tuple(rules),
            "remedies": tuple(_REMEDIES[r] for r in rules),
            "seal_ok": True, "digest": digest,
            "current_posture": cur_p, "sealed_posture": sealed_p,
            "seq": len(sequence.chain),
            "seq_digest": sequence.verify()["digest"],
            "note": ("放行: 单调且未洗白制动器" if allowed else
                     "拒绝: 不覆盖当前姿态, 失血已登记")}


class RestoreLedger:
    """每次 restore 尝试 (含被拒的) 的 sha256 账本, 可离线复核。"""

    name = "restore_ledger"

    def __init__(self) -> None:
        self.chain: list[dict[str, Any]] = []
        self.stats = {"attempts": 0, "accepted": 0, "rejected": 0}

    def note(self, *, seal_digest: str, before: str, after: str,
             decision: str, rules: Any = (),
             session_id: str = "") -> dict[str, Any]:
        d = str(decision)
        rs = [str(x) for x in (rules or ())]
        body: dict[str, Any] = {
            "seq": len(self.chain) + 1, "kind": "restore_attempt",
            "seal_digest": str(seal_digest)[:16],
            "before": str(before), "after": str(after),
            "decision": d if d in _DECISIONS else "rejected",
            "rules": rs, "session_id": str(session_id),
        }
        prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
        body["prev_hash"] = prev
        body["hash"] = _sha({"prev": prev, **{k: v for k, v in
                                               body.items()
                                               if k != "prev_hash"}})
        self.chain.append(body)
        self.stats["attempts"] += 1
        key = "accepted" if body["decision"] == "accepted" else "rejected"
        self.stats[key] += 1
        return dict(body)

    def verify(self) -> dict[str, Any]:
        prev = "0" * 64
        problems: list[str] = []
        for i, r in enumerate(self.chain):
            if not isinstance(r, dict):
                problems.append("non_dict at %d" % i)
                continue
            if int(r.get("seq", -1)) != i + 1:
                problems.append("seq_gap at %d" % i)
            if str(r.get("prev_hash", "")) != prev:
                problems.append("chain_break at %d" % i)
            body = {k: v for k, v in r.items() if k not in
                    ("hash", "prev_hash")}
            if _sha({"prev": prev, **body}) != str(r.get("hash", "")):
                problems.append("hash_mismatch at %d" % i)
            prev = str(r.get("hash", prev))
            dec = str(r.get("decision", ""))
            if dec not in _DECISIONS:
                problems.append("unknown_decision at %d" % i)
            rules = r.get("rules")
            if not isinstance(rules, list):
                problems.append("bad rules at %d" % i)
            elif (dec == "accepted" and rules) or (
                    dec == "rejected" and not rules):
                problems.append("decision_rules_inconsistent at %d" % i)
            if str(r.get("before", "")) not in _RANKS or str(
                    r.get("after", "")) not in _RANKS:
                problems.append("unknown_posture at %d" % i)
            if dec == "rejected" and str(r.get("before", "")) != str(
                    r.get("after", "")):
                problems.append("rejected_changed_posture at %d" % i)
        rows = [{"seq": int(r.get("seq", 0)),
                 "decision": str(r.get("decision", "")),
                 "before": str(r.get("before", "")),
                 "after": str(r.get("after", "")),
                 "rules": list(r.get("rules") or []),
                 "seal_digest": str(r.get("seal_digest", ""))}
                for r in self.chain if isinstance(r, dict)]
        digest = _sha({"ok": not problems, "problems": problems,
                       "rows": rows, "head": prev[:16]})[:16]
        return {"ok": not problems, "problems": problems,
                "entries": len(rows), "head": prev[:16],
                "digest": digest,
                "note": "被拒尝试也留证据; 不含封条正文"}

    def verify_claim(self, claimed: Any) -> dict[str, Any]:
        v = self.verify()
        c = dict(claimed) if isinstance(claimed, dict) else {}
        errs: list[str] = []
        if c.get("digest") != v["digest"]:
            errs.append("digest mismatch")
        if bool(c.get("ok")) != v["ok"]:
            errs.append("ok mismatch")
        return {"ok": not errs, "problems": errs, "recomputed": v}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "verify": self.verify(),
                "note": "进程内账本; 被拒尝试也留痕"}


def report() -> dict[str, Any]:
    return {"name": "seal_sequence", "rules": list(_RULES),
            "ranks": dict(_RANKS),
            "note": "封条单调守卫 + 恢复动作账本; 与 v86 凭证防重放互补"}
