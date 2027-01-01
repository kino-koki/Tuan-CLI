# -*- coding: utf-8 -*-
"""连续视觉：把 v2 诚实标注的两个弱项做成真实可测的实现。

① 短暂弹窗：帧序列里「出现又消失」的矩形，用变化网格连通域跟踪生命周期，
   保留最佳帧裁剪快照与中心点，供即时定位（不再等 planner 下一轮）。
② 运动目标：变化热区质心 + 速度外推（简化卡尔曼），给出提前量落点。

两者都建立在环形帧缓冲上，与 FrameDifferencer 的 28px patch 网格口径一致。
公开实时视频 API 约 1FPS 的**外部**限制仍在；本模块解决的是
「本机已拿到连续帧时，harness 能不能抓住一闪而过的东西」。
"""
from __future__ import annotations

import io
import math
import time
from dataclasses import dataclass
from typing import Any, Iterable, Optional

try:  # 可选 local/video extra; 未装时诚实降级, 不让整个 tools 包 import 硬崩
    import numpy as np
    from PIL import Image
except ImportError:  # pragma: no cover - 缺可选依赖
    np = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]

from .perception import Frame
from .protocol import Command

PATCH = 28

def _gray(frame: Frame) -> Optional[np.ndarray]:
    if np is None or Image is None:
        return None
    try:
        d = frame.data
        if isinstance(d, np.ndarray):
            a = d
        elif isinstance(d, (bytes, bytearray)):
            a = np.asarray(Image.open(io.BytesIO(bytes(d))).convert("L"), dtype=np.uint8)
        else:
            return None
        if a.ndim == 3: a = a.mean(axis=2).astype(np.uint8)
        return a
    except Exception:
        return None

def _grid_change(prev: np.ndarray, cur: np.ndarray, delta: int = 12) -> np.ndarray:
    mask = np.abs(cur.astype(np.int16) - prev.astype(np.int16)) > delta
    h, w = mask.shape
    gh, gw = max(1, h // PATCH), max(1, w // PATCH)
    g = np.zeros((gh, gw), dtype=float)
    for gy in range(gh):
        for gx in range(gw):
            blk = mask[gy*PATCH:(gy+1)*PATCH, gx*PATCH:(gx+1)*PATCH]
            if blk.size: g[gy, gx] = blk.mean()
    return g

def _components(g: np.ndarray, thresh: float = 0.05) -> list[dict]:
    """网格上的 4 邻域连通域 → bbox / 质心 / 强度。"""
    gh, gw = g.shape
    seen = np.zeros_like(g, dtype=bool)
    out = []
    for gy in range(gh):
        for gx in range(gw):
            if seen[gy, gx] or g[gy, gx] < thresh: continue
            stack, cells = [(gy, gx)], []
            seen[gy, gx] = True
            while stack:
                y, x = stack.pop(); cells.append((y, x, float(g[y, x])))
                for dy, dx in ((1,0),(-1,0),(0,1),(0,-1)):
                    ny, nx = y+dy, x+dx
                    if 0 <= ny < gh and 0 <= nx < gw and not seen[ny, nx] and g[ny, nx] >= thresh:
                        seen[ny, nx] = True; stack.append((ny, nx))
            ys = [c[0] for c in cells]; xs = [c[1] for c in cells]
            wsum = sum(c[2] for c in cells) or 1.0
            cy = sum(c[0]*c[2] for c in cells)/wsum
            cx = sum(c[1]*c[2] for c in cells)/wsum
            out.append({
                "bbox": (min(xs)*PATCH, min(ys)*PATCH,
                         (max(xs)+1)*PATCH, (max(ys)+1)*PATCH),
                "center": ((cx+0.5)*PATCH, (cy+0.5)*PATCH),
                "strength": wsum/len(cells), "cells": len(cells),
            })
    return out

@dataclass
class RingFrame:
    seq: int
    t: float
    frame: Frame
    gray: Optional[np.ndarray] = None

class RingFrames:
    """固定容量环形帧缓冲，带时间戳与序号。"""
    def __init__(self, capacity: int = 64) -> None:
        self.capacity = capacity
        self.buf: list[RingFrame] = []
        self.seq = 0
    def push(self, frame: Frame, t: float | None = None) -> RingFrame:
        self.seq += 1
        r = RingFrame(self.seq, t if t is not None else time.monotonic(), frame, _gray(frame))
        self.buf.append(r)
        if len(self.buf) > self.capacity: self.buf.pop(0)
        return r
    def recent(self, seconds: float) -> list[RingFrame]:
        if not self.buf: return []
        t1 = self.buf[-1].t
        return [r for r in self.buf if t1 - r.t <= seconds]
    def last(self) -> Optional[RingFrame]: return self.buf[-1] if self.buf else None
    def pairs(self) -> Iterable[tuple[RingFrame, RingFrame]]:
        for a, b in zip(self.buf, self.buf[1:]):
            if a.gray is not None and b.gray is not None:
                yield a, b
    def __len__(self): return len(self.buf)

@dataclass
class PopupEvent:
    kind: str                     # appeared | vanished | transient
    bbox: tuple[int, int, int, int]
    center: tuple[float, float]
    born_seq: int
    last_seq: int
    lifetime_frames: int
    snapshot: Optional[bytes] = None
    frame_seq: int = 0

class TransientPopupDetector:
    """以静屏基线跟踪「亮矩形」的生命周期，抓一闪而过的弹窗/菜单。

    关键：用**基线帧**而非相邻帧做差，弹窗持续显示的每一帧都会被观测到，
    因而 lifetime 是真实持续帧数；消失时只产生一次 transient 事件。
    """
    def __init__(self, ring: RingFrames, match_radius: float = 1.6,
                 max_lifetime: int = 12, min_cells: int = 1,
                 miss_tolerance: int = 1, delta: int = 12) -> None:
        self.ring = ring
        self.match_radius = match_radius * PATCH
        self.max_lifetime = max_lifetime
        self.min_cells = min_cells
        self.miss_tolerance = miss_tolerance
        self.delta = delta
        self.baseline: Optional[np.ndarray] = None
        self.tracks: list[dict] = []
        self.events: list[PopupEvent] = []

    def set_baseline(self, frame: Frame | RingFrame) -> None:
        r = frame if isinstance(frame, RingFrame) else RingFrame(0, time.monotonic(), frame, _gray(frame))
        self.baseline = r.gray

    def feed(self, prev: RingFrame, cur: RingFrame) -> list[PopupEvent]:
        """兼容 v3 调用签名；prev 仅在基线未建立时用作基线。"""
        if self.baseline is None:
            self.baseline = prev.gray
        if self.baseline is None or cur.gray is None:
            return []
        if self.baseline.shape != cur.gray.shape:
            self.baseline = cur.gray
            return []
        g = _grid_change(self.baseline, cur.gray, self.delta)
        comps = [c for c in _components(g) if c["cells"] >= self.min_cells]
        used = set(); new_events = []
        for c in comps:
            best, bd = None, self.match_radius
            for i, tr in enumerate(self.tracks):
                if i in used: continue
                dist = math.hypot(c["center"][0]-tr["center"][0],
                                  c["center"][1]-tr["center"][1])
                if dist < bd: best, bd = i, dist
            if best is not None:
                tr = self.tracks[best]; used.add(best)
                tr["center"] = c["center"]; tr["bbox"] = c["bbox"]
                tr["last_seq"] = cur.seq; tr["age"] += 1; tr["misses"] = 0
                if c["strength"] > tr["best_strength"]:
                    tr["best_strength"] = c["strength"]; tr["best_frame"] = cur
            else:
                tr = {"center": c["center"], "bbox": c["bbox"],
                      "born_seq": cur.seq, "last_seq": cur.seq, "age": 1,
                      "misses": 0, "best_frame": cur, "best_strength": c["strength"]}
                self.tracks.append(tr)
                new_events.append(self._ev("appeared", tr, cur.seq))
        # 只有连续 miss 超过容忍才判消失，避免抖动把弹窗切成多次事件
        alive, gone = [], []
        for i, tr in enumerate(self.tracks):
            if i in used:
                alive.append(tr)
            else:
                tr["misses"] += 1
                if tr["misses"] > self.miss_tolerance:
                    gone.append(tr)
                else:
                    alive.append(tr)
        self.tracks = alive
        for tr in gone:
            life = tr["age"]
            ev = self._ev("transient" if life <= self.max_lifetime else "vanished",
                          tr, tr["last_seq"])
            ev.lifetime_frames = life
            ev.snapshot = self._crop(tr["best_frame"], tr["bbox"])
            ev.frame_seq = tr["best_frame"].seq
            new_events.append(ev)
        self.events.extend(new_events)
        return new_events

    @staticmethod
    def _ev(kind: str, tr: dict, seq: int) -> PopupEvent:
        return PopupEvent(kind, tr["bbox"], tr["center"], tr["born_seq"],
                          tr["last_seq"], tr["age"], frame_seq=seq)

    @staticmethod
    def _crop(r: RingFrame, bbox: tuple[int,int,int,int]) -> Optional[bytes]:
        try:
            d = r.frame.data
            if not isinstance(d, (bytes, bytearray)): return None
            im = Image.open(io.BytesIO(bytes(d))).convert("RGB")
            x1,y1,x2,y2 = bbox
            pad = PATCH
            box = (max(0,x1-pad), max(0,y1-pad), min(im.width,x2+pad), min(im.height,y2+pad))
            b = io.BytesIO(); im.crop(box).save(b, format="PNG"); return b.getvalue()
        except Exception: return None

    def transients(self) -> list[PopupEvent]:
        return [e for e in self.events if e.kind == "transient"]

class MotionTracker:
    """质心 + 速度外推（简化 α-β 滤波），给出未来时刻的预测落点。"""
    def __init__(self, alpha: float = 0.7, beta: float = 0.35,
                 max_miss: int = 3) -> None:
        self.alpha, self.beta, self.max_miss = alpha, beta, max_miss
        self.pos: Optional[tuple[float,float]] = None
        self.vel = (0.0, 0.0)
        self.t = 0.0
        self.miss = 0
        self.history: list[dict] = []
    def update(self, center: tuple[float,float], t: float) -> tuple[float,float]:
        dt = max(1e-3, t - self.t) if self.t else 1/30
        if self.pos is None:
            self.pos, self.vel, self.t = center, (0.0, 0.0), t
        else:
            px = self.pos[0] + self.vel[0]*dt; py = self.pos[1] + self.vel[1]*dt
            rx, ry = center[0]-px, center[1]-py
            self.pos = (px + self.alpha*rx, py + self.alpha*ry)
            self.vel = (self.vel[0] + self.beta*rx/dt, self.vel[1] + self.beta*ry/dt)
            self.t = t
        self.miss = 0
        self.history.append({"t": t, "obs": center, "pos": self.pos, "vel": self.vel})
        return self.pos
    def predict(self, t_future: float) -> Optional[tuple[float,float]]:
        if self.pos is None: return None
        dt = max(0.0, t_future - self.t)
        return (self.pos[0] + self.vel[0]*dt, self.pos[1] + self.vel[1]*dt)
    def missed(self) -> bool:
        self.miss += 1
        return self.miss > self.max_miss
    def click_ahead(self, latency_s: float = 0.25) -> Optional[Command]:
        p = self.predict(self.t + latency_s)
        return Command("click", {"x": int(round(p[0])), "y": int(round(p[1]))}) if p else None

class EventDrivenLocator:
    """帧变化即定位：不等 planner 下一轮，把热区直接变成可审查的动作。"""
    def __init__(self, ring: RingFrames, vision: Any = None,
                 popup: Optional[TransientPopupDetector] = None) -> None:
        self.ring, self.vision, self.popup = ring, vision, popup
        self.emitted: list[Command] = []
    def on_pair(self, prev: RingFrame, cur: RingFrame) -> list[Command]:
        if self.popup:
            self.popup.feed(prev, cur)
        if prev.gray is None or cur.gray is None: return []
        comps = _components(_grid_change(prev.gray, cur.gray), thresh=0.12)
        if not comps: return []
        c = max(comps, key=lambda x: x["strength"]*x["cells"])
        if self.vision is not None:
            from .perception import Observation
            obs = Observation(cur.frame)
            cmd = self.vision.click_command(obs, "变化区域")
            if cmd: self.emitted.append(cmd); return [cmd]
        cmd = Command("click", {"x": int(c["center"][0]), "y": int(c["center"][1])})
        self.emitted.append(cmd)
        return [cmd]
