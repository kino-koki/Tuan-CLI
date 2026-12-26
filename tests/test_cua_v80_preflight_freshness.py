# -*- coding: utf-8 -*-
"""v80 回归: 能力预检、观测新鲜度、安全姿态联动。

锁死的真实缺口:
1. 没有开工前可行性对账 —— 契约写了 ocr_contains 却没 OCR 后端,
   跑再多动作都永不可能证实条件, 事后归因才发现白点。
2. 帧差门控下连续复用旧观测, 旧屏文字可反复"证实"条件;
   时间维度没人管 (drift 管界面来源, fusion 管单轮印证)。
3. CUA 证据质量恶化不进安全姿态预算 —— 制动器不知道传感器在烂。
"""
from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core import posture_budget as rp
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.tool_executor import ToolExecutor
from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.capability_preflight import CapabilityPreflight, probe_available
from tuan_cli.tools.cua.observation_freshness import ObservationFreshness
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.task_contract import Criterion


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _wire(a, texts, frame=b"F1"):
    a.perception.capture = lambda: Frame(frame, 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


class T01_Preflight(unittest.TestCase):
    def test_missing_backend_is_impossible(self):
        a = _agent()
        a.perception.capture = None
        a.perception.ax_provider = None
        a.perception.ocr_provider = None
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        pf = a.preflight("导出报表")
        self.assertEqual(pf["status"], "impossible")
        self.assertIn("ocr", pf["missing"])
        self.assertTrue(pf["abort_recommended"])
        self.assertIn("OCR 后端", pf["advice"])
        self.assertIn("必要条件", pf["note"])

    def test_impossible_produces_zero_actions(self):
        a = _agent()
        a.perception.capture = None
        a.perception.ax_provider = None
        a.perception.ocr_provider = None
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        r = a.handle("导出报表", preflight=True)
        self.assertEqual(r.path, "blocked")
        self.assertEqual(r.commands, [])
        self.assertEqual(len(r.report.trace), 0)
        self.assertEqual(r.report.reason, "preflight_impossible")
        self.assertNotEqual(r.outcome.status, "achieved")
        self.assertIn("接入缺失后端", r.outcome.next_best.action)
        self.assertTrue(any(x["kind"] == "preflight"
                            for x in a.experience.timeline.chain))

    def test_ready_does_not_block(self):
        a = _agent()
        _wire(a, ("就绪",))
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        pf = a.preflight("导出报表")
        self.assertEqual(pf["status"], "ready")
        self.assertEqual(pf["missing"], [])
        self.assertGreaterEqual(set(pf["available"]), {"frame", "ocr"})
        r = a.handle("导出报表", preflight=True)
        self.assertNotEqual(r.report.reason, "preflight_impossible")

    def test_probe_reads_real_backends_and_digest_stable(self):
        a = _agent()
        a.perception.capture = None
        a.perception.ocr_provider = None
        self.assertNotIn("ocr", probe_available(a))
        b = _agent()
        _wire(b, ("就绪",))
        self.assertIn("ocr", probe_available(b))
        self.assertEqual(a.preflight("x")["digest"], a.preflight("x")["digest"])
        weird = types.SimpleNamespace(key="unknown_kind:x",
                                      kind="unknown_kind", value="x")
        self.assertEqual(CapabilityPreflight().check(a, [weird]).status,
                         "degraded")
        self.assertIn("preflight", a.status()["experience"])


class T02_Freshness(unittest.TestCase):
    def test_age_gated_and_all_gated_stale(self):
        s = {"ax_names": [], "ocr_texts": ["就绪"], "ax_count": 0,
             "ocr_count": 1, "frame_hash": "aa"}
        f = ObservationFreshness(max_age_s=1.0, max_gated=2,
                                clock=lambda: 0.0)
        f._clock = iter([0.0, 0.1, 5.0]).__next__
        self.assertEqual(f.assess(s).state, "fresh")
        f.assess(s, gated=True)
        v = f.assess(s, gated=True)
        self.assertEqual(v.state, "stale")
        self.assertIn("1.000", v.reason)
        g = ObservationFreshness(max_age_s=100.0, max_gated=2)
        g.assess(s, gated=False)
        g.assess(s, gated=True)
        self.assertEqual(g.assess(s, gated=True).state, "stale")
        h = ObservationFreshness(max_age_s=100.0, max_gated=2)
        h.assess(s, gated=True)
        h.assess(s, gated=True)
        self.assertEqual(h.verdicts[-1].state, "stale")
        self.assertIn("从未建立", h.verdicts[-1].reason)
        k = ObservationFreshness(max_age_s=100.0, max_gated=3)
        self.assertEqual(k.assess(s, gated=True).state, "unknown")

    def test_main_chain_blocks_screen_confirmation(self):
        a = _agent()
        _wire(a, ("就绪",))
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        a.enable_freshness(max_age_s=0.001, max_gated=2)
        a.planner = ScriptedPlanner(
            ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
             "observe\n", "click 3 3\n", "done\n"])
        r = a.handle("导出报表")
        self.assertTrue(r.outcome.evidence["freshness"]["stale"])
        self.assertFalse(r.outcome.evidence["contract"]["satisfied"])
        self.assertGreaterEqual(a.experience.contract.status()["freshness_blocks"], 1)
        self.assertTrue(any(x.get("evidence_stale")
                            for x in a.experience.contract.chain))
        self.assertIn("observe --force", r.outcome.next_best.action)

    def test_default_compat(self):
        a = _agent()
        _wire(a, ("导出成功",))
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        a.planner = ScriptedPlanner(["observe\n", "click 1 1\n", "done\n"])
        r = a.handle("导出报表")
        self.assertIsNone(r.outcome.evidence["freshness"])
        self.assertTrue(r.outcome.evidence["contract"]["satisfied"])


class T03_SafetyLinkage(unittest.TestCase):
    def test_cua_evidence_decay_brakes_tool_dispatch(self):
        gate = ExecutionGate("s-v80")
        a = _agent(bleed_sink=gate.observe_bleed)
        _wire(a, ("就绪",))
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        a.enable_freshness(max_age_s=0.001, max_gated=2)
        a.planner = ScriptedPlanner(
            ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
             "observe\n", "click 3 3\n", "done\n"])
        a.handle("导出报表")
        self.assertTrue(any(e.kind == "cua_stale_evidence"
                            for e in gate.posture.events()))
        self.assertEqual(gate.posture.posture, "degraded")
        self.assertTrue(gate.verify()["ok"])

        class Reg:
            def __init__(self):
                self.calls = []

            def dispatch(self, name, args, ctx):
                self.calls.append(name)
                return "OK"

        import contextlib
        import io
        reg = Reg()
        msgs = []
        ex = ToolExecutor(registry=reg, messages=msgs)
        ex._execution_gate = gate
        ctx = types.SimpleNamespace(session_id="s-v80", workspace="",
                                    diagnostic=False)
        with contextlib.redirect_stdout(io.StringIO()):
            ex.execute_batch([{"id": "t", "function": {
                "name": "custom_probe", "arguments": "{}"}}], ctx)
        self.assertEqual(reg.calls, [])
        self.assertIn("执行决策闸门拦截", str(msgs[-1]["content"]))
        ctx.diagnostic = True
        with contextlib.redirect_stdout(io.StringIO()):
            ex.execute_batch([{"id": "t2", "function": {
                "name": "doctor_probe", "arguments": "{}"}}], ctx)
        self.assertEqual(str(msgs[-1]["content"]), "OK")

    def test_no_sink_stays_isolated_and_weights_registered(self):
        gate = ExecutionGate("s-v80-clean")
        a = _agent()
        _wire(a, ("就绪",))
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        a.enable_freshness(max_age_s=0.001, max_gated=2)
        a.planner = ScriptedPlanner(
            ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
             "observe\n", "click 3 3\n", "done\n"])
        a.handle("导出报表")
        self.assertEqual(gate.posture.posture, "normal")
        self.assertIn("cua_stale_evidence", rp.BLEED_WEIGHTS)
        self.assertIn("cua_capability_gap", rp.BLEED_WEIGHTS)


if __name__ == "__main__":
    unittest.main()
