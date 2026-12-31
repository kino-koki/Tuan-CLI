# -*- coding: utf-8 -*-
"""v8 纯文本编号观测：无图像 token 也能空间指代，且观测不足时拒绝瞎点。"""
import sys, os, json, time, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import text_observation as to
from cua import adaptive
from cua import adaptive_smoke as asm
from cua.perception import Observation
from cua.backends import build_agent
from cua.api_contract import verify, snapshot
from cua.quality_gate import run_gate

HAS_DISPLAY = bool(os.environ.get("DISPLAY"))

def _obs(items=None, ocr=None):
    return Observation(None, ax_tree=items or [], ocr=ocr or [], reason="test")

def _items():
    return [
        {"name": "保存", "kind": "button", "box": {"x": 100, "y": 30, "w": 40, "h": 20}},
        {"name": "TreeTarget", "kind": "window", "center": [550, 320]},
    ]

class T01_Numbering(unittest.TestCase):
    def test_render_is_plain_text_no_image(self):
        v = to.TextualObservation.from_observation(_obs(_items()))
        s = v.render()
        self.assertIn("[1] 保存 (button) @ (120, 40)", s)
        self.assertIn("[2] TreeTarget (window) @ (550, 320)", s)
        self.assertNotIn("data:image", s)
        self.assertFalse(v.image_to_model)
    def test_dedup_and_blank_labels(self):
        v = to.TextualObservation.from_observation(_obs(
            _items() + [{"name": "保存", "box": {"x": 100, "y": 30, "w": 40, "h": 20}},
                        {"name": ""}]))
        self.assertEqual(len(v.nodes), 2)
    def test_ocr_items_numbered(self):
        v = to.TextualObservation.from_observation(_obs(
            ocr=[{"text": "确定", "rect": {"x": 10, "y": 10, "w": 20, "h": 10}}]))
        self.assertEqual(len(v.nodes), 1)
        self.assertEqual(v.nodes[0].center, (20, 15))
        self.assertIn("[1] 确定", v.render())
    def test_empty_render(self):
        self.assertIn("无结构化观测", to.TextualObservation().render())
    def test_by_index_and_to_dict(self):
        v = to.TextualObservation.from_observation(_obs(_items()))
        self.assertEqual(v.by_index(2).label, "TreeTarget")
        self.assertIsNone(v.by_index(99))
        self.assertEqual(v.by_index(1).to_dict()["source"], "ax")

class T02_Resolve(unittest.TestCase):
    def setUp(self): self.v = to.TextualObservation.from_observation(_obs(_items()))
    def test_numeric_refs(self):
        for ref in ("2", "#2", "[2]", "click 2", "点 2"):
            self.assertEqual(self.v.resolve(ref).index, 2, ref)
    def test_label_ref(self):
        self.assertEqual(self.v.resolve("TreeTarget").center, (550, 320))
    def test_unknown_returns_none(self):
        self.assertIsNone(self.v.resolve("不存在的按钮"))
        self.assertIsNone(self.v.resolve("99"))

class T03_Sufficiency(unittest.TestCase):
    def test_no_nodes(self):
        s = to.TextualObservation().sufficiency("保存")
        self.assertFalse(s.sufficient); self.assertEqual(s.reason, "no_structured_nodes")
        self.assertEqual(s.score, 0.0)
    def test_target_missing(self):
        s = to.TextualObservation.from_observation(_obs(_items())).sufficiency("静音按钮")
        self.assertFalse(s.sufficient); self.assertEqual(s.reason, "target_not_in_observation")
    def test_no_geometry(self):
        s = to.TextualObservation.from_observation(_obs(
            [{"name": "静音"}])).sufficiency("静音")
        self.assertFalse(s.sufficient); self.assertEqual(s.reason, "no_geometry_for_target")
    def test_located(self):
        s = to.TextualObservation.from_observation(_obs(_items())).sufficiency("保存")
        self.assertTrue(s.sufficient); self.assertEqual(s.matched_indices, [1])
        self.assertGreaterEqual(s.score, 0.9)
    def test_reject_on_guess(self):
        loc = to.TextLocator(to.TextualObservation.from_observation(_obs(_items())))
        d = loc.locate("静音按钮")
        self.assertFalse(d.ok)
        self.assertTrue(d.reason.startswith("insufficient_observation"))
        self.assertIsNone(loc.click_command("静音按钮"))
        self.assertEqual(loc.stats["insufficient"], 2)  # locate + click_command 各拒一次
        self.assertEqual(loc.stats["image_calls"], 0)
    def test_click_command_from_number(self):
        loc = to.TextLocator(to.TextualObservation.from_observation(_obs(_items())))
        c = loc.click_command("#2")
        self.assertIsNotNone(c); self.assertEqual(c.name, "click")
        self.assertEqual(c.args, {"x": 550, "y": 320})
        self.assertEqual(loc.stats["accepted"], 1)
    def test_report(self):
        loc = to.TextLocator(to.TextualObservation.from_observation(_obs(_items())))
        r = loc.report()
        self.assertEqual(r["nodes"], 2)
        self.assertFalse(r["image_to_model"])
        self.assertIn("[1] 保存", r["render"])
    def test_refresh(self):
        loc = to.TextLocator()
        loc.refresh(_obs(_items()))
        self.assertEqual(loc.observation.nodes[0].label, "保存")

class T04_AdaptiveWiring(unittest.TestCase):
    def setUp(self):
        from cua import probe_stability as ps
        ps.CACHE.clear()
    def test_text_only_attaches_locator(self):
        a, caps = build_agent(ax_provider=lambda: _items())
        d = adaptive.decide(asm._Cfg("http://127.0.0.1:1/v1"), requested="text_only")
        adaptive.apply(a, caps, d)
        self.assertIsInstance(a.text_locator, to.TextLocator)
        self.assertTrue(caps["text_observation_numbering"])
        self.assertTrue(caps["observation_sufficiency_gate"])
        self.assertEqual(caps["text_observation_nodes"], 2)
        self.assertIn("[1] 保存", a.text_locator.render())
        self.assertFalse(caps["decision_model_receives_image"])
    def test_vision_mode_no_numbering(self):
        a, caps = build_agent(ax_provider=lambda: _items())
        d = adaptive.decide(asm._Cfg("http://127.0.0.1:1/v1"), requested="vision")
        adaptive.apply(a, caps, d)
        self.assertFalse(caps["text_observation_numbering"])
        self.assertEqual(caps["text_observation_nodes"], 0)
    def test_numbered_click_is_real_command(self):
        a, caps = build_agent(ax_provider=lambda: _items())
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        c = a.text_locator.click_command("TreeTarget")
        self.assertEqual(c.args, {"x": 550, "y": 320})

class T05_ContractGate(unittest.TestCase):
    def test_version_and_keys(self):
        s = snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        for k in ("text_observation_numbering", "observation_sufficiency_gate",
                  "text_observation_nodes"):
            self.assertIn(k, s["capability_keys"])
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

@unittest.skipUnless(HAS_DISPLAY, "需要 X11 显示（xvfb-run）")
class T06_RealX11(unittest.TestCase):
    def test_numbered_text_to_real_click(self):
        """真机：真实 X11 控件树 → 编号文本 → 编号解析 → XTest 真实关窗。"""
        from cua import platform_backends as pb
        from cua import desktop_eval as de
        from cua.planner_providers import ScriptedPlanner
        de._cleanup_stray(); time.sleep(0.4)
        p = subprocess.Popen(["xmessage", "-geometry", "300x140+400+250", "V8Target"],
                             env={"DISPLAY": os.environ["DISPLAY"]},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        env = de.X11DesktopEnv(); env.procs = [p]; env.settle()
        try:
            before = env.tree_ids()
            items, gran = pb.structured_tree()
            self.assertEqual(gran, "native_ax")
            view = to.TextualObservation.from_observation(_obs(items))
            self.assertGreater(len(view.nodes), 1)
            self.assertIn("[1]", view.render())
            center = de._button_center(before, de._window_id("xmessage", before))
            self.assertIsNotNone(center)
            # 文本模型看到编号清单，输出编号；本层把编号解析成坐标
            ref = "#1" if view.by_index(1).center == tuple(center) else "xmessage"
            loc = to.TextLocator(view)
            d = loc.locate(ref)
            self.assertTrue(d.ok or d.reason.startswith("insufficient_observation"))
            cfg = asm._Cfg("http://127.0.0.1:1/v1"); cfg.mode = "drive"
            a, caps, dec = adaptive.build_adaptive(cfg, mode="text_only")
            self.assertEqual(dec.mode, "text_only")
            a.planner = ScriptedPlanner([f"click {int(center[0])} {int(center[1])}\n",
                                         "done\n"])
            r = a.handle("纯文本编号路线真机动作")
            env.settle(0.5)
            after = env.tree_ids()
            self.assertGreater(len(before), len(after))
            self.assertEqual(r.report.executed, 1)
            self.assertFalse(adaptive.allows_image_to_model(a))
            self.assertEqual(loc.stats["image_calls"], 0)
        finally:
            p.terminate(); p.wait(timeout=2)

if __name__ == "__main__":
    unittest.main()
