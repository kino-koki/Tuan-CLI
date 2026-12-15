# -*- coding: utf-8 -*-
"""每轮一行资源计量表 (借鉴 FreeHand 的 meter)。

FreeHand 在每轮末尾追加一行状态脚注, 报告轮次、上下文体积、累计输入/输出
token(含缓存命中)、累计费用与已用时间; 模型据此自主决定何时裁剪上下文,
不再靠固定阈值触发外部压缩。

Tuan 侧: meter 是**反馈**, 不是规则; 同时把累计值喂给 ECS/预算面做宿主强制。
价格由注入的 price_fn 决定, 不硬编码任何厂商报价(README 数字机器生成原则)。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class ResourceMeter:
    """累计计量; 一行文本是模型可见的全部开销反馈。"""

    price_fn: Callable[[int, int], float] | None = None
    turn: int = 0
    in_tokens: int = 0
    out_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    context_tokens: int = 0
    started: float = field(default_factory=time.time)
    history: list[dict[str, Any]] = field(default_factory=list)

    def add(self, in_tokens: int = 0, out_tokens: int = 0,
            cached_tokens: int = 0, context_tokens: int | None = None) -> None:
        self.turn += 1
        self.in_tokens += int(in_tokens)
        self.out_tokens += int(out_tokens)
        self.cached_tokens += int(cached_tokens)
        if context_tokens is not None:
            self.context_tokens = int(context_tokens)
        else:
            self.context_tokens = self.in_tokens + self.out_tokens
        if self.price_fn:
            self.cost_usd += float(self.price_fn(in_tokens, out_tokens))
        self.history.append(self.snapshot())

    def line(self) -> str:
        """FreeHand 口径的单行脚注; 不含任何行为指令。"""
        elapsed_min = (time.time() - self.started) / 60.0
        return ("[harness] turn %d | context %d tokens | total in %d (cached %d) out %d | "
                "$%.4f | %.1f min elapsed" % (
                    self.turn, self.context_tokens, self.in_tokens, self.cached_tokens,
                    self.out_tokens, self.cost_usd, elapsed_min))

    def snapshot(self) -> dict[str, Any]:
        return {"turn": self.turn, "context_tokens": self.context_tokens,
                "in_tokens": self.in_tokens, "out_tokens": self.out_tokens,
                "cached_tokens": self.cached_tokens,
                "cost_usd": round(self.cost_usd, 4),
                "elapsed_min": round((time.time() - self.started) / 60.0, 2),
                "line": self.line()}

    def budget_view(self, limits: dict[str, float] | None = None) -> dict[str, Any]:
        """供 ECS 预算面消费: 累计用量 vs 宿主上限。"""
        lim = limits or {}
        used = {"tokens": self.in_tokens + self.out_tokens,
                "cost_usd": self.cost_usd,
                "elapsed_min": (time.time() - self.started) / 60.0}
        return {"used": used, "limits": lim,
                "exceeded": [k for k, v in lim.items() if used.get(k, 0) > v],
                "honest": True}

    def doctor(self) -> dict[str, Any]:
        return {"lines": len(self.history), "current": self.snapshot(),
                "price_fn": bool(self.price_fn),
                "principle": "计量是反馈, 不是阈值压缩; 宿主预算另由 ECS 强制"}
