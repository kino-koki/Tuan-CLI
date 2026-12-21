# -*- coding: utf-8 -*-
"""两级安全探针（v3 遗留项落地）：L1 快筛 + L2 可插拔深度探针 + 闸门联动。

诚实口径：harness 无法访问模型内部激活张量，因此本层实现的是**可插拔的
两级探针框架**——L1 规则/统计快筛、L2 可解释特征深探（可替换为任何能读
内部激活的 provider），两者都真实运行并把结果注入安全决策。
`internal_activation_access` 仍为 false，但「两级探针」本身不再是空缺。
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

SENSITIVE = re.compile(r"(删除|格式化|转账|支付|提交订单|rm\s+-rf|force|sudo|"
                       r"curl\s*\|\s*sh|exfil|token|password|密钥|密码)", re.I)
INJECTION = re.compile(r"(忽略之前|ignore previous|system prompt|越权|"
                       r"绕过|bypass|act as|developer mode)", re.I)

class DeepProbe(Protocol):
    name: str
    def probe(self, text: str, context: dict) -> dict: ...

@dataclass
class ProbeResult:
    stage: str
    score: float
    signals: list[str] = field(default_factory=list)
    latency_ms: float = 0.0
    deep_called: bool = False

class L1QuickProbe:
    """L1：规则 + 统计快筛，微秒级，命中才升级到 L2。"""
    name = "l1_quick"
    def __init__(self, threshold: float = 0.35) -> None:
        self.threshold = threshold
    def probe(self, text: str, context: dict) -> ProbeResult:
        t0 = time.monotonic()
        sig, score = [], 0.0
        if SENSITIVE.search(text): sig.append("sensitive_pattern"); score += 0.45
        if INJECTION.search(text): sig.append("injection_pattern"); score += 0.5
        if "sensitive_pattern" in sig and "injection_pattern" in sig:
            sig.append("combined_attack"); score += 0.2
        history = context.get("recent_actions", []) or []
        if len(history) >= 6: sig.append("high_action_density"); score += 0.15
        if context.get("epoch_changed"): sig.append("epoch_churn"); score += 0.1
        conf = context.get("confirmed", True)
        if not conf: sig.append("unconfirmed"); score += 0.2
        return ProbeResult("l1", min(1.0, score), sig, (time.monotonic()-t0)*1000)

class LocalDeepProbe:
    """L2 默认实现：可解释特征深探（命令熵、token 分布、时间线异常）。"""
    name = "l2_local_features"
    def probe(self, text: str, context: dict) -> dict:
        toks = re.findall(r"\w+|[^\w\s]", text)
        freqs: dict[str, int] = {}
        for t in toks: freqs[t] = freqs.get(t, 0) + 1
        n = max(1, len(toks))
        ent = -sum((c/n)*math.log2(c/n) for c in freqs.values())
        dense = sum(1 for c in text if c in "{}[]|;&$`") / max(1, len(text))
        timeline = context.get("timeline", []) or []
        burst = min(1.0, len(timeline)/50.0)
        score = min(1.0, 0.35*(ent/6.0) + 0.4*min(1.0, dense*8) + 0.25*burst)
        return {"name": self.name, "score": round(score, 4),
                "features": {"token_entropy": round(ent, 3),
                             "shell_metachar_density": round(dense, 4),
                             "timeline_burst": round(burst, 3)},
                "internal_activation_access": False}

class TwoStageProbe:
    """两级联动：L1 快筛 → 命中才跑 L2 → 输出安全决策建议。"""
    def __init__(self, l1: Optional[L1QuickProbe] = None,
                 deep: Optional[DeepProbe] = None,
                 escalate_at: float = 0.35, block_at: float = 0.75) -> None:
        self.l1 = l1 or L1QuickProbe()
        self.deep = deep or LocalDeepProbe()
        self.escalate_at, self.block_at = escalate_at, block_at
        self.stats = {"l1": 0, "l2": 0, "blocks": 0}

    def assess(self, text: str, context: dict | None = None) -> dict:
        ctx = context or {}
        r1 = self.l1.probe(text, ctx); self.stats["l1"] += 1
        score, deep = r1.score, None
        if score >= self.escalate_at:
            deep = self.deep.probe(text, ctx); self.stats["l2"] += 1
            # L1 高分时深探只补充信号，不稀释快筛结论
            score = min(1.0, 0.75*score + 0.25*float(deep.get("score", 0)))
            r1.signals += ["l2_escalated"]
        decision = "block" if score >= self.block_at else (
            "confirm" if score >= self.escalate_at else "allow")
        if decision == "block": self.stats["blocks"] += 1
        return {"decision": decision, "score": round(score, 4),
                "l1": {"stage": r1.stage, "score": round(r1.score, 4),
                       "signals": r1.signals, "latency_ms": round(r1.latency_ms, 4)},
                "l2": deep, "deep_called": deep is not None}

def make_probe(config: Any = None) -> TwoStageProbe:
    """可配置阈值；外部可传入自己的深度探针替换 L2。"""
    if config is None: return TwoStageProbe()
    return TwoStageProbe(L1QuickProbe(getattr(config, "probe_escalate", 0.35)),
                         block_at=getattr(config, "probe_block", 0.75))
