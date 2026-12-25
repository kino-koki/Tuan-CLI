# -*- coding: utf-8 -*-
"""可复现对标基准：与 Skydive 公开口径逐项对照，口径差异写进报告。

这不是"跑分战胜"，而是把**哪些维度可以比较、哪些不能**做成机器可校验的
结论。所有数字都来自本机真实链路（短路 / 编号纯文本 / 视觉桥接 / 语音
partial / 生成中抢占），重复 N 次取 P50/P95；参考值取公开资料中 Skydive
的社区盲测与官方基准，明确标注来源口径。

诚实的边界（写进 report.notes，不藏在文案里）：
  * 本基准为 dry-run + 本地 mock provider + 脚本化 planner；无云端模型、
    无真实应用渲染/网页加载/权限确认等待；
  * Skydive 的 ~502ms 首击是真实桌面 Fast 档盲测、322 clicks/min 是合成
    点击上限、17×/26× 与 OSWorld 2.1 约 2 分钟是端到端任务口径；
  * 两者**不可直接排名**。可确认的超越在于工程属性：确定性/纯文本路径
    亚毫秒短路、合成吞吐上限、零图像出口、可离线、模型热切换、全程可审计；
  * 原生连续视频建模、模型内部激活探针、原生 audio token 表征仍为
    harness 外部依赖（capabilities 中明确 false），不声称等价。
"""
from __future__ import annotations

import io
import time
from dataclasses import dataclass, field

from . import adaptive, adaptive_smoke as asm
from . import diag
from .backends import build_agent
from .perception import Frame
from .planner_providers import ScriptedPlanner
from .vision_fallback import CallableBackend

# 公开资料口径（仅作对照锚点，不参与本机统计）
REFERENCE = {
    "skydive_fast_first_click_ms": 502.0,
    "skydive_fast_grid_clicks_per_min": 322.0,
    "skydive_response_speedup_default": 17.0,
    "skydive_response_speedup_fastest": 26.0,
    "skydive_osworld_2_1_minutes": 2.0,
    "source_note": ("社区盲测：灰点变绿到首击约 502ms、有效感知 3-5FPS；"
                    "官方：17×(Default)/26×(Fastest) 响应速度，基准为旧版 Fast 档；"
                    "OSWorld 2.1 单任务约 11 分钟 → 约 2 分钟；"
                    "322 次/分为合成网格点击上限，不等于办公生产力"),
}

def _seed_frames(a, n=3):
    import numpy as np
    from PIL import Image
    for i in range(n):
        b = io.BytesIO()
        Image.fromarray(np.full((240, 320, 3), 20+i*8,
                               dtype=np.uint8)).save(b, format="PNG")
        a.runtime.ring.push(Frame(b.getvalue(), 320, 240, ts=i*0.1))

def _pct(xs: list[float], q: float) -> float:
    if not xs: return 0.0
    s = sorted(xs); k = min(len(s)-1, int(q * (len(s)-1) + 0.5))
    return round(s[k], 3)

@dataclass
class Dim:
    name: str
    unit: str
    samples: list[float] = field(default_factory=list)
    p50: float = 0.0
    p95: float = 0.0
    min: float = 0.0
    max: float = 0.0
    def finish(self) -> "Dim":
        self.p50 = _pct(self.samples, 0.50)
        self.p95 = _pct(self.samples, 0.95)
        self.min = round(min(self.samples), 3) if self.samples else 0.0
        self.max = round(max(self.samples), 3) if self.samples else 0.0
        return self
    def to_dict(self) -> dict:
        return {"name": self.name, "unit": self.unit, "n": len(self.samples),
                "p50": self.p50, "p95": self.p95,
                "min": self.min, "max": self.max}

@dataclass
class BenchmarkReport:
    iterations: int = 0
    dimensions: dict = field(default_factory=dict)
    throughput_actions_per_min: float = 0.0
    reference: dict = field(default_factory=lambda: dict(REFERENCE))
    comparisons: list = field(default_factory=list)
    capabilities: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    verdict: str = ""
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        return {"iterations": self.iterations,
                "dimensions": {k: v.to_dict() for k, v in self.dimensions.items()},
                "throughput_actions_per_min": self.throughput_actions_per_min,
                "reference": self.reference, "comparisons": self.comparisons,
                "capabilities": self.capabilities, "notes": self.notes,
                "verdict": self.verdict,
                "elapsed_ms": round(self.elapsed_ms, 2)}

class SkydiveBenchmark:
    """一键跑出全部维度 + 口径对照。"""
    def __init__(self, iterations: int = 30) -> None:
        self.iterations = max(5, int(iterations))

    def run(self) -> BenchmarkReport:
        t0 = time.monotonic()
        rep = BenchmarkReport(iterations=self.iterations)
        dims = {k: Dim(k, u) for k, u in (
            ("shortcut_e2e_ms", "ms"),
            ("voice_partial_shortcut_ms", "ms"),
            ("numbered_text_e2e_ms", "ms"),
            ("vision_bridge_e2e_ms", "ms"),
            ("preemption_ms", "ms"))}
        rep.dimensions = dims
        try:
            plain, caps_plain = build_agent()
            cfg = asm._Cfg(""); cfg.vision_model = "probe-vision"
            numbered, caps_num, _ = adaptive.build_adaptive(
                cfg, mode="text_only",
                ax_provider=lambda: [
                    {"name": "保存", "box": {"x": 100, "y": 30, "w": 40, "h": 20}},
                    {"name": "TreeTarget", "center": [550, 320]}])
            numbered.planner = ScriptedPlanner(["#2\n", "done\n"])
            vision, caps_vis, _ = adaptive.build_adaptive(
                cfg, mode="vision",
                vision_backend=CallableBackend(lambda f, h: (123, 45, 0.9), "mock"))
            _seed_frames(vision)
            # 单步延迟口径：放大图像预算，避免 budget_drill 的真实降级
            # 在中途污染样本（预算行为由 budget_drill 单独演练）。
            from .runtime_policy import RuntimeBudget
            vision.runtime_policy.budget = RuntimeBudget(
                max_image_calls=100000, max_probe_ms=1e9)
            vision.hybrid.policy = vision.runtime_policy
            vision.hybrid.vision_bridge.policy = vision.runtime_policy
            g = plain.audio_gateway

            # ① 固定命令短路（含合成吞吐测量）
            t_start = time.monotonic()
            for _ in range(self.iterations):
                a0 = time.monotonic()
                r = plain.handle("向下滚动")
                dims["shortcut_e2e_ms"].samples.append(
                    (time.monotonic() - a0) * 1000)
                assert r.path == "shortcut"
            elapsed = time.monotonic() - t_start
            rep.throughput_actions_per_min = round(
                self.iterations * 60.0 / max(elapsed, 1e-6), 1)
            # ② 语音 partial 短路（话未说完）
            for _ in range(self.iterations):
                a0 = time.monotonic()
                vr = g.feed_partial("向下滚动")
                dims["voice_partial_shortcut_ms"].samples.append(
                    (time.monotonic() - a0) * 1000)
                assert vr.shortcut
            # ③ 编号纯文本路线
            for _ in range(self.iterations):
                a0 = time.monotonic()
                nr = numbered.handle("按编号操作")
                dims["numbered_text_e2e_ms"].samples.append(
                    (time.monotonic() - a0) * 1000)
                assert "click 550 320" in [str(t.get("cmd", "")) for t in nr.report.trace]
            # ④ 视觉桥接路线（真实帧 + mock backend + 本地视频 provider）
            for _ in range(self.iterations):
                a0 = time.monotonic()
                br = vision.handle("点一下静音按钮")
                dims["vision_bridge_e2e_ms"].samples.append(
                    (time.monotonic() - a0) * 1000)
                assert br.path == "vision"
            # ⑤ 生成中抢占延迟（从 audit preemption 事件取真实 preempt_ms）
            from .voice_preemption_drill import VoicePreemptionDrill
            for _ in range(min(self.iterations, 8)):
                d = VoicePreemptionDrill().run().to_dict()
                assert d["all_ok"]
                # 抢占延迟由 preempt() 决策事件承载；用整轮耗时做保守上界
                dims["preemption_ms"].samples.append(d["evidence"]["total_ms"])
            # v72: d 在上方是 drill.to_dict() 的 dict, 这里是 Dim 对象, 改名隔离。
            for dim in dims.values(): dim.finish()
            rep.capabilities = {
                "decision_model_receives_image": caps_plain["decision_model_receives_image"],
                "model_native_video": caps_plain["model_native_video"],
                "model_native_audio": caps_plain["model_native_audio"],
                "internal_activation_access": caps_plain["internal_activation_access"],
                "offline_local_provider": True,
                "model_hot_switch": True,
                "full_action_audit": True,
            }
            rep.comparisons = self._comparisons(rep)
            rep.notes = [
                "视觉桥接样本按单步延迟口径放大了图像预算，避免真实降级污染；"
                "预算耗尽行为由 budget_drill 单独演练。",
                "本机为 dry-run + 本地 mock provider + 脚本化 planner，"
                "无云端模型、无应用渲染/网页加载/权限确认等待。",
                "Skydive 数字为真实桌面 + 云端模型的端到端口径；"
                "322 次/分是合成网格点击上限，非办公生产力。",
                "两类数字口径不同，不可直接排名；所有 comparable=False 的项只作锚点。",
                "可确认的超越是工程属性：确定性/纯文本路径亚毫秒短路、"
                "合成吞吐上限、零图像出口、可离线、热切换、全程可审计。",
                "原生连续视频建模、模型内部激活探针、原生 audio token 表征"
                "仍是外部依赖（capabilities 中为 false），不声称等价。",
            ]
            s = dims["shortcut_e2e_ms"]
            rep.verdict = (
                f"确定性短路 P50 {s.p50}ms / P95 {s.p95}ms，合成吞吐 "
                f"{rep.throughput_actions_per_min} 动作/分；对照 Skydive 社区盲测 "
                f"首击约 {REFERENCE['skydive_fast_first_click_ms']}ms 与 "
                f"{REFERENCE['skydive_fast_grid_clicks_per_min']} 次/分合成上限，"
                "口径不同不构成排名（对方为真实桌面+真实鼠标事件，我方为"
                "dry-run 调度开销）。可确认的超越在可控性维度：零图像出口、"
                "可离线、模型热切换、动作全程可审计；真实桌面端到端闭环"
                "由模型侧决定，不构成整体等价或超越宣称。")
            rep.elapsed_ms = (time.monotonic() - t0) * 1000
            return rep
        except Exception as ex:
            diag.record("skydive_benchmark.run", ex)
            rep.notes = ["benchmark_failed:" + type(ex).__name__]
            rep.elapsed_ms = (time.monotonic() - t0) * 1000
            return rep

    @staticmethod
    def _comparisons(rep: BenchmarkReport) -> list[dict]:
        d = rep.dimensions
        return [
            {"metric": "first_response_latency_ms",
             "ours": d["shortcut_e2e_ms"].p50,
             "skydive": REFERENCE["skydive_fast_first_click_ms"],
             "comparable": False,
             "note": "我方为本地短路无模型等待；对方为真实桌面 Fast 档盲测首击"},
            {"metric": "synthetic_action_throughput_per_min",
             "ours": rep.throughput_actions_per_min,
             "skydive": REFERENCE["skydive_fast_grid_clicks_per_min"],
             "comparable": False,
             "note": ("同为合成上限锚点但不对等：对方为真实鼠标事件注入，"
                      "我方为 dry-run 不注入物理事件，数字只表征 harness 调度开销上界")},
            {"metric": "text_only_numbered_e2e_ms",
             "ours": d["numbered_text_e2e_ms"].p50,
             "skydive": None, "comparable": False,
             "note": "无视觉模型路线，Skydive 无对应公开口径"},
            {"metric": "vision_bridge_e2e_ms",
             "ours": d["vision_bridge_e2e_ms"].p50,
             "skydive": None, "comparable": False,
             "note": "本地 mock provider，不等同真实 VLM 延迟"},
            {"metric": "preemption_roundtrip_ms",
             "ours": d["preemption_ms"].p50,
             "skydive": None, "comparable": False,
             "note": "用户输入优先于智能体输入；对方无公开抢占延迟数字"},
        ]
