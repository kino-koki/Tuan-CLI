# -*- coding: utf-8 -*-
"""框架厚度自适应 (借鉴 FreeHand 最有价值的「反转」结论)。

论文/README 明说: Freehand 为**前沿模型**而建; 换低档模型, 一方 harness
反而赢 5.1~6.7 个百分点 —— 预设对弱模型是拐杖, 对强模型是牢笼。
作者把「模型强到什么程度预置才开始帮倒忙」列为未决问题。

Tuan 不该把 375 工具/长提示/自动压缩一刀切删掉, 也不该永远不减。
本模块提供:
  * 三档厚度 thin / standard / scaffolded, 由**显式声明的模型能力档位**选择
  * 未知档位 fail-safe 回 standard, 绝不凭模型名猜测后自动降级
  * 分界线测量协议: 同一批任务 x 同一模型 x 两种厚度, 3-5 次报 pass@1 与成本,
    要求第三方语料 / 带 platform 字段的存档 —— 呼应优化.docx 第 3/5 条,
    不把自评当证据
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, TypedDict

TIERS = ("frontier", "standard", "lower")

class ThicknessSpec(TypedDict):
    """一档厚度的固定字段: 值类型混合 str/int, 用 TypedDict 而非 dict[str,object]。

    v69: 旧写法让 mypy 把 THICKNESS 推成 dict[str, dict[str, object]], 于是
    ``THICKNESS_TIERS`` 变成 tuple[object,...], 下游 boundary.py 出现 6 项
    连锁幻影报错 (object 作 dict 键 / 与 float 相乘 / 传给 str 参数)。
    """
    tier: str
    prompt_words: int
    model_tools: int
    context: str
    compaction: str
    note: str


THICKNESS: dict[str, ThicknessSpec] = {
    "frontier": {
        "tier": "thin", "prompt_words": 200, "model_tools": 1,
        "context": "self-managed", "compaction": "model-driven",
        "note": "模型自管策略/执行/记忆; 宿主强制面不减"},
    "standard": {
        "tier": "standard", "prompt_words": 1200, "model_tools": 8,
        "context": "host-assisted", "compaction": "advisory",
        "note": "未知档位默认落这里, 不猜不自动降级"},
    "lower": {
        "tier": "scaffolded", "prompt_words": 3500, "model_tools": 20,
        "context": "host-managed", "compaction": "threshold",
        "note": "预设工作流/专用工具是拐杖, 对弱模型有价值"},
}


@dataclass
class BoundaryResult:
    """一次厚度对照的机器可读结果。"""
    model: str
    task_set: str
    runs: int
    thin: dict[str, float]
    scaffolded: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        d = self.scaffolded.get("pass@1", 0) - self.thin.get("pass@1", 0)
        return {"model": self.model, "task_set": self.task_set, "runs": self.runs,
                "thin": self.thin, "scaffolded": self.scaffolded,
                "delta_scaffolded_minus_thin": round(d, 4),
                "recommended": "thin" if d <= 0 else "scaffolded",
                "caveat": "本地自测只是观察; 需第三方语料与三平台存档才能下结论"}


class HarnessThickness:
    def __init__(self, declared_tier: str | None = None) -> None:
        self.declared = declared_tier if declared_tier in TIERS else None
        self.events: list[dict[str, Any]] = []

    def select(self, model_tier: str | None = None) -> dict[str, Any]:
        t = model_tier or self.declared
        if t not in TIERS:
            return {"tier": "standard", "reason": "未声明能力档位, fail-safe 落 standard",
                    "auto_downgraded": False, **THICKNESS["standard"]}
        return {"tier": THICKNESS[t]["tier"], "declared": t,
                "reason": "显式声明", "auto_downgraded": False, **THICKNESS[t]}

    def boundary_protocol(self) -> dict[str, Any]:
        """把论文的未决问题变成可执行测量协议(不是结论)。"""
        return {
            "question": "模型强到什么程度, 预置才开始帮倒忙?",
            "design": ["固定模型与任务集", "只切换 harness 厚度",
                       "每任务 3-5 次", "报 pass@1/方差/单任务成本/耗时"],
            "required": ["外部语料 external_corpus.py", "带 platform 字段的存档",
                         "三平台 CI 各一份", "公开模型 x 任务结果矩阵"],
            "forbidden": ["只跑自造样本", "只在单平台实测", "把作者自测当第三方证据"],
            "source": "arXiv:2612.02442 未决问题 + 优化.docx 第 3/5 条",
            "status": "协议已定义, 真实分界线测量未执行",
        }

    def compare(self, model: str, task_set: str, runs: int,
                thin_pass: Iterable[float], scaffolded_pass: Iterable[float],
                thin_cost: float = 0.0, scaffolded_cost: float = 0.0) -> BoundaryResult:
        a, b = list(thin_pass), list(scaffolded_pass)
        def agg(xs: list[float]) -> dict[str, float]:
            m = sum(xs) / len(xs) if xs else 0.0
            var = sum((x - m) ** 2 for x in xs) / len(xs) if xs else 0.0
            return {"pass@1": round(m, 4), "variance": round(var, 6)}
        t, s = agg(a), agg(b)
        t["cost_usd"] = round(thin_cost, 4)
        s["cost_usd"] = round(scaffolded_cost, 4)
        r = BoundaryResult(model, task_set, runs, t, s)
        self.events.append(r.to_dict())
        return r

    def doctor(self) -> dict[str, Any]:
        sel = self.select()
        return {"declared_tier": self.declared, "selected": sel,
                "tiers": THICKNESS, "boundary": self.boundary_protocol(),
                "comparisons": len(self.events),
                "honest": "未做 11 组基准复现; 不宣称 +5.1 分 / -49% 成本适用于 Tuan"}
