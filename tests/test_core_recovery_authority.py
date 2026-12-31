# -*- coding: utf-8 -*-
"""v100 回归: 整窗姿态恢复的审批决策锚。

锁死的真实缺口（实测复现）：v99 把**解除** evidence sink fail-closed
钉成审批锚（SC07/AP01–AP05/RF15），但同一会话里更宽的特权路径
``PostureBudget.recover`` 仍只靠任意 reviewer 字符串 + v86 自动证据：

    for k in ("audit_write_failed", "isolation_degraded",
              "guard_unwired"): g.observe_bleed(k)
    g.recover(reason="口头复核", reviewer="anyone_who_can_call_python")
    # -> "normal", granted=True, 三个 benign 全 "gate allow"
    #    dossier 审批决策数 = 0, clearance entries = 0

v99 的审批锚被一条完全没被它约束的旁路绕过，且这条旁路恢复的是
**整窗姿态**（比解除单个标志更宽）。

修法：``recovery_authority.py`` 的 RA01–RA05 纯函数 +
``RecoveryApprovalLedger`` 一次性消费 + ``PostureBudget`` 注入的
``authority_check`` + ``ExecutionGate.authorize_recovery()`` 显式审批
入口 + ``restore_fidelity`` 的 RF16。v99 有效 clearance 视为等效
审批，避免 v98/v99 的合规出口被二次签发锁死。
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

from tuan_cli.core import recovery_authority as ra
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.restore_fidelity import assess, report, snapshot_gate
from tuan_cli.core.session_seal import seal_gate


def _ctx(sid: str) -> Any:
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _bled(tag: str) -> ExecutionGate:
    g = ExecutionGate(tag, workspace="")
    for k in ("audit_write_failed", "isolation_degraded",
              "guard_unwired"):
        g.observe_bleed(k, detail="probe")
    return g


def _approve(g: ExecutionGate, *, reviewer: str = "ops",
             caps: tuple[str, ...] = (ra.CAPABILITY,)) -> dict[str, Any]:
    return g.authorize_recovery(
        reviewer=reviewer, grant=g.delegation_root(caps))


def _healthy_seal() -> dict[str, Any]:
    return seal_gate(ExecutionGate("h-v100", workspace=""),
                     created_at=50.0)["seal"]


def _rf16(f: dict[str, Any]) -> str:
    return str(next(x["status"] for x in f["results"]
                    if x["id"] == "RF16"))


class T01_Wiring(unittest.TestCase):
    def test_reports(self):
        self.assertEqual(len(ra.report()["invariants"]), 5)
        self.assertEqual(ra.report()["capability"], "posture_recovery")
        self.assertEqual(len(report()["invariants"]), 16)


class T02_MainChain(unittest.TestCase):
    def test_arbitrary_reviewer_blocked(self):
        g = _bled("s-w0")
        p = g.recover(reason="口头复核",
                      reviewer="anyone_who_can_call_python")
        self.assertEqual(g.posture.posture, "degraded")
        self.assertNotEqual(p, "normal")
        a = g.posture.last_authority
        self.assertFalse(a["ok"])
        self.assertFalse(a["consumed"])
        self.assertIn("RA01", " ".join(a["problems"]))

    def test_full_approval_loop(self):
        g = _bled("s-w1")
        ap = _approve(g)
        self.assertTrue(ap["ok"])
        p = g.recover(reason="逐项复核完成", reviewer="ops",
                      approval=ap)
        a = g.posture.last_authority
        self.assertEqual(p, "normal")
        self.assertTrue(a["ok"] and a["consumed"])
        self.assertTrue(all(a["checks"].values()))
        self.assertTrue(g.recovery_approvals.verify()["ok"])
        self.assertTrue(g.recovery_approvals.current(
            nonce=a["nonce"])["valid"])
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("s-w1"))
            self.assertTrue(d.allowed, tool)
            self.assertEqual(d.reason, "gate allow")
        snap = snapshot_gate(g)
        self.assertTrue(snap["recovery_authority"]["valid"])
        self.assertTrue(snap["recovery_authority"]["event_bound"])
        f = assess(_healthy_seal(), snap, brake_probe=True)
        self.assertEqual(_rf16(f), "pass")
        self.assertTrue(g.posture.verify_chain()["ok"])
        ev = [x for x in g.posture.chain()
              if x.get("kind") == "recovery"]
        self.assertTrue(any("recovery_authority=" in x["detail"]
                            for x in ev))

    def test_v99_clearance_is_equivalent_approval(self):
        """v99 审批已成立时不得逼签第二次 (v98/v99 出口不死锁)。"""
        g = _bled("s-w2")
        ap = _approve(g)
        g.recover(reason="逐项复核", reviewer="ops", approval=ap)
        d = g.dossier
        orig = d.append

        def boom(kind: str, **kw: Any) -> Any:
            if kind == "effect":
                raise RuntimeError("audit sink down")
            return orig(kind, **kw)

        d.append = boom
        g.before_tool("probe", "{}", _ctx("s-w2"))
        g.after_tool("probe", "OK")
        d.append = orig
        cap = g.authorize_clearance(
            reviewer="ops",
            grant=g.delegation_root(("sink_clearance",)))
        cl = g.clear_sink_failure(reviewer="ops", approval=cap)
        self.assertTrue(cl["ok"])
        p = g.recover(reason="已修好", reviewer="ops")
        self.assertEqual(p, "normal")
        self.assertEqual(g.posture.last_authority.get("waived"),
                         "v99_clearance")
        self.assertEqual(g.recovery_approvals.verify()["entries"], 1)


class T03_Negatives(unittest.TestCase):
    def test_approval_inputs(self):
        g = _bled("s-w3")
        self.assertFalse(g.authorize_recovery(
            reviewer="",
            grant=g.delegation_root((ra.CAPABILITY,)))["ok"])
        self.assertFalse(g.authorize_recovery(
            reviewer="ops",
            grant=g.delegation_root(("read_only",)))["ok"])
        self.assertFalse(g.authorize_recovery(
            reviewer="ops", grant="0" * 64)["ok"])

    def test_decision_deleted_red(self):
        g = _bled("s-w4")
        ap = _approve(g)
        g.dossier._records = [  # noqa: SLF001
            x for x in g.dossier._records  # noqa: SLF001
            if dict(getattr(x, "payload", {})).get("kind")
            != "posture_recovery_approval"]
        p = g.recover(reason="逐项复核", reviewer="ops",
                      approval=ap)
        self.assertNotEqual(p, "normal")
        self.assertFalse(g.posture.last_authority["checks"]["RA01"])
        self.assertEqual(g.recovery_approvals.verify()["entries"], 0)

    def test_payload_digest_seq_tamper(self):
        g = _bled("s-w5")
        ap = _approve(g)
        for r in g.dossier._records:  # noqa: SLF001
            if dict(getattr(r, "payload", {})).get(
                    "kind") == "posture_recovery_approval":
                r.payload["reviewer"] = "attacker"
        p = g.recover(reason="逐项复核", reviewer="ops",
                      approval=ap)
        self.assertNotEqual(p, "normal")
        self.assertFalse(g.posture.last_authority["checks"]["RA02"])

        g2 = _bled("s-w6")
        ap2 = _approve(g2)
        ap2["digest"] = "0" * 16
        self.assertNotEqual(g2.recover(
            reason="逐项复核", reviewer="ops",
            approval=ap2), "normal")
        g3 = _bled("s-w7")
        ap3 = _approve(g3)
        ap3["seq"] = 0
        self.assertNotEqual(g3.recover(
            reason="逐项复核", reviewer="ops",
            approval=ap3), "normal")
        self.assertFalse(g3.posture.last_authority["checks"]["RA04"])

    def test_stale_window_and_replay(self):
        g = _bled("s-w8")
        stale = _approve(g)
        g.observe_bleed("audit_drop_detected", detail="probe")
        self.assertNotEqual(g.recover(
            reason="逐项复核", reviewer="ops",
            approval=stale), "normal")
        g2 = _bled("s-w9")
        ap = _approve(g2)
        g2.recover(reason="逐项复核", reviewer="ops", approval=ap)
        before = g2.recovery_approvals.verify()["entries"]
        g2.observe_bleed("audit_write_failed", detail="probe")
        g2.recover(reason="再次复核", reviewer="ops", approval=ap)
        a = g2.posture.last_authority
        self.assertEqual(before, 1)
        self.assertTrue(g2.posture.last_attestation.granted)
        self.assertEqual(g2.recovery_approvals.verify()["entries"], 1)
        self.assertFalse(a["ok"] and a["consumed"])
        self.assertFalse(a["checks"]["RA02"])

    def test_consumption_chain_tamper_red(self):
        g = _bled("s-w10")
        ap = _approve(g)
        g.recover(reason="逐项复核", reviewer="ops", approval=ap)
        g.recovery_approvals.chain[-1]["reviewer"] = ""
        self.assertFalse(g.recovery_approvals.verify()["ok"])
        snap = snapshot_gate(g)
        self.assertFalse(snap["recovery_authority"]["valid"])
        f = assess(_healthy_seal(), snap, brake_probe=True)
        self.assertEqual(_rf16(f), "fail")

    def test_verify_claim(self):
        g = _bled("s-w11")
        ap = _approve(g)
        g.recover(reason="逐项复核", reviewer="ops", approval=ap)
        v = g.recovery_approvals.verify()
        self.assertTrue(g.recovery_approvals.verify_claim(v)["ok"])
        bad = dict(v); bad["ok"] = False
        self.assertFalse(g.recovery_approvals.verify_claim(bad)["ok"])


if __name__ == "__main__":
    unittest.main()
