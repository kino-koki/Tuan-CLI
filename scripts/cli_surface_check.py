#!/usr/bin/env python3
"""v49 CI 门禁: CLI 命令面六张清单一致性 + 上游降级回归哨兵。

为什么需要它
------------
v39-v41 的整合推送把若干文件换成了**更旧版本**(parser.py / parser_commands.py
/ cmd_slash.py), 丢了 `Internet` 出网总闸、静态注册表冷启动优化、marketplace
/ security-setup 等子命令, 而此前 CI 只跑 `test_cua_*.py`, 全仓回归一直没被
发现; 同时 `/help` 分类帮助停留在 83 条, 权威清单已 99 条。本脚本把「权威
清单 ↔ meta ↔ 分类帮助 ↔ tier ↔ 菜单 ↔ 静态注册表 ↔ README/契约基线」做成
一次性机器校验, 并给易被降级的关键文件加哨兵标记。

    python scripts/cli_surface_check.py        # JSON 报告
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _const(path: str, name: str):
    """从源码 AST 取模块级常量, 不 import 模块 (避开 rich 等可选依赖)。"""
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
    raise KeyError(f"{path}:{name}")


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def main() -> int:
    out: dict = {"ok": False, "checks": {}}
    c = out["checks"]
    try:
        names = list(_const("tuan_cli/cli/cmd_slash.py", "SLASH_COMMAND_NAMES"))
        meta = _const("tuan_cli/cli/cmd_slash.py", "_CMD_META")
        core = set(_const("tuan_cli/cli/slash_tier.py", "CORE_SLASH_COMMANDS"))
        expert = set(_const("tuan_cli/cli/slash_tier.py", "EXPERT_SLASH_COMMANDS"))
        cat = _const("tuan_cli/cli/cmd_help.py", "CATEGORIZED_HELP")
        listed = [x for v in cat.values() for x in v]
        slash_src = _text("tuan_cli/cli/cmd_slash.py")

        c["names_unique"] = len(names) == len(set(names))
        c["meta_exact"] = set(meta) == set(names)
        c["categorized_exact"] = (len(listed) == len(set(listed))
                                  and set(listed) == set(names))
        c["tier_subset"] = (core <= set(names) and expert <= set(names)
                            and not (core & expert))
        c["tier_has_internet"] = "/internet" in core
        c["dispatch_matches_list"] = all(
            f'head == "{n}"' in slash_src or f'head in ("{n}"' in slash_src
            for n in ("/cua", "/internet", "/model", "/undo"))
        c["internet_branch_writes_state"] = bool(re.search(
            r'elif head == "/internet":.*?write_state', slash_src, re.S))

        # 菜单与静态注册表
        from tuan_cli.tui import main_menu as mm
        chk = mm.cross_check(known_commands=names)
        c["menu_no_errors"] = chk["error_count"] == 0 and chk["duplicate_count"] == 0
        c["menu_cua_entry"] = ([m for m in mm.list_modules()
                                if m["id"] == "cua"][0]["commands"] == ["cua"])
        reg = _const("tuan_cli/cli/_command_registry_static.py",
                     "_STATIC_COMMAND_REGISTRY")
        c["static_registry_has_internet"] = reg.get("cmd_internet") == ".cmd_internet"
        c["static_registry_has_security_setup"] = (
            reg.get("cmd_security_setup") == ".cmd_security_setup")

        # README 数字 / 契约基线
        readme = _text("README.md")
        c["readme_count_matches"] = (f"{len(names)} slash commands" in readme
                                     and f"currently {len(names)} commands" in readme)
        base = json.loads(_text("bench/api-contract.json"))
        surf = base.get("cli_surface", {})
        base_slash = surf.get("slash_commands", [])
        c["contract_baseline_matches"] = (not base_slash
                                          or sorted(base_slash) == sorted(names))

        # 降级回归哨兵: 这些标记一旦消失, 说明文件又被换成了旧版本
        sentinels = {
            "tuan_cli/cli/parser.py": ["_STATIC_COMMAND_REGISTRY",
                                       '".cmd_internet"'],
            "tuan_cli/cli/parser_commands.py": ['"Internet"', '"security-setup"',
                                                  '"marketplace"', "--pill-status",
                                                  '"hermes-sync"'],
            "tuan_cli/cli/cmd_slash.py": ['"/internet"', '"/cua"',
                                          '/Internet [on|off|status]'],
            "tuan_cli/sandbox/manager.py": ["_execute_backend_raw",
                                            "_emit_execution_audit"],
        }
        c["no_downgrade"] = all(all(m in _text(p) for m in marks)
                                for p, marks in sentinels.items())
        c["slash_count"] = len(names)
        out["ok"] = all(v for k, v in c.items() if k != "slash_count")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["ok"] else 1
    except Exception as exc:  # noqa: BLE001
        out["error"] = repr(exc)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
