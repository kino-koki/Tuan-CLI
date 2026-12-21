"""v43: Web 工作台可视操作 / 后台 CUA 桥接层回归测试。"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tuan_cli.web.cua_bridge import BackgroundCuaService  # noqa: E402
from tuan_cli.web.frontend import (  # noqa: E402
    DESKTOP_FRONTEND_HTML, PHONE_FRONTEND_HTML, CUA_PANEL_HTML, _inject_panel,
)


class T(unittest.TestCase):
    def test_panel_injected_both_pages(self):
        for name, html in (("desktop", DESKTOP_FRONTEND_HTML),
                           ("phone", PHONE_FRONTEND_HTML)):
            self.assertIn("tuanCuaFab", html, name)
            self.assertLess(html.find("tuanCuaFab"), html.rfind("</body>"), name)
            self.assertEqual(html.count('id="tuanCuaFab"'), 1)  # 唯一按钮

    def test_inject_idempotent(self):
        once = _inject_panel("<html><body>x</body></html>")
        self.assertEqual(_inject_panel(once), once)
        self.assertEqual(once.count('id="tuanCuaFab"'), 1)

    def test_inject_no_anchor(self):
        self.assertIn("tuanCuaFab", _inject_panel("<html>no body</html>"))

    def test_foreground_mode_guard(self):
        s = BackgroundCuaService("/tmp", quiet_seconds=0.2, wait_timeout=0.3)
        r = s.set_mode("drive")
        self.assertFalse(r["ok"])
        self.assertIn("allow_foreground", r["error"])
        s.close()

    def test_unknown_mode_rejected(self):
        s = BackgroundCuaService("/tmp")
        self.assertFalse(s.set_mode("yolo")["ok"])
        s.close()

    def test_status_shape_and_no_image_to_model(self):
        s = BackgroundCuaService("/tmp", quiet_seconds=0.2, wait_timeout=0.3)
        st = s.status()
        for k in ("available", "mode", "busy", "user_active", "paused",
                  "stopped", "epoch", "image_to_model", "job", "events"):
            self.assertIn(k, st)
        self.assertFalse(st["image_to_model"])
        self.assertIn(st["mode"], ("background", ""))
        s.close()

    def test_job_commands_json_serializable(self):
        # 真实缺陷: HandleResult.commands 含 Command 对象 -> status() 序列化 500
        import json
        from tuan_cli.web.cua_bridge import _cmd_str
        class C:
            def to_line(self): return "click 1 2"
        self.assertEqual(_cmd_str(C()), "click 1 2")
        self.assertEqual(_cmd_str("scroll -3"), "scroll -3")
        s = BackgroundCuaService("/tmp", quiet_seconds=0.1, wait_timeout=0.3)
        s._ensure()
        s.act("向下滚动")
        time.sleep(0.9)
        json.dumps(s.status())   # 必须不抛
        s.close()

    def test_user_active_defers_without_action(self):
        import threading
        s = BackgroundCuaService("/tmp", quiet_seconds=1.0, wait_timeout=0.5)
        s._ensure()
        stop = threading.Event()
        def busy():
            while not stop.is_set():
                s._last_user_active = time.monotonic()
                time.sleep(0.05)
        threading.Thread(target=busy, daemon=True).start()
        s.act("点击第 1 项")
        time.sleep(0.9)
        stop.set()
        j = s.status()["job"]
        self.assertEqual(j["state"], "deferred_user_active")
        self.assertIn("未执行任何动作", j["detail"])
        self.assertEqual(s.status()["mode"], "background")
        s.close()

    def test_observe_returns_shape(self):
        s = BackgroundCuaService("/tmp", quiet_seconds=0.2, wait_timeout=0.3)
        o = s.observe()
        self.assertIn("items", o)
        self.assertIn("frame", o)
        self.assertIn("tree_source", o)
        s.close()

    def test_panel_has_controls(self):
        for token in ("tcRun", "tcStop", "tcResume", "tcMode", "tcItems",
                      "tcFrame", "tcLog", "/api/cua/act", "/api/cua/observe"):
            self.assertIn(token, CUA_PANEL_HTML)


if __name__ == "__main__":
    unittest.main()


class T44(unittest.TestCase):
    """v44: 编号直达 / 后台点击策略 / 队列 / 能力摘要。"""

    def setUp(self):
        self.s = BackgroundCuaService("/tmp", quiet_seconds=0.1, wait_timeout=0.5)
        self.s._ensure()
        if self.s.available:
            self.s.observe()

    def tearDown(self):
        self.s.close()

    def test_caps_shape(self):
        c = self.s.caps()
        for k in ("contract", "numbered_click_route", "task_queue",
                  "background_click_policy", "image_to_model", "model_side"):
            self.assertIn(k, c)
        self.assertFalse(c["image_to_model"])
        self.assertEqual(c["background_click_policy"], "window_click")

    def test_policy_guard(self):
        self.assertFalse(self.s.set_policy("yolo")["ok"])
        self.assertEqual(self.s.set_policy("window_scoped")["policy"], "window_scoped")
        self.assertEqual(self.s.set_policy("window_click")["policy"], "window_click")
        self.assertEqual(self.s.set_policy("strict")["policy"], "strict")

    def test_queue_accepts_multiple(self):
        if not self.s.available:
            self.skipTest("CUA 不可用")
        a = self.s.act("向下滚动"); b = self.s.act("向上滚动")
        self.assertTrue(a["ok"]); self.assertTrue(b["ok"])
        self.assertNotEqual(a["job_id"], b["job_id"])
        self.assertGreaterEqual(self.s.status()["queue_len"] + 1, 1)
        time.sleep(2.0)
        self.assertFalse(self.s.status()["busy"])

    def test_numbered_strict_never_grabs_mouse(self):
        if not self.s.available:
            self.skipTest("CUA 不可用")
        self.s.observe()
        self.s.set_policy("strict")
        self.s.act("# 1")
        time.sleep(1.0)
        j = self.s.status()["job"]
        self.assertEqual(j.get("route"), "numbered")
        self.assertEqual(j["state"], "refused")
        # v51: 两种拒绝原因都合法且都不抢鼠标 —— 有编号视图但 strict 无
        # 元素级后端时「拒绝静默降级」, 无窗口树时「拒绝猜坐标」。
        # 断言写死前者会让无 DISPLAY 环境假红 (该测试此前不在 CI 的
        # test_cua_*.py discover 里, 一直没暴露)。
        self.assertTrue(any(w in j["detail"]
                            for w in ("拒绝静默降级", "拒绝猜坐标")),
                        j["detail"])
        hist = self.s._agent.executor.history
        # 观测不足时根本不会进 Executor (history 为空), 这同样是零动作证据;
        # 进过 Executor 则必须是 background 模式下的失败/跳过, 不允许成功动作。
        self.assertFalse(any(h["ok"] and not h.get("skipped") for h in hist),
                         hist)
        for h in hist:
            self.assertEqual(h["mode"], "background")
        self.assertNotIn("[降级坐标]", j["detail"])

    def test_numbered_window_scoped_real_backend(self):
        if not self.s.available or not self.s._last_tree:
            self.skipTest("无 X11 结构化树")
        self.s.observe()
        self.s.set_policy("window_scoped")
        self.s.act("# 1")
        time.sleep(1.0)
        j = self.s.status()["job"]
        self.assertEqual(j.get("route"), "numbered")
        if j["state"] == "done":
            self.assertIn("[后台无障碍]", j["detail"])
            self.assertTrue(j["commands"])
            self.assertTrue(self.s._agent.executor.history[-1]["ok"])
        else:
            # 无 xdotool / 目标窗口时如实拒绝, 不猜坐标
            self.assertIn("拒绝", j["detail"])

    def test_observe_view_signature_stable(self):
        if not self.s.available:
            self.skipTest("CUA 不可用")
        a = self.s.observe(); b = self.s.observe()
        self.assertEqual(a.get("view_signature"), b.get("view_signature"))
        self.assertEqual(self.s.status()["numbered_view_signature"],
                         a.get("view_signature"))


class T45(unittest.TestCase):
    """v45: 可用且不抢鼠标的窗口级点击 / 多动作 / 审计时间线 / 契约登记。"""

    def setUp(self):
        self.s = BackgroundCuaService("/tmp", quiet_seconds=0.1, wait_timeout=0.5)
        self.s._ensure()
        if self.s.available:
            self.s.observe()

    def tearDown(self):
        self.s.close()

    def test_parse_action(self):
        f = BackgroundCuaService._parse_action
        self.assertEqual(f("# 3")["kind"], "click")
        self.assertEqual(f("# 3")["n"], 3)
        self.assertEqual(f("# 3 双击")["kind"], "dblclick")
        self.assertEqual(f("# 3 右键")["kind"], "rightclick")
        self.assertEqual(f("第 2 项 滚动 -5")["delta"], -5)
        self.assertEqual(f("# 1 输入 hello")["text"], "hello")
        self.assertEqual(f("# 1 热键 ctrl+s")["combo"], "ctrl+s")
        self.assertIsNone(f("向下滚动"))

    def test_default_policy_window_click_and_real_actions(self):
        if not self.s.available or not self.s._last_tree:
            self.skipTest("无 X11 结构化树")
        self.assertEqual(self.s.caps()["background_click_policy"], "window_click")
        seen = []
        for task in ("# 1", "# 1 双击", "# 1 滚动 -3", "# 1 输入 hi",
                     "# 1 热键 ctrl+s"):
            self.s.act(task)
            time.sleep(0.8)
            j = self.s.status()["job"]
            seen.append((task, j["state"], j.get("route"), j.get("commands")))
        for t, st, route, cmds in seen:
            self.assertEqual(st, "done", t)
            self.assertEqual(route, "numbered", t)
            self.assertTrue(cmds, t)
        self.assertTrue(all("XSendEvent" in str(self.s._agent.executor.history[i])
                            or self.s._agent.executor.history[i]["ok"]
                            for i in range(-len(seen), 0)))

    def test_out_of_range_ref_refuses(self):
        if not self.s.available:
            self.skipTest("CUA 不可用")
        self.s.act("# 9999")
        time.sleep(1.0)
        j = self.s.status()["job"]
        self.assertEqual(j["state"], "refused")
        self.assertIn("拒绝猜坐标", j["detail"])

    def test_timeline_shape(self):
        t = self.s.timeline(20)
        self.assertTrue(t["ok"])
        for k in ("counts", "rows", "image_to_model", "audit_path"):
            self.assertIn(k, t)
        self.assertFalse(t["image_to_model"])
        self.assertEqual(t["limit"], 20)
        self.assertIsInstance(t["rows"], list)
        self.assertIn("memory", t["counts"])

    def test_cua_endpoints_declared_and_documented(self):
        """新增 /api/cua/* 必须进契约快照与端点文档 (文档零漂移)。"""
        import json
        from pathlib import Path
        from tuan_cli.api_contract import (collect_contract, load_baseline,
                                           render_endpoints_doc, ENDPOINTS_DOC)
        root = Path(ROOT)
        c = collect_contract(root)
        web = set(c["faces"]["web_api"])
        for ep in ("GET /api/cua/status", "GET /api/cua/observe",
                   "GET /api/cua/caps", "GET /api/cua/timeline",
                   "POST /api/cua/act", "POST /api/cua/mode",
                   "POST /api/cua/stop", "POST /api/cua/resume",
                   "POST /api/cua/policy"):
            self.assertIn(ep, web, ep)
            self.assertIn(ep, set(load_baseline(root)["faces"]["web_api"]), ep)
        doc = (root / ENDPOINTS_DOC).read_text(encoding="utf-8")
        self.assertEqual(doc, render_endpoints_doc(c))
        self.assertIn("/api/cua/timeline", doc)

    def test_unauthorized_cua_get_rejected(self):
        """缩略画面是敏感数据: 无 cookie 一律 401。"""
        import threading, tempfile, urllib.request, urllib.error
        from unittest.mock import MagicMock
        from tuan_cli.web.server import WebServer
        # v51: 固定端口 18113 被上轮遗留/并行运行占用时, 本测试会连到
        # 别人的服务并误报「未授权可访问」; 用 port=0 让 OS 分配, 读
        # srv.port (WebServer.serve_forever 已回写实际端口)。
        srv = WebServer(MagicMock(), tempfile.mkdtemp(),
                        host="127.0.0.1", port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        time.sleep(1.0)
        port = srv.port
        # v51 真修: tests/conftest.py 装了全局 opener, 401 时会自动取首页
        # cookie 重放, 所以全局 urlopen「无 cookie」并不成立 —— 此前该安全
        # 测试实际验的是「浏览器自然流程」而非「无令牌必须 401」。按
        # conftest 约定自建裸 opener (无 cookie processor / 无重试)。
        bare = urllib.request.build_opener()
        try:
            for p in ("/api/cua/observe", "/api/cua/timeline", "/api/cua/caps"):
                try:
                    bare.open("http://127.0.0.1:%d%s" % (port, p), timeout=5)
                    self.fail("未授权可访问 " + p)
                except urllib.error.HTTPError as e:
                    self.assertEqual(e.code, 401, p)
        finally:
            srv.cua.close()


class T47(unittest.TestCase):
    """v47: 指针安全真修 / restorative 真副作用 / 装饰过滤 / 契约。"""

    def setUp(self):
        self.s = BackgroundCuaService("/tmp", quiet_seconds=0.1, wait_timeout=0.5)
        self.s._ensure()

    def tearDown(self):
        self.s.close()

    @staticmethod
    def _wm_tree():
        """模拟 xfwm4 frame + client + 装饰角的 parent 链。"""
        return [
            {"id": "100", "name": "x11:100", "box": {"x": 300, "y": 200,
             "w": 310, "h": 174, "center": (455, 287)}, "parent": "1"},
            {"id": "101", "name": "x11:101", "box": {"x": 300, "y": 358,
             "w": 16, "h": 16, "center": (308, 366)}, "parent": "100"},
            {"id": "200", "name": "xmessage", "box": {"x": 305, "y": 229,
             "w": 300, "h": 140, "center": (455, 299)}, "parent": "100"},
            {"id": "201", "name": "x11:201", "box": {"x": 310, "y": 347,
             "w": 36, "h": 17, "center": (328, 355)}, "parent": "200"},
            {"id": "999", "name": "xfwm4", "box": {"x": 10, "y": 10,
             "w": 10, "h": 10, "center": (15, 15)}, "parent": "1"},
        ]

    def test_filter_decorations(self):
        tree = self._wm_tree()
        keep, excluded = BackgroundCuaService._filter_decorations(tree)
        ids = {n["id"] for n in keep}
        self.assertEqual(ids, {"200", "201"})
        self.assertEqual(excluded, 3)
        # 无 parent 的历史数据原样保留, 不退化
        flat = [{"id": "1", "name": "x11:1", "box": {"x": 0, "y": 0}}]
        self.assertEqual(BackgroundCuaService._filter_decorations(flat),
                         (flat, 0))

    def test_policy_restorative_and_caps(self):
        self.assertFalse(self.s.set_policy("bogus")["ok"])
        # v51: 服务端必须强制二次确认, 浏览器 confirm() 不是安全边界
        denied = self.s.set_policy("restorative")
        self.assertFalse(denied["ok"])
        self.assertIn("allow_injection", denied["error"])
        self.assertNotEqual(self.s.background_click_policy, "restorative")
        self.assertEqual(self.s.set_policy("restorative",
                                           allow_injection=True)["policy"],
                         "restorative")
        c = self.s.caps()
        self.assertTrue(c["pointer_safe_background"] is False
                        or c["background_click_policy"] == "restorative")
        self.assertTrue(c["restorative_restores_pointer"])
        self.assertTrue(c["wm_decoration_filter"])
        self.s.set_policy("window_click")
        self.assertTrue(self.s.caps()["pointer_safe_background"])

    @unittest.skipUnless(bool(os.environ.get("DISPLAY")), "需要 X11 显示")
    def test_window_click_does_not_move_pointer(self):
        if not self.s.available:
            self.skipTest("CUA 不可用")
        import subprocess
        self.s.observe()
        subprocess.run(["xdotool", "mousemove", "811", "522"],
                       capture_output=True)
        time.sleep(0.2)
        loc = lambda: subprocess.run(
            ["xdotool", "getmouselocation"], capture_output=True,
            text=True).stdout.strip()
        before = loc()
        self.s.act("# 1")
        time.sleep(1.0)
        j = self.s.status()["job"]
        self.assertEqual(j["state"], "done")
        self.assertEqual(before, loc(), "window_click 移动了全局指针")
        self.assertIn("XSendEvent", j["detail"])
        self.assertNotIn("mousemove", j["detail"])

    @unittest.skipUnless(bool(os.environ.get("DISPLAY")), "需要 X11 显示")
    def test_restorative_real_side_effect_and_restore(self):
        if not self.s.available:
            self.skipTest("CUA 不可用")
        import subprocess
        from tuan_cli.tools.cua import desktop_eval as de
        from tuan_cli.tools.cua import platform_backends as pb
        de._cleanup_stray(); time.sleep(0.3)
        p = de._spawn_xmessage("EvalTarget", 300, 200)
        time.sleep(0.8)
        try:
            o = self.s.observe()
            btn = next((it for it in o["items"]
                        if it["x"] == 328 and it["y"] == 355), None)
            self.assertIsNotNone(btn, "过滤后应保留真实按钮")
            self.assertGreater(o.get("decorations_excluded", 0), 0)
            subprocess.run(["xdotool", "mousemove", "811", "522"],
                           capture_output=True)
            time.sleep(0.2)
            loc = lambda: subprocess.run(
                ["xdotool", "getmouselocation"], capture_output=True,
                text=True).stdout.strip()
            before = loc()
            self.s.set_policy("restorative", allow_injection=True)
            self.s.act("# " + str(btn["n"]))
            time.sleep(1.4)
            j = self.s.status()["job"]
            self.assertEqual(j["state"], "done")
            self.assertIn("pointer_restored=True", j["detail"])
            self.assertEqual(p.poll(), 0, "真 XTest 注入应关闭 xmessage")
            self.assertEqual(before, loc(), "restorative 未还原指针")
            self.assertLess(len(pb.x11_native_tree()), 25)
        finally:
            try: p.terminate(); p.wait(timeout=2)
            except Exception: pass
