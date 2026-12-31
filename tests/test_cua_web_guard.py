# -*- coding: utf-8 -*-
"""v51: Web 后台策略的服务端强制确认 (浏览器 confirm() 不是安全边界)。"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tuan_cli" / "tools"))


class T01_ServerGuard(unittest.TestCase):
    def setUp(self):
        from tuan_cli.web.cua_bridge import BackgroundCuaService
        self.s = BackgroundCuaService(str(ROOT), quiet_seconds=0.1)

    def tearDown(self):
        self.s.close()

    def test_restorative_requires_explicit_flag(self):
        before = self.s.background_click_policy
        d = self.s.set_policy("restorative")
        self.assertFalse(d["ok"])
        self.assertIn("allow_injection", d["error"])
        self.assertIn("hint", d)
        self.assertEqual(self.s.background_click_policy, before,
                         "拒绝不应改变策略")

    def test_explicit_flag_switches(self):
        r = self.s.set_policy("restorative", allow_injection=True)
        self.assertTrue(r["ok"])
        self.assertEqual(r["policy"], "restorative")
        self.s.set_policy("window_click")

    def test_non_injection_policies_unchanged(self):
        for p in ("strict", "window_scoped", "window_click"):
            self.assertEqual(self.s.set_policy(p)["policy"], p)
        self.assertFalse(self.s.set_policy("bogus")["ok"])

    def test_refusal_is_audited(self):
        self.s.set_policy("restorative")
        ev = self.s.timeline(50)
        kinds = [str(r.get("event") or r.get("kind") or r)
                 for r in ev["rows"]]
        self.assertTrue(any("set_policy_refused_injection" in k
                            for k in kinds), kinds[:8])


class T02_DualImplAndFrontend(unittest.TestCase):
    def test_server_and_handler_pass_flag(self):
        for p in ("tuan_cli/web/server.py", "tuan_cli/web/handler.py"):
            src = (ROOT / p).read_text(encoding="utf-8")
            self.assertIn('allow_injection=bool((body or {}).get("allow_injection"',
                          src, p)

    def test_cua_endpoint_sets_match(self):
        import re
        def eps(p):
            return set(re.findall(r'"(/api/cua/[a-z]+)"',
                                  (ROOT / p).read_text(encoding="utf-8")))
        self.assertEqual(eps("tuan_cli/web/server.py"),
                         eps("tuan_cli/web/handler.py"))
        self.assertEqual(len(eps("tuan_cli/web/server.py")), 9)

    def test_frontend_sends_flag_after_confirm(self):
        src = (ROOT / "tuan_cli/web/_frontend_cua.py").read_text(
            encoding="utf-8")
        self.assertIn("v==='restorative'&&!confirm(", src)
        self.assertIn("allow_injection:(v==='restorative')", src)

    def test_drill_does_not_bypass(self):
        src = (ROOT / "scripts/cua_web_pointer_drill.py").read_text(
            encoding="utf-8")
        self.assertIn('set_policy("restorative", allow_injection=True)', src)
        self.assertNotIn('set_policy("restorative")\n', src)


class T03_GateAndContract(unittest.TestCase):
    def test_web_safety_gate(self):
        import subprocess
        r = subprocess.run([sys.executable,
                            str(ROOT / "scripts/cua_web_safety_check.py")],
                           capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_contract_version(self):
        from cua import api_contract as ac
        from cua.backends import build_agent
        self.assertTrue(ac.CONTRACT_VERSION.startswith("cua-api-1."))
        self.assertGreaterEqual(
            int(ac.CONTRACT_VERSION.rsplit(".", 1)[1]), 19)
        self.assertTrue(ac.verify_history()["ok"])
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
        self.assertTrue(caps.get("web_policy_server_guard"))


if __name__ == "__main__":
    unittest.main()
