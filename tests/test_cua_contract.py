# -*- coding: utf-8 -*-
"""v76 回归: 目标契约 / 进度账本 / 建议采纳闭环。

锁死的真实体验断点:
1. 命令流 `done` 就判 achieved —— 点空按钮、只读框 type、弹窗被挡,
   命令全 ok 但目标没达成。
2. 感知帧差门控返回 `frame_gated` 空观测时, 契约拿不到结构化证据;
   回退到上次真实观测必须如实标 gated, 且不许据此假称"画面变了"。
3. 恢复手册连续给同一条 observe 却没人管有没有用 —— 建议疲劳。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.action_effect import EffectVerifier
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.protocol import parse_line
from tuan_cli.tools.cua.task_contract import Criterion, ProgressLedger, verify_chain


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _wire(a, texts, frame=b"F2"):
    a.perception.capture = lambda: Frame(frame, 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


class T01_Criterion(unittest.TestCase):
    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            Criterion("totally_unknown_kind")

    def test_ax_count_min_needs_int(self):
        with self.assertRaises(ValueError):
            Criterion("ax_count_min", "many")
        self.assertEqual(Criterion("ax_count_min", 3).key, "ax_count_min:3")


class T02_ContractOutcome(unittest.TestCase):
    def test_done_without_screen_evidence_is_partial(self):
        a = _agent()
        a.set_contract([Criterion("ocr_contains", "导出成功"),
                        Criterion("ax_contains", "确认")])
        _wire(a, ("就绪",))
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        r = a.handle("导出报表")
        self.assertEqual(r.outcome.status, "partial")
        self.assertFalse(r.outcome.evidence["contract"]["satisfied"])
        self.assertIn("目标契约 0/2", r.detail)
        self.assertEqual(r.outcome.next_best.source, "task_contract")

    def test_screen_evidence_makes_achieved_and_is_stated(self):
        a = _agent()
        led = a.set_contract([Criterion("ocr_contains", "导出成功")])
        _wire(a, ("导出成功，共 3 页",))
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        r = a.handle("导出报表")
        self.assertEqual(r.outcome.status, "achieved")
        self.assertTrue(r.outcome.evidence["contract"]["satisfied"])
        self.assertIn("已由屏幕证据证实", r.detail)
        self.assertTrue(verify_chain(led.chain)["ok"])
        self.assertTrue(led.chain[-1]["gated"])

    def test_no_contract_keeps_v75_behavior(self):
        a = _agent()
        r = a.handle("往下滚")
        self.assertEqual(r.outcome.status, "achieved")
        self.assertIsNone(r.outcome.evidence["contract"])
        self.assertIsNone(a.status()["experience"]["contract"])

    def test_observe_direct_call_feeds_contract(self):
        a = _agent()
        led = a.set_contract([Criterion("ocr_contains", "就绪")])
        _wire(a, ("就绪",))
        a.observe()
        self.assertTrue(led.status()["satisfied"])

    def test_status_export_contains_contract(self):
        a = _agent()
        a.set_contract([Criterion("ax_count_min", 1)])
        a.handle("往下滚")
        rep = a.status()["experience"]["contract"]
        self.assertEqual(rep["name"], "task_contract")
        self.assertIn("hint", rep)
        self.assertIn("chain_ok", rep)


class T03_LedgerHonesty(unittest.TestCase):
    @staticmethod
    def _s(frame_hash, ax_names=(), ocr_texts=()):
        return {"ax_names": list(ax_names), "ocr_texts": list(ocr_texts),
                "ax_count": len(ax_names), "ocr_count": len(ocr_texts),
                "frame_hash": frame_hash}

    def test_chain_tamper_detected(self):
        led = ProgressLedger([Criterion("frame_changed")])
        led.note(summary=self._s("aa"), gated=False)
        led.note(summary=self._s("bb"), gated=False)
        self.assertTrue(verify_chain(led.chain)["ok"])
        bad = [dict(x) for x in led.chain]
        bad[-1]["frame_hash"] = "deadbeef"
        self.assertFalse(verify_chain(bad)["ok"])

    def test_gated_reuse_never_fakes_frame_change(self):
        led = ProgressLedger([Criterion("frame_changed")])
        led.note(summary=self._s("aa"), gated=False)
        led.note(summary=self._s("bb"), gated=True)
        self.assertFalse(led.status()["satisfied"])
        self.assertTrue(led.chain[-1]["gated"])

    def test_ocr_evidence_still_works_on_gated_reuse(self):
        led = ProgressLedger([Criterion("ocr_contains", "完成")])
        led.note(summary=self._s("aa", ocr_texts=["已完成"]), gated=True)
        self.assertTrue(led.status()["satisfied"])

    def test_command_executed_needs_real_execution(self):
        led = ProgressLedger([Criterion("command_executed", "click")])
        led.note(summary=self._s("aa"), cmd_line="click 1 1", executed=False)
        self.assertFalse(led.status()["satisfied"])
        led.note(summary=self._s("aa"), cmd_line="click 1 1", executed=True)
        self.assertTrue(led.status()["satisfied"])

    def test_stalled_criterion_gets_concrete_hint(self):
        led = ProgressLedger([Criterion("ocr_contains", "成功")], stall_after=2)
        led.note(summary=self._s("aa"))
        led.note(summary=self._s("aa"))
        s = led.status()
        self.assertIn("ocr_contains:成功", s["stalled"])
        self.assertIn("检查是否走错界面", led.next_hint())


class T04_Adoption(unittest.TestCase):
    @staticmethod
    def _static():
        return SimpleNamespace(ax_tree=[], ocr=[],
                               frame=SimpleNamespace(data=b"S"))

    def test_repeated_ineffective_advice_escalates(self):
        a = _agent()
        eff = EffectVerifier().attach(a)
        obs = self._static()
        sources = []
        for _ in range(3):
            eff.note(parse_line("observe"), obs)
            eff.note(parse_line("click 1 1"), obs)
            nb = a.handle("往下滚").outcome.next_best
            sources.append(nb.source if nb else "")
        self.assertIn("advice_escalation", sources)
        self.assertGreaterEqual(a.experience.stats["advice_escalations"], 1)

    def test_adoption_records_have_evidence_fields(self):
        a = _agent()
        eff = EffectVerifier().attach(a)
        obs = self._static()
        eff.note(parse_line("observe"), obs)
        eff.note(parse_line("click 1 1"), obs)
        a.handle("往下滚")
        a.handle("往下滚")
        self.assertGreaterEqual(len(a.experience.adoptions), 1)
        self.assertTrue(all({"adopted", "resolved", "from_status", "to_status"}
                            <= set(x) for x in a.experience.adoptions))

    def test_recovery_records_resolved(self):
        a = _agent()
        eff = EffectVerifier().attach(a)
        obs = self._static()
        eff.note(parse_line("observe"), obs)
        eff.note(parse_line("click 1 1"), obs)
        self.assertEqual(a.handle("往下滚").outcome.status, "stalled")
        eff._streak = 0
        eff.stats = {"checks": 0, "confirmed": 0, "no_change": 0,
                     "ambiguous": 0, "escalations": 0, "suggestions": 0}
        a.runtime.effect_hooks = [h for h in a.runtime.effect_hooks
                                  if getattr(h, "__self__", None) is not eff]
        self.assertEqual(a.handle("往下滚").outcome.status, "achieved")
        self.assertGreaterEqual(a.experience.stats["advice_resolved"], 1)
        self.assertTrue(a.experience.adoptions[-1]["resolved"])


if __name__ == "__main__":
    unittest.main()
