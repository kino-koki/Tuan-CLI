# -*- coding: utf-8 -*-
"""v85 回归: 恢复动作后果账本 + 姿态恢复凭证。

锁死的真实缺口:
1. 采纳闭环只看"建议有没有被采纳 + status 有没有 achieved", 换了个
   动作但同一根因维度还挂着时抓不到 —— agent 继续在同一个坑里转。
2. PostureBudget.recover 只要 reason 非空就整窗清空、一步回 normal;
   哈希链只防"悄悄调回去", 不防"无证据调回去"。
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.posture_budget import PostureBudget
from tuan_cli.core.recovery_receipt import report, verify_recovery
from tuan_cli.tools.cua import cross_ledger_invariants as cli
from tuan_cli.tools.cua import handoff
from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.remedy_ledger import BLOCKER_SOURCE, RemedyLedger, blockers_of

FULL_EVIDENCE = {
    "audit_write_ok": True, "probe_ok": True, "guard_wired": True,
    "isolation_backend": "engine", "isolation_ok": True, "evidence_chain_ok": True,
    "audit_replay_count": 0, "audit_drop_count": 0,
    "freshness_state": "fresh", "perception_health_status": "healthy",
    "capability_status": "ready",
}


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _empty_channel_agent():
    a = _agent()
    a.perception.capture = lambda: Frame(b"F1", 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: []
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n",
         "done\n"])
    return a


def _card(fail=True, source="perception_health", action="修复 provider"):
    return {"status": "partial",
            "evidence": {"perception_health":
                         {"status": "failure" if fail else "healthy"},
                         "contract": {}, "freshness": {}, "drift": {},
                         "effort": {}, "effect": {}, "preflight": {},
                         "root_cause": {}},
            "next_best": ({"kind": "config", "action": action,
                           "source": source} if source else None)}


class T01_RemedyLedger(unittest.TestCase):
    def test_dimension_state_machine(self):
        r = RemedyLedger()
        v1 = r.note(_card())
        self.assertIn("channel_failure", v1.blockers)
        # 换动作, 同一维度还挂着 -> ineffective
        v2 = r.note(_card(source="safety_gate", action="observe"))
        self.assertEqual(v2.transitions.get("channel_failure"),
                         "persisting")
        self.assertIn("channel_failure", v2.ineffective)
        self.assertNotEqual(v2.advice_action, v1.advice_action)
        v3 = r.note(_card(fail=False, source=""))
        self.assertEqual(v3.transitions.get("channel_failure"), "resolved")
        self.assertFalse(v3.ineffective)
        self.assertTrue(r.verify()["ok"])
        self.assertEqual(len(BLOCKER_SOURCE), 7)
        self.assertEqual(blockers_of({"drift": {"suspect": True}}),
                         ("context_switch",))

    def test_peek_no_write_and_chain_tamper(self):
        r = RemedyLedger()
        r.note(_card())
        before = len(r.chain)
        tr, ineff = r.peek(_card(source="safety_gate", action="observe"))
        self.assertEqual(len(r.chain), before)
        self.assertEqual(tr.get("channel_failure"), "persisting")
        self.assertIn("channel_failure", ineff)
        q = copy.deepcopy(r.chain)
        q[0]["blockers"] = ["bogus_dim"]
        r2 = RemedyLedger(); r2.chain = q
        self.assertFalse(r2.verify()["ok"])

    def test_main_chain_escalation(self):
        a = _empty_channel_agent()
        r1 = a.handle("导出报表")
        r2 = a.handle("再试一次")
        self.assertGreaterEqual(
            a.experience.remedy.report()["stats"]["ineffective"], 1)
        self.assertEqual(r2.outcome.next_best.source, "remedy_ledger")
        self.assertIn("恢复动作未解除根因", r2.outcome.next_best.action)
        self.assertEqual(r2.outcome.evidence["root_cause"]["primary"],
                         "ineffective_remedy")
        self.assertTrue(r2.outcome.evidence["root_cause"][
            "consistent_with_next_action"])
        self.assertIn("remedy", r1.outcome.evidence)

    def test_exports_and_i22(self):
        a = _empty_channel_agent()
        a.handle("导出报表")
        a.handle("再试一次")
        pkg = a.handoff()
        self.assertTrue(pkg["remedy"]["verify"]["ok"])
        self.assertIn("恢复后果对账",
                      handoff.restore_readonly(pkg)["card"])
        self.assertIn("remedy", a.status()["experience"])
        self.assertEqual(cli.check(pkg).checks, 22)
        q = copy.deepcopy(pkg)
        q["remedy"]["chain"][-1]["blockers"] = ["bogus_dim"]
        self.assertIn("I22_remedy_ledger_recomputable",
                      cli.check(q).violations)


class T02_RecoveryReceipt(unittest.TestCase):
    def test_rules_missing_unknown_granted(self):
        ev = {"audit_write_ok": True, "guard_wired": True}
        miss = verify_recovery(["audit_write_failed", "guard_unwired",
                                "isolation_degraded"], ev,
                               reviewer="kino-koki")
        self.assertFalse(miss.granted)
        self.assertTrue(miss.missing)
        unk = verify_recovery(["never_seen_signal"], ev,
                              reviewer="kino-koki")
        self.assertFalse(unk.granted)
        self.assertEqual(unk.unknown, ("never_seen_signal",))
        good = verify_recovery(["audit_write_failed", "guard_unwired"],
                               ev, reviewer="kino-koki", reason="复核")
        self.assertTrue(good.granted)
        self.assertIsNotNone(good.receipt)
        self.assertEqual(len(good.receipt.digest), 16)
        again = verify_recovery(["audit_write_failed", "guard_unwired"],
                                ev, reviewer="kino-koki", reason="复核")
        self.assertEqual(good.receipt.digest, again.receipt.digest)
        self.assertGreaterEqual(report()["rules"], 10)

    def test_unverified_recovery_does_not_reach_normal(self):
        b = PostureBudget(degraded_at=4.0, fail_closed_at=9.0,
                          window_s=600.0, clock=lambda: 0.0)
        b.observe("audit_write_failed", now=1.0)
        b.observe("guard_unwired", now=1.5)
        b.observe("isolation_degraded", now=2.0)
        self.assertEqual(b.posture, "fail_closed")
        got = b.recover(reason="看起来好了", reviewer="kino-koki",
                        now=3.0)
        self.assertEqual(got, "degraded")
        self.assertFalse(b.gate(is_benign=False, now=4.0).allowed)
        self.assertTrue(any(x["kind"] == "unverified_recovery"
                            for x in b.chain()))
        self.assertTrue(b.verify_chain()["ok"])

    def test_evidenced_recovery_and_gate_passthrough(self):
        b = PostureBudget(degraded_at=4.0, fail_closed_at=9.0,
                          window_s=600.0, clock=lambda: 0.0)
        b.observe("audit_write_failed", now=1.0)
        b.observe("guard_unwired", now=1.5)
        got = b.recover(reason="逐项复核", reviewer="kino-koki",
                        evidence=FULL_EVIDENCE, now=3.0)
        self.assertEqual(got, "normal")
        self.assertTrue(any("receipt=" in x["detail"]
                            for x in b.chain() if x["kind"] == "recovery"))
        g = ExecutionGate("s", workspace="")
        g.observe_bleed("audit_write_failed")
        g.observe_bleed("guard_unwired")
        # v86: ExecutionGate 注入真实探针, 口头复核也能拿到自动采集的
        # 真证据; 关键是凭证一次性消费, 同一窗口不得重放。
        ap = g.authorize_recovery(
            reviewer="kino-koki",
            grant=g.delegation_root(("posture_recovery",)))
        self.assertEqual(g.recover(reason="口头复核",
                                   reviewer="kino-koki",
                                   approval=ap), "normal")
        self.assertEqual(g.receipt_ledger.stats["granted"], 1)
        self.assertTrue(g.posture.last_attestation.sources[
            "audit_write_ok"].startswith("runtime_posture."))
        ap2 = g.authorize_recovery(
            reviewer="kino-koki",
            grant=g.delegation_root(("posture_recovery",)))
        self.assertEqual(g.recover(reason="逐项复核",
                                   reviewer="kino-koki",
                                   evidence=FULL_EVIDENCE,
                                   approval=ap2), "normal")
        self.assertTrue(g.receipt_ledger.verify()["ok"])


if __name__ == "__main__":
    unittest.main()
