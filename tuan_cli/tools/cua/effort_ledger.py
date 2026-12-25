# -*- coding: utf-8 -*-
"""动作预算账本：哪些动作真的推进了目标，哪一段在空烧预算。

前面几层能证明"目标有没有被屏幕证据证实"、把整场串成叙事，但没有回答
用户最直觉的那个问题：**我花了多少动作，卡在哪一步，哪几下是白点的**。
Agent 在 stall 时仍会一轮轮重复 `observe` / `click`，体验上就是"明明没
进展还在烧时间"。已有的 `advice_escalation` 只升级文案，没有基于轨迹的
停止条件。

本模块做**可证、只读**的归因，不假装懂反事实：

- 每个动作记 `cmd / ok / skipped / transitions / fusion / drift`，
  `productive` 只在该动作对应的契约链记录里确有 `confirmed` 转移时为
  True；**没有契约时如实 `unknown`**，不猜。
- `drought` 连续无推进段、`wasted_ratio`、`longest_drought` 全部由记录
  重算；`should_stop` 在连续 ≥ `drought_limit` 个无进展且契约未满足时
  为 True，给出**具体停止理由**，不再重复原样建议。
- "最小充分轨迹"只列**发生过推进的动作**，并明说"不保证反事实等价、
  不自动重放"—— 去掉某动作是否仍能达成，本模块不证明。
- 每次记录写 sha256 链，可离线复核；不存像素、不改命令轨迹与闸门。

用法::

    e = EffortLedger()
    e.note(cmd="click 10 10", ok=True, transitions={"ocr_contains:完成": "confirmed"})
    e.report()  # productive / drought / should_stop / sufficient_trace / hint
    verify(e.export())
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

#: 动作成效分类
OUTCOMES = frozenset({"productive", "unproductive", "unknown"})


def _hash(prev: str, body: dict[str, Any]) -> str:
    raw = json.dumps({"prev": prev, **body}, ensure_ascii=False,
                     sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def verify(chain: list[dict[str, Any]]) -> dict[str, Any]:
    """离线复核：seq 连续、prev 衔接、hash 重算、outcome 白名单。"""
    prev = "0" * 64
    for i, r in enumerate(chain):
        if not isinstance(r, dict):
            return {"ok": False, "records": i, "reason": "非字典记录"}
        if int(r.get("seq", -1)) != i + 1:
            return {"ok": False, "records": i, "reason": "seq 断链或乱序"}
        if str(r.get("outcome", "")) not in OUTCOMES:
            return {"ok": False, "records": i, "reason": "未知 outcome"}
        if str(r.get("prev_hash", "")) != prev:
            return {"ok": False, "records": i, "reason": "prev_hash 不衔接"}
        body = {k: v for k, v in r.items() if k not in ("hash", "prev_hash")}
        if _hash(prev, body) != str(r.get("hash", "")):
            return {"ok": False, "records": i, "reason": "hash 不一致"}
        prev = str(r.get("hash", ""))
    return {"ok": True, "records": len(chain), "reason": ""}


@dataclass(frozen=True)
class EffortRecord:
    seq: int
    cmd: str
    ok: bool
    skipped: bool
    outcome: str
    transitions: tuple[str, ...]
    fusion: str
    drift: str
    t: float
    prev_hash: str
    hash: str

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "cmd": self.cmd, "ok": self.ok,
                "skipped": self.skipped, "outcome": self.outcome,
                "transitions": list(self.transitions), "fusion": self.fusion,
                "drift": self.drift, "t": round(self.t, 6),
                "prev_hash": self.prev_hash, "hash": self.hash}


class EffortLedger:
    """轨迹级成本归因；由 ExperienceLoop 喂入，不做裁决、不重放。"""
    name = "effort_ledger"

    def __init__(self, *, drought_limit: int = 4, bus: Any = None) -> None:
        self.drought_limit = max(1, int(drought_limit))
        self.bus = bus
        self.chain: list[dict[str, Any]] = []
        self.stats = {"actions": 0, "productive": 0, "unproductive": 0,
                      "unknown": 0, "skipped": 0, "stop_signals": 0}

    def note(self, *, cmd: str = "", ok: bool = False, skipped: bool = False,
             transitions: dict[str, str] | None = None,
             has_contract: bool = False, contract_satisfied: bool = False,
             fusion: str = "", drift: str = "",
             t: float | None = None) -> EffortRecord:
        """记一个真实动作；`transitions` 来自契约链本次记录的转移。"""
        tr = transitions or {}
        confirmed = [k for k, v in tr.items() if v == "confirmed"]
        if not has_contract:
            outcome = "unknown"   # 没设契约就不假装知道有没有推进
        elif confirmed:
            outcome = "productive"
        else:
            outcome = "unproductive"
        body: dict[str, Any] = {"seq": len(self.chain) + 1, "cmd": str(cmd or ""),
                "ok": bool(ok), "skipped": bool(skipped),
                "outcome": outcome, "transitions": sorted(confirmed),
                "fusion": str(fusion or ""), "drift": str(drift or ""),
                "t": round(float(t if t is not None else time.monotonic()), 6)}
        prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
        h = _hash(prev, body)
        rec = {**body, "prev_hash": prev, "hash": h}
        self.chain.append(rec)
        self.stats["actions"] += 1
        self.stats[outcome] = self.stats.get(outcome, 0) + 1
        if skipped:
            self.stats["skipped"] += 1
        if self.should_stop(contract_satisfied=contract_satisfied):
            self.stats["stop_signals"] += 1
        return EffortRecord(
            seq=len(self.chain), cmd=str(body["cmd"]), ok=bool(body["ok"]),
            skipped=bool(body["skipped"]), outcome=outcome,
            transitions=tuple(sorted(confirmed)), fusion=str(body["fusion"]),
            drift=str(body["drift"]), t=float(body["t"]),
            prev_hash=prev, hash=h)

    # ------------------------------------------------------------ 归因
    def _drought(self) -> tuple[int, int]:
        cur = best = 0
        for r in self.chain:
            if r["outcome"] == "unproductive":
                cur += 1
                best = max(best, cur)
            else:
                cur = 0
        return cur, best

    def should_stop(self, *, contract_satisfied: bool = False) -> bool:
        """连续无进展达到阈值且目标未证实 —— 基于轨迹的停止条件。"""
        if contract_satisfied:
            return False
        cur, _ = self._drought()
        return cur >= self.drought_limit and len(self.chain) >= self.drought_limit

    def sufficient_trace(self) -> list[str]:
        """只列**发生过推进**的动作；不声称反事实等价，不自动重放。"""
        return [str(r["cmd"]) for r in self.chain
                if r["outcome"] == "productive" and str(r["cmd"])]

    def hint(self) -> str:
        cur, best = self._drought()
        if not self.chain:
            return "尚无动作记录"
        if self.should_stop():
            return ("连续 %d 个动作未推进任何契约条件（最长空转段 %d）："
                    "停止重试同一路径，先重取屏 / 核对坐标与权限 / "
                    "确认是否切错界面，必要时交给人审阅"
                    % (cur, best))
        if cur:
            return ("当前连续 %d 个动作无契约推进；本场 %d/%d 个动作产生过"
                    "可观测推进，最长空转段 %d"
                    % (cur, self.stats["productive"], self.stats["actions"], best))
        return ("本场 %d 个动作中 %d 个产生过可观测推进"
                % (self.stats["actions"], self.stats["productive"]))

    def verify(self) -> dict[str, Any]:
        return verify(self.chain)

    def export(self) -> list[dict[str, Any]]:
        return [dict(x) for x in self.chain]

    def report(self, *, contract_satisfied: bool = False) -> dict[str, Any]:
        cur, best = self._drought()
        v = self.verify()
        act = max(1, self.stats["actions"])
        return {"name": self.name, "ok": v["ok"], "records": v["records"],
                "reason": v["reason"], "stats": dict(self.stats),
                "drought": cur, "longest_drought": best,
                "wasted_ratio": round(self.stats["unproductive"] / act, 4),
                "should_stop": self.should_stop(
                    contract_satisfied=contract_satisfied),
                "sufficient_trace": self.sufficient_trace(),
                "trace_note": "只列发生过推进的动作；不保证反事实等价、不自动重放",
                "hint": self.hint(),
                "drought_limit": self.drought_limit}
