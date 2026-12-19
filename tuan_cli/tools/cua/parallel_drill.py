# -*- coding: utf-8 -*-
"""并行重叠演练：证明四条流真的不等彼此，且急停仍作废在途动作。"""
from __future__ import annotations
from dataclasses import dataclass, field
from . import diag
from .backends import build_agent
from .parallel_scheduler import ParallelScheduler
from .planner_providers import ScriptedPlanner

@dataclass
class ParallelDrillReport:
    all_ok: bool = False
    checks: dict = field(default_factory=dict)
    normal: dict = field(default_factory=dict)
    interrupted: dict = field(default_factory=dict)
    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": self.checks,
                "normal": self.normal, "interrupted": self.interrupted}

class ParallelDrill:
    def run(self) -> ParallelDrillReport:
        out = ParallelDrillReport()
        try:
            a, caps = build_agent()
            # 慢规划器：每个 chunk 50ms，共 6 chunk ≈ 300ms
            chunks = ["click 10 10\n", "observe\n", "click 20 20\n",
                      "observe\n", "click 30 30\n", "done\n"]
            planner = ScriptedPlanner(chunks, delay_per_chunk=0.05, lazy=True)
            sched = ParallelScheduler(a, capture_interval=0.004)
            n = sched.run(planner.stream("", None))
            out.normal = n.to_dict()
            # 第二次：规划中途急停，验证 epoch 守卫真实取消在途动作
            a2, caps2 = build_agent()
            p2 = ScriptedPlanner(["click 1 1\n", "observe\n", "click 2 2\n",
                                  "observe\n", "click 3 3\n", "done\n"],
                                 delay_per_chunk=0.06, lazy=True)
            s2 = ParallelScheduler(a2, capture_interval=0.004)
            i = s2.run(p2.stream("", None), interrupt_at=0.12)
            out.interrupted = i.to_dict()
            ni, ii = n.to_dict(), i.to_dict()
            out.checks = {
                "normal_all_ok": ni["all_ok"],
                "four_streams": ni["stats"]["threads"] == 4,
                "capture_during_planning": ni["timeline"]["capture_during_plan"] >= 2,
                "action_before_plan_end": ni["timeline"]["first_action_ms"] < ni["timeline"]["plan_end_ms"],
                # dry-run 下 Executor 真实执行但按设计 skipped；
                # 校验的是"命令确实被派发到真实执行器"，不是假装注入了物理事件
                "dispatched_to_real_executor":
                    sum(1 for e in ni["events"] if e["kind"] == "execute") >= 3,
                "interrupt_stopped_controller": a2.controller.state.stopped,
                "inflight_cancelled": ii["timeline"]["cancelled"] >= 1
                    or any(e["kind"] == "cancel" for e in ii["events"]),
                "no_pixel_payload": not caps["decision_model_receives_image"],
            }
            out.all_ok = all(out.checks.values())
            return out
        except Exception as ex:
            diag.record("parallel_drill", ex)
            out.checks = {"exception": type(ex).__name__}
            return out
