# -*- coding: utf-8 -*-
"""可迁移经验剧本：把"哪条路径被屏幕证据证实过"做成只读先验。

前面几层已经能证明"这轮做成了"、证明"证据没被重排"、把整场串成叙事，
但**跨任务/跨会话的可迁移知识**仍然是空的：下次遇到相似目标，系统还是
从零开始，不会说"上次这条路被证实过、上次那条没成"。已有的
``UndoLedger`` 记的是撤销快照、``decision_dossier`` 记的是决策证据、
``session_timeline`` 记的是本场叙事，都不是"可复用的成功路径"。

本模块的诚实边界比能力更重要：

- **只入库已证实达成**的一轮（``achieved`` + 契约 satisfied + 时间线
  verify 通过）；未达成/无证据/链不干净的如实拒绝并计数。
- 记录的是**只读先验**，``auto_replay=False`` 永远成立；
  ``ExperienceLoop`` 不重放任何命令（重放会产生二次真实副作用）。
- 匹配是**字面指纹 / 可复核线索交集**，不是语义嵌入；
  "字面相似 ≠ 语义相同"写进 advisory，不假装懂语义。
- 每次入库/匹配都写 sha256 哈希链，可离线复核、有界、显式作用域；
  dry-run / guide 下跳过真实副作用的路径会标 ``skipped_modes``，
  advisory 明说"不能据此保证本次真实执行结果"。

用法::

    m = PlaybookMemory()
    m.record(goal="导出报表", status="achieved", commands=[...],
             contract={"satisfied": True, ...}, timeline_ok=True,
             source_hash="...", skipped_modes=["dry-run"])
    m.lookup("导出报表")   # 只读先验, auto_replay=False
    m.verify(); m.note_reuse("导出报表", "achieved")
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any

from . import diag
from .contract_compiler import ContractCompiler

_CONFIDENCES = frozenset({"high", "medium", "low"})
_NOISE = frozenset({"done", "observe", "stop", "wait", "say", "mark"})
_MAX_COMMANDS = 8
_MAX_CLUES = 4


def normalize(goal: str) -> str:
    """字面指纹归一化：仅去空白、小写与尾部标点，不做语义改写。"""
    s = " ".join(str(goal or "").split()).lower()
    return s.rstrip("，。,.！!？?；;：: \t")


def fingerprint(goal: str) -> str:
    return hashlib.sha256(normalize(goal).encode("utf-8")).hexdigest()


def clues_of(goal: str) -> tuple[str, ...]:
    """可复核线索：复用契约编译器的引号/证据从句结果，不另造模糊匹配。"""
    try:
        c = ContractCompiler().compile(goal)
        return tuple(str(x.value) for x in c.criteria)[:_MAX_CLUES]
    except Exception as ex:  # noqa: BLE001 - 线索提取失败如实留空, 不影响主链路
        diag.record("playbook_memory.clues", ex)
        return ()


def _hash(prev: str, body: dict[str, Any]) -> str:
    raw = json.dumps({"prev": prev, **body}, ensure_ascii=False,
                     sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class PlaybookEntry:
    """一条已证实的成功路径（只读先验，绝不可重放）。"""
    seq: int = 0
    goal: str = ""
    fingerprint: str = ""
    clues: tuple[str, ...] = ()
    criteria: tuple[dict[str, Any], ...] = ()
    effective_commands: tuple[str, ...] = ()
    evidence: dict[str, Any] = field(default_factory=dict)
    confidence: str = "low"
    skipped_modes: tuple[str, ...] = ()
    source_hash: str = ""
    status: str = "achieved"
    created_t: float = 0.0
    prev_hash: str = ""
    hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "goal": self.goal,
                "fingerprint": self.fingerprint, "clues": list(self.clues),
                "criteria": [dict(x) for x in self.criteria],
                "effective_commands": list(self.effective_commands),
                "evidence": dict(self.evidence), "confidence": self.confidence,
                "skipped_modes": list(self.skipped_modes),
                "source_hash": self.source_hash, "status": self.status,
                "created_t": round(self.created_t, 6),
                "prev_hash": self.prev_hash, "hash": self.hash,
                "auto_replay": False}


def verify(chain: list[dict[str, Any]]) -> dict[str, Any]:
    """离线复核：seq 连续、prev 衔接、hash 重算、只许 achieved 条目。"""
    prev = "0" * 64
    for i, r in enumerate(chain):
        if not isinstance(r, dict):
            return {"ok": False, "records": i, "reason": "非字典记录"}
        if int(r.get("seq", -1)) != i + 1:
            return {"ok": False, "records": i, "reason": "seq 断链或乱序"}
        if str(r.get("status", "")) != "achieved":
            return {"ok": False, "records": i, "reason": "非证实达成条目"}
        if str(r.get("confidence", "")) not in _CONFIDENCES:
            return {"ok": False, "records": i, "reason": "未知置信度"}
        if str(r.get("prev_hash", "")) != prev:
            return {"ok": False, "records": i, "reason": "prev_hash 不衔接"}
        body = {k: v for k, v in r.items() if k not in ("hash", "prev_hash",
                                                        "auto_replay")}
        if _hash(prev, body) != str(r.get("hash", "")):
            return {"ok": False, "records": i, "reason": "hash 不一致"}
        prev = str(r.get("hash", ""))
    return {"ok": True, "records": len(chain), "reason": ""}


class PlaybookMemory:
    """只读先验库；由 ExperienceLoop 喂入，不参与任何执行裁决。"""
    name = "playbook_memory"

    def __init__(self, bus: Any = None) -> None:
        self.bus = bus
        self.chain: list[dict[str, Any]] = []
        self.lookups: list[dict[str, Any]] = []
        self.reuses: list[dict[str, Any]] = []
        self.usage: dict[str, int] = {}
        self.stats = {"recorded": 0, "rejected": 0, "lookups": 0,
                      "hits": 0, "reuses": 0, "revalidated": 0}
        self._compiler = ContractCompiler()

    def record(self, *, goal: str, status: str, commands: list[str],
               contract: dict[str, Any] | None, timeline_ok: bool,
               source_hash: str = "",
               skipped_modes: list[str] | None = None) -> PlaybookEntry | None:
        """准入严格：只有已证实达成且证据链干净的一轮才入库。"""
        reasons: list[str] = []
        g = str(goal or "").strip()
        if not g:
            reasons.append("空目标")
        if status != "achieved":
            reasons.append("本轮未达成 (%s)" % status)
        if contract is not None and not bool(contract.get("satisfied")):
            reasons.append("目标契约未由屏幕证据证实")
        if not timeline_ok:
            reasons.append("会话时间线复核未通过")
        if reasons:
            self.stats["rejected"] += 1
            self._emit("audit", "cua_playbook_rejected",
                       {"goal": g, "reasons": reasons})
            return None
        eff = tuple(str(x) for x in (commands or [])
                    if str(x).split(" ", 1)[0].strip().lower() not in _NOISE
                    )[:_MAX_COMMANDS]
        modes = tuple(str(x) for x in (skipped_modes or []))
        ev: dict[str, Any] = {"commands": len(eff),
                              "has_contract": contract is not None,
                              "timeline_ok": bool(timeline_ok)}
        if isinstance(contract, dict):
            for k in ("satisfied", "confirmed", "required", "chain_ok",
                      "records", "progress"):
                ev[k] = contract.get(k)
        confidence = ("high" if contract is not None
                      and bool(contract.get("satisfied"))
                      and bool(contract.get("chain_ok"))
                      else "low" if modes else "medium")
        criteria: tuple[dict[str, Any], ...] = ()
        try:
            criteria = tuple(x.to_dict() for x in
                             self._compiler.compile(g).criteria)
        except Exception as ex:  # noqa: BLE001 - 线索提取失败如实留空
            diag.record("playbook_memory.criteria", ex)
        ct = round(time.monotonic(), 6)
        body: dict[str, Any] = {
            "seq": len(self.chain) + 1, "goal": g,
            "fingerprint": fingerprint(g), "clues": list(clues_of(g)),
            "criteria": [dict(x) for x in criteria],
            "effective_commands": list(eff),
            "evidence": ev, "confidence": confidence,
            "skipped_modes": list(modes), "source_hash": str(source_hash or ""),
            "status": "achieved", "created_t": ct}
        prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
        h = _hash(prev, body)
        rec = {**body, "prev_hash": prev, "hash": h}
        self.chain.append(rec)
        self.stats["recorded"] += 1
        e = PlaybookEntry(
            seq=len(self.chain), goal=g, fingerprint=fingerprint(g),
            clues=clues_of(g), criteria=criteria,
            effective_commands=eff, evidence=ev, confidence=confidence,
            skipped_modes=modes, source_hash=str(source_hash or ""),
            status="achieved", created_t=ct, prev_hash=prev, hash=h)
        self._emit("audit", "cua_playbook_recorded",
                   {"seq": e.seq, "goal": e.goal, "confidence": e.confidence,
                    "hash": h[:12]})
        return e

    def lookup(self, goal: str) -> dict[str, Any] | None:
        """只返回**只读先验**；auto_replay 永远 False。"""
        g = str(goal or "")
        self.stats["lookups"] += 1
        fp = fingerprint(g)
        hit: dict[str, Any] | None = None
        match, confidence = "", ""
        for r in reversed(self.chain):
            if str(r.get("fingerprint", "")) == fp:
                hit, match, confidence = r, "exact", "high"
                break
        if hit is None:
            clues = set(clues_of(g))
            best: tuple[int, dict[str, Any]] | None = None
            if clues:
                for r in reversed(self.chain):
                    n = len(clues & {str(x) for x in (r.get("clues") or [])})
                    if n and (best is None or n > best[0]):
                        best = (n, r)
            if best is not None:
                hit, match, confidence = best[1], "clue_overlap", "low"
        self.stats["hits"] += 1 if hit is not None else 0
        if hit is None:
            self.lookups.append({"goal": g, "match": "none"})
            self.lookups = self.lookups[-64:]
            return None
        cmds = [str(x) for x in (hit.get("effective_commands") or [])]
        modes = [str(x) for x in (hit.get("skipped_modes") or [])]
        advisory = ("上次该目标已由屏幕证据证实达成，只读路径: %s。"
                    "这是先验不是指令，不自动重放；本次仍需自己的屏幕证据核实。"
                    % (" / ".join(cmds) if cmds else "（无可复用命令）"))
        if modes:
            advisory += (" 上次为 %s（按设计跳过真实副作用），不能据此保证"
                         "本次真实执行结果。" % "/".join(modes))
        if match == "clue_overlap":
            advisory += " 匹配仅为可复核线索交集，字面相似不等于语义相同。"
        out = {"match": match, "confidence": confidence,
               "entry": dict(hit), "advisory": advisory,
               "auto_replay": False,
               "note": "重放会产生二次真实副作用，属红线"}
        self.usage[fp] = self.usage.get(fp, 0) + 1
        self.lookups.append({"goal": g, "match": match,
                             "fingerprint": str(hit.get("fingerprint", ""))})
        self.lookups = self.lookups[-64:]
        self._emit("audit", "cua_playbook_lookup",
                   {"goal": g, "match": match, "confidence": confidence})
        return out

    def note_reuse(self, goal: str, status: str) -> dict[str, Any]:
        """先验给出去之后，如实记录有没有再次达成（不把"给了建议"当成功）。"""
        rec = {"goal": str(goal or ""), "status": str(status or ""),
               "revalidated": status == "achieved", "t": time.monotonic()}
        self.reuses.append(rec)
        self.reuses = self.reuses[-64:]
        self.stats["reuses"] += 1
        if rec["revalidated"]:
            self.stats["revalidated"] += 1
        return rec

    def _emit(self, topic: str, kind: str, payload: dict[str, Any]) -> None:
        if self.bus is None:
            return
        try:
            self.bus.emit(topic, kind, payload)
        except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
            diag.record("playbook_memory.emit", ex)

    def verify(self) -> dict[str, Any]:
        return verify(self.chain)

    def export(self) -> list[dict[str, Any]]:
        return [dict(x) for x in self.chain]

    def report(self) -> dict[str, Any]:
        v = self.verify()
        return {"name": self.name, "ok": v["ok"], "records": v["records"],
                "reason": v["reason"], "stats": dict(self.stats),
                "latest": dict(self.chain[-1]) if self.chain else None,
                "recent_reuses": [dict(x) for x in self.reuses[-5:]]}
