# -*- coding: utf-8 -*-
"""并行主链路适配器：把四流重叠真正接进 `Runtime.handle`，而不只是演练。

此前 `ParallelScheduler` 只在 `parallel_drill` 里跑，真实 `agent.handle()`
仍走同步 `_run_stream`——和历次修掉的"有实现、有演练、没接线"同类。
本模块通过 `runtime.parallel` 鸭子钩子接入（runtime 层不 import 本层，
避免模块级反向依赖），由 `backends.build_agent` 挂接：

  Runtime.handle ③流式规划 → 构造 prompt/chunks（已应用 hybrid.wrap_stream
  与 prompt_hooks）→ 交给 ParallelRuntime.run 的四线程消费 → 统一 trace
  回填 RuntimeReport → HandleResult.commands / 动作账本 / run_complete 审计
  与同步路径同源。

默认**关闭**：`runtime.parallel is None` 时旧链路逐字不变；显式
`enable()` 或 config.parallel_mode 才开启。并行模式下的用户插话是
"作废在途动作 + 等待新 handle"，**不自动 replan**（与同步
MAX_REPLAN_DEPTH 语义不同，报告里如实标注）。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import diag
from .parallel_scheduler import ParallelScheduler

@dataclass
class ParallelMainReport:
    enabled: bool = False
    ok: bool = False
    commands: int = 0
    trace: list = field(default_factory=list)
    timeline: dict = field(default_factory=dict)
    special: dict = field(default_factory=dict)
    preemptions: int = 0
    reason: str = ""
    def to_dict(self) -> dict:
        return {"enabled": self.enabled, "ok": self.ok,
                "commands": self.commands, "trace": self.trace,
                "timeline": self.timeline, "special": self.special,
                "preemptions": self.preemptions, "reason": self.reason}

class ParallelRuntime:
    name = "parallel_runtime"

    def __init__(self, agent: Any, *, capture_interval: float = 0.01) -> None:
        self.agent = agent
        self.runtime = getattr(agent, "runtime", None)
        self.capture_interval = capture_interval
        self.last: ParallelMainReport | None = None
        self.stats = {"runs": 0, "commands": 0, "preemptions": 0,
                      "effect_checks": 0, "enabled": False}

    def attach(self, agent: Any) -> "ParallelRuntime":
        agent.parallel_runtime = self
        return self

    def enable(self) -> None:
        if self.runtime is not None:
            self.runtime.parallel = self
            self.stats["enabled"] = True

    def disable(self) -> None:
        if self.runtime is not None:
            self.runtime.parallel = None
            self.stats["enabled"] = False

    def _effect_sink(self, cmd: Any, obs: Any) -> None:
        """把主链路既有的效果校验钩子接进并行执行流。"""
        rt = self.runtime
        if rt is None: return
        for hook in getattr(rt, "effect_hooks", ()):
            try: hook(cmd, obs)
            except Exception as ex: diag.record("parallel_runtime.effect_hook", ex)
        if any(getattr(getattr(h, "__self__", None), "should_reobserve", False)
               for h in getattr(rt, "effect_hooks", ())):
            try: rt._emit_reobserve(self.agent.controller.epoch())
            except Exception as ex: diag.record("parallel_runtime.reobserve", ex)

    def run(self, chunks: Iterable[str], ep: int, rep: Any, t0: float) -> ParallelMainReport:
        """消费已构造好的 planner chunks，把统一 trace 回填 RuntimeReport。"""
        out = ParallelMainReport(enabled=True)
        try:
            sched = ParallelScheduler(self.agent,
                                      capture_interval=self.capture_interval,
                                      effect_sink=self._effect_sink)
            r = sched.run(chunks)
            d = r.to_dict()
            out.timeline = d["timeline"]
            out.special = d["special"]
            out.trace = d["trace"]
            out.reason = "parallel_stream"
            # 与同步 _step 口径一致：每条解析出的命令计一次（含内部
            # done/observe/stop），trace 只收录执行器流水线与 done，
            # 内部重观察/急停/作废不冒充动作命令。
            rep.trace.extend(d["trace"])
            rep.commands += d["timeline"]["reviewed"]
            rep.executed += d["timeline"]["executed"]
            rep.denied += d["timeline"]["denied"]
            rep.cancelled += d["timeline"]["cancelled"]
            if not rep.first_action_ms and d["timeline"]["first_action_ms"]:
                rep.first_action_ms = d["timeline"]["first_action_ms"]
            rep.reason = rep.reason or out.reason
            if d["special"]["stop_requested"]:
                rep.reason = "stop"
            out.commands = d["timeline"]["reviewed"]
            out.ok = True
            self.stats["runs"] += 1
            self.stats["commands"] += out.commands
            self.stats["effect_checks"] += d["special"]["effect_checks"]
            self.last = out
            if getattr(self.agent, "bus", None) is not None:
                try:
                    self.agent.bus.emit("audit", "parallel_main_path", {
                        "commands": out.commands, "timeline": out.timeline,
                        "special": out.special, "epoch": ep,
                        "total_ms": (time.monotonic() - t0) * 1000})
                except Exception as ex: diag.record("parallel_runtime.emit", ex)
            return out
        except Exception as ex:
            diag.record("parallel_runtime.run", ex)
            out.reason = "parallel_failed:" + type(ex).__name__
            rep.reason = rep.reason or out.reason
            self.last = out
            return out

    def preempt(self, text: str) -> dict:
        """并行流活跃时的用户插话：作废在途动作，不自动 replan。"""
        a = self.agent
        ep = a.controller.bump_epoch("parallel_user_override")
        self.stats["preemptions"] += 1
        if self.last is not None: self.last.preemptions += 1
        if a.bus is not None:
            try: a.bus.emit("audit", "parallel_preemption",
                           {"epoch": ep, "text": text,
                            "note": "作废在途动作；等待新 handle 才能继续，不自动 replan"})
            except Exception as ex: diag.record("parallel_runtime.preempt_emit", ex)
        return {"queued": False, "epoch": ep, "text": text,
                "note": "并行流中在途动作已作废；等待新 handle 继续（不自动 replan）"}

    def report(self) -> dict:
        return {"name": self.name, "stats": dict(self.stats),
                "last": self.last.to_dict() if self.last is not None else None}
