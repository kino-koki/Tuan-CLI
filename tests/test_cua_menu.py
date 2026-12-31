import sys, os, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tuan_cli.tui import main_menu as mm
from tuan_cli.i18n.locales import (zh_CN, en, ja, ko, es, pt_BR, fr, de, ru,
                                   zh_TW)
LOCS = [("zh_CN", zh_CN), ("en", en), ("ja", ja), ("ko", ko), ("es", es),
        ("pt_BR", pt_BR), ("fr", fr), ("de", de), ("ru", ru),
        ("zh_TW", zh_TW)]


class T(unittest.TestCase):
    def test_no_duplicate(self):
        r = mm.cross_check()
        self.assertTrue(r["ok"], r["issues"])

    def test_cover_real_slash(self):
        from tuan_cli.cli.cmd_slash import SLASH_COMMAND_NAMES
        names = list(SLASH_COMMAND_NAMES)
        r = mm.cross_check(known_commands=names)
        idx = mm.build_index()
        covered = sum(1 for c in names if "/" + c.lstrip("/") in idx)
        self.assertGreaterEqual(covered * 100 // len(names), 90)
        self.assertEqual([i for i in r["issues"] if i["level"] == "error"], [])

    def test_i18n_all_locales(self):
        need = mm.cross_check()["required_i18n_keys"]
        for name, mod in LOCS:
            tr = mod.TRANSLATIONS
            missing = [k for k in need if k not in tr]
            self.assertEqual(missing, [], name + " missing " + str(missing))

    def test_module_of(self):
        self.assertEqual(mm.module_of("/model"), "model")
        self.assertEqual(mm.module_of("undo"), "safety")
        self.assertEqual(mm.module_of("/nonexistent_xyz"), "other")

    def test_render_has_modules_and_badge(self):
        out = mm.render(["/model", "/undo", "/swarm"])
        self.assertIn("模型与供应商", out)
        self.assertIn("安全与回滚", out)
        self.assertIn("Tuan 独有", out)

    def test_render_table_width(self):
        self.assertTrue(len(mm.render_table(width=60)) > 0)

    def test_group_keeps_order(self):
        g = mm.group_commands(["/undo", "/model", "/new"])
        self.assertEqual(list(g)[0], "session")
        self.assertEqual(list(g)[1], "model")

    def test_tuan_only_modules(self):
        ids = {m["id"] for m in mm.MODULES if m.get("tuan_only")}
        self.assertTrue({"model", "safety", "cua"} <= ids)


if __name__ == "__main__":
    unittest.main()
