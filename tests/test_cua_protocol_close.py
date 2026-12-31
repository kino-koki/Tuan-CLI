# -*- coding: utf-8 -*-
"""v21 协议收口、契约 1.9 与交付形状。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import api_contract as ac, blocked_alternatives as ba
from cua import cache_coexistence_drill as ccd
from cua import adaptive, adaptive_smoke as asm
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

class T01_Contract(unittest.TestCase):
    def test_version_and_counts(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertGreaterEqual(len(s["mcp_tools"]), 32)
        self.assertGreaterEqual(len(s["acp_methods"]), 25)
        self.assertGreaterEqual(len(s["cli_flags"]), 30)
        self.assertGreaterEqual(len(s["capability_keys"]), 44)
    def test_new_entries(self):
        s = ac.snapshot()
        for k, v in (("mcp_tools", "cua_blocked_alternatives"),
                     ("mcp_tools", "cua_cache_coexistence"),
                     ("acp_methods", "blocked/alternatives"),
                     ("acp_methods", "cache/coexistence"),
                     ("cli_flags", "--blocked-alternatives"),
                     ("cli_flags", "--cache-coexistence"),
                     ("capability_keys", "text_view_snapshot_consistency"),
                     ("capability_keys", "precise_cache_invalidation"),
                     ("capability_keys", "safe_alternatives_on_block")):
            self.assertIn(v, s[k])
    def test_history_ok(self):
        h = ac.verify_history()
        self.assertTrue(h["ok"], h["results"])
        self.assertEqual(ac.COMPATIBILITY_BASELINES["cua-api-1.9"],
                         {"mcp_tools": 32, "acp_methods": 25,
                          "cli_flags": 30, "capability_keys": 44})
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

class T02_Protocols(unittest.TestCase):
    def _agent(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        return a
    def test_mcp_alternatives(self):
        a = self._agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_blocked_alternatives", {"text": "canvas 动效"})
        self.assertGreater(r["count"], 0)
        self.assertEqual(r["mode"], "text_only")
    def test_mcp_coexistence(self):
        a, _ = build_agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_cache_coexistence", {})
        self.assertTrue(r["all_ok"])
    def test_acp_alternatives(self):
        a = self._agent()
        r = ACPBridge(a).handle({"id": 1, "method": "blocked/alternatives",
                                 "params": {"text": "x"}})
        self.assertIn("alternatives", r["result"])
    def test_acp_coexistence(self):
        a, _ = build_agent()
        r = ACPBridge(a).handle({"id": 2, "method": "cache/coexistence"})
        self.assertTrue(r["result"]["all_ok"])
    def test_cli_flags(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        cwd = os.path.dirname(_HERE)
        out = subprocess.run([sys.executable, "-m", "cua.cli",
                              "--blocked-alternatives"],
                             capture_output=True, text=True, env=env, cwd=cwd)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("alternatives", json.loads(out.stdout))
        out2 = subprocess.run([sys.executable, "-m", "cua.cli",
                               "--cache-coexistence"],
                              capture_output=True, text=True, env=env, cwd=cwd)
        self.assertEqual(out2.returncode, 0, out2.stderr)
        self.assertTrue(json.loads(out2.stdout)["all_ok"])

class T03_Delivery(unittest.TestCase):
    def test_ci_12_steps(self):
        p = os.path.join(os.path.dirname(_HERE), "scripts", "cua_ci.sh")
        with open(p, encoding="utf-8") as f: s = f.read()
        import re as _re
        self.assertIn("CUA_CI_OK", s)
        self.assertTrue(_re.search(r'echo "\[1/\d+\]', s))
        self.assertIn("--cache-coexistence", s)
        self.assertIn("--budget-drill", s)
        self.assertIn("--switch-drill", s)
        self.assertIn("CUA_CI_OK", s)
    def test_alternatives_end_to_end(self):
        a, caps, d = adaptive.build_adaptive(asm._Cfg(""), mode="text_only")
        r = a.handle("canvas 上有个动效")
        self.assertEqual(r.path, "blocked")
        e = [e for e in a.hybrid.events if e["kind"] == "blocked_visual"][-1]
        self.assertGreaterEqual(e["alternatives"]["count"], 3)
        self.assertIn("model_upgrade",
                      [x["kind"] for x in e["alternatives"]["alternatives"]])
    def test_coexistence_drill_reproducible(self):
        self.assertTrue(ccd.CoexistenceDrill().run().to_dict()["all_ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
