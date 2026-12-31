# -*- coding: utf-8 -*-
"""v17 预算生命周期演练、能力字典同步与协议收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import budget_drill as bd
from cua import adaptive, adaptive_smoke as asm, model_switch as ms
from cua import api_contract as ac
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

class T01_BudgetDrill(unittest.TestCase):
    def test_all_ok(self):
        r = bd.BudgetDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["checks"])
        self.assertEqual(len(r["steps"]), 3)
        self.assertTrue(all(r["checks"].values()), r["checks"])
    def test_vision_step_really_sends(self):
        r = bd.BudgetDrill().run().to_dict()
        s = r["steps"][0]
        self.assertEqual(s["path"], "vision")
        self.assertIn("click 123 45", s["trace"])
        self.assertGreaterEqual(s["image_calls"], 2)
        self.assertGreaterEqual(s["video_tokens"], 3)
        self.assertTrue(s["budget_exhausted"])
        self.assertTrue(s["image_flag"])
        self.assertTrue(s["backend"])
        self.assertFalse(s["guard"])
    def test_degrade_step_rewires(self):
        r = bd.BudgetDrill().run().to_dict()
        s = r["steps"][1]
        self.assertEqual(s["path"], "blocked")
        self.assertEqual(s["reason"], "text_only_requires_visual_observation")
        self.assertEqual(s["mode"], "text_only")
        self.assertFalse(s["image_flag"]); self.assertTrue(s["guard"])
        self.assertFalse(s["backend"])
    def test_no_image_after_degrade(self):
        r = bd.BudgetDrill().run().to_dict()
        self.assertTrue(r["no_image_after_degrade"])
        self.assertEqual(r["steps"][2]["image_calls"], r["steps"][1]["image_calls"])
    def test_audit_order_and_kinds(self):
        r = bd.BudgetDrill().run().to_dict()
        self.assertTrue(r["audit_ordered"])
        k = r["audit_kinds"]
        self.assertIn("vision_task_result", k)
        self.assertLess(k.index("budget_downgrade"), k.index("blocked_visual"))
        self.assertEqual(k.count("blocked_visual"), 2)
    def test_custom_budget(self):
        r = bd.BudgetDrill(max_image_calls=2).run().to_dict()
        self.assertGreaterEqual(r["steps"][0]["budget_used"], 3)
        self.assertTrue(r["steps"][0]["budget_exhausted"])
    def test_report_shape(self):
        d = bd.BudgetDrill().run().to_dict()
        for k in ("steps", "transitions", "all_ok", "budget_degraded",
                  "no_image_after_degrade", "audit_ordered", "audit_kinds",
                  "image_exits_clean", "checks"):
            self.assertIn(k, d)
        self.assertEqual(d["transitions"], 1)
        self.assertTrue(d["image_exits_clean"])

class T02_SwitchCapsSync(unittest.TestCase):
    def test_mcp_switch_updates_agent_policy(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        before = dict(a.adaptive_policy)
        srv = MCPServer(a, io.StringIO(""), io.StringIO(""))
        r = srv._call_tool("cua_adaptive_switch", {"model": "m", "mode": "text_only"})
        self.assertTrue(r["ok"])
        self.assertEqual(a.adaptive_policy["adaptive_mode"], "text_only")
        self.assertFalse(a.adaptive_policy["decision_model_receives_image"])
        self.assertEqual(r["capabilities"]["adaptive_mode"], "text_only")
    def test_acp_switch_updates_agent_policy(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        r = ACPBridge(a).handle({"id": 1, "method": "adaptive/switch",
                                 "params": {"model": "m", "mode": "vision"}})
        self.assertEqual(r["result"]["after"], "vision")
        self.assertEqual(a.adaptive_policy["adaptive_mode"], "vision")
        self.assertTrue(a.adaptive_policy["decision_model_receives_image"])
    def test_switch_caps_none_allowed(self):
        cfg = asm._Cfg("")
        a, caps, d = adaptive.build_adaptive(cfg, mode="text_only")
        r = ms.switch(a, None, cfg, model="m2", mode="vision")
        self.assertTrue(r.ok); self.assertEqual(r.after, "vision")
        self.assertEqual(a.adaptive_policy["adaptive_mode"], "vision")
    def test_switch_result_caps_match_policy(self):
        cfg = asm._Cfg("")
        a, caps, d = adaptive.build_adaptive(cfg, mode="text_only")
        r = ms.switch(a, caps, cfg, model="m2", mode="vision")
        self.assertEqual(r.capabilities["adaptive_mode"],
                         a.adaptive_policy["adaptive_mode"])

class T03_Protocols(unittest.TestCase):
    def test_contract_entries(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        for k, v in (("mcp_tools", "cua_vision_bridge"),
                     ("mcp_tools", "cua_budget_drill"),
                     ("acp_methods", "vision/bridge"),
                     ("acp_methods", "budget/drill"),
                     ("cli_flags", "--vision-bridge"),
                     ("cli_flags", "--budget-drill"),
                     ("capability_keys", "vision_task_bridge"),
                     ("capability_keys", "budget_auto_downgrade")):
            self.assertIn(v, s[k])
    def test_history_ok(self):
        self.assertTrue(ac.verify_history()["ok"])
        self.assertEqual(ac.COMPATIBILITY_BASELINES["cua-api-1.8"],
                         {"mcp_tools": 30, "acp_methods": 23,
                          "cli_flags": 28, "capability_keys": 41})
    def test_mcp_tools(self):
        a, _ = build_agent()
        srv = MCPServer(a, io.StringIO(""), io.StringIO(""))
        d = srv._call_tool("cua_budget_drill", {})
        self.assertTrue(d["all_ok"])
        v = srv._call_tool("cua_vision_bridge", {})
        self.assertIn("report", v)
    def test_acp_methods(self):
        a, _ = build_agent()
        self.assertTrue(ACPBridge(a).handle({"id": 1, "method": "budget/drill"})
                        ["result"]["all_ok"])
        self.assertIn("available", ACPBridge(a).handle(
            {"id": 2, "method": "vision/bridge"})["result"])
    def test_cli_flags(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        cwd = os.path.dirname(_HERE)
        for args, key in ((["--budget-drill"], "all_ok"),
                          (["--vision-bridge", "report"], "report")):
            out = subprocess.run([sys.executable, "-m", "cua.cli", *args],
                                 capture_output=True, text=True, env=env, cwd=cwd)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn(key, json.loads(out.stdout))
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
