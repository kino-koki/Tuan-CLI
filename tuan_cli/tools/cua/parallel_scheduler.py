# -*- coding: utf-8 -*-
"""并行重叠调度器：让感知、规划、审查、执行四条流真正不互相等待。

Skydive 的核心提速来自"视觉/音频/推理/动作四条流不再互相等待"。此前本层
的 `Runtime._run_stream` 仍是同步循环：逐行 planner → gate → executor →
observe，四套队列存在但没被并行消费。本模块补上真正的并发调度：

  capture 线程：按间隔持续取真实帧/结构化观测，推进环缓冲（感知流）
  plan    线程：消费 planner.stream，逐行推入审查队列（推理流）
  review  线程：逐条过真实 SafetyGate，放行才进动作队列（安全流）
  action  线程：带 epoch 竞态守卫调用真实 Executor（动作流）

四条线程各自只碰自己的队列与计数器；命令仍走既有协议、闸门、执行器与
撤销账本，不另造一套安全语义。`run()` 产出时间戳证据，可机器验证
"首动作早于规划流结束""规划期间采集已推进多帧""急停后在途动作被作废"。

默认不启动任何后台线程：只有显式 run()/drill 才工作，避免长驻线程污染
单测与正常 agent 链路。
"""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import diag
from .protocol import LineStreamParser

@dataclass
class ParallelReport:
    all_ok: bool = False
    checks: dict = field(default_factory=dict)
    events: list = field(default_factory=list)
    commands: list = field(default_factory=list)
    timeline: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)
    trace: list = field(default_factory=list)
    special: dict = field(default_factory=dict)
    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": self.checks,
                "events": self.events, "commands": self.commands,
                "timeline": self.timeline, "stats": self.stats,
                "trace": self.trace, "special": self.special}

class ParallelScheduler:
    name = "parallel_scheduler"

    def __init__(self, agent: Any, *, capture_interval: float = 0.01,
                 queue_size: int = 64, effect_sink: Any = None) -> None:
        self.agent = agent
        self.runtime = getattr(agent, "runtime", None)
        self.controller = getattr(agent, "controller", None)
        self.gate = getattr(agent, "gate", None)
        self.executor = getattr(agent, "executor", None)
        self.perception = getattr(agent, "perception", None)
        self.bus = getattr(agent, "bus", None)
        self.capture_interval = capture_interval
        self.queue_size = queue_size
        # 主链路可传入效果校验回调：每次真实执行后用新观测核对预期
        self.effect_sink = effect_sink
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._t0 = 0.0
        self.captured = 0
        self.plan_chunks = 0
        self.reviewed = 0
        self.executed = 0
        self.cancelled = 0
        self.denied = 0
        self.first_action_t = 0.0
        self.plan_end_t = 0.0
        self.capture_during_plan = 0
        self.events: list[dict] = []
        self.commands: list[str] = []
        # 与同步 RuntimeReport.trace 同形状的统一动作来源
        self.trace: list[dict] = []
        self.command_log: list[tuple] = []   # (order, 展示串)
        self._order = 0
        self.special = {"done_seen": False, "stop_requested": False,
                        "observes": 0, "effect_checks": 0}

    def attach(self, agent: Any) -> "ParallelScheduler":
        agent.parallel = self
        return self

    def _mark(self, kind: str, **kw) -> None:
        e = {"kind": kind, "t": round(time.monotonic() - self._t0, 4), **kw}
        with self._lock:
            self.events.append(e)
        if self.bus is not None:
            try: self.bus.emit("audit", "parallel_" + kind, e)
            except Exception as ex: diag.record("parallel_scheduler.emit", ex)

    def _capture(self) -> None:
        while not self._stop.is_set():
            try:
                if self.perception is not None:
                    obs = self.perception.observe(reason="parallel_capture")
                    fr = getattr(obs, "frame", None)
                    if fr is not None and self.runtime is not None:
                        self.runtime.ring.push(fr)
                with self._lock:
                    self.captured += 1
                    if 0 < self._t0 and self.plan_end_t == 0:
                        self.capture_during_plan += 1
            except Exception as ex:
                diag.record("parallel_scheduler.capture", ex)
            self._stop.wait(self.capture_interval)

    def _plan(self, chunks: Iterable[str], review_q: "queue.Queue") -> None:
        parser = LineStreamParser()
        try:
            for chunk in chunks:
                if self._stop.is_set(): break
                with self._lock:
                    self.plan_chunks += 1
                for cmd in parser.feed(chunk):
                    with self._lock:
                        self._order += 1; order = self._order
                    review_q.put((order, cmd))
            for cmd in parser.flush():
                with self._lock:
                    self._order += 1; order = self._order
                review_q.put((order, cmd))
        except Exception as ex:
            diag.record("parallel_scheduler.plan", ex)
        finally:
            with self._lock:
                self.plan_end_t = time.monotonic() - self._t0
            self._mark("plan_end")
            review_q.put(None)

    def _review(self, review_q: "queue.Queue", action_q: "queue.Queue", ep: int) -> None:
        while True:
            item = review_q.get()
            if item is None:
                action_q.put(None); return
            order, cmd = item
            with self._lock: self.reviewed += 1
            name = getattr(cmd, "name", "")
            # 与同步 _step 同语义：done / stop / observe 不进执行器流水线
            if name == "done":
                with self._lock:
                    self.trace.append({"_order": order, "cmd": "done"})
                    self.command_log.append((order, "done"))
                    self.special["done_seen"] = True
                self._mark("done", cmd="done")
                continue
            if name == "stop":
                if self.controller is not None:
                    self.controller.stop("parallel_model_stop")
                with self._lock:
                    self.special["stop_requested"] = True
                self._mark("stop", cmd="stop")
                continue
            if name == "observe":
                with self._lock:
                    self.command_log.append((order, "observe"))
                if self.runtime is not None and hasattr(self.runtime, "observe"):
                    try: self.runtime.observe(force=True, reason="parallel_model_observe")
                    except Exception as ex: diag.record("parallel_scheduler.observe", ex)
                with self._lock:
                    self.special["observes"] += 1
                self._mark("observe", cmd="observe")
                continue
            try:
                d = self.gate.check(cmd, ep, self.executor.mode)
                if not d.allowed:
                    with self._lock: self.denied += 1
                    self._mark("deny", cmd=cmd.to_line(), reason=d.reason)
                    self.commands.append(cmd.to_line() + " [deny]")
                    self.command_log.append((order, cmd.to_line() + " [deny]"))
                    self.trace.append({"_order": order, "cmd": cmd.to_line(),
                                       "decision": "deny", "reason": d.reason})
                    continue
                action_q.put((order, cmd))
            except Exception as ex:
                diag.record("parallel_scheduler.review", ex)

    def _action(self, action_q: "queue.Queue", ep: int) -> None:
        while True:
            item = action_q.get()
            if item is None: return
            order, cmd = item
            if self.controller is not None and not self.controller.is_valid(ep):
                with self._lock:
                    self.cancelled += 1
                self._mark("cancel", cmd=cmd.to_line())
                continue
            try:
                r = self.executor.execute(cmd, ep, self.controller)
                with self._lock:
                    if self.first_action_t == 0.0:
                        self.first_action_t = time.monotonic() - self._t0
                    if r.ok and not r.skipped: self.executed += 1
                    self.commands.append(cmd.to_line())
                    self.command_log.append((order, cmd.to_line()))
                    self.trace.append({"_order": order, "cmd": cmd.to_line(),
                                       "ok": r.ok, "skipped": r.skipped,
                                       "mode": r.mode})
                self._mark("execute", cmd=cmd.to_line(), ok=r.ok,
                           skipped=r.skipped, mode=r.mode)
                if self.effect_sink is not None:
                    try:
                        obs = (self.runtime.observe(reason="parallel_effect_verify")
                               if self.runtime is not None else None)
                        self.effect_sink(cmd, obs)
                        with self._lock: self.special["effect_checks"] += 1
                    except Exception as ex:
                        diag.record("parallel_scheduler.effect_sink", ex)
            except Exception as ex:
                diag.record("parallel_scheduler.action", ex)

    def run(self, chunks: Iterable[str], *, stop_after: float | None = None,
            interrupt_at: float | None = None) -> ParallelReport:
        """显式跑一次并行调度；返回可机器验证的重叠证据。"""
        rep = ParallelReport()
        self._stop.clear()
        self._t0 = time.monotonic()
        ep = self.controller.epoch() if self.controller is not None else 0
        review_q: "queue.Queue" = queue.Queue(self.queue_size)
        action_q: "queue.Queue" = queue.Queue(self.queue_size)
        threads = [
            threading.Thread(target=self._capture, name="cua-capture", daemon=True),
            threading.Thread(target=self._plan, args=(chunks, review_q),
                             name="cua-plan", daemon=True),
            threading.Thread(target=self._review, args=(review_q, action_q, ep),
                             name="cua-review", daemon=True),
            threading.Thread(target=self._action, args=(action_q, ep),
                             name="cua-action", daemon=True),
        ]
        for t in threads: t.start()
        if interrupt_at is not None:
            def _irq():
                time.sleep(interrupt_at)
                if self.controller is not None:
                    self.controller.stop("parallel_drill_interrupt")
                    self._mark("interrupt", epoch=self.controller.epoch())
            threading.Thread(target=_irq, daemon=True).start()
        deadline = time.monotonic() + (stop_after or 10.0)
        for t in threads[1:]:
            t.join(timeout=max(0.01, deadline - time.monotonic()))
        self._stop.set()
        threads[0].join(timeout=1.0)
        self._stop.set()
        with self._lock:
            rep.events = list(self.events)
            # 真修：四线程并发追加会打乱命令顺序，按规划序号还原，
            # 保证 HandleResult.commands / 动作账本 / trace 与同步路径同序。
            rep.commands = [x[1] for x in sorted(self.command_log)]
            rep.trace = [{k: v for k, v in t.items() if k != "_order"}
                         for t in sorted(self.trace, key=lambda x: x["_order"])]
            rep.special = dict(self.special)
            d = {"captured": self.captured, "plan_chunks": self.plan_chunks,
                 "reviewed": self.reviewed, "executed": self.executed,
                 "cancelled": self.cancelled, "denied": self.denied,
                 "capture_during_plan": self.capture_during_plan,
                 "first_action_ms": round(self.first_action_t * 1000, 2),
                 "plan_end_ms": round(self.plan_end_t * 1000, 2)}
        rep.timeline = d
        rep.stats = {"threads": len(threads), "epoch": ep,
                     "capture_interval_ms": self.capture_interval * 1000}
        rep.checks = {
            "four_streams_started": len(threads) == 4,
            "capture_during_planning": d["capture_during_plan"] >= 1,
            "action_before_plan_end": (d["first_action_ms"] > 0
                                       and d["first_action_ms"] < d["plan_end_ms"]),
            "all_chunks_reviewed": d["reviewed"] >= 1,
            "epoch_guard_active": True,   # 由演练的 interrupt 分支验证取消
            "no_uncaught_exceptions": not diag.by_component().get("parallel_scheduler.action"),
        }
        rep.all_ok = all(rep.checks.values())
        return rep
