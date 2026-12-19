# -*- coding: utf-8 -*-
"""并行主链路演练：证明 `agent.handle()` 真的走四流，且与同步路径等价。

此前并行只在 parallel_drill 中跑，主链路仍同步——本演练直接调
`agent.handle()` 并逐项核验：

  1. 启用/关闭可切换，关闭后逐字回到同步链路；
  2. 慢规划器下首动作早于规划流结束、生成中采集持续推进；
  3. HandleResult.commands 与同步路径**逐项同序等价**；
  4. 动作账本交叉校验零违规、run_complete 与 parallel_main_path 审计齐备；
  5. 效果钩子在并行执行流中真实被调用；
  6. 生成中插话作废在途动作、epoch 递进、不自动 replan；
  7. 零图像出口。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from . import diag
from .action_ledger import ActionLedger
from .backends import build_agent
from .planner_providers import ScriptedPlanner

CHUNKS = ["click 10 10\n", "observe\n", "click 20 20\n",
          "observe\n", "click 30 30\n", "done\n"]

@dataclass
class ParallelRuntimeDrillReport:
    all_ok: bool = False
    checks: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": self.checks,
                "evidence": self.evidence}

def _slow(agent: Any, delay: float = 0.05):
    agent.planner = ScriptedPlanner(CHUNKS, delay_per_chunk=delay, lazy=True)

def _audit_kinds(agent: Any) -> list[str]:
    return [e.kind for e in agent.bus.by_topic("audit")]

class ParallelRuntimeDrill:
    def run(self) -> ParallelRuntimeDrillReport:
        out = ParallelRuntimeDrillReport()
        try:
            # ① 同步对照组
            sync, caps_s = build_agent()
            _slow(sync)
            hs = sync.handle("随便做点什么")
            sync_cmds = [c.to_line() for c in hs.commands]
            sync_trace = [str(t.get("cmd", "")) for t in hs.report.trace]

            # ② 并行主链路：直接走 agent.handle
            par, caps_p = build_agent()
            par.parallel_runtime.enable()
            _slow(par)
            t0 = time.monotonic()
            hp = par.handle("随便做点什么")
            par_ms = (time.monotonic() - t0) * 1000
            pr = par.parallel_runtime.report()
            last = pr["last"] or {}
            tl = last.get("timeline", {})
            par_cmds = [c.to_line() for c in hp.commands]
            par_trace = [str(t.get("cmd", "")) for t in hp.report.trace]
            kinds = _audit_kinds(par)
            ledger = ActionLedger(par).collect().to_dict()

            # ③ 可关闭：关闭后回到同步链路且命令仍等价
            par.parallel_runtime.disable()
            _slow(par)
            hback = par.handle("再做一次")
            back_cmds = [c.to_line() for c in hback.commands]

            # ④ 生成中插话：作废在途动作、epoch 递进、不自动 replan
            irq, caps_i = build_agent()
            irq.parallel_runtime.enable()
            _slow(irq, delay=0.06)
            ep0 = irq.controller.epoch()
            def _timer():
                time.sleep(0.12)
                irq.override("改成别的")
            th = threading.Thread(target=_timer, daemon=True); th.start()
            hi = irq.handle("慢慢做")
            th.join(timeout=1.0)
            ilast = irq.parallel_runtime.report()["last"] or {}
            ikinds = _audit_kinds(irq)

            ev = {
                "enabled": bool(par.parallel_runtime.stats["enabled"] is False),  # 已被 disable
                "caps_parallel_main_path": caps_p["parallel_main_path"],
                "caps_enabled_at_build": caps_p.get("parallel_main_path_enabled"),
                "sync_commands": sync_cmds, "parallel_commands": par_cmds,
                "sync_trace": sync_trace, "parallel_trace": par_trace,
                "sync_commands_count": hs.report.commands,
                "parallel_commands_count": hp.report.commands,
                "timeline": tl, "special": last.get("special", {}),
                "handle_ms": round(par_ms, 2),
                "audit_has_run_complete": "run_complete" in kinds,
                "audit_has_parallel_main": "parallel_main_path" in kinds,
                "ledger_violations": ledger["consistency_violations"],
                "ledger_actions": ledger["actions"],
                "effect_checks": last.get("special", {}).get("effect_checks"),
                "effect_hook_calls": par.effect.stats["checks"],
                "back_commands": back_cmds,
                "irq_epoch_before": ep0, "irq_epoch_after": irq.controller.epoch(),
                "irq_cancelled": ilast.get("timeline", {}).get("cancelled"),
                "irq_preemptions": irq.parallel_runtime.stats["preemptions"],
                "irq_audit_parallel_preemption": "parallel_preemption" in ikinds,
                "irq_stopped": irq.controller.state.stopped,
                "image_exits_clean": not caps_p["decision_model_receives_image"],
            }
            out.evidence = ev
            out.checks = {
                "toggleable_main_path": (par.runtime.parallel is None
                                        and back_cmds == sync_cmds),
                "sync_parallel_equivalence": (sync_cmds == par_cmds
                                              and sync_trace == par_trace
                                              and hs.report.commands == hp.report.commands),
                "overlap_in_main_path": (tl.get("first_action_ms", 9999)
                                        < tl.get("plan_end_ms", 0)
                                        and tl.get("capture_during_plan", 0) >= 2),
                "audit_complete": ev["audit_has_run_complete"] and ev["audit_has_parallel_main"],
                "action_ledger_consistent": (ledger["consistency_violations"] == []
                                             and ev["ledger_actions"] >= 1),
                "effect_hooks_wired_in_parallel": (ev["effect_checks"] >= 1
                                                  and ev["effect_hook_calls"] >= 1),
                "preemption_cancels_inflight": (ev["irq_epoch_after"] > ev["irq_epoch_before"]
                                               and (ev["irq_cancelled"] or 0) >= 1
                                               and ev["irq_audit_parallel_preemption"]
                                               and not ev["irq_stopped"]),
                "preemptions_counted": ev["irq_preemptions"] >= 1,
                "no_pixel_egress": ev["image_exits_clean"],
                "caps_honest": (ev["caps_parallel_main_path"] is True
                               and ev["caps_enabled_at_build"] is False),
            }
            out.all_ok = all(out.checks.values())
            return out
        except Exception as ex:
            diag.record("parallel_runtime_drill", ex)
            out.checks = {"exception": type(ex).__name__}
            return out
