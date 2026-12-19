# -*- coding: utf-8 -*-
"""动作账本演练：多路径命令完整性 + 交叉校验有效性（含负例）。

一键复现 v22/v23 的核心保证：
  * shortcut / planner / 编号纯文本 / 视觉桥接 / blocked 五类路径的命令都进账本；
  * 账本与 RuntimeReport.trace 逐项一致，零脱节；
  * **负例**：人为篡改 HandleResult.commands 后，账本必须检出一致性违规，
    证明交叉校验不是恒真断言；
  * 风险判定与运行时安全闸门同源，注入/确认/不可逆计数可查。
无 DISPLAY、无外网依赖。
"""
from __future__ import annotations

import io
import json
from dataclasses import dataclass, field

from . import adaptive, adaptive_smoke as asm
from . import action_ledger as al
from . import diag
from .planner_providers import ScriptedPlanner
from .vision_fallback import CallableBackend
from .perception import Frame

def _items():
    return [{"name": "保存", "box": {"x": 100, "y": 30, "w": 40, "h": 20}},
            {"name": "TreeTarget", "center": [550, 320]}]

@dataclass
class LedgerDrillReport:
    all_ok: bool = False
    checks: dict = field(default_factory=dict)
    report: dict = field(default_factory=dict)
    negative: dict = field(default_factory=dict)
    paths_seen: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": self.checks,
                "paths_seen": self.paths_seen, "report": self.report,
                "negative": self.negative}

class ActionLedgerDrill:
    def run(self) -> LedgerDrillReport:
        out = LedgerDrillReport()
        cfg = asm._Cfg(""); cfg.vision_model = "probe-vision"
        try:
            # 同一个 agent：text_only 编号路线 + vision 路线各跑一段
            a, caps, d = adaptive.build_adaptive(
                cfg, mode="text_only", ax_provider=lambda: _items(),
                vision_backend=CallableBackend(lambda f, h: (123, 45, 0.9), "mock"))
            a.handle("向下滚动")                              # shortcut
            a.planner = ScriptedPlanner(["#2\n", "done\n"])
            a.handle("按编号操作")                            # 编号纯文本
            a.handle("canvas 上有个动效")                     # blocked
            adaptive.apply(a, caps, adaptive.decide(cfg, requested="vision"))
            import numpy as np
            from PIL import Image
            for i in range(3):
                b = io.BytesIO()
                Image.fromarray(np.full((240, 320, 3), 20+i*8,
                                       dtype=np.uint8)).save(b, format="PNG")
                a.runtime.ring.push(Frame(b.getvalue(), 320, 240, ts=i*0.1))
            a.handle("随便")                                   # planner（编号脚本已耗尽）
            a.planner = ScriptedPlanner(['type "密码 secret"\n', 'done\n'])
            a.handle("输入内容")                               # 安全闸门拒绝的高风险动作
            a.handle("点一下静音按钮")                        # vision 桥接
            led = al.ActionLedger(a)
            rep = led.collect().to_dict()
            out.report = rep
            out.paths_seen = sorted(rep["by_path"])
            entries = rep["entries"]
            lines = [e["line"] for e in entries]
            out.checks = {
                "scope_is_post_hoc": rep["scope"] == al.SCOPE,
                "multiple_paths": len(rep["by_path"]) >= 3,
                "shortcut_action_present": "scroll -3" in lines,
                "numbered_action_present": "click 550 320" in lines,
                "vision_action_present": "click 123 45" in lines,
                "blocked_has_no_entries": not any(e["path"] == "blocked" for e in entries),
                "zero_consistency_violations": rep["consistency_violations"] == [],
                "all_entries_consistent": all(e["consistent"] for e in entries),
                "risk_distribution_nonempty": bool(rep["by_risk"]),
                "high_risk_classified": any(
                    e["risk"] in ("high", "critical") for e in entries),
                "confirmations_counted": rep["confirmations"] >= 1,
                "actions_match_entries": rep["actions"] == len(entries),
                "json_serializable": bool(json.dumps(rep)),
                "policy_shared_with_gate": led.policy is a.gate.policy,
            }
            # 负例：篡改一个 HandleResult.commands，交叉校验必须报警
            negative: dict = {}
            for hr in a.history:
                if getattr(hr, "commands", None) and hr.path != "blocked":
                    saved = list(hr.commands)
                    hr.commands = []
                    bad = al.ActionLedger(a).collect().to_dict()
                    hr.commands = saved
                    negative = {"injected": True,
                                    "violations_found": len(bad["consistency_violations"]),
                                    "detected": bool(bad["consistency_violations"]),
                                    "restored": al.ActionLedger(a).collect().to_dict()[
                                        "consistency_violations"] == []}
                    break
            out.negative = negative
            out.checks["negative_case_detected"] = bool(
                out.negative.get("detected") and out.negative.get("restored"))
            out.all_ok = all(out.checks.values())
            return out
        except Exception as ex:
            diag.record("action_ledger_drill", ex)
            out.checks = {"exception": type(ex).__name__}
            return out
