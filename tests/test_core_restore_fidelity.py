# -*- coding: utf-8 -*-
"""v96 回归: 恢复落地保真 —— 封条声明 vs 新进程实际。

锁死的真实缺口（实测复现）：v95 的 `restore_gate` 复现了
`_evidence_sink_failed` 标志与 `sink_failures` 计数，却**没有复现
漏写凭证**：封条说 `write_receipt_lost=1`，新账本 `lost=0` /
`issued=0` / `gaps()=[]`。两层各自自洽、合起来撒谎；`verify_seal`
只查封条内部一致性，`verify()` 只查链内自洽，v91 manifest 首纪元锚
只比 head/count，v92 单调守卫只防洗白 —— 没有任何一层做
"声明 vs 落地"的交叉真值。

接线时抓出的第二个真实缺陷：`restore_gate` 两处直接
`gate.dossier.append("recovery", ...)` 绕过了 v93 的凭证包装，
恢复写入本身没有凭证（v93 声称"每次证据写入都有凭证"）。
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

from tuan_cli.core.evidence_write_receipt import WriteReceiptLedger
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.posture_budget import BLEED_WEIGHTS
from tuan_cli.core.restore_fidelity import (assess, report, snapshot_gate,
                                            verify_claim)
from tuan_cli.core.session_seal import _sha, seal_gate

CTX = types.SimpleNamespace(session_id="s-A", workspace="",
                            diagnostic=False)


def _failing_session() -> tuple[ExecutionGate, dict[str, Any]]:
    g = ExecutionGate("s-A", workspace="")
    d = g.dossier
    orig = d.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink write failed")
        return orig(kind, **kw)

    d.append = boom
    g.before_tool("probe", "{}", CTX)
    g.after_tool("probe", "OK")
    return g, seal_gate(g, created_at=100.0)["seal"]


def _v2(seal: dict[str, Any]) -> dict[str, Any]:
    legacy = copy.deepcopy(seal)
    legacy["version"] = 2
    for k in ("evidence_sink_failed", "sink_failures",
              "write_receipt_lost", "write_receipt_head",
              "write_receipt_chain_ok", "chain_verdicts"):
        legacy.pop(k, None)
    legacy["digest"] = _sha({k: v for k, v in legacy.items()
                             if k != "digest"})
    return legacy


class T01_Unit(unittest.TestCase):
    def test_report_and_weight(self):
        self.assertEqual(len(report()["invariants"]), 16)
        self.assertEqual(report()["versions"], [3])
        self.assertIn("restore_fidelity_gap", BLEED_WEIGHTS)

    def test_materialize_and_dedup(self):
        led = WriteReceiptLedger()
        s, _ = led.issue("dossier", "effect", expected_len=1)
        led.confirm(s, 1)
        v0 = led.verify()
        self.assertTrue(v0["ok"])
        self.assertEqual(v0["restored_losses"], 0)
        self.assertTrue(led.materialize(
            seal_digest="a" * 16, old_head="b" * 16,
            lost=2, sink_failures=2))
        v = led.verify()
        self.assertTrue(v["ok"] and v["chain_ok"])
        self.assertEqual(v["restored_losses"], 2)
        self.assertEqual(v["restored_seals"], 1)
        self.assertTrue(led.verify_claim(v)["ok"])
        bad = dict(v); bad["restored_losses"] = 0
        self.assertFalse(led.verify_claim(bad)["ok"])
        # 同一封条不重复落地
        self.assertFalse(led.materialize(
            seal_digest="a" * 16, old_head="b" * 16,
            lost=2, sink_failures=2))
        self.assertEqual(len(led.restored_losses()), 1)

    def test_bad_restored_seal_red(self):
        led = WriteReceiptLedger()
        led._append({"kind": "restored_loss", "seal_digest": "bad",
                     "old_head": "", "lost": 1, "sink_failures": 0})
        v = led.verify()
        rules = [x["rule"] for x in v["structural_problems"]]
        self.assertIn("bad_restored_seal", rules)
        self.assertIn("restored_state_inconsistent", rules)
        self.assertFalse(v["chain_ok"])


class T02_MainChain(unittest.TestCase):
    def test_clean_restore_materializes_and_all_invariants_pass(self):
        _gA, seal = _failing_session()
        g = ExecutionGate("s-B", workspace="")
        r = g.restore_from_seal(seal)
        f = r["fidelity"]
        v = g.write_receipts.verify()
        self.assertTrue(r["sink_state_restored"])
        self.assertTrue(r["losses_materialized"])
        self.assertTrue(g._evidence_sink_failed)  # noqa: SLF001
        self.assertEqual(v["restored_losses"],
                         int(seal["write_receipt_lost"]))
        self.assertEqual(v["lost"], 0)  # 历史摘要不冒充本会话漏写
        self.assertGreaterEqual(v["issued"], 1)  # restore 写入有凭证
        self.assertTrue(v["chain_ok"])
        self.assertTrue(f["ok"])
        self.assertEqual((f["pass"], f["fail"], f["skipped"]), (14, 0, 2))
        rows = g.write_receipts.restored_losses()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["old_head"],
                         seal["write_receipt_head"])
        self.assertTrue(verify_claim(f, seal, snapshot_gate(g),
                                     brake_probe=True)["ok"])
        bad = dict(f); bad["failed_ids"] = ["RF04"]
        self.assertFalse(verify_claim(bad, seal, snapshot_gate(g),
                                      brake_probe=True)["ok"])

    def test_brake_is_real(self):
        _gA, seal = _failing_session()
        g = ExecutionGate("s-B", workspace="")
        g.restore_from_seal(seal)
        d = g.before_tool("read_file", "{}", types.SimpleNamespace(
            session_id="s-B", workspace="", diagnostic=False))
        self.assertFalse(d.allowed)
        self.assertIn("证据写入失败", d.reason)

    def test_unmaterialized_losses_red(self):
        """负例: 模拟 v95 行为 —— 只复现计数, 不复现凭证。"""
        _gA, seal = _failing_session()
        g = ExecutionGate("s-C", workspace="")
        g.restore_from_seal(seal)
        g.write_receipts.chain = [
            x for x in g.write_receipts.chain
            if x.get("kind") != "restored_loss"]
        g.write_receipts.chain = [
            {**x, "seq": i + 1}
            for i, x in enumerate(g.write_receipts.chain)]
        f = assess(seal, snapshot_gate(g), brake_probe=True)
        self.assertFalse(f["ok"])
        self.assertIn("RF04", f["failed_ids"])
        self.assertIn("RF05", f["failed_ids"])

    def test_flag_and_counter_gaps_red(self):
        _gA, seal = _failing_session()
        g = ExecutionGate("s-D", workspace="")
        g.restore_from_seal(seal)
        g._evidence_sink_failed = False  # noqa: SLF001
        f = assess(seal, snapshot_gate(g), brake_probe=True)
        self.assertIn("RF02", f["failed_ids"])
        g2 = ExecutionGate("s-E", workspace="")
        g2.restore_from_seal(seal)
        g2.write_receipts._sink_failures = 0  # noqa: SLF001
        f2 = assess(seal, snapshot_gate(g2), brake_probe=True)
        self.assertIn("RF03", f2["failed_ids"])

    def test_more_negative_variants(self):
        _gA, seal = _failing_session()
        g = ExecutionGate("s-B", workspace="")
        g.restore_from_seal(seal)
        snap = snapshot_gate(g)
        f = assess(seal, snap, brake_probe=False)
        self.assertIn("RF10", f["failed_ids"])
        f2 = assess(seal, snap, brake_probe=None)
        self.assertEqual([x["status"] for x in f2["results"]
                          if x["id"] == "RF10"], ["skipped"])
        # 篡改链内落地凭证
        g3 = ExecutionGate("s-G", workspace="")
        g3.restore_from_seal(seal)
        for row in g3.write_receipts.chain:
            if row.get("kind") == "restored_loss":
                row["old_head"] = "0" * 16
        f3 = assess(seal, snapshot_gate(g3), brake_probe=True)
        self.assertTrue("RF07" in f3["failed_ids"]
                        or "RF05" in f3["failed_ids"])

    def test_legacy_v2_skipped_honestly(self):
        _gA, seal = _failing_session()
        g = ExecutionGate("s-B", workspace="")
        g.restore_from_seal(seal)
        f = assess(_v2(seal), snapshot_gate(g))
        self.assertTrue(f["ok"])
        self.assertEqual(f["skipped"], 15)
        self.assertEqual(f["pass"], 1)
        self.assertIn("legacy_no_sink_state",
                      str(f["results"][1]["detail"]))

    def test_enforce_clean_and_resume(self):
        _gA, seal = _failing_session()
        g = ExecutionGate("s-I", workspace="")
        r = g.resume_from_seal(seal, enforce=True)
        self.assertTrue(r["fidelity"]["ok"])
        self.assertFalse(any(
            x.payload.get("kind") == "restore_fidelity_gap"
            for x in g.dossier.records() if x.kind == "posture_change"))

    def test_restore_writes_are_receipted(self):
        """v96 接线时抓出的真实缺陷: recovery 回执绕过凭证链。"""
        _gA, seal = _failing_session()
        g = ExecutionGate("s-B", workspace="")
        g.restore_from_seal(seal)
        v = g.write_receipts.verify()
        self.assertGreaterEqual(v["issued"], 1)
        self.assertTrue(v["ok"] or v["chain_ok"])
        kinds = [str(getattr(x, "kind", "")) for x in g.dossier.records()]
        self.assertIn("recovery", kinds)


if __name__ == "__main__":
    unittest.main()
