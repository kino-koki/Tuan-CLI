# -*- coding: utf-8 -*-
"""阻断时给安全替代方案：对齐 Tuan-CLI「不让你卡住」的哲学。

上层 `safety_gate` 已对命令级阻断提供 command-aware 替代；本层补齐
**能力级阻断**：text_only 模式下视觉必需任务被 blocked 时，此前只给一个
reason，用户不知道下一步能做什么。这里基于当前编号视图与运行时状态，
产出可执行的替代建议（不是放行、不改变判定）。

三类建议：
  1. 结构化指代：列出当前可编号命中的项，让用户把任务改写为纯文本可达形式；
  2. 模型升级：给出切到已确认视觉模型的开关/命令（不代用户执行）；
  3. 预算/状态：预算耗尽时说明恢复条件，而不是让用户盲目重试。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

@dataclass
class Alternative:
    kind: str
    title: str
    detail: str
    actionable: bool = False

    def to_dict(self) -> dict:
        return {"kind": self.kind, "title": self.title,
                "detail": self.detail, "actionable": self.actionable}

@dataclass
class AlternativeSet:
    reason: str = ""
    mode: str = ""
    items: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"reason": self.reason, "mode": self.mode,
                "alternatives": self.items, "count": len(self.items)}

def build(agent: Any, text: str = "", reason: str = "") -> AlternativeSet:
    """为一次 `text_only_requires_visual_observation` 阻断生成替代方案。"""
    h = getattr(agent, "hybrid", None)
    mode = getattr(h, "mode", "text_only")
    out = AlternativeSet(reason or "text_only_requires_visual_observation", mode)
    view = getattr(h, "_view", None) or getattr(
        getattr(agent, "text_locator", None), "observation", None)
    nodes = list(getattr(view, "nodes", []) or [])
    if nodes:
        labels = [f"[{n.index}] {n.label}" for n in nodes[:6]]
        out.items.append(Alternative(
            "structured_reference",
            "改用结构化编号指代",
            "当前可编号命中的观测项：" + "、".join(labels)
            + "。把任务改写为「选中 [编号]」即可走纯文本路线，无需图像。"
            + (" 其余项略" if len(nodes) > 6 else ""),
            True).to_dict())
    else:
        out.items.append(Alternative(
            "structured_reference",
            "先补充结构化观测",
            "当前无 AX/DOM/OCR 文本项。先让目标应用暴露无障碍树或启用 OCR 文本源，"
            "再重试；不要靠猜坐标。", True).to_dict())
    out.items.append(Alternative(
        "model_upgrade",
        "切换到已确认视觉能力的模型",
        "用 `--adaptive-switch <model> --base-url <endpoint>` 重新探测接线，"
        "或 MCP `cua_adaptive_switch` / ACP `adaptive/switch`；"
        "校准图（白底蓝色方形）连续命中全部特征后才会开启视觉路线。",
        True).to_dict())
    budget = getattr(getattr(h, "policy", None), "budget", None)
    if budget is not None and getattr(budget, "exhausted", False):
        out.items.append(Alternative(
            "budget_exhausted",
            "图像预算已耗尽",
            "本次降级由预算耗尽触发；重置或提高 `RuntimeBudget.max_image_calls` "
            "后再切换模型才会重新送图，单纯重试同一任务仍会被拒绝。",
            False).to_dict())
    out.items.append(Alternative(
        "task_split",
        "拆分任务保留纯文本部分",
        "把「定位/拖拽/canvas/动效」等需要空间理解的环节单独列出，其余"
        "固定动作（滚动、复制、保存）本就已本地短路，不受阻断影响。",
        True).to_dict())
    return out

def for_agent(agent: Any, text: str = "", reason: str = "") -> dict:
    """便捷入口：可挂进 report / MCP / ACP。"""
    return build(agent, text, reason).to_dict()
