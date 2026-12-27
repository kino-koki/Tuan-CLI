# -*- coding: utf-8 -*-
"""v91 回归: 封条全账本清单 + 封条驱动首纪元锚。

锁死的真实缺口:
1. v87 封条文档写"四条链链头", 实际只封 posture/dossier/receipt 三条;
   v88-v90 又新增 clock/arguments/adjudication 并全部登记进
   LedgerRegistry。新账本的终态**根本没有落地证据**, 重启后无声清零,
   封条却声称完整。v2 ``ledger_manifest`` 封存全部已注册账本。
2. v89 ``LedgerRegistry.anchor()`` 的新进程**首纪元** prev_snap=None,
   跳过全部对账 —— 于是"重启后所有账本被换成空的新实例"恰恰是注册表
   最看不出来的场景, 空链被当成合法健康起点。封条清单正好提供上一
   会话真值。
3. **接线时抓出的真实缺陷**: v87 ``restore_gate`` 会把
   ``posture._events`` / ``_posture`` 原样覆盖成封条值。若先 anchor
   (enforce 喂回 ledger_reset 失血) 再 restore, 那次失血会被 restore
   静默抹掉 —— 链里写过、姿态却假装没发生。故 restore 必须在前、
   锚定在后。
4. 清单**不含 instance**: 跨进程 id 必然不同, 存了只会让每次正常重启
   都被误判 ledger_replaced。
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

from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.ledger_registry import LedgerRegistry
from tuan_cli.core.session_seal import (SEAL_VERSION, audit_manifest,
                                        manifest_from_gate,
                                        recompute_manifest_audit, report,
                                        restore_gate, seal_gate,
                                        verify_seal)
from tuan_cli.core.tool_executor import ToolExecutor

CTX = types.SimpleNamespace(session_id="s-v91", workspace="",
                            diagnostic=False)


class _Reg:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, name: str) -> Any:
        return types.SimpleNamespace(read_only=True)

    def dispatch(self, name: str, args: Any, ctx: Any) -> str:
        self.calls.append(name)
        return "OK"


def _build(n: int = 5):
    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    ex.execute_batch([{"id": "t%d" % i, "function": {
        "name": "probe", "arguments": "{}"}} for i in range(n)], CTX)
    return ex


def _seal(n: int = 5) -> dict[str, Any]:
    return seal_gate(_build(n)._execution_gate,  # noqa: SLF001
                     created_at=100.0)["seal"]


def _fresh() -> Any:
    ex = ToolExecutor(registry=_Reg(), messages=[])
    return ex._execution_gate_obj(CTX)  # noqa: SLF001


class T01_SealV2(unittest.TestCase):
    def test_version_and_report(self):
        self.assertEqual(SEAL_VERSION, 3)
        r = report()
        self.assertEqual(r["version"], 3)
        self.assertEqual(r["versions"], [1, 2, 3])
        self.assertIn("ledger_manifest", r["fields"])

    def test_all_registered_chains_sealed(self):
        s = _seal()
        c = verify_seal(s)
        self.assertTrue(c.ok, c.problems)
        self.assertEqual(c.version, 3)
        self.assertEqual(c.manifest_chains, 9)
        self.assertFalse(c.legacy_no_manifest)
        chains = s["ledger_manifest"]["chains"]
        self.assertEqual(set(chains), {
            "adjudication", "arguments", "clock", "dossier", "posture",
            "receipt", "write_receipts", "sink_clearance",
            "recovery_approvals"})
        for name, row in chains.items():
            self.assertIsInstance(row["head"], str)
            self.assertIsInstance(row["count"], int)
            self.assertGreaterEqual(row["count"], 0)
            self.assertNotIn("instance", row)   # 跨进程 id 不落地
        self.assertEqual(s["ledger_manifest"]["digest"],
                         hashlib.sha256(json.dumps(
                             {"chains": chains}, ensure_ascii=False,
                             sort_keys=True, separators=(",", ":")
                         ).encode()).hexdigest()[:16])

    def test_manifest_from_gate_and_broken_chain_rejected(self):
        g = _build()._execution_gate  # noqa: SLF001
        m = manifest_from_gate(g)
        self.assertEqual(len(m["chains"]), 9)
        # 坏链不包装成"看起来完整"的封条
        g.ledgers.chain.append({"bogus": True})  # 破坏 ledger_registry 链
        out = seal_gate(g, created_at=100.0)
        self.assertFalse(out["ok"])
        self.assertIn("chain not verifiable", out["reason"])

    def test_tamper_negative(self):
        s = _seal()

        def mutated(fn: Any) -> bool:
            q = copy.deepcopy(s)
            fn(q)
            return not verify_seal(q).ok

        self.assertTrue(all((
            mutated(lambda q: q["ledger_manifest"]["chains"]["clock"]
                    .__setitem__("count", 999)),
            mutated(lambda q: q["ledger_manifest"].pop("digest")),
            mutated(lambda q: q.pop("ledger_manifest")),
            mutated(lambda q: q["ledger_manifest"]["chains"]
                    .__setitem__("rogue", {"head": "x", "count": 1})),
            mutated(lambda q: q["ledger_manifest"]["chains"]["clock"]
                    .__setitem__("count", -1)),
            mutated(lambda q: q["ledger_manifest"]["chains"]["clock"]
                    .__setitem__("head", 3)),
            mutated(lambda q: q.__setitem__("bogus", 1)),
            mutated(lambda q: q.__setitem__("posture", "bogus_posture")),
        )))

    def test_v1_legacy_compatible(self):
        s = _seal()
        v1 = copy.deepcopy(s)
        v1["version"] = 1
        v1.pop("ledger_manifest")
        for k in ("evidence_sink_failed", "sink_failures",
                  "write_receipt_lost", "write_receipt_head",
                  "write_receipt_chain_ok", "chain_verdicts"):
            v1.pop(k, None)
        canon = lambda o: json.dumps(  # noqa: E731
            o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        v1["digest"] = hashlib.sha256(canon(
            {k: v for k, v in v1.items() if k != "digest"}
        ).encode()).hexdigest()
        c = verify_seal(v1)
        self.assertTrue(c.ok, c.problems)
        self.assertTrue(c.legacy_no_manifest)
        self.assertEqual(c.version, 1)
        self.assertEqual(c.manifest_chains, 0)
        # v1 封条不得混入 v2 字段
        v1["ledger_manifest"] = {"chains": {}}
        v1["digest"] = hashlib.sha256(canon(
            {k: v for k, v in v1.items() if k != "digest"}
        ).encode()).hexdigest()
        self.assertFalse(verify_seal(v1).ok)
        # v1 仍可 restore, 如实标 legacy_no_manifest
        g = ExecutionGate("legacy", workspace="")
        r = restore_gate(_v1_body(s), g)
        self.assertTrue(r["restored"])
        self.assertTrue(r["legacy_no_manifest"])
        self.assertIsNone(r["manifest_audit"])


def _v1_body(s: dict[str, Any]) -> dict[str, Any]:
    v1 = copy.deepcopy(s)
    v1["version"] = 1
    v1.pop("ledger_manifest")
    for k in ("evidence_sink_failed", "sink_failures",
              "write_receipt_lost", "write_receipt_head",
              "write_receipt_chain_ok", "chain_verdicts"):
        v1.pop(k, None)
    canon = lambda o: json.dumps(  # noqa: E731
        o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    v1["digest"] = hashlib.sha256(canon(
        {k: v for k, v in v1.items() if k != "digest"}
    ).encode()).hexdigest()
    return v1


class T02_ManifestAudit(unittest.TestCase):
    def test_clean_and_recompute(self):
        man = {"chains": {"a": {"head": "h1", "count": 3},
                          "b": {"head": "h2", "count": 2}}}
        cur = {"a": {"head": "h1", "count": 3, "instance": "new"},
               "b": {"head": "h2", "count": 2, "instance": "new"}}
        a = audit_manifest(man, cur)
        self.assertTrue(a["ok"])
        self.assertEqual((a["sealed"], a["current"]), (2, 2))
        self.assertFalse(a["rebuilt_empty"])
        self.assertTrue(recompute_manifest_audit(man, cur, a)["ok"])
        bad = dict(a)
        bad["digest"] = "deadbeef"
        self.assertFalse(recompute_manifest_audit(man, cur, bad)["ok"])
        bad2 = dict(a)
        bad2["ok"] = False
        self.assertFalse(recompute_manifest_audit(man, cur, bad2)["ok"])

    def test_missing_extra_rebuilt(self):
        man = {"chains": {"a": {"head": "h1", "count": 3},
                          "b": {"head": "h2", "count": 2}}}
        missing = audit_manifest(man, {"a": {"head": "h1", "count": 3}})
        self.assertIn("manifest_ledger_missing",
                      [x["rule"] for x in missing["problems"]])
        extra = audit_manifest(man, {
            "a": {"head": "h1", "count": 3},
            "b": {"head": "h2", "count": 2},
            "c": {"head": "x", "count": 1}})
        self.assertIn("manifest_ledger_extra",
                      [x["rule"] for x in extra["problems"]])
        empty = audit_manifest(man, {
            "a": {"head": "", "count": 0},
            "b": {"head": "", "count": 0}})
        self.assertTrue(empty["rebuilt_empty"])
        self.assertEqual(len(empty["rebuilt"]), 2)
        self.assertTrue(all(x["rule"] == "session_continuity_gap"
                           for x in empty["problems"]))
        short = audit_manifest(man, {
            "a": {"head": "h1", "count": 1},
            "b": {"head": "h2", "count": 2}})
        self.assertIn("session_count_regression",
                      [x["rule"] for x in short["problems"]])


class T03_FirstEpochAnchor(unittest.TestCase):
    def test_cross_session_gap_recorded(self):
        s = _seal()
        g = _fresh()
        r = g.resume_from_seal(s)
        a = r["epoch_anchor"]
        self.assertTrue(r["ok"])
        self.assertIsNotNone(a)
        self.assertTrue(a["cross_session"])
        self.assertEqual(a["epoch"], 1)
        self.assertFalse(a["enforced"])
        self.assertFalse(a["ok"])
        rules = [x["rule"] for x in a["violations"]]
        self.assertIn("session_continuity_gap", rules)
        self.assertIn("session_count_regression", rules)
        # 正常重启默认不误伤
        self.assertEqual(g.posture.posture, "normal")
        self.assertFalse([x for x in g.dossier.records()
                          if x.kind == "posture_change"])
        self.assertFalse(g.ledgers.verify().ok)  # 累计如实判红
        self.assertEqual(g.ledgers.stats["cross_session_anchors"], 1)

    def test_enforce_after_restore_not_overwritten(self):
        """顺序缺陷回归: enforce 失血不能被 restore 覆盖抹掉。"""
        s = _seal()
        g = _fresh()
        r = g.resume_from_seal(s, enforce=True)
        a = r["epoch_anchor"]
        self.assertTrue(a["enforced"] and not a["ok"])
        bleeds = [x.payload.get("kind") for x in g.dossier.records()
                  if x.kind == "posture_change"]
        self.assertIn("ledger_reset", bleeds)
        self.assertIn(g.posture.posture, ("degraded", "fail_closed"))
        self.assertEqual(g.ledgers.stats["bleeds"], 1)
        self.assertTrue(r["ok"])

    def test_restore_audit_rebuilt_empty(self):
        s = _seal()
        g = _fresh()
        r = g.resume_from_seal(s)
        audit = r["restored"]["manifest_audit"]
        self.assertIsNotNone(audit)
        self.assertFalse(audit["ok"])
        self.assertTrue(audit["rebuilt_empty"])
        self.assertEqual(r["restored"]["version"], 3)
        self.assertFalse(r["restored"]["legacy_no_manifest"])
        self.assertEqual(r["restored"]["manifest_chains"], 9)

    def test_first_epoch_already_passed_is_skipped(self):
        s = _seal()
        ex = _build(3)
        a = ex._execution_gate.resume_from_seal(s)["epoch_anchor"]  # noqa: SLF001
        self.assertTrue(a["skipped"])
        self.assertFalse(a["ok"])
        self.assertIn("first epoch", a["reason"])

    def test_plain_anchor_unchanged_and_no_double_bleed(self):
        r = LedgerRegistry()
        r.register("d", lambda: "h1", lambda: 1, instance="i1")
        a = r.anchor()
        self.assertTrue(a["ok"])
        self.assertFalse(a["cross_session"])
        # 注册表 bleed_sink 已绑定, anchor_ledgers 不再手工重复喂
        g = _fresh()
        self.assertIsNotNone(g.ledgers.bleed_sink)
        g.anchor_ledgers()   # 先建立纪元 1, 才有"上一纪元"可对账
        g.ledgers.register("rogue", lambda: "x", lambda: 1)
        g.anchor_ledgers()
        bleeds = [x for x in g.dossier.records()
                  if x.kind == "posture_change"
                  and "ledger_reset" in str(x.payload)]
        self.assertEqual(len(bleeds), 1)


if __name__ == "__main__":
    unittest.main()
