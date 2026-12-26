# -*- coding: utf-8 -*-
"""恢复动作后果账本：按**根因维度**验证"做完之后真的好了没有"。

已有的采纳闭环 (`_track_adoption`) 只看两件事：上一轮建议有没有被
采纳、status 有没有变成 achieved。它不区分"根因解除了"和"碰巧达成"，
也不看**具体哪个阻断维度**还挂着。v84 的 forecast 是发出前的静态
预演，v82 的 taxonomy 是单轮裁决。中间空着一层：**跨轮的根因解除
对账**。

真实反例：通道 failure 时给了"修复 provider"，下一轮换了个动作
（不再是同一条建议，采纳闭环的重复计数抓不到），但 ax/ocr 依然
双通道无信号 —— agent 继续在同一个坑里转，结果卡却一路"建议已被
采纳"。

本模块做只读、可离线复核的按维度对账：

- `blockers_of(evidence)` 把结果卡压成 7 个可证伪的阻断维度集合；
- `note(outcome)` 每轮记 `seq / blockers / advice_source / advice_action
  / transitions / ineffective`，写 sha256 链；`transitions` 逐维度给出
  `resolved / persisting / regressed`；
- **关键判据**：上一轮给出的建议 `source` 对应某维度，本轮该维度仍
  `persisting` → 记 `ineffective_remedy`（不改判定，只如实标注并把
  维度名给调用方，由 debrief 升级恢复动作）；
- `verify()` 离线重算 seq / prev_hash / hash / 状态白名单，篡改、
  断链、乱序、未知维度全判红。

诚实边界：维度来自结果卡已声明的结构化字段，不重新观测屏幕、
不证明通道内容正确；`resolved` 只表示"本轮声明里该维度消失"，
不等于系统已修好。不改命令轨迹与闸门。

用法::

    r = RemedyLedger()
    v = r.note(outcome)
    v.ineffective, v.transitions, r.verify(), r.report()
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

#: 阻断维度 -> 对应恢复建议的 next_best.source（用于对账"给过药没"）
BLOCKER_SOURCE: dict[str, str] = {
    "scope_mismatch": "contract_scope",
    "channel_failure": "perception_health",
    "stale_evidence": "observation_freshness",
    "context_switch": "viewport_drift",
    "budget_stop": "effort_ledger",
    "capability_gap": "capability_preflight",
    "suspect_confirmation": "safety_gate",
}
_DIMS = tuple(BLOCKER_SOURCE)
_TRANSITIONS = ("resolved", "persisting", "regressed")


def _dict(x: Any) -> dict[str, Any]:
    return dict(x) if isinstance(x, dict) else {}


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def blockers_of(evidence: Any) -> tuple[str, ...]:
    """从结果卡 evidence 提取结构化阻断维度（只读、可证伪）。"""
    e = _dict(evidence)
    cs = _dict(e.get("contract"))
    ph = _dict(e.get("perception_health"))
    fresh = _dict(e.get("freshness"))
    drift = _dict(e.get("drift"))
    effort = _dict(e.get("effort"))
    rc = _dict(e.get("root_cause"))
    cap = _dict(e.get("preflight"))
    out: list[str] = []
    if bool(cs.get("scope_mismatch")) or cs.get("applicable") is False:
        out.append("scope_mismatch")
    if str(ph.get("status", "")) == "failure":
        out.append("channel_failure")
    if bool(fresh.get("stale")):
        out.append("stale_evidence")
    if bool(drift.get("suspect")):
        out.append("context_switch")
    if bool(effort.get("should_stop")):
        out.append("budget_stop")
    if str(cap.get("status", "")) == "impossible":
        out.append("capability_gap")
    if int(e.get("denied", 0) or 0) > 0 and str(rc.get("primary", "")) == "blocked":
        out.append("suspect_confirmation")
    return tuple(d for d in _DIMS if d in out)


@dataclass(frozen=True)
class RemedyVerdict:
    seq: int = 0
    blockers: tuple[str, ...] = ()
    advice_source: str = ""
    advice_action: str = ""
    transitions: dict[str, str] | None = None
    ineffective: tuple[str, ...] = ()
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "blockers": list(self.blockers),
                "advice_source": self.advice_source,
                "advice_action": self.advice_action,
                "transitions": dict(self.transitions or {}),
                "ineffective": list(self.ineffective),
                "digest": self.digest,
                "note": "resolved 只表示本轮声明里维度消失, 不等于系统已修好"}


class RemedyLedger:
    """跨轮根因解除对账；只读账本, 不改判定与闸门。"""
    name = "remedy_ledger"

    def __init__(self, bus: Any = None) -> None:
        self.bus = bus
        self.chain: list[dict[str, Any]] = []
        self.verdicts: list[RemedyVerdict] = []
        self.stats = {"notes": 0, "resolved": 0, "persisting": 0,
                      "regressed": 0, "ineffective": 0}

    @staticmethod
    def _advice(o: Any) -> tuple[str, str, dict[str, Any]]:
        if isinstance(o, dict):
            d = dict(o)
            nb = d.get("next_best")
            e = _dict(d.get("evidence"))
        else:
            d = o.to_dict() if hasattr(o, "to_dict") else {}
            nb = getattr(o, "next_best", None)
            e = _dict(getattr(o, "evidence", None))
        nb_d = (dict(nb) if isinstance(nb, dict)
                else (nb.to_dict() if nb is not None
                      and hasattr(nb, "to_dict") else {}))
        return (str(nb_d.get("source", "") or ""),
                str(nb_d.get("action", "") or ""), e)

    def peek(self, outcome: Any) -> tuple[dict[str, str], tuple[str, ...]]:
        """只读预看本轮的 transitions / ineffective, **不写链**。

        调用方要在写链前据此决定是否升级恢复动作; 定稿后再 ``note``。
        """
        _src, _action, e = self._advice(outcome)
        cur = blockers_of(e)
        prev = self.verdicts[-1] if self.verdicts else None
        prev_blockers = prev.blockers if prev is not None else ()
        prev_src = prev.advice_source if prev is not None else ""
        transitions: dict[str, str] = {}
        for d in prev_blockers:
            transitions[d] = "resolved" if d not in cur else "persisting"
        for d in cur:
            if d not in prev_blockers:
                transitions[d] = "regressed"
        ineffective = tuple(
            d for d, src_expected in BLOCKER_SOURCE.items()
            if prev_src == src_expected and transitions.get(d) == "persisting")
        return transitions, ineffective

    def note(self, outcome: Any) -> RemedyVerdict:
        """记一轮结果卡并和上一轮按维度对账。"""
        src, action, e = self._advice(outcome)
        cur = blockers_of(e)
        prev = self.verdicts[-1] if self.verdicts else None
        prev_blockers = prev.blockers if prev is not None else ()
        prev_src = prev.advice_source if prev is not None else ""
        transitions: dict[str, str] = {}
        for d in prev_blockers:
            transitions[d] = "resolved" if d not in cur else "persisting"
        for d in cur:
            if d not in prev_blockers:
                transitions[d] = "regressed"
        # 关键判据: 上一轮给过针对该维度的药, 本轮维度仍挂着
        ineffective = tuple(
            d for d, src_expected in BLOCKER_SOURCE.items()
            if prev_src == src_expected and transitions.get(d) == "persisting")
        body: dict[str, Any] = {
            "seq": len(self.chain) + 1,
            "blockers": list(cur), "advice_source": src,
            "advice_action": action, "transitions": transitions,
            "ineffective": list(ineffective)}
        prev_hash = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
        body["prev_hash"] = prev_hash
        body["hash"] = _sha({"prev": prev_hash, **{k: v for k, v in
                                                     body.items()
                                                     if k != "prev_hash"}})
        v = RemedyVerdict(int(body["seq"]), cur, src, action,
                          transitions, ineffective, body["hash"][:16])
        self.chain.append(body)
        self.verdicts.append(v)
        self.stats["notes"] += 1
        for t in transitions.values():
            self.stats[t] = self.stats.get(t, 0) + 1
        self.stats["ineffective"] += len(ineffective)
        return v

    @property
    def ineffective(self) -> tuple[str, ...]:
        return self.verdicts[-1].ineffective if self.verdicts else ()

    def verify(self) -> dict[str, Any]:
        """离线复核链：seq / prev / hash / 维度与转移白名单。"""
        prev = "0" * 64
        for i, r in enumerate(self.chain):
            if not isinstance(r, dict):
                return {"ok": False, "reason": "non-dict at %d" % i}
            if int(r.get("seq", -1)) != i + 1:
                return {"ok": False, "reason": "seq gap at %d" % i}
            if str(r.get("prev_hash", "")) != prev:
                return {"ok": False, "reason": "prev break at %d" % i}
            if any(str(d) not in _DIMS for d in (r.get("blockers") or [])):
                return {"ok": False, "reason": "unknown dimension at %d" % i}
            if any(str(t) not in _TRANSITIONS
                   for t in (r.get("transitions") or {}).values()):
                return {"ok": False, "reason": "bad transition at %d" % i}
            body = {k: v for k, v in r.items() if k not in ("hash",
                                                             "prev_hash")}
            if _sha({"prev": prev, **body}) != r["hash"]:
                return {"ok": False, "reason": "hash mismatch at %d" % i}
            prev = str(r["hash"])
        return {"ok": True, "records": len(self.chain), "head": prev[:16],
                "note": "链内复核; 与跨账本不变量互补"}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "dimensions": list(_DIMS),
                "last": self.verdicts[-1].to_dict()
                if self.verdicts else None,
                "chain": [dict(x) for x in self.chain],
                "verify": self.verify(),
                "note": "只读按维度对账; 不重新观测屏幕、不证明通道修复"}
