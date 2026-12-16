"""状态与视觉层（第 3 层）：帧差门控 + 降采样 + 结构化信息优先。

对齐方案：结构化 API（无障碍树 / DOM / OCR）优先，只有失败才截图；
截图前做 change-gated 与 downscale，这是 token 成本与延迟的主要杠杆，
也减少离开本机的屏幕内容。
"""
from __future__ import annotations

import hashlib
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

@dataclass
class Frame:
    data: Any = None                 # 像素数据 / 路径 / base64，由采集器决定
    width: int = 0
    height: int = 0
    ts: float = field(default_factory=time.monotonic)
    digest: str = ""
    app: str = ""
    changed_ratio: float = 0.0

@dataclass
class Observation:
    frame: Optional[Frame]
    ax_tree: list[dict] = field(default_factory=list)   # 无障碍树 / DOM
    ocr: list[dict] = field(default_factory=list)
    app: str = ""
    reason: str = ""

    @property
    def structured(self) -> bool:
        return bool(self.ax_tree or self.ocr)

class Perception:
    def __init__(self,
                 capture: Optional[Callable[[], Frame]] = None,
                 ax_provider: Optional[Callable[[], list[dict]]] = None,
                 ocr_provider: Optional[Callable[[Frame], list[dict]]] = None,
                 change_threshold: float = 0.004,
                 max_width: int = 1280,
                 history: int = 64) -> None:
        self.capture = capture
        self.ax_provider = ax_provider
        self.ocr_provider = ocr_provider
        self.change_threshold = change_threshold
        self.max_width = max_width
        self.states: deque[Observation] = deque(maxlen=history)
        self._last_digest = ""
        self.stats = {"captured": 0, "sent": 0, "gated": 0, "structured": 0}

    @staticmethod
    def digest_of(frame: Frame) -> str:
        raw = frame.data
        if isinstance(raw, (bytes, bytearray)):
            return hashlib.blake2b(bytes(raw), digest_size=8).hexdigest()
        return hashlib.blake2b(repr(raw).encode(), digest_size=8).hexdigest()

    def _downscale(self, frame: Frame) -> Frame:
        if frame.width and frame.width > self.max_width:
            scale = self.max_width / frame.width
            frame.width = int(frame.width * scale)
            frame.height = int(frame.height * scale)
            frame.changed_ratio = min(1.0, frame.changed_ratio)
        return frame

    def observe(self, force: bool = False, reason: str = "") -> Observation:
        """先走结构化信息；需要像素时再做帧差门控。"""
        ax = self.ax_provider() if self.ax_provider else []
        if ax:
            self.stats["structured"] += 1
            obs = Observation(None, ax_tree=ax, reason=reason or "ax_tree")
            self.states.append(obs)
            return obs
        if not self.capture:
            return Observation(None, reason="no_capture_backend")
        frame = self._downscale(self.capture())
        self.stats["captured"] += 1
        frame.digest = self.digest_of(frame)
        changed = frame.digest != self._last_digest
        if not changed and not force:
            self.stats["gated"] += 1
            return Observation(None, reason="frame_gated")
        self._last_digest = frame.digest
        self.stats["sent"] += 1
        ocr = self.ocr_provider(frame) if self.ocr_provider else []
        obs = Observation(frame, ocr=ocr, app=frame.app, reason=reason or "frame_changed")
        self.states.append(obs)
        return obs

    def fresh_frames(self, n: int = 1) -> list[Frame]:
        return [o.frame for o in list(self.states)[-n:] if o.frame is not None]

    def last(self) -> Optional[Observation]:
        return self.states[-1] if self.states else None
