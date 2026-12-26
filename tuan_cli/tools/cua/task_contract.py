# -*- coding: utf-8 -*-
"""任务契约 + 进度账本：把「说一句任务」编译成可验证的屏幕完成条件。

CUA 体验里最难伪装的断点：此前一次 ``handle`` 的 "已达成" 只表示
**命令流走完了**，不表示**目标真的达成**。点了一个不存在的按钮、在只读
框里 type、弹窗被挡住 —— 命令全部 ok，屏幕毫无变化，结果卡照样判
achieved。v75 的 ``ExperienceLoop`` 用单轮 trace 与效果判定收口了一半，
但跨轮、目标级的"完成条件有没有被屏幕证据证实"仍是空的。

本模块补的两件事：

1. ``Criterion`` / ``TaskContract``：把任务编译成结构化屏幕断言
   （OCR 文本 / 控件名 / 控件数下限 / 帧变化 / 命令真实执行），
   全部基于观测摘要，**绝不存像素**。
2. ``ProgressLedger``：跨多轮 ``handle`` / ``observe`` 逐条件追踪
   pending → confirmed，每次转移写 sha256 哈希链，可离线复核；
   ``satisfied`` 只有在**所有必需条件都被真实观测证实**时才为 True。

诚实边界：
- 没有"refuted"假装能判否；观测不到就如实 pending / stalled。
- 契约是**可选**的：未调用 ``set_contract`` 时 ExperienceLoop 行为逐字
  保持 v75 语义，不把任何现有流程染红。
- ``safe`` 类替代建议与闸门的硬红线无关，本模块不参与任何执行裁决。

用法::

    from tuan_cli.tools.cua.task_contract import Criterion, ProgressLedger
    led = ProgressLedger([Criterion("ocr_contains", "导出成功"),
                          Criterion("ax_contains", "确认")])
    led.note(observation)          # 每次真实观测后调用
    led.status()["satisfied"]      # 是否有屏幕证据证明目标完成
    verify_chain(led.chain)
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any

from . import diag

#: 屏幕证据类判据：界面漂移 suspect 期间不得由观测证实。
SCREEN_KINDS = frozenset({"ocr_contains", "ax_contains",
                          "ax_count_min", "frame_changed"})

#: 允许的判据类型；未知类型一律拒绝建契约，不静默忽略。
KINDS = frozenset({
    "ocr_contains", "ax_contains", "ax_count_min", "frame_changed",
    "command_executed",
})


@dataclass(frozen=True)
class Criterion:
    """一条可验证的完成条件。"""
    kind: str
    value: str = ""
    key: str = ""
    required: bool = True

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError("unknown criterion kind: %s" % self.kind)
        if self.kind == "ax_count_min":
            try:
                int(self.value)
            except (TypeError, ValueError) as exc:
                raise ValueError("ax_count_min needs int value") from exc
        if self.kind in ("ocr_contains", "ax_contains", "command_executed") \
                and not str(self.value):
            raise ValueError("%s needs non-empty value" % self.kind)
        if not self.key:
            object.__setattr__(self, "key", "%s:%s" % (self.kind, self.value))

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "kind": self.kind, "value": str(self.value),
                "required": bool(self.required)}


def summarize(obs: Any) -> dict[str, Any]:
    """观测摘要：只取结构化文本 / 计数 / 帧哈希，绝不存像素。"""
    ax = list(getattr(obs, "ax_tree", []) or [])
    ocr = list(getattr(obs, "ocr", []) or [])
    names = [str(x.get("name", "")) for x in ax if isinstance(x, dict)]
    texts = [str(x.get("text", "")) for x in ocr if isinstance(x, dict)]
    fr = getattr(obs, "frame", None)
    h = ""
    data = getattr(fr, "data", None) if fr is not None else None
    if data:
        h = hashlib.blake2b(bytes(data), digest_size=8).hexdigest()
    return {"ax_names": names, "ocr_texts": texts,
            "ax_count": len(ax), "ocr_count": len(ocr), "frame_hash": h}


def _chain_hash(prev: str, payload: dict[str, Any]) -> str:
    raw = json.dumps({"prev": prev, **payload}, ensure_ascii=False,
                     sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def verify_chain(chain: list[dict[str, Any]]) -> dict[str, Any]:
    """离线复核哈希链：seq 连续、prev 衔接、hash 重算一致。"""
    prev = "0" * 64
    for i, r in enumerate(chain):
        if not isinstance(r, dict):
            return {"ok": False, "reason": "non-dict record at %d" % i}
        if int(r.get("seq", -1)) != i + 1:
            return {"ok": False, "reason": "seq gap at %d" % i}
        if str(r.get("prev_hash", "")) != prev:
            return {"ok": False, "reason": "prev_hash break at %d" % i}
        body = {k: v for k, v in r.items() if k not in ("hash", "prev_hash")}
        if _chain_hash(prev, body) != str(r.get("hash", "")):
            return {"ok": False, "reason": "hash mismatch at %d" % i}
        prev = str(r.get("hash", ""))
    return {"ok": True, "records": len(chain)}


@dataclass
class _State:
    status: str = "pending"        # pending | confirmed | stalled
    evidence: list[dict[str, Any]] = field(default_factory=list)
    misses: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "misses": self.misses,
                "evidence": list(self.evidence[-4:])}


class ProgressLedger:
    """跨轮进度账本；只观测、只判定，不改命令与闸门。"""

    def __init__(self, criteria: list[Criterion], *, stall_after: int = 3,
                 bus: Any = None) -> None:
        self.criteria = list(criteria)
        self.stall_after = max(1, int(stall_after))
        self.bus = bus
        self.states: dict[str, _State] = {
            c.key: _State() for c in self.criteria}
        self.chain: list[dict[str, Any]] = []
        self._prev_summary: dict[str, Any] | None = None
        self._seq = 0
        self.stats = {"observations": 0, "confirms": 0, "stalls": 0,
                      "commands": 0, "suspect_blocks": 0,
                      "fusion_blocks": 0, "fusion_conflicts": 0,
                      "fusion_corroborated": 0, "freshness_blocks": 0,
                      "scope_blocks": 0}
        # v79: 可选跨通道融合引擎; None 时 v76 行为逐字不变
        self.fusion: Any = None
        # v82: 可选契约作用域; 不绑定时不做作用域判定
        self.scope: Any = None
        self.scope_mismatch: bool = False

    # ------------------------------------------------------------ 判定
    def _satisfies(self, c: Criterion, s: dict[str, Any], *,
                   cmd_line: str = "", executed: bool = False,
                   gated: bool = False) -> bool:
        if c.kind == "ocr_contains":
            v = str(c.value)
            return any(v in t for t in s.get("ocr_texts", []))
        if c.kind == "ax_contains":
            v = str(c.value)
            return any(v in n for n in s.get("ax_names", []))
        if c.kind == "ax_count_min":
            return int(s.get("ax_count", 0)) >= int(c.value)
        if c.kind == "frame_changed":
            # 门控复用的是上一次观测, 不是新帧; 不许据此假称"画面变了"
            if gated:
                return False
            prev = self._prev_summary
            return bool(prev and prev.get("frame_hash") and s.get("frame_hash")
                        and prev.get("frame_hash") != s.get("frame_hash"))
        if c.kind == "command_executed":
            return bool(executed) and str(c.value) in cmd_line
        return False

    def note(self, obs: Any = None, *, cmd_line: str = "",
             executed: bool = False, summary: dict[str, Any] | None = None,
             gated: bool = False, suspect: bool = False,
             fusion_verdicts: dict[str, Any] | None = None,
             evidence_stale: bool = False,
             t: float | None = None) -> list[str]:
        """喂一次真实观测 (或摘要) + 可选命令回执，返回本轮新确认的 key。"""
        s = summary if summary is not None else summarize(obs)
        self.stats["observations"] += 1
        if cmd_line:
            self.stats["commands"] += 1
        newly: list[str] = []
        transitions: dict[str, str] = {}
        # v82: 作用域不一致时, 无论判据是否已 confirmed, 本轮都如实
        # 记一次"旧尺子被阻断"; 否则 confirmed 状态会 continue 掉整轮,
        # 让上一目标的达成状态静默沿用成新目标的达成依据。
        if self.scope_mismatch and any(c.kind in SCREEN_KINDS
                                       for c in self.criteria):
            self.stats["scope_blocks"] += 1
        # v79: 融合裁决优先于单通道命中 —— 冲突/单通道/仅帧变化都不许
        # 把判据判成"已由屏幕证据证实"。不传 fusion 时完全跳过。
        fv: dict[str, Any] = fusion_verdicts or {}
        if self.fusion is not None and not fv:
            try:
                fv = self.fusion.assess_all(self.criteria, s)
            except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
                diag.record("task_contract.fusion", ex)
                fv = {}
        fv_slim: dict[str, Any] = {}
        for c in self.criteria:
            v = fv.get(c.key)
            if v is None:
                continue
            d = v.to_dict() if hasattr(v, "to_dict") else dict(v)
            fv_slim[c.key] = {"verdict": d.get("verdict"),
                              "allow_confirm": bool(d.get("allow_confirm")),
                              "supports": d.get("supports"),
                              "contradicts": d.get("contradicts")}
            if d.get("verdict") == "conflict":
                self.stats["fusion_conflicts"] += 1
            elif d.get("verdict") == "corroborated":
                self.stats["fusion_corroborated"] += 1
        for c in self.criteria:
            st = self.states[c.key]
            if st.status == "confirmed":
                continue
            # v78: 界面疑似已切走时, 屏幕类判据不得由本次观测证实 ——
            # 否则会把别处界面的文字误当成目标达成证据。如实计数与留痕。
            screen_blocked = bool(suspect) and c.kind in SCREEN_KINDS
            # v80: 证据过期与界面漂移是两个独立根因 —— 前者是时间维度,
            # 后者是界面来源维度; 都阻断屏幕类判据但分别计数留痕。
            # v82: 契约属于别的目标时, 本轮屏幕证据不得证实旧尺子
            scope_blocked = (bool(self.scope_mismatch)
                             and c.kind in SCREEN_KINDS)
            stale_blocked = bool(evidence_stale) and c.kind in SCREEN_KINDS
            if screen_blocked:
                self.stats["suspect_blocks"] += 1
            if stale_blocked:
                self.stats["freshness_blocks"] += 1
            fusion_ok = True
            if fv_slim and c.key in fv_slim:
                fusion_ok = bool(fv_slim[c.key]["allow_confirm"])
                if not fusion_ok:
                    self.stats["fusion_blocks"] += 1
            if (not screen_blocked and not stale_blocked
                    and not scope_blocked and fusion_ok
                    and self._satisfies(c, s, cmd_line=cmd_line,
                                        executed=executed, gated=gated)):
                st.status = "confirmed"
                st.evidence.append({"seq": self._seq + 1, "cmd": cmd_line,
                                    "kind": c.kind, "value": str(c.value),
                                    "ax_count": s.get("ax_count"),
                                    "ocr_count": s.get("ocr_count"),
                                    "frame_hash": s.get("frame_hash")})
                transitions[c.key] = "confirmed"
                newly.append(c.key)
                self.stats["confirms"] += 1
            else:
                st.misses += 1
                if st.misses >= self.stall_after and st.status != "stalled":
                    st.status = "stalled"
                    transitions[c.key] = "stalled"
                    self.stats["stalls"] += 1
        self._prev_summary = s
        self._seq += 1
        body = {"seq": self._seq, "t": round(float(t if t is not None
                                                   else time.monotonic()), 6),
                "cmd": cmd_line, "transitions": transitions,
                "ax_sig": hashlib.blake2b(
                    "|".join(s.get("ax_names", [])).encode(),
                    digest_size=6).hexdigest(),
                "ocr_sig": hashlib.blake2b(
                    "|".join(s.get("ocr_texts", [])).encode(),
                    digest_size=6).hexdigest(),
                "frame_hash": s.get("frame_hash", ""),
                "gated": bool(gated), "suspect": bool(suspect),
                "evidence_stale": bool(evidence_stale),
                "scope_mismatch": bool(self.scope_mismatch),
                "fusion": fv_slim or None}
        rec = {**body, "prev_hash": self.chain[-1]["hash"] if self.chain
               else "0" * 64}
        rec["hash"] = _chain_hash(rec["prev_hash"], body)
        self.chain.append(rec)
        self._emit("audit", "task_contract_progress",
                   {"seq": self._seq, "confirmed": newly,
                    "transitions": transitions, "satisfied": self.status()["satisfied"]})
        return newly

    def _emit(self, topic: str, kind: str, payload: dict[str, Any]) -> None:
        if self.bus is None:
            return
        try:
            self.bus.emit(topic, kind, payload)
        except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
            diag.record("task_contract.emit", ex)

    # ------------------------------------------------------------ 出口
    def status(self) -> dict[str, Any]:
        req = [c for c in self.criteria if c.required]
        confirmed = sum(1 for c in req if self.states[c.key].status == "confirmed")
        stalled = [c.key for c in req if self.states[c.key].status == "stalled"]
        pending = [c.key for c in req if self.states[c.key].status == "pending"]
        return {"satisfied": bool(req) and confirmed == len(req),
                "suspect_blocks": int(self.stats["suspect_blocks"]),
                "fusion_blocks": int(self.stats["fusion_blocks"]),
                "fusion_conflicts": int(self.stats["fusion_conflicts"]),
                "fusion_corroborated": int(self.stats["fusion_corroborated"]),
                "freshness_blocks": int(self.stats["freshness_blocks"]),
                "scope_blocks": int(self.stats["scope_blocks"]),
                "scope_mismatch": bool(self.scope_mismatch),
                "confirmed": confirmed, "required": len(req),
                "progress": (confirmed / len(req)) if req else 0.0,
                "pending": pending, "stalled": stalled,
                "criteria": [c.to_dict() for c in self.criteria],
                "states": {k: v.to_dict() for k, v in self.states.items()},
                "chain_ok": verify_chain(self.chain)["ok"],
                "records": len(self.chain),
                "stats": dict(self.stats)}

    def next_hint(self) -> str:
        """给未满足条件的具体下一步，不是空泛文案。"""
        s = self.status()
        if s["satisfied"]:
            return "目标契约已由屏幕证据证实"
        if s["stalled"]:
            return ("契约条件 %s 多次观测仍未证实：检查是否走错界面 / "
                    "权限不足 / 后端无真实帧，必要时重取屏或换定位方式"
                    % ", ".join(s["stalled"][:3]))
        return ("目标契约 %d/%d 已证实，剩余 %s：继续按屏幕证据推进，"
                "不要仅凭命令流判完成"
                % (s["confirmed"], s["required"], ", ".join(s["pending"][:3]) or "无"))

    def export(self) -> list[dict[str, Any]]:
        return list(self.chain)

    def report(self) -> dict[str, Any]:
        s = self.status()
        s["name"] = "task_contract"
        s["hint"] = self.next_hint()
        return s
