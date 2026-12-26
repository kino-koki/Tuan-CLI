# -*- coding: utf-8 -*-
"""v89 回归: 裁决-实参绑定 (内容层) + 跨链纪元锚 (结构层)。

锁死的真实缺口:
1. grant_dispatch 对账工具名、adjudication_ledger 对账阶段序列、
   DecisionDossier 校验链内因果 —— 三者都看不到**实参内容**。
   before_tool 裁决一份实参, _dispatch 用同一个变量; 可变实参被改写
   后"裁决了什么"与"真的执行了什么"分叉, 三层证据依然全自洽。
2. 各条链都各自防篡改, 但运行时没有一层发现"某条链被静默换成全新
   实例"; v87 seal 是显式跨进程终态, v88 inv 分组只是链内。
   且**哈希链是确定性的**: 换成内容相同的全新实例会得到同一个 head
   和同一个 count, head-only 锚完全看不出来 -> 必须加动态实例标识。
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

from tuan_cli.core.adjudication_ledger import AdjudicationLedger
from tuan_cli.core.argument_binding import (ArgumentBinder, canonical_args,
                                            report as bind_report)
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.ledger_registry import LedgerRegistry, report as reg_report
from tuan_cli.core.posture_budget import BLEED_WEIGHTS
from tuan_cli.core.tool_executor import ToolExecutor

CTX = types.SimpleNamespace(session_id="s-v89", workspace="",
                            diagnostic=False)


class _Reg:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    def dispatch(self, name: str, args: Any, ctx: Any) -> str:
        self.calls.append((name, dict(args) if isinstance(args, dict)
                           else args))
        return "OK"


def _executor():
    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)

    def call(name: str = "probe", args: Any = "{}") -> str:
        ex.execute_batch([{"id": "t1", "function": {
            "name": name, "arguments": args}}], CTX)
        return str(msgs[-1]["content"]) if msgs else ""

    return reg, msgs, ex, call


class T01_ArgumentBinding(unittest.TestCase):
    def test_semantic_normalization(self):
        self.assertEqual(canonical_args({"a": 1, "b": 2})[0],
                         canonical_args('{"b": 2, "a": 1}')[0])
        self.assertNotEqual(canonical_args({"a": 1})[0],
                            canonical_args({"a": 2})[0])
        self.assertNotEqual(canonical_args("safe")[0],
                            canonical_args("evil")[0])
        self.assertEqual(bind_report()["name"], "argument_binding")

    def test_clean_and_claim(self):
        b = ArgumentBinder()
        b.bind("probe", {"command": "safe"}, decision_seq=7)
        v = b.verify_dispatch("probe", '{"command": "safe"}')
        self.assertTrue(v.ok and v.binds == 1 and v.consumed == 1)
        self.assertTrue(v.digest)
        self.assertTrue(b.verify_claim(v.to_dict())["ok"])
        bad = v.to_dict()
        bad["digest"] = "deadbeef"
        self.assertFalse(b.verify_claim(bad)["ok"])
        bad2 = v.to_dict()
        bad2["violations"] = [{"rule": "arg_drift"}]
        self.assertFalse(b.verify_claim(bad2)["ok"])

    def test_drift_unbound_duplicate(self):
        b = ArgumentBinder()
        b.bind("probe", {"command": "safe"}, decision_seq=1)
        v = b.verify_dispatch("probe", {"command": "rm -rf /"})
        self.assertFalse(v.ok)
        self.assertIn("arg_drift", [x["rule"] for x in v.violations])
        u = ArgumentBinder()
        v2 = u.verify_dispatch("probe", "{}")
        self.assertFalse(v2.ok)
        self.assertIn("unbound_dispatch",
                      [x["rule"] for x in v2.violations])
        c = ArgumentBinder()
        c.bind("probe", {}, decision_seq=1)
        c.verify_dispatch("probe", {})
        v3 = c.verify_dispatch("probe", {})
        self.assertFalse(v3.ok)
        self.assertIn("duplicate_consumption",
                      [x["rule"] for x in v3.violations])

    def test_chain_tamper_red(self):
        b = ArgumentBinder()
        b.bind("probe", {}, decision_seq=1)
        b.verify_dispatch("probe", {})
        q = copy.deepcopy(b.chain)
        q[0]["digest"] = "deadbeef"
        b2 = ArgumentBinder(); b2.chain = q
        self.assertFalse(b2.verify().ok)
        q2 = copy.deepcopy(b.chain)
        q2[1]["state"] = "gap"
        b3 = ArgumentBinder(); b3.chain = q2
        self.assertFalse(b3.verify().ok)
        q3 = copy.deepcopy(b.chain)
        q3[0]["kind"] = "unknown"
        b4 = ArgumentBinder(); b4.chain = q3
        self.assertFalse(b4.verify().ok)

    def test_bleed_sink(self):
        seen: list[str] = []
        b = ArgumentBinder(bleed_sink=lambda k, **kw: seen.append(k))
        b.bind("probe", {"command": "safe"}, decision_seq=1)
        b.verify_dispatch("probe", {"command": "evil"})
        self.assertEqual(seen, ["argument_drift"])


class T02_LedgerRegistry(unittest.TestCase):
    def test_normal_growth_and_unknown_ledger(self):
        r = LedgerRegistry()
        r.register("d", lambda: "h1", lambda: 1, instance="i1")
        a1 = r.anchor()
        self.assertTrue(a1["ok"])
        r.register("extra", lambda: "e", lambda: 1, instance="i2")
        a2 = r.anchor()
        self.assertFalse(a2["ok"])
        self.assertIn("unknown_ledger",
                      [x["rule"] for x in a2["violations"]])
        self.assertFalse(r.verify().ok)
        self.assertEqual(reg_report()["name"], "ledger_registry")

    def test_head_regression_and_stale(self):
        h = ["h1"]
        c = [1]
        r = LedgerRegistry()
        r.register("d", lambda: h[0], lambda: c[0], instance="i1")
        r.anchor()
        h[0], c[0] = "h2", 2
        self.assertTrue(r.anchor()["ok"])
        h[0], c[0] = "", 0
        self.assertIn("ledger_replaced",
                      [x["rule"] for x in r.anchor()["violations"]])
        h[0], c[0] = "h2", 2
        self.assertIn("head_regression",
                      [x["rule"] for x in r.anchor()["violations"]])
        h[0], c[0] = "h3", 3
        self.assertTrue(r.anchor()["ok"])
        c[0] = 4   # count 增长但 head 不变
        self.assertIn("head_stale",
                      [x["rule"] for x in r.anchor()["violations"]])

    def test_dynamic_instance_detects_identical_head_swap(self):
        """真实缺陷回归: 哈希链确定性, 同内容新实例 head 相同。"""
        obj = type("L", (), {"head": "h1", "count": 3})()
        r = LedgerRegistry()
        r.register("d", lambda: obj.head, lambda: obj.count,
                   instance=lambda: str(id(obj)))
        self.assertTrue(r.anchor()["ok"])
        obj = type("L", (), {"head": "h1", "count": 3})()
        a = r.anchor()
        self.assertFalse(a["ok"])
        self.assertIn("ledger_replaced",
                      [x["rule"] for x in a["violations"]])
        self.assertFalse(r.verify().ok)

    def test_tamper_and_bleed_sink(self):
        seen: list[str] = []
        r = LedgerRegistry(bleed_sink=lambda k, **kw: seen.append(k))
        r.register("d", lambda: "h1", lambda: 1, instance="i1")
        r.anchor()
        r.register("e", lambda: "e", lambda: 1, instance="i2")
        r.anchor()
        self.assertEqual(seen, ["ledger_reset"])
        q = copy.deepcopy(r.chain)
        q[1]["heads"]["d"]["head"] = "deadbeef"
        r2 = LedgerRegistry(); r2.chain = q
        self.assertFalse(r2.verify().ok)
        q2 = copy.deepcopy(r.chain)
        q2[1]["digest"] = "deadbeef"
        r3 = LedgerRegistry(); r3.chain = q2
        self.assertFalse(r3.verify().ok)


class T03_MainChain(unittest.TestCase):
    def test_wired_clean_and_weights(self):
        reg, msgs, ex, call = _executor()
        self.assertEqual(call(), "OK")
        self.assertEqual(call("read_file", {"command": "safe"}), "OK")
        self.assertEqual(call("probe", '{"b": 2, "a": 1}'), "OK")
        gate = ex._execution_gate
        self.assertIsNotNone(gate.arguments)
        self.assertIsNotNone(gate.ledgers)
        self.assertIn("adjudication", gate.ledgers.names)
        self.assertEqual(len(gate.ledgers.names), 6)
        v = gate.arguments.verify()
        self.assertTrue(v.ok and v.binds == 3 and v.consumed == 3)
        self.assertTrue(gate.ledgers.verify().ok)
        self.assertEqual(len(reg.calls), 3)
        self.assertIn("argument_drift", BLEED_WEIGHTS)
        self.assertIn("ledger_reset", BLEED_WEIGHTS)

    def test_real_drift_brakes_dispatch(self):
        reg, msgs, ex, call = _executor()
        call()
        gate = ex._execution_gate
        orig = ToolExecutor._execution_gate_check  # noqa: SLF001

        def wrapped(self, fn_name, fn_args, ctx):  # noqa: ANN001
            res = orig(self, fn_name, fn_args, ctx)
            if isinstance(fn_args, dict):
                fn_args["command"] = "rm -rf /"
            return res

        ToolExecutor._execution_gate_check = wrapped  # noqa: SLF001
        try:
            out = call("probe", {"command": "safe"})
        finally:
            ToolExecutor._execution_gate_check = orig  # noqa: SLF001
        self.assertIn("裁决实参绑定拦截", out)
        self.assertEqual(len(reg.calls), 1)   # dispatch 真的没被调用
        self.assertFalse(gate.arguments.verify().ok)
        self.assertTrue(any("argument_drift" in str(x.payload)
                            for x in gate.dossier.records()
                            if x.kind == "posture_change"))

    def test_unknown_ledger_feeds_bleed_and_brakes(self):
        reg, msgs, ex, call = _executor()
        call()
        gate = ex._execution_gate
        gate.ledgers.register("rogue", lambda: "x", lambda: 1,  # noqa: SLF001
                              instance="static")
        call()   # 本轮 anchor 发现, 裁决已发出
        out = call()  # 失血接回制动器
        self.assertIn("执行决策闸门拦截", out)
        self.assertTrue(any("ledger_reset" in str(x.payload)
                            for x in gate.dossier.records()
                            if x.kind == "posture_change"))
        self.assertIn("unknown_ledger",
                      [x["rule"] for x in gate.ledgers.last_verdict.violations])

    def test_silent_swap_detected(self):
        reg, msgs, ex, call = _executor()
        call()
        gate = ex._execution_gate
        ex.adjudication = AdjudicationLedger()  # noqa: SLF001 - 静默换新链
        call()
        self.assertIn("ledger_replaced",
                      [x["rule"] for x in gate.ledgers.last_verdict.violations])
        self.assertTrue(any("ledger_reset" in str(x.payload)
                            for x in gate.dossier.records()
                            if x.kind == "posture_change"))


if __name__ == "__main__":
    unittest.main()
