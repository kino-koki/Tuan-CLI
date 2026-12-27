# -*- coding: utf-8 -*-
"""v99 回归: 解除审批决策锚 —— "谁有权解除"不再是一句字符串。

锁死的真实缺口（实测复现）：v98 的 SC01 只要求 ``reviewer`` 非空，
而 reviewer 是任意字符串 —— 没有 capability、没有审批动作、没有
授权来源：

    cl = g.clear_sink_failure(reviewer="anyone_who_can_call_python")
    cl["ok"] = True, clearance.verify()["ok"] = True
    assess()["failed_ids"] = [], 审批决策记录数 = 0

更实的一条：抹掉 dossier 里凭证对应的回执后
``clearance.current()["valid"]`` 仍为 True、保真对账仍全绿、benign
照常放行。**解除是唯一没有决策锚的高特权动作**，与 v87 封条 / v92
恢复动作账本 / v93 凭证链的诚实口径不一致。

修法：``clearance_authority.py`` 的 AP01–AP05 纯函数 +
``SinkClearance`` 的 SC07 + ``restore_fidelity`` 的 RF15 +
``ExecutionGate.authorize_clearance()`` 显式审批入口（要求真实
delegation grant 且显式声明 ``sink_clearance`` capability）。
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

from tuan_cli.core.clearance_authority import (CAPABILITY, report as ca_report,
                                               verify_binding)
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.restore_fidelity import assess, report, snapshot_gate
from tuan_cli.core.session_seal import seal_gate
from tuan_cli.core.sink_clearance import report as sc_report


def _ctx(sid: str) -> Any:
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _failing_seal() -> dict[str, Any]:
    g = ExecutionGate("s-A", workspace="")
    d = g.dossier
    orig = d.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("audit sink down")
        return orig(kind, **kw)

    d.append = boom
    g.before_tool("probe", "{}", _ctx("s-A"))
    g.after_tool("probe", "OK")
    return seal_gate(g, created_at=100.0)["seal"]


def _restarted(seal: dict[str, Any], tag: str) -> ExecutionGate:
    g = ExecutionGate(tag, workspace="")
    g.restore_from_seal(seal)
    return g


def _approve(g: ExecutionGate, *, reviewer: str = "ops",
             caps: tuple[str, ...] = (CAPABILITY,)) -> dict[str, Any]:
    grant = g.delegation_root(caps)
    return g.authorize_clearance(reviewer=reviewer, grant=grant)


class T01_Wiring(unittest.TestCase):
    def test_reports(self):
        self.assertEqual(len(ca_report()["invariants"]), 5)
        self.assertEqual(len(sc_report()["invariants"]), 7)
        self.assertEqual(len(report()["invariants"]), 15)
        self.assertEqual(ca_report()["capability"], CAPABILITY)


class T02_MainChain(unittest.TestCase):
    def test_arbitrary_reviewer_refused(self):
        s = _failing_seal()
        g = _restarted(s, "s-z0")
        r = g.clear_sink_failure(
            reviewer="anyone_who_can_call_python")
        self.assertFalse(r["ok"])
        self.assertIn("SC07", r["evaluation"]["failed_ids"])
        self.assertTrue(g._evidence_sink_failed)  # noqa: SLF001

    def test_full_approval_loop(self):
        s = _failing_seal()
        g = _restarted(s, "s-z1")
        ap = _approve(g)
        self.assertTrue(ap["ok"])
        cl = g.clear_sink_failure(reviewer="ops",
                                  reason="审计恢复", approval=ap)
        self.assertTrue(cl["ok"] and cl["cleared"])
        self.assertEqual((cl["evaluation"]["pass"],
                          cl["evaluation"]["fail"]), (7, 0))
        b = verify_binding(g, g.sink_clearance.chain[-1],
                           window_nonce=g.sink_clearance.window_nonce())
        self.assertTrue(b["ok"])
        self.assertTrue(all(b["checks"].values()))
        self.assertTrue(g.sink_clearance.verify()["ok"])
        self.assertTrue(g.sink_clearance.current()["valid"])
        f = assess(s, snapshot_gate(g), brake_probe=True)
        self.assertTrue(f["ok"])
        self.assertNotIn("RF15", f["failed_ids"])
        self.assertEqual(f["pass"], 15)
        p = g.recover(reason="已修好", reviewer="ops")
        self.assertEqual(p, "normal")
        self.assertTrue(g.posture.last_attestation.granted)
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("s-z1"))
            self.assertTrue(d.allowed, tool)
            self.assertEqual(d.reason, "gate allow")
        self.assertEqual(cl["fidelity_guard"], "active")

    def test_approval_does_not_change_window_nonce(self):
        s = _failing_seal()
        g = _restarted(s, "s-z8")
        before = g.sink_clearance.window_nonce()
        ap = _approve(g)
        self.assertEqual(ap["nonce"], before)
        self.assertEqual(g.sink_clearance.window_nonce(), before)
        cl = g.clear_sink_failure(reviewer="ops", approval=ap)
        self.assertEqual(cl["clearance"]["nonce"], before)


class T03_Negatives(unittest.TestCase):
    def test_capability_required(self):
        s = _failing_seal()
        g = _restarted(s, "s-z2")
        bad = _approve(g, caps=("read_only",))
        self.assertFalse(bad["ok"])
        self.assertFalse(g.clear_sink_failure(
            reviewer="ops", approval=bad)["ok"])

    def test_approval_inputs(self):
        s = _failing_seal()
        g = _restarted(s, "s-z3")
        self.assertFalse(g.authorize_clearance(
            reviewer="", grant=g.delegation_root((CAPABILITY,)))["ok"])
        self.assertFalse(g.authorize_clearance(
            reviewer="ops", grant="0" * 64)["ok"])

    def test_decision_deleted_red(self):
        """v98 实测绕行: 删回执后凭证仍有效、benign 照常放行。"""
        s = _failing_seal()
        g = _restarted(s, "s-z4")
        ap = _approve(g)
        g.clear_sink_failure(reviewer="ops", approval=ap)
        g.dossier._records = [  # noqa: SLF001
            x for x in g.dossier._records  # noqa: SLF001
            if not dict(getattr(x, "payload", {})).get("approval")]
        b = verify_binding(g, g.sink_clearance.chain[-1],
                           window_nonce=g.sink_clearance.window_nonce())
        self.assertFalse(b["ok"])
        self.assertFalse(b["checks"]["AP01"])
        self.assertFalse(g.sink_clearance.verify()["ok"])
        self.assertFalse(g.sink_clearance.current()["valid"])
        for tool in ("read_file", "git_status"):
            d = g.before_tool(tool, "{}", _ctx("s-z4"))
            self.assertFalse(d.allowed, tool)
        ids = set(g._fidelity_last.get("failed_ids", []))  # noqa: SLF001
        self.assertTrue({"RF15", "RF14", "RF02"} & ids)

    def test_payload_tamper_red(self):
        s = _failing_seal()
        g = _restarted(s, "s-z5")
        ap = _approve(g)
        g.clear_sink_failure(reviewer="ops", approval=ap)
        for r in g.dossier._records:  # noqa: SLF001
            if dict(getattr(r, "payload", {})).get("approval"):
                r.payload["reviewer"] = "attacker"
        b = verify_binding(g, g.sink_clearance.chain[-1],
                           window_nonce=g.sink_clearance.window_nonce())
        self.assertFalse(b["ok"])
        self.assertFalse(b["checks"]["AP02"])
        self.assertFalse(g.sink_clearance.verify()["ok"])

    def test_binding_and_seq_tamper_red(self):
        s = _failing_seal()
        g = _restarted(s, "s-z6")
        ap = _approve(g)
        g.clear_sink_failure(reviewer="ops", approval=ap)
        g.sink_clearance.chain[-1]["approval_digest"] = "0" * 16
        b = verify_binding(g, g.sink_clearance.chain[-1],
                           window_nonce=g.sink_clearance.window_nonce())
        self.assertFalse(b["ok"])
        self.assertFalse(g.sink_clearance.verify()["ok"])
        g2 = _restarted(s, "s-z7")
        ap2 = _approve(g2)
        g2.clear_sink_failure(reviewer="ops", approval=ap2)
        g2.sink_clearance.chain[-1]["approval_seq"] = 0
        b2 = verify_binding(g2, g2.sink_clearance.chain[-1],
                            window_nonce=g2.sink_clearance.window_nonce())
        self.assertFalse(b2["ok"])
        self.assertFalse(b2["checks"]["AP05"])

    def test_stale_window_approval_red(self):
        s = _failing_seal()
        g = _restarted(s, "s-z9")
        stale = _approve(g)
        g.write_receipts.note_sink_failure("v99-probe")
        r = g.clear_sink_failure(reviewer="ops", approval=stale)
        self.assertFalse(r["ok"])
        self.assertIn("SC07", r["evaluation"]["failed_ids"])

    def test_replay_still_refused(self):
        s = _failing_seal()
        g = _restarted(s, "s-z10")
        ap = _approve(g)
        self.assertTrue(g.clear_sink_failure(
            reviewer="ops", approval=ap)["ok"])
        self.assertFalse(g.clear_sink_failure(
            reviewer="ops", approval=ap)["ok"])
        self.assertEqual(g.sink_clearance.verify()["entries"], 1)


if __name__ == "__main__":
    unittest.main()
