#!/usr/bin/env python3
"""从 CLI 源码的 ``_register_command`` 调用生成/校验静态命令注册表。

用法:
    python scripts/gen_command_registry.py --emit   # 重写 _command_registry_static.py
    python scripts/gen_command_registry.py --check  # 只校验, 漂移则退出 1 (CI 门禁)

设计: 单一真源是各 cmd_* 模块里的 ``_register_command(name, module_path)``
调用。静态表只是把这份映射在**不导入任何模块**的前提下提前物化, 用于
消除 CLI 冷启动时 48 个 eager import。二者必须逐项一致。
"""
from __future__ import annotations

import argparse
import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI_DIR = ROOT / "tuan_cli" / "cli"
TARGET = CLI_DIR / "_command_registry_static.py"

HEADER = '''"""CLI 命令静态注册表 —— 由 ``scripts/gen_command_registry.py`` 从源码 AST 生成。

为什么不靠"导入 48 个 cmd 模块来触发 _register_command":
  ``tuan --version`` / ``tuan --help`` / 任意轻量命令在旧实现里都要先导入
  48 个自注册模块 (连带 100+ 个 tuan_cli 子模块), 实测冷启动 ~2.7s, 其中
  90% 花在这批 eager import 上, 而 argparse 构建只占 ~100ms。注册表本质是
  ``name -> module_path`` 的静态映射, 用 AST 抽出来即可零导入命中。

单一真源仍是各模块里的 ``_register_command(name, path)`` 调用;
``scripts/gen_command_registry.py --check`` 会把本表与源码逐项比对,
漏生成/改名/多注册都会让门禁变红, 不是手工维护的第二份清单。
"""

from __future__ import annotations

_STATIC_COMMAND_REGISTRY: dict[str, str] = {
'''
FOOTER = '''}

__all__ = ["_STATIC_COMMAND_REGISTRY"]
'''


def collect() -> dict[str, str]:
    pairs: dict[str, str] = {}
    for dp, dns, fns in os.walk(CLI_DIR):
        dns[:] = [d for d in dns if d != "__pycache__"]
        for fn in sorted(fns):
            if not fn.endswith(".py") or fn == TARGET.name:
                continue
            path = Path(dp) / fn
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Name)
                        and node.func.id == "_register_command"):
                    continue
                if len(node.args) != 2 or not all(
                        isinstance(a, ast.Constant) and isinstance(a.value, str)
                        for a in node.args):
                    continue
                name, mod = node.args[0].value, node.args[1].value
                if name in pairs and pairs[name] != mod:
                    raise SystemExit(
                        f"注册冲突: {name!r} -> {pairs[name]!r} 与 {mod!r} ({path})")
                pairs[name] = mod
    return pairs


def render(pairs: dict[str, str]) -> str:
    body = "".join(f"    {k!r}: {v!r},\n" for k, v in sorted(pairs.items()))
    return HEADER + body + FOOTER


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--emit", action="store_true", help="重写静态表")
    ap.add_argument("--check", action="store_true", help="只校验一致性")
    args = ap.parse_args()
    if not (args.emit or args.check):
        args.check = True
    pairs = collect()
    rendered = render(pairs)
    current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
    if args.emit:
        if current != rendered:
            TARGET.write_text(rendered, encoding="utf-8")
            print(f"generated -> {TARGET.relative_to(ROOT)} ({len(pairs)} 项)")
        else:
            print(f"unchanged ({len(pairs)} 项)")
        return 0
    if current != rendered:
        print("命令注册表与源码不一致, 请运行 python scripts/gen_command_registry.py --emit")
        import difflib
        print("".join(difflib.unified_diff(
            current.splitlines(True), rendered.splitlines(True),
            fromfile="current", tofile="expected"))[:3000])
        return 1
    print(f"OK: 命令注册表与源码一致 ({len(pairs)} 项)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
