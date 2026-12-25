# -*- coding: utf-8 -*-
"""语音插话优先级演练：把 Skydive 式交互做成可复现的 harness 证据链。

端到端复现三件事（都用真实对象，不打桩断言）：
  1. 话没说完就动手：partial 增量意图命中固定命令，空闲时立即短路执行；
  2. 用户输入优先于智能体输入：planner 生成流半途，语音 partial 经
     `runtime.override` 在 chunk 边界作废旧 generator 并切到新计划；
  3. 旧 epoch 的命令不落地：被作废的 generator 余下 chunk（含危险/大坐标）
     不进入 trace，队列取消/失效计数与审计事件一致。

同时验证音频 token 与连续帧 token 的统一时间轴、零图像出口、以及
生成中短路被正确延后（不重入覆盖外层生成流）。
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

from . import diag
from .backends import build_agent
from .audio_token import synth_pcm
from .perception import Frame

STALE_MARKER = "click 999 999"
NEW_MARKER = "scroll -3"

class InterruptingPlanner:
    """第二个 chunk 之前触发语音 partial 的流式 planner（真实 generator）。"""
    name = "interrupting-scripted"
    def __init__(self, gateway: Any) -> None:
        self.gateway = gateway
        self.requests = 0
        self.partial = None
        self.stats = {"chunks": 0}
    def stream(self, prompt: str, context: Any = None):
        self.requests += 1
        if self.requests == 1:
            yield "click 10 10\n"
            # 生成尚未结束：语音增量意图到达
            self.partial = self.gateway.feed_partial("向下滚动")
            yield "observe\n"
            yield STALE_MARKER + "\n"     # 旧计划余下内容，必须全部作废
            yield "done\n"
        else:
            yield NEW_MARKER + "\n"
            yield "done\n"

@dataclass
class VoiceDrillReport:
    all_ok: bool = False
    checks: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    trace: list = field(default_factory=list)
    audit_kinds: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": self.checks,
                "evidence": self.evidence, "trace": self.trace,
                "audit_kinds": self.audit_kinds}

class VoicePreemptionDrill:
    def run(self) -> VoiceDrillReport:
        out = VoiceDrillReport()
        try:
            a, caps = build_agent()
            _seed_frames(a)
            g = a.audio_gateway
            # ① 空闲时 partial 短路（话没说完就动手）
            idle = g.feed_partial("向下滚动")
            idle_trace = [str(t.get("cmd", "")) for t in a.history[-1].report.trace]
            # ② 音频 token + 统一时间轴
            pcm = g.feed_pcm(synth_pcm(0.6))
            # ③ 生成流中途语音插话
            planner = InterruptingPlanner(g)
            a.planner = planner
            rt = a.runtime
            ep0 = a.controller.epoch()
            r = a.handle("随便做点什么")
            trace = [str(t.get("cmd", "")) for t in r.report.trace]
            out.trace = trace
            snap = rt.snapshot()
            kinds = [e.kind for e in a.bus.by_topic("audit")]
            out.audit_kinds = kinds
            # v70: 抽出显式注解的局部, 让生成器变量形状不再依赖 Any|list join。
            _partial_events: list[dict[str, Any]] = (
                list(planner.partial.events) if planner.partial else [])
            out.evidence = {
                "idle_partial_shortcut": idle.shortcut,
                "idle_partial_ms": round(idle.latency_ms, 2),
                "idle_trace": idle_trace,
                "audio_tokens": pcm.audio_tokens,
                "video_tokens": pcm.video_tokens,
                "aligned_pairs": pcm.aligned_pairs,
                "override_queued": bool(planner.partial and planner.partial.override_queued),
                "shortcut_deferred": any(
                    e.get("kind") == "shortcut_deferred_to_override"
                    for e in _partial_events),
                "epoch_before": ep0,
                "epoch_after": a.controller.epoch(),
                "preemptions": r.report.preemptions,
                "injections": rt.stats["injections"],
                "replans": rt.stats["replans"],
                "planner_requests": planner.requests,
                "queue_cancelled": rt.queues.action.stats["cancelled"],
                "queue_superseded": rt.queues.action.stats["superseded"],
                "active_gen_after": getattr(rt, "_active_gen", None) is not None,
                "caps_image_flag": caps["decision_model_receives_image"],
                "payload_has_image_parts": g.report()["payload_has_image_parts"],
                "first_action_ms": round(r.report.first_action_ms, 2),
                "total_ms": round(r.report.total_ms, 2),
            }
            ev = out.evidence
            out.checks = {
                "idle_partial_executed": ev["idle_partial_shortcut"]
                    and NEW_MARKER in idle_trace
                    and ev["idle_partial_ms"] < 50.0,
                "unified_tokens_real": ev["audio_tokens"] >= 20
                    and ev["video_tokens"] >= 3 and ev["aligned_pairs"] >= 1,
                "no_pixel_payload": not ev["payload_has_image_parts"],
                "override_queued": ev["override_queued"],
                "shortcut_not_reentrant": ev["shortcut_deferred"],
                "epoch_bumped": ev["epoch_after"] > ev["epoch_before"],
                "replan_happened": ev["preemptions"] >= 1
                    and ev["replans"] >= 1 and ev["planner_requests"] >= 2,
                # 插话前已执行的第一条保留（epoch 守卫只作废在途/未来动作）
                "stale_chunks_discarded": STALE_MARKER not in trace,
                "old_action_only_before_override": trace.index("click 10 10") == 0,
                "new_plan_executed": NEW_MARKER in trace,
                "audit_has_override": any("override" in k or "preemption" in k
                                          for k in kinds),
                "active_gen_clean": not ev["active_gen_after"],
                # dry-run 下 first_action_ms 恒为 0（未真实注入），用整轮耗时做口径
                "roundtrip_fast": ev["total_ms"] < 100.0,
                "caps_image_flag_false": not ev["caps_image_flag"],
                "stale_marker_not_executed": STALE_MARKER not in trace,
                "preempt_trace_exactly_one_old_action": trace.count("click 10 10") == 1,
            }
            out.all_ok = all(out.checks.values())
            return out
        except Exception as ex:
            diag.record("voice_preemption_drill", ex)
            out.checks = {"exception": type(ex).__name__}
            return out

def _seed_frames(a, n=3):
    import numpy as np
    from PIL import Image
    for i in range(n):
        b = io.BytesIO()
        Image.fromarray(np.full((240, 320, 3), 20+i*8,
                               dtype=np.uint8)).save(b, format="PNG")
        a.runtime.ring.push(Frame(b.getvalue(), 320, 240, ts=i*0.1))
