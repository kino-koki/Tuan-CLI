# -*- coding: utf-8 -*-
"""混合版本自动适配：按所选模型的真实视觉能力，在两条路线间自动切换。

  probe 判定「完全符合校准图所有特征」 → vision 模式（GPT 那种：图像/视频 token
  可进模型，视觉兜底接上，视频 token 管线启用）
  否则                                → text_only 模式（纯文本：AX/DOM/OCR
  文本 + 元素 ID，禁止任何图像进入决策模型，坐标只来自结构化树）

关键：**适配不是贴标签，而是真的改 agent 的接线**。
text_only 会把 vision_backend 摘掉、给视频管线套上拒绝送图的护栏、
并把 caps 的四个可观测字段写成纯文本口径。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from . import vision_capability as vc
from . import probe_stability as ps
from . import text_observation as to
from . import runtime_policy as rp

MODES = ("auto", "vision", "text_only")

@dataclass
class AdaptiveDecision:
    mode: str = "text_only"          # vision | text_only
    requested: str = "auto"
    probe: vc.VisionProbeResult = field(default_factory=vc.VisionProbeResult)
    reason: str = ""
    capabilities: dict = field(default_factory=dict)
    stability: Optional[ps.StableProbeResult] = None

    def to_dict(self) -> dict:
        return {"mode": self.mode, "requested": self.requested,
                "reason": self.reason, "probe": self.probe.to_dict(),
                "capabilities": self.capabilities,
                "stability": self.stability.to_dict() if self.stability else None}

class TextOnlyVideoGuard:
    """纯文本模式护栏：包住视频管线，任何「送图给模型」的调用都被明确拒绝。

    不偷偷丢图、也不假装成功；返回结构化拒绝，便于审计与上层回退。
    """
    name = "text_only_guard"
    # 送图给模型的所有出口：不能通过 __getattr__ 透传到 inner
    _SEALED = ("run", "provider", "complete")
    provider = None

    def __init__(self, inner: Any = None, decision: Optional[AdaptiveDecision] = None) -> None:
        self.inner, self.decision = inner, decision
        self.stats = {"blocked": 0, "allowed": 0}
    # v72: 默认值就是 None, 旧注解 list 与真契约不符 (complete 分支会传 None)。
    def _reject(self, frames: Optional[list] = None, **kw) -> dict:
        self.stats["blocked"] += 1
        return {"blocked": True, "reason": "text_only_mode_no_image_to_model",
                "frames_discarded": len(frames or []), "mode": "text_only",
                "hint": "用结构化观察（AX/DOM/OCR 文本 / 元素 ID）走纯文本路线"}
    def run(self, frames: list, prompt: str = "") -> dict:
        return self._reject(frames, prompt=prompt)
    def complete(self, payload: dict) -> dict:
        return self._reject(payload.get("frames") if isinstance(payload, dict) else None)
    def __getattr__(self, name: str):
        # 送图出口一律封闭；其余属性才透传
        if name in self._SEALED: raise AttributeError(name)
        return getattr(self.inner, name)

def _cap_fields(mode: str, probe: vc.VisionProbeResult,
                decision_model_receives_image: bool,
                stability: Optional[ps.StableProbeResult] = None,
                agent: Any = None) -> dict:
    """调研报告建议的四个可观测字段 + 本轮模式与稳定性字段。"""
    st = stability
    return {
        "adaptive_mode": mode,
        "vision_capability_probe": probe.probed,
        "vision_probe_passed": probe.has_vision,
        "harness_vision_provider": (
            "openai_compatible_vision" if mode == "vision" else None),
        "decision_model_receives_image": decision_model_receives_image,
        "coordinate_source": ("model_vision" if mode == "vision"
                              else "structured_tree"),
        "structured_observation_source": (
            "ax_dom_ocr_text" if mode == "text_only" else "ax_dom_ocr_text_plus_vision"),
        "vision_probe_rounds": st.required_passes if st else 0,
        "vision_probe_consecutive_passes": st.consecutive_passes if st else 0,
        "vision_probe_stable": bool(st and st.has_vision),
        "vision_probe_degrade_reason": st.degrade_reason if st else "override",
        "text_observation_numbering": mode == "text_only",
        "observation_sufficiency_gate": True,
        "text_observation_nodes": getattr(agent, "_text_observation_nodes", 0),
        "runtime_task_routing": True,
        "runtime_budget_guard": True,
        "vision_task_bridge": True,
        "budget_auto_downgrade": True,
        "text_view_snapshot_consistency": True,
        "precise_cache_invalidation": True,
        "safe_alternatives_on_block": True,
        "handle_commands_complete": True,
        "post_hoc_action_ledger": True,
        "audio_input_gateway": True,
        "streaming_preemption": True,
        "skydive_benchmark": True,
        "readme_contract_check": True,
        "structural_layers": True,
        "temporal_reasoning": True,
        "action_effect_verification": True,
        "parallel_overlap": True,
        "parallel_main_path": True,
        "parallel_main_path_enabled": bool(
            getattr(getattr(agent, "runtime", None), "parallel", None)),
    }

def decide(config: Any = None, force: bool = False,
           requested: str = "auto") -> AdaptiveDecision:
    """auto 才做校准图探测；显式 vision/text_only 为人工覆盖（仍留证）。"""
    if config is None:
        from .config import CuaConfig
        config = CuaConfig.load()
    if requested not in MODES: requested = "auto"
    cfg_mode = getattr(config, "adaptive_mode", "auto")
    req = requested if requested != "auto" else (cfg_mode if cfg_mode in MODES else "auto")
    if req == "vision":
        p = vc.VisionProbeResult(probed=False, has_vision=True, mode="vision",
                                 reason="forced_vision_override")
        return AdaptiveDecision("vision", "vision", p,
                                "显式覆盖：强制视觉模式，未做校准图探测",
                                _cap_fields("vision", p, True))
    if req == "text_only":
        p = vc.VisionProbeResult(probed=False, has_vision=False, mode="text_only",
                                 reason="forced_text_only_override")
        return AdaptiveDecision("text_only", "text_only", p,
                                "显式覆盖：强制纯文本模式，未做校准图探测",
                                _cap_fields("text_only", p, False))
    if not getattr(config, "vision_probe_enabled", True):
        p = vc.VisionProbeResult(probed=False, has_vision=False, mode="text_only",
                                 reason="probe_disabled")
        return AdaptiveDecision("text_only", "auto", p,
                                "探针关闭，按 fail-closed 走纯文本",
                                _cap_fields("text_only", p, False))
    # 稳定性防抖：连续 N 轮全部严格命中才允许开启图像/视频 token 路线
    st = ps.run_stable_probe(config, force=force)
    p = st.probe
    mode = "vision" if st.has_vision else "text_only"
    reason = ("校准图连续 %d 轮全特征命中 → 开启视觉路线" % st.required_passes
              if st.has_vision else
              f"校准图未稳定命中 → 纯文本路线（{st.degrade_reason or p.reason}）")
    return AdaptiveDecision(mode, "auto", p, reason,
                            _cap_fields(mode, p, st.has_vision, st), st)

def apply(agent: Any, caps: dict, decision: AdaptiveDecision) -> dict:
    """把决策真正接到 agent 上，并回写 capabilities。"""
    mode = decision.mode
    agent.adaptive_decision = decision
    agent.runtime_policy = rp.RuntimePolicy(mode)
    # 能力字段依赖真实接线状态，先落节点数再生成 caps
    decision.capabilities = _cap_fields(
        mode, decision.probe, mode == "vision", decision.stability, agent)
    agent.adaptive_policy = decision.capabilities
    if mode == "text_only":
        # 1) 摘掉视觉兜底：结构化优先仍在，但任何帧都不会进模型
        vis = getattr(getattr(agent, "runtime", None), "vision", None)
        if vis is not None:
            if getattr(vis, "backend", None) is not None:
                agent._stashed_vision_backend = vis.backend
            vis.backend = None
        agent.vision_backend = None
        # 2) 视频 token 管线套护栏，禁止送图（已是护栏则不重复包裹）
        vp = getattr(agent, "video_pipeline", None)
        if not isinstance(vp, TextOnlyVideoGuard):
            vp = TextOnlyVideoGuard(vp, decision)
        else:
            vp.decision = decision
        agent.video_pipeline = vp
        # 3) 结构化观察源保持开启（AX/DOM/OCR 文本 / 元素 ID）
        agent.text_only_enforced = True
        # 4) 编号化纯文本观测 + 充分性门控：文本模型也能做空间指代
        obs = to.TextualObservation()
        axp = getattr(
            getattr(getattr(agent, "runtime", None), "perception", None)
            or getattr(agent, "perception", None), "ax_provider", None)
        if axp:
            try:
                from .perception import Observation
                obs = to.TextualObservation.from_observation(
                    Observation(None, ax_tree=axp()))
            except Exception as ex:
                from . import diag
                diag.record("adaptive.text_observation", ex)
        agent._text_observation_nodes = len(obs.nodes)
        agent.text_locator = to.TextLocator(obs)
        decision.capabilities = _cap_fields(
            mode, decision.probe, False, decision.stability, agent)
        agent.adaptive_policy = decision.capabilities
    else:
        # 视觉模式：恢复视觉兜底与真实视频管线
        agent.text_only_enforced = False
        vis = getattr(getattr(agent, "runtime", None), "vision", None)
        if vis is not None and getattr(vis, "backend", None) is None:
            backend = getattr(agent, "_stashed_vision_backend", None)
            if backend is None and getattr(agent, "adaptive_config", None) is not None:
                from .backends import make_vision_backend
                backend = make_vision_backend(agent.adaptive_config)
            if backend is not None:
                vis.backend = backend
                agent._stashed_vision_backend = backend
        agent.vision_backend = vis
        # 视觉模式不应残留纯文本编号定位器（避免审计看到幽灵视图）
        agent.text_locator = to.TextLocator()
        agent._text_observation_nodes = 0
        # 逐层解包：历史版本可能残留嵌套护栏，只脱一层会留下幽灵 guard
        vp = getattr(agent, "video_pipeline", None)
        while isinstance(vp, TextOnlyVideoGuard):
            vp = vp.inner
        agent.video_pipeline = vp
        decision.capabilities = _cap_fields(
            mode, decision.probe, True, decision.stability, agent)
        agent.adaptive_policy = decision.capabilities
    # 把混合控制器真实挂进 Runtime 主链路（不只是 agent 上的旁路对象）
    from .hybrid_runtime import attach
    from .hybrid_audit import audit_agent
    old = getattr(agent, "hybrid", None)
    prior = list(getattr(old, "events", []) or [])
    nc = attach(agent, decision, caps)
    if prior:
        nc.events = (prior + nc.events)[-128:]
        nc._seq = max((int(e.get("seq", 0)) for e in nc.events), default=0)
    audit_agent(agent)
    caps.update(decision.capabilities)
    return caps

def degrade(agent: Any, caps: dict, reason: str = "budget_exhausted") -> AdaptiveDecision:
    """运行时预算耗尽：复用完整接线逻辑降级到 text_only，不留幽灵部件。

    与 decide 的区别：不做新的校准图探测（模型能力没变，是预算用完了），
    但保留原 probe/stability 证据，并把降级原因写进决策 reason 供审计。
    """
    old = getattr(agent, "adaptive_decision", None)
    p = getattr(old, "probe", None) or vc.VisionProbeResult(
        probed=True, has_vision=True, mode="vision",
        reason="budget_exhausted_before_degrade")
    st = getattr(old, "stability", None)
    d = AdaptiveDecision(
        "text_only", "auto", p,
        f"运行时预算耗尽，已真实降级为纯文本路线（{reason}）",
        _cap_fields("text_only", p, False, st, agent), st)
    old_policy = getattr(agent, "runtime_policy", None)
    apply(agent, caps, d)
    # 降级不应重置预算：把已耗尽的账本与统计延续到新控制器
    nh = getattr(agent, "hybrid", None)
    if old_policy is not None and nh is not None:
        old_policy.set_mode("text_only")
        agent.runtime_policy = old_policy
        nh.policy = old_policy
        nh.vision_bridge.policy = old_policy
    return d

def build_adaptive(config: Any = None, mode: str = "auto", force: bool = False,
                   **kw):
    """一步到位：探测 → 决策 → 组装 agent → 真实接线 → 回写 caps。"""
    from .backends import build_agent
    if config is None:
        from .config import CuaConfig
        config = CuaConfig.load()
    d = decide(config, force=force, requested=mode)
    a, caps = build_agent(config=config, **kw)
    a.adaptive_config = config
    apply(a, caps, d)
    return a, caps, d

def allows_image_to_model(agent: Any) -> bool:
    """供上层/MCP/审计查询：当前这条链路是否允许图像进决策模型。"""
    p = getattr(agent, "adaptive_policy", None)
    return bool(p and p.get("decision_model_receives_image"))
