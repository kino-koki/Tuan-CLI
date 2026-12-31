# -*- coding: utf-8 -*-
"""v23 动作账本、风险分类与交叉校验有效性。"""
import sys, os, io, json, unittest
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import action_ledger as al, action_ledger_drill as ald
from cua import adaptive, adaptive_smoke as asm
from cua.backends import build_agent
from cua.planner_providers import ScriptedPlanner
from cua import api_contract as ac
from cua.quality_gate import run_gate

class T01_Ledger(unittest.TestCase):
    def _agent(self):
        a, caps = build_agent()
        a.handle("向下滚动")
        a.planner = ScriptedPlanner(["click 10 10\n", "done\n"])
        a.handle("随便")
        return a
    def test_scope_is_post_hoc(self):
        r = al.ActionLedger(self._agent()).collect()
        self.assertEqual(r.scope, al.SCOPE)
        self.assertIn("非事前", r.note)
    def test_actions_match_trace(self):
        a = self._agent()
        r = al.ActionLedger(a).collect().to_dict()
        self.assertEqual(r["actions"], 4)
        self.assertEqual(r["consistency_violations"], [])
        self.assertTrue(all(e["consistent"] for e in r["entries"]))
    def test_policy_shared_with_gate(self):
        a = self._agent()
        self.assertIs(al.ActionLedger(a).policy, a.gate.policy)
    def test_by_path(self):
        r = al.ActionLedger(self._agent()).collect().to_dict()
        self.assertEqual(r["by_path"], {"shortcut": 1, "planner": 1})
    def test_risk_classification_same_as_gate(self):
        a, caps = build_agent()
        a.planner = ScriptedPlanner(['type "密码 secret"\n', 'done\n'])
        a.handle("随便")
        r = al.ActionLedger(a).collect().to_dict()
        self.assertEqual(r["by_risk"].get("critical"), 1)
        self.assertEqual(r["confirmations"], 1)
        self.assertEqual(r["consistency_violations"], [])
    def test_cross_check_detects_tampering(self):
        a = self._agent()
        hr = a.history[0]
        saved = list(hr.commands)
        hr.commands = []
        bad = al.ActionLedger(a).collect().to_dict()
        hr.commands = saved
        good = al.ActionLedger(a).collect().to_dict()
        self.assertEqual(len(bad["consistency_violations"]), 1)
        self.assertEqual(good["consistency_violations"], [])
    def test_to_json_and_by_risk(self):
        a, caps = build_agent()
        a.planner = ScriptedPlanner(['type "密码 secret"\n', 'done\n'])
        a.handle("随便")
        led = al.ActionLedger(a)
        self.assertIn('"scope"', led.to_json())
        self.assertEqual(len(led.by_risk("critical")), 1)
        self.assertEqual(len(led.by_risk("none")), 1)
    def test_empty_history(self):
        a, caps = build_agent()
        r = al.ActionLedger(a).collect().to_dict()
        self.assertEqual(r["actions"], 0)
        self.assertEqual(r["entries"], [])
    def test_report_shape(self):
        r = al.ActionLedger(self._agent()).report()
        for k in ("scope", "handles", "actions", "by_risk", "by_path",
                  "injections", "confirmations", "irreversible",
                  "consistency_violations", "entries", "note"):
            self.assertIn(k, r)

class T02_Drill(unittest.TestCase):
    def test_all_ok(self):
        r = ald.ActionLedgerDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["checks"])
        self.assertTrue(all(r["checks"].values()), r["checks"])
    def test_paths_seen(self):
        r = ald.ActionLedgerDrill().run().to_dict()
        for pth in ("shortcut", "planner", "vision", "blocked"):
            self.assertIn(pth, r["paths_seen"])
    def test_negative_case(self):
        r = ald.ActionLedgerDrill().run().to_dict()
        self.assertTrue(r["negative"]["detected"])
        self.assertTrue(r["negative"]["restored"])
    def test_high_risk_covered(self):
        r = ald.ActionLedgerDrill().run().to_dict()
        self.assertIn("critical", r["report"]["by_risk"])
        self.assertGreaterEqual(r["report"]["confirmations"], 1)
        self.assertEqual(r["report"]["consistency_violations"], [])

class T03_Regression(unittest.TestCase):
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

if __name__ == "__main__":
    unittest.main()
