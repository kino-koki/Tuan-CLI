# -*- coding: utf-8 -*-
"""结果卡决策签名：卡片与时间线叙事必须说的是同一张卡。

`SessionTimeline` 的 `outcome` 事件写了 `status` 与 `human_summary`
（**自由文本**），`handoff` 的 `outcomes` 是独立复制的另一份，
`cross_ledger_invariants` 的 I17 只重算卡片内部 `root_cause` 的摘要。
于是有个空档：把移交包里某张结果卡的 `status` 从 `partial` 改成
`achieved`、或把 `next_best` 换掉，只要不改 `root_cause.digest`，
链内哈希仍然自洽、I17 仍然通过 —— **卡片与叙事脱节没人抓**。

本模块把每张结果卡的结论压成稳定签名，并在会话时间线里写一条
对应的 `attestation` 事件，让三处（运行时卡片 / 时间线事件 / 移交包）
可以离线逐条对账：

- `attest(outcome)` 取固定的语义字段（status / goal / confidence /
  next_best / 关键计数 / contract 适用性 / root_cause 摘要 /
  建议可执行性），不含自由文本与时间戳，稳定可重算；
- `verify_package(pkg)` 对 `outcomes` 逐张重算，与随包
  `attestations` 声明及时间线 `attestation` 事件三方比对；
  改写卡片、改写声明、改写事件、增删卡片、乱序都会判红并给出具体
  `mismatches`；
- 纯函数、离线、不改判定、不碰轨迹与闸门。

诚实边界：签名只保证**结论字节一致**，不证明结论当时的判断正确；
时间线 `outcome` 事件的自由文本仍不参与签名（只做叙事展示）。

用法::

    from tuan_cli.tools.cua.outcome_attestation import attest, verify_package
    a = attest(outcome)
    verify_package(handoff.build(agent.experience))
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from .advice_executability import assess


def _dict(x: Any) -> dict[str, Any]:
    return dict(x) if isinstance(x, dict) else {}


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class Attestation:
    digest: str = ""
    seq: int = 0
    status: str = ""
    goal: str = ""
    confidence: str = ""
    next_source: str = ""

    def body(self) -> dict[str, Any]:
        return {"digest": self.digest, "seq": self.seq,
                "status": self.status, "goal": self.goal,
                "confidence": self.confidence,
                "next_source": self.next_source}

    def to_dict(self) -> dict[str, Any]:
        return self.body()


def attest(outcome: Any, *, seq: int = 0) -> Attestation:
    """对一张结果卡（对象或 to_dict 后的 dict）压稳定签名。"""
    if isinstance(outcome, dict):
        d: dict[str, Any] = dict(outcome)
        status = str(d.get("status", "") or "")
        goal = str(d.get("goal", "") or "")
        conf = str(d.get("confidence", "") or "")
        nb = d.get("next_best")
    else:
        status = str(getattr(outcome, "status", "") or "")
        goal = str(getattr(outcome, "goal", "") or "")
        conf = str(getattr(outcome, "confidence", "") or "")
        nb = getattr(outcome, "next_best", None)
        d = outcome.to_dict() if hasattr(outcome, "to_dict") else {}
    e = _dict(d.get("evidence"))
    if isinstance(nb, dict):
        nb_d: dict[str, Any] = dict(nb)
    elif nb is not None and hasattr(nb, "to_dict"):
        nb_d = dict(nb.to_dict())
    else:
        nb_d = {}
    cs = _dict(e.get("contract"))
    rc = _dict(e.get("root_cause"))
    ae = _dict(e.get("advice_executability"))
    body: dict[str, Any] = {
        "status": status, "goal": goal, "confidence": conf,
        "next_best": {k: nb_d.get(k) for k in
                      ("kind", "action", "why", "safe", "source")},
        "counts": {k: e.get(k) for k in
                   ("commands", "executed", "denied", "cancelled",
                    "skipped", "reason", "path")},
        "contract": {k: cs.get(k) for k in
                     ("satisfied", "applicable", "scope_mismatch",
                      "confirmed", "required", "records")},
        "root_cause": {"primary": rc.get("primary"),
                       "digest": rc.get("digest")},
        "advice_executability": {"status": ae.get("status"),
                                 "digest": ae.get("digest")},
        "advice_forecast": {"status": _dict(e.get("advice_forecast"))
                            .get("status"),
                            "digest": _dict(e.get("advice_forecast"))
                            .get("digest")},
        "perception_health": {"status": _dict(e.get("perception_health"))
                              .get("status")},
        "remedy": {"digest": _dict(e.get("remedy")).get("digest"),
                   "ineffective": _dict(e.get("remedy"))
                   .get("ineffective")},
    }
    # 不含 t / human_summary 自由文本: 签名只锁定结论字节
    return Attestation(_sha(body)[:16], int(seq), status, goal, conf,
                       str(nb_d.get("source", "") or ""))


def verify_package(pkg: dict[str, Any]) -> dict[str, Any]:
    """三方离线对账: 卡片重算 vs 随包声明 vs 时间线 attestation 事件。"""
    if not isinstance(pkg, dict):
        return {"ok": False, "mismatches": ["非字典移交包"],
                "checked": 0, "declared": 0, "events": 0}
    outcomes = [dict(x) for x in (pkg.get("outcomes") or [])
                if isinstance(x, dict)]
    declared = [dict(x) for x in (pkg.get("attestations") or [])
                if isinstance(x, dict)]
    events = [x for x in (_dict(pkg.get("timeline")).get("chain") or [])
              if isinstance(x, dict) and x.get("kind") == "attestation"]
    mism: list[str] = []
    recomputed = [attest(o, seq=i) for i, o in enumerate(outcomes)]
    if len(declared) != len(recomputed):
        mism.append("随包声明数 %d != 结果卡数 %d"
                    % (len(declared), len(recomputed)))
    else:
        for i, (a, d) in enumerate(zip(recomputed, declared)):
            if str(d.get("digest", "")) != a.digest:
                mism.append("第 %d 张卡声明摘要被改写" % i)
            if str(d.get("status", "")) != a.status:
                mism.append("第 %d 张卡声明 status 被改写" % i)
    if len(events) < len(recomputed):
        mism.append("时间线 attestation 事件 %d 条, 少于结果卡 %d 张"
                    % (len(events), len(recomputed)))
    ev_digests = [str(_dict(x.get("contract")).get("attestation", ""))
                  for x in events]
    for i, a in enumerate(recomputed):
        if i >= len(ev_digests):
            break
        if ev_digests[i] != a.digest:
            mism.append("第 %d 张卡与时间线 attestation 事件摘要不一致" % i)
    # 建议可执行性一致性（与卡片内 assessment 对账）
    for i, o in enumerate(outcomes):
        nb = _dict(o.get("evidence")).get("next_best") or o.get("next_best")
        ae = _dict(_dict(o.get("evidence")).get("advice_executability"))
        if nb is not None and ae and ae.get("digest") != assess(nb).digest:
            mism.append("第 %d 张卡建议可执行性摘要无法重算" % i)
    return {"ok": not mism, "mismatches": mism,
            "checked": len(recomputed), "declared": len(declared),
            "events": len(events),
            "digests": [a.digest for a in recomputed],
            "note": "签名只保证结论字节一致, 不证明当时判断正确"}


def report() -> dict[str, Any]:
    return {"name": "outcome_attestation",
            "fields": ["status", "goal", "confidence", "next_best",
                       "counts", "contract", "root_cause",
                       "advice_executability", "advice_forecast",
                       "perception_health", "remedy"],
            "note": "不含自由文本与时间戳; 纯函数离线可重算"}
