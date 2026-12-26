# -*- coding: utf-8 -*-
"""v84 回归: 观测通道健康 + 建议有效性预演。

锁死的真实缺口:
1. 前面每层都默认观测通道还能用 —— ax/ocr 静默失效时,
   "根本没观测到"被当成"条件未满足", 传感器故障被伪装成任务卡住。
2. 采纳闭环是事后回溯, 可执行性只管语法; 中间空着"这条建议在当前
   证据状态下会不会必然无效"的事前自检。
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.tools.cua import cross_ledger_invariants as cli
from tuan_cli.tools.cua import handoff
from tuan_cli.tools.cua.advice_forecast import forecast
from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.perception_health import PerceptionHealth
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.experience import playbook


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _empty_channel_agent():
    a = _agent()
    a.perception.capture = lambda: Frame(b"F1", 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: []
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n",
         "done\n"])
    return a


def _card(**over):
    base = {"status": "partial",
            "evidence": {"contract": {}, "freshness": {}, "drift": {},
                         "effort": {}, "effect": {},
                         "root_cause": {"primary": "no_signal"},
                         "perception_health": {}},
            "next_best": {"kind": "command", "action": "observe",
                          "source": "safety_gate"}}
    for k, v in over.items():
        if k in base["evidence"]:
            base["evidence"][k] = v
        else:
            base[k] = v
    return base


class T01_PerceptionHealth(unittest.TestCase):
    def test_state_machine_and_chain(self):
        h = PerceptionHealth(absent_after=3)
        self.assertEqual(h.note({"ax_count": 2, "ocr_count": 0,
                                 "frame_hash": "a"}).status, "healthy")
        self.assertEqual(h.note({"ax_count": 0, "ocr_count": 0,
                                 "frame_hash": "a"}).status, "degraded")
        h.note({"ax_count": 0, "ocr_count": 0, "frame_hash": "a"})
        v = h.note({"ax_count": 0, "ocr_count": 0, "frame_hash": "a"})
        self.assertEqual(v.status, "failure")
        self.assertTrue(v.inconclusive)
        self.assertIn("修复", v.remedy)
        self.assertTrue(h.verify()["ok"])
        q = copy.deepcopy(h.chain)
        q[1]["status"] = "failure"
        h2 = PerceptionHealth()
        h2.chain = q
        self.assertFalse(h2.verify()["ok"])

    def test_only_frame_absent_and_static_frames(self):
        h = PerceptionHealth()
        self.assertEqual(h.note({"ax_count": 1, "ocr_count": 0,
                                 "frame_hash": ""}).status, "healthy")
        v = h.note({"ax_count": 1, "ocr_count": 0, "frame_hash": "a"})
        self.assertEqual(v.status, "healthy")
        self.assertEqual(h.note({"ax_count": 1, "ocr_count": 0,
                                 "frame_hash": "a"}).static_frames, 1)

    def test_main_chain_channel_failure(self):
        a = _empty_channel_agent()
        bleeds: list[str] = []
        a.experience.bleed_sink = lambda kind, **kw: bleeds.append(kind)
        r = a.handle("导出报表")
        self.assertTrue(a.experience.perception_health.failure)
        self.assertEqual(r.outcome.evidence["perception_health"]["status"],
                         "failure")
        self.assertIn("cua_channel_failure", bleeds)
        self.assertTrue(any(x["kind"] == "channel"
                            for x in a.experience.timeline.chain))
        self.assertEqual(r.outcome.next_best.source, "perception_health")
        self.assertIn("修复", r.outcome.next_best.action)
        self.assertEqual(r.outcome.evidence["root_cause"]["primary"],
                         "perception_channel_failure")
        self.assertTrue(r.outcome.evidence["root_cause"][
            "consistent_with_next_action"])

    def test_exports_and_i21(self):
        a = _empty_channel_agent()
        a.handle("导出报表")
        pkg = a.handoff()
        self.assertEqual(pkg["perception_health"]["status"], "failure")
        self.assertTrue(pkg["perception_health"]["verify"]["ok"])
        self.assertIn("观测通道", handoff.restore_readonly(pkg)["card"])
        self.assertTrue(a.status()["experience"]["perception_health"]["failure"])
        self.assertEqual(cli.check(pkg).checks, 21)
        q = copy.deepcopy(pkg)
        q["perception_health"]["status"] = "failure"
        chain = (q.get("contract") or {}).get("chain") or []
        if chain:
            chain[-1].setdefault("transitions", {})["x:y"] = "confirmed"
        else:
            q["contract"] = {"chain": [{"seq": 1,
                                        "transitions": {"x:y": "confirmed"},
                                        "hash": "0" * 64,
                                        "prev_hash": "0" * 64}]}
        self.assertIn("I21_channel_failure_blocks_confirmation",
                      cli.check(q).violations)


class T02_AdviceForecast(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(forecast(_card()).status, "viable")
        f = forecast(_card(contract={"scope_mismatch": True}))
        self.assertEqual(f.status, "futile")
        self.assertEqual(f.blocked_by, "contract_scope")
        exempt = forecast(_card(
            contract={"scope_mismatch": True},
            next_best={"kind": "config", "action": "重新编译",
                       "source": "contract_scope"}))
        self.assertNotEqual(exempt.status, "futile")
        ch = forecast(_card(perception_health={"status": "failure"}))
        self.assertEqual(ch.status, "futile")
        self.assertEqual(ch.blocked_by, "perception_health")
        self.assertIn("修复", ch.remedy)
        self.assertEqual(forecast(_card(drift={"suspect": True})).status,
                         "conditional")
        self.assertEqual(forecast(_card(freshness={"stale": True})).status,
                         "conditional")
        self.assertEqual(forecast(
            _card(root_cause={"primary": "budget_stop"})).status,
            "conditional")
        self.assertEqual(forecast(
            {"status": "achieved", "evidence": {},
             "next_best": None}).status, "viable")

    def test_digest_stable_and_recomputable(self):
        c = _card(contract={"scope_mismatch": True})
        f = forecast(c)
        self.assertEqual(f.digest, forecast(_card(
            contract={"scope_mismatch": True})).digest)
        c2 = copy.deepcopy(c)
        c2["evidence"]["advice_forecast"] = {"status": "futile",
                                             "digest": f.digest}
        self.assertEqual(forecast(c2).digest, f.digest)
        changed = forecast(_card(contract={"scope_mismatch": True},
                                 drift={"suspect": True}))
        self.assertNotEqual(changed.digest, "")

    def test_main_chain_wired_and_visible(self):
        a = _agent()
        a.handle("往下滚")
        o = a.history[-1].outcome
        self.assertIn("advice_forecast", o.evidence)
        self.assertEqual(o.evidence["advice_forecast"]["digest"],
                         forecast(o.to_dict()).digest)
        self.assertIn("advice_forecast", a.status()["experience"])
        # 非 viable 给可见说明, 但 next_best 本身不被替换
        fake = a.history[-1].outcome
        fake.next_best = playbook("stale_evidence")
        before = fake.next_best.action
        fake.evidence["advice_forecast"] = forecast(
            _card(contract={"scope_mismatch": True})).to_dict()
        detail = a.experience.render_detail(a.history[-1], "base")
        self.assertIn("[建议有效性预演]", detail)
        self.assertEqual(fake.next_best.action, before)

    def test_i20_mutation(self):
        a = _agent()
        a.handle("往下滚")
        pkg = a.handoff()
        q = copy.deepcopy(pkg)
        q["outcomes"][-1]["evidence"]["advice_forecast"]["digest"] = (
            "deadbeef")
        self.assertIn("I20_advice_forecast_recomputable",
                      cli.check(q).violations)
        self.assertFalse(handoff.verify(q)["ok"])


if __name__ == "__main__":
    unittest.main()
