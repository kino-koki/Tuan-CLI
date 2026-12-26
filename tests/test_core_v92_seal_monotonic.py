# -*- coding: utf-8 -*-
"""v92 回归: 封条单调守卫 + 恢复动作账本。

锁死的真实缺口 (实测复现): v87 ``restore_gate`` 把
``posture._events`` / ``_posture`` 整体覆盖成封条值，而
``verify_seal`` 只校验 digest —— 一份密码学上完全合法、只是**更旧
更松**的封条，就能把当前 fail_closed 会话的全部失血证据抹掉、
制动器一步回 normal，且同一封条可无限重放。v86 的凭证防重放、
v91 的 manifest 封存都不覆盖**封条本身的单调性**。

接线时抓出的第二个真实点: ``resume_from_seal`` (v91) 必须与被拦的
restore 联动 —— 封条未接受却继续锚定首纪元，等于用旧封条部分
生效，故被拦时 ``epoch_anchor=None`` 且不新增纪元。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.posture_budget import BLEED_WEIGHTS
from tuan_cli.core.seal_sequence import (RestoreLedger, SealSequence,
                                         guard_restore, posture_rank,
                                         report)
from tuan_cli.core.session_seal import seal_gate, verify_seal
from tuan_cli.core.tool_executor import ToolExecutor

CTX = types.SimpleNamespace(session_id="s-v92", workspace="",
                            diagnostic=False)


class _Reg:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, name: str) -> Any:
        return types.SimpleNamespace(read_only=True)

    def dispatch(self, name: str, args: Any, ctx: Any) -> str:
        self.calls.append(name)
        return "OK"


def _build(n: int = 4):
    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    ex.execute_batch([{"id": "t%d" % i, "function": {
        "name": "probe", "arguments": "{}"}} for i in range(n)], CTX)
    return ex, reg, msgs


def _normal_seal() -> dict[str, Any]:
    return seal_gate(ExecutionGate("old", workspace=""),
                     created_at=100.0)["seal"]


def _strict_seal(created_at: float = 200.0) -> dict[str, Any]:
    g = ExecutionGate("strict", workspace="")
    for k in ("audit_write_failed", "guard_unwired",
              "isolation_degraded", "evidence_chain_broken"):
        g.observe_bleed(k)
    return seal_gate(g, created_at=created_at)["seal"]


def _rehash(s: dict[str, Any]) -> dict[str, Any]:
    canon = json.dumps({k: v for k, v in s.items() if k != "digest"},
                       ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"))
    s["digest"] = hashlib.sha256(canon.encode("utf-8")).hexdigest()
    return s


class T01_Guard(unittest.TestCase):
    def test_report_and_rank(self):
        self.assertEqual(report()["name"], "seal_sequence")
        self.assertIn("seal_downgrade_attempt", report()["rules"])
        self.assertGreater(posture_rank("fail_closed"),
                           posture_rank("degraded"))
        self.assertGreater(posture_rank("degraded"), posture_rank("normal"))
        self.assertEqual(posture_rank("unknown"), 2)
        self.assertIn("seal_monotonic_violation", BLEED_WEIGHTS)

    def test_legit_continuation(self):
        seq = SealSequence()
        v = guard_restore(_strict_seal(), current_posture="normal",
                          sequence=seq)
        self.assertTrue(v["allowed"])
        self.assertEqual(v["rules"], ())
        seq.accept(_strict_seal())
        self.assertEqual(seq.verify()["entries"], 1)

    def test_replay_rollback_downgrade(self):
        seq = SealSequence()
        strict = _strict_seal()
        seq.accept(strict)
        rep = guard_restore(strict, current_posture="normal",
                            sequence=seq)
        self.assertEqual(rep["rules"], ("seal_replay",))
        older = _rehash(copy.deepcopy(strict))
        older["created_at"] = 150.0
        _rehash(older)
        roll = guard_restore(older, current_posture="normal",
                             sequence=seq)
        self.assertIn("seal_rollback", roll["rules"])
        down = guard_restore(_normal_seal(),
                             current_posture="fail_closed", sequence=seq)
        self.assertIn("seal_downgrade_attempt", down["rules"])
        self.assertFalse(down["allowed"])
        self.assertTrue(verify_seal(older).ok)

    def test_bleed_sink_and_corrupt_seal(self):
        seq = SealSequence()
        seen: list[str] = []
        v = guard_restore(_normal_seal(), current_posture="fail_closed",
                          sequence=seq,
                          bleed_sink=lambda k, **kw: seen.append(k))
        self.assertFalse(v["allowed"])
        self.assertEqual(seen, ["seal_monotonic_violation"])
        bad = _normal_seal()
        bad["posture"] = "bogus"
        c = guard_restore(bad, current_posture="normal", sequence=seq)
        self.assertFalse(c["seal_ok"])
        self.assertFalse(c["allowed"])
        self.assertEqual(c["rules"], ("seal_corrupt",))


class T02_SealSequence(unittest.TestCase):
    def test_chain_verify_and_tamper(self):
        seq = SealSequence()
        seq.accept(_strict_seal())
        seq.accept(_strict_seal(300.0))
        v = seq.verify()
        self.assertTrue(v["ok"], v["problems"])
        self.assertEqual(v["entries"], 2)
        self.assertEqual(len(seq.seen), 2)
        q = copy.deepcopy(seq.chain)
        q[0]["posture"] = "normal"
        s2 = SealSequence(); s2.chain = q
        self.assertFalse(s2.verify()["ok"])
        self.assertFalse(s2.save("/dev/null/nope")["ok"])

    def test_atomic_save_load_corrupt(self):
        seq = SealSequence()
        seq.accept(_strict_seal())
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "seq.json")
            self.assertTrue(seq.save(p)["ok"])
            loaded = SealSequence().load(p)
            self.assertTrue(loaded["ok"])
            self.assertEqual(loaded["entries"], 1)
            q = json.load(open(p, encoding="utf-8"))
            q["chain"][0]["created_at"] = 999
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(q, fh, ensure_ascii=False, sort_keys=True)
            bad = SealSequence().load(p)
            self.assertFalse(bad["ok"])
            self.assertIn("not verifiable", bad["reason"])


class T03_RestoreLedger(unittest.TestCase):
    def test_decision_invariants(self):
        led = RestoreLedger()
        led.note(seal_digest="a", before="normal", after="fail_closed",
                 decision="accepted")
        led.note(seal_digest="b", before="fail_closed",
                 after="fail_closed", decision="rejected",
                 rules=("seal_replay",))
        v = led.verify()
        self.assertTrue(v["ok"], v["problems"])
        self.assertEqual(v["entries"], 2)
        self.assertTrue(led.verify_claim(v)["ok"])
        bad = dict(v); bad["digest"] = "deadbeef"
        self.assertFalse(led.verify_claim(bad)["ok"])
        self.assertEqual(led.stats, {"attempts": 2, "accepted": 1,
                                     "rejected": 1})

    def test_rejected_must_not_change_posture(self):
        led = RestoreLedger()
        led.note(seal_digest="x", before="fail_closed", after="normal",
                 decision="rejected", rules=("seal_downgrade_attempt",))
        self.assertFalse(led.verify()["ok"])
        self.assertTrue(any("rejected_changed_posture" in x
                            for x in led.verify()["problems"]))


class T04_MainChain(unittest.TestCase):
    def test_old_seal_cannot_wash_out_fail_closed(self):
        ex, reg, msgs = _build()
        g = ex._execution_gate  # noqa: SLF001
        for k in ("audit_write_failed", "guard_unwired",
                  "isolation_degraded", "evidence_chain_broken"):
            g.observe_bleed(k)
        self.assertEqual(g.posture.posture, "fail_closed")
        before_calls = len(reg.calls)
        r = g.restore_from_seal(_normal_seal())
        self.assertTrue(r["blocked"])
        self.assertFalse(r["restored"])
        self.assertIn("seal_downgrade_attempt", r["rules"])
        self.assertEqual(g.posture.posture, "fail_closed")
        self.assertGreaterEqual(len(g.posture._events), 5)
        ex.execute_batch([{"id": "x1", "function": {
            "name": "probe", "arguments": "{}"}}], CTX)
        self.assertIn("执行决策闸门拦截", str(msgs[-1]["content"]))
        self.assertEqual(len(reg.calls), before_calls)
        bleeds = [x.payload.get("kind") for x in g.dossier.records()
                  if x.kind == "posture_change"]
        self.assertIn("seal_monotonic_violation", bleeds)
        self.assertTrue(g.restore_ledger.verify()["ok"])
        self.assertEqual(g.restore_ledger.stats["rejected"], 1)
        self.assertEqual(g.seal_seq.verify()["entries"], 0)

    def test_legit_then_replay_and_rollback(self):
        g = ExecutionGate("fresh", workspace="")
        s = _strict_seal()
        ok1 = g.restore_from_seal(s)
        self.assertTrue(ok1["restored"])
        self.assertFalse(ok1["blocked"])
        self.assertEqual(g.posture.posture, "fail_closed")
        self.assertEqual(g.seal_seq.verify()["entries"], 1)
        rep = g.restore_from_seal(s)
        self.assertTrue(rep["blocked"])
        self.assertIn("seal_replay", rep["rules"])
        older = _rehash(copy.deepcopy(s))
        older["created_at"] = 150.0
        _rehash(older)
        roll = g.restore_from_seal(older)
        self.assertTrue(roll["blocked"])
        self.assertIn("seal_rollback", roll["rules"])
        down = g.restore_from_seal(_normal_seal())
        self.assertTrue(down["blocked"])
        self.assertIn("seal_downgrade_attempt", down["rules"])
        self.assertEqual(g.posture.posture, "fail_closed")
        self.assertEqual(g.seal_seq.verify()["entries"], 1)
        self.assertTrue(g.restore_ledger.verify()["ok"])
        self.assertEqual(g.restore_ledger.stats["accepted"], 1)
        self.assertEqual(g.restore_ledger.stats["rejected"], 3)

    def test_corrupt_seal_still_uses_seal_corrupt(self):
        g = ExecutionGate("g", workspace="")
        bad = _normal_seal()
        bad["posture"] = "bogus"
        r = g.restore_from_seal(bad)
        self.assertFalse(r["ok"])
        self.assertTrue(any("seal_corrupt" in str(x.payload)
                            for x in g.dossier.records()
                            if x.kind == "posture_change"))
        self.assertEqual(g.restore_ledger.stats["rejected"], 1)

    def test_resume_blocked_does_not_anchor(self):
        ex, reg, msgs = _build()
        g = ex._execution_gate  # noqa: SLF001
        for k in ("audit_write_failed", "guard_unwired",
                  "isolation_degraded", "evidence_chain_broken"):
            g.observe_bleed(k)
        epochs = len(g.ledgers.chain)
        r = g.resume_from_seal(_normal_seal())
        self.assertFalse(r["ok"])
        self.assertTrue(r["restored"]["blocked"])
        self.assertIsNone(r["epoch_anchor"])
        self.assertEqual(len(g.ledgers.chain), epochs)
        self.assertEqual(g.posture.posture, "fail_closed")


if __name__ == "__main__":
    unittest.main()
