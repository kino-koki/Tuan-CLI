# -*- coding: utf-8 -*-
"""v10 混合控制器真正接入 Runtime 主链路（不是挂对象贴标签）。"""
import sys, os, io, json, time, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import hybrid_runtime as hr
from cua import adaptive, adaptive_smoke as asm
from cua import runtime_policy as rp
from cua import text_observation as to
from cua.perception import Observation
from cua.planner_providers import ScriptedPlanner
from cua.backends import build_agent
from cua.runtime import Runtime
from cua.bus import EventBus
from cua.api_contract import verify, snapshot
from cua.quality_gate import run_gate

HAS_DISPLAY = bool(os.environ.get("DISPLAY"))

def _items():
    return [
        {"name": "保存", "kind": "button", "box": {"x": 100, "y": 30, "w": 40, "h": 20}},
        {"name": "TreeTarget", "kind": "window", "center": [550, 320]},
    ]

def _view():
    return to.TextualObservation.from_observation(Observation(None, ax_tree=_items()))

class T01_TextReferencePlanner(unittest.TestCase):
    def test_hash_ref_converted(self):
        w = hr.TextReferencePlanner(["#2\n", "done\n"], _view())
        self.assertEqual(list(w), ["click 550 320\n", "done\n"])
        self.assertEqual(w.stats["resolved"], 1)
    def test_click_number_and_bracket(self):
        for ref in ("click 2\n", "[2]\n", "点 2\n", "2\n"):
            w = hr.TextReferencePlanner([ref], _view())
            self.assertEqual(list(w)[0], "click 550 320\n", ref)
    def test_incremental_chunks(self):
        """编号跨 chunk 到达也要正确拼行。"""
        w = hr.TextReferencePlanner(["#", "1", "\n", "do", "ne\n"], _view())
        self.assertEqual(list(w), ["click 120 40\n", "done\n"])
    def test_name_reference(self):
        w = hr.TextReferencePlanner(["TreeTarget\n"], _view())
        self.assertEqual(list(w), ["click 550 320\n"])
    def test_bad_ref_rejected_not_guessed(self):
        w = hr.TextReferencePlanner(["#99\n"], _view())
        self.assertEqual(list(w), ["\n"])
        self.assertEqual(w.stats["rejected"], 1)
    def test_no_trailing_newline(self):
        self.assertEqual(list(hr.TextReferencePlanner(["#1"], _view())),
                         ["click 120 40\n"])
    def test_passthrough_stats(self):
        w = hr.TextReferencePlanner(["done\n"], _view())
        list(w); self.assertEqual(w.stats["passthrough"], 1)

class T02_HybridController(unittest.TestCase):
    def _agent(self, mode="text_only"):
        a, caps = build_agent(ax_provider=lambda: _items())
        d = adaptive.decide(asm._Cfg(""), requested=mode)
        adaptive.apply(a, caps, d)
        return a, caps
    def test_attached_to_runtime_not_just_agent(self):
        a, _ = self._agent()
        self.assertIsInstance(a.runtime.hybrid, hr.HybridController)
        self.assertIs(a.hybrid, a.runtime.hybrid)
    def test_prompt_contains_numbered_observation(self):
        a, _ = self._agent()
        prompt = a.hybrid.augment_prompt("只输出命令行：\n",
                                         Observation(None, ax_tree=_items()))
        self.assertIn("【纯文本编号观测】", prompt)
        self.assertIn("[1] 保存 (button) @ (120, 40)", prompt)
        self.assertIn("#编号", prompt)
    def test_vision_mode_prompt_unchanged(self):
        a, _ = self._agent("vision")
        self.assertEqual(a.hybrid.augment_prompt("原始", Observation(None)), "原始")
    def test_before_handle_blocks_visual(self):
        a, _ = self._agent()
        from cua.runtime import RuntimeReport
        rep = RuntimeReport()
        self.assertTrue(a.hybrid.before_handle("canvas 上的动效", rep))
        self.assertEqual(rep.path, "blocked")
        self.assertEqual(rep.reason, "text_only_requires_visual_observation")
        self.assertEqual(a.hybrid.stats["blocked_visual"], 1)
        self.assertEqual(a.hybrid.events[-1]["kind"], "blocked_visual")
    def test_before_handle_passes_structural(self):
        a, _ = self._agent()
        from cua.runtime import RuntimeReport
        self.assertFalse(a.hybrid.before_handle("向下滚动", RuntimeReport()))
    def test_image_exits_clean(self):
        a, _ = self._agent()
        r = a.hybrid.image_exits()
        self.assertTrue(r.clean, r.violations)
        self.assertIsNone(r.exits["vision_backend"])
        self.assertEqual(r.exits["video_pipeline"], "TextOnlyVideoGuard")
    def test_report(self):
        a, _ = self._agent()
        r = a.hybrid.report()
        self.assertEqual(r["mode"], "text_only")
        self.assertIn("policy", r); self.assertIn("locator", r)
        self.assertIn("image_exits", r)
    def test_bus_audit_event(self):
        a, _ = self._agent()
        bus = a.bus
        before = len(bus.by_topic("audit"))
        r = a.handle("canvas 动效")
        self.assertGreater(len(bus.by_topic("audit")), before)
        self.assertEqual(r.path, "blocked")

class T03_RuntimeEndToEnd(unittest.TestCase):
    def test_numbered_reference_really_executes(self):
        """文本模型输出 #2 → 真实转换成 click 550 320 → 进入执行器。"""
        a, caps = build_agent(mode="drive", ax_provider=lambda: _items())
        d = adaptive.decide(asm._Cfg(""), requested="text_only")
        adaptive.apply(a, caps, d)
        a.planner = ScriptedPlanner(["#2\n", "done\n"])
        r = a.handle("按编号操作窗口")
        self.assertEqual(r.report.executed, 1, r.report.reason)
        self.assertGreaterEqual(a.hybrid.stats["wraps"], 1)
        trace = " ".join(str(t.get("cmd", "")) for t in r.report.trace)
        self.assertIn("click 550 320", trace)
        self.assertFalse(caps["decision_model_receives_image"])
    def test_name_reference_really_executes(self):
        a, caps = build_agent(mode="drive", ax_provider=lambda: _items())
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        a.planner = ScriptedPlanner(["保存\n", "done\n"])
        r = a.handle("选中保存项")
        self.assertEqual(r.report.executed, 1)
        self.assertIn("click 120 40", " ".join(
            str(t.get("cmd", "")) for t in r.report.trace))
    def test_bad_reference_does_not_click(self):
        a, caps = build_agent(mode="drive", ax_provider=lambda: _items())
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        a.planner = ScriptedPlanner(["#99\n", "done\n"])
        r = a.handle("随便点点")
        self.assertEqual(r.report.executed, 0)
    def test_default_runtime_unchanged(self):
        """hybrid=None 时主链路行为逐字不变（旧调用方回归）。"""
        rt = Runtime(bus=EventBus())
        self.assertIsNone(rt.hybrid)
        r = rt.handle("向下滚动")
        self.assertEqual(r.path, "shortcut")
    def test_vision_mode_uses_original_path(self):
        a, caps = build_agent(mode="drive", ax_provider=lambda: _items())
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="vision"))
        self.assertEqual(a.hybrid.mode, "vision")
        out = a.hybrid.wrap_stream(["done\n"])
        self.assertEqual(list(out), ["done\n"])

class T04_ContractGate(unittest.TestCase):
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

@unittest.skipUnless(HAS_DISPLAY, "需要 X11 显示")
class T05_RealX11(unittest.TestCase):
    def test_numbered_text_model_closes_real_window(self):
        """真机：真实 X11 控件树编号 → 文本模型输出 # → XTest 真实关窗。"""
        from cua import platform_backends as pb
        from cua import desktop_eval as de
        de._cleanup_stray(); time.sleep(0.4)
        p = subprocess.Popen(["xmessage", "-geometry", "300x140+400+250", "V10Target"],
                             env={"DISPLAY": os.environ["DISPLAY"]},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        env = de.X11DesktopEnv(); env.procs = [p]; env.settle()
        try:
            before = env.tree_ids()
            items, gran = pb.structured_tree()
            self.assertEqual(gran, "native_ax")
            view = to.TextualObservation.from_observation(Observation(None, ax_tree=items))
            self.assertGreater(len(view.nodes), 1)
            center = de._button_center(before, de._window_id("xmessage", before))
            # 找到与真实关闭按钮坐标一致的编号，模拟文本模型只输出这个编号
            idx = next((n.index for n in view.nodes
                        if n.center and abs(n.center[0]-center[0]) < 30
                        and abs(n.center[1]-center[1]) < 30), None)
            self.assertIsNotNone(idx)
            cfg = asm._Cfg("http://127.0.0.1:1/v1"); cfg.mode = "drive"
            a, caps, d = adaptive.build_adaptive(cfg, mode="text_only",
                                                 ax_provider=lambda: items)
            self.assertEqual(d.mode, "text_only")
            a.planner = ScriptedPlanner([f"#{idx}\n", "done\n"])
            r = a.handle("按编号点击")
            env.settle(0.5)
            after = env.tree_ids()
            self.assertGreater(len(before), len(after))
            self.assertEqual(r.report.executed, 1)
            self.assertFalse(adaptive.allows_image_to_model(a))
            self.assertTrue(a.hybrid.image_exits().clean)
        finally:
            p.terminate(); p.wait(timeout=2)

if __name__ == "__main__":
    unittest.main()
