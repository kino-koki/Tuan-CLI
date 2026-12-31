# -*- coding: utf-8 -*-
"""v22 HandleResult.commands 全路径补全与历史有界。"""
import sys, os, io, json, unittest
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import adaptive, adaptive_smoke as asm
from cua.backends import build_agent
from cua.planner_providers import ScriptedPlanner
from cua.vision_fallback import CallableBackend
from cua.perception import Frame
from cua import api_contract as ac
from cua.quality_gate import run_gate

def _items():
    return [{"name": "保存", "box": {"x": 100, "y": 30, "w": 40, "h": 20}},
            {"name": "TreeTarget", "center": [550, 320]}]

def _lines(r): return [c.to_line() for c in r.commands]

class T01_AllPaths(unittest.TestCase):
    def test_shortcut(self):
        a, caps = build_agent()
        self.assertEqual(_lines(a.handle("向下滚动")), ["scroll -3", "done"])
    def test_planner(self):
        a, caps = build_agent()
        a.planner = ScriptedPlanner(["click 10 10\n", "done\n"])
        r = a.handle("随便")
        self.assertEqual(r.path, "planner")
        self.assertEqual(_lines(r), ["click 10 10", "done"])
    def test_numbered_text(self):
        a, caps, d = adaptive.build_adaptive(
            asm._Cfg(""), mode="text_only", ax_provider=lambda: _items())
        a.planner = ScriptedPlanner(["#2\n", "done\n"])
        r = a.handle("按编号操作")
        self.assertEqual(_lines(r), ["click 550 320", "done"])
    def test_vision_bridge(self):
        cfg = asm._Cfg(""); cfg.vision_model = "probe-vision"
        a, caps, d = adaptive.build_adaptive(
            cfg, mode="vision",
            vision_backend=CallableBackend(lambda f, h: (123, 45, 0.9), "mock"))
        import numpy as np
        from PIL import Image
        for i in range(3):
            b = io.BytesIO()
            Image.fromarray(np.full((240, 320, 3), 20+i*8,
                                   dtype=np.uint8)).save(b, format="PNG")
            a.runtime.ring.push(Frame(b.getvalue(), 320, 240))
        r = a.handle("点一下静音按钮")
        self.assertEqual(r.path, "vision")
        self.assertIn("click 123 45", _lines(r))
    def test_blocked_has_no_commands(self):
        a, caps, d = adaptive.build_adaptive(asm._Cfg(""), mode="text_only")
        r = a.handle("canvas 上有个动效")
        self.assertEqual(r.path, "blocked")
        self.assertEqual(r.commands, [])
    def test_commands_match_trace(self):
        a, caps = build_agent()
        a.planner = ScriptedPlanner(["click 10 10\n", "done\n"])
        r = a.handle("随便")
        self.assertEqual(_lines(r), [str(t.get("cmd", "")) for t in r.report.trace])
    def test_trace_is_uniform_source(self):
        a, caps = build_agent()
        a.planner = ScriptedPlanner(["click 10 10\n", "done\n"])
        for t in ("随便", "向下滚动", "随便"):
            r = a.handle(t)
            self.assertEqual(_lines(r),
                             [str(x.get("cmd", "")) for x in r.report.trace])

class T02_History(unittest.TestCase):
    def test_capacity_bounded(self):
        a, caps = build_agent(history_capacity=3)
        for _ in range(9): a.handle("向下滚动")
        self.assertEqual(len(a.history), 3)
        self.assertEqual(a.history_capacity, 3)
    def test_capacity_default_from_config(self):
        a, caps = build_agent()
        self.assertEqual(a.history_capacity, 200)
    def test_keeps_newest(self):
        a, caps = build_agent(history_capacity=2)
        a.planner = ScriptedPlanner(["click 1 1\n", "done\n"])
        r1 = a.handle("随便")
        a.handle("向下滚动")
        a.handle("向下滚动")
        self.assertIs(a.history[-1].report.path, "shortcut")
        self.assertEqual(len(a.history), 2)
    def test_capacity_min_one(self):
        a, caps = build_agent(history_capacity=0)
        self.assertEqual(a.history_capacity, 1)
        for _ in range(4): a.handle("向下滚动")
        self.assertEqual(len(a.history), 1)

class T03_Regression(unittest.TestCase):
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

if __name__ == "__main__":
    unittest.main()
