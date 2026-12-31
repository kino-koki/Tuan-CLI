# -*- coding: utf-8 -*-
"""v103 回归: 封条声明全集与运行时守卫同源 (AG06)。

v102 留下来的真实缺口（实测复现，"声明了却没人每轮看"）::

    s = seal_gate(g)                 # chain_verdicts 声明 10 条链 ok
    g2 = ExecutionGate(...); g2.restore_from_seal(s)
    g2.clock_guard.chain.append({"bogus": True})
    ag.assess(g2)["ok"]             # -> True (AG01-AG05 全绿)
    rf_assess(_fidelity_seal, snapshot_gate(g2))["ok"]   # -> True
    audit_chain_verdicts(s["chain_verdicts"], g2)["ok"]  # -> False
    g2.before_tool("read_file", ...)    # -> gate allow

封条声明 10 条链"封存时可复核"，但 AG01–AG05 每轮只覆盖
recovery/registry/clearance/ledgers 几条；v97 的 RF 组也没有对应
不变量（只在 restore 那一刻落地复核一次）。clock / arguments /
write_receipts 是**声明了却没人每轮看**的链，离线 audit 判红、
运行态却放行，三层各说各话。

修法：``session_seal.chain_health()`` 对 ``_CHAIN_VERIFY`` 全集逐条
``_chain_ok``，与 ``verdicts_from_gate`` / ``audit_chain_verdicts`` /
AG06 共用同一真源；AG06 把全集接进每轮守卫（发现轮 deny + 失血），
不改既有判据字符串。``verify_report`` 增加同源摘要复核，防随包结论
被改写。
"""
from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core import authority_guard as ag
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.restore_fidelity import assess as rf_assess
from tuan_cli.core.restore_fidelity import snapshot_gate
from tuan_cli.core.session_seal import (
    _CHAIN_VERIFY, audit_chain_verdicts, chain_health, seal_gate,
    verdicts_from_gate, verify_seal)


def _ctx(sid: str) -> Any:
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _bled(tag: str) -> ExecutionGate:
    g = ExecutionGate(tag, workspace="")
    g.observe_bleed("guard_unwired", detail="probe")
    return g


def _tools(g: ExecutionGate, sid: str) -> list[Any]:
    return [g.before_tool(x, "{}", _ctx(sid))
            for x in ("read_file", "git_status", "doctor")]


def _break(g: ExecutionGate, name: str) -> None:
    attr = {"clock": "clock_guard", "arguments": "arguments",
            "write_receipts": "write_receipts",
            "ledgers": "ledgers"}[name]
    getattr(g, attr).chain.append({"bogus": True})


class T01_Wiring(unittest.TestCase):
    def test_rules_and_verifier_set(self):
        self.assertEqual(len(ag.report()["rules"]), 6)
        self.assertEqual(ag.report()["rules"][-1]["id"], "AG06")
        self.assertEqual(len(_CHAIN_VERIFY), 10)

    def test_healthy_and_same_source(self):
        g = _bled("s-t01")
        h = chain_health(g)
        v = verdicts_from_gate(g)
        self.assertTrue(h["ok"] and not h["bad"])
        self.assertEqual(h["count"], 10)
        for name in v["chains"]:
            self.assertEqual(v["chains"][name]["ok"],
                             bool(h["chains"][name]), name)
            self.assertTrue(v["chains"][name]["verifiable"], name)
        s = seal_gate(g, created_at=100.0)["seal"]
        self.assertTrue(verify_seal(s).ok)
        self.assertEqual(verify_seal(s).chain_verdicts, 10)
        for name, row in s["chain_verdicts"]["chains"].items():
            self.assertEqual(row["ok"], bool(h["chains"][name]), name)


class T02_MainChain(unittest.TestCase):
    def test_clean_runtime_allows(self):
        g = _bled("s-t02")
        a = ag.assess(g)
        self.assertTrue(a["ok"] and not a["gap"])
        self.assertTrue(all(a["checks"].values()))
        self.assertEqual(a["chain_health_count"], 10)
        self.assertTrue(ag.verify_report(a, g)["ok"])
        for d in _tools(g, "s-t02"):
            self.assertTrue(d.allowed)
            self.assertEqual(d.reason, "gate allow")

    def test_unwatched_chains_red(self):
        s = seal_gate(_bled("s-t03s"), created_at=100.0)["seal"]
        for name in ("clock", "arguments", "write_receipts"):
            g = _bled("s-t03-" + name)
            _break(g, name)
            a = ag.assess(g)
            self.assertFalse(a["ok"] and not a["gap"], name)
            self.assertFalse(a["checks"]["AG06"], name)
            self.assertEqual(a["chain_health_bad"], [name], name)
            self.assertFalse(audit_chain_verdicts(
                s["chain_verdicts"], g)["ok"], name)
            self.assertFalse(seal_gate(g, created_at=101.0)["ok"], name)
            self.assertTrue(all(not x.allowed
                                for x in _tools(g, "s-t03-" + name)), name)

    def test_three_layer_same_source(self):
        s = seal_gate(_bled("s-t04s"), created_at=100.0)["seal"]
        g = ExecutionGate("s-t04", workspace="")
        g.restore_from_seal(s)
        self.assertIsNotNone(g._fidelity_seal)  # noqa: SLF001
        _break(g, "arguments")
        a = ag.assess(g)
        self.assertFalse(a["ok"] and not a["gap"])
        self.assertFalse(a["checks"]["AG06"])
        self.assertIn("arguments", a["chain_health_bad"])
        self.assertFalse(audit_chain_verdicts(
            s["chain_verdicts"], g)["ok"])
        # v97 RF 组仍全绿: 如实记录它不覆盖此维度
        f = rf_assess(g._fidelity_seal,  # noqa: SLF001
                      snapshot_gate(g))
        self.assertTrue(f["ok"])
        self.assertTrue(all(not x.allowed for x in _tools(g, "s-t04")))
        for _ in range(3):
            self.assertFalse(g.before_tool("read_file", "{}",
                                           _ctx("s-t04")).allowed)


class T03_Negatives(unittest.TestCase):
    def test_report_claim_tamper(self):
        g = _bled("s-t05")
        a = ag.assess(g)
        self.assertTrue(ag.verify_report(a, g)["ok"])
        forged = dict(a); forged["chain_health_bad"] = ["clock"]
        self.assertFalse(ag.verify_report(forged, g)["ok"])
        forged2 = dict(a); forged2["gap"] = True
        self.assertFalse(ag.verify_report(forged2, g)["ok"])
        forged3 = dict(a); forged3["chain_health_ok"] = False
        self.assertFalse(ag.verify_report(forged3, g)["ok"])

    def test_health_claim_cannot_wash(self):
        g = _bled("s-t06")
        _break(g, "clock")
        h = chain_health(g)
        self.assertFalse(h["ok"] and not h["bad"])
        self.assertIn("clock", h["bad"])
        forged = dict(h); forged["ok"] = True; forged["bad"] = []
        a = ag.assess(g)
        self.assertFalse(a["ok"])
        self.assertIn("clock", a["chain_health_bad"])
        self.assertEqual(forged["bad"], [])

    def test_no_recovery_skipped(self):
        g = ExecutionGate("s-t07", workspace="")
        a = ag.assess(g)
        self.assertTrue(a["skipped"] and not a["gap"])
        self.assertTrue(a["checks"]["AG06"])
        self.assertTrue(all(x.allowed for x in _tools(g, "s-t07")))

    def test_v95_lost_chain_ok(self):
        g = _bled("s-t08")
        g.write_receipts.note_sink_failure("v103-probe")
        h = chain_health(g)
        self.assertTrue(h["chains"]["write_receipts"])
        self.assertNotIn("write_receipts", h["bad"])
        self.assertTrue(ag.assess(g)["checks"]["AG06"])

    def test_legitimate_reapproval_ok(self):
        from tuan_cli.core.recovery_authority import CAPABILITY
        g = ExecutionGate("s-t09", workspace="")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"):
            g.observe_bleed(k, detail="probe")
        ap = g.authorize_recovery(
            reviewer="ops", grant=g.delegation_root((CAPABILITY,)))
        g.recover(reason="逐项复核", reviewer="ops", approval=ap)
        s = seal_gate(g, created_at=100.0)
        self.assertTrue(s["ok"])
        a = ag.assess(g)
        self.assertTrue(a["ok"] and not a["gap"])
        self.assertTrue(a["checks"]["AG06"])
        self.assertTrue(g.before_tool("read_file", "{}",
                                      _ctx("s-t09")).allowed)


if __name__ == "__main__":
    unittest.main()
