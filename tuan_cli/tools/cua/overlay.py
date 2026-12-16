"""透明浮层：画圈、画线、写文字/箭头，用于标注与现场教学。

对齐 Skydive 的「既能替你动手，也能当教练」；Guide 模式只画不点。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from . import diag

@dataclass
class Shape:
    kind: str
    data: dict = field(default_factory=dict)

class Overlay:
    def __init__(self, renderer: Any = None) -> None:
        self.renderer = renderer
        self.shapes: list[Shape] = []

    def circle(self, x: int, y: int, r: int = 24, label: str = "") -> Shape:
        s = Shape("circle", {"x": x, "y": y, "r": r, "label": label})
        return self._add(s)

    def line(self, x1: int, y1: int, x2: int, y2: int) -> Shape:
        return self._add(Shape("line", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}))

    def arrow(self, x1: int, y1: int, x2: int, y2: int) -> Shape:
        return self._add(Shape("arrow", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}))

    def text(self, content: str, x: int = 40, y: int = 40) -> Shape:
        return self._add(Shape("text", {"content": content, "x": x, "y": y}))

    def box(self, x: int, y: int, w: int, h: int, label: str = "") -> Shape:
        return self._add(Shape("box", {"x": x, "y": y, "w": w, "h": h, "label": label}))

    def _add(self, s: Shape) -> Shape:
        self.shapes.append(s)
        if self.renderer:
            try:
                self.renderer(s)
            except Exception as ex:
                diag.record("overlay.renderer", ex, s.kind)
        return s

    def clear(self) -> None:
        self.shapes.clear()

    def impact_preview(self, commands: list[Any]) -> list[Shape]:
        """blast-radius 预览：把将要点的位置先画出来，不产生副作用。"""
        out = []
        for c in commands:
            x, y = getattr(c, "args", {}).get("x"), getattr(c, "args", {}).get("y")
            if x is not None and y is not None:
                out.append(self.circle(int(x), int(y), label=getattr(c, "name", "")))
        return out
