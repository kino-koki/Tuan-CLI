#!/usr/bin/env python3
"""跨平台导入门禁: 模拟 Windows 缺失 POSIX-only 模块, 真跑 import + 静态防回退。

为什么需要
----------
云端 ``Windows · Python 3.12 · portable subset`` 长期判红。本轮定位到一个
**真实跨平台 bug**: ``tuan_cli/core/sandbox_provider.py`` 顶层裸
``import resource`` 在本模块**没有任何使用点**, 却让 ``sandbox_provider`` /
``fused_sandbox`` 在 Windows 上直接 ``ModuleNotFoundError``;
``tuan_cli/ecs/strongbox.py`` 同样在顶层裸 import POSIX 模块。

只靠静态清单会漏掉「间接导入链」, 因此本门禁做两件事:

1. **动态**: 用 ``sys.meta_path`` finder 把 ``resource`` / ``fcntl`` /
   ``termios`` / ``pwd`` / ``grp`` 变成不可导入, 然后真的 ``__import__``
   一组关键模块 (含云端 Windows portable subset 的导入链), 任一 ImportError
   直接判红。这是「模拟 Windows」而非「声称支持 Windows」。
2. **静态**: 用 ast 扫描 ``tuan_cli/**/*.py`` 的**模块级** POSIX-only import,
   要求要么在 ``try`` 块内 (有 ImportError 守卫), 要么文件带
   ``# posix-only-entry`` 豁免标记 (独立 Linux 沙箱 entry 脚本, 从不在
   Windows 上被 import)。防止修好后又被顶层裸 import 退回去。

判据是运行时事实, 不是字符串匹配; 不修改任何被检查模块, 不联网, 无模型。

用法: python scripts/check_windows_import.py [--json]
"""
from __future__ import annotations

import argparse
import ast
import importlib.abc
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
POSIX_ONLY = frozenset({"resource", "fcntl", "termios", "pwd", "grp"})
ENTRY_EXEMPT = "# posix-only-entry"

# 关键导入链: 前半是本次修好的模块, 后半对齐云端 Windows portable subset。
PROBE_MODULES = (
    "tuan_cli.core.sandbox_provider",
    "tuan_cli.core.fused_sandbox",
    "tuan_cli.ecs.strongbox",
    "tuan_cli.sandbox.backends",
    "tuan_cli.sandbox.manager",
    "tuan_cli.cli.cmd_sandbox",
    "tuan_cli.config.security_schema",
    "tuan_cli.core.os_guard",
    "tuan_cli.tui.tui",
    "tuan_cli.core.kernel",
    "tuan_cli.ext.safety_engine",
    "tuan_cli.ext.security_gate",
    "tuan_cli.core.security_bus",
    "tuan_cli.core.workspace_trust",
    "tuan_cli.ext.rules_engine",
    "tuan_cli.core.telemetry",
    "tuan_cli.hooks.manager",
    "tuan_cli.config",
)


class _BlockPosix(importlib.abc.MetaPathFinder):
    """让 POSIX-only 模块在 import 时抛 ModuleNotFoundError (模拟 Windows)。"""

    def find_spec(self, fullname: str, path: Any = None,
                  target: Any = None) -> Any:
        if fullname in POSIX_ONLY:
            raise ModuleNotFoundError(
                f"No module named {fullname!r} (Windows simulation)", name=fullname)
        return None


def dynamic_probe() -> tuple[bool, list[dict[str, str]]]:
    sys.path.insert(0, str(ROOT))
    # 清掉可能已被其它工具预热进 sys.modules 的目标, 保证 import 真跑一次。
    for name in list(sys.modules):
        if name in POSIX_ONLY or name.startswith("tuan_cli"):
            del sys.modules[name]
    sys.meta_path.insert(0, _BlockPosix())
    results: list[dict[str, str]] = []
    try:
        for mod in PROBE_MODULES:
            try:
                __import__(mod)
                results.append({"module": mod, "ok": "true", "detail": ""})
            except Exception as exc:  # noqa: BLE001 - 判据就是捕获任何导入失败
                results.append({"module": mod, "ok": "false",
                                "detail": f"{type(exc).__name__}: {exc}"[:200]})
    finally:
        sys.meta_path.pop(0)
    return all(r["ok"] == "true" for r in results), results


def _module_level_posix_imports(tree: ast.Module) -> list[tuple[int, str]]:
    """返回模块级 (col_offset==0) POSIX-only import 的 (行号, 名字)。

    try 块内的 import 天然带缩进, 不会命中 —— 这正是「有守卫」的判据。
    """
    out: list[tuple[int, str]] = []
    for node in tree.body:  # 只看模块级语句, 不递归进 try/def/if
        if isinstance(node, ast.Import) and node.col_offset == 0:
            for a in node.names:
                if a.name.split(".")[0] in POSIX_ONLY:
                    out.append((node.lineno, a.name))
        elif isinstance(node, ast.ImportFrom) and node.col_offset == 0:
            root = (node.module or "").split(".")[0]
            if root in POSIX_ONLY:
                out.append((node.lineno, node.module or ""))
    return out


def static_scan() -> tuple[bool, list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    for path in sorted((ROOT / "tuan_cli").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        try:
            src = path.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
        except (OSError, SyntaxError, UnicodeError) as exc:
            findings.append({"file": rel, "ok": "false",
                             "detail": f"解析失败: {type(exc).__name__}: {exc}"})
            continue
        hits = _module_level_posix_imports(tree)
        if not hits:
            continue
        exempt = ENTRY_EXEMPT in src
        for line, name in hits:
            findings.append({
                "file": rel, "line": line, "name": name,
                "ok": "true" if exempt else "false",
                "detail": ("posix-only-entry 独立脚本豁免" if exempt else
                           "模块级裸 POSIX import: 需 try/except ImportError 守卫 "
                           f"或 {ENTRY_EXEMPT} 豁免标记"),
            })
    return all(f["ok"] == "true" for f in findings), findings


def main() -> int:
    ap = argparse.ArgumentParser(description="跨平台导入门禁 (模拟 Windows)")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args()
    dyn_ok, dyn = dynamic_probe()
    sta_ok, sta = static_scan()
    ok = dyn_ok and sta_ok
    if a.json:
        print(json.dumps({
            "ok": ok, "dynamic_ok": dyn_ok, "static_ok": sta_ok,
            "probed": len(dyn),
            "dynamic_failures": [r for r in dyn if r["ok"] != "true"],
            "static_failures": [f for f in sta if f["ok"] != "true"],
            "static_exempt": [f for f in sta if f["ok"] == "true"],
        }, ensure_ascii=False, indent=2))
    elif ok:
        print("WINDOWS_IMPORT_GATE_OK: %d 个关键模块模拟 Windows 导入全通过, "
              "模块级 POSIX import 全部有守卫" % len(dyn))
    else:
        print("WINDOWS_IMPORT_GATE_FAIL: dynamic_ok=%s static_ok=%s" % (dyn_ok, sta_ok))
        for r in dyn:
            if r["ok"] != "true":
                print("  [IMPORT]", r["module"], r["detail"])
        for f in sta:
            if f["ok"] != "true":
                print("  [STATIC]", f["file"], f.get("line"), f["detail"])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
