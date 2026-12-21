# -*- coding: utf-8 -*-
"""v48: 主 CLI /cua 真接线 + background fail-closed + 契约基线形状。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tuan_cli.tools.cua.executor import Executor
from tuan_cli.tools.cua.protocol import Command


class T01_MainCLIEntry(unittest.TestCase):
    def test_cua_in_authoritative_slash_list(self):
        from tuan_cli.cli.cmd_slash import SLASH_COMMAND_NAMES, _CMD_META
        self.assertEqual(list(SLASH_COMMAND_NAMES).count("/cua"), 1)
        self.assertIn("/cua", _CMD_META)
        self.assertIn("Computer Use", _CMD_META["/cua"])

    def test_dispatch_and_tier(self):
        import inspect
        from tuan_cli.cli import cmd_slash
        from tuan_cli.cli.slash_tier import slash_command_tier
        self.assertIn('head == "/cua"', inspect.getsource(cmd_slash))
        self.assertEqual(slash_command_tier("/cua"), "expert")
        self.assertTrue(hasattr(cmd_slash, "_cmd_cua"))

    def test_menu_cua_module_is_real_entry(self):
        from tuan_cli.tui import main_menu as mm
        from tuan_cli.cli.cmd_slash import SLASH_COMMAND_NAMES
        cua = [m for m in mm.list_modules() if m["id"] == "cua"][0]
        self.assertEqual(cua["commands"], ["cua"])
        self.assertTrue(cua["tuan_only"])
        r = mm.cross_check(known_commands=list(SLASH_COMMAND_NAMES))
        self.assertEqual(r["error_count"], 0)
        self.assertEqual(r["duplicate_count"], 0)
        self.assertIn("/cua", mm.render())
        # watch/reach/web/webphone 不再被误归为 computer use
        self.assertEqual(mm.module_of("/watch"), "extend")
        self.assertEqual(mm.module_of("/reach"), "extend")
        self.assertEqual(mm.module_of("/cua"), "cua")

    def test_cmd_cua_readonly_subcommands(self):
        """主 CLI 入口只读/自检, 不在 slash 里触发真实桌面动作。"""
        import inspect
        from tuan_cli.cli import cmd_slash
        src = inspect.getsource(cmd_slash._cmd_cua)
        for w in ("status", "caps", "contract", "check", "menu", "drills"):
            self.assertIn(w, src)
        self.assertNotIn("build_agent(mode=\"drive\")", src)
        self.assertNotIn("_restore_inject", src)


class T02_BackgroundFailClosed(unittest.TestCase):
    def test_side_effect_without_hook_is_refused(self):
        calls = []
        e = Executor(mode="background",
                     backend=lambda c: calls.append(c) or "GLOBAL")
        r = e.execute(Command("scroll", {"delta": -3}))
        self.assertFalse(r.ok)
        self.assertTrue(r.skipped)
        self.assertEqual(calls, [], "background 副作用命令落到了全局后端")
        self.assertIn("fail-closed", r.detail)

    def test_hook_handles_non_click_commands(self):
        calls, hooked = [], []
        e = Executor(mode="background",
                     backend=lambda c: calls.append(c) or "GLOBAL",
                     background_action=lambda c: hooked.append(c.name) or "WINDOW")
        for name, args in (("scroll", {"delta": -3}),
                           ("type", {"text": "hi"}),
                           ("hotkey", {"combo": "ctrl+s"})):
            r = e.execute(Command(name, args))
            self.assertTrue(r.ok, name)
            self.assertIn("WINDOW", r.detail)
        self.assertEqual(hooked, ["scroll", "type", "hotkey"])
        self.assertEqual(calls, [])

    def test_control_commands_still_pass_through(self):
        calls = []
        e = Executor(mode="background",
                     backend=lambda c: calls.append(c) or "noop",
                     background_action=lambda c: "WINDOW")
        r = e.execute(Command("done", {}))
        self.assertTrue(r.ok)
        self.assertEqual(len(calls), 1)

    def test_other_modes_unchanged(self):
        calls = []
        e = Executor(mode="drive",
                     backend=lambda c: calls.append(c) or "GLOBAL")
        r = e.execute(Command("scroll", {"delta": -3}))
        self.assertTrue(r.ok)
        self.assertEqual(len(calls), 1, "drive 模式不应被 fail-closed 影响")


class T03_BaselineShape(unittest.TestCase):
    def test_history_baselines_flat(self):
        from tuan_cli.tools.cua import api_contract as ac
        r = ac.verify_history()
        self.assertTrue(r["ok"])
        self.assertIn("cua-api-1.17", r["versions"])
        self.assertTrue(all(x["shape_ok"] for x in r["results"].values()))
        self.assertEqual(len(r["versions"]), len(ac.COMPATIBILITY_BASELINES))

    def test_verify_ok(self):
        from tuan_cli.tools.cua import api_contract as ac
        from tuan_cli.tools.cua.backends import build_agent
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
        self.assertTrue(caps.get("background_fail_closed"))
        self.assertTrue(caps.get("main_cli_cua_entry"))


class T04_WebBridgeHook(unittest.TestCase):
    def test_hook_attached(self):
        from tuan_cli.web.cua_bridge import BackgroundCuaService
        s = BackgroundCuaService(ROOT, quiet_seconds=0.1)
        s._ensure()
        try:
            self.assertTrue(s.available, s.unavailable_reason)
            self.assertIsNotNone(s._agent.executor.background_action)
        finally:
            s.close()

    @unittest.skipUnless(bool(os.environ.get("DISPLAY")), "需要 X11 显示")
    def test_regular_task_does_not_move_pointer(self):
        import subprocess
        import time
        from tuan_cli.web.cua_bridge import BackgroundCuaService
        s = BackgroundCuaService(ROOT, quiet_seconds=0.1, wait_timeout=0.4)
        s.observe()
        subprocess.run(["xdotool", "mousemove", "733", "466"],
                       capture_output=True)
        time.sleep(0.2)
        loc = lambda: subprocess.run(
            ["xdotool", "getmouselocation"], capture_output=True,
            text=True).stdout.strip()
        before = loc()
        s.act("向下滚动")
        time.sleep(1.2)
        j = s.status()["job"]
        self.assertEqual(j["state"], "done", j)
        self.assertEqual(j.get("background_refusals"), 0)
        self.assertEqual(before, loc(), "常规任务移动了全局指针")
        self.assertTrue(any(h["cmd"] == "scroll -3" and h["ok"]
                            for h in s._agent.executor.history))
        s.close()


if __name__ == "__main__":
    unittest.main()
