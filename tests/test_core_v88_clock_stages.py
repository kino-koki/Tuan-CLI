# -*- coding: utf-8 -*-
"""v88 回归: 时钟异常守卫 + 多级闸门裁决账。

锁死的真实缺口:
1. 姿态预算 / 决策证明包 / 恢复凭证 / 信号桥节流全读 wall clock;
   时钟回拨让 `now - last_probe >= 30` 长期不成立 -> 隔离探测静默,
   新失血不再被采集。几乎没人把"改系统时间"当 agent harness 的
   制动器攻击面。
2. 主链是 security -> execution -> dispatch 多级串联, 现有证据只
   覆盖后两级; 跳级或"某级拒绝后仍出现后级放行"时链内哈希、
   姿态预算、grant_dispatch 都可能依然自洽。
3. 裁决账按工具名分组会把同一工具的多次调用误判 stage_reordered
   (真接线门禁抓出来的真实缺陷), 必须按调用实例分组。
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

from tuan_cli.core.adjudication_ledger import (STAGES, AdjudicationLedger,
                                               report as adj_report)
from tuan_cli.core.clock_guard import ClockGuard, report as clock_report
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.posture_budget import BLEED_WEIGHTS
from tuan_cli.core.tool_executor import ToolExecutor

CTX = types.SimpleNamespace(session_id="s-v88", workspace="",
                            diagnostic=False)


class _Reg:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def dispatch(self, name: str, args: Any, ctx: Any) -> str:
        self.calls.append(name)
        return "OK"


def _executor():
    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)

    def call(name: str = "probe") -> str:
        ex.execute_batch([{"id": "t1", "function": {
            "name": name, "arguments": "{}"}}], CTX)
        return str(msgs[-1]["content"]) if msgs else ""

    return reg, msgs, ex, call


class T01_ClockGuard(unittest.TestCase):
    def test_states_and_monotonic_now(self):
        wall, mono = [1000.0], [0.0]
        cg = ClockGuard(wall=lambda: wall[0], mono=lambda: mono[0],
                        tolerance=0.5)

        def step(dw: float, dm: float = 1.0):
            wall[0] += dw
            mono[0] += dm
            return cg.check(), cg.now()

        s0, n0 = step(0.0, 0.0)
        s1, n1 = step(1.0)
        s2, n2 = step(-30.0)
        skew_at_backward = cg.last_skew
        s3, n3 = step(1.0)
        s4, n4 = step(60.0)
        self.assertEqual((s0, s1, s2, s3, s4),
                         ("ok", "ok", "backward", "backward", "forward"))
        self.assertTrue(n0 < n1 < n2 < n3 < n4)
        self.assertLess(skew_at_backward, 0)
        self.assertGreater(cg.last_skew, 0)
        self.assertTrue(cg.verify()["ok"])
        self.assertEqual(cg.stats["backward"], 2)
        self.assertEqual(cg.stats["forward"], 1)
        self.assertEqual(clock_report()["name"], "clock_guard")
        self.assertIn("clock_skew", BLEED_WEIGHTS)

    def test_chain_tamper_red(self):
        wall, mono = [100.0], [0.0]
        cg = ClockGuard(wall=lambda: wall[0], mono=lambda: mono[0])
        cg.check(); mono[0] += 1; cg.check()
        q = copy.deepcopy(cg.chain)
        q[1]["state"] = "bogus"
        cg2 = ClockGuard(); cg2.chain = q
        self.assertFalse(cg2.verify()["ok"])
        q2 = copy.deepcopy(cg.chain)
        q2[0]["hash"] = "deadbeef"
        cg3 = ClockGuard(); cg3.chain = q2
        self.assertFalse(cg3.verify()["ok"])
        q3 = copy.deepcopy(cg.chain)
        q3[1]["mono"] = -1.0
        cg4 = ClockGuard(); cg4.chain = q3
        self.assertFalse(cg4.verify()["ok"])

    def test_gate_check_clock_dedup_and_throttle_reset(self):
        wall, mono = [1000.0], [0.0]
        g = ExecutionGate("clock", workspace="")
        g.clock_guard = ClockGuard(wall=lambda: wall[0],
                                   mono=lambda: mono[0], tolerance=0.5)
        g._last_signal_probe = 1040.0  # noqa: SLF001 - 模拟已探测过的基准

        def step(dw, dm=1.0):
            wall[0] += dw
            mono[0] += dm
            return g.check_clock()

        step(0, 0)
        self.assertEqual(step(1.0), "ok")
        self.assertEqual(step(-30.0), "backward")
        self.assertEqual(step(1.0), "backward")
        self.assertEqual(g._last_signal_probe, 0.0)  # noqa: SLF001
        skew = [x for x in g.dossier.records()
                if x.kind == "posture_change"
                and "clock_skew" in str(x.payload)]
        self.assertEqual(len(skew), 1)  # 水位去重, 连续异常只记一次
        self.assertEqual(g.posture.posture, "degraded")
        self.assertTrue(g.posture.verify_chain()["ok"])
        self.assertTrue(g.clock_guard.verify()["ok"])


class T02_Adjudication(unittest.TestCase):
    def test_stage_invariants(self):
        self.assertEqual(STAGES, ("security", "execution", "dispatch"))

        def build(seq):
            led = AdjudicationLedger()
            for t, s, a in seq:
                led.note(t, s, a)
            return led

        clean = build([("p", "security", True), ("p", "execution", True),
                       ("p", "dispatch", True)])
        self.assertTrue(clean.verify().ok)
        deny = build([("p", "security", False)])
        self.assertTrue(deny.verify().ok)
        self.assertNotEqual(clean.verify().digest, deny.verify().digest)
        skip = build([("p", "execution", True), ("p", "dispatch", True)])
        self.assertIn("stage_skipped",
                      [x["rule"] for x in skip.verify().violations])
        override = build([("p", "security", True),
                          ("p", "execution", False),
                          ("p", "dispatch", True)])
        self.assertIn("deny_overridden",
                      [x["rule"] for x in override.verify().violations])
        orphan = build([("p", "dispatch", True)])
        self.assertIn("dispatch_unadjudicated",
                      [x["rule"] for x in orphan.verify().violations])
        self.assertEqual(adj_report()["name"], "adjudication_ledger")
        self.assertIn("gate_stage_gap", BLEED_WEIGHTS)

    def test_invocation_grouping_not_tool_name(self):
        led = AdjudicationLedger()
        seq = [("p", "security", True), ("p", "execution", True),
               ("p", "dispatch", True)]
        for t, s, a in seq:
            led.note(t, s, a)
        v1 = led.verify()
        self.assertTrue(v1.ok and v1.groups == 1)
        for t, s, a in seq:
            led.note(t, s, a)
        v2 = led.verify()
        self.assertTrue(v2.ok and v2.groups == 2)
        self.assertNotEqual(v1.digest, v2.digest)
        self.assertTrue(led.verify_claim(v2.to_dict())["ok"])
        bad = v2.to_dict()
        bad["digest"] = "deadbeef"
        self.assertFalse(led.verify_claim(bad)["ok"])
        q = copy.deepcopy(led.chain)
        q[0]["allowed"] = False
        led2 = AdjudicationLedger(); led2.chain = q
        self.assertFalse(led2.verify().ok)


class T03_MainChain(unittest.TestCase):
    def test_wired_and_clean(self):
        reg, msgs, ex, call = _executor()
        self.assertEqual(call(), "OK")
        self.assertEqual(call("read_file"), "OK")
        gate = ex._execution_gate
        self.assertIsNotNone(gate.clock_guard)
        self.assertIsNotNone(ex.adjudication.bleed_sink)
        v = ex.adjudication.verify()
        self.assertTrue(v.ok and v.groups == 2)
        self.assertEqual(reg.calls, ["probe", "read_file"])
        self.assertEqual(call("probe"), "OK")
        self.assertTrue(ex.adjudication.verify().ok)
        self.assertEqual(ex.adjudication.verify().groups, 3)

    def test_stage_gap_feeds_bleed_and_brakes_dispatch(self):
        reg, msgs, ex, call = _executor()
        self.assertEqual(call(), "OK")
        gate = ex._execution_gate
        before = len(reg.calls)
        ex.adjudication.note("bogus", "execution", True)
        v = ex.adjudication.verify()
        self.assertFalse(v.ok)
        self.assertTrue(any(x["rule"] == "stage_skipped"
                           for x in v.violations))
        self.assertTrue(any("gate_stage_gap" in str(x.payload)
                            for x in gate.dossier.records()
                            if x.kind == "posture_change"))
        out = call()
        self.assertIn("执行决策闸门拦截", out)
        self.assertEqual(len(reg.calls), before)


if __name__ == "__main__":
    unittest.main()
