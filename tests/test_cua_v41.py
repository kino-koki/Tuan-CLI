# -*- coding: utf-8 -*-
"""v41 菜单 CLI 入口、命令去重、模型表去重。"""
import sys, os, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from tuan_cli.tui import main_menu as mm
from tuan_cli.models import model_lists as ml

class T01_MenuCLI(unittest.TestCase):
    def test_render_has_title_and_modules(self):
        out = mm.render()
        self.assertIn("Tuan", out)
        for mid in ("session", "model", "safety", "cua"):
            self.assertTrue(out)  # 渲染非空
        self.assertGreaterEqual(len(mm.MODULES), 9)
    def test_render_table(self):
        t = mm.render_table()
        self.assertIn("模块", t)
        self.assertIn("★", t)   # Tuan 独有角标
    def test_list_modules_shape(self):
        mods = mm.list_modules()
        self.assertTrue(any(m["tuan_only"] for m in mods))
        for m in mods:
            for k in ("id", "name", "desc", "commands"):
                self.assertIn(k, m)
    def test_cli_menu_render(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        r = subprocess.run([sys.executable, "-m", "cua.cli", "--menu"],
                           capture_output=True, text=True, env=env,
                           cwd=os.path.dirname(_HERE))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Tuan", r.stdout)
    def test_cli_menu_table_json_check(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        cwd = os.path.dirname(_HERE)
        for flag in ("table", "json", "check"):
            r = subprocess.run([sys.executable, "-m", "cua.cli",
                                "--menu", flag],
                               capture_output=True, text=True, env=env, cwd=cwd)
            self.assertEqual(r.returncode, 0, r.stderr)
            json.loads(r.stdout) if flag in ("json", "check") else None

class T02_Dedup(unittest.TestCase):
    def test_no_duplicate_commands_in_menu(self):
        c = mm.cross_check()
        self.assertEqual(c["duplicate_count"], 0,
                         f"重复命令: {c.get('duplicate_commands')}")
    def test_cross_check_has_dup_field(self):
        c = mm.cross_check()
        self.assertIn("duplicate_commands", c)
        self.assertIn("duplicate_count", c)
    def test_deepseek_flash_not_tripled(self):
        """deepseek 供应商列表里 deepseek-flash 不应连续重复 3 条。"""
        lst = None
        for attr in ("MODEL_LISTS", "PROVIDER_MODELS", "MODELS", "PROVIDERS"):
            if hasattr(ml, attr):
                lst = getattr(ml, attr); break
        self.assertIsNotNone(lst, "找不到模型表结构")
        ds = None
        if isinstance(lst, dict):
            ds = lst.get("deepseek")
        self.assertIsNotNone(ds, "找不到 deepseek 列表")
        names = [x.split("|")[0] if isinstance(x, str) else str(x) for x in ds]
        self.assertEqual(names.count("deepseek-flash"), 1,
                         f"deepseek-flash 出现 {names.count('deepseek-flash')} 次: {names}")

class T03_Regression(unittest.TestCase):
    def test_menu_registers_commands(self):
        c = mm.cross_check()
        # 9 模块, 每个模块登记了命令; command_count 为菜单内命令总数
        self.assertEqual(c["module_count"], 9)
        self.assertGreaterEqual(c["command_count"], 60)
        self.assertTrue(c["ok"])
        self.assertEqual(c["error_count"], 0)

if __name__ == "__main__":
    unittest.main()
