# -*- coding: utf-8 -*-
"""观测新鲜度门控：证据有保质期，过期就不许拿旧帧判"已达成"。

CUA 里一个隐蔽而真实的失败：感知层的帧差门控在静态帧时返回
``frame_gated`` 空观测，``ExperienceLoop.on_effect`` 回退到
``perception.last()``（上一次真实观测）。v76 已经标了 ``gated=True``
且让 ``frame_changed`` 不推进 —— 但如果**连续很多轮**都靠同一份旧观测，
后面的 ``ocr_contains`` / ``ax_contains`` 仍可能拿旧屏文字反复"证实"
条件，等于拿过期证据当新证据。

已有的 ``viewport_drift`` 管"证据来自哪个界面"，``evidence_fusion`` 管
"单轮里几个通道印不印证"，**时间是第三个维度**：证据离现在多久了。

本模块做可选门控，默认行为逐字不变：

- 每次真实（非 gated）观测记 ``t`` 与 ``digest``；``gated`` 观测只
  累加 ``gated_streak``，不刷新时间戳。
- 距上次真实观测 > ``max_age_s`` 或连续 gated ≥ ``max_gated`` 时判
  ``stale``，给具体 ``reason``；``fresh`` / ``stale`` / ``unknown`` 三态，
  无计时线索时如实 unknown，不猜。
- ``stale`` 交给 ``ProgressLedger.note(evidence_stale=True)``：屏幕类
  判据不得 confirmed（命令回执类不受影响），链上留
  ``evidence_stale`` / ``freshness_blocks``；结果卡给 `stale_evidence`
  来源的"强制重取屏"恢复建议。
- 只观测/判定/建议，不改命令轨迹、不自动取屏（取屏是上层决定），
  不存像素。

用法::

    f = ObservationFreshness(max_age_s=5.0, max_gated=3)
    v = f.assess(obs, gated=False)
    ProgressLedger.note(obs, evidence_stale=v.stale)
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from .task_contract import summarize

_STATES = ("fresh", "stale", "unknown")


@dataclass(frozen=True)
class FreshnessVerdict:
    state: str = "unknown"
    stale: bool = False
    reason: str = ""
    age_s: float = 0.0
    gated_streak: int = 0
    max_age_s: float = 5.0
    max_gated: int = 3
    digest: str = ""
    t: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"state": self.state, "stale": self.stale,
                "reason": self.reason, "age_s": round(self.age_s, 4),
                "gated_streak": self.gated_streak,
                "max_age_s": self.max_age_s, "max_gated": self.max_gated,
                "digest": self.digest, "t": round(self.t, 6)}


class ObservationFreshness:
    """证据时间新鲜度；可选启用，不参与执行裁决。"""
    name = "observation_freshness"

    def __init__(self, *, max_age_s: float = 5.0, max_gated: int = 3,
                 clock: Any = None, bus: Any = None) -> None:
        self.max_age_s = float(max_age_s)
        self.max_gated = max(1, int(max_gated))
        self._clock = clock or time.monotonic
        self.bus = bus
        self.last_real_t: float | None = None
        self.last_digest: str = ""
        self.gated_streak: int = 0
        self.verdicts: list[FreshnessVerdict] = []
        self.stats = {"assessments": 0, "fresh": 0, "stale": 0,
                      "unknown": 0, "gated": 0, "blocks": 0}

    def _now(self) -> float:
        return float(self._clock())

    def assess(self, obs_or_summary: Any, *, gated: bool = False,
               now: float | None = None) -> FreshnessVerdict:
        """对一次观测判新鲜度；gated=True 表示这是回退用的旧观测。"""
        t = self._now() if now is None else float(now)
        s = (dict(obs_or_summary) if isinstance(obs_or_summary, dict)
             else summarize(obs_or_summary))
        digest = str(s.get("frame_hash") or "")
        self.stats["assessments"] += 1
        if gated:
            self.gated_streak += 1
            self.stats["gated"] += 1
        else:
            self.gated_streak = 0
            self.last_real_t = t
            self.last_digest = digest
        age = 0.0 if self.last_real_t is None else max(0.0, t - self.last_real_t)
        reasons: list[str] = []
        if self.last_real_t is None:
            # 真实缺陷修复: 帧差门控下连续多轮全走 gated 回退旧观测时,
            # "没有真实观测时间线"本身就不是"无法判定", 而是**证据肯定
            # 不新鲜** —— 若判 unknown, 这一层在最常见场景里等于空转。
            if self.gated_streak >= self.max_gated:
                state = "stale"
                reasons.append("连续 %d 轮全是回退旧观测, 从未建立真实观测"
                               "时间线" % self.gated_streak)
            else:
                state, reason = "unknown", "尚无真实观测时间线，不猜测新鲜度"
        elif age > self.max_age_s:
            state = "stale"
            reasons.append("距上次真实观测 %.3fs > %.3fs" % (age, self.max_age_s))
        elif self.gated_streak >= self.max_gated:
            state = "stale"
            reasons.append("连续 %d 轮使用 gated 旧观测" % self.gated_streak)
        else:
            state = "fresh"
        if state == "stale" and self.gated_streak and gated:
            reasons.append("本轮为回退旧观测，未刷新证据时间线")
        if reasons:
            reason = "；".join(reasons)
        elif state == "fresh":
            reason = "真实观测已刷新"
        elif state == "stale":
            reason = "证据已过期"
        else:
            reason = "尚无真实观测时间线，不猜测新鲜度"
        v = FreshnessVerdict(state, state == "stale", reason, age,
                             self.gated_streak, self.max_age_s, self.max_gated,
                             digest, t)
        self.verdicts.append(v)
        self.verdicts = self.verdicts[-128:]
        self.stats[state] = self.stats.get(state, 0) + 1
        if state == "stale":
            self.stats["blocks"] += 1
        return v

    @property
    def state(self) -> str:
        return self.verdicts[-1].state if self.verdicts else "unknown"

    @property
    def stale(self) -> bool:
        return bool(self.verdicts and self.verdicts[-1].stale)

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "state": self.state, "stale": self.stale,
                "max_age_s": self.max_age_s, "max_gated": self.max_gated,
                "stats": dict(self.stats),
                "last": self.verdicts[-1].to_dict() if self.verdicts else None}
