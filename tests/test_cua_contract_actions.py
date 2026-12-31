# -*- coding: utf-8 -*-
"""v24 契约 1.10、动作账本协议入口与交付收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import api_contract as ac, action_ledger as al
from cua import action_ledger_drill as ald
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

class T01_Contract(unittest.TestCase):
    def test_version_and_counts(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertGreaterEqual(len(s["mcp_tools"]), 34)
        self.assertGreaterEqual(len(s["acp_methods"]), 27)
        self.assertGreaterEqual(len(s["cli_flags"]), 32)
        self.assertGreaterEqual(len(s["capability_keys"]), 46)
    def test_new_entries(self):
        s = ac.snapshot()
        for k, v in (("mcp_tools", "cua_action_ledger"),
                     ("mcp_tools", "cua_action_ledger_drill"),
                     ("acp_methods", "action/ledger"),
                     ("acp_methods", "action/ledger-drill"),
                     ("cli_flags", "--action-ledger"),
                     ("cli_flags", "--action-ledger-drill"),
                     ("capability_keys", "handle_commands_complete"),
                     ("capability_keys", "post_hoc_action_ledger")):
            self.assertIn(v, s[k])
    def test_history_ok(self):
        h = ac.verify_history()
        self.assertTrue(h["ok"], h["results"])
        self.assertEqual(ac.COMPATIBILITY_BASELINES["cua-api-1.10"],
                         {"mcp_tools": 34, "acp_methods": 27,
                          "cli_flags": 32, "capability_keys": 46})
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

class T02_Protocols(unittest.TestCase):
    def _agent(self):
        a, caps = build_agent()
        a.handle("向下滚动")
        return a
    def test_mcp_ledger(self):
        a = self._agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_action_ledger", {})
        self.assertEqual(r["scope"], al.SCOPE)
        self.assertEqual(r["actions"], 2)
    def test_mcp_ledger_by_risk(self):
        a = self._agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_action_ledger", {"risk": "critical"})
        self.assertEqual(r, [])
    def test_mcp_drill(self):
        a, _ = build_agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_action_ledger_drill", {})
        self.assertTrue(r["all_ok"])
    def test_acp_ledger(self):
        a = self._agent()
        r = ACPBridge(a).handle({"id": 1, "method": "action/ledger"})
        self.assertIn("by_risk", r["result"])
    def test_acp_drill(self):
        a, _ = build_agent()
        r = ACPBridge(a).handle({"id": 2, "method": "action/ledger-drill"})
        self.assertTrue(r["result"]["all_ok"])
    def test_cli_flags(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        cwd = os.path.dirname(_HERE)
        out = subprocess.run([sys.executable, "-m", "cua.cli", "--action-ledger"],
                             capture_output=True, text=True, env=env, cwd=cwd)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("scope", json.loads(out.stdout))
        out2 = subprocess.run([sys.executable, "-m", "cua.cli", "--action-ledger-drill"],
                              capture_output=True, text=True, env=env, cwd=cwd)
        self.assertEqual(out2.returncode, 0, out2.stderr)
        self.assertTrue(json.loads(out2.stdout)["all_ok"])

class T03_Delivery(unittest.TestCase):
    def test_ci_13_steps(self):
        p = os.path.join(os.path.dirname(_HERE), "scripts", "cua_ci.sh")
        with open(p, encoding="utf-8") as f: s = f.read()
        # v46: CI 步数随能力演进(现 22 步), 不再写死 [13/13]。
        # 改为结构性断言: 步号连续、分母统一、且不少于历史 13 步。
        import re as _re
        nums = [(int(a), int(b)) for a, b in
                _re.findall(r'echo "\[(\d+)/(\d+)\]', s)]
        self.assertGreaterEqual(len(nums), 13)
        self.assertEqual([a for a, _ in nums],
                         list(range(1, len(nums) + 1)))
        self.assertTrue(all(b == len(nums) for _, b in nums))
        self.assertIn("--action-ledger-drill", s)
        self.assertIn("ensure_display", s)
        self.assertIn("CUA_CI_OK", s)
    def test_drill_reproducible(self):
        self.assertTrue(ald.ActionLedgerDrill().run().to_dict()["all_ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
