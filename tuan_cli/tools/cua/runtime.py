# -*- coding: utf-8 -*-
"""v2 运行时：把五层 + 事件总线 + 四队列 + 抢占状态机真正接起来。

数据路径（不是示意图，是实际调用顺序）：
  input 事件 -> input 队列 -> PreemptionManager 判抢占/短路
  -> visual 队列（帧差门控后的帧 / 结构化观察）
  -> planner.stream 逐块 -> LineStreamParser 逐行
  -> review 队列（逐条安全审查，带超时）
  -> action 队列（带 epoch 竞态守卫、取消、超时）
  -> executor 执行 -> visual 队列回灌新帧 -> 循环
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from .bus import EventBus
from .queues import QueueSet
from .timeline import Timeline
from .override import PreemptionManager
from .interrupt import InterruptController
from .protocol import LineStreamParser, Command
from .router import route, _VISION_HINTS
from .perception import Perception
from .frame_diff import FrameDifferencer
from .vision_fallback import VisionFallback
from .safety_gate import SafetyGate
from .executor import Executor
from .overlay import Overlay
from .planner_providers import build_prompt
from .continuous_vision import (RingFrames, TransientPopupDetector, MotionTracker,
                                EventDrivenLocator)
from . import diag

class PlanPreempted(Exception):
    """用户插话使当前 planner 生成流作废，需切换到新计划。"""

MAX_REPLAN_DEPTH = 4
EVENT_ACTION_LIMIT = 4

@dataclass
class RuntimeReport:
    path: str = ""
    reason: str = ""
    commands: int = 0
    executed: int = 0
    denied: int = 0
    cancelled: int = 0
    first_action_ms: float = 0.0
    total_ms: float = 0.0
    preemptions: int = 0
    visual_events: int = 0
    tokens_estimated: int = 0
    trace: list[dict] = field(default_factory=list)

class Runtime:
    def __init__(self, *, bus: Optional[EventBus] = None,
                 controller: Optional[InterruptController] = None,
                 queues: Optional[QueueSet] = None,
                 perception: Optional[Perception] = None,
                 differ: Optional[FrameDifferencer] = None,
                 vision: Optional[VisionFallback] = None,
                 gate: Optional[SafetyGate] = None,
                 executor: Optional[Executor] = None,
                 overlay: Optional[Overlay] = None,
                 planner: Any = None, event_driven: bool = True,
                 probe: Any = None) -> None:
        self.bus = bus or EventBus()
        self.controller = controller or InterruptController()
        self.queues = queues or QueueSet(self.bus)
        self.timeline = Timeline(self.bus)
        self.preempt = PreemptionManager(self.bus, self.queues, self.controller)
        self.perception = perception or Perception()
        self.differ = differ or FrameDifferencer()
        self.vision = vision or VisionFallback()
        self.gate = gate or SafetyGate(pause_seconds=0)
        self.executor = executor or Executor(mode="dry-run")
        self.overlay = overlay or Overlay()
        self.executor.overlay = self.overlay
        self.planner = planner
        self.reports: list[RuntimeReport] = []
        # 连续视觉弱项攻坚：环形帧缓冲 + 弹窗生命周期 + 运动预测 + 事件驱动定位
        self.event_driven = event_driven
        self.ring = RingFrames()
        self.popup = TransientPopupDetector(self.ring)
        self.motion = MotionTracker()
        self.locator = EventDrivenLocator(self.ring, vision=self.vision,
                                          popup=self.popup)
        self.pending_events: list[Command] = []
        self._injected: list[str] = []
        self._active_gen: Any = None
        self.probe = probe
        # 混合适配钩子：None 时主链路逐字保持旧行为；由 adaptive.apply 挂接
        self.hybrid = None
        # prompt 钩子：跨帧时间状态等纯文本增强在此注入（不改命令/轨迹语义）
        self.prompt_hooks: list = []
        # 效果钩子：动作执行并回灌新观测后调用（只观测/建议，不改轨迹）
        self.effect_hooks: list = []
        # 并行主链路钩子：None 时逐字保持同步 _run_stream；由 backend 挂接
        self.parallel = None
        self._parallel_active = False
        self.stats = {"event_actions": 0, "popups": 0, "injections": 0,
                      "replans": 0, "motion_predictions": 0,
                      "probe_checks": 0, "probe_blocks": 0}

    # ---------- 感知回灌 ----------
    def observe(self, *, force: bool = False, reason: str = "") -> Any:
        obs = self.perception.observe(force=force, reason=reason)
        ep = self.controller.epoch()
        # 连续帧缓冲：把真实帧送进弹窗检测 / 运动跟踪 / 事件驱动定位
        if obs.frame is not None and obs.frame.data is not None:
            prev = self.ring.last()
            r = self.ring.push(obs.frame)
            if prev is not None and self.event_driven:
                try:
                    for c in self.locator.on_pair(prev, r):
                        if len(self.pending_events) < EVENT_ACTION_LIMIT:
                            self.pending_events.append(c)
                    self.stats["popups"] = len(self.popup.transients())
                except Exception as ex:
                    self.bus.emit("audit", "event_locator_error", {"error": str(ex)})
        self.queues.visual.push("observation",
                               {"structured": obs.structured, "reason": obs.reason,
                                "ax": len(obs.ax_tree), "ocr": len(obs.ocr)},
                               epoch=ep, key=f"obs:{ep}:{obs.reason}:{len(self.bus.by_topic('visual'))}")
        if obs.frame is not None:
            d = self.differ.diff(obs.frame.data, obs.frame.width, obs.frame.height,
                                 t=time.monotonic(), force=force)
            ev = self.bus.emit("visual", "frame_changed" if d.sampled else "frame",
                               {"ratio": round(d.changed_ratio, 5), "bbox": d.bbox,
                                "tokens": d.patch_tokens, "sampled": d.sampled,
                                "interval_ms": self.differ.interval_ms}, epoch=ep)
            if d.sampled:
                self.queues.visual.push("frame", {"seq": ev.seq, "diff": d}, epoch=ep)
        else:
            self.bus.emit("visual", "observation",
                          {"structured": obs.structured, "reason": obs.reason}, epoch=ep)
        return obs

    # ---------- 主入口 ----------
    def handle(self, text: str, *, epoch: Optional[int] = None) -> RuntimeReport:
        t0 = time.monotonic()
        rep = RuntimeReport()
        if self.controller.state.stopped:
            self.controller.resume()
            self.preempt.resume()
        ep = self.controller.epoch() if epoch is None else epoch
        self.queues.input.push("utterance", {"text": text}, epoch=ep)
        self.bus.emit("input", "utterance", {"text": text}, epoch=ep)
        # ⓪ 混合适配前置判定（text_only 下视觉必需任务直接 blocked）
        if self.hybrid is not None and self.hybrid.before_handle(text, rep):
            self._finalize(rep, t0)
            return rep
        if self.hybrid is not None and self.hybrid.handle_vision(text, rep, ep, t0):
            return rep
        # ① 固定命令短路
        r = route(text)
        if r is not None:
            rep.path = "shortcut"
            self._run_commands((c.to_line() + "\n" for c in r.commands), ep, rep, t0)
            self._finalize(rep, t0)
            return rep
        # ② 只需看屏定位
        if _VISION_HINTS.search(text or ""):
            rep.path = "vision"
            obs = self.observe(force=True, reason="vision_locate")
            cmd = self.vision.click_command(obs, text)
            if cmd is not None:
                self._run_commands(iter([cmd.to_line() + "\n", "done\n"]), ep, rep, t0)
            else:
                rep.reason = "cannot_locate_conservative_block"
            self._finalize(rep, t0)
            return rep
        # ③ 流式规划
        rep.path = "planner"
        if self.planner is None:
            rep.reason = "no_planner_configured"
            self._finalize(rep, t0)
            return rep
        self.preempt.begin_plan()
        ctx = self.observe(reason="planner_context")
        prompt = build_prompt(text, ctx)
        if self.hybrid is not None:
            prompt = self.hybrid.augment_prompt(prompt, ctx)
        for hook in self.prompt_hooks:
            try: prompt = hook(prompt)
            except Exception as ex: diag.record("runtime.prompt_hook", ex)
        chunks = self.planner.stream(prompt, ctx)
        if self.hybrid is not None:
            chunks = self.hybrid.wrap_stream(chunks, ctx)
        if self.parallel is not None:
            self._parallel_active = True
            try:
                self.parallel.run(chunks, ep, rep, t0)
            finally:
                self._parallel_active = False
        else:
            self._run_stream(chunks, ep, rep, t0)
        self.preempt.done()
        self._finalize(rep, t0)
        return rep

    def _run_commands(self, chunks: Iterable[str], ep: int, rep: RuntimeReport, t0: float) -> None:
        def gen():
            for c in chunks:
                yield c
        self._run_stream(gen(), ep, rep, t0)

    def _run_stream(self, chunks: Iterable[str], ep: int,
                    rep: RuntimeReport, t0: float, depth: int = 0) -> None:
        """逐行流式主循环；支持生成中插话（真正作废 generator 并续跑新计划）。"""
        parser = LineStreamParser()
        first = True
        # 重入保护：保存调用前的 generator，finally 恢复，避免任何
        # 嵌套调用（如急停窗口里的短路）把外层生成流覆盖丢失。
        prev_gen = self._active_gen
        self._active_gen = iter(chunks)
        try:
            while True:
                self._drain_events(ep, rep, t0)
                # 生成中插入新输入：在 chunk 边界立刻打断，不吞下旧流余下内容
                if self._injected and depth < MAX_REPLAN_DEPTH:
                    text = self._injected.pop(0)
                    self.stats["injections"] += 1
                    self.stats["replans"] += 1
                    self.bus.emit("input", "midstream_override", {"text": text})
                    d = self.preempt.preempt(text)
                    rep.preemptions += 1
                    new_ep = d["new_epoch"]
                    self._drain_events(ep, rep, t0)
                    try: self._active_gen.close()
                    except Exception as ex:
                        diag.record("runtime.gen_close", ex)
                    new_chunks = self._plan_for(text, new_ep)
                    if new_chunks is not None:
                        self._run_stream(new_chunks, new_ep, rep, t0, depth + 1)
                    else:
                        rep.reason = "override_no_planner"
                    return
                if not self.preempt.valid(ep):
                    rep.reason = "interrupted"
                    break
                try:
                    chunk = next(self._active_gen)
                except StopIteration:
                    break
                for cmd in parser.feed(chunk):
                    if self._step(cmd, ep, rep, t0, first):
                        self._drain_events(ep, rep, t0)
                        rep.reason = rep.reason or "done"
                        return
                    first = False
                    self._drain_events(ep, rep, t0)
            for cmd in parser.flush():
                if self._step(cmd, ep, rep, t0, first):
                    self._drain_events(ep, rep, t0)
                    rep.reason = rep.reason or "done"
                    return
                first = False
        except PlanPreempted:
            self._run_stream(self._injected and self._plan_for(
                self._injected.pop(0), self.controller.epoch()) or ["stop\n"],
                self.controller.epoch(), rep, t0, depth + 1)
            return
        finally:
            self._active_gen = prev_gen
        self._drain_events(ep, rep, t0)
        if not rep.reason:
            rep.reason = "stream_ended"

    def _plan_for(self, text: str, ep: int):
        """为插话后的新计划生成流式块；无 planner 时保守 stop。"""
        ctx = self.observe(force=True, reason="replan_context")
        if self.planner is None:
            return None
        try:
            prompt = build_prompt(text, ctx)
            h = self.hybrid
            if h is not None: prompt = h.augment_prompt(prompt, ctx)
            for hook in self.prompt_hooks:
                try: prompt = hook(prompt)
                except Exception as ex: diag.record("runtime.replan_prompt_hook", ex)
            chunks = self.planner.stream(prompt, ctx)
            return h.wrap_stream(chunks, ctx) if h is not None else chunks
        except Exception:
            return ["stop\n"]

    def _drain_events(self, ep: int, rep: RuntimeReport, t0: float) -> None:
        """事件驱动定位产出的动作仍要过 review/action 队列与 epoch 守卫。"""
        n = 0
        while self.pending_events and n < EVENT_ACTION_LIMIT:
            c = self.pending_events.pop(0)
            n += 1
            self.stats["event_actions"] += 1
            self.bus.emit("action", "event_driven", {"cmd": c.to_line(), "epoch": ep})
            self._step(c, ep, rep, t0, False, verify=False)

    def _step(self, cmd: Command, ep: int, rep: RuntimeReport, t0: float,
              first: bool, verify: bool = True) -> bool:
        rep.commands += 1
        if cmd.name == "stop":
            self.preempt.stop()
            rep.reason = "stop"
            self.bus.emit("audit", "planner_stop", {"epoch": ep})
            return True
        if cmd.name == "done":
            rep.trace.append({"cmd": "done"})
            return True
        if cmd.name == "observe":
            self.observe(force=True, reason="model_observe")
            return False
        # review 队列：逐条审查，带超时
        rev = self.queues.review.push("check", cmd, epoch=ep,
                                      key=f"chk:{ep}:{rep.commands}")
        if rev is None:
            rep.denied += 1
            return False
        if self.probe is not None:
            pa = self.probe.assess(cmd.to_line(), {"epoch": ep})
            self.stats["probe_checks"] += 1
            if pa.get("decision") == "block":
                self.stats["probe_blocks"] += 1
                self.bus.emit("audit", "probe_block",
                              {"cmd": cmd.to_line(), "score": pa.get("score")})
                self.queues.review.finish(rev, {"probe": pa}, ok=False)
                rep.denied += 1
                rep.trace.append({"cmd": cmd.to_line(), "decision": "probe_block",
                                  "score": pa.get("score")})
                return False
        d = self.gate.check(cmd, ep, self.executor.mode)
        self.queues.review.finish(rev, d, ok=d.allowed)
        if not d.allowed:
            rep.denied += 1
            rep.trace.append({"cmd": cmd.to_line(), "decision": "deny", "reason": d.reason})
            return False
        # 敏感动作：状态机 + 可被打断的暂停
        if d.needs_confirm:
            # gate.check 已完成用户确认判定；这里只维护状态机与可打断的暂停窗口
            self.preempt.begin_confirm()
            if d.pause_seconds and not self.controller.wait(d.pause_seconds):
                self.preempt.end_confirm(False)
                rep.reason = "interrupted_during_confirm"
                return True
            self.preempt.end_confirm(True)
        # action 队列：幂等 + 竞态 + 超时
        act = self.queues.action.push("execute", cmd, epoch=ep,
                                      key=f"act:{ep}:{rep.commands}")
        if act is None:
            rep.denied += 1
            return False
        if not self.preempt.valid(ep):
            self.queues.action.cancel(key=act.key, reason="epoch_invalid")
            rep.cancelled += 1
            return False
        ev = self.bus.emit("action", "execute", {"cmd": cmd.to_line(), "epoch": ep})
        r = self.executor.execute(cmd, ep, self.controller)
        self.queues.action.finish(act, r, ok=r.ok)
        if r.ok and not r.skipped:
            self.gate.note_executed()
            rep.executed += 1
            if first:
                rep.first_action_ms = (time.monotonic() - t0) * 1000
        rep.trace.append({"cmd": cmd.to_line(), "ok": r.ok, "skipped": r.skipped,
                          "mode": r.mode, "seq": ev.seq})
        # 新画面回灌，验证上一步（事件驱动动作不再触发新一轮观察，防递归）
        if verify:
            obs = self.observe(reason="post_action_verify")
            for hook in self.effect_hooks:
                try: hook(cmd, obs)
                except Exception as ex: diag.record("runtime.effect_hook", ex)
            if any(getattr(getattr(h, "__self__", None), "should_reobserve", False)
                   for h in self.effect_hooks):
                self._emit_reobserve(ep)
        return False

    def _emit_reobserve(self, ep: int) -> None:
        """strict 效果校验下，连续无效动作后请求一次真实重新观察。"""
        from .protocol import Command
        if len(self.pending_events) < EVENT_ACTION_LIMIT:
            self.pending_events.append(Command("observe", {}))
            self.bus.emit("audit", "effect_reobserve_requested", {"epoch": ep})

    def override(self, text: str) -> dict:
        """流式中途插话改需求：若在生成中，注入打断由 _run_stream 接管。"""
        if self._parallel_active and self.parallel is not None:
            self.queues.input.push("override", {"text": text},
                                   epoch=self.controller.epoch())
            return self.parallel.preempt(text)
        if self._active_gen is not None:
            self._injected.append(text)
            self.bus.emit("input", "override_queued", {"text": text})
            return {"queued": True, "text": text,
                    "note": "生成流将在 chunk 边界作废并切换到新计划"}
        self.queues.input.push("override", {"text": text}, epoch=self.controller.epoch())
        return self.preempt.preempt(text)

    def interrupt(self, reason: str = "user") -> dict:
        self.preempt.stop()
        return {"stopped": True, "epoch": self.controller.epoch(),
                "cancelled": self.queues.snapshot()}

    def _finalize(self, rep: RuntimeReport, t0: float) -> None:
        rep.total_ms = (time.monotonic()-t0)*1000
        rep.visual_events = len(self.bus.by_topic("visual"))
        rep.tokens_estimated = self.differ.stats["tokens_estimated"]
        self.reports.append(rep)
        self.bus.emit("audit", "run_complete", {"path": rep.path, "reason": rep.reason,
                                                 "commands": rep.commands,
                                                 "executed": rep.executed,
                                                 "denied": rep.denied,
                                                 "total_ms": rep.total_ms})

    def snapshot(self) -> dict:
        return {"preempt": self.preempt.snapshot(), "queues": self.queues.snapshot(),
                "bus": self.bus.snapshot(), "differ": self.differ.stats,
                "gate": {"audit": len(self.gate.audit)}, "reports": len(self.reports),
                "continuous_vision": {**self.stats,
                                      "ring": len(self.ring),
                                      "transients": len(self.popup.transients())},
                "injected": len(self._injected)}
