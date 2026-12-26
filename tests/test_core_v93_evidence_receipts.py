# -*- coding: utf-8 -*-
"""v93 回归: 证据写入回执 + 元账本 fail-closed + 并发消费原子性。

锁死的真实缺口（实测复现）：把 ``DecisionDossier.append`` 在写
``effect`` 回执时注入成抛异常后，``dossier.verify()`` /
``ledgers.verify()`` / ``anchor_ledgers()`` / ``arguments.verify()``
**全部 ok=True** —— 每条链只知道自己实际写了什么，没有任何一层持有
"调用方期望写几条"的独立真值。v90 的 batch_conservation 是并行批次
聚合计数，定位不到具体哪次写入丢了，也不覆盖串行路径与
``observe_bleed`` 自己的姿势回执。

接线时抓出的第二个真实缺陷：``ArgumentBinder.verify_dispatch`` 的
"查找未消费 bind → 落定 dispatch_check" 分两步，v90 只把单条链写入
原子化；40 个同名 probe 并发时多个线程读到同一份 bind 快照、消费
同一个 open_binds[0]，触发 duplicate_consumption 假阳性 →
argument_drift 失血 → 正常并发会话被拉到 degraded，只剩 1 次
dispatch。修法是把整个查找+落定放进同一把 RLock。
"""
from __future__ import annotations

import concurrent.futures
import copy
import sys
import types
import unittest
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core.evidence_write_receipt import (
    SinkBleedWindow, WriteReceiptLedger, report)
from tuan_cli.core.posture_budget import BLEED_WEIGHTS
from tuan_cli.core.session_seal import seal_gate
from tuan_cli.core.tool_executor import ToolExecutor

CTX = types.SimpleNamespace(session_id="s-v93", workspace="",
                            diagnostic=False)


class _Reg:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, name: str) -> Any:
        return types.SimpleNamespace(read_only=True)

    def dispatch(self, name: str, args: Any, ctx: Any) -> str:
        self.calls.append(name)
        return "OK"


def _build():
    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    g = ex._execution_gate_obj(CTX)  # noqa: SLF001
    return ex, g, reg, msgs


class T01_Unit(unittest.TestCase):
    def test_report_and_weight(self):
        self.assertEqual(report()["name"], "evidence_write_receipt")
        self.assertIn("lost_write", report()["rules"])
        self.assertIn("evidence_sink_failure", BLEED_WEIGHTS)

    def test_append_only_and_gaps(self):
        led = WriteReceiptLedger()
        s1, _ = led.issue("dossier", "decision", expected_len=1)
        led.confirm(s1, 1)
        s2, _ = led.issue("dossier", "effect", expected_len=2)
        led.lose(s2, "RuntimeError")
        v = led.verify()
        self.assertFalse(v["ok"])
        self.assertEqual((v["issued"], v["lost"], v["pending"]), (2, 1, 0))
        self.assertIn("lost_write", [x["rule"] for x in v["problems"]])
        gaps = led.gaps()
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["kind"], "effect")
        self.assertEqual(gaps[0]["exc_kind"], "RuntimeError")
        self.assertEqual(gaps[0]["expected_len"], 2)
        self.assertEqual(len(led.chain), 4)  # append-only, 无就地改写

    def test_settlement_invariants(self):
        led = WriteReceiptLedger()
        s0, _ = led.issue("dossier", "decision", expected_len=1)
        led.confirm(s0, 1)
        led._append({"kind": "settlement", "issue_seq": s0,
                     "state": "confirmed", "actual_len": 1,
                     "exc_kind": ""})
        led.confirm(99, 1)
        s1, _ = led.issue("dossier", "effect", expected_len=1)
        rules = [x["rule"] for x in led.verify()["problems"]]
        self.assertIn("duplicate_settlement", rules)
        self.assertIn("orphan_settlement", rules)
        self.assertIn("missing_confirm", rules)
        self.assertGreater(s1, 0)
        led2 = WriteReceiptLedger()
        s, _ = led2.issue("dossier", "effect", expected_len=1)
        led2.confirm(s, 99)
        self.assertIn("expected_len_mismatch",
                      [x["rule"] for x in led2.verify()["problems"]])

    def test_claim_and_chain_tamper(self):
        led = WriteReceiptLedger()
        s, _ = led.issue("dossier", "effect", expected_len=1)
        led.confirm(s, 1)
        v = led.verify()
        self.assertTrue(led.verify_claim(v)["ok"])
        for key, val in (("digest", "deadbeef"), ("lost", 1),
                         ("ok", False)):
            bad = dict(v); bad[key] = val
            self.assertFalse(led.verify_claim(bad)["ok"])
        q = copy.deepcopy(led.chain)
        q[0]["component"] = "rogue"
        l2 = WriteReceiptLedger(); l2.chain = q
        self.assertFalse(l2.verify()["ok"])

    def test_meta_failure_and_window(self):
        led = WriteReceiptLedger()
        led._append = lambda b: (_ for _ in ()).throw(RuntimeError("meta"))
        seq, bad = led.issue("dossier", "effect", expected_len=1)
        self.assertTrue(bad)
        self.assertEqual(seq, 0)
        self.assertEqual(led.meta_failures, 1)
        self.assertIn("meta_ledger_failure",
                      [x["rule"] for x in led.verify()["problems"]])
        w = SinkBleedWindow()
        self.assertTrue(w.should_bleed("dossier"))
        self.assertFalse(w.should_bleed("dossier"))
        self.assertEqual(w.stats, {"bleeds": 1, "suppressed": 1})
        w.clear("dossier")
        self.assertTrue(w.should_bleed("dossier"))

    def test_concurrent_issue(self):
        led = WriteReceiptLedger()

        def work(i: int) -> None:
            s, _b = led.issue("dossier", "effect", expected_len=i + 1)
            led.confirm(s, i + 1)

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as p:
            list(p.map(work, range(60)))
        self.assertTrue(led.verify()["ok"])
        self.assertEqual(led.verify()["issued"], 60)


class T02_MainChain(unittest.TestCase):
    def test_clean_receipts(self):
        ex, g, reg, msgs = _build()
        ex.execute_batch([{"id": "t%d" % i, "function": {
            "name": "probe", "arguments": "{}"}} for i in range(3)], CTX)
        v = g.write_receipts.verify()
        self.assertEqual(len(reg.calls), 3)
        self.assertTrue(v["ok"])
        self.assertGreaterEqual(v["issued"], 6)
        self.assertEqual(v["lost"], 0)
        self.assertEqual(g.posture.posture, "normal")
        self.assertEqual(len(g.ledgers.names), 7)
        self.assertIn("write_receipts", g.ledgers.names)
        self.assertIn("write_receipts",
                      seal_gate(g)["seal"]["ledger_manifest"]["chains"])

    def test_lost_write_becomes_explicit_receipt_and_brakes(self):
        ex, g, reg, msgs = _build()
        d = g.dossier
        orig = d.append
        state = {"n": 0}

        def broken(kind: str, **kw: Any) -> Any:
            if kind == "effect":
                state["n"] += 1
                raise RuntimeError("sink write failed")
            return orig(kind, **kw)

        d.append = broken
        ex.execute_batch([{"id": "t1", "function": {
            "name": "probe", "arguments": "{}"}}], CTX)
        v = g.write_receipts.verify()
        bleeds = [x.payload.get("kind") for x in g.dossier.records()
                  if x.kind == "posture_change"]
        self.assertEqual((len(reg.calls), state["n"]), (1, 1))
        self.assertFalse(v["ok"])
        self.assertEqual(v["lost"], 1)
        gaps = g.write_receipts.gaps()
        self.assertEqual(gaps[0]["kind"], "effect")
        self.assertEqual(gaps[0]["exc_kind"], "RuntimeError")
        self.assertIn("evidence_sink_failure", bleeds)
        self.assertTrue(g.write_receipts.verify_claim(v)["ok"])
        # 诚实: 别的证据链全绿, 不假装它们坏了
        self.assertTrue(g.verify()["ok"])
        self.assertTrue(g.ledgers.verify().ok)
        self.assertTrue(g.arguments.verify().ok)
        # 制动轮: dispatch 真被拦
        ex.execute_batch([{"id": "t2", "function": {
            "name": "probe", "arguments": "{}"}}], CTX)
        self.assertEqual(len(reg.calls), 1)
        self.assertIn("执行决策闸门拦截", str(msgs[-1]["content"]))
        self.assertEqual(g.sink_window.stats["bleeds"], 1)

    def test_meta_ledger_failure_fail_closed_same_round(self):
        ex, g, reg, msgs = _build()
        g.write_receipts._append = (  # noqa: SLF001 - 测试内变异负例
            lambda b: (_ for _ in ()).throw(RuntimeError("meta")))
        ex.execute_batch([{"id": "t1", "function": {
            "name": "probe", "arguments": "{}"}}], CTX)
        self.assertEqual(len(reg.calls), 0)
        self.assertGreater(g.write_receipts.meta_failures, 0)
        self.assertFalse(g._guard_healthy)  # noqa: SLF001
        self.assertIn("凭证账本异常", str(msgs[-1]["content"]))
        self.assertIn("meta_ledger_failure",
                      [x["rule"] for x in
                       g.write_receipts.verify()["problems"]])

    def test_concurrent_consumption_atomic(self):
        """v93 接线时抓出的真缺陷: 40 个同名 probe 全 dispatch。"""
        ex, g, reg, msgs = _build()
        ex.execute_batch([{"id": "t%d" % i, "function": {
            "name": "probe", "arguments": "{}"}} for i in range(40)], CTX)
        self.assertEqual(len(reg.calls), 40)
        self.assertTrue(g.arguments.verify().ok)
        self.assertTrue(g.write_receipts.verify()["ok"])
        self.assertTrue(ex.last_concurrency_audit["ok"])
        self.assertEqual(g.posture.posture, "normal")

    def test_bad_receipt_chain_refuses_seal(self):
        ex, g, reg, msgs = _build()
        g.write_receipts.chain.append({"bogus": True})
        out = seal_gate(g)
        self.assertFalse(out["ok"])
        self.assertIn("chain not verifiable", out["reason"])
        self.assertIn("write_receipts", out["reason"])


if __name__ == "__main__":
    unittest.main()
