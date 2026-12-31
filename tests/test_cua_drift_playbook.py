# -*- coding: utf-8 -*-
"""v78 回归: 界面漂移守卫 + 可迁移经验剧本。

锁死的真实体验断点:
1. CUA 中途切错窗口继续点, 还会把别处界面的文字误当成"任务完成"
   的屏幕证据 —— 已有 ProgressLedger 只管条件证实, 不管观测来自哪。
2. 跨任务的可迁移知识是空的: 下次遇到相似目标仍从零开始, 不会说
   "上次这条路被屏幕证据证实过"; 而已有撤销账本/决策证明/会话叙事
   都不是"可复用的成功路径"。
3. 任何"复用"若变成自动重放, 会产生二次真实副作用, 属红线。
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
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.playbook_memory import PlaybookMemory, verify as verify_pb
from tuan_cli.tools.cua.task_contract import (SCREEN_KINDS, Criterion,
                                               ProgressLedger)
from tuan_cli.tools.cua.viewport_drift import DriftGuard


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _obs(names=(), texts=(), frame=b"A1", app=""):
    return SimpleNamespace(
        ax_tree=[{"name": n} for n in names],
        ocr=[{"text": t} for t in texts],
        frame=SimpleNamespace(data=frame), app=app)


def _wire(a, texts, frame=b"F1"):
    a.perception.capture = lambda: Frame(frame, 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


def _switching_perception(a, switch_at=4):
    st = {"n": 0}

    def cap():
        st["n"] += 1
        if st["n"] < switch_at:
            return Frame(b"A%d" % st["n"], 10, 10, app="AppA")
        return Frame(b"B1", 10, 10, app="AppB")

    def ocr(f):
        return ([{"text": "就绪"}] if st["n"] < switch_at
                else [{"text": "导出成功"}])

    a.perception.capture = cap
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = ocr


class T01_DriftGuard(unittest.TestCase):
    def test_normal_refresh_and_task_completion_not_misjudged(self):
        g = DriftGuard()
        self.assertEqual(g.assess(_obs(["A窗口"], ["就绪"], b"A1", "AppA")).status,
                         "established")
        self.assertEqual(g.assess(_obs(["A窗口"], ["就绪"], b"A2", "AppA")).status,
                         "stable")
        v = g.assess(_obs(["A窗口"], ["导出成功"], b"A3", "AppA"))
        self.assertEqual(v.status, "stable")
        self.assertFalse(v.suspect)

    def test_app_switch_and_no_baseline_wash(self):
        g = DriftGuard()
        g.assess(_obs(["A窗口"], ["就绪"], b"A1", "AppA"))
        v = g.assess(_obs(["B窗口"], ["无关"], b"B1", "AppB"))
        self.assertEqual(v.status, "context_switch")
        self.assertTrue(v.suspect)
        self.assertEqual(g.report()["baseline"]["app"], "AppA")

    def test_double_signal_swap_needs_both_signals(self):
        g = DriftGuard()
        g.assess(_obs(["A窗口"], ["就绪"], b"A1"))
        self.assertEqual(g.assess(_obs(["B窗口"], ["别的"], b"B1")).status,
                         "context_switch")
        g2 = DriftGuard()
        g2.assess(_obs([], ["就绪"], b"A1"))
        self.assertNotEqual(g2.assess(_obs([], ["导出成功"], b"A2")).status,
                            "context_switch")

    def test_explicit_reset_only(self):
        g = DriftGuard()
        g.assess(_obs(["A窗口"], ["就绪"], b"A1", "AppA"))
        g.assess(_obs(["B窗口"], ["无关"], b"B1", "AppB"))
        self.assertEqual(g.stats["resets"], 0)
        base = g.reset_baseline(_obs(["A窗口"], ["就绪"], b"A2", "AppA"))
        self.assertEqual(g.stats["resets"], 1)
        self.assertEqual(base["app"], "AppA")

    def test_screen_kinds_are_single_source(self):
        self.assertEqual(SCREEN_KINDS, frozenset(
            {"ocr_contains", "ax_contains", "ax_count_min", "frame_changed"}))
        self.assertNotIn("command_executed", SCREEN_KINDS)


class T02_SuspectLedger(unittest.TestCase):
    def test_suspect_blocks_screen_evidence_but_keeps_chain(self):
        led = ProgressLedger([Criterion("ocr_contains", "导出成功")])
        led.note(_obs([], ["就绪"], b"A1"))
        led.note(_obs([], ["导出成功"], b"B1"), suspect=True)
        self.assertFalse(led.status()["satisfied"])
        self.assertEqual(led.status()["suspect_blocks"], 1)
        self.assertTrue(led.chain[-1]["suspect"])
        led.note(_obs([], ["导出成功"], b"A3"))
        self.assertTrue(led.status()["satisfied"])

    def test_no_gated_fake_change_still_holds(self):
        led = ProgressLedger([Criterion("frame_changed")])
        led.note(summary={"ax_names": [], "ocr_texts": [], "ax_count": 0,
                          "ocr_count": 0, "frame_hash": "aa"})
        led.note(summary={"ax_names": [], "ocr_texts": [], "ax_count": 0,
                          "ocr_count": 0, "frame_hash": "bb"}, gated=True)
        self.assertFalse(led.status()["satisfied"])


class T03_MainChainDrift(unittest.TestCase):
    def test_drift_changes_outcome_and_writes_timeline(self):
        a = _agent()
        _switching_perception(a)
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        a.planner = ScriptedPlanner(
            ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
             "observe\n", "click 3 3\n", "observe\n", "click 4 4\n", "done\n"])
        r = a.handle("导出报表")
        ev = r.outcome.evidence
        self.assertEqual(r.outcome.status, "partial")
        self.assertTrue(ev["drift"]["suspect"])
        self.assertFalse(ev["contract"]["satisfied"])
        self.assertEqual(r.outcome.next_best.source, "viewport_drift")
        self.assertIn("回到目标", r.outcome.next_best.why)
        self.assertTrue(any(x["kind"] == "drift"
                            for x in a.experience.timeline.chain))
        self.assertEqual(a.experience.playbook.stats["recorded"], 0)

    def test_confirm_viewport_resets_explicitly(self):
        a = _agent()
        _switching_perception(a)
        a.handle("往下滚")
        out = a.confirm_viewport()
        self.assertTrue(out["ok"])
        self.assertEqual(a.experience.drift.stats["resets"], 1)


class T04_Playbook(unittest.TestCase):
    def test_only_confirmed_run_recorded_and_lookup_is_read_only(self):
        a = _agent()
        _wire(a, ("导出成功，共 3 页",))
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        goal = '导出报表，直到显示"导出成功"'
        r = a.handle(goal, auto_contract=True)
        pb = a.experience.playbook
        self.assertEqual(r.outcome.status, "achieved")
        self.assertEqual(pb.stats["recorded"], 1)
        self.assertTrue(pb.verify()["ok"])
        r2 = a.handle(goal, auto_contract=True)
        prior = r2.outcome.evidence["playbook_prior"]
        self.assertEqual(prior["match"], "exact")
        self.assertFalse(prior["auto_replay"])
        self.assertIn("不自动重放", prior["advisory"])
        self.assertIn("dry-run", prior["advisory"])
        self.assertGreaterEqual(pb.stats["revalidated"], 1)

    def test_unconfirmed_run_rejected(self):
        m = PlaybookMemory()
        self.assertIsNone(m.record(
            goal="失败任务", status="partial", commands=["click 1 1"],
            contract={"satisfied": False}, timeline_ok=True))
        self.assertEqual(m.stats["rejected"], 1)
        self.assertEqual(m.stats["recorded"], 0)

    def test_clue_overlap_is_low_confidence_and_honest(self):
        m = PlaybookMemory()
        m.record(goal='打开「终端」', status="achieved", commands=["open 终端"],
                 contract={"satisfied": True, "chain_ok": True}, timeline_ok=True)
        hit = m.lookup('切到「终端」窗口')
        self.assertIsNotNone(hit)
        self.assertEqual(hit["match"], "clue_overlap")
        self.assertEqual(hit["confidence"], "low")
        self.assertIn("字面相似不等于语义相同", hit["advisory"])
        self.assertFalse(hit["auto_replay"])

    def test_chain_tamper_and_non_achieved_red(self):
        m = PlaybookMemory()
        m.record(goal="目标", status="achieved", commands=[],
                 contract={"satisfied": True, "chain_ok": True}, timeline_ok=True)
        good = m.export()
        bad = [dict(x) for x in good]
        bad[-1]["goal"] = "伪造"
        self.assertFalse(verify_pb(bad)["ok"])
        bad2 = [dict(x) for x in good]
        bad2[-1]["status"] = "partial"
        self.assertFalse(verify_pb(bad2)["ok"])

    def test_empty_library_never_auto_replays(self):
        a = _agent()
        r = a.handle('导出报表，直到显示"导出成功"')
        self.assertEqual(r.outcome.status, "blocked")
        self.assertIsNone(r.outcome.evidence["playbook_prior"])

    def test_status_export(self):
        a = _agent()
        a.handle("往下滚")
        ex = a.status()["experience"]
        self.assertIn("drift", ex)
        self.assertIn("playbook", ex)
        self.assertTrue(ex["playbook"]["ok"])


if __name__ == "__main__":
    unittest.main()
