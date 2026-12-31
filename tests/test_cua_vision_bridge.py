# -*- coding: utf-8 -*-
"""v16 视觉任务真实送图桥接与预算耗尽真实降级。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import adaptive, adaptive_smoke as asm
from cua import vision_task_bridge as vtb, hybrid_runtime as hr
from cua import runtime_policy as rp, api_contract as ac
from cua.backends import build_agent
from cua.vision_fallback import CallableBackend
from cua.perception import Frame, Observation
from cua.runtime import Runtime
from cua.bus import EventBus
from cua.quality_gate import run_gate
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
import numpy as np
from PIL import Image

def _frames(n=3):
    out = []
    for i in range(n):
        b = io.BytesIO()
        Image.fromarray(np.full((240, 320, 3), 20 + i * 8, dtype=np.uint8)).save(b, format="PNG")
        out.append(Frame(b.getvalue(), 320, 240, ts=i * 0.1))
    return out

def _vision_agent(budget=None):
    cfg = asm._Cfg(""); cfg.vision_model = "probe-vision"
    a, caps, d = adaptive.build_adaptive(
        cfg, mode="vision",
        vision_backend=CallableBackend(lambda f, h: (123, 45, 0.9), "mock"))
    for f in _frames(): a.runtime.ring.push(f)
    if budget is not None:
        a.runtime_policy.budget = budget
        a.hybrid.policy = a.runtime_policy
        a.hybrid.vision_bridge.policy = a.runtime_policy
    return a, caps, d

class T01_Bridge(unittest.TestCase):
    def test_vision_tool_really_sends_frames(self):
        a, caps, d = _vision_agent()
        r = a.handle("点一下静音按钮")
        self.assertEqual(r.path, "vision")
        self.assertEqual(r.report.reason, "done")
        self.assertIn("click 123 45", " ".join(
            str(t.get("cmd", "")) for t in r.report.trace))
        st = a.hybrid.vision_bridge.report()["stats"]
        self.assertEqual(st["located"], 1)
        self.assertGreaterEqual(st["image_calls"], 2)  # VLM 单帧 + 视频载荷
        self.assertEqual(st["video_runs"], 1)
        self.assertGreaterEqual(st["video_tokens"], 3)  # 有 DISPLAY 时观测会多采一帧
    def test_budget_is_really_charged(self):
        a, caps, _ = _vision_agent()
        a.handle("点一下静音按钮")
        b = a.hybrid.policy.report()["budget"]
        self.assertGreaterEqual(b["used_image_calls"], 3)  # plan + VLM + 视频
        self.assertTrue(any(e["kind"] == "vision_task_result" for e in a.hybrid.events))
    def test_audit_records_video_tokens(self):
        a, caps, _ = _vision_agent()
        a.handle("点一下静音按钮")
        e = [e for e in a.hybrid.events if e["kind"] == "vision_task_result"][-1]
        self.assertGreaterEqual(e["video_tokens"], 3)
        self.assertEqual(e["video_runs"], 1)
        self.assertEqual(e["command"], "click 123 45")
    def test_text_only_bridge_rejects(self):
        cfg = asm._Cfg("")
        a, caps, d = adaptive.build_adaptive(cfg, mode="text_only")
        r = vtb.VisionTaskBridge(a).execute("点一下静音按钮")
        self.assertFalse(r.ok)
        self.assertEqual(r.reason, "text_only_mode_no_image_to_model")
        self.assertEqual(r.image_calls, 0)
        self.assertEqual(a.hybrid.vision_bridge.stats["tasks"], 0)
    def test_no_backend_fail_closed(self):
        cfg = asm._Cfg(""); cfg.vision_model = "probe-vision"
        a, caps, d = adaptive.build_adaptive(cfg, mode="vision")
        for f in _frames(): a.runtime.ring.push(f)
        r = a.handle("点一下静音按钮")
        self.assertEqual(r.path, "blocked")
        self.assertEqual(r.report.reason, "cannot_locate_conservative_block")
        st = a.hybrid.vision_bridge.report()["stats"]
        self.assertEqual(st["located"], 0)
        self.assertEqual(st["video_runs"], 1)  # 帧仍在，载荷跑通但没坐标
    def test_buffer_frame_feeds_vlm(self):
        a, caps, _ = _vision_agent()
        obs = Observation(None, reason="no_capture_backend")
        # bridge 会用 ring 缓冲帧补 obs.frame
        r = a.hybrid.vision_bridge.execute("点一下静音按钮")
        self.assertTrue(r.ok)
    def test_report_shape(self):
        a, caps, _ = _vision_agent()
        rep = a.hybrid.report()
        self.assertIn("vision_bridge", rep)
        self.assertEqual(rep["vision_bridge"]["mode"], "vision")
    def test_default_runtime_unchanged(self):
        rt = Runtime(bus=EventBus())
        self.assertIsNone(rt.hybrid)
        self.assertEqual(rt.handle("向下滚动").path, "shortcut")

class T02_BudgetDowngrade(unittest.TestCase):
    def test_exhaustion_really_rewires(self):
        a, caps, _ = _vision_agent(rp.RuntimeBudget(max_image_calls=1))
        r1 = a.handle("点一下静音按钮")
        self.assertEqual(r1.path, "vision")
        self.assertTrue(a.hybrid.policy.budget.exhausted)
        r2 = a.handle("canvas 上有个动效")
        self.assertEqual(r2.path, "blocked")
        self.assertEqual(r2.report.reason, "text_only_requires_visual_observation")
        self.assertEqual(a.hybrid.mode, "text_only")
        self.assertTrue(a.text_only_enforced)
        self.assertIsNone(a.runtime.vision.backend)
        self.assertEqual(type(a.video_pipeline).__name__, "TextOnlyVideoGuard")
        self.assertFalse(caps["decision_model_receives_image"])
        self.assertEqual(caps["adaptive_mode"], "text_only")
    def test_budget_state_survives_downgrade(self):
        a, caps, _ = _vision_agent(rp.RuntimeBudget(max_image_calls=1))
        a.handle("点一下静音按钮")
        before = a.hybrid.policy.report()["budget"]
        a.handle("canvas 上有个动效")
        after = a.hybrid.policy.report()["budget"]
        self.assertTrue(after["exhausted"])
        self.assertGreaterEqual(after["used_image_calls"], before["used_image_calls"])
        self.assertIs(a.hybrid.policy, a.runtime_policy)
    def test_audit_has_downgrade_and_block(self):
        a, caps, _ = _vision_agent(rp.RuntimeBudget(max_image_calls=1))
        a.handle("点一下静音按钮"); a.handle("canvas 上有个动效")
        kinds = [e["kind"] for e in a.hybrid.events]
        self.assertIn("budget_downgrade", kinds)
        self.assertIn("blocked_visual", kinds)
        self.assertLess(kinds.index("budget_downgrade"), kinds.index("blocked_visual"))
    def test_no_image_after_downgrade(self):
        a, caps, _ = _vision_agent(rp.RuntimeBudget(max_image_calls=1))
        a.handle("点一下静音按钮")
        old_bridge = a.hybrid.vision_bridge
        n = old_bridge.stats["tasks"]
        a.handle("canvas 上有个动效")
        self.assertEqual(old_bridge.stats["tasks"], n)          # 旧桥不再送图
        self.assertEqual(a.hybrid.vision_bridge.stats["tasks"], 0)  # 新桥零任务
        self.assertTrue(a.hybrid.image_exits().clean)
    def test_degrade_helper(self):
        cfg = asm._Cfg("")
        a, caps, d = adaptive.build_adaptive(cfg, mode="vision")
        nd = adaptive.degrade(a, caps, "test_reason")
        self.assertEqual(nd.mode, "text_only")
        self.assertIn("test_reason", nd.reason)
        self.assertFalse(caps["decision_model_receives_image"])

class T03_ContractGate(unittest.TestCase):
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

if __name__ == "__main__":
    unittest.main()
