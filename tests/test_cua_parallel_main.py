# -*- coding: utf-8 -*-
"""v36–v38 并行主链路真接线、并发顺序修复与协议收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import parallel_runtime_drill as prd
from cua import parallel_drill as pd, layers
from cua import api_contract as ac
from cua.action_ledger import ActionLedger
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.parallel_scheduler import ParallelScheduler
from cua.planner_providers import ScriptedPlanner
from cua.quality_gate import run_gate

class T01_MainPath(unittest.TestCase):
    def test_hook_absent_by_default(self):
        a, caps = build_agent()
        self.assertIsNone(a.runtime.parallel)
        self.assertIsNotNone(a.parallel_runtime)
        self.assertFalse(caps["parallel_main_path_enabled"])
    def test_enable_disable_toggle(self):
        a, caps = build_agent()
        a.parallel_runtime.enable()
        self.assertIs(a.runtime.parallel, a.parallel_runtime)
        a.parallel_runtime.disable()
        self.assertIsNone(a.runtime.parallel)
    def test_config_switch(self):
        from cua.backends import build_agent as ba
        from cua import adaptive_smoke as asm
        cfg = asm._Cfg("")
        cfg.parallel_mode = True
        a, caps = ba(config=cfg)
        self.assertIsNotNone(a.runtime.parallel)
    def test_equivalence_with_sync(self):
        CH = ["click 10 10\n", "observe\n", "click 20 20\n", "done\n"]
        s, _ = build_agent(); s.planner = ScriptedPlanner(CH)
        hs = s.handle("随便")
        p, _ = build_agent(); p.parallel_runtime.enable()
        p.planner = ScriptedPlanner(CH)
        hp = p.handle("随便")
        self.assertEqual([c.to_line() for c in hs.commands],
                         [c.to_line() for c in hp.commands])
        self.assertEqual([t.get("cmd") for t in hs.report.trace],
                         [t.get("cmd") for t in hp.report.trace])
        self.assertEqual(hs.report.commands, hp.report.commands)
    def test_order_restored_under_concurrency(self):
        """慢速执行器 + 快规划也不允许 trace 乱序。"""
        a, _ = build_agent(); a.parallel_runtime.enable()
        CH = ["click 1 1\n", "click 2 2\n", "click 3 3\n", "done\n"]
        sched = ParallelScheduler(a, capture_interval=0.002)
        r = sched.run(ScriptedPlanner(CH, delay_per_chunk=0.01, lazy=True).stream("", None))
        self.assertEqual([t.get("cmd") for t in r.to_dict()["trace"]],
                         ["click 1 1", "click 2 2", "click 3 3", "done"])
    def test_special_commands_not_fake_actions(self):
        a, _ = build_agent(); a.parallel_runtime.enable()
        a.planner = ScriptedPlanner(["observe\n", "click 5 5\n", "done\n"])
        a.handle("随便")
        last = a.parallel_runtime.report()["last"]
        self.assertEqual(last["special"]["observes"], 1)
        self.assertEqual([t.get("cmd") for t in last["trace"]],
                         ["click 5 5", "done"])

class T02_Drill(unittest.TestCase):
    def test_all_ok(self):
        r = prd.ParallelRuntimeDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["checks"])
    def test_overlap_and_equivalence(self):
        r = prd.ParallelRuntimeDrill().run().to_dict()
        t = r["evidence"]["timeline"]
        self.assertLess(t["first_action_ms"], t["plan_end_ms"])
        self.assertGreaterEqual(t["capture_during_plan"], 2)
        self.assertEqual(r["evidence"]["sync_commands"],
                         r["evidence"]["parallel_commands"])
    def test_audit_ledger_effect(self):
        e = prd.ParallelRuntimeDrill().run().to_dict()["evidence"]
        self.assertTrue(e["audit_has_run_complete"])
        self.assertTrue(e["audit_has_parallel_main"])
        self.assertEqual(e["ledger_violations"], [])
        self.assertGreaterEqual(e["effect_checks"], 1)
    def test_preemption(self):
        e = prd.ParallelRuntimeDrill().run().to_dict()["evidence"]
        self.assertGreater(e["irq_epoch_after"], e["irq_epoch_before"])
        self.assertGreaterEqual(e["irq_cancelled"], 1)
        self.assertGreaterEqual(e["irq_preemptions"], 1)
        self.assertTrue(e["irq_audit_parallel_preemption"])
        self.assertFalse(e["irq_stopped"])
    def test_old_drill_still_ok(self):
        self.assertTrue(pd.ParallelDrill().run().to_dict()["all_ok"])

class T03_StructureContract(unittest.TestCase):
    def test_structure_ok(self):
        r = layers.validate().to_dict()
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["unregistered"], [])
        self.assertEqual(r["isolated"], [])
    def test_new_modules_registered(self):
        r = layers.validate().to_dict()
        self.assertIn("parallel_runtime", r["layers"]["5"]["modules"])
        self.assertIn("parallel_runtime_drill", r["layers"]["6"]["modules"])

class T04_Contract(unittest.TestCase):
    def test_version_and_counts(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertGreaterEqual(len(s["mcp_tools"]), 43)
        self.assertGreaterEqual(len(s["acp_methods"]), 36)
        self.assertGreaterEqual(len(s["cli_flags"]), 41)
        self.assertGreaterEqual(len(s["capability_keys"]), 56)
    def test_new_entries(self):
        s = ac.snapshot()
        for k, v in (("mcp_tools", "cua_parallel_runtime"),
                     ("acp_methods", "parallel/main"),
                     ("cli_flags", "--parallel-runtime-drill"),
                     ("capability_keys", "parallel_main_path_enabled")):
            self.assertIn(v, s[k])
    def test_history_and_verify(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify_history()["ok"])
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

class T05_Protocols(unittest.TestCase):
    def test_mcp(self):
        a, _ = build_agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_parallel_runtime", {})
        self.assertTrue(r["all_ok"])
    def test_acp(self):
        a, _ = build_agent()
        r = ACPBridge(a).handle({"id": 1, "method": "parallel/main"})
        self.assertTrue(r["result"]["all_ok"])
    def test_cli(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        r = subprocess.run([sys.executable, "-m", "cua.cli", "--parallel-runtime-drill"],
                           capture_output=True, text=True, env=env,
                           cwd=os.path.dirname(_HERE))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["all_ok"])
    def test_ci_22_steps(self):
        p = os.path.join(os.path.dirname(_HERE), "scripts", "cua_ci.sh")
        with open(p, encoding="utf-8") as f: s = f.read()
        import re as _re
        self.assertIn("CUA_CI_OK", s)
        self.assertTrue(_re.search(r'echo "\[1/\d+\]', s))
        self.assertIn("--parallel-runtime-drill", s)
        self.assertIn("CUA_CI_OK", s)
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
