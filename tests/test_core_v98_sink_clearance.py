# -*- coding: utf-8 -*-
"""v98 回归: 证据 sink 解除凭证 —— fail-closed 的合规出口。

锁死的真实缺口（实测复现）：v94 置位 `_evidence_sink_failed` 后
**全仓无清除路径**；v95 v3 封条把它跨进程延续；v86
`EVIDENCE_RULES` 没有 `evidence_sink_failure` 条目，
`attest_recovery` 永远不 granted。于是证据 sink 失败一次 → 封条续跑
的新进程即使 sink 健康、v86 全套真实证据齐备，也永久 fail-closed，
唯一"出路"是手工清进程内标志 —— 恰是 v97 持续守卫要防的无凭证洗白。

接线时抓出的第二个真实缺陷：首版 `window_nonce()` 把
`write_receipts` 的 head 纳入指纹，而签发凭证后
`clear_sink_failure` 必然要写一条 `recovery` 回执（本身也是凭证
写入），head 立刻变化，刚签发的凭证在下一轮 `current()` 就被判
"窗口不匹配"而失效 —— 出口被自己写下的回执锁死。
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

from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.recovery_probe import AUTOMATED_FIELDS
from tuan_cli.core.recovery_receipt import EVIDENCE_RULES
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


def _approve(g: ExecutionGate, reviewer: str = "ops") -> dict[str, Any]:
    """v99: 合法审批决策 + delegation 授权。"""
    grant = g.delegation_root(("sink_clearance",))
    return g.authorize_clearance(reviewer=reviewer, grant=grant)


def _restarted(seal: dict[str, Any], tag: str) -> ExecutionGate:
    g = ExecutionGate(tag, workspace="")
    g.restore_from_seal(seal)
    return g


class T01_Wiring(unittest.TestCase):
    def test_rules_and_report(self):
        self.assertEqual(len(sc_report()["invariants"]), 7)
        self.assertEqual(EVIDENCE_RULES.get("evidence_sink_failure"),
                         ("sink_clearance_ok", True))
        self.assertIn("sink_clearance_ok", AUTOMATED_FIELDS)
        self.assertEqual(len(report()["invariants"]), 15)


class T02_DeadlockAndExit(unittest.TestCase):
    def test_deadlock_without_clearance(self):
        s = _failing_seal()
        g = _restarted(s, "s-y0")
        g.recover(reason="已修好", reviewer="ops", evidence={})
        self.assertFalse(g.posture.last_attestation.granted)
        self.assertTrue(g._evidence_sink_failed)  # noqa: SLF001
        self.assertFalse(g.before_tool("read_file", "{}",
                                       _ctx("s-y0")).allowed)

    def test_full_exit_closes_loop(self):
        s = _failing_seal()
        g = _restarted(s, "s-y1")
        ap = _approve(g)
        cl = g.clear_sink_failure(reviewer="ops",
                                  reason="审计写入恢复", approval=ap)
        self.assertTrue(cl["ok"] and cl["cleared"])
        ev = cl["evaluation"]
        self.assertEqual((ev["pass"], ev["fail"]), (7, 0))
        self.assertEqual(cl["fidelity_guard"], "active")
        self.assertTrue(g.sink_clearance.verify()["ok"])
        self.assertTrue(g.sink_clearance.current()["valid"])
        p = g.recover(reason="已修好", reviewer="ops")
        a = g.posture.last_attestation
        self.assertEqual(p, "normal")
        self.assertTrue(a.granted)
        self.assertEqual(a.sources.get("sink_clearance_ok"),
                         "sink_clearance.current")
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("s-y1"))
            self.assertTrue(d.allowed, tool)
            self.assertEqual(d.reason, "gate allow")
        self.assertTrue(g._fidelity_last.get("ok"))  # noqa: SLF001
        self.assertIsNotNone(g._fidelity_seal)  # noqa: SLF001
        f = assess(s, snapshot_gate(g))
        self.assertTrue(f["ok"])
        # 不传 brake_probe -> RF10 如实 skipped (13 pass / 1 skipped)
        self.assertEqual((f["pass"], f["fail"], f["skipped"]),
                         (14, 0, 1))

    def test_window_nonce_stable_after_receipt(self):
        """接线缺陷回归: 回执写入不得让刚签发的凭证过期。"""
        s = _failing_seal()
        g = _restarted(s, "s-y8")
        before = g.sink_clearance.window_nonce()
        ap = _approve(g)
        cl = g.clear_sink_failure(reviewer="ops", reason="x",
                                  approval=ap)
        self.assertEqual(before, g.sink_clearance.window_nonce())
        self.assertEqual(cl["clearance"]["nonce"], before)
        self.assertTrue(g.sink_clearance.current()["valid"])
        self.assertEqual(g.sink_clearance.current()["nonce"], before)


class T03_Negatives(unittest.TestCase):
    def test_no_reviewer_refused(self):
        s = _failing_seal()
        g = _restarted(s, "s-y2")
        r = g.clear_sink_failure(reviewer="", reason="x",
                                 approval=_approve(g))
        self.assertFalse(r["ok"])
        self.assertIn("SC01", r["evaluation"]["failed_ids"])
        self.assertTrue(g._evidence_sink_failed)  # noqa: SLF001

    def test_failed_probe_refused(self):
        s = _failing_seal()
        g = _restarted(s, "s-y3")
        ap = _approve(g)  # 审批在探针注入之前 (真实写入通道可用)
        d = g.dossier
        orig = d.append

        def boom(kind: str, **kw: Any) -> Any:
            raise RuntimeError("still down")

        d.append = boom
        try:
            r = g.clear_sink_failure(reviewer="ops", reason="x",
                                     approval=ap)
        finally:
            d.append = orig
        self.assertFalse(r["ok"])
        self.assertIn("SC03", r["evaluation"]["failed_ids"])
        self.assertTrue(g._evidence_sink_failed)  # noqa: SLF001

    def test_replay_refused(self):
        s = _failing_seal()
        g = _restarted(s, "s-y4")
        ap = _approve(g)
        self.assertTrue(g.clear_sink_failure(
            reviewer="ops", approval=ap)["ok"])
        r = g.clear_sink_failure(reviewer="ops", reason="again",
                                 approval=ap)
        self.assertFalse(r["ok"])
        self.assertGreaterEqual(g.sink_clearance.stats["replays"], 1)
        self.assertEqual(g.sink_clearance.verify()["entries"], 1)

    def test_spoofed_clearance_rejected(self):
        s = _failing_seal()
        g = _restarted(s, "s-y5")
        snap = g.recovery_probe.collect(
            caller_evidence={"sink_clearance_ok": True})
        self.assertIn("sink_clearance_ok", snap.override_rejected)
        self.assertIs(snap.evidence["sink_clearance_ok"], False)
        self.assertEqual(snap.sources["sink_clearance_ok"],
                         "sink_clearance.current")

    def test_tampered_chain_red_by_guard(self):
        s = _failing_seal()
        g = _restarted(s, "s-y6")
        g.clear_sink_failure(reviewer="ops", reason="x",
                             approval=_approve(g))
        g.sink_clearance.chain[-1]["reviewer"] = ""
        self.assertFalse(g.sink_clearance.verify()["ok"])
        for tool in ("read_file", "git_status"):
            d = g.before_tool(tool, "{}", _ctx("s-y6"))
            self.assertFalse(d.allowed, tool)
        ids = set(g._fidelity_last.get("failed_ids", []))  # noqa: SLF001
        self.assertTrue("RF14" in ids or "RF02" in ids)

    def test_no_inheritance_across_process(self):
        s = _failing_seal()
        g = _restarted(s, "s-y7")
        self.assertFalse(g.sink_clearance.current()["valid"])
        self.assertEqual(g.sink_clearance.verify()["entries"], 0)
        self.assertTrue(g._evidence_sink_failed)  # noqa: SLF001

    def test_verify_claim(self):
        s = _failing_seal()
        g = _restarted(s, "s-y9")
        g.clear_sink_failure(reviewer="ops", reason="x",
                             approval=_approve(g))
        v = g.sink_clearance.verify()
        self.assertTrue(g.sink_clearance.verify_claim(v)["ok"])
        bad = dict(v); bad["ok"] = False
        self.assertFalse(g.sink_clearance.verify_claim(bad)["ok"])


if __name__ == "__main__":
    unittest.main()
