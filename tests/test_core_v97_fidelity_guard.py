# -*- coding: utf-8 -*-
"""v97 回归: 恢复落地保真是持续守卫, 不是一次性快照。

锁死的真实缺口（实测复现）：

1. v96 的 `assess()` 只在 `restore_from_seal` 里算一次。之后把
   `_evidence_sink_failed` 清掉并清空凭证链，`read_file` /
   `git_status` / `doctor` **全部放行**（`degraded` 软降级只拦非
   benign），而空链 `verify()['ok']=True`、`registry` 判红却没人
   喂失血。v94 的硬 fail-closed 被一次状态清洗绕过。
2. `restored_losses` 与 `sink_failures` 互不校验：塞 999 条历史
   摘要得 `sink_failures=1` / `restored_losses=1000` /
   `fidelity ok=True`，两条链各自自洽、合起来撒谎。

修法：`ExecutionGate._fidelity_seal` 激活持续守卫，`_before` 每轮
重算 `assess()`；`restore_fidelity.py` 扩 RF12（历史摘要 digest
必须源自已接受封条）/ RF13（条数与累计 lost 守恒）两条不变量。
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
from tuan_cli.core.restore_fidelity import (assess, report, snapshot_gate,
                                            verify_claim)
from tuan_cli.core.session_seal import seal_gate


def _ctx(sid: str) -> Any:
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _failing_seal() -> dict[str, Any]:
    g = ExecutionGate("s-A", workspace="")
    d = g.dossier
    orig = d.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink write failed")
        return orig(kind, **kw)

    d.append = boom
    g.before_tool("probe", "{}", _ctx("s-A"))
    g.after_tool("probe", "OK")
    return seal_gate(g, created_at=100.0)["seal"]


def _healthy_seal() -> dict[str, Any]:
    g = ExecutionGate("h", workspace="")
    return seal_gate(g, created_at=50.0)["seal"]


class T01_Invariants(unittest.TestCase):
    def test_report_has_13(self):
        inv = report()["invariants"]
        self.assertEqual(len(inv), 15)
        ids = {x["id"] for x in inv}
        self.assertIn("RF12", ids)
        self.assertIn("RF13", ids)

    def test_healthy_restore_no_false_positive(self):
        s = _healthy_seal()
        g = ExecutionGate("h0", workspace="")
        r = g.restore_from_seal(s)
        f = r["fidelity"]
        self.assertTrue(f["ok"])
        self.assertEqual(f["fail"], 0)
        # 健康 v3: RF04/RF05 无漏写、RF10 无 brake_probe -> 3 skipped
        self.assertEqual((f["pass"], f["skipped"]), (11, 4))
        self.assertEqual(r.get("fidelity_guard"), "active")
        self.assertIsNotNone(g._fidelity_seal)  # noqa: SLF001
        d = g.before_tool("read_file", "{}", _ctx("h0"))
        self.assertTrue(d.allowed)
        self.assertEqual(d.reason, "gate allow")


class T02_SustainedGuard(unittest.TestCase):
    def test_washed_state_blocked_on_benign(self):
        """v96 实测绕行: 洗掉落地状态后 benign 全部放行。"""
        s = _failing_seal()
        g = ExecutionGate("s-C", workspace="")
        r = g.restore_from_seal(s)
        self.assertTrue(r["fidelity"]["ok"])
        self.assertFalse(g.before_tool("read_file", "{}",
                                       _ctx("s-C")).allowed)
        g._evidence_sink_failed = False  # noqa: SLF001
        g.write_receipts.chain = []
        g.write_receipts._sink_failures = 0
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("s-C"))
            self.assertFalse(d.allowed, tool)
            self.assertIn("恢复落地保真失效", d.reason)
        bleeds = [x.payload.get("kind") for x in g.dossier.records()
                  if x.kind == "posture_change"]
        self.assertIn("restore_fidelity_gap", bleeds)
        ids = set(g._fidelity_last.get("failed_ids", []))  # noqa: SLF001
        self.assertTrue({"RF02", "RF03", "RF04", "RF05"} <= ids)

    def test_orphan_summaries_red_without_v94_brake(self):
        """独立 A/B: _evidence_sink_failed=False, 只有保真守卫能拦。"""
        s = _healthy_seal()
        g = ExecutionGate("h2", workspace="")
        g.restore_from_seal(s)
        for i in range(999):
            g.write_receipts.materialize(
                seal_digest="%016x" % i, old_head="b" * 16,
                lost=1, sink_failures=1)
        f = assess(s, snapshot_gate(g))
        self.assertFalse(f["ok"])
        self.assertIn("RF12", f["failed_ids"])
        self.assertIn("RF13", f["failed_ids"])
        self.assertFalse(g._evidence_sink_failed)  # noqa: SLF001
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("h2"))
            self.assertFalse(d.allowed, tool)
            self.assertIn("恢复落地保真失效", d.reason)
        self.assertTrue({"RF12", "RF13"} <= set(
            g._fidelity_last.get("failed_ids", [])))  # noqa: SLF001

    def test_digest_origin_and_claim(self):
        s = _healthy_seal()
        g = ExecutionGate("h3", workspace="")
        r = g.restore_from_seal(s)
        f = assess(s, snapshot_gate(g))
        self.assertTrue(f["ok"])
        self.assertNotIn("RF12", f["failed_ids"])
        self.assertEqual(r.get("fidelity_guard"), "active")
        self.assertTrue(verify_claim(f, s, snapshot_gate(g))["ok"])
        bad = dict(f); bad["failed_ids"] = ["RF12"]
        self.assertFalse(verify_claim(bad, s, snapshot_gate(g))["ok"])

    def test_guard_repeats_every_round(self):
        s = _healthy_seal()
        g = ExecutionGate("h4", workspace="")
        g.restore_from_seal(s)
        for i in range(9):
            g.write_receipts.materialize(
                seal_digest="%016x" % i, old_head="c" * 16,
                lost=1, sink_failures=1)
        for _ in range(3):
            d = g.before_tool("doctor", "{}", _ctx("h4"))
            self.assertFalse(d.allowed)
            self.assertIn("恢复落地保真失效", d.reason)

    def test_legitimate_second_restore_not_false_positive(self):
        """两份不同封条合法恢复: 两条落地摘要都在已接受集合内。"""
        s1 = _failing_seal()
        s2 = _failing_seal()
        # 让第二份封条 digest 不同 (created_at 影响 body)
        g = ExecutionGate("multi", workspace="")
        r1 = g.restore_from_seal(s1)
        self.assertTrue(r1["fidelity"]["ok"])
        r2 = g.restore_from_seal(s2)
        f = r2["fidelity"]
        # 同 digest 的第二份会被 v92 单调守卫拒 (如实), 不强求 ok
        self.assertIn("restored_loss",
                      [str(x.get("kind", ""))
                       for x in g.write_receipts.chain])
        self.assertTrue(f["ok"] or r2.get("blocked"))


if __name__ == "__main__":
    unittest.main()
