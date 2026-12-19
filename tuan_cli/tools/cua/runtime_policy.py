# -*- coding: utf-8 -*-
"""运行时任务分级与预算门控：模型能看图，也不等于每个任务都该送图。

三条原则：
  1. 结构类任务（滚动、复制、开关窗口）即便处于 vision 模式，仍走
     router 固定意图短路，不进模型、不截屏；
  2. 视觉必需类任务（canvas、动效、瞬时菜单、像素级拖拽、颜色辨认）
     在 text_only 模式下明确返回 ``cannot_perform``，不让文本模型猜坐标；
  3. 图像调用与探测耗时有预算，耗尽自动降级为纯文本并留痕，
     避免一次对话把成本与延迟打爆。

该层只做决策与记账，不执行动作、不送任何图像。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import router

STRUCTURAL = "structural"
VISUAL_REQUIRED = "visual_required"
AMBIGUOUS = "ambiguous"

_VISUAL_HINTS = re.compile(
    r"(canvas|画布|动画|动效|渐显|瞬时菜单|弹出.*(菜单|层)|闪烁|运动目标|"
    r"拖拽|拖到|像素|颜色|图标长什么样|截图里|画面上|"
    r"drag|animation|flicker|transient\s*menu|color\s*of|what.*looks?\s*like)",
    re.I)

# 明确的空间指代动作：与 router 的宽泛提示词配合，避免「这个文档」被误判
_POINTER_HINTS = re.compile(
    r"(指一下|点一下|点.*上面|在哪里|标注|圈出|坐标|位置|按钮|图标|"
    r"click\s*on|point\s*at|highlight|where|button|icon)", re.I)

@dataclass
class RuntimeBudget:
    max_image_calls: int = 8
    max_probe_ms: float = 20000.0
    used_image_calls: int = 0
    used_ms: float = 0.0

    @property
    def exhausted(self) -> bool:
        return (self.used_image_calls >= self.max_image_calls
                or self.used_ms >= self.max_probe_ms)

    def spend(self, image_calls: int = 0, ms: float = 0.0) -> None:
        self.used_image_calls += max(0, int(image_calls))
        self.used_ms += max(0.0, float(ms))

    def remaining(self) -> dict:
        return {"image_calls": max(0, self.max_image_calls - self.used_image_calls),
                "probe_ms": round(max(0.0, self.max_probe_ms - self.used_ms), 2)}

@dataclass
class RoutePlan:
    action: str                 # shortcut | vision_tool | text_fallback | cannot_perform
    task_class: str
    reason: str
    needs_vision: bool = False
    downgraded: bool = False
    commands: tuple = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {"action": self.action, "task_class": self.task_class,
                "reason": self.reason, "needs_vision": self.needs_vision,
                "downgraded": self.downgraded,
                "commands": [c.name for c in self.commands]}

def classify(text: str) -> str:
    """按文本意图分级；视觉必需优先于结构短路。"""
    t = (text or "").strip()
    if not t: return AMBIGUOUS
    if _VISUAL_HINTS.search(t): return VISUAL_REQUIRED
    if router._VISION_HINTS.search(t) and _POINTER_HINTS.search(t):
        return VISUAL_REQUIRED
    if router.is_fixed_intent(t): return STRUCTURAL
    return AMBIGUOUS

def plan(text: str, mode: str, budget: Optional[RuntimeBudget] = None,
         observation_sufficient: bool = True) -> RoutePlan:
    """纯决策函数：给定模式与预算，返回该任务应走的路线。"""
    b = budget or RuntimeBudget()
    cls = classify(text)
    if cls == STRUCTURAL:
        r = router.route(text)
        return RoutePlan("shortcut", cls,
                         (r.reason if r else "固定意图短路"),
                         commands=(r.commands if r else ()))
    if cls == VISUAL_REQUIRED:
        if mode != "vision":
            return RoutePlan("cannot_perform", cls,
                             "text_only_mode_requires_visual_observation", True)
        if b.exhausted:
            return RoutePlan("text_fallback", cls, "budget_exhausted", True,
                             downgraded=True)
        return RoutePlan("vision_tool", cls, "visual_task_with_budget", True)
    # 模糊任务：保守走纯文本结构化观测
    if not observation_sufficient:
        return RoutePlan("text_fallback", cls,
                         "insufficient_structured_observation", downgraded=True)
    return RoutePlan("text_fallback", cls, "ambiguous_default_text_first")

class RuntimePolicy:
    """带记账与统计的运行时策略入口。"""
    def __init__(self, mode: str = "text_only",
                 budget: Optional[RuntimeBudget] = None) -> None:
        self.mode = mode
        self.budget = budget or RuntimeBudget()
        self.stats = {"plans": 0, "shortcut": 0, "vision_tool": 0,
                      "text_fallback": 0, "cannot_perform": 0,
                      "downgrades": 0, "image_calls": 0}
        self.history: list[dict] = []

    def set_mode(self, mode: str) -> None:
        self.mode = mode

    def plan(self, text: str, observation_sufficient: bool = True) -> RoutePlan:
        self.stats["plans"] += 1
        p = plan(text, self.mode, self.budget, observation_sufficient)
        self.stats[p.action] = self.stats.get(p.action, 0) + 1
        if p.downgraded: self.stats["downgrades"] += 1
        if p.action == "vision_tool":
            self.budget.spend(image_calls=1, ms=250.0)
            self.stats["image_calls"] += 1
        self.history.append({"text": text[:80], **p.to_dict()})
        self.history = self.history[-64:]
        return p

    def report(self) -> dict:
        return {"mode": self.mode, "stats": dict(self.stats),
                "budget": {"used_image_calls": self.budget.used_image_calls,
                           "used_ms": round(self.budget.used_ms, 2),
                           "remaining": self.budget.remaining(),
                           "exhausted": self.budget.exhausted},
                "recent": self.history[-8:]}
