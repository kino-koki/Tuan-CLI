# -*- coding: utf-8 -*-
"""v49: 整合推送降级回归修复 + CLI 命令面六张清单一致性。

此前 CI 只跑 test_cua_*.py, 全仓上游回归一直没被发现:
parser.py / parser_commands.py / cmd_slash.py 被换成更旧版本, 丢了 Internet
出网总闸、静态注册表冷启动优化、marketplace/security-setup 等子命令。
"""
import ast
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _const(path: str, name: str):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        target = (node.target if isinstance(node, ast.AnnAssign)
                  else node.targets[0] if isinstance(node, ast.Assign) else None)
        if getattr(target, "id", None) != name:
            continue
        value = node.value
        if isinstance(value, ast.Call) and value.args:
            value = value.args[0]
        return ast.literal_eval(value)
    raise KeyError(name)


class T01_CommandSurface(unittest.TestCase):
    def setUp(self):
        self.names = list(_const("tuan_cli/cli/cmd_slash.py", "SLASH_COMMAND_NAMES"))
        self.meta = _const("tuan_cli/cli/cmd_slash.py", "_CMD_META")
        self.core = set(_const("tuan_cli/cli/slash_tier.py", "CORE_SLASH_COMMANDS"))
        self.expert = set(_const("tuan_cli/cli/slash_tier.py", "EXPERT_SLASH_COMMANDS"))
        self.cat = _const("tuan_cli/cli/cmd_help.py", "CATEGORIZED_HELP")
        self.listed = [x for v in self.cat.values() for x in v]

    def test_all_six_lists_agree(self):
        self.assertEqual(len(self.names), len(set(self.names)))
        self.assertEqual(set(self.meta), set(self.names))
        self.assertEqual(len(self.listed), len(set(self.listed)))
        self.assertEqual(set(self.listed), set(self.names))
        self.assertTrue(self.core <= set(self.names))
        self.assertTrue(self.expert <= set(self.names))
        self.assertFalse(self.core & self.expert)

    def test_internet_is_core_and_documented(self):
        self.assertIn("/internet", self.core)
        self.assertIn("出厂 OFF", self.meta["/internet"])
        self.assertIn("/internet", self.listed)
        self.assertIn("/cua", self.listed)

    def test_dispatch_branches_present(self):
        src = (ROOT / "tuan_cli/cli/cmd_slash.py").read_text(encoding="utf-8")
        for n in ("/internet", "/cua"):
            self.assertIn(f'head == "{n}"', src)

    def test_categorized_help_exposes_common_commands(self):
        from tuan_cli.cli.cmd_help import categorized_help_text
        text = categorized_help_text()
        for n in ("/cua", "/internet", "/watch", "/reach", "/approvals",
                  "/deep-research", "/code-review"):
            self.assertIn(n, text, f"/help 分类里看不到 {n}")

    def test_static_registry_and_menu(self):
        from tuan_cli.cli._command_registry_static import _STATIC_COMMAND_REGISTRY
        from tuan_cli.tui import main_menu as mm
        self.assertEqual(_STATIC_COMMAND_REGISTRY.get("cmd_internet"), ".cmd_internet")
        self.assertEqual(_STATIC_COMMAND_REGISTRY.get("cmd_security_setup"),
                         ".cmd_security_setup")
        c = mm.cross_check(known_commands=self.names)
        self.assertEqual(c["error_count"], 0)
        self.assertEqual(c["duplicate_count"], 0)
        self.assertEqual([m for m in mm.list_modules()
                          if m["id"] == "cua"][0]["commands"], ["cua"])


class T02_NoDowngrade(unittest.TestCase):
    """哨兵: 关键文件一旦被换回旧版本, 这里先红。"""

    def test_parser_static_registry_restored(self):
        src = (ROOT / "tuan_cli/cli/parser.py").read_text(encoding="utf-8")
        self.assertIn("_STATIC_COMMAND_REGISTRY", src)
        self.assertIn('".cmd_internet"', src)

    def test_parser_commands_restored_and_new_features_kept(self):
        src = (ROOT / "tuan_cli/cli/parser_commands.py").read_text(encoding="utf-8")
        for mark in ('"Internet"', '"security-setup"', '"marketplace"',
                     "--pill-status", "--ultrareview", '"hermes-sync"',
                     '"reconcile"'):
            self.assertIn(mark, src, mark)

    def test_build_parser_accepts_internet_and_security_setup(self):
        from tuan_cli.cli.parser import build_parser
        p = build_parser()
        a = p.parse_args(["Internet", "status"])
        self.assertEqual(a.func, "cmd_internet")
        b = p.parse_args(["security-setup", "--show"])
        self.assertEqual(b.func, "cmd_security_setup")
        c = p.parse_args(["models", "hermes-sync", "--json"])
        self.assertEqual(getattr(c, "model_cmd", ""), "hermes-sync")


class T03_ManagerInternetGate(unittest.TestCase):
    """执行入口按出网总闸收紧 verdict.network, 并补执行面审计。"""

    def _mgr(self):
        from tuan_cli.sandbox import manager as m
        return m.SandboxManager()

    def test_off_tightens_network(self):
        from tuan_cli.sandbox.verdict import Verdict
        mgr = self._mgr()
        seen = {}
        with mock.patch("tuan_cli.net_gate.is_enabled", return_value=False), \
             mock.patch.object(mgr, "_execute_backend_raw",
                               side_effect=lambda c, v, cwd, t: (
                                   seen.update(network=v.network) or None)):
            mgr._execute_backend("echo hi", Verdict(network=True), ".", 1.0)
        self.assertIs(seen.get("network"), False)
        self.assertTrue(getattr(mgr, "_last_internet_tighten", False))

    def test_on_keeps_network(self):
        from tuan_cli.sandbox.verdict import Verdict
        mgr = self._mgr()
        seen = {}
        with mock.patch("tuan_cli.net_gate.is_enabled", return_value=True), \
             mock.patch.object(mgr, "_execute_backend_raw",
                               side_effect=lambda c, v, cwd, t: (
                                   seen.update(network=v.network) or None)):
            mgr._execute_backend("echo hi", Verdict(network=True), ".", 1.0)
        self.assertIs(seen.get("network"), True)
        self.assertFalse(getattr(mgr, "_last_internet_tighten", True))

    def test_execution_audit_hook_exists_and_is_noop_by_default(self):
        from tuan_cli.sandbox.verdict import Verdict
        mgr = self._mgr()
        self.assertTrue(hasattr(mgr, "_emit_execution_audit"))
        r = mgr._execute_backend_raw
        self.assertTrue(callable(r))
        # 无 auditor/bus 时不应抛异常/落盘
        mgr._emit_execution_audit("echo", Verdict(network=False),
                                  __import__("tuan_cli.sandbox.manager",
                                             fromlist=["SandboxExecResult"])
                                  .SandboxExecResult(returncode=0))


if __name__ == "__main__":
    unittest.main()
