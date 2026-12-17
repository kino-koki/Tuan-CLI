# -*- coding: utf-8 -*-
"""v26 语音插话优先级、生成中重入保护与演练证据。"""
import sys, os, io, json, unittest
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import voice_preemption_drill as vpd
from cua import adaptive, adaptive_smoke as asm
from cua import api_contract as ac
from cua.backends import build_agent
from cua.runtime import RuntimeReport
from cua.quality_gate import run_gate

class T01_Drill(unittest.TestCase):
    def test_all_ok(self):
        r = vpd.VoicePreemptionDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["checks"])
        self.assertTrue(all(r["checks"].values()), r["checks"])
    def test_three_stages_evidence(self):
        e = vpd.VoicePreemptionDrill().run().to_dict()["evidence"]
        self.assertTrue(e["idle_partial_shortcut"])
        self.assertLess(e["idle_partial_ms"], 50)
        self.assertTrue(e["override_queued"])
        self.assertTrue(e["shortcut_deferred"])
        self.assertGreater(e["epoch_after"], e["epoch_before"])
        self.assertGreaterEqual(e["preemptions"], 1)
        self.assertGreaterEqual(e["planner_requests"], 2)
    def test_stale_and_new(self):
        r = vpd.VoicePreemptionDrill().run().to_dict()
        self.assertNotIn(vpd.STALE_MARKER, r["trace"])
        self.assertIn(vpd.NEW_MARKER, r["trace"])
        self.assertEqual(r["trace"].count("click 10 10"), 1)
    def test_no_pixel_and_caps_clean(self):
        e = vpd.VoicePreemptionDrill().run().to_dict()["evidence"]
        self.assertFalse(e["payload_has_image_parts"])
        self.assertFalse(e["caps_image_flag"])
        self.assertGreaterEqual(e["aligned_pairs"], 1)
    def test_audit_kinds(self):
        r = vpd.VoicePreemptionDrill().run().to_dict()
        self.assertTrue(any("override" in k or "preemption" in k
                            for k in r["audit_kinds"]))
    def test_report_shape(self):
        d = vpd.VoicePreemptionDrill().run().to_dict()
        for k in ("all_ok", "checks", "evidence", "trace", "audit_kinds"):
            self.assertIn(k, d)

class T02_Reentrancy(unittest.TestCase):
    def test_nested_run_stream_restores_outer_generator(self):
        a, caps = build_agent()
        rt = a.runtime
        outer = iter(["click 1 1\n", "done\n"])
        rt._active_gen = outer
        rep = RuntimeReport()
        # 内层短路调用不能吃掉外层 generator
        rt._run_commands(iter(["scroll -1\n", "done\n"]),
                         a.controller.epoch(), rep, __import__("time").monotonic())
        self.assertIs(rt._active_gen, outer)
        # 外层继续可用
        self.assertEqual(next(outer), "click 1 1\n")
    def test_active_gen_clean_after_handle(self):
        a, caps = build_agent()
        from cua.planner_providers import ScriptedPlanner
        a.planner = ScriptedPlanner(["click 1 1\n", "done\n"])
        a.handle("随便")
        self.assertIsNone(a.runtime._active_gen)
    def test_gateway_defers_shortcut_during_generation(self):
        a, caps = build_agent()
        planner = vpd.InterruptingPlanner(a.audio_gateway)
        a.planner = planner
        a.handle("随便")
        p = planner.partial
        self.assertIsNotNone(p)
        self.assertFalse(p.shortcut)
        self.assertTrue(p.override_queued)
        self.assertIn("shortcut_deferred_to_override",
                      [e.get("kind") for e in p.events])
    def test_idle_shortcut_still_immediate(self):
        a, caps = build_agent()
        r = a.audio_gateway.feed_partial("向下滚动")
        self.assertTrue(r.shortcut)
        self.assertLess(r.latency_ms, 50)

class T03_Regression(unittest.TestCase):
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

if __name__ == "__main__":
    unittest.main()
