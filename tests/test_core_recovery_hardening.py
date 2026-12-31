# -*- coding: utf-8 -*-
"""v86 回归: 恢复证据自动采集 + 凭证防重放。

锁死的真实缺口:
1. v85 的 verify_recovery 只校验调用方**如实提供**的证据结构;
   把 "写一句 reason" 换成 "填一串 True" 门槛提高了, 但证据来源
   仍然没有任何核验 —— 构造 {"audit_write_ok": True, ...} 就能
   摘掉全部制动器。且 isolation_degraded 规则里的 ("engine","process")
   与 pick_backend 的真实返回名不符, 健康环境会被误判证据不齐。
2. verify_recovery 是纯函数, 同一份 evidence + reviewer 反复调用永远
   granted; 旧凭证可重放到新的失血窗口。
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core import runtime_posture as rp
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.posture_budget import PostureBudget
from tuan_cli.core.receipt_ledger import (ReceiptLedger, attest_recovery,
                                          report, window_nonce)
from tuan_cli.core.recovery_probe import AUTOMATED_FIELDS, RecoveryProbe
from tuan_cli.core.recovery_receipt import EVIDENCE_RULES, verify_recovery

CALLER = {"probe_ok": True, "freshness_state": "fresh",
          "perception_health_status": "healthy",
          "capability_status": "ready"}
FULL = {"audit_write_ok": True, "probe_ok": True, "guard_wired": True,
        "evidence_chain_ok": True, "isolation_ok": True,
        "isolation_backend": "engine", "audit_replay_count": 0,
        "audit_drop_count": 0, "freshness_state": "fresh",
        "perception_health_status": "healthy",
        "capability_status": "ready"}


class T01_Probe(unittest.TestCase):
    def test_automated_fields_from_real_sensors(self):
        p = RecoveryProbe(chain_ok=lambda: True, guard_ok=lambda: True)
        s = p.collect(caller_evidence=CALLER)
        self.assertEqual(s.sources["audit_write_ok"],
                         "runtime_posture.audit_failures")
        self.assertEqual(s.sources["isolation_ok"],
                         "runtime_posture.effective_isolation_backend")
        self.assertEqual(s.sources["evidence_chain_ok"], "dossier.verify")
        self.assertEqual(s.sources["probe_ok"], "caller_supplied")
        # v98: 新增 sink_clearance_ok 自动字段 (证据 sink 解除凭证)
        self.assertEqual(len(AUTOMATED_FIELDS), 7)
        self.assertIn("sink_clearance_ok", AUTOMATED_FIELDS)
        self.assertEqual(EVIDENCE_RULES["isolation_degraded"],
                         ("isolation_ok", True))
        self.assertTrue(s.digest)
        self.assertEqual(
            p.collect(caller_evidence=CALLER).digest, s.digest)

    def test_cannot_spoof_automated_field(self):
        orig = rp.audit_failures
        rp.audit_failures = lambda: 7
        probe = RecoveryProbe()
        try:
            s = probe.collect(
                caller_evidence={"audit_write_ok": True,
                                 "guard_wired": True,
                                 "freshness_state": "fresh"})
        finally:
            rp.audit_failures = orig
        self.assertIs(s.evidence["audit_write_ok"], False)
        self.assertEqual(s.override_rejected,
                         ("audit_write_ok", "guard_wired"))
        self.assertNotIn("guard_wired", s.evidence)
        self.assertIn("guard_wired", s.unavailable)
        self.assertEqual(s.sources["freshness_state"], "caller_supplied")
        self.assertEqual(probe.report()["stats"]["collects"], 1)
        self.assertEqual(probe.report()["stats"]["override_rejected"], 2)

    def test_unavailable_not_faked_healthy(self):
        p = RecoveryProbe()
        s = p.collect(caller_evidence=CALLER)
        self.assertIn("evidence_chain_ok", s.unavailable)
        self.assertIn("guard_wired", s.unavailable)
        kinds = ["audit_write_failed", "guard_unwired",
                 "evidence_chain_broken"]
        a = attest_recovery(kinds, reviewer="kino-koki", probe=p,
                            caller_evidence=CALLER)
        self.assertFalse(a.granted)
        self.assertTrue(a.missing)
        self.assertTrue(a.unavailable)


class T02_Replay(unittest.TestCase):
    def test_nonce_stable_and_replay_rejected(self):
        ev = [{"kind": "audit_write_failed", "at": 1.0,
               "weight": 3.0, "detail": ""}]
        nonce = window_nonce(ev)
        self.assertEqual(nonce, window_nonce(ev))
        self.assertNotEqual(nonce, window_nonce(
            [{"kind": "audit_write_failed", "at": 9.0,
              "weight": 3.0, "detail": ""}]))
        p = RecoveryProbe(chain_ok=lambda: True, guard_ok=lambda: True)
        led = ReceiptLedger()
        kw = dict(reviewer="kino-koki", reason="复核", probe=p,
                  caller_evidence=CALLER, nonce=nonce, ledger=led)
        a1 = attest_recovery(["audit_write_failed"], **kw)
        a2 = attest_recovery(["audit_write_failed"], **kw)
        self.assertTrue(a1.granted and not a1.replay)
        self.assertTrue(a2.replay and not a2.granted)
        self.assertTrue(a1.sources)
        self.assertEqual(a1.receipt_digest, a2.receipt_digest)
        self.assertTrue(led.verify()["ok"])
        self.assertEqual(led.stats["granted"], 1)
        self.assertEqual(led.stats["replay"], 1)
        self.assertEqual(report()["name"], "recovery_attestation")

    def test_new_window_allows_new_receipt(self):
        p = RecoveryProbe(chain_ok=lambda: True, guard_ok=lambda: True)
        led = ReceiptLedger()
        base = dict(reviewer="kino-koki", probe=p,
                    caller_evidence=CALLER, ledger=led)
        e1 = [{"kind": "audit_write_failed", "at": 1.0,
               "weight": 3.0, "detail": ""}]
        e2 = [{"kind": "audit_write_failed", "at": 9.0,
               "weight": 3.0, "detail": ""}]
        a1 = attest_recovery(["audit_write_failed"], reason="复核1",
                             nonce=window_nonce(e1), **base)
        a2 = attest_recovery(["audit_write_failed"], reason="复核2",
                             nonce=window_nonce(e2), **base)
        self.assertTrue(a1.granted and a2.granted)
        self.assertEqual(led.stats["granted"], 2)
        self.assertTrue(led.verify()["ok"])

    def test_chain_tamper_red(self):
        led = ReceiptLedger()
        led.consume("abc", nonce="n1", bleed_kinds=["x"])
        self.assertTrue(led.verify()["ok"])
        q = copy.deepcopy(led.chain)
        q[0]["receipt_digest"] = "deadbeef"
        led2 = ReceiptLedger(); led2.chain = q
        self.assertFalse(led2.verify()["ok"])
        q2 = copy.deepcopy(led.chain)
        q2[0]["seq"] = 99
        led3 = ReceiptLedger(); led3.chain = q2
        self.assertFalse(led3.verify()["ok"])


class T03_MainChain(unittest.TestCase):
    def test_probe_and_ledger_injected(self):
        g = ExecutionGate("s", workspace="")
        self.assertIsNotNone(g.posture.probe)
        self.assertIsNotNone(g.posture.ledger)
        self.assertIsNotNone(g.recovery_probe)
        self.assertIsNotNone(g.receipt_ledger)

    def test_gate_recover_uses_real_probe_and_replay_guard(self):
        g = ExecutionGate("s", workspace="")
        g.observe_bleed("audit_write_failed")
        ap1 = g.authorize_recovery(
            reviewer="kino-koki",
            grant=g.delegation_root(("posture_recovery",)))
        first = g.recover(reason="逐项复核", reviewer="kino-koki",
                          evidence=FULL, approval=ap1)
        a = g.posture.last_attestation
        self.assertEqual(first, "normal")
        self.assertTrue(a.granted)
        self.assertTrue(a.sources["audit_write_ok"].startswith(
            "runtime_posture."))
        self.assertIn("audit_write_ok", a.override_rejected)
        rec = [x for x in g.dossier.records() if x.kind == "recovery"]
        self.assertTrue(rec[-1].payload["sources"])
        self.assertTrue(rec[-1].payload["granted"])
        self.assertTrue(g.receipt_ledger.verify()["ok"])
        self.assertTrue(g.posture.verify_chain()["ok"])
        self.assertTrue(any("receipt=" in x["detail"]
                            for x in g.posture.chain()
                            if x["kind"] == "recovery"))
        # 新窗口允许新凭证, 不是永久拉黑
        g.observe_bleed("audit_write_failed")
        ap2 = g.authorize_recovery(
            reviewer="kino-koki",
            grant=g.delegation_root(("posture_recovery",)))
        second = g.recover(reason="再来一次", reviewer="kino-koki",
                           evidence=FULL, approval=ap2)
        self.assertEqual(second, "normal")
        self.assertEqual(g.receipt_ledger.stats["granted"], 2)

    def test_no_probe_backward_compatible(self):
        b = PostureBudget(clock=lambda: 0.0)
        b.observe("audit_write_failed", now=1.0)
        self.assertEqual(b.recover(reason="复核", reviewer="kino-koki",
                                   evidence=FULL), "normal")
        # 同一窗口内再次调用不会因重放被拒 (无账本时保持 v85 行为)
        self.assertEqual(b.recover(reason="复核", reviewer="kino-koki",
                                   evidence=FULL), "normal")
        self.assertIsNone(b.ledger)
        self.assertIsNotNone(b.last_attestation)
        self.assertTrue(verify_recovery(["audit_write_failed"], FULL,
                                       reviewer="x").granted)


if __name__ == "__main__":
    unittest.main()
