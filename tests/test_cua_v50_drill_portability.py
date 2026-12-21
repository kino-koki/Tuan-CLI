# -*- coding: utf-8 -*-
"""v50: CI 显示栈自洽 + 真机演练环境无关 (按钮动态定位 / 诚实跳过)。"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 必须是 str: 其它测试用 os.pathsep.join(sys.path) 构造子进程 PYTHONPATH,
# 插入 PosixPath 会让那批测试整体 TypeError (测试间全局状态污染)。
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tuan_cli" / "tools"))


class T01_DisplayStack(unittest.TestCase):
    def test_ci_self_start_brings_wm(self):
        src = (ROOT / "scripts/cua_ci.sh").read_text(encoding="utf-8")
        self.assertIn("xfwm4 --display", src)
        self.assertIn("CUA_WM_PID", src)
        self.assertIn('kill "${CUA_WM_PID:-}"', src)
        # 探测用真实连通性, 不是 DISPLAY 环境变量存在
        self.assertIn("probe_capabilities().display", src)

    def test_gui_boot_has_wm_and_xtest(self):
        src = (ROOT / "scripts/cua_gui_boot.sh").read_text(encoding="utf-8")
        for mark in ("xfwm4", "+extension XTEST", "GUI_READY", "Xvfb"):
            self.assertIn(mark, src)


class T02_DrillPortability(unittest.TestCase):
    def setUp(self):
        self.src = (ROOT / "scripts/cua_web_pointer_drill.py").read_text(
            encoding="utf-8")

    def test_dynamic_button_locate(self):
        self.assertIn("_button_center", self.src)
        self.assertIn("_window_id", self.src)
        self.assertNotIn("328", self.src)
        self.assertNotIn("355", self.src)

    def test_honest_skip_instead_of_stale_job(self):
        self.assertIn('"skipped": True', self.src)
        self.assertIn("不宣称 restorative 真副作用", self.src)
        self.assertIn('"button_center"', self.src)

    def test_decorations_is_report_only(self):
        self.assertIn(">= 0", self.src)
        self.assertNotIn("decorations_excluded\", 0) > 0", self.src)

    def test_portability_gate_passes(self):
        import subprocess
        r = subprocess.run([sys.executable,
                            str(ROOT / "scripts/cua_drill_portability_check.py")],
                           capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class T03_DynamicButtonCenter(unittest.TestCase):
    """两种窗口树形态(有/无 WM 装饰)下都能按 parent 链找到真按钮。"""

    @staticmethod
    def _tree(with_wm: bool):
        # client 窗口 (305,229,300x140), 子孙按钮 (310,347,36x17)->(328,355)
        base = [
            {"id": "200", "name": "xmessage",
             "box": {"x": 305, "y": 229, "w": 300, "h": 140}, "parent": "100"},
            {"id": "201", "name": "x11:201",
             "box": {"x": 310, "y": 347, "w": 36, "h": 17},
             "center": (328, 355), "parent": "200"},
        ]
        if with_wm:
            base += [
                {"id": "100", "name": "x11:100",
                 "box": {"x": 300, "y": 200, "w": 310, "h": 174}, "parent": "1"},
                # 装饰角: 落在 client 底部且 y 更大, 旧 max(y) 会误选
                {"id": "101", "name": "x11:101",
                 "box": {"x": 300, "y": 358, "w": 16, "h": 16}, "parent": "100"},
            ]
        return base

    def test_both_shapes(self):
        from cua import desktop_eval as de
        from cua import platform_backends as pb
        import cua.desktop_eval as _mod
        for with_wm in (True, False):
            tree = self._tree(with_wm)
            orig = pb.x11_native_tree
            pb.x11_native_tree = lambda: tree
            try:
                ids = {str(x["id"]) for x in tree}
                wid = de._window_id("xmessage", ids)
                center = de._button_center(ids, wid)
                self.assertEqual(center, (328, 355),
                                 f"with_wm={with_wm} 未定位到真实按钮")
            finally:
                pb.x11_native_tree = orig


class T04_Contract(unittest.TestCase):
    def test_version_and_caps(self):
        from cua import api_contract as ac
        from cua.backends import build_agent
        # v51: 写死 1.18 会在升 1.19 时假红; 与历史测试统一成
        # 前缀兼容 + 单调下限 (不许倒退, 允许演进)。
        self.assertTrue(ac.CONTRACT_VERSION.startswith("cua-api-1."))
        self.assertGreaterEqual(
            int(ac.CONTRACT_VERSION.rsplit(".", 1)[1]), 18)
        self.assertTrue(ac.verify_history()["ok"])
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
        self.assertTrue(caps.get("ci_display_wm"))
        self.assertTrue(caps.get("drill_dynamic_button"))


if __name__ == "__main__":
    unittest.main()
