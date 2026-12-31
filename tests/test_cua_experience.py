# -*- coding: utf-8 -*-
"""v75 CUA 体验闭环回归: 结果卡 / 恢复手册 / 卡住诊断 / 续跑检查点。

锁死的四个真实体验断点 (修复前均可复现):
1. `CuaAgent._detail_of` 只给静态路径文案, 完全不消费 RuntimeReport.trace
   —— 跑完一次任务拿到描述而不是结论。
2. runtime._run_stream 正常收尾写 rep.reason="done", 会遮蔽真实 deny
   原因, 使"被阻断"诊断落到兜底 observe。
3. EffectVerifier 的 no_change/ambiguous 只进审计总线, 用户出口看不到。
4. override/interrupt 直接丢上下文, 没有可续跑摘要; 且不能自动重放动作。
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
from tuan_cli.tools.cua.experience import playbook
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.protocol import parse_line


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


class T01_Outcome(unittest.TestCase):
    def test_shortcut_detail_has_verdict_and_keeps_path_description(self):
        a = _agent()
        r = a.handle("往下滚")
        self.assertEqual(r.outcome.status, "achieved")
        self.assertIn("固定动作本地短路", r.detail)
        self.assertIn("已达成", r.detail)
        self.assertIn("trace_tail", r.outcome.evidence)
        self.assertGreater(r.outcome.evidence["commands"], 0)
        # dry-run 按设计跳过: 必须如实标注, 不谎称真实副作用
        self.assertIn("未产生真实副作用", r.detail)

    def test_planner_done_end_is_achieved_not_partial(self):
        a = _agent()
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        r = a.handle("执行一段流式")
        self.assertEqual(r.outcome.evidence["reason"], "done")
        self.assertEqual(r.outcome.status, "achieved")
        self.assertIsNone(r.outcome.next_best)

    def test_status_exports_experience(self):
        a = _agent()
        a.handle("往下滚")
        st = a.status()["experience"]
        self.assertEqual(st["name"], "cua_experience")
        self.assertEqual(st["latest"]["status"], "achieved")
        self.assertIn("stats", st)


class T02_Recovery(unittest.TestCase):
    def test_done_does_not_shadow_real_deny_reason(self):
        a = _agent(confirm=lambda c, r: False, strict_egress=True)
        a.planner = ScriptedPlanner(['open https://example.com\n', 'done\n'])
        r = a.handle("执行一段复杂编排")
        self.assertEqual(r.outcome.status, "blocked")
        self.assertIn("用户未确认", r.outcome.evidence["block_reason"])
        self.assertIn("被阻断: 用户未确认", r.detail)
        nb = r.outcome.next_best
        self.assertIsNotNone(nb)
        self.assertEqual(nb.kind, "human")
        self.assertIn("安全替代", nb.action)
        self.assertTrue(nb.safe)

    def test_playbook_concrete_and_unknown_conservative(self):
        for reason, kind in (("cannot_locate_conservative_block", "command"),
                             ("no_planner_configured", "config"),
                             ("动作预算耗尽", "config"),
                             ("ambiguous", "config"),
                             ("interrupted_during_confirm", "resume")):
            nb = playbook(reason)
            self.assertEqual(nb.kind, kind, reason)
            self.assertTrue(nb.action, reason)
            self.assertNotEqual(nb.source, "fallback", reason)
        unknown = playbook("完全陌生的原因")
        self.assertEqual(unknown.source, "fallback")
        self.assertEqual(unknown.action, "observe")
        self.assertTrue(unknown.safe)


class T03_StallDiagnosis(unittest.TestCase):
    @staticmethod
    def _frame():
        return SimpleNamespace(ax_tree=[], ocr=[],
                               frame=SimpleNamespace(data=b"STATIC"))

    def test_no_change_streak_diagnosed_as_stalled(self):
        a = _agent()
        eff = EffectVerifier().attach(a)
        obs = self._frame()
        eff.note(parse_line("observe"), obs)
        eff.note(parse_line("click 1 1"), obs)
        eff.note(parse_line("click 1 1"), obs)
        r = a.handle("往下滚")
        self.assertEqual(r.outcome.status, "stalled")
        self.assertGreaterEqual(r.outcome.evidence["effect"]["streak"], 2)
        self.assertEqual(r.outcome.next_best.action, "observe")
        self.assertIn("卡住", r.detail)
        self.assertIn("下一步[command]", r.detail)

    def test_cleared_effect_no_longer_stalled(self):
        """变异探针: 结论必须真消费效果记录, 不是靠字符串猜。"""
        a = _agent()
        eff = EffectVerifier().attach(a)
        obs = self._frame()
        eff.note(parse_line("observe"), obs)
        eff.note(parse_line("click 1 1"), obs)
        eff._streak = 0
        eff.stats = {"checks": 0, "confirmed": 0, "no_change": 0,
                     "ambiguous": 0, "escalations": 0, "suggestions": 0}
        r = a.handle("往下滚")
        self.assertNotEqual(r.outcome.status, "stalled")

    def test_no_frame_is_partial_not_achieved(self):
        a = _agent()
        eff = EffectVerifier().attach(a)
        obs = SimpleNamespace(ax_tree=[], ocr=[], frame=None)
        eff.note(parse_line("observe"), obs)
        eff.note(parse_line("click 1 1"), obs)
        r = a.handle("往下滚")
        self.assertEqual(r.outcome.status, "partial")
        self.assertGreaterEqual(r.outcome.evidence["effect"]["ambiguous"], 1)
        self.assertEqual(r.outcome.next_best.kind, "config")


class T04_Checkpoint(unittest.TestCase):
    def test_override_checkpoint_and_advisory_resume(self):
        a = _agent()
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        a.handle("执行一段流式")
        a.override("改成点取消")
        cp = a.experience.checkpoints[-1]
        self.assertGreaterEqual(len(cp.done_lines), 1)
        self.assertEqual(cp.reason, "epoch_invalid")
        self.assertFalse(cp.replay_safe)
        res = a.resume()
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "advisory")
        self.assertEqual(res["replayed"], 0)
        self.assertTrue(res["refreshed_observation"])
        self.assertIn("不自动重放", res["note"])

    def test_no_checkpoint_resume_refused(self):
        a = _agent()
        res = a.resume()
        self.assertFalse(res["ok"])
        self.assertEqual(res["replayed"], 0)


if __name__ == "__main__":
    unittest.main()
