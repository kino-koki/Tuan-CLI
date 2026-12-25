# -*- coding: utf-8 -*-
"""纯文本路线的观测增强：把结构化树编号成文本清单 + 观测充分性门控。

「模型没有视觉能力」时仍能做空间指代，靠的不是截屏，而是把
AX/DOM/OCR 结构化项编号后作为纯文本送进模型：

    [1] 保存 按钮 @ (120, 40)
    [2] TreeTarget 窗口 @ (550, 320)

模型输出「点 2」或「#2」，由本层解析回坐标。全程不产生图像 token，
`decision_model_receives_image` 保持 false。

充分性门控是安全件：结构化项缺失、目标不在观测内、或命中项没有几何
信息时，明确返回 ``insufficient_observation`` 并拒绝出点击命令，而不是
让文本模型猜坐标。这与 harness 侧 fail-closed 口径一致。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from .perception import Observation

@dataclass
class NumberedNode:
    index: int
    label: str
    kind: str
    center: Optional[tuple[int, int]]
    source: str

    def to_dict(self) -> dict:
        return {"index": self.index, "label": self.label, "kind": self.kind,
                "center": list(self.center) if self.center else None,
                "source": self.source}

@dataclass
class Sufficiency:
    score: float
    sufficient: bool
    reason: str
    matched_indices: list[int] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"score": round(self.score, 3), "sufficient": self.sufficient,
                "reason": self.reason, "matched_indices": self.matched_indices}

def _label(item: dict) -> str:
    return str(item.get("name") or item.get("text") or item.get("label") or "").strip()

def _center(item: dict) -> Optional[tuple[int, int]]:
    box = item.get("box") or item.get("rect") or {}
    if isinstance(box, dict) and "x" in box and "y" in box:
        return (int(box["x"] + box.get("w", 0) / 2), int(box["y"] + box.get("h", 0) / 2))
    c = item.get("center")
    if c and isinstance(c, (list, tuple)) and len(c) >= 2:
        return (int(c[0]), int(c[1]))
    return None

class TextualObservation:
    """结构化观测的纯文本编号视图；不持有、不读取任何像素帧。"""
    def __init__(self, nodes: Optional[list[NumberedNode]] = None,
                 app: str = "", reason: str = "") -> None:
        self.nodes = nodes or []
        self.app, self.reason = app, reason
        self.image_to_model = False

    @classmethod
    def from_observation(cls, obs: Observation) -> "TextualObservation":
        nodes: list[NumberedNode] = []
        seen: set[tuple[str, Any]] = set()
        for source, items in (("ax", obs.ax_tree or []), ("ocr", obs.ocr or [])):
            for it in items:
                if not isinstance(it, dict): continue
                lab = _label(it)
                c = _center(it)
                key = (lab.lower(), c)
                if not lab or key in seen: continue
                seen.add(key)
                nodes.append(NumberedNode(
                    len(nodes) + 1, lab,
                    str(it.get("kind") or it.get("role") or source), c, source))
        return cls(nodes, obs.app, obs.reason or "textual_observation")

    def signature(self) -> str:
        """视图内容指纹：用于证明 prompt 注入与编号解析用的是同一快照。"""
        import hashlib
        raw = "\n".join(f"{n.index}|{n.label}|{n.kind}|{n.center}|{n.source}"
                        for n in self.nodes).encode("utf-8", "replace")
        return hashlib.blake2b(raw, digest_size=8).hexdigest()

    def render(self) -> str:
        """送进文本模型的全部内容：编号 + 名称 + 坐标，无图像。"""
        if not self.nodes:
            return "(无结构化观测项)"
        lines = []
        for n in self.nodes:
            pos = f" @ ({n.center[0]}, {n.center[1]})" if n.center else " @ (未知坐标)"
            lines.append(f"[{n.index}] {n.label} ({n.kind}){pos}")
        return "\n".join(lines)

    def by_index(self, idx: int) -> Optional[NumberedNode]:
        for n in self.nodes:
            if n.index == idx: return n
        return None

    def match(self, hint: str) -> list[NumberedNode]:
        key = (hint or "").strip().lower()
        if not key: return []
        return [n for n in self.nodes
                if key in n.label.lower() or n.label.lower() in key]

    def resolve(self, ref: str) -> Optional[NumberedNode]:
        """解析模型的纯文本指代：'2' / '#2' / '[2]' / 'click 2' / 名称。"""
        s = (ref or "").strip()
        m = re.search(r"\[?\#?(\d+)\]?", s)
        if m and (s.lower().startswith(("click", "点", "#", "[")) or s.isdigit()):
            return self.by_index(int(m.group(1)))
        hits = self.match(s)
        return hits[0] if len(hits) == 1 else None

    def sufficiency(self, hint: str, min_score: float = 0.6) -> Sufficiency:
        """观测是否足以安全地执行一次定位；不足时给出可读原因。"""
        if not self.nodes:
            return Sufficiency(0.0, False, "no_structured_nodes")
        hits = self.match(hint)
        if not hits:
            return Sufficiency(0.15, False, "target_not_in_observation")
        idxs = [n.index for n in hits]
        with_geom = [n for n in hits if n.center]
        if not with_geom:
            return Sufficiency(0.4, False, "no_geometry_for_target", idxs)
        score = 0.9 if len(hits) == 1 else 0.7
        return Sufficiency(score, score >= min_score, "structured_target_located", idxs)

@dataclass
class LocateDecision:
    ok: bool
    x: int = 0
    y: int = 0
    confidence: float = 0.0
    reason: str = ""
    node: Optional[NumberedNode] = None
    sufficiency: Sufficiency = field(default_factory=lambda: Sufficiency(0.0, False, "unset"))

    def to_dict(self) -> dict:
        return {"ok": self.ok, "x": self.x, "y": self.y,
                "confidence": round(self.confidence, 3), "reason": self.reason,
                "node": self.node.to_dict() if self.node else None,
                "sufficiency": self.sufficiency.to_dict(),
                "image_to_model": False}

class TextLocator:
    """text_only 模式的定位入口：编号文本进模型、编号/名称出坐标。"""
    name = "text_observation_locator"
    def __init__(self, observation: Optional[TextualObservation] = None,
                 min_score: float = 0.6) -> None:
        self.observation = observation or TextualObservation()
        self.min_score = min_score
        self.stats = {"locate": 0, "accepted": 0, "insufficient": 0,
                      "image_calls": 0}

    def refresh(self, obs: Observation) -> TextualObservation:
        self.observation = TextualObservation.from_observation(obs)
        return self.observation

    def signature(self) -> str:
        """视图内容指纹：用于证明 prompt 注入与编号解析用的是同一快照。"""
        import hashlib
        # v73: TextLocator 只有 self.observation, 旧写法 self.nodes 会
        # AttributeError; 与 TextualObservation.signature() 用同一真值源。
        raw = "\n".join(f"{n.index}|{n.label}|{n.kind}|{n.center}|{n.source}"
                        for n in self.observation.nodes).encode("utf-8", "replace")
        return hashlib.blake2b(raw, digest_size=8).hexdigest()

    def render(self) -> str: return self.observation.render()

    def locate(self, ref: str) -> LocateDecision:
        self.stats["locate"] += 1
        resolved = self.observation.resolve(ref)
        if resolved is not None and resolved.center is not None:
            # 编号/名称指代已解析到唯一节点：以该节点的标签做充分性核验
            suf = self.observation.sufficiency(resolved.label, self.min_score)
        else:
            suf = self.observation.sufficiency(ref, self.min_score)
        if not suf.sufficient:
            self.stats["insufficient"] += 1
            return LocateDecision(False, reason="insufficient_observation:" + suf.reason,
                                  sufficiency=suf)
        node = resolved or self.observation.resolve(ref)
        if node is None or node.center is None:
            self.stats["insufficient"] += 1
            return LocateDecision(False, reason="insufficient_observation:ref_unresolvable",
                                  sufficiency=suf)
        self.stats["accepted"] += 1
        return LocateDecision(True, node.center[0], node.center[1], 0.95,
                              "structured_text_reference", node, suf)

    def click_command(self, ref: str):
        from .protocol import Command
        d = self.locate(ref)
        if not d.ok: return None
        return Command("click", {"x": d.x, "y": d.y})

    def report(self) -> dict:
        return {"name": self.name, "nodes": len(self.observation.nodes),
                "render": self.render(), "stats": dict(self.stats),
                "image_to_model": False}
