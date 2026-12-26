# -*- coding: utf-8 -*-
"""会话级体验时间线：把多轮尝试串成可离线复核的因果叙事。

已有 ``core/decision_dossier.py`` 证明的是"整场会话的**决策证据**有没有
被重排/回填"，``EffectVerifier`` 证明的是"单个动作有没有生效"。中间还空
着一层：**用户视角的整场体验叙事** —— 哪一轮说了什么任务、判成什么状态、
目标契约推进到几分之几、上一轮建议有没有被采纳、什么时候落了检查点、
什么时候续跑。散落在 ``HandleResult.detail`` / ``status()`` / 审计总线里，
拿不到一条能按顺序复核的链。

本模块只做一件事：把体验层的每次状态转移写成带 seq / ts / prev_hash /
hash 的记录链，可离线重算、可导出、篡改/断链/乱序/回填全判红。

诚实边界：
- 只记录**已经发生**的状态转移，不预测、不补写、不谎称证据；
- 不存像素，只存结构化摘要与结论文本；
- 由 ``ExperienceLoop`` 统一喂入，不参与任何执行裁决。

用法::

    t = SessionTimeline()
    t.note(kind="outcome", goal="导出报表", status="partial", summary="...")
    t.verify(); t.export(); t.report()
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

from . import diag

#: 允许的记录类型；未知类型拒绝写入，避免悄悄塞进不可复核的事件
KINDS = frozenset({"outcome", "checkpoint", "resume", "contract",
                   "drift", "fusion", "handoff", "freshness", "preflight",
                   "scope", "attestation", "channel"})


def _hash(prev: str, body: dict[str, Any]) -> str:
    raw = json.dumps({"prev": prev, **body}, ensure_ascii=False,
                     sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class Verdict:
    ok: bool
    records: int = 0
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "records": self.records, "reason": self.reason}


def verify(chain: list[dict[str, Any]]) -> Verdict:
    """离线复核：seq 连续、ts 非递减、prev 衔接、hash 重算一致、kind 白名单。"""
    prev = "0" * 64
    last_t = -1.0
    for i, r in enumerate(chain):
        if not isinstance(r, dict):
            return Verdict(False, i, "非字典记录")
        if int(r.get("seq", -1)) != i + 1:
            return Verdict(False, i, "seq 断链或乱序")
        if str(r.get("kind", "")) not in KINDS:
            return Verdict(False, i, "未知 kind")
        ts = float(r.get("t", -1.0))
        if ts + 1e-6 < last_t:
            return Verdict(False, i, "时间戳回填/倒序")
        last_t = ts
        if str(r.get("prev_hash", "")) != prev:
            return Verdict(False, i, "prev_hash 不衔接")
        body = {k: v for k, v in r.items() if k not in ("hash", "prev_hash")}
        if _hash(prev, body) != str(r.get("hash", "")):
            return Verdict(False, i, "hash 不一致")
        prev = str(r.get("hash", ""))
    return Verdict(True, len(chain))


class SessionTimeline:
    """跨轮体验叙事；由 ExperienceLoop 喂入，不做裁决。"""
    name = "session_timeline"

    def __init__(self, bus: Any = None) -> None:
        self.bus = bus
        self.chain: list[dict[str, Any]] = []
        self.stats = {"outcome": 0, "checkpoint": 0, "resume": 0,
                      "contract": 0, "drift": 0, "fusion": 0,
                      "handoff": 0, "freshness": 0, "preflight": 0,
                      "scope": 0, "attestation": 0, "channel": 0,
                      "rejected": 0}

    def note(self, *, kind: str, goal: str = "", status: str = "",
             summary: str = "", contract: dict[str, Any] | None = None,
             advice: dict[str, Any] | None = None,
             checkpoint: str = "", t: float | None = None) -> dict[str, Any] | None:
        """写一条真实状态转移；未知 kind 拒绝写入并计数，不静默吞掉。"""
        if kind not in KINDS:
            self.stats["rejected"] += 1
            return None
        body = {"seq": len(self.chain) + 1,
                "t": round(float(t if t is not None else time.monotonic()), 6),
                "kind": kind, "goal": str(goal or ""),
                "status": str(status or ""), "summary": str(summary or ""),
                "contract": self._slim(contract), "advice": self._slim(advice),
                "checkpoint": str(checkpoint or "")}
        prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
        h = _hash(prev, body)
        rec: dict[str, Any] = {**body, "prev_hash": prev, "hash": h}
        self.chain.append(rec)
        self.stats[kind] = self.stats.get(kind, 0) + 1
        self._emit("audit", "cua_session_timeline",
                   {"seq": body["seq"], "kind": kind, "status": body["status"],
                    "hash": h[:12]})
        return rec

    @staticmethod
    def _slim(d: dict[str, Any] | None) -> dict[str, Any]:
        """只保留可复核的标量/短列表, 不把整份报告塞进链。"""
        if not isinstance(d, dict):
            return {}
        keep = ("satisfied", "confirmed", "required", "progress", "pending",
                "stalled", "chain_ok", "records", "kind", "action", "safe",
                "source", "adopted", "resolved", "from_status", "to_status",
                "confidence", "goal", "reason", "hint", "status",
                "attestation", "applicable", "digest")
        out: dict[str, Any] = {}
        for k in keep:
            v = d.get(k)
            if isinstance(v, (bool, int, float, str)):
                out[k] = v
            elif isinstance(v, (list, tuple)):
                out[k] = [str(x) for x in v[:4]]
        return out

    def _emit(self, topic: str, kind: str, payload: dict[str, Any]) -> None:
        if self.bus is None:
            return
        try:
            self.bus.emit(topic, kind, payload)
        except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
            diag.record("session_timeline.emit", ex)

    def verify(self) -> Verdict:
        return verify(self.chain)

    def export(self) -> list[dict[str, Any]]:
        return list(self.chain)

    def report(self) -> dict[str, Any]:
        v = self.verify()
        return {"name": self.name, "ok": v.ok, "records": v.records,
                "reason": v.reason, "stats": dict(self.stats),
                "last": self.chain[-1] if self.chain else None,
                "recent": [dict(x) for x in self.chain[-6:]]}
