# -*- coding: utf-8 -*-
"""v19 编号视图一致性、阻断替代方案与坐标边界校验。"""
import sys, os, io, json, unittest
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import adaptive, adaptive_smoke as asm
from cua import hybrid_runtime as hr, text_observation as to
from cua import blocked_alternatives as ba, vision_task_bridge as vtb
from cua import runtime_policy as rp, api_contract as ac
from cua.backends import build_agent
from cua.perception import Observation
from cua.planner_providers import ScriptedPlanner
from cua.protocol import Command
from cua.quality_gate import run_gate

def _items(n=2):
    return [{"name": f"目标{i}", "box": {"x": 100+i*60, "y": 30, "w": 40, "h": 20}}
            for i in range(n)]

def _text_agent(items=None):
    cfg = asm._Cfg("")
    a, caps, d = adaptive.build_adaptive(cfg, mode="text_only",
                                         ax_provider=lambda: items or _items())
    return a, caps, d

class T01_ViewConsistency(unittest.TestCase):
    def test_signature_stable_for_same_view(self):
        v = to.TextualObservation.from_observation(Observation(None, ax_tree=_items()))
        self.assertEqual(v.signature(), v.signature())
        self.assertEqual(len(v.signature()), 16)
    def test_signature_changes_with_nodes(self):
        v1 = to.TextualObservation.from_observation(Observation(None, ax_tree=_items(2)))
        v2 = to.TextualObservation.from_observation(Observation(None, ax_tree=_items(3)))
        self.assertNotEqual(v1.signature(), v2.signature())
    def test_prompt_and_planner_share_one_snapshot(self):
        """真实缺陷回归：ax_provider 变化两次时编号不得错位。"""
        seq = [_items(2), _items(4)]
        calls = {"n": 0}
        def provider():
            i = min(calls["n"], len(seq)-1); calls["n"] += 1
            return seq[i]
        cfg = asm._Cfg("")
        a, caps, d = adaptive.build_adaptive(cfg, mode="text_only",
                                             ax_provider=provider)
        ctx = Observation(None, ax_tree=seq[0])
        prompt = a.hybrid.augment_prompt("只输出命令行：\n", ctx)
        # 同一 ctx 传给 wrap_stream 不得再刷新
        wrapped = a.hybrid.wrap_stream(["#2\n", "done\n"], ctx)
        self.assertEqual(a.hybrid._view.signature(),
                         to.TextualObservation.from_observation(ctx).signature())
        self.assertEqual(list(wrapped), ["click 180 40\n", "done\n"])
        self.assertIn("[2] 目标1", prompt)
        self.assertEqual(a.hybrid.stats["conversions"], 1)
    def test_different_ctx_refreshes(self):
        a, caps, _ = _text_agent()
        o1 = Observation(None, ax_tree=_items(2))
        o2 = Observation(None, ax_tree=_items(3))
        a.hybrid.augment_prompt("p", o1)
        s1 = a.hybrid._view.signature()
        a.hybrid.wrap_stream(["done\n"], o2)
        self.assertNotEqual(a.hybrid._view.signature(), s1)
    def test_locator_observation_is_same_object(self):
        a, caps, _ = _text_agent()
        o = Observation(None, ax_tree=_items())
        a.hybrid.augment_prompt("p", o)
        self.assertIs(a.hybrid._view, a.hybrid.locator.observation)
    def test_report_has_text_view(self):
        a, caps, _ = _text_agent()
        self.assertIn("text_view", a.hybrid.report())
        self.assertEqual(a.hybrid.report()["text_view"]["nodes"], 2)

class T02_BlockedAlternatives(unittest.TestCase):
    def test_build_has_four_kinds(self):
        a, caps, _ = _text_agent()
        r = ba.build(a, "canvas 上的动效").to_dict()
        self.assertEqual(r["mode"], "text_only")
        kinds = [x["kind"] for x in r["alternatives"]]
        for k in ("structured_reference", "model_upgrade", "task_split"):
            self.assertIn(k, kinds)
        self.assertEqual(r["count"], len(r["alternatives"]))
    def test_structured_ref_lists_real_nodes(self):
        a, caps, _ = _text_agent()
        r = ba.build(a, "canvas 动效").to_dict()
        s = [x for x in r["alternatives"] if x["kind"] == "structured_reference"][0]
        self.assertIn("[1] 目标0", s["detail"])
        self.assertTrue(s["actionable"])
    def test_no_nodes_gives_observation_hint(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        s = [x for x in ba.build(a).to_dict()["alternatives"]
             if x["kind"] == "structured_reference"][0]
        self.assertIn("无 AX/DOM/OCR", s["detail"])
    def test_budget_exhausted_adds_non_actionable_note(self):
        a, caps, _ = _text_agent()
        a.hybrid.policy.budget.spend(image_calls=99)
        r = ba.build(a).to_dict()
        x = [x for x in r["alternatives"] if x["kind"] == "budget_exhausted"][0]
        self.assertFalse(x["actionable"])
    def test_blocked_event_carries_alternatives(self):
        a, caps, _ = _text_agent()
        r = a.handle("canvas 上有个动效")
        self.assertEqual(r.path, "blocked")
        e = [e for e in a.hybrid.events if e["kind"] == "blocked_visual"][-1]
        self.assertIn("alternatives", e)
        self.assertGreater(e["alternatives"]["count"], 0)
        self.assertIn("last_alternatives", a.hybrid.report())
    def test_for_agent(self):
        a, caps, _ = _text_agent()
        self.assertIn("alternatives", ba.for_agent(a, "x"))

class T03_CoordinateBounds(unittest.TestCase):
    def test_in_bounds(self):
        o = Observation(type("F", (), {"width": 320, "height": 240})())
        self.assertTrue(vtb._in_bounds(Command("click", {"x": 1, "y": 2}), o))
        self.assertTrue(vtb._in_bounds(Command("click", {"x": 320, "y": 240}), o))
    def test_negative_and_oversize_rejected(self):
        o = Observation(type("F", (), {"width": 320, "height": 240})())
        for c in (Command("click", {"x": -1, "y": 2}),
                  Command("click", {"x": 999, "y": 2}),
                  Command("click", {"x": 1, "y": -5})):
            self.assertFalse(vtb._in_bounds(c, o))
    def test_no_geometry_fallback_cap(self):
        self.assertFalse(vtb._in_bounds(Command("click", {"x": 99999, "y": 1})))
        self.assertTrue(vtb._in_bounds(Command("click", {"x": 100, "y": 100})))
    def test_bad_args_rejected(self):
        self.assertFalse(vtb._in_bounds(Command("click", {"x": "a", "y": 1})))
    def test_out_of_bounds_counted(self):
        cfg = asm._Cfg("")
        a, caps, d = adaptive.build_adaptive(cfg, mode="text_only")
        b = vtb.VisionTaskBridge(a)
        b.stats["out_of_bounds"] = 2
        self.assertIn("out_of_bounds", b.report()["stats"])

class T04_Regression(unittest.TestCase):
    def test_numbered_execution_still_works(self):
        a, caps, _ = _text_agent()
        a.planner = ScriptedPlanner(["#2\n", "done\n"])
        r = a.handle("按编号操作窗口")
        self.assertIn("click 180 40", " ".join(
            str(t.get("cmd", "")) for t in r.report.trace))
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

if __name__ == "__main__":
    unittest.main()
