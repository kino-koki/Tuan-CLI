# -*- coding: utf-8 -*-
"""v9 运行时任务分级、预算降级与协议收口。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import runtime_policy as rp
from cua import adaptive, adaptive_smoke as asm
from cua.backends import build_agent
from cua.api_contract import verify, snapshot
from cua.quality_gate import run_gate
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge

HAS_DISPLAY = bool(os.environ.get("DISPLAY"))

class T01_Classify(unittest.TestCase):
    def test_structural(self):
        self.assertEqual(rp.classify("向下滚动"), rp.STRUCTURAL)
        self.assertEqual(rp.classify("复制到剪贴板"), rp.STRUCTURAL)
    def test_visual_required(self):
        for t in ("canvas 上的动画", "把图标拖到右下角", "瞬时菜单在哪里",
                  "这个按钮是什么颜色", "drag the icon", "点一下静音按钮"):
            self.assertEqual(rp.classify(t), rp.VISUAL_REQUIRED, t)
    def test_ambiguous(self):
        self.assertEqual(rp.classify("帮我整理一下这个文档"), rp.AMBIGUOUS)
        self.assertEqual(rp.classify(""), rp.AMBIGUOUS)

class T02_Plan(unittest.TestCase):
    def test_shortcut_even_in_vision_mode(self):
        p = rp.plan("向下滚动", "vision")
        self.assertEqual(p.action, "shortcut")
        self.assertFalse(p.needs_vision)
        self.assertEqual([c.name for c in p.commands][0], "scroll")
    def test_visual_task_uses_vision_tool(self):
        p = rp.plan("canvas 上的动效", "vision")
        self.assertEqual(p.action, "vision_tool"); self.assertTrue(p.needs_vision)
    def test_text_only_cannot_perform(self):
        p = rp.plan("canvas 上的动效", "text_only")
        self.assertEqual(p.action, "cannot_perform")
        self.assertEqual(p.reason, "text_only_mode_requires_visual_observation")
    def test_budget_exhausted_downgrades(self):
        b = rp.RuntimeBudget(max_image_calls=1, used_image_calls=1)
        p = rp.plan("canvas 上的动效", "vision", b)
        self.assertEqual(p.action, "text_fallback")
        self.assertTrue(p.downgraded); self.assertEqual(p.reason, "budget_exhausted")
    def test_ms_budget_exhausted(self):
        b = rp.RuntimeBudget(max_probe_ms=100.0, used_ms=100.0)
        self.assertEqual(rp.plan("拖拽图标", "vision", b).action, "text_fallback")
    def test_ambiguous_text_first(self):
        self.assertEqual(rp.plan("整理文档", "vision").action, "text_fallback")
    def test_insufficient_observation_downgrade(self):
        p = rp.plan("整理文档", "vision", None, observation_sufficient=False)
        self.assertTrue(p.downgraded); self.assertIn("insufficient", p.reason)
    def test_spend_and_remaining(self):
        b = rp.RuntimeBudget(max_image_calls=4, max_probe_ms=1000.0)
        b.spend(image_calls=2, ms=300.0)
        self.assertEqual(b.remaining(), {"image_calls": 2, "probe_ms": 700.0})
        self.assertFalse(b.exhausted)
        b.spend(image_calls=2)
        self.assertTrue(b.exhausted)

class T03_RuntimePolicy(unittest.TestCase):
    def test_accounting(self):
        pol = rp.RuntimePolicy("vision", rp.RuntimeBudget(max_image_calls=2))
        for t in ("向下滚动", "canvas 动画", "拖拽图标", "再拖拽一次图标"):
            pol.plan(t)
        self.assertEqual(pol.stats["plans"], 4)
        self.assertEqual(pol.stats["shortcut"], 1)
        self.assertEqual(pol.stats["vision_tool"], 2)
        self.assertEqual(pol.stats["image_calls"], 2)
        self.assertEqual(pol.stats["downgrades"], 1)
        self.assertTrue(pol.report()["budget"]["exhausted"])
    def test_mode_switch(self):
        pol = rp.RuntimePolicy("vision")
        pol.set_mode("text_only")
        self.assertEqual(pol.plan("canvas 动画").action, "cannot_perform")
    def test_report_recent(self):
        pol = rp.RuntimePolicy("text_only")
        pol.plan("保存文件")
        r = pol.report()
        self.assertEqual(r["mode"], "text_only")
        self.assertEqual(len(r["recent"]), 1)

class T04_WiringProtocols(unittest.TestCase):
    def test_adaptive_attaches_policy(self):
        a, caps = build_agent()
        d = adaptive.decide(asm._Cfg(""), requested="text_only")
        adaptive.apply(a, caps, d)
        self.assertIsInstance(a.runtime_policy, rp.RuntimePolicy)
        self.assertEqual(a.runtime_policy.mode, "text_only")
        self.assertTrue(caps["runtime_task_routing"])
        self.assertTrue(caps["runtime_budget_guard"])
    def test_vision_mode_policy(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="vision"))
        self.assertEqual(a.runtime_policy.mode, "vision")
    def test_mcp_tool(self):
        a, _ = build_agent()
        srv = MCPServer(a, io.StringIO(""), io.StringIO(""))
        r = srv._call_tool("cua_runtime_policy", {"text": "向下滚动", "mode": "text_only"})
        self.assertEqual(r["plan"]["action"], "shortcut")
        self.assertEqual(r["classify"], rp.STRUCTURAL)
    def test_acp_method(self):
        a, _ = build_agent()
        r = ACPBridge(a).handle({"id": 1, "method": "runtime/policy",
                                 "params": {"text": "canvas 动画", "mode": "text_only"}})
        self.assertEqual(r["result"]["plan"]["action"], "cannot_perform")
    def test_cli_flag(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        out = subprocess.run([sys.executable, "-m", "cua.cli", "--runtime-policy", "向下滚动"],
                             capture_output=True, text=True, env=env, cwd=os.path.dirname(_HERE))
        self.assertEqual(out.returncode, 0, out.stderr)
        d = json.loads(out.stdout)
        self.assertEqual(d["vision_mode"]["action"], "shortcut")

class T05_ContractGate(unittest.TestCase):
    def test_version_and_entries(self):
        s = snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        for k in ("runtime_task_routing", "runtime_budget_guard"):
            self.assertIn(k, s["capability_keys"])
        self.assertIn("cua_runtime_policy", s["mcp_tools"])
        self.assertIn("runtime/policy", s["acp_methods"])
        self.assertIn("--runtime-policy", s["cli_flags"])
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_no_red_circle_residue(self):
        with open(os.path.join(os.path.dirname(_HERE), "tuan_cli", "tools",
                               "cua", "mcp_server.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("红圆", src)
        self.assertIn("蓝色方形", src)

@unittest.skipUnless(HAS_DISPLAY, "需要 X11 显示")
class T06_RealX11(unittest.TestCase):
    def test_text_only_visual_task_is_rejected_not_guessed(self):
        from cua import platform_backends as pb
        from cua import desktop_eval as de
        de._cleanup_stray()
        p = subprocess.Popen(["xmessage", "-geometry", "300x140+400+250", "V9Target"],
                             env={"DISPLAY": os.environ["DISPLAY"]},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        env = de.X11DesktopEnv(); env.procs = [p]; env.settle()
        try:
            cfg = asm._Cfg("http://127.0.0.1:1/v1"); cfg.mode = "drive"
            a, caps, d = adaptive.build_adaptive(cfg, mode="text_only")
            self.assertEqual(d.mode, "text_only")
            visual = a.runtime_policy.plan("canvas 上的动效")
            self.assertEqual(visual.action, "cannot_perform")
            shortcut = a.runtime_policy.plan("向下滚动")
            self.assertEqual(shortcut.action, "shortcut")
            self.assertFalse(caps["decision_model_receives_image"])
            self.assertEqual(a.runtime_policy.stats["image_calls"], 0)
        finally:
            p.terminate(); p.wait(timeout=2)

if __name__ == "__main__":
    unittest.main()
