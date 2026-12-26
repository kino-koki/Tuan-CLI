# -*- coding: utf-8 -*-
"""v94 回归: 静默丢弃识别 + 证据 sink 失败硬 fail-closed + 并发下界语义。

锁死的真实缺口（实测复现）：

1. v93 只把"抛异常"路径凭证化。`DecisionDossier.append` 对非法 kind /
   跨会话 / 时间倒填是 **返回 None 静默丢弃**（不抛异常），v93 的
   `_receipted_append` 于是走 `confirm`，凭证里只留下一条离线的
   `expected_len_mismatch`；当轮 `lost=0` / `gaps=[]` / 无失血 /
   姿态 normal / dispatch 照走。
2. v93 抛异常路径只到 `degraded`，而 `degraded` 仍允许 benign dev
   commands / diagnostics —— `read_file` / `git_status` 照样 dispatch，
   证据链不完整却只是软降级。`_guard_healthy` 也仍是 True。

接线时抓出的第三处真实缺陷：把期望/实际长度对账提前到当轮后，
用全局 `length()` 做相等比较会在并发下撕裂（别的线程把记录数推高），
40 个并行调用被误判成 `silent_drop`、只剩 13 次 dispatch。改用
`append` 返回的 `DecisionRecord.seq` 作为**逐条**真值 + `floor`
下界语义后稳定。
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

from tuan_cli.core.evidence_write_receipt import (
    WriteReceiptLedger, report)
from tuan_cli.core.tool_executor import ToolExecutor

CTX = types.SimpleNamespace(session_id="s-v94", workspace="",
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


def _patch_silent(dossier: Any, kinds: tuple[str, ...]) -> None:
    orig = dossier.append

    def silent(kind: str, **kw: Any) -> Any:
        if kind in kinds:
            return None
        return orig(kind, **kw)

    dossier.append = silent


def _patch_boom(dossier: Any, kinds: tuple[str, ...]) -> None:
    orig = dossier.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind in kinds:
            raise RuntimeError("sink write failed")
        return orig(kind, **kw)

    dossier.append = boom


class T01_Unit(unittest.TestCase):
    def test_report_rules(self):
        rules = report()["rules"]
        self.assertIn("silent_drop", rules)
        self.assertIn("sink_failure_active", rules)
        self.assertIn("meta_ledger_failure", rules)

    def test_floor_vs_strict(self):
        led = WriteReceiptLedger()
        s, _ = led.issue("dossier", "effect", expected_len=2)
        led.confirm(s, 7, floor=True)  # 并发: 高于下界, 合法
        v = led.verify()
        self.assertTrue(v["ok"], v["problems"])
        self.assertTrue(v["rows"][1]["floor"])
        strict = WriteReceiptLedger()
        s2, _ = strict.issue("dossier", "effect", expected_len=1)
        strict.confirm(s2, 99)
        self.assertIn("expected_len_mismatch",
                      [x["rule"] for x in strict.verify()["problems"]])

    def test_silent_drop_settlement(self):
        led = WriteReceiptLedger()
        s, _ = led.issue("dossier", "effect", expected_len=2)
        led.lose(s, "silent_drop", actual_len=1, floor=True)
        led.note_sink_failure("silent_drop")
        v = led.verify()
        rules = [x["rule"] for x in v["problems"]]
        self.assertIn("lost_write", rules)
        self.assertIn("silent_drop", rules)
        self.assertIn("sink_failure_active", rules)
        self.assertEqual((v["lost"], v["sink_failures"]), (1, 1))
        self.assertEqual(led.gaps()[0]["actual_len"], 1)
        self.assertTrue(led.verify_claim(v)["ok"])
        bad = dict(v); bad["sink_failures"] = 0
        self.assertFalse(led.verify_claim(bad)["ok"])


class T02_MainChain(unittest.TestCase):
    def test_clean_concurrent_path(self):
        ex, g, reg, _msgs = _build()
        ex.execute_batch([{"id": "t%d" % i, "function": {
            "name": "probe", "arguments": "{}"}} for i in range(40)], CTX)
        v = g.write_receipts.verify()
        self.assertEqual(len(reg.calls), 40)
        self.assertTrue(v["ok"], v["problems"])
        self.assertEqual(v["lost"], 0)
        self.assertTrue(ex.last_concurrency_audit["ok"])
        self.assertEqual(g.posture.posture, "normal")
        self.assertFalse(g._evidence_sink_failed)  # noqa: SLF001

    def test_silent_drop_is_explicit_and_brakes_benign(self):
        ex, g, reg, msgs = _build()
        _patch_silent(g.dossier, ("effect",))
        ex.execute_batch([{"id": "t1", "function": {
            "name": "probe", "arguments": "{}"}}], CTX)
        v = g.write_receipts.verify()
        rules = [x["rule"] for x in v["problems"]]
        gaps = g.write_receipts.gaps()
        bleeds = [x.payload.get("kind") for x in g.dossier.records()
                  if x.kind == "posture_change"]
        self.assertEqual(len(reg.calls), 1)
        self.assertEqual(v["lost"], 1)
        self.assertIn("silent_drop", rules)
        self.assertIn("sink_failure_active", rules)
        self.assertEqual(gaps[0]["exc_kind"], "silent_drop")
        self.assertGreater(gaps[0]["expected_len"], gaps[0]["actual_len"])
        self.assertIn("evidence_sink_failure", bleeds)
        self.assertTrue(g._evidence_sink_failed)  # noqa: SLF001
        self.assertGreaterEqual(v["sink_failures"], 1)
        self.assertTrue(g.write_receipts.verify_claim(v)["ok"])
        # 关键: degraded 仍放行 benign 的绕行被堵死
        ex.execute_batch([{"id": "b1", "function": {
            "name": "read_file", "arguments": "{}"}},
            {"id": "b2", "function": {
                "name": "git_status", "arguments": "{}"}}], CTX)
        self.assertEqual(reg.calls, ["probe"])
        self.assertIn("证据写入失败", str(msgs[-1]["content"]))
        self.assertIn("执行决策闸门拦截", str(msgs[-1]["content"]))

    def test_raised_path_no_longer_soft_degraded(self):
        """v93 的抛异常路径也升级为硬 fail-closed。"""
        ex, g, reg, msgs = _build()
        _patch_boom(g.dossier, ("effect",))
        ex.execute_batch([{"id": "t1", "function": {
            "name": "probe", "arguments": "{}"}}], CTX)
        ex.execute_batch([{"id": "b1", "function": {
            "name": "read_file", "arguments": "{}"}}], CTX)
        self.assertEqual(reg.calls, ["probe"])
        self.assertIn(g.posture.posture, ("degraded", "fail_closed"))
        self.assertIn("证据写入失败", str(msgs[-1]["content"]))
        self.assertTrue(g._evidence_sink_failed)  # noqa: SLF001
        self.assertEqual(g.write_receipts.verify()["lost"], 1)

    def test_decision_drop_denied_same_round(self):
        ex, g, reg, msgs = _build()
        _patch_silent(g.dossier, ("decision",))
        ex.execute_batch([{"id": "t1", "function": {
            "name": "probe", "arguments": "{}"}}], CTX)
        v = g.write_receipts.verify()
        self.assertEqual(len(reg.calls), 0)
        self.assertEqual(v["lost"], 1)
        self.assertIn("silent_drop",
                      [x["rule"] for x in v["problems"]])
        self.assertIn("证据写入失败", str(msgs[-1]["content"]))

    def test_concurrent_floor_stable(self):
        for trial in range(4):
            ex, g, reg, _msgs = _build()
            ex.execute_batch([{"id": "t%d" % i, "function": {
                "name": "probe", "arguments": "{}"}}
                for i in range(40)], CTX)
            v = g.write_receipts.verify()
            self.assertEqual(len(reg.calls), 40, "trial %d" % trial)
            self.assertTrue(v["ok"], (trial, v["problems"]))
            self.assertEqual(v["lost"], 0)
            self.assertEqual(g.posture.posture, "normal")
            self.assertFalse(g._evidence_sink_failed)  # noqa: SLF001

    def test_meta_ledger_still_fail_closed(self):
        ex, g, reg, msgs = _build()
        g.write_receipts._append = (  # noqa: SLF001 - 测试内变异负例
            lambda b: (_ for _ in ()).throw(RuntimeError("meta")))
        ex.execute_batch([{"id": "t1", "function": {
            "name": "probe", "arguments": "{}"}}], CTX)
        self.assertEqual(len(reg.calls), 0)
        self.assertIn("凭证账本异常", str(msgs[-1]["content"]))
        self.assertGreater(g.write_receipts.meta_failures, 0)


if __name__ == "__main__":
    unittest.main()
