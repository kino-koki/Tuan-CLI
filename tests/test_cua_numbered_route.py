# -*- coding: utf-8 -*-
"""v12 纯文本编号路线真机评测与协议收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import text_only_eval as te
from cua import api_contract as ac
from cua import adaptive, adaptive_smoke as asm
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

HAS_DISPLAY = bool(os.environ.get("DISPLAY"))

class T01_HarnessShape(unittest.TestCase):
    def test_available_matches_display(self):
        self.assertEqual(te.available(), HAS_DISPLAY)
    def test_no_display_report(self):
        old = os.environ.pop("DISPLAY", None)
        try:
            r = te.TextOnlyEvalHarness().run()
            self.assertFalse(r.available)
            self.assertEqual(r.tasks, 0)
            self.assertIn("DISPLAY", r.skipped_reason)
        finally:
            if old is not None: os.environ["DISPLAY"] = old
    def test_report_to_dict(self):
        d = te.TextOnlyEvalReport(True, 4, 4, 1.0, 123.4).to_dict()
        self.assertEqual(d["success_rate"], 1.0)
        self.assertEqual(d["p50_ms"], 123.4)
    def test_default_tasks(self):
        self.assertEqual(len(te.DEFAULT_TASKS), 4)

class T02_Protocols(unittest.TestCase):
    def test_contract_entries(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertIn("cua_text_only_eval", s["mcp_tools"])
        self.assertIn("text-only/eval", s["acp_methods"])
        self.assertIn("--text-only-eval", s["cli_flags"])
    def test_history_ok(self):
        self.assertTrue(ac.verify_history()["ok"])
        self.assertEqual(ac.COMPATIBILITY_BASELINES["cua-api-1.5"],
                         {"mcp_tools": 26, "acp_methods": 19,
                          "cli_flags": 24, "capability_keys": 39})
    def test_mcp_tool(self):
        a, _ = build_agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_text_only_eval", {})
        self.assertEqual(r["tasks"], 4 if HAS_DISPLAY else 0)
    def test_acp_method(self):
        a, _ = build_agent()
        r = ACPBridge(a).handle({"id": 1, "method": "text-only/eval"})
        self.assertIn("success_rate", r["result"])
    def test_cli_flag(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        out = subprocess.run([sys.executable, "-m", "cua.cli", "--text-only-eval"],
                             capture_output=True, text=True, env=env,
                             cwd=os.path.dirname(_HERE))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("success_rate", json.loads(out.stdout))
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

@unittest.skipUnless(HAS_DISPLAY, "需要 X11 显示")
class T03_RealEval(unittest.TestCase):
    def test_four_tasks_all_pass_without_images(self):
        r = te.TextOnlyEvalHarness().run().to_dict()
        self.assertEqual(r["tasks"], 4)
        self.assertEqual(r["success_rate"], 1.0, r["results"])
        self.assertTrue(all(not x["image_to_model"] for x in r["results"]))
        self.assertTrue(all(x["exits_clean"] for x in r["results"]))
        self.assertTrue(all(x["nodes_after"] < x["nodes_before"] for x in r["results"]))
        self.assertGreater(r["p50_ms"], 0)

if __name__ == "__main__":
    unittest.main()
