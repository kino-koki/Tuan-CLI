# -*- coding: utf-8 -*-
"""视觉能力探针的稳定性层：单次答对不等于稳定具备视觉能力。

需求场景：把极简校准图（纯白底 + 蓝色方形）丢给所选模型，只有
「完全符合所有特征」才允许开启图像/视频 token 路线。本层补上工程
上必须有的防抖与归因：

  * 连续 N 轮（默认 2）全部严格命中才升级为 vision；
  * 任一轮说错 / 漏特征 / 超时 / 端点不支持图像，立即回到 text_only，
    并清空连续计数（fail-closed，不允许用偶尔蒙对开图）；
  * 结论按 (endpoint, model) 缓存，但失败结论只做短 TTL 缓存，给
    端点恢复的机会，避免「一次抖动永久禁用」；
  * 降级原因显式分类，写入 capabilities 供审计，而不是笼统 false。

本层不修改校准图，也不放宽判定：判定仍由 vision_capability.judge 执行。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from . import vision_capability as vc

DEGRADE_REASONS = ("no_endpoint", "request_failed", "unsupported_image",
                   "incomplete_features", "contradiction", "vision_error",
                   "flaky", "probe_disabled", "override")

@dataclass
class StabilityState:
    """单个 (endpoint, model) 的连续通过轨迹。"""
    consecutive_passes: int = 0
    rounds: int = 0
    failures: int = 0
    last_reason: str = ""
    stable_vision: bool = False
    degrade_reason: str = ""
    history: list[bool] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"consecutive_passes": self.consecutive_passes,
                "rounds": self.rounds, "failures": self.failures,
                "last_reason": self.last_reason,
                "stable_vision": self.stable_vision,
                "degrade_reason": self.degrade_reason,
                "history": list(self.history[-16:])}

@dataclass
class StableProbeResult:
    """稳定性探测的可审计结论。"""
    probed: bool = True
    has_vision: bool = False
    mode: str = "text_only"
    required_passes: int = 2
    rounds_run: int = 0
    consecutive_passes: int = 0
    degrade_reason: str = ""
    flaky: bool = False
    state: StabilityState = field(default_factory=StabilityState)
    probe: vc.VisionProbeResult = field(default_factory=vc.VisionProbeResult)
    cached: bool = False
    endpoint: str = ""
    model: str = ""
    latency_ms: float = 0.0

    def to_dict(self) -> dict:
        return {"probed": self.probed, "has_vision": self.has_vision,
                "mode": self.mode, "required_passes": self.required_passes,
                "rounds_run": self.rounds_run,
                "consecutive_passes": self.consecutive_passes,
                "degrade_reason": self.degrade_reason, "flaky": self.flaky,
                "state": self.state.to_dict(), "probe": self.probe.to_dict(),
                "cached": self.cached, "endpoint": self.endpoint,
                "model": self.model, "latency_ms": round(self.latency_ms, 2)}

class StabilityCache:
    """稳定结论缓存；失败结论短 TTL，成功结论长 TTL。"""
    def __init__(self, success_ttl: float = 600.0, failure_ttl: float = 60.0) -> None:
        self.success_ttl, self.failure_ttl = success_ttl, failure_ttl
        self._d: dict[tuple[str, str], tuple[float, StableProbeResult, StabilityState]] = {}
        self.stats = {"hits": 0, "misses": 0}

    def _ttl(self, r: StableProbeResult) -> float:
        return self.success_ttl if r.has_vision else self.failure_ttl

    def get(self, k: tuple[str, str]) -> Optional[tuple[StableProbeResult, StabilityState]]:
        v = self._d.get(k)
        if not v:
            self.stats["misses"] += 1
            return None
        ts, r, st = v
        if time.monotonic() - ts > self._ttl(r):
            self._d.pop(k, None)
            self.stats["misses"] += 1
            return None
        r2 = StableProbeResult(**{**r.to_dict(), "state": st, "probe": r.probe})
        r2.cached = True
        self.stats["hits"] += 1
        return r2, st

    def put(self, k: tuple[str, str], r: StableProbeResult, st: StabilityState) -> None:
        self._d[k] = (time.monotonic(), r, st)

    def invalidate(self, key: Optional[tuple[str, str]] = None) -> int:
        """只失效指定 (endpoint, model) 的缓存项；None 表示全清。

        热切换单个 agent 不应把同进程里其他 agent 的探测结论一并抹掉。
        """
        if key is None:
            n = len(self._d); self._d.clear(); return n
        existed = key in self._d
        self._d.pop(key, None)
        return int(existed)

    def keys(self) -> list[tuple[str, str]]: return list(self._d)

    def clear(self) -> None:
        self._d.clear()

    def __len__(self) -> int: return len(self._d)

CACHE = StabilityCache()

def classify(result: vc.VisionProbeResult) -> str:
    """把单次探测结果映射到显式降级原因。"""
    reason = result.reason or ""
    if reason.startswith("no_endpoint"): return "no_endpoint"
    if reason.startswith("request_failed"): return "request_failed"
    cs = set(result.contradictions or [])
    if "vision_error" in cs: return "vision_error"
    if "no_image" in cs: return "unsupported_image"
    if cs: return "contradiction"
    if result.missing: return "incomplete_features"
    return ""

class StableVisionProbe:
    """多轮严格确认：只有连续 required_passes 轮全命中才开启视觉。"""
    def __init__(self, base_url: str = "", model: str = "", api_key: str = "",
                 required_passes: int = 2, timeout: float = 8.0,
                 cache: Optional[StabilityCache] = None,
                 image: Optional[vc.CalibrationImage] = None,
                 probe_factory: Any = None) -> None:
        self.base_url, self.model, self.api_key = base_url.rstrip("/"), model, api_key
        self.required_passes = max(1, int(required_passes))
        self.timeout = timeout
        self.cache = cache if cache is not None else CACHE
        self.image = image
        self.probe_factory = probe_factory
        self.states: dict[tuple[str, str], StabilityState] = {}
        self.stats = {"rounds": 0, "passes": 0, "failures": 0,
                      "cache_hits": 0, "upgrades": 0, "downgrades": 0}

    @property
    def key(self) -> tuple[str, str]: return (self.base_url, self.model)

    def _state(self) -> StabilityState:
        return self.states.setdefault(self.key, StabilityState())

    def _probe(self) -> vc.VisionCapabilityProbe:
        if self.probe_factory is not None:
            made: vc.VisionCapabilityProbe = self.probe_factory()
            return made
        return vc.VisionCapabilityProbe(
            self.base_url, self.model, self.api_key, timeout=self.timeout,
            cache=vc._ProbeCache(0.0), image=self.image)

    def run(self, force: bool = False) -> StableProbeResult:
        t0 = time.monotonic()
        st = self._state()
        k = self.key
        if not force:
            hit = self.cache.get(k)
            if hit is not None:
                self.stats["cache_hits"] += 1
                return hit[0]
        if not self.base_url or not self.model:
            st.consecutive_passes = 0
            st.stable_vision = False
            st.degrade_reason = "no_endpoint"
            st.last_reason = "no_endpoint_configured"
            p = vc.VisionProbeResult(probed=True, mode="text_only",
                                     reason="no_endpoint_configured",
                                     endpoint=self.base_url, model=self.model)
            return self._finish(False, p, st, t0, "no_endpoint", 0)

        rounds = 0
        last: vc.VisionProbeResult = vc.VisionProbeResult()
        degrade = ""
        flaky = False
        for _ in range(self.required_passes):
            rounds += 1
            self.stats["rounds"] += 1
            p = self._probe().run(force=True)
            last = p
            st.rounds += 1
            st.history.append(bool(p.has_vision))
            st.last_reason = p.reason
            if p.has_vision:
                st.consecutive_passes += 1
                self.stats["passes"] += 1
                continue
            degrade = classify(p)
            flaky = st.consecutive_passes > 0  # 曾有通过轮次却抖动失败
            was_stable = st.stable_vision
            st.consecutive_passes = 0
            st.stable_vision = False
            st.failures += 1
            self.stats["failures"] += 1
            # 之前已升级过 → 记一次降级事件
            if was_stable:
                self.stats["downgrades"] += 1
            break
        ok = st.consecutive_passes >= self.required_passes
        if ok:
            st.stable_vision = True
            st.degrade_reason = ""
            self.stats["upgrades"] += 1
        else:
            st.stable_vision = False
            if not degrade:
                degrade = "flaky" if st.consecutive_passes > 0 else "incomplete_features"
            st.degrade_reason = degrade
        return self._finish(ok, last, st, t0, degrade, rounds, flaky)

    def _finish(self, ok: bool, p: vc.VisionProbeResult, st: StabilityState,
                t0: float, degrade: str, rounds: int,
                flaky: bool = False) -> StableProbeResult:
        r = StableProbeResult(
            probed=True, has_vision=ok, mode="vision" if ok else "text_only",
            required_passes=self.required_passes, rounds_run=rounds,
            consecutive_passes=st.consecutive_passes, degrade_reason=degrade,
            flaky=flaky, state=st, probe=p, endpoint=self.base_url, model=self.model,
            latency_ms=(time.monotonic() - t0) * 1000)
        self.cache.put(self.key, r, st)
        return r

def run_stable_probe(config: Any = None, force: bool = False) -> StableProbeResult:
    """从 CuaConfig 读取当前模型与轮数配置，执行稳定探测。"""
    if config is None:
        from .config import CuaConfig
        config = CuaConfig.load()
    base = getattr(config, "base_url", "") or ""
    model = getattr(config, "model", "") or ""
    if not base:
        base = "http://127.0.0.1:11434/v1" if getattr(config, "planner", "") == "ollama" \
               else "https://api.openai.com/v1"
    return StableVisionProbe(
        base, model, getattr(config, "api_key", ""),
        required_passes=getattr(config, "vision_probe_rounds", 2),
        timeout=getattr(config, "vision_probe_timeout", 8.0),
    ).run(force=force)
