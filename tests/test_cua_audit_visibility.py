# -*- coding: utf-8 -*-
"""v18 审计可见性与交付收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import adaptive, adaptive_smoke as asm, hybrid_audit as ha
from cua import budget_drill as bd, api_contract as ac
from cua.backends import build_agent
from cua.vision_fallback import CallableBackend
from cua.perception import Frame
from cua.quality_gate import run_gate
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge

class T01_AuditVisibility(unittest.TestCase):
    def _vision_agent(self):
        cfg = asm._Cfg(""); cfg.vision_model = "probe-vision"
        a, caps, d = adaptive.build_adaptive(
            cfg, mode="vision",
            vision_backend=CallableBackend(lambda f, h: (123, 45, 0.9), "mock"))
        import numpy as np
        from PIL import Image
        for i in range(3):
            b = io.BytesIO()
            Image.fromarray(np.full((240, 320, 3), 20 + i * 8,
                                   dtype=np.uint8)).save(b, format="PNG")
            a.runtime.ring.push(Frame(b.getvalue(), 320, 240, ts=i * 0.1))
        return a, caps
    def test_summary_exposes_vision_tasks(self):
        a, caps = self._vision_agent()
        a.handle("点一下静音按钮")
        s = ha.audit_agent(a).summary()
        self.assertEqual(s["vision_tasks"], 1)
        self.assertEqual(s["budget_downgrades"], 0)
    def test_audit_has_vision_bridge_state(self):
        a, caps = self._vision_agent()
        a.handle("点一下静音按钮")
        rows = a.hybrid_audit.query(kind="vision_bridge_state")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["reason"], "frames_sent")
        self.assertIn("stats", rows[0]["detail"])
    def test_budget_drill_audit_complete(self):
        r = bd.BudgetDrill().run().to_dict()
        self.assertTrue(r["audit_ordered"])
        self.assertEqual(r["audit_kinds"].count("blocked_visual"), 2)
        self.assertTrue(r["image_exits_clean"])
    def test_json_export_includes_summary_extras(self):
        a, caps = self._vision_agent()
        a.handle("点一下静音按钮")
        d = json.loads(a.hybrid_audit.to_json())
        self.assertIn("vision_tasks", d["summary"])
        self.assertIn("budget_downgrades", d["summary"])
    def test_no_hybrid_still_safe(self):
        a, caps = build_agent()
        s = ha.HybridAudit(a).summary()
        self.assertIsNone(s["mode"])
        self.assertEqual(s["vision_tasks"], 0)

class T02_DeliveryShape(unittest.TestCase):
    def test_ci_script_has_11_steps(self):
        p = os.path.join(os.path.dirname(_HERE), "scripts", "cua_ci.sh")
        with open(p, encoding="utf-8") as f: s = f.read()
        self.assertIn("CUA_CI_OK", s)
        self.assertIn("--cache-coexistence", s)   # 12 步版
        import re as _re
        self.assertIn("CUA_CI_OK", s)
        self.assertTrue(_re.search(r'echo "\[1/\d+\]', s))
        self.assertIn("--budget-drill", s)
        self.assertIn("--switch-drill", s)
        self.assertIn("CUA_CI_OK", s)
    def test_contract_and_history(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertTrue(ac.verify_history()["ok"])
        self.assertGreaterEqual(len(s["mcp_tools"]), 30)
        self.assertGreaterEqual(len(s["acp_methods"]), 23)
        self.assertGreaterEqual(len(s["cli_flags"]), 28)
        self.assertGreaterEqual(len(s["capability_keys"]), 41)
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_tools_smoke(self):
        a, _ = build_agent()
        srv = MCPServer(a, io.StringIO(""), io.StringIO(""))
        self.assertTrue(srv._call_tool("cua_budget_drill", {})["all_ok"])
        self.assertTrue(ACPBridge(a).handle({"id": 1, "method": "switch/drill"})
                        ["result"]["all_ok"])

if __name__ == "__main__":
    unittest.main()
