# -*- coding: utf-8 -*-
"""运行时模型热切换：换模型不重建 agent，重新探测并真实迁移接线。

上游 Tuan-CLI 支持 63 家 provider 热插拔；本层补齐对应语义：
同一 agent 实例在切换所选模型后，必须重新做校准图稳定性探测，并把
**所有**曾被 text_only 摘掉的部件接回（或反之）：视觉兜底 backend、
视频 token 管线护栏、编号文本定位器、运行时策略、混合控制器与
能力字段。切换前后差异、降级原因与图像出口状态写入审计时间线。

关键：缓存按新 (endpoint, model) 重新计算，force 重探，旧结论不外溢；
混合控制器的历史审计事件按原顺序迁移，序号接续。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from . import adaptive
from . import probe_stability as ps
from . import vision_capability as vc
from . import diag

@dataclass
class SwitchResult:
    ok: bool = False
    before: str = ""
    after: str = ""
    model_before: str = ""
    model_after: str = ""
    reason: str = ""
    probe: dict = field(default_factory=dict)
    stability: dict = field(default_factory=dict)
    capabilities: dict = field(default_factory=dict)
    wiring: dict = field(default_factory=dict)
    cache_invalidated: dict = field(default_factory=dict)
    image_exits: dict = field(default_factory=dict)
    audit_events: int = 0
    latency_ms: float = 0.0

    def to_dict(self) -> dict:
        return {"ok": self.ok, "before": self.before, "after": self.after,
                "model_before": self.model_before, "model_after": self.model_after,
                "reason": self.reason, "probe": self.probe,
                "stability": self.stability, "capabilities": self.capabilities,
                "wiring": self.wiring, "cache_invalidated": self.cache_invalidated,
                "image_exits": self.image_exits,
                "audit_events": self.audit_events,
                "latency_ms": round(self.latency_ms, 2)}

def _wiring_snapshot(agent: Any) -> dict:
    rt = getattr(agent, "runtime", None)
    return {
        "text_only_enforced": bool(getattr(agent, "text_only_enforced", False)),
        "vision_backend": getattr(getattr(rt, "vision", None), "backend", None) is not None,
        "video_guard": type(getattr(agent, "video_pipeline", None)).__name__ == "TextOnlyVideoGuard",
        "text_locator_nodes": len(
            getattr(getattr(getattr(agent, "text_locator", None), "observation", None),
                    "nodes", []) or []),
        "hybrid_mode": getattr(getattr(agent, "hybrid", None), "mode", None),
    }

def switch(agent: Any, caps: Optional[dict] = None, config: Any = None, *,
           model: str = "", base_url: str = "", mode: str = "auto",
           force: bool = True) -> SwitchResult:
    """切换所选模型 → 清缓存 → 重探 → 决策 → 完整迁移接线 → 留审计。"""
    t0 = time.monotonic()
    if caps is None: caps = {}
    cfg = config or getattr(agent, "adaptive_config", None)
    if cfg is None:
        from .config import CuaConfig
        cfg = CuaConfig.load()
    before = getattr(getattr(agent, "adaptive_decision", None), "mode", "text_only")
    model_before = getattr(cfg, "model", "")

    def _probe_key(c: Any) -> tuple[str, str]:
        """与 run_stable_probe / VisionCapabilityProbe 使用完全相同的 key 口径。"""
        base = str(getattr(c, "base_url", "") or "")
        model = str(getattr(c, "model", "") or "")
        if not base:
            base = ("http://127.0.0.1:11434/v1"
                    if getattr(c, "planner", "") == "ollama"
                    else "https://api.openai.com/v1")
        return (base.rstrip("/"), model)

    old_key = _probe_key(cfg)
    out = SwitchResult(before=before, model_before=model_before)
    if model: cfg.model = model
    if base_url: cfg.base_url = base_url
    out.model_after = getattr(cfg, "model", "")
    # 切换后该 (endpoint, model) 的旧结论不可复用：精准失效新旧两个 key，
    # 不 clear 全局——同进程里其他 agent / 其他模型的结论必须保留。
    probe_key = _probe_key(cfg)
    keys = list(dict.fromkeys([old_key, probe_key]))
    ps_invalidated = sum(ps.CACHE.invalidate(k) for k in keys)
    vc_invalidated = sum(vc.CACHE.invalidate(k) for k in keys)
    agent.adaptive_config = cfg
    try:
        d = adaptive.decide(cfg, force=force, requested=mode)
        adaptive.apply(agent, caps, d)
    except Exception as ex:
        diag.record("model_switch.apply", ex)
        out.ok = False
        out.reason = f"switch_failed:{type(ex).__name__}"
        out.cache_invalidated = {"keys": [list(probe_key)], "failed": True}
        out.latency_ms = (time.monotonic() - t0) * 1000
        return out
    out.after = d.mode
    out.ok = True
    out.reason = d.reason
    out.probe = d.probe.to_dict()
    out.stability = d.stability.to_dict() if d.stability else {}
    out.capabilities = dict(d.capabilities)
    out.cache_invalidated = {"keys": [list(k) for k in keys],
                             "stability": ps_invalidated,
                             "vision_probe": vc_invalidated,
                             "global_cleared": False,
                             "remaining_keys": len(ps.CACHE.keys())}
    out.wiring = _wiring_snapshot(agent)
    leaks = getattr(agent, "hybrid", None)
    if leaks is not None:
        out.image_exits = leaks.image_exits().to_dict()
        leaks._event("model_switch", from_mode=before, to_mode=d.mode,
                     from_model=model_before, to_model=out.model_after,
                     reason=d.reason)
        out.audit_events = len(leaks.events)
    from .hybrid_audit import audit_agent
    audit_agent(agent)
    # 能力字典同步：MCP/ACP 传空 dict 时也要让 agent 自身的可观测状态一致
    ap = getattr(agent, "adaptive_policy", None)
    if isinstance(ap, dict): ap.update(d.capabilities)
    agent.adaptive_policy = d.capabilities
    out.capabilities = dict(d.capabilities)
    out.cache_invalidated = {"keys": [list(k) for k in keys],
                             "stability": ps_invalidated,
                             "vision_probe": vc_invalidated,
                             "global_cleared": False,
                             "remaining_keys": len(ps.CACHE.keys())}
    out.latency_ms = (time.monotonic() - t0) * 1000
    return out
