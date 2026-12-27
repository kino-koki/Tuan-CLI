# -*- coding: utf-8 -*-
"""v102 回归: 封条链健康声明 + 运行时守卫 AG04/AG05。

锁死两个同一类的真实缺口（实测复现，"声称完整、实际有链坏了没人看"）：

1. **封条侧**：v101 新注册的两条链没进 ``seal_gate`` 的坏链复核字典，
   v91 ``ledger_manifest`` 只封 head/count 不带链的 verify 结论：

       g.recovery_approvals.chain[-1]["reviewer"] = "attacker"
       seal_gate(g)     # -> ok=True, verify_seal 全绿 (坏链被包装成完整封条)

2. **运行态侧**：v101 的 AG01–AG03 只看恢复审批消费链：

       g.sink_clearance.chain[-1]["reviewer"] = ""
       ag.assess(g)     # -> ok=True, 三个 benign 全 gate allow

修法：``chain_verdicts`` 逐条声明每条被复核链当时可复核（manifest 全集
+ ``ledgers`` / ``adjudication``），自带 digest、覆盖集合绑定 manifest、
``verify_seal`` 校验、``restore_gate`` 落地复核并喂
``seal_chain_verdict_gap`` 失血；``authority_guard`` 扩到
AG04（clearance 链）/ AG05（纪元链）。
"""
from __future__ import annotations

import copy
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
from tuan_cli.core.posture_budget import BLEED_WEIGHTS
from tuan_cli.core.recovery_authority import CAPABILITY
from tuan_cli.core.session_seal import (
    _sha, audit_chain_verdicts, seal_gate, verify_seal,
    verify_verdict_claim)


def _ctx(sid: str) -> Any:
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _healthy(tag: str) -> ExecutionGate:
    g = ExecutionGate(tag, workspace="")
    for k in ("audit_write_failed", "isolation_degraded",
              "guard_unwired"):
        g.observe_bleed(k, detail="probe")
    ap = g.authorize_recovery(
        reviewer="ops", grant=g.delegation_root((CAPABILITY,)))
    g.recover(reason="逐项复核", reviewer="ops", approval=ap)
    return g


def _seal(g: ExecutionGate, created_at: float = 100.0) -> dict[str, Any]:
    out = seal_gate(g, created_at=created_at)
    assert out["ok"], out.get("reason")
    return dict(out["seal"])


def _rehash(q: dict[str, Any]) -> None:
    q["digest"] = _sha({k: v for k, v in q.items() if k != "digest"})


def _with_clearance(g: ExecutionGate) -> ExecutionGate:
    """制造一次真实 sink 失败并取得有效 clearance 凭证。"""
    d = g.dossier
    orig = d.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink down")
        return orig(kind, **kw)

    d.append = boom
    g.before_tool("probe", "{}", _ctx(g.session_id))
    g.after_tool("probe", "OK")
    d.append = orig
    cap = g.authorize_clearance(
        reviewer="ops",
        grant=g.delegation_root(("sink_clearance",)))
    cl = g.clear_sink_failure(reviewer="ops", approval=cap)
    assert cl["ok"]
    return g


class T01_Wiring(unittest.TestCase):
    def test_rules_and_weight(self):
        self.assertEqual(len(ag.report()["rules"]), 5)
        self.assertIn("seal_chain_verdict_gap", BLEED_WEIGHTS)

    def test_healthy_seal_verdicts(self):
        g = _healthy("s-t01")
        s = _seal(g)
        c = verify_seal(s)
        self.assertTrue(c.ok, c.problems)
        self.assertEqual(c.chain_verdicts, 10)
        self.assertFalse(c.legacy_no_chain_verdicts)
        rows = s["chain_verdicts"]["chains"]
        self.assertEqual(set(rows),
                         set(s["ledger_manifest"]["chains"])
                         | {"ledgers", "adjudication"})
        self.assertTrue(all(x["ok"] and x["verifiable"]
                            for x in rows.values()))
        self.assertEqual(
            s["chain_verdicts"]["digest"],
            _sha({"chains": rows})[:16])


class T02_MainChain(unittest.TestCase):
    def test_clean_restore_lands_verdicts(self):
        s = _seal(_healthy("s-t02"))
        g = ExecutionGate("s-t02b", workspace="")
        r = g.restore_from_seal(s)
        self.assertTrue(r["ok"])
        self.assertEqual(r["chain_verdicts"], 10)
        self.assertTrue(r["chain_verdict_audit"]["ok"])
        self.assertFalse(r["legacy_no_chain_verdicts"])
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("s-t02b"))
            self.assertTrue(d.allowed, tool)
            self.assertEqual(d.reason, "gate allow")

    def test_broken_recovery_approvals_refuses_seal(self):
        g = _healthy("s-t03")
        g.recovery_approvals.chain[-1]["reviewer"] = "attacker"
        out = seal_gate(g, created_at=101.0)
        self.assertFalse(out["ok"])
        self.assertIn("recovery_approvals", out["reason"])

    def test_broken_clearance_refuses_seal_and_brakes(self):
        g = _with_clearance(_healthy("s-t04"))
        g.sink_clearance.chain[-1]["reviewer"] = ""
        out = seal_gate(g, created_at=102.0)
        self.assertFalse(out["ok"])
        self.assertIn("sink_clearance", out["reason"])
        a = ag.assess(g)
        self.assertFalse(a["ok"] and not a["gap"])
        self.assertFalse(a["checks"]["AG04"])
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("s-t04"))
            self.assertFalse(d.allowed)
            self.assertIn("恢复审批锚失效", d.reason)

    def test_epoch_chain_red_and_restore_audit(self):
        s = _seal(_healthy("s-t05"))
        g = ExecutionGate("s-t05b", workspace="")
        g.ledgers.chain.append({"bogus": True})
        a = ag.assess(g)
        self.assertFalse(a["ok"] and not a["gap"])
        self.assertFalse(a["checks"]["AG05"])
        self.assertFalse(g.before_tool("read_file", "{}",
                                       _ctx("s-t05b")).allowed)
        # 另起一个同样被改坏的 gate 做落地复核: 上面那次 deny 已经
        # 把姿态推到 fail_closed, 再 restore normal 封条会被 v92 单调
        # 守卫拦下 (与 v102 无关的既有语义)。
        g2 = ExecutionGate("s-t05c", workspace="")
        g2.ledgers.chain.append({"bogus": True})
        r = g2.restore_from_seal(s)
        self.assertFalse(r["chain_verdict_audit"]["ok"])
        self.assertTrue(any("ledgers" in x
                            for x in r["chain_verdict_audit"]["problems"]))
        self.assertTrue(any(e.kind == "seal_chain_verdict_gap"
                            for e in g2.posture.events()))


class T03_Negatives(unittest.TestCase):
    def test_verdict_tamper_matrix(self):
        s = _seal(_healthy("s-t06"))

        def mutated(fn: Any) -> bool:
            q = copy.deepcopy(s)
            fn(q)
            if isinstance(q.get("chain_verdicts"), dict) and \
                    isinstance(q["chain_verdicts"].get("chains"), dict):
                q["chain_verdicts"]["digest"] = _sha(
                    {"chains": q["chain_verdicts"]["chains"]})[:16]
            _rehash(q)
            return not verify_seal(q).ok

        for fn in (
            lambda q: q["chain_verdicts"]["chains"]["posture"].update(
                {"ok": False}),
            lambda q: q["chain_verdicts"]["chains"]["posture"].update(
                {"verifiable": False}),
            lambda q: q["chain_verdicts"]["chains"].pop("ledgers"),
            lambda q: q["chain_verdicts"]["chains"].update(
                {"phantom": {"ok": True, "verifiable": True}}),
            lambda q: q.pop("chain_verdicts"),
            lambda q: q["chain_verdicts"].update({"chains": "bogus"}),
        ):
            self.assertTrue(mutated(fn))
        # 声明 digest 与封条 digest 双重绑定
        q0 = copy.deepcopy(s)
        q0["chain_verdicts"]["digest"] = "0" * 16
        _rehash(q0)
        self.assertFalse(verify_seal(q0).ok)
        q1 = copy.deepcopy(s)
        q1["chain_verdicts"]["chains"]["posture"]["ok"] = False
        _rehash(q1)
        self.assertFalse(verify_seal(q1).ok)

    def test_audit_and_claim_recompute(self):
        g = _healthy("s-t07")
        s = _seal(g)
        good = audit_chain_verdicts(s["chain_verdicts"], g)
        self.assertTrue(good["ok"])
        self.assertTrue(verify_verdict_claim(
            good, s["chain_verdicts"], g)["ok"])
        bad = dict(good); bad["ok"] = False
        self.assertFalse(verify_verdict_claim(
            bad, s["chain_verdicts"], g)["ok"])
        g2 = ExecutionGate("s-t07b", workspace="")
        g2.ledgers.chain.append({"bogus": True})
        forged = {"chains": {"ledgers": {"ok": True,
                                        "verifiable": True}}}
        self.assertFalse(audit_chain_verdicts(forged, g2)["ok"])

    def test_v1_v2_legacy_honest(self):
        s = _seal(_healthy("s-t08"))
        v2 = copy.deepcopy(s)
        v2["version"] = 2
        for k in ("evidence_sink_failed", "sink_failures",
                  "write_receipt_lost", "write_receipt_head",
                  "write_receipt_chain_ok", "chain_verdicts"):
            v2.pop(k, None)
        _rehash(v2)
        c2 = verify_seal(v2)
        self.assertTrue(c2.ok, c2.problems)
        self.assertTrue(c2.legacy_no_chain_verdicts)
        self.assertEqual(c2.chain_verdicts, 0)
        v1 = copy.deepcopy(v2)
        v1["version"] = 1
        v1.pop("ledger_manifest")
        _rehash(v1)
        c1 = verify_seal(v1)
        self.assertTrue(c1.ok, c1.problems)
        self.assertTrue(c1.legacy_no_chain_verdicts)

    def test_legitimate_reapproval_ok(self):
        g = _healthy("s-t09")
        g.observe_bleed("audit_write_failed", detail="probe")
        ap = g.authorize_recovery(
            reviewer="ops", grant=g.delegation_root((CAPABILITY,)))
        g.recover(reason="再次复核", reviewer="ops", approval=ap)
        s = _seal(g, created_at=103.0)
        self.assertTrue(verify_seal(s).ok)
        self.assertTrue(ag.assess(g)["ok"])
        self.assertTrue(g.before_tool("read_file", "{}",
                                      _ctx("s-t09")).allowed)


if __name__ == "__main__":
    unittest.main()
