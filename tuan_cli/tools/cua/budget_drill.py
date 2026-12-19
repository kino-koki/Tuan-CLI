# -*- coding: utf-8 -*-
"""预算生命周期演练：真实送图 → 耗尽 → 真实降级 → 拒绝，一键可复现。

不依赖 DISPLAY 与外网：注入可调用视觉 backend 与真实 PNG 帧，用本地
视频 provider 跑通 token 载荷，再把预算压到 1 次图像调用，观察 harness
是否**真的**改接线而不是只返回降级字符串。

报告含每步的路径、命令轨迹、图像调用数、视频 token 数、能力字段、
接线状态、预算账本与审计事件顺序，供 CI 断言与人工复核。
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

from . import adaptive, adaptive_smoke as asm
from . import runtime_policy as rp
from . import diag
from .vision_fallback import CallableBackend
from .perception import Frame

@dataclass
class DrillStep:
    label: str
    text: str
    path: str = ""
    reason: str = ""
    trace: list = field(default_factory=list)
    mode: str = ""
    image_flag: bool = False
    guard: bool = False
    backend: bool = False
    image_calls: int = 0
    video_tokens: int = 0
    budget_used: int = 0
    budget_exhausted: bool = False

    def to_dict(self) -> dict:
        return {"label": self.label, "text": self.text, "path": self.path,
                "reason": self.reason, "trace": self.trace, "mode": self.mode,
                "image_flag": self.image_flag, "guard": self.guard,
                "backend": self.backend, "image_calls": self.image_calls,
                "video_tokens": self.video_tokens, "budget_used": self.budget_used,
                "budget_exhausted": self.budget_exhausted}

@dataclass
class BudgetDrillReport:
    steps: list[dict] = field(default_factory=list)
    transitions: int = 0
    all_ok: bool = False
    budget_degraded: bool = False
    no_image_after_degrade: bool = False
    audit_ordered: bool = False
    audit_kinds: list[str] = field(default_factory=list)
    image_exits_clean: bool = False
    checks: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"steps": self.steps, "transitions": self.transitions,
                "all_ok": self.all_ok, "budget_degraded": self.budget_degraded,
                "no_image_after_degrade": self.no_image_after_degrade,
                "audit_ordered": self.audit_ordered, "audit_kinds": self.audit_kinds,
                "image_exits_clean": self.image_exits_clean, "checks": self.checks}

def _frames(n: int = 3) -> list[Frame]:
    import numpy as np
    from PIL import Image
    out = []
    for i in range(n):
        b = io.BytesIO()
        Image.fromarray(np.full((240, 320, 3), 20 + i * 8, dtype=np.uint8)).save(b, format="PNG")
        out.append(Frame(b.getvalue(), 320, 240, ts=i * 0.1))
    return out

class BudgetDrill:
    """预算耗尽降级的端到端演练。"""
    def __init__(self, max_image_calls: int = 1) -> None:
        self.max_image_calls = max_image_calls

    def _snapshot(self, label: str, text: str, a: Any, caps: dict,
                  r: Any, bridge: Any, policy: Any) -> DrillStep:
        budget = policy.report()["budget"]
        return DrillStep(
            label, text, r.path, r.report.reason if r.report else "",
            [str(t.get("cmd", "")) for t in (r.report.trace if r.report else [])],
            mode=a.hybrid.mode,
            image_flag=bool(caps["decision_model_receives_image"]),
            guard=type(a.video_pipeline).__name__ == "TextOnlyVideoGuard",
            backend=bool(getattr(getattr(a.runtime, "vision", None), "backend", None)),
            image_calls=bridge.stats["image_calls"],
            video_tokens=bridge.stats["video_tokens"],
            budget_used=budget["used_image_calls"],
            budget_exhausted=budget["exhausted"])

    def run(self) -> BudgetDrillReport:
        rep = BudgetDrillReport()
        cfg = asm._Cfg(""); cfg.vision_model = "probe-vision"
        try:
            a, caps, d = adaptive.build_adaptive(
                cfg, mode="vision",
                vision_backend=CallableBackend(lambda f, h: (123, 45, 0.9), "mock"))
        except Exception as ex:
            diag.record("budget_drill.build", ex)
            rep.checks = {"build": False, "error": type(ex).__name__}
            return rep
        for f in _frames(): a.runtime.ring.push(f)
        budget = rp.RuntimeBudget(max_image_calls=self.max_image_calls)
        a.runtime_policy.budget = budget
        a.hybrid.policy = a.runtime_policy
        a.hybrid.vision_bridge.policy = a.runtime_policy
        old_bridge = a.hybrid.vision_bridge
        old_policy = a.runtime_policy

        seq = [("vision_task", "点一下静音按钮"),
               ("budget_exhausted_task", "canvas 上有个动效"),
               ("post_degrade_task", "把图标拖到右下角")]
        for label, text in seq:
            try:
                r = a.handle(text)
                rep.steps.append(self._snapshot(
                    label, text, a, caps, r, old_bridge, old_policy).to_dict())
            except Exception as ex:
                diag.record("budget_drill.step", ex)
                rep.steps.append({"label": label, "text": text,
                                  "error": type(ex).__name__})
        h = getattr(a, "hybrid", None)
        kinds = [e["kind"] for e in getattr(h, "events", [])]
        rep.audit_kinds = kinds
        rep.audit_ordered = all(
            (b["ts"] >= c["ts"]) for c, b in zip(getattr(h, "events", []),
                                                 list(getattr(h, "events", []))[1:]))
        rep.transitions = 1 if any(k == "budget_downgrade" for k in kinds) else 0
        rep.budget_degraded = (
            a.hybrid.mode == "text_only"
            and not caps["decision_model_receives_image"]
            and type(a.video_pipeline).__name__ == "TextOnlyVideoGuard"
            and getattr(getattr(a.runtime, "vision", None), "backend", None) is None)
        rep.no_image_after_degrade = (
            old_bridge.stats["tasks"] == 1
            and getattr(h, "vision_bridge", None) is not None
            and h.vision_bridge.stats["tasks"] == 0)
        rep.image_exits_clean = bool(h and h.image_exits().clean)
        v = rep.steps[0] if rep.steps else {}
        d2 = rep.steps[1] if len(rep.steps) > 1 else {}
        d3 = rep.steps[2] if len(rep.steps) > 2 else {}
        rep.checks = {
            "vision_step_executed": v.get("path") == "vision" and any(
                "click 123 45" in c for c in v.get("trace", [])),
            "video_tokens_produced": v.get("video_tokens", 0) >= 3,
            "image_calls_charged": v.get("image_calls", 0) >= 2,
            "budget_exhausted_after_step1": v.get("budget_exhausted") is True,
            "degrade_step_blocked": d2.get("path") == "blocked"
                and d2.get("reason") == "text_only_requires_visual_observation",
            "post_degrade_blocked": d3.get("path") == "blocked",
            "budget_state_preserved": d3.get("budget_exhausted") is True,
            "audit_downgrade_before_block": (
                "budget_downgrade" in kinds and "blocked_visual" in kinds
                and kinds.index("budget_downgrade") < kinds.index("blocked_visual")),
        }
        rep.all_ok = (all(rep.checks.values()) and rep.budget_degraded
                      and rep.no_image_after_degrade and rep.audit_ordered
                      and rep.image_exits_clean and rep.transitions == 1)
        return rep
