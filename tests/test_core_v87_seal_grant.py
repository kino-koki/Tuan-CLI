# -*- coding: utf-8 -*-
"""v87 回归: 会话终态封存 + 授权-执行因果对账。

锁死的真实缺口:
1. PostureBudget 诚实边界写着"重启前的失血证据仍在审计链里", 但
   _events / _chain / dossier / receipt ledger 全是进程内 list ——
   重启后既没证据也没"上次是 fail_closed"的痕迹, 制动器被一次
   重启无声清零。
2. DecisionDossier 只校验链内因果 (decision→effect), 没人把
   "闸门允许过的决策集合"和"真实 dispatch 的工具序列"做集合对账;
   绕过 before_tool 直接 dispatch 时链内哈希依然全部自洽。
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.grant_dispatch import (denied_tools, reconcile,
                                          verify_reconciliation)
from tuan_cli.core.posture_budget import BLEED_WEIGHTS
from tuan_cli.core.session_seal import report, restore_gate, seal_gate, verify_seal

CTX = types.SimpleNamespace(session_id="s", workspace="", diagnostic=False)


def _escalated():
    g = ExecutionGate("s", workspace="")
    g.before_tool("probe", "{}", CTX)
    for k in ("audit_write_failed", "guard_unwired",
              "isolation_degraded", "evidence_chain_broken"):
        g.observe_bleed(k)
    return g


class T01_SessionSeal(unittest.TestCase):
    def test_seal_and_verify(self):
        g = _escalated()
        out = seal_gate(g, created_at=100.0)
        self.assertTrue(out["ok"])
        s = out["seal"]
        c = verify_seal(s)
        self.assertTrue(c.ok)
        self.assertEqual(c.posture, "fail_closed")
        self.assertEqual(c.events, 4)
        self.assertEqual(len(c.digest), 16)
        self.assertEqual(report()["version"], 2)
        self.assertIn("seal_corrupt", BLEED_WEIGHTS)

    def test_tamper_and_unknown_fields_red(self):
        g = _escalated()
        s = seal_gate(g, created_at=100.0)["seal"]
        for mut in (lambda q: q.__setitem__("posture", "normal"),
                    lambda q: q.__setitem__("score", 0),
                    lambda q: q.__setitem__("bogus_field", 1),
                    lambda q: q["bleed_events"].__setitem__(
                        0, {"kind": "x"})):
            q = copy.deepcopy(s)
            mut(q)
            self.assertFalse(verify_seal(q).ok)
        self.assertFalse(verify_seal(None).ok)
        self.assertFalse(verify_seal("not a dict").ok)

    def test_broken_chain_refuses_seal(self):
        g = _escalated()
        saved = list(g.posture._chain)  # noqa: SLF001 - 变异负例
        g.posture._chain[-1]["digest"] = "deadbeef"  # noqa: SLF001
        out = seal_gate(g, created_at=100.0)
        self.assertFalse(out["ok"])
        self.assertIn("chain not verifiable", out["reason"])
        g.posture._chain = saved  # noqa: SLF001

    def test_restart_carries_posture(self):
        g = _escalated()
        s = seal_gate(g, created_at=100.0)["seal"]
        g2 = ExecutionGate("s2", workspace="")
        r = restore_gate(s, g2)
        self.assertTrue(r["restored"])
        self.assertEqual(r["posture"], "fail_closed")
        self.assertEqual(r["events"], 4)
        self.assertEqual(g2.posture.posture, "fail_closed")
        self.assertGreater(g2.posture.score(), 0)
        self.assertFalse(g2.posture.gate(is_benign=False).allowed)
        self.assertTrue(g2.posture.verify_chain()["ok"])
        self.assertTrue(g2.verify()["ok"])

    def test_corrupt_seal_bleeds_not_healthy(self):
        g = _escalated()
        s = seal_gate(g, created_at=100.0)["seal"]
        bad = copy.deepcopy(s)
        bad["digest"] = "deadbeef"
        g2 = ExecutionGate("s2", workspace="")
        r = restore_gate(bad, g2)
        self.assertFalse(r["ok"])
        self.assertFalse(r["restored"])
        self.assertEqual(g2.posture.posture, "degraded")
        kinds = [x.kind for x in g2.dossier.records()
                 if x.kind == "posture_change"]
        self.assertTrue(any("seal_corrupt" in str(x.payload)
                            for x in g2.dossier.records()
                            if x.kind == "posture_change"))
        self.assertTrue(kinds)
        self.assertTrue(g2.posture.verify_chain()["ok"])

    def test_explicit_path_atomic_write(self):
        g = _escalated()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sub", "seal.json")
            out = seal_gate(g, path=p, created_at=100.0)
            self.assertEqual(out.get("path"), os.path.abspath(p))
            with open(p, encoding="utf-8") as fh:
                self.assertTrue(verify_seal(json.load(fh)).ok)


class T02_GrantDispatch(unittest.TestCase):
    def setUp(self):
        self.g = _escalated()
        self.recs = self.g.dossier.records()
        # 追加一条明确 deny (工具在外部真值里出现也不算绕行)
        self.g.dossier.append("decision", tool="write",
                              payload={"allowed": False,
                                       "reason": "test deny"})
        self.recs = self.g.dossier.records()

    def test_clean_and_deny_exclusion(self):
        self.assertEqual(denied_tools(self.recs), {"write"})
        r = reconcile(self.recs, ["probe", "write"],
                      internal_dispatches=["probe"], external=True)
        self.assertTrue(r.ok)
        self.assertEqual(r.state, "consistent")
        self.assertEqual(r.dispatches, ("probe",))
        self.assertEqual(r.matched, 1)
        self.assertTrue(r.external)

    def test_ungranted_order_duplicate_after(self):
        kw = dict(internal_dispatches=["probe"], external=True)
        rogue = reconcile(self.recs, ["probe", "curl"], **kw)
        self.assertFalse(rogue.ok)
        self.assertIn("curl", rogue.ungranted_dispatch)
        after = reconcile(self.recs, ["probe"],
                          internal_dispatches=[], external=True)
        self.assertFalse(after.ok)
        self.assertIn("probe", after.after_unobserved)
        dup = reconcile(self.recs, ["probe", "probe"], **kw)
        self.assertFalse(dup.ok)
        self.assertIn("probe", dup.duplicate_dispatch)

    def test_digest_recomputable_and_verify(self):
        kw = dict(internal_dispatches=["probe"], external=True)
        r = reconcile(self.recs, ["probe"], **kw)
        self.assertEqual(r.digest, reconcile(self.recs, ["probe"], **kw).digest)
        c = r.to_dict()
        self.assertTrue(verify_reconciliation(
            self.recs, ["probe"], c, **kw)["ok"])
        c["digest"] = "deadbeef"
        self.assertFalse(verify_reconciliation(
            self.recs, ["probe"], c, **kw)["ok"])
        c2 = r.to_dict()
        c2["matched"] = 99
        self.assertFalse(verify_reconciliation(
            self.recs, ["probe"], c2, **kw)["ok"])
        internal_only = reconcile(self.recs, ["probe"])
        self.assertFalse(internal_only.external)
        self.assertEqual(internal_only.after_unobserved, ())

    def test_gate_reconcile_feeds_bleed(self):
        g = ExecutionGate("r", workspace="")
        g.before_tool("probe", "{}", CTX)
        ok = g.reconcile_dispatches(["probe"], external=True)
        # 没有 after_tool 回执 -> 回执缺失判红, 并喂回姿态预算
        self.assertFalse(ok["ok"])
        self.assertIn("probe", ok["after_unobserved"])
        self.assertIn("grant_dispatch_gap", BLEED_WEIGHTS)
        self.assertTrue(any("grant_dispatch_gap" in str(x.payload)
                            for x in g.dossier.records()
                            if x.kind == "posture_change"))


if __name__ == "__main__":
    unittest.main()
