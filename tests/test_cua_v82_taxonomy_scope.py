# -*- coding: utf-8 -*-
"""v82 回归: 声明式根因裁决 + 契约作用域。

锁死的真实缺口:
1. debrief 的根因优先级是隐式 if/elif 链, "让位"只写在注释里,
   用户看不到"这轮为什么判成这个、哪些根因被压住了"。
2. set_contract 之后契约一直挂在 ExperienceLoop 上, 连着处理不同
   目标时, 旧目标的完成条件会被新目标的屏幕证据"证实", 甚至上一轮
   已 satisfied 的契约被静默沿用成新目标的达成依据。
"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.tools.cua import cross_ledger_invariants as cli
from tuan_cli.tools.cua import handoff
from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.contract_scope import ContractScope, criteria_digest
from tuan_cli.tools.cua.failure_taxonomy import TAXONOMY, arbitrate, report
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.task_contract import Criterion


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _wire(a, texts, names=()):
    a.perception.capture = lambda: Frame(b"F1", 10, 10)
    a.perception.ax_provider = lambda: [{"name": n} for n in names]
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


def _multi():
    a = _agent()
    _wire(a, ("就绪",))
    a.set_contract([Criterion("ocr_contains", "导出成功")])
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n",
         "observe\n", "click 5 5\n", "done\n"])
    return a, a.handle("导出报表")


def _compiled():
    a = _agent()
    _wire(a, ("导出成功",), ("完成", "导出成功"))
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    return a


class T01_Taxonomy(unittest.TestCase):
    def test_multi_root_arbitration(self):
        _, r = _multi()
        rc = r.outcome.evidence["root_cause"]
        self.assertEqual(rc["primary"], "budget_stop")
        self.assertEqual(rc["primary_source"], "effort_ledger")
        self.assertIn("contract_unmet", rc["secondary"])
        self.assertTrue(rc["consistent_with_next_action"])
        self.assertFalse(rc["arbitration_mismatch"])
        self.assertIn("P=40", rc["rationale"])
        self.assertGreaterEqual(len(rc["candidates"]), 3)

    def test_offline_recompute_and_achieved(self):
        _, r = _multi()
        rc = r.outcome.evidence["root_cause"]
        again = arbitrate(r.outcome.to_dict())
        self.assertEqual(again.digest, rc["digest"])
        self.assertEqual(again.primary, rc["primary"])
        a = _agent()
        _wire(a, ("导出成功",), ("完成", "导出成功"))
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        r2 = a.handle("导出报表")
        rc2 = r2.outcome.evidence["root_cause"]
        self.assertEqual(rc2["primary"], "achieved")
        self.assertEqual(rc2["candidates"], [])
        self.assertTrue(rc2["consistent_with_next_action"])

    def test_declarative_priority_and_export(self):
        self.assertEqual(report()["count"], 10)
        self.assertEqual([x[1] for x in TAXONOMY],
                         sorted(x[1] for x in TAXONOMY))
        self.assertTrue(any(x[0] == "scope_mismatch" for x in TAXONOMY))
        self.assertEqual(_agent().status()["experience"]
                         ["failure_taxonomy"]["count"], 10)
        fake = {"status": "partial",
                "evidence": {"effect": {}, "freshness": {}, "effort": {},
                             "drift": {}, "contract": {}},
                "next_best": {"source": "totally_wrong_source"}}
        m = arbitrate(fake)
        self.assertTrue(m.arbitration_mismatch)
        self.assertFalse(m.consistent_with_next_action)
        self.assertIn("分歧", m.rationale)


class T02_Scope(unittest.TestCase):
    def test_independent_state_machine(self):
        sc = ContractScope()
        self.assertEqual(sc.assess("导出报表", 0, "fp1").status, "unbound")
        sc.bind("导出报表", 0, "fp1")
        self.assertEqual(sc.assess("导出报表", 0, "fp1").status, "bound")
        v = sc.assess("改成点取消", 0, "fp1")
        self.assertEqual(v.status, "mismatch")
        self.assertIn("重新编译", v.remedy)
        self.assertTrue(v.digest)
        self.assertTrue(sc.assess("导出报表", 3, "fp1").epoch_advanced)
        self.assertTrue(sc.assess("导出报表", 0, "fp2").criteria_changed)
        self.assertEqual(criteria_digest([Criterion("ocr_contains", "完成")]),
                         criteria_digest([Criterion("ocr_contains", "完成")]))

    def test_unbound_default_compat(self):
        a = _agent()
        _wire(a, ("导出成功",), ("完成", "导出成功"))
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        r = a.handle("导出报表")
        self.assertEqual(r.outcome.status, "achieved")
        self.assertEqual(a.experience.check_scope("另一个目标")["status"],
                         "unbound")

    def test_old_ruler_does_not_judge_new_goal(self):
        a = _compiled()
        a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
        self.assertEqual(a.experience.contract.scope.status, "bound")
        v = a.experience.check_scope("改成点取消")
        self.assertEqual(v["status"], "mismatch")
        self.assertTrue(a.experience.contract.scope_mismatch)
        self.assertTrue(any(x["kind"] == "scope"
                            for x in a.experience.timeline.chain))
        r = a.handle("改成点取消")
        self.assertNotEqual(r.outcome.status, "achieved")
        # 链内 satisfied 仍如实为 True (上一目标确实达成过), 但不适用
        self.assertFalse(r.outcome.evidence["contract"]["applicable"])
        self.assertGreaterEqual(a.experience.contract.status()["scope_blocks"], 1)
        self.assertTrue(any(x.get("scope_mismatch")
                            for x in a.experience.contract.chain))
        self.assertEqual(r.outcome.next_best.source, "contract_scope")
        self.assertIn("重新编译", r.outcome.next_best.action)
        self.assertEqual(arbitrate(r.outcome).primary, "scope_mismatch")

    def test_auto_contract_refreshes_and_explicit_wins(self):
        a = _compiled()
        a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
        a.handle('查看日志，直到显示"完成"', auto_contract=True)
        self.assertEqual(a.experience.contract.scope.status, "bound")
        self.assertFalse(a.experience.contract.scope_mismatch)
        b = _agent()
        b.set_contract([Criterion("ocr_contains", "显式条件")])
        comp = b.experience.compile_and_set('自动编译，直到显示"完成"')
        self.assertFalse(comp["applied"])

    def test_package_status_and_invariants(self):
        a = _compiled()
        a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
        a.experience.check_scope("改成点取消")
        pkg = a.handoff()
        card = handoff.restore_readonly(pkg)
        self.assertIsNotNone(pkg.get("contract_scope"))
        self.assertIn("契约作用域", card["card"])
        self.assertEqual(a.status()["experience"]["contract_scope"]["status"],
                         "mismatch")
        inv = cli.check(pkg)
        self.assertEqual(inv.checks, 17)
        self.assertTrue(inv.ok)
        q = copy.deepcopy(pkg)
        q["outcomes"][-1]["evidence"]["root_cause"]["digest"] = "deadbeef"
        self.assertIn("I17_root_cause_digest_recomputable",
                      cli.check(q).violations)
        q2 = copy.deepcopy(pkg)
        for x in q2["contract"]["chain"]:
            x["scope_mismatch"] = True
        self.assertIn("I16_scope_mismatch_blocks_confirmation",
                      cli.check(q2).violations)


if __name__ == "__main__":
    unittest.main()
