# -*- coding: utf-8 -*-
"""v95 回归: 结构自洽/清洁度分离 + v3 封条落地制动器证据标志。

锁死的真实设计矛盾（实测复现）：v94 的 `_evidence_sink_failed` /
`sink_failures` 是**进程内**标志，v2 封条一个字段都没有；而
`write_receipts.verify()["ok"]` 在含显式 `lost` 凭证时判红，
`seal_gate` 因此**拒绝封存失败会话** ——

    failed session: degraded, sink_failed=True, lost=1
    seal_gate(...) -> ok=False, "chain not verifiable: write_receipts"

失败状态既封不进封条，重启后又被无声清零。这是 v87 修过的"重启无声
清零"换个标志重演，也是 v94 文档里那句"跨进程需按 v91/v92 封条与
单调守卫显式延续"没有落地的部分（v91/v92 根本没有对应字段/接口）。

v95：把「链内结构自洽 (chain_ok)」与「没有漏写 (ok)」拆开，含显式
lost 凭证的好链允许封存；v3 封条新增 sink 状态字段并纳入 digest；
`restore_gate` 在新进程延续硬 fail-closed，而不是清零。
"""
from __future__ import annotations

import copy
import hashlib
import json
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
from tuan_cli.core.session_seal import (SEAL_VERSION, restore_gate,
                                        seal_gate, verify_seal, report)
from tuan_cli.core.tool_executor import ToolExecutor

CTX = types.SimpleNamespace(session_id="s-v95", workspace="",
                            diagnostic=False)


class _Reg:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, name: str) -> Any:
        return types.SimpleNamespace(read_only=True)

    def dispatch(self, name: str, args: Any, ctx: Any) -> str:
        self.calls.append(name)
        return "OK"


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _rehash(s: dict[str, Any]) -> dict[str, Any]:
    s["digest"] = hashlib.sha256(_canon(
        {k: v for k, v in s.items() if k != "digest"}
    ).encode("utf-8")).hexdigest()
    return s


def _failed_gate():
    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    g = ex._execution_gate_obj(CTX)  # noqa: SLF001
    d = g.dossier
    orig = d.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink write failed")
        return orig(kind, **kw)

    d.append = boom
    ex.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], CTX)
    return ex, g, reg, msgs


def _v3_fields() -> tuple[str, ...]:
    return ("evidence_sink_failed", "sink_failures",
            "write_receipt_lost", "write_receipt_head",
            "write_receipt_chain_ok", "chain_verdicts")


class T01_ChainOkSplit(unittest.TestCase):
    def test_report_version(self):
        self.assertEqual(SEAL_VERSION, 3)
        self.assertEqual(report()["version"], 3)
        self.assertEqual(report()["versions"], [1, 2, 3])
        self.assertIn("evidence_sink_failed", report()["fields"])

    def test_chain_ok_vs_clean(self):
        led = WriteReceiptLedger()
        s, _ = led.issue("dossier", "effect", expected_len=2)
        led.lose(s, "silent_drop", actual_len=1, floor=True)
        led.note_sink_failure("silent_drop")
        v = led.verify()
        self.assertFalse(v["ok"])
        self.assertTrue(v["chain_ok"])
        self.assertEqual(v["structural_problems"], [])
        self.assertEqual({x["rule"] for x in v["event_problems"]},
                         {"lost_write", "silent_drop",
                          "sink_failure_active"})
        q = copy.deepcopy(led.chain)
        q[0]["component"] = "rogue"
        l2 = WriteReceiptLedger(); l2.chain = q
        self.assertFalse(l2.verify()["chain_ok"])
        self.assertIn("hash_mismatch",
                      [x["rule"] for x in l2.verify()["structural_problems"]])


class T02_SealV3(unittest.TestCase):
    def test_failed_session_sealable_with_sink_state(self):
        _ex, g, _reg, _msgs = _failed_gate()
        out = seal_gate(g, created_at=300.0)
        self.assertTrue(out["ok"], out.get("reason"))
        s = out["seal"]
        c = verify_seal(s)
        self.assertTrue(c.ok, c.problems)
        self.assertEqual(s["version"], 3)
        self.assertTrue(c.evidence_sink_failed)
        self.assertFalse(c.legacy_no_sink_state)
        self.assertTrue(s["evidence_sink_failed"])
        self.assertGreaterEqual(s["sink_failures"], 1)
        self.assertGreaterEqual(s["write_receipt_lost"], 1)
        self.assertTrue(s["write_receipt_chain_ok"])
        self.assertEqual(len(s["write_receipt_head"]), 16)
        self.assertEqual(c.manifest_chains, 9)

    def test_structural_bad_chain_still_refused(self):
        _ex, g, _reg, _msgs = _failed_gate()
        g.write_receipts.chain[0]["component"] = "rogue"
        out = seal_gate(g, created_at=300.0)
        self.assertFalse(out["ok"])
        self.assertIn("write_receipts", out["reason"])

    def test_sink_field_tamper_red(self):
        _ex, g, _reg, _msgs = _failed_gate()
        s = seal_gate(g, created_at=300.0)["seal"]
        for key, val in (("evidence_sink_failed", False),
                         ("sink_failures", 99),
                         ("write_receipt_lost", 99),
                         ("write_receipt_head", "deadbeefdeadbeef"),
                         ("write_receipt_chain_ok", False)):
            bad = copy.deepcopy(s)
            bad[key] = val
            self.assertFalse(verify_seal(bad).ok, key)
        extra = copy.deepcopy(s)
        extra["rogue_field"] = 1
        _rehash(extra)
        self.assertFalse(verify_seal(extra).ok)

    def test_resigned_head_still_red_via_manifest(self):
        """重签封条 digest 但不同步 v91 manifest -> 交叉真值判红。"""
        _ex, g, _reg, _msgs = _failed_gate()
        s = seal_gate(g, created_at=300.0)["seal"]
        bad = copy.deepcopy(s)
        bad["write_receipt_head"] = "deadbeefdeadbeef"
        _rehash(bad)
        c = verify_seal(bad)
        self.assertFalse(c.ok)
        self.assertTrue(any("head vs manifest" in x for x in c.problems))
        self.assertEqual(
            s["ledger_manifest"]["chains"]["write_receipts"]["head"],
            s["write_receipt_head"])


class T03_RestoreV3(unittest.TestCase):
    def test_sink_state_restored_and_benign_blocked(self):
        _ex, g, _reg, _msgs = _failed_gate()
        s = seal_gate(g, created_at=300.0)["seal"]
        fresh = ExecutionGate("fresh-v95", workspace="")
        r = restore_gate(s, fresh)
        self.assertTrue(r["restored"])
        self.assertTrue(r["sink_state_restored"])
        self.assertEqual(r["version"], 3)
        self.assertTrue(fresh._evidence_sink_failed)  # noqa: SLF001
        self.assertGreaterEqual(fresh.write_receipts.sink_failures, 1)
        c2 = types.SimpleNamespace(session_id="fresh-v95", workspace="",
                                   diagnostic=False)
        d = fresh.before_tool("read_file", {}, c2)
        self.assertFalse(d.allowed)
        self.assertIn("证据写入失败", d.reason)

    def test_healthy_v3_not_false_positive(self):
        h = ExecutionGate("healthy-v95", workspace="")
        hs = seal_gate(h, created_at=400.0)["seal"]
        self.assertEqual(hs["version"], 3)
        self.assertFalse(hs["evidence_sink_failed"])
        f = ExecutionGate("healthy-fresh", workspace="")
        r = restore_gate(hs, f)
        self.assertTrue(r["restored"])
        self.assertFalse(r["sink_state_restored"])
        self.assertFalse(f._evidence_sink_failed)  # noqa: SLF001
        c2 = types.SimpleNamespace(session_id="healthy-fresh",
                                   workspace="", diagnostic=False)
        self.assertTrue(f.before_tool("probe", {}, c2).allowed)

    def test_v1_v2_legacy_no_sink_state(self):
        _ex, g, _reg, _msgs = _failed_gate()
        s = seal_gate(g, created_at=300.0)["seal"]
        v2 = copy.deepcopy(s)
        v2["version"] = 2
        for k in _v3_fields():
            v2.pop(k, None)
        _rehash(v2)
        c2 = verify_seal(v2)
        self.assertTrue(c2.ok, c2.problems)
        self.assertTrue(c2.legacy_no_sink_state)
        f = ExecutionGate("legacy-v2", workspace="")
        r = restore_gate(v2, f)
        self.assertTrue(r["restored"])
        self.assertTrue(r["legacy_no_sink_state"])
        # 终审: 本用例构造的正是"从 v3 裁掉 sink 状态"的降级封条, 且
        # bleed_events 如实留有 evidence_sink_failure 事件 (独立真值)。
        # 旧断言把"降级可清零 v95 制动器"固化成了合法 legacy 契约;
        # restore_gate 现在用该真值判 downgrade 并保持 fail-closed,
        # 真正的 v1/v2 老封条 (无此事件) 仍不假装延续。
        self.assertTrue(f._evidence_sink_failed)  # noqa: SLF001
        self.assertTrue(r["sink_state_downgrade"])
        v1 = copy.deepcopy(v2)
        v1["version"] = 1
        v1.pop("ledger_manifest")
        _rehash(v1)
        c1 = verify_seal(v1)
        self.assertTrue(c1.ok, c1.problems)
        self.assertTrue(c1.legacy_no_manifest)
        self.assertTrue(c1.legacy_no_sink_state)
        self.assertEqual(c1.manifest_chains, 0)

    def test_monotonic_guard_and_resume_on_v3(self):
        _ex, g, _reg, _msgs = _failed_gate()
        s = seal_gate(g, created_at=300.0)["seal"]
        fresh = ExecutionGate("mono-v95", workspace="")
        self.assertTrue(fresh.restore_from_seal(s)["restored"])
        rep = fresh.restore_from_seal(s)
        self.assertTrue(rep["blocked"])
        self.assertIn("seal_replay", rep["rules"])
        self.assertTrue(fresh._evidence_sink_failed)  # noqa: SLF001
        h = ExecutionGate("resume-src", workspace="")
        hs = seal_gate(h, created_at=400.0)["seal"]
        g2 = ExecutionGate("resume-v95", workspace="")
        r = g2.resume_from_seal(hs)
        self.assertTrue(r["ok"])
        self.assertIsNotNone(r["epoch_anchor"])
        self.assertFalse(g2._evidence_sink_failed)  # noqa: SLF001


if __name__ == "__main__":
    unittest.main()
