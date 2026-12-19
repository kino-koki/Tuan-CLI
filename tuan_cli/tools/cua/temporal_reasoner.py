# -*- coding: utf-8 -*-
"""跨帧结构化时间推理：把"连续视频理解"变成无视觉模型也能消费的文本状态。

Skydive 的跨帧时间建模在模型侧（原生连续视频表征）。本模块做 harness
侧的等价物，且在可审计/无视觉维度上更强：

  连续帧 → 帧差网格 → 变化区域质心/面积/轨迹（α-β 速度外推）
        → 瞬时弹窗生命周期事件 → 画面稳定性判定
        → **纯文本时间线**注入 planner prompt（零像素、零图像 token）

于是纯文本模型也能回答"刚才那个菜单是不是一闪而过""目标往哪边移动了"
"画面稳了没有、能不能规划"，而不需要模型具备视觉或视频输入能力。
状态同时写进审计总线，可回放、可核对。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from . import continuous_vision as cv
from . import diag

STABLE_RATIO = 0.02
MAX_EVENTS = 64

@dataclass
class TemporalState:
    frames: int = 0
    window_s: float = 0.0
    stable: bool = True
    changed_ratio: float = 0.0
    bbox: tuple = ()
    center: tuple = ()
    velocity: tuple = (0.0, 0.0)
    prediction: tuple = ()
    popup_events: list = field(default_factory=list)
    timeline: list = field(default_factory=list)
    recommendation: str = "可以规划"

    def to_dict(self) -> dict:
        return {"frames": self.frames, "window_s": round(self.window_s, 3),
                "stable": self.stable, "changed_ratio": round(self.changed_ratio, 5),
                "bbox": list(self.bbox), "center": list(self.center),
                "velocity": [round(x, 2) for x in self.velocity],
                "prediction": list(self.prediction),
                "popup_events": len(self.popup_events),
                "timeline": self.timeline, "recommendation": self.recommendation}

class TemporalReasoner:
    name = "temporal_reasoner"

    def __init__(self, ring: Any = None, bus: Any = None,
                 window_s: float = 1.2, stable_ratio: float = STABLE_RATIO) -> None:
        self.ring = ring
        self.bus = bus
        self.window_s = window_s
        self.stable_ratio = stable_ratio
        self.motion = cv.MotionTracker()
        self.popup = cv.TransientPopupDetector(ring) if ring is not None else None
        self.state = TemporalState()
        self.events: list[dict] = []
        self.stats = {"updates": 0, "changes": 0, "popups": 0,
                      "predictions": 0, "prompt_injections": 0}

    def attach(self, agent: Any) -> "TemporalReasoner":
        """真接线：挂到 agent 的 prompt 钩子与运行时环缓冲。"""
        rt = getattr(agent, "runtime", None)
        if rt is not None:
            self.ring = getattr(rt, "ring", None) or self.ring
            if self.popup is None and self.ring is not None:
                self.popup = cv.TransientPopupDetector(self.ring)
            hooks = getattr(rt, "prompt_hooks", None)
            if hooks is None:
                hooks = []
                rt.prompt_hooks = hooks
            hooks.append(self.inject_prompt)
        self.bus = self.bus or getattr(agent, "bus", None)
        agent.temporal = self
        return self

    def update(self) -> TemporalState:
        """从真实环缓冲重算跨帧状态；不持有也不外送像素。"""
        st = TemporalState()
        try:
            rfs = list(self.ring.recent(self.window_s)) if self.ring is not None else []
            st.frames = len(rfs)
            if rfs:
                st.window_s = rfs[-1].t - rfs[0].t
            last_ratio = 0.0
            timeline: list[dict] = []
            for a, b in zip(rfs, rfs[1:]):
                if a.gray is None or b.gray is None: continue
                g = cv._grid_change(a.gray, b.gray)
                comps = cv._components(g, thresh=0.05)
                ratio = round(float((g > 0).mean()), 5) if hasattr(g, "mean") else 0.0
                last_ratio = ratio
                if comps:
                    c = max(comps, key=lambda x: x["strength"] * x["cells"])
                    center = (float(c["center"][0]), float(c["center"][1]))
                    pos = self.motion.update(center, b.t)
                    vel = self.motion.vel
                    pred = self.motion.predict(b.t + 0.25)
                    if pred: self.stats["predictions"] += 1
                    ev = {"t": round(b.t - rfs[0].t, 3), "kind": "change",
                          "center": [round(x, 1) for x in center],
                          "bbox": [round(x, 1) for x in c.get("bbox", ())],
                          "ratio": ratio,
                          "velocity": [round(x, 1) for x in vel],
                          "predict": [round(x, 1) for x in pred] if pred else []}
                    timeline.append(ev)
                    self.stats["changes"] += 1
                    st.center, st.velocity = pos, vel
                    st.prediction, st.bbox = pred or (), c.get("bbox", ())
                else:
                    self.motion.missed()
                    timeline.append({"t": round(b.t - rfs[0].t, 3),
                                     "kind": "stable", "ratio": ratio})
            # 瞬时弹窗生命周期
            if self.popup is not None and rfs:
                for a, b in zip(rfs, rfs[1:]):
                    try: self.popup.feed(a, b)
                    except Exception as ex: diag.record("temporal_reasoner.popup", ex)
                for p in self.popup.transients()[-8:]:
                    timeline.append({"kind": "popup_" + p.kind,
                                     "bbox": list(p.bbox),
                                     "center": [round(x, 1) for x in p.center],
                                     "lifetime_frames": p.lifetime_frames})
                    st.popup_events.append({"kind": p.kind, "bbox": list(p.bbox),
                                            "lifetime_frames": p.lifetime_frames})
                    self.stats["popups"] += 1
                timeline.sort(key=lambda x: x.get("t", 0.0))
            st.changed_ratio = last_ratio
            st.stable = last_ratio <= self.stable_ratio and not any(
                e["kind"] == "change" for e in timeline[-2:])
            st.timeline = timeline[-MAX_EVENTS:]
            if not st.stable:
                st.recommendation = "画面仍在变化：先 observe 再规划"
            elif st.popup_events:
                st.recommendation = "出现过瞬时弹窗：优先用控件树/编号定位"
            self.state = st
            self.stats["updates"] += 1
            self.events.append({"t": time.monotonic(), **st.to_dict()})
            self.events = self.events[-64:]
            if self.bus is not None:
                try: self.bus.emit("audit", "temporal_state", st.to_dict())
                except Exception as ex: diag.record("temporal_reasoner.emit", ex)
            return st
        except Exception as ex:
            diag.record("temporal_reasoner.update", ex)
            self.state = st
            return st

    def render_text(self) -> str:
        """纯文本跨帧时间线：给无视觉模型看，零像素。"""
        st = self.state
        if st.frames < 2:
            return "跨帧时间状态：帧不足，暂不提供时间推理。\n"
        lines = [f"跨帧时间状态（最近 {st.frames} 帧 / {st.window_s:.2f}s，"
                 f"变化率 {st.changed_ratio:.3f}，"
                 f"{'稳定' if st.stable else '仍在变化'}）：\n"]
        for e in st.timeline[-12:]:
            if e["kind"] == "stable":
                lines.append(f"  [t={e['t']:.2f}] 画面静止\n")
            elif e["kind"] == "change":
                lines.append(f"  [t={e['t']:.2f}] 变化区域 中心{e['center']} "
                             f"速度{e['velocity']} 预测落点{e['predict']}\n")
            elif e["kind"].startswith("popup_"):
                lines.append(f"  [事件] {e['kind']} 位置{e['center']} "
                             f"持续{e['lifetime_frames']}帧\n")
        lines.append(f"建议：{st.recommendation}\n")
        return "".join(lines)

    def inject_prompt(self, prompt: str) -> str:
        """Runtime 的 prompt 钩子：把跨帧状态注入规划器输入。"""
        if self.ring is None or len(getattr(self.ring, "buf", [])) < 2:
            return prompt
        self.update()
        self.stats["prompt_injections"] += 1
        return prompt + "\n" + self.render_text()

    def report(self) -> dict:
        return {"name": self.name, "stats": dict(self.stats),
                "state": self.state.to_dict(), "text": self.render_text(),
                "has_pixels": False, "events": len(self.events)}
