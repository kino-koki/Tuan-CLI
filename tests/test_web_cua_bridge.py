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
