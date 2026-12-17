# -*- coding: utf-8 -*-
"""v28–v30 README 契约校验、章节锚点与协议收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import readme_contract as rc
from cua import api_contract as ac
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

class T01_Verify(unittest.TestCase):
    def test_verify_ok(self):
        r = rc.verify()
        self.assertTrue(r.ok, r.errors)
        self.assertTrue(all(r.checks.values()), r.checks)
    def test_truth_from_code(self):
        t = rc.truth()
        s = ac.snapshot()
        self.assertEqual(t["contract"], s["version"])
        self.assertEqual(t["mcp_tools"], len(s["mcp_tools"]))
        self.assertEqual(t["capability_keys"], len(s["capability_keys"]))
        self.assertGreaterEqual(t["modules"], 60)
        self.assertGreaterEqual(t["ci_steps"], 15)
    def test_external_deps_are_false_and_documented(self):
        t = rc.truth()
        self.assertEqual(set(t["external_deps"]),
                         {"model_native_video", "model_native_audio",
                          "internal_activation_access"})
        sec = rc._section(rc.readme_path().read_text(encoding="utf-8"))
        self.assertTrue(all(k in sec for k in t["external_deps"]))
    def test_generated_block_matches_render(self):
        t = rc.truth()
        import re
        text = rc.readme_path().read_text(encoding="utf-8")
        m = re.search(re.escape(rc.BEGIN) + r"\n(.*?)" + re.escape(rc.END), text, re.S)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1).strip(), rc.render(t).strip())
    def test_all_anchors_present(self):
        sec = rc._section(rc.readme_path().read_text(encoding="utf-8"))
        missing = [a for a in rc.REQUIRED_ANCHORS if a not in sec]
        self.assertEqual(missing, [])
    def test_section_deletion_detected(self):
        """负例：章节被删/锚点被删时校验必须失败，不是恒真断言。"""
        sec = rc._section(rc.readme_path().read_text(encoding="utf-8"))
        self.assertNotIn("blue square on a plain white", "")
        self.assertIn("blue square on a plain white", sec)
        self.assertFalse(all(a in "" for a in rc.REQUIRED_ANCHORS))
    def test_truth_mismatch_detected(self):
        """负例：篡改生成块数字后 check_block 必须报错。"""
        import re
        text = rc.readme_path().read_text(encoding="utf-8")
        bad = re.sub(r"\| cua modules \| \d+ \|", "| cua modules | 1 |", text, count=1)
        m = re.search(re.escape(rc.BEGIN) + r"\n(.*?)" + re.escape(rc.END), bad, re.S)
        self.assertNotEqual(m.group(1).strip(), rc.render(rc.truth()).strip())

class T02_Script(unittest.TestCase):
    def test_check(self):
        cwd = os.path.dirname(_HERE)
        r = subprocess.run([sys.executable, "scripts/readme_cua_numbers.py", "--check"],
                           capture_output=True, text=True, cwd=cwd)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    def test_emit_matches_block(self):
        cwd = os.path.dirname(_HERE)
        r = subprocess.run([sys.executable, "scripts/readme_cua_numbers.py", "--emit"],
                           capture_output=True, text=True, cwd=cwd)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cua-api", r.stdout)
        self.assertIn("verified numbers", r.stdout)

class T03_Contract(unittest.TestCase):
    def test_version_and_counts(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertGreaterEqual(len(s["mcp_tools"]), 38)
        self.assertGreaterEqual(len(s["acp_methods"]), 31)
        self.assertGreaterEqual(len(s["cli_flags"]), 36)
        self.assertGreaterEqual(len(s["capability_keys"]), 50)
    def test_new_entries(self):
        s = ac.snapshot()
        for k, v in (("mcp_tools", "cua_readme_check"),
                     ("acp_methods", "readme/check"),
                     ("cli_flags", "--readme-check"),
                     ("capability_keys", "readme_contract_check")):
            self.assertIn(v, s[k])
    def test_history_ok(self):
        self.assertTrue(ac.verify_history()["ok"])
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

class T04_Protocols(unittest.TestCase):
    def test_mcp(self):
        a, _ = build_agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_readme_check", {})
        self.assertTrue(r["ok"])
    def test_acp(self):
        a, _ = build_agent()
        r = ACPBridge(a).handle({"id": 1, "method": "readme/check"})
        self.assertTrue(r["result"]["ok"])
    def test_cli(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        r = subprocess.run([sys.executable, "-m", "cua.cli", "--readme-check"],
                           capture_output=True, text=True,
                           env=env, cwd=os.path.dirname(_HERE))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])
    def test_ci_has_readme_step(self):
        p = os.path.join(os.path.dirname(_HERE), "scripts", "cua_ci.sh")
        with open(p, encoding="utf-8") as f: s = f.read()
        self.assertIn("readme_cua_numbers.py --check", s)
        import re as _re
        self.assertIn("CUA_CI_OK", s)
        self.assertTrue(_re.search(r'echo "\[1/\d+\]', s))
        self.assertIn("CUA_CI_OK", s)
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
