# -*- coding: utf-8 -*-
"""v77 回归: 契约自动编译 (不瞎猜) 与会话级体验时间线。

锁死的体验断点:
1. v76 要人手把"看到导出成功"翻译成 Criterion —— 用户出口不完整。
2. 编译无线索时若套 frame_changed 蒙混, 就等于伪造完成条件。
3. 多轮结果卡/建议采纳/检查点散落各处, 没有一条能按顺序复核的叙事。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.contract_compiler import ContractCompiler
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.session_timeline import SessionTimeline, verify
from tuan_cli.tools.cua.task_contract import Criterion


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _wire(a, texts, frame=b"F3"):
    a.perception.capture = lambda: Frame(frame, 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


class T01_Compiler(unittest.TestCase):
    def setUp(self):
        self.cc = ContractCompiler()

    def test_quoted_is_high_confidence(self):
        c = self.cc.compile('导出报表，直到显示"导出成功"')
        self.assertEqual(c.confidence, "high")
        self.assertEqual(c.source, "quoted")
        self.assertEqual([x.key for x in c.criteria], ["ocr_contains:导出成功"])
        self.assertTrue(c.assumptions)

    def test_chinese_brackets(self):
        c = self.cc.compile("打开「终端」")
        self.assertEqual(c.confidence, "high")
        self.assertEqual(c.criteria[0].value, "终端")

    def test_evidence_clause(self):
        c = self.cc.compile("出现 完成 后停下")
        self.assertEqual(c.confidence, "medium")
        self.assertEqual(c.source, "evidence_clause")
        self.assertEqual(c.criteria[0].kind, "ocr_contains")

    def test_switch_clause(self):
        c = self.cc.compile("切换到设置窗口")
        self.assertEqual(c.confidence, "medium")
        self.assertEqual(c.criteria[0].kind, "ax_contains")

    def test_no_evidence_is_unknown_never_faked(self):
        c = self.cc.compile("导出报表然后发给我")
        self.assertEqual(c.confidence, "unknown")
        self.assertEqual(c.criteria, ())
        self.assertFalse(c.to_dict()["compilable"])
        self.assertTrue(any("不推断" in a for a in c.assumptions))

    def test_deterministic(self):
        self.assertEqual(self.cc.compile('打开「终端」').to_dict(),
                         self.cc.compile('打开「终端」').to_dict())


class T02_AutoContractWiring(unittest.TestCase):
    def test_auto_contract_confirms_goal_by_screen_evidence(self):
        a = _agent()
        _wire(a, ("导出成功，共 3 页",))
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        r = a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
        self.assertEqual(r.outcome.status, "achieved")
        comp = r.outcome.evidence["compilation"]
        self.assertTrue(comp["applied"])
        self.assertEqual(comp["confidence"], "high")
        self.assertTrue(r.outcome.evidence["contract"]["satisfied"])
        self.assertIn("已由屏幕证据证实", r.detail)

    def test_default_behavior_unchanged(self):
        a = _agent()
        _wire(a, ("导出成功，共 3 页",))
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        r = a.handle('导出报表，直到显示"导出成功"')
        self.assertIsNone(r.outcome.evidence["compilation"])
        self.assertIsNone(r.outcome.evidence["contract"])
        self.assertEqual(r.outcome.status, "achieved")

    def test_unknown_compilation_sets_no_contract_but_is_recorded(self):
        a = _agent()
        a.handle("导出报表然后发给我", auto_contract=True)
        self.assertIsNone(a.experience.contract)
        self.assertEqual(a.experience.compilations[-1]["confidence"], "unknown")
        self.assertTrue(any(x["kind"] == "contract" and x["status"] == "unknown"
                            for x in a.experience.timeline.chain))

    def test_explicit_contract_wins(self):
        a = _agent()
        a.set_contract([Criterion("ax_count_min", 1)])
        comp = a.compile_contract('导出报表，直到显示"导出成功"')
        self.assertFalse(comp["applied"])
        self.assertEqual([x.key for x in a.experience.contract.criteria],
                         ["ax_count_min:1"])

    def test_status_export(self):
        a = _agent()
        a.handle("往下滚", auto_contract=True)
        ex = a.status()["experience"]
        self.assertIn("compilation", ex)
        self.assertIn("timeline", ex)
        self.assertTrue(ex["timeline"]["ok"])


class T03_Timeline(unittest.TestCase):
    def test_cross_turn_narrative_is_verifiable(self):
        a = _agent()
        _wire(a, ("就绪",))
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        a.handle("往下滚", auto_contract=True)
        a.handle("往上滚")
        a.override("改成点取消")
        a.resume()
        a.stop("user")
        tl = a.experience.timeline
        self.assertTrue(tl.verify().ok)
        self.assertEqual([x["seq"] for x in tl.chain],
                         list(range(1, len(tl.chain) + 1)))
        self.assertTrue({"outcome", "contract", "checkpoint", "resume"}
                        <= {x["kind"] for x in tl.chain})
        self.assertTrue(a.status()["experience"]["timeline"]["ok"])

    def test_tamper_break_backfill_and_unknown_kind_all_red(self):
        a = _agent()
        a.handle("往下滚")
        a.handle("往上滚")
        good = a.experience.timeline.export()
        tampered = [dict(x) for x in good]
        tampered[-1]["summary"] = "伪造的结论"
        self.assertFalse(verify(tampered).ok)
        self.assertFalse(verify(good[:-1] + [good[0]]).ok)
        backfill = [dict(x) for x in good]
        backfill[1]["t"] = backfill[0]["t"] - 10
        self.assertFalse(verify(backfill).ok)
        badkind = [dict(x) for x in good]
        badkind[-1]["kind"] = "made_up_kind"
        self.assertFalse(verify(badkind).ok)

    def test_unknown_kind_rejected_not_silently_ignored(self):
        t = SessionTimeline()
        self.assertIsNone(t.note(kind="made_up_kind"))
        self.assertEqual(t.stats["rejected"], 1)
        self.assertTrue(t.verify().ok)


if __name__ == "__main__":
    unittest.main()
