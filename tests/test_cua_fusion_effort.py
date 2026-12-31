# -*- coding: utf-8 -*-
"""v79 回归: 跨通道证据融合 / 动作预算归因 / 会话移交包。

锁死的真实缺口:
1. 单通道命中就把契约判成"已由屏幕证据证实" —— OCR 读到"导出成功"
   而控件树仍是"确认"对话框时, 假阳性被当成成功。
2. 感知层"结构化优先"让 ax 与 ocr 永远互斥, 三通道无法交叉印证。
3. 没有基于轨迹的停止条件与成本归因; "接着干"容易变成重放命令。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.tools.cua import handoff
from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.effort_ledger import EffortLedger, verify as verify_effort
from tuan_cli.tools.cua.evidence_fusion import EvidenceFusion, verdicts_digest
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.task_contract import Criterion


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _wire(a, texts, names=(), frame=b"F1"):
    a.perception.capture = lambda: Frame(frame, 10, 10)
    a.perception.ax_provider = lambda: [{"name": n} for n in names]
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


class T01_Fusion(unittest.TestCase):
    def setUp(self):
        self.f = EvidenceFusion()
        self.c = Criterion("ocr_contains", "导出成功")

    def test_conflict_blocks_false_positive(self):
        s = {"ax_names": ["确认", "取消"], "ocr_texts": ["导出成功"],
             "ax_count": 2, "ocr_count": 1, "frame_hash": "aa"}
        v = self.f.assess(self.c, s)
        self.assertEqual(v.verdict, "conflict")
        self.assertFalse(v.allow_confirm)
        self.assertEqual(v.contradicts, 1)
        self.assertTrue(any("矛盾" in x for x in v.reasons))

    def test_corroboration_allows_confirm(self):
        s = {"ax_names": ["完成", "导出成功"], "ocr_texts": ["导出成功"],
             "ax_count": 2, "ocr_count": 1, "frame_hash": "bb"}
        v = self.f.assess(self.c, s)
        self.assertEqual(v.verdict, "corroborated")
        self.assertTrue(v.allow_confirm)
        self.assertGreaterEqual(v.supports, 2)

    def test_ax_contains_symmetric_and_command_not_fused(self):
        ca = Criterion("ax_contains", "完成")
        v = self.f.assess(ca, {"ax_names": ["完成"], "ocr_texts": ["处理中"],
                               "ax_count": 1, "ocr_count": 1,
                               "frame_hash": "cc"})
        self.assertEqual(v.verdict, "conflict")
        cmd = self.f.assess(Criterion("command_executed", "click"),
                            {"ax_names": [], "ocr_texts": [], "ax_count": 0,
                             "ocr_count": 0, "frame_hash": ""})
        self.assertTrue(all(x.decision == "silent" for x in cmd.votes))

    def test_digest_is_order_independent(self):
        v1 = self.f.assess(self.c, {"ax_names": [], "ocr_texts": ["导出成功"],
                                    "ax_count": 0, "ocr_count": 1,
                                    "frame_hash": "aa"})
        v2 = self.f.assess(self.c, {"ax_names": [], "ocr_texts": ["别的"],
                                    "ax_count": 0, "ocr_count": 1,
                                    "frame_hash": "bb"})
        self.assertEqual(verdicts_digest({"a": v1, "b": v2}),
                         verdicts_digest({"b": v2, "a": v1}))
        self.assertEqual(len(verdicts_digest({"a": v1})), 16)

    def test_perception_three_channels_together(self):
        a = _agent()
        _wire(a, ("导出成功",), ("完成",))
        o = a.runtime.observe(force=True, reason="fusion_test")
        self.assertTrue(o.ax_tree)
        self.assertTrue(o.ocr)
        self.assertIsNotNone(o.frame)
        self.assertTrue(getattr(o.frame, "data", None))

    def test_main_chain_fusion_and_default_compat(self):
        a = _agent()
        _wire(a, ("导出成功",), ("确认", "取消"))
        a.enable_fusion()
        a.set_contract([self.c])
        a.planner = ScriptedPlanner(["observe\n", "click 1 1\n", "done\n"])
        r = a.handle("导出报表")
        self.assertEqual(r.outcome.status, "partial")
        self.assertFalse(r.outcome.evidence["contract"]["satisfied"])
        self.assertGreaterEqual(a.experience.contract.status()["fusion_conflicts"], 1)
        self.assertIsInstance(a.experience.contract.chain[-1].get("fusion"), dict)
        b = _agent()
        _wire(b, ("导出成功",), ("完成", "导出成功"))
        b.enable_fusion()
        b.set_contract([Criterion("ocr_contains", "导出成功")])
        b.planner = ScriptedPlanner(["observe\n", "click 1 1\n", "done\n"])
        r2 = b.handle("导出报表")
        self.assertEqual(r2.outcome.status, "achieved")
        d = _agent()
        _wire(d, ("导出成功",), ("确认", "取消"))
        d.set_contract([self.c])
        d.planner = ScriptedPlanner(["observe\n", "click 1 1\n", "done\n"])
        r3 = d.handle("导出报表")
        self.assertIsNone(r3.outcome.evidence["fusion"])
        self.assertTrue(r3.outcome.evidence["contract"]["satisfied"])


class T02_Effort(unittest.TestCase):
    def test_trajectory_stop(self):
        a = _agent()
        _wire(a, ("就绪",))
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        a.planner = ScriptedPlanner(
            ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
             "observe\n", "click 3 3\n", "observe\n", "click 4 4\n",
             "observe\n", "click 5 5\n", "done\n"])
        r = a.handle("导出报表")
        e = r.outcome.evidence["effort"]
        self.assertTrue(e["should_stop"])
        self.assertEqual(e["wasted_ratio"], 1.0)
        self.assertEqual(e["sufficient_trace"], [])
        self.assertEqual(r.outcome.next_best.source, "effort_ledger")
        self.assertTrue(e["ok"])

    def test_productive_trace_and_no_contract_unknown(self):
        b = _agent()
        _wire(b, ("导出成功",), ("完成", "导出成功"))
        b.set_contract([Criterion("ocr_contains", "导出成功")])
        b.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        b.handle("导出报表")
        er = b.experience.effort.report()
        self.assertGreaterEqual(er["stats"]["productive"], 1)
        self.assertTrue(er["sufficient_trace"])
        self.assertIn("不保证反事实等价", er["trace_note"])
        c = _agent()
        c.handle("往下滚")
        self.assertGreaterEqual(c.experience.effort.stats["unknown"], 1)

    def test_chain_tamper_red(self):
        e = EffortLedger(drought_limit=2)
        e.note(cmd="click 1 1", ok=True, has_contract=False)
        e.note(cmd="click 2 2", ok=True, has_contract=True)
        e.note(cmd="click 3 3", ok=True, has_contract=True)
        self.assertTrue(e.should_stop())
        self.assertTrue(e.verify()["ok"])
        bad = [dict(x) for x in e.export()]
        bad[-1]["cmd"] = "伪造"
        self.assertFalse(verify_effort(bad)["ok"])

    def test_status_export(self):
        a = _agent()
        a.handle("往下滚")
        self.assertIn("effort", a.status()["experience"])
        self.assertIn("fusion", a.status()["experience"])


class T03_Handoff(unittest.TestCase):
    def _pkg(self):
        a = _agent()
        _wire(a, ("导出成功",), ("完成", "导出成功"))
        a.enable_fusion()
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
        a.override("改成点取消")
        return a.handoff()

    def test_build_verify_and_readonly_card(self):
        pkg = self._pkg()
        v = handoff.verify(pkg)
        self.assertTrue(v["ok"])
        self.assertTrue(all(v["chains"].values()))
        card = handoff.restore_readonly(pkg)
        self.assertTrue(card["no_replay"])
        self.assertTrue(card["criteria"])
        self.assertIn("目标:", card["card"])
        self.assertTrue(card["prior_goals"])

    def test_offline_cli(self):
        pkg = self._pkg()
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(pkg, fh, ensure_ascii=False)
        try:
            cp = subprocess.run(
                [sys.executable, "-m", "tuan_cli.tools.cua.handoff",
                 "--verify", path, "--card"],
                cwd=str(_ROOT), capture_output=True, text=True, timeout=120)
            self.assertEqual(cp.returncode, 0)
            self.assertIn('"ok": true', cp.stdout)
            self.assertIn("目标:", cp.stdout)
        finally:
            os.unlink(path)

    def test_tamper_break_and_forged_red(self):
        pkg = self._pkg()
        bad = dict(pkg)
        bad["goal"] = "伪造目标"
        self.assertFalse(handoff.verify(bad)["ok"])
        self.assertIn("不要据此接续", handoff.restore_readonly(bad)["card"])
        broken = dict(pkg)
        broken["timeline"] = {"chain": pkg["timeline"]["chain"][:-1], "ok": True}
        self.assertFalse(handoff.verify(broken)["ok"])
        pbc = [dict(x) for x in pkg["playbook"]["chain"]]
        self.assertTrue(pbc)
        pbc[-1]["status"] = "partial"
        forged = dict(pkg)
        forged["playbook"] = {"chain": pbc, "ok": True,
                             "stats": pkg["playbook"]["stats"]}
        self.assertFalse(handoff.verify(forged)["ok"])


if __name__ == "__main__":
    unittest.main()
