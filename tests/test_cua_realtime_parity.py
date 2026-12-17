# -*- coding: utf-8 -*-
"""v31–v35 结构分层、跨帧推理、效果校验、并行重叠与协议收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import layers, structure_check as sc
from cua import temporal_drill as td, effect_drill as ed, parallel_drill as pd
from cua import api_contract as ac
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

class T01_Structure(unittest.TestCase):
    def test_validate_ok(self):
        r = layers.validate()
        self.assertTrue(r.ok, r.to_dict())
        self.assertTrue(all(r.checks.values()), r.checks)
    def test_layers_cover_all_modules(self):
        r = layers.validate().to_dict()
        self.assertEqual(r["modules"], sum(v["present"] for v in r["layers"].values()))
        self.assertEqual(r["unregistered"], [])
        self.assertEqual(r["duplicated"], [])
        self.assertEqual(r["missing_declared"], [])
    def test_no_upward_no_cycles(self):
        r = layers.validate().to_dict()
        self.assertEqual(r["upward_violations"], [])
        self.assertEqual(r["cycles"], [])
        self.assertEqual(r["isolated"], [])
    def test_legacy_documented(self):
        r = layers.validate().to_dict()
        self.assertEqual(r["legacy_unwired"], ["stream_plan"])
        self.assertGreater(r["deferred_edges"], 0)
    def test_module_of(self):
        self.assertEqual(layers.module_of("runtime"), 3)
        self.assertEqual(layers.module_of("cli"), 7)
        self.assertIsNone(layers.module_of("nonexistent"))
    def test_structure_check_module(self):
        self.assertTrue(sc.report()["ok"])

class T02_Temporal(unittest.TestCase):
    def test_all_ok(self):
        r = td.TemporalDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["checks"])
    def test_text_model_evidence(self):
        r = td.TemporalDrill().run().to_dict()
        self.assertTrue(r["checks"]["text_model_reads_change"])
        self.assertTrue(r["checks"]["prompt_hook_wired"])
        self.assertIn("预测落点", r["text"])
        self.assertNotIn("image_url", r["text"])
    def test_state_fields(self):
        s = td.TemporalDrill().run().to_dict()["state"]
        for k in ("frames", "stable", "changed_ratio", "timeline",
                  "recommendation", "prediction"):
            self.assertIn(k, s)
        self.assertGreaterEqual(s["frames"], 5)

class T03_Effect(unittest.TestCase):
    def test_all_ok(self):
        r = ed.EffectDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["checks"])
    def test_verdict_sequence(self):
        r = ed.EffectDrill().run().to_dict()
        self.assertEqual(r["verdicts"],
                         ["not_applicable", "confirmed", "no_change", "no_change"])
        self.assertGreaterEqual(r["report"]["stats"]["escalations"], 1)
    def test_no_pixels(self):
        r = ed.EffectDrill().run().to_dict()
        self.assertTrue(r["checks"]["no_pixels_stored"])
        self.assertTrue(r["checks"]["reobserve_queued"])

class T04_Parallel(unittest.TestCase):
    def test_all_ok(self):
        r = pd.ParallelDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["checks"])
    def test_overlap_evidence(self):
        r = pd.ParallelDrill().run().to_dict()
        t = r["normal"]["timeline"]
        self.assertLess(t["first_action_ms"], t["plan_end_ms"])
        self.assertGreaterEqual(t["capture_during_plan"], 2)
        self.assertEqual(r["normal"]["stats"]["threads"], 4)
    def test_interrupt_race_guard(self):
        r = pd.ParallelDrill().run().to_dict()
        self.assertTrue(r["checks"]["interrupt_stopped_controller"])
        self.assertTrue(r["checks"]["inflight_cancelled"])

class T05_Contract(unittest.TestCase):
    def test_version_and_counts(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertGreaterEqual(len(s["mcp_tools"]), 42)
        self.assertGreaterEqual(len(s["acp_methods"]), 35)
        self.assertGreaterEqual(len(s["cli_flags"]), 40)
        self.assertGreaterEqual(len(s["capability_keys"]), 54)
    def test_new_entries(self):
        s = ac.snapshot()
        for k, v in (("mcp_tools", "cua_structure_check"),
                     ("mcp_tools", "cua_parallel_drill"),
                     ("acp_methods", "temporal/drill"),
                     ("cli_flags", "--effect-drill"),
                     ("capability_keys", "parallel_overlap")):
            self.assertIn(v, s[k])
    def test_history_and_verify(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify_history()["ok"])
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

class T06_Protocols(unittest.TestCase):
    def test_mcp(self):
        a, _ = build_agent()
        srv = MCPServer(a, io.StringIO(""), io.StringIO(""))
        self.assertTrue(srv._call_tool("cua_structure_check", {})["ok"])
        self.assertTrue(srv._call_tool("cua_temporal_drill", {})["all_ok"])
        self.assertTrue(srv._call_tool("cua_effect_drill", {})["all_ok"])
        self.assertTrue(srv._call_tool("cua_parallel_drill", {})["all_ok"])
    def test_acp(self):
        a, _ = build_agent()
        b = ACPBridge(a)
        self.assertTrue(b.handle({"id": 1, "method": "structure/check"})["result"]["ok"])
        self.assertTrue(b.handle({"id": 2, "method": "temporal/drill"})["result"]["all_ok"])
    def test_cli_flags(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        cwd = os.path.dirname(_HERE)
        for flag, key in (("--structure-check", "ok"),
                          ("--temporal-drill", "all_ok"),
                          ("--effect-drill", "all_ok"),
                          ("--parallel-drill", "all_ok")):
            r = subprocess.run([sys.executable, "-m", "cua.cli", flag],
                               capture_output=True, text=True, env=env, cwd=cwd)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(key, json.loads(r.stdout))
    def test_ci_20_steps(self):
        p = os.path.join(os.path.dirname(_HERE), "scripts", "cua_ci.sh")
        with open(p, encoding="utf-8") as f: s = f.read()
        import re as _re
        self.assertIn("CUA_CI_OK", s)
        self.assertTrue(_re.search(r'echo "\[1/\d+\]', s))
        self.assertIn("--parallel-drill", s)
        self.assertIn("cua.structure_check", s)
        self.assertIn("CUA_CI_OK", s)
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
