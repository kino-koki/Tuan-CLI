"""空闲触发的预压缩调度 (B8 ``idle_compaction`` 真补齐)。

CC v2.1.290+ 在 200K+ token 上下文上做 idle compaction: 会话空闲、prompt cache
即将过期 (~54min) 时**提前**压缩, 免得缓存过期后整段重算; CLI 与 IDE 走同一套
策略。Tuan 此前有 `ContextManager.compact_if_needed` (按 token 预算触发) 与
`compaction_fusion` (head/tail/elision 形状), 但没有「按空闲墙钟 + 缓存 TTL」
的触发层, 也没有给 CLI / ACP-IDE 共用的单一真值源。本模块补这层。

设计约束:
1. **只做触发判定, 不重复压缩算法**: 调 `ContextManager` 既有 `compact_force`
   / `compact_if_needed`; 本模块不碰消息内容、不碰系统提示前缀。
2. **缓存过期前**: `idle_after = cache_ttl * idle_ratio` (默认 0.8, 即 54min
   缓存的 ~43min) 且 `tokens >= token_threshold` (默认 200000) 才触发;
   空闲不足 / token 不足 / 本空闲周期已压过 → 不触发。
3. **活动后重置**: `note_activity()` 记录最后活动时间并清掉本周期标记,
   用户回来接着聊会重新计时, 不会在活跃对话中途突然压缩。
4. **CLI / IDE 一致性**: 同一 `IdleCompactionScheduler` 类被 `ContextManager`
   (CLI 主链路) 与 ACP/IDE 侧共用, `status()` 与 `decision()` 是唯一口径,
   不搞两套策略; 纯逻辑、可注入 clock, 便于两端复现同一结论。
5. **默认关闭**: `ContextManager` 不传 scheduler 时行为逐字不变。

用法::

    s = IdleCompactionScheduler()
    if s.should_precompact(estimate_messages(messages)):
        manager.compact_force(messages)
        s.mark_compacted()
    s.note_activity()
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

log = logging.getLogger(__name__)

DEFAULT_CACHE_TTL_MINUTES = 54.0
DEFAULT_IDLE_RATIO = 0.8
DEFAULT_TOKEN_THRESHOLD = 200_000


@dataclass
class IdleCompactionScheduler:
    """空闲 + 缓存 TTL 的预压缩触发器 (纯逻辑, 可注入 clock)。"""

    cache_ttl_minutes: float = DEFAULT_CACHE_TTL_MINUTES
    idle_ratio: float = DEFAULT_IDLE_RATIO
    token_threshold: int = DEFAULT_TOKEN_THRESHOLD
    clock: Callable[[], float] = field(default=time.time, repr=False)
    last_activity: float = 0.0
    last_compaction: float = 0.0
    idle_cycles_compacted: int = 0
    decisions: int = 0

    def __post_init__(self) -> None:
        self.cache_ttl_minutes = max(1.0, float(self.cache_ttl_minutes))
        self.idle_ratio = min(0.99, max(0.01, float(self.idle_ratio)))
        self.token_threshold = max(1, int(self.token_threshold))
        if self.last_activity <= 0:
            self.last_activity = self.clock()

    @property
    def idle_after_seconds(self) -> float:
        return self.cache_ttl_minutes * 60.0 * self.idle_ratio

    def note_activity(self, at: Optional[float] = None) -> None:
        """用户/模型有活动: 重新计时, 本空闲周期的压缩标记作废。"""
        self.last_activity = float(at if at is not None else self.clock())

    def mark_compacted(self, at: Optional[float] = None) -> None:
        self.last_compaction = float(at if at is not None else self.clock())
        self.idle_cycles_compacted += 1

    def _idle_seconds(self, now: float) -> float:
        return max(0.0, now - self.last_activity)

    def decision(self, tokens: int, *, at: Optional[float] = None) -> Dict[str, Any]:
        """结构化裁决 (CLI/IDE 共用同一口径, 不只给 bool)。"""
        self.decisions += 1
        now = float(at if at is not None else self.clock())
        idle = self._idle_seconds(now)
        threshold = self.idle_after_seconds
        # 本空闲周期已经压过: last_activity 之后发生过压缩即算已压
        already = self.last_compaction > self.last_activity
        if int(tokens or 0) < self.token_threshold:
            reason = "tokens_below_threshold"
        elif idle < threshold:
            reason = "idle_not_reached"
        elif already:
            reason = "already_compacted_this_idle_cycle"
        else:
            reason = "precompact_before_cache_expiry"
        return {"precompact": reason == "precompact_before_cache_expiry",
                "reason": reason, "tokens": int(tokens or 0),
                "idle_seconds": round(idle, 1),
                "idle_after_seconds": round(threshold, 1),
                "cache_ttl_minutes": self.cache_ttl_minutes,
                "cache_expires_in_seconds": round(
                    max(0.0, self.cache_ttl_minutes * 60.0 - idle), 1),
                "token_threshold": self.token_threshold,
                "already_compacted": already}

    def should_precompact(self, tokens: int, *, at: Optional[float] = None) -> bool:
        return bool(self.decision(tokens, at=at)["precompact"])

    def status(self) -> Dict[str, Any]:
        now = self.clock()
        return {
            "cache_ttl_minutes": self.cache_ttl_minutes,
            "idle_ratio": self.idle_ratio,
            "idle_after_seconds": round(self.idle_after_seconds, 1),
            "token_threshold": self.token_threshold,
            "idle_seconds": round(self._idle_seconds(now), 1),
            "idle_cycles_compacted": self.idle_cycles_compacted,
            "decisions": self.decisions,
            "last_compaction": self.last_compaction,
            "shared_truth": True,   # CLI 与 IDE/ACP 复用同一实例/同一 decision()
            "network": False,
        }


def build_from_config(config: Any) -> Optional[IdleCompactionScheduler]:
    """可选配置装配: `context.idle_compaction.enabled` 显式开启才返回实例。

    不开时返回 None, `ContextManager` 行为逐字不变; 配置漂移/坏值一律
    fail-safe 回落 None, 不抛给启动链。
    """
    try:
        enabled = bool(config.get("context.idle_compaction.enabled", False))
        if not enabled:
            return None
        return IdleCompactionScheduler(
            cache_ttl_minutes=float(config.get(
                "context.idle_compaction.cache_ttl_minutes", DEFAULT_CACHE_TTL_MINUTES)),
            idle_ratio=float(config.get(
                "context.idle_compaction.idle_ratio", DEFAULT_IDLE_RATIO)),
            token_threshold=int(config.get(
                "context.idle_compaction.token_threshold", DEFAULT_TOKEN_THRESHOLD)),
        )
    except (AttributeError, TypeError, ValueError, KeyError, OSError) as exc:
        log.debug("build_from_config(): 空闲压缩配置不可用, 已忽略: %s",
                  type(exc).__name__)
        return None


__all__ = ["IdleCompactionScheduler", "build_from_config",
           "DEFAULT_CACHE_TTL_MINUTES", "DEFAULT_IDLE_RATIO",
           "DEFAULT_TOKEN_THRESHOLD"]
