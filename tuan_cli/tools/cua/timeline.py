# -*- coding: utf-8 -*-
"""统一时间线：把视觉变化、用户插话、执行动作、审查结果放在同一坐标系。

解决「跨帧因果对齐」：给定一次点击，能查出它依据的是哪一帧、哪句指令、
哪条审查结论，以及中间有没有被插入的新输入。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

@dataclass(frozen=True)
class Span:
    kind: str        # visual | utterance | action | review | wait
    t0: float
    t1: float
    ref: int = 0     # 关联 event.seq
    label: str = ""

class Timeline:
    def __init__(self, bus: Any) -> None:
        self.bus = bus
        bus.subscribe_any(self._on)

    def _on(self, ev: Any) -> None:
        # 由 EventBus 统一落日志，Timeline 只在查询时投影，避免双写
        pass

    def project(self, since: float = 0.0) -> list[Span]:
        """把事件日志投影成带区间的 span，便于看「动作时画面是否还在变」。"""
        out: list[Span] = []
        evs = self.bus.since(since)
        open_visual: Optional[Any] = None
        for e in evs:
            if e.topic == "visual" and e.kind in ("frame", "frame_changed"):
                if open_visual:
                    out.append(Span("visual", open_visual.t, e.t, open_visual.seq))
                open_visual = e
            elif e.topic == "input" and e.kind in ("utterance", "override"):
                out.append(Span("utterance", e.t, e.t, e.seq, str(e.payload.get("text", ""))[:24]))
            elif e.topic == "action":
                kind = "action" if e.kind in ("execute", "queue_finish") else "wait"
                out.append(Span(kind, e.t, e.t, e.seq, str(e.payload.get("cmd", e.kind))))
            elif e.topic == "review":
                out.append(Span("review", e.t, e.t, e.seq, e.kind))
            elif e.topic == "control":
                out.append(Span("wait", e.t, e.t, e.seq, e.kind))
        if open_visual:
            out.append(Span("visual", open_visual.t, open_visual.t, open_visual.seq))
        return sorted(out, key=lambda s: (s.t0, s.t1))

    def action_context(self, seq: int) -> dict:
        """查一次动作的因果上下文：前一帧、前一句指令、前一条审查。"""
        chain = self.bus.causal_chain(seq)
        ctx: dict[str, Any] = {"chain": [e.kind for e in chain]}
        for e in reversed(chain):
            if e.topic == "visual" and "frame_seq" not in ctx:
                ctx["frame_seq"] = e.seq; ctx["frame_t"] = e.t
            if e.topic == "input" and "utterance" not in ctx:
                ctx["utterance"] = e.payload.get("text", ""); ctx["utterance_t"] = e.t
            if e.topic == "review" and "review" not in ctx:
                ctx["review"] = e.kind; ctx["review_t"] = e.t
        return ctx

    def visual_events_during(self, t0: float, t1: float) -> list[Any]:
        return [e for e in self.bus.since(t0, "visual") if e.t <= t1]
