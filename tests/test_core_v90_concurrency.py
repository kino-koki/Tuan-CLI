# -*- coding: utf-8 -*-
"""v90 回归: 真并发链原子性 + 交织归因 + 批次计数守恒。

锁死的真实缺口:
1. v88/v89 三本新账 (adjudication / arguments / ledgers) 都是普通
   list, 而 ToolExecutor._execute_parallel 用 ThreadPoolExecutor 真并发;
   ExecutionGate 的 RLock 只保护 gate 内部, 锁外三本账没有保护。
2. 更隐蔽的是 **inv 串组**: 只把 "_inv 自增" 放进锁、后续阶段仍读
   全局 _inv, 一个调用的 security 拿到 inv=16 而它的 execution 读到
   别的线程推到的 inv=20 -> 被误判 stage_skipped 并喂回
   gate_stage_gap 失血 (假阳性制动), 真篡改也混进并发噪声里无法归因。
3. 极简 registry 桩若没有 get() 返回 read_only=True, execute_batch
   会把所有调用判成写工具走**串行**分支 —— 之前几轮的"真跑主链"
   根本没覆盖 ThreadPoolExecutor 路径 (门禁桩已修正)。
"""
from __future__ import annotations

import concurrent.futures
import sys
import types
import unittest
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core.adjudication_ledger import AdjudicationLedger
from tuan_cli.core.argument_binding import ArgumentBinder
from tuan_cli.core.chain_atomicity import (batch_conservation, classify,
                                           counts, delta, interleave_stats,
                                           recompute, report)
from tuan_cli.core.ledger_registry import LedgerRegistry
from tuan_cli.core.tool_executor import ToolExecutor

CTX = types.SimpleNamespace(session_id="s-v90", workspace="",
                            diagnostic=False)


class _Reg:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, name: str) -> Any:
        return types.SimpleNamespace(read_only=True)

    def dispatch(self, name: str, args: Any, ctx: Any) -> str:
        self.calls.append(name)
        return "OK"


def _executor():
    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    return reg, msgs, ToolExecutor(registry=reg, messages=msgs)


class T01_Atomicity(unittest.TestCase):
    def test_concurrent_notes_stay_grouped(self):
        for _ in range(4):
            a = AdjudicationLedger()

            def work(i: int) -> None:
                a.note("t%d" % i, "security", True)
                a.note("t%d" % i, "execution", True)
                a.note("t%d" % i, "dispatch", True)

            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=16) as pool:
                list(pool.map(work, range(60)))
            v = a.verify()
            stats = interleave_stats(a.chain)
            self.assertTrue(v.ok, [x["rule"] for x in v.violations])
            self.assertEqual(v.groups, 60)
            self.assertGreater(stats["writers"], 1)
            self.assertGreater(stats["switches"], 0)
            self.assertTrue(all("writer" in r for r in a.chain))

    def test_concurrent_bind_anchor_chains(self):
        b, lr = ArgumentBinder(), LedgerRegistry()
        lr.register("arguments", lambda: str(b.verify().digest),
                    lambda: len(b.chain), instance=lambda: str(id(b)),
                    lock=b.lock)

        def work(i: int) -> None:
            b.bind("t%d" % i, "{}", decision_seq=i)
            b.verify_dispatch("t%d" % i, "{}")
            lr.anchor()

        with concurrent.futures.ThreadPoolExecutor(
                max_workers=16) as pool:
            list(pool.map(work, range(60)))
        self.assertTrue(b.verify().ok)
        self.assertEqual(b.verify().binds, 60)
        self.assertEqual(b.verify().consumed, 60)
        self.assertTrue(lr.verify().ok)
        self.assertEqual(lr.verify().epoch, 60)

    def test_unlocked_interleave_is_detected_not_washed(self):
        """无锁负例: 交织不被洗白, 归因给"先查写入原子性"。"""
        class _NoLock:
            def __enter__(self) -> None:
                return None

            def __exit__(self, *a: Any) -> None:
                return None

        loose = AdjudicationLedger()
        loose._lock = _NoLock()  # noqa: SLF001 - 测试内变异负例

        def work(i: int) -> None:
            loose.note("t%d" % i, "security", True)
            loose.note("t%d" % i, "execution", True)
            loose.note("t%d" % i, "dispatch", True)

        with concurrent.futures.ThreadPoolExecutor(
                max_workers=16) as pool:
            list(pool.map(work, range(60)))
        stats = interleave_stats(loose.chain)
        self.assertTrue(stats["concurrent"])
        c = classify(loose.chain, [{"rule": "stage_skipped"}])
        self.assertEqual(c["verdict"], "semantic_under_concurrency")
        self.assertFalse(c["ok"])
        self.assertIn("原子性", c["items"][0]["remedy"])


class T02_Attribution(unittest.TestCase):
    def test_four_way(self):
        recs = [{"seq": 1, "writer": "w1", "hash": "a"},
                {"seq": 2, "writer": "w2", "hash": "b"}]
        clean = classify(recs, [])
        tamper = classify(recs, [{"rule": "hash_mismatch"}])
        semantic = classify(recs, [{"rule": "stage_skipped"}])
        mixed = classify(recs, [{"rule": "hash_mismatch"},
                                {"rule": "stage_skipped"}])
        self.assertEqual(clean["verdict"], "clean")
        self.assertTrue(clean["ok"])
        self.assertEqual(tamper["verdict"], "post_hoc_tamper")
        self.assertFalse(tamper["ok"])
        self.assertEqual(semantic["verdict"],
                         "semantic_under_concurrency")
        self.assertFalse(semantic["ok"])
        self.assertEqual(mixed["verdict"], "mixed")
        self.assertTrue(all(x["digest"] for x in
                            (clean, tamper, semantic, mixed)))

    def test_recompute_and_tamper(self):
        recs = [{"seq": 1, "writer": "w1"}, {"seq": 2, "writer": "w2"}]
        c = classify(recs, [])
        self.assertTrue(recompute(recs, [], c)["ok"])
        bad = dict(c)
        bad["digest"] = "deadbeef"
        self.assertFalse(recompute(recs, [], bad)["ok"])
        bad2 = dict(c)
        bad2["verdict"] = "post_hoc_tamper"
        self.assertFalse(recompute(recs, [], bad2)["ok"])

    def test_interleave_stats(self):
        self.assertFalse(interleave_stats([
            {"writer": "w1"}, {"writer": "w1"}])["concurrent"])
        s = interleave_stats([{"writer": "w1"}, {"writer": "w2"},
                              {"writer": "w1"}])
        self.assertEqual(s["writers"], 2)
        self.assertEqual(s["switches"], 2)
        self.assertTrue(s["concurrent"])


class T03_Conservation(unittest.TestCase):
    def test_expected_and_gaps(self):
        good = batch_conservation(n_calls=10, binds=10,
                                  dispatch_checks=10, stage_notes=30,
                                  epochs=10)
        self.assertTrue(good["ok"])
        self.assertEqual(good["expected"], good["actual"])
        for kw in ({"binds": 9}, {"dispatch_checks": 9},
                   {"stage_notes": 29}, {"epochs": 9}):
            args = dict(n_calls=10, binds=10, dispatch_checks=10,
                        stage_notes=30, epochs=10)
            args.update(kw)
            bad = batch_conservation(**args)
            self.assertFalse(bad["ok"])
            self.assertTrue(bad["gaps"])
        self.assertFalse(batch_conservation(
            n_calls=0, binds=0, dispatch_checks=0, stage_notes=0,
            epochs=0)["ok"])

    def test_counts_and_delta(self):
        a, b, lr = AdjudicationLedger(), ArgumentBinder(), LedgerRegistry()
        a.note("p", "security", True)
        b.bind("p", "{}", decision_seq=1)
        c0 = counts(adjudication=a, arguments=b, ledgers=lr)
        for i in range(2):
            b.bind("q%d" % i, "{}", decision_seq=i + 2)
            b.verify_dispatch("q%d" % i, "{}")
            a.note("q%d" % i, "security", True)
            a.note("q%d" % i, "execution", True)
            a.note("q%d" % i, "dispatch", True)
            lr.anchor()
        c1 = counts(adjudication=a, arguments=b, ledgers=lr)
        self.assertEqual(delta(c0, c1), {
            "binds": 2, "dispatch_checks": 2,
            "stage_notes": 6, "epochs": 2})


class T04_MainChain(unittest.TestCase):
    def test_real_parallel_batch(self):
        reg, msgs, ex = _executor()
        n = 40
        calls = [{"id": "t%d" % i, "function": {
            "name": "probe", "arguments": "{}"}} for i in range(n)]
        ex.execute_batch(calls, CTX)
        g = ex._execution_gate
        audit = ex.last_concurrency_audit
        self.assertIsNotNone(audit)
        self.assertTrue(audit["stats"]["concurrent"])
        self.assertGreater(audit["stats"]["writers"], 1)
        self.assertGreater(audit["stats"]["switches"], 0)
        self.assertEqual(len(reg.calls), n)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["verdict"], "clean")
        self.assertTrue(audit["verify"]["ok"])
        self.assertTrue(audit["conservation"]["ok"])
        self.assertEqual(audit["conservation"]["actual"],
                         {"binds": n, "dispatch_checks": n,
                          "stage_notes": 3 * n, "epochs": n})
        self.assertTrue(ex.adjudication.verify().ok)
        self.assertEqual(ex.adjudication.verify().groups, n)
        self.assertTrue(g.arguments.verify().ok)
        self.assertTrue(g.ledgers.verify().ok)
        self.assertEqual(g.ledgers.verify().epoch, n)
        self.assertEqual(g.posture.posture, "normal")
        self.assertFalse([x for x in g.dossier.records()
                          if x.kind == "posture_change"])
        self.assertEqual(report()["name"], "chain_atomicity")

    def test_serial_path_unchanged(self):
        """写工具走串行分支, 不产生并发审计 (如实标 None)。"""
        class _W:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def get(self, name: str) -> Any:
                return types.SimpleNamespace(read_only=False)

            def dispatch(self, name: str, args: Any, ctx: Any) -> str:
                self.calls.append(name)
                return "OK"
        w = _W()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=w, messages=msgs)
        for i in range(3):
            ex.execute_batch([{"id": "t%d" % i, "function": {
                "name": "write", "arguments": "{}"}}], CTX)
        self.assertEqual(len(w.calls), 3)
        g = ex._execution_gate
        self.assertTrue(g.arguments.verify().ok)


if __name__ == "__main__":
    unittest.main()
