# -*- coding: utf-8 -*-
"""v11 混合链路审计与契约兼容演进。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import hybrid_audit as ha
from cua import adaptive, adaptive_smoke as asm, hybrid_runtime as hr
from cua import api_contract as ac
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

class T01_HybridAudit(unittest.TestCase):
    def _agent(self):
        a, caps = build_agent()
        d = adaptive.decide(asm._Cfg(""), requested="text_only")
        adaptive.apply(a, caps, d)
        return a
    def test_attached_and_collect(self):
        a = self._agent()
        self.assertIsInstance(a.hybrid_audit, ha.HybridAudit)
        evs = a.hybrid_audit.collect()
        self.assertGreater(len(evs), 0)
        kinds = {e.kind for e in evs}
        self.assertIn("image_exit_scan", kinds)
        self.assertIn("runtime_budget", kinds)
    def test_summary_clean(self):
        a = self._agent()
        s = a.hybrid_audit.summary()
        self.assertEqual(s["mode"], "text_only")
        self.assertTrue(s["image_exits_clean"])
        self.assertIn("image_exit_scan", s["by_kind"])
    def test_events_have_ts_and_mode(self):
        a = self._agent()
        for e in a.hybrid_audit.query():
            self.assertIn("ts", e); self.assertIn("time", e)
            self.assertIn("kind", e); self.assertIn("mode", e)
    def test_blocked_event_appears(self):
        a = self._agent()
        a.handle("canvas 上的动效")
        a.hybrid_audit.collect()
        self.assertGreaterEqual(len(a.hybrid_audit.query(kind="blocked_visual")), 1)
    def test_query_filters(self):
        a = self._agent()
        a.hybrid_audit.collect()
        self.assertTrue(all(r["kind"] == "image_exit_scan"
                            for r in a.hybrid_audit.query(kind="image_exit_scan")))
        self.assertTrue(all(r["mode"] == "text_only"
                            for r in a.hybrid_audit.query(mode="text_only")))
    def test_json_and_jsonl(self):
        a = self._agent()
        d = json.loads(a.hybrid_audit.to_json())
        self.assertIn("summary", d); self.assertIn("events", d)
        lines = a.hybrid_audit.to_jsonl().splitlines()
        self.assertEqual(len(lines), len(d["events"]))
        for ln in lines: self.assertIn("kind", json.loads(ln))
    def test_audit_agent_is_idempotent_object(self):
        a = self._agent()
        self.assertIs(ha.audit_agent(a), a.hybrid_audit)

class T02_Compatibility(unittest.TestCase):
    def test_only_additions_ok(self):
        old = {"mcp_tools": ["a"], "acp_methods": ["m"], "cli_flags": ["--x"],
               "capability_keys": ["k"]}
        new = {"mcp_tools": ["a", "b"], "acp_methods": ["m", "n"],
               "cli_flags": ["--x", "--y"], "capability_keys": ["k", "j"]}
        r = ac.compatibility(old, new)
        self.assertTrue(r["ok"])
        self.assertEqual(r["added"]["mcp_tools"], ["b"])
        self.assertTrue(all(not v for v in r["removed"].values()))
    def test_removal_is_breaking(self):
        old = {"mcp_tools": ["a", "b"], "acp_methods": [], "cli_flags": [],
               "capability_keys": []}
        new = {"mcp_tools": ["a"], "acp_methods": [], "cli_flags": [],
               "capability_keys": []}
        r = ac.compatibility(old, new)
        self.assertFalse(r["ok"]); self.assertEqual(r["removed"]["mcp_tools"], ["b"])
    def test_current_snapshot_covers_history(self):
        s = ac.snapshot()
        for ver, counts in ac.COMPATIBILITY_BASELINES.items():
            for field, key in (("mcp_tools", "mcp_tools"),
                               ("acp_methods", "acp_methods"),
                               ("cli_flags", "cli_flags"),
                               ("capability_keys", "capability_keys")):
                self.assertGreaterEqual(len(s[key]), counts[field], ver)
    def test_verify_history(self):
        h = ac.verify_history()
        self.assertTrue(h["ok"], h["results"])
        self.assertEqual(h["versions"][0], "cua-api-1.0")
        self.assertTrue(h["versions"][-1].startswith("cua-api-1."))
    def test_v6_real_baseline(self):
        self.assertEqual(ac.COMPATIBILITY_BASELINES["cua-api-1.0"],
                         {"mcp_tools": 23, "acp_methods": 16,
                          "cli_flags": 21, "capability_keys": 30})

class T03_Protocols(unittest.TestCase):
    def _agent(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        return a
    def test_mcp_tool(self):
        a = self._agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_hybrid_audit", {"kind": "image_exit_scan"})
        self.assertTrue(r["contract_history"]["ok"])
        self.assertTrue(all(e["kind"] == "image_exit_scan" for e in r["events"]))
    def test_acp_method(self):
        a = self._agent()
        r = ACPBridge(a).handle({"id": 1, "method": "hybrid/audit"})
        self.assertTrue(r["result"]["summary"]["image_exits_clean"])
    def test_cli_flag(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        out = subprocess.run([sys.executable, "-m", "cua.cli", "--hybrid-audit"],
                             capture_output=True, text=True, env=env,
                             cwd=os.path.dirname(_HERE))
        self.assertEqual(out.returncode, 0, out.stderr)
        d = json.loads(out.stdout)
        self.assertTrue(d["contract_history"]["ok"])
        self.assertIn("summary", d)
    def test_contract_version_and_entries(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertIn("cua_hybrid_audit", s["mcp_tools"])
        self.assertIn("hybrid/audit", s["acp_methods"])
        self.assertIn("--hybrid-audit", s["cli_flags"])
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
