# -*- coding: utf-8 -*-
"""v15 热切换演练评测与协议收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import switch_drill as sd
from cua import adaptive, adaptive_smoke as asm, model_switch as ms
from cua import api_contract as ac
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

class T01_Drill(unittest.TestCase):
    def test_full_drill_passes(self):
        r = sd.SwitchDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["steps"])
        self.assertEqual(len(r["steps"]), 4)
        self.assertEqual(r["transitions"], 3)
        self.assertEqual([s["actual_mode"] for s in r["steps"]],
                         ["vision", "text_only", "text_only", "vision"])
    def test_all_wiring_checks_true(self):
        r = sd.SwitchDrill().run().to_dict()
        for s in r["steps"]:
            self.assertTrue(all(s["checks"].values()), (s["label"], s["checks"]))
    def test_audit_ordered_and_no_leaks(self):
        r = sd.SwitchDrill().run().to_dict()
        self.assertTrue(r["audit_timeline_ordered"])
        self.assertEqual(r["image_exit_violations"], [])
        self.assertGreater(r["audit_events"], 0)
    def test_endpoint_calls_are_real(self):
        r = sd.SwitchDrill().run().to_dict()
        c = r["endpoint_calls"]
        self.assertEqual(c["vision_endpoint"], 4)   # 初始 2 轮 + 切回 2 轮
        self.assertEqual(c["text_endpoint"], 1)     # 首轮失败即止
        self.assertEqual(c["flaky_endpoint"], 2)    # 通过一轮后抖动失败
    def test_numbered_command_routed(self):
        r = sd.SwitchDrill().run().to_dict()
        self.assertTrue(r["numbered_command_routed"])
    def test_flaky_endpoint_never_upgrades(self):
        r = sd.SwitchDrill().run().to_dict()
        self.assertTrue(r["steps"][2]["checks"]["flaky_model_did_not_upgrade"])
        self.assertEqual(r["steps"][2]["actual_mode"], "text_only")
    def test_report_shape(self):
        d = sd.SwitchDrill().run().to_dict()
        for k in ("steps", "all_ok", "transitions", "audit_events",
                  "audit_timeline_ordered", "image_exit_violations",
                  "endpoint_calls", "numbered_command_routed", "elapsed_ms"):
            self.assertIn(k, d)
        self.assertGreater(d["elapsed_ms"], 0)

class T02_NoNestedGuard(unittest.TestCase):
    def test_repeated_text_only_does_not_nest_guard(self):
        from cua import adaptive
        cfg = asm._Cfg("")
        cfg.vision_model = "probe-vision"
        a, caps = build_agent(config=cfg)
        a.adaptive_config = cfg
        for _ in range(3):
            adaptive.apply(a, caps, adaptive.decide(cfg, requested="text_only"))
        g = a.video_pipeline
        self.assertIsInstance(g, adaptive.TextOnlyVideoGuard)
        self.assertNotIsInstance(g.inner, adaptive.TextOnlyVideoGuard)
        adaptive.apply(a, caps, adaptive.decide(cfg, requested="vision"))
        self.assertNotIsInstance(a.video_pipeline, adaptive.TextOnlyVideoGuard)
    def test_migration_roundtrip_via_switch(self):
        cfg = asm._Cfg("")
        cfg.vision_model = "probe-vision"
        a, caps = build_agent(config=cfg)
        a.adaptive_config = cfg
        adaptive.apply(a, caps, adaptive.decide(cfg, requested="text_only"))
        r = ms.switch(a, caps, cfg, model="m", mode="vision")
        self.assertEqual(r.after, "vision")
        self.assertFalse(r.wiring["video_guard"])
        self.assertTrue(r.wiring["vision_backend"])

class T03_Protocols(unittest.TestCase):
    def test_contract_entries(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        for k, v in (("mcp_tools", "cua_switch_drill"),
                     ("acp_methods", "switch/drill"),
                     ("cli_flags", "--switch-drill")):
            self.assertIn(v, s[k])
    def test_history_ok(self):
        self.assertTrue(ac.verify_history()["ok"])
        self.assertEqual(ac.COMPATIBILITY_BASELINES["cua-api-1.7"],
                         {"mcp_tools": 28, "acp_methods": 21,
                          "cli_flags": 26, "capability_keys": 39})
    def test_mcp_tool(self):
        a, _ = build_agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_switch_drill", {})
        self.assertTrue(r["all_ok"])
    def test_acp_method(self):
        a, _ = build_agent()
        r = ACPBridge(a).handle({"id": 1, "method": "switch/drill"})
        self.assertTrue(r["result"]["all_ok"])
    def test_cli_flag(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        out = subprocess.run([sys.executable, "-m", "cua.cli", "--switch-drill"],
                             capture_output=True, text=True, env=env,
                             cwd=os.path.dirname(_HERE))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(json.loads(out.stdout)["all_ok"])
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
