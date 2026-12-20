#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后悔药门禁: 接线完整性 + 真跑 A/B 还原证据 + 诚实边界文档。

与 check_subprocess_guard.py 分工: 后者管「子进程出网强制层」覆盖,
本脚本管「命令级文件前像还原」是否真的挂在任何 tuan 子进程出口、
是否真的救得回已跑完的 shell 副作用、以及边界有没有被吹成万能。

用法:
    python scripts/check_regret.py            # 只读门禁 (默认)
    python scripts/check_regret.py --json     # 机器可读
    python scripts/check_regret.py --doc      # 生成 docs/regret-pill.md 的状态节
"""
from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from _ci_pending import effective_ci_text as _effective_ci_source  # noqa: E402


def _effective_ci() -> str:
    """CI 权威版: final 已上线则用 ci.yml; 未上线则用 fixes/ 版 (补丁须可应用)。"""
    t, src = _effective_ci_source()
    return t if "stale" not in src else ""


CHILD_GUARD = ROOT / "tuan_cli" / "child_guard.py"
ENGINE = ROOT / "tuan_cli" / "core" / "regret.py"
CLI = ROOT / "tuan_cli" / "cli" / "cmd_rewind.py"
PARSER = ROOT / "tuan_cli" / "cli" / "parser_commands.py"
DOC = ROOT / "docs" / "regret-pill.md"
CI = ROOT / ".github" / "workflows" / "ci.yml"
DAY1 = ROOT / "scripts" / "day1_verify.py"

# 真跑对抗: 独立进程, 不 import 项目包到门禁进程
_RUNTIME_PROBE = r'''
import json, sys, tempfile, pathlib, subprocess, asyncio, os
sys.path.insert(0, %(root)r)
try:
    from tuan_cli import child_guard as cg, storage_paths as sp
    from tuan_cli.core.regret import RegretPill
    d = pathlib.Path(tempfile.mkdtemp(prefix="regret-gate-")) / "ws"
    d.mkdir()
    sp.workspace_dir = lambda: d
    os.environ["TUAN_CHILD_GUARD_DISABLE"] = "1"   # 后悔药独立于出网包装
    f = d / "proof.txt"
    f.write_text("BEFORE", encoding="utf-8")
    script = ("import sys,pathlib;"
              "pathlib.Path(sys.argv[1]).write_text('AFTER',encoding='utf-8')")
    installed = cg.is_installed()
    if not installed: cg.install()
    try:
        subprocess.run([sys.executable, "-c", script, str(f)],
                       cwd=str(d), check=True, timeout=60)
        mutated = f.read_text(encoding="utf-8")
        pill = RegretPill(d)
        st = pill.status()
        r = pill.undo()
        restored = f.read_text(encoding="utf-8")
        # 覆盖面 1: 重定向新建文件 -> 还原成不存在
        subprocess.run("echo redir > redir.txt", shell=True, cwd=str(d), timeout=60)
        rp = RegretPill(d); rp.undo(); redir_undo = not (d / "redir.txt").exists()
        # 覆盖面 2: 只调 poll() 的后台/轮询路径也落账
        g = d / "pollproof.txt"; g.write_text("BEFORE", encoding="utf-8")
        p = subprocess.Popen([sys.executable, "-c", script, str(g)], cwd=str(d))
        rc = None
        for _ in range(200):
            rc = p.poll()
            if rc is not None: break
            import time; time.sleep(0.01)
        pp = RegretPill(d); poll_records = pp.status()["records"]
        pp.undo(); poll_undo = g.read_text(encoding="utf-8") == "BEFORE"
        # 覆盖面 3: asyncio exec + shell 两个工厂
        async def _a():
            a = d / "async.txt"; a.write_text("BEFORE", encoding="utf-8")
            q = await asyncio.create_subprocess_exec(
                sys.executable, "-c", script, str(a), cwd=str(d))
            await q.wait()
            s = await asyncio.create_subprocess_shell(
                "echo sh > asyncshell.txt", cwd=str(d))
            await s.wait()
        asyncio.run(_a())
        ap = RegretPill(d); ap.undo(2)
        async_undo = ((d / "async.txt").read_text(encoding="utf-8") == "BEFORE"
                      and not (d / "asyncshell.txt").exists())
        print(json.dumps({"mutated": mutated == "AFTER",
                          "records": st["records"],
                          "undone": r["undone"],
                          "restored": restored == "BEFORE",
                          "backend": st["backend"],
                          "why": len(pill.why("proof.txt")),
                          "redirect_undo": redir_undo,
                          "poll_records": poll_records,
                          "poll_rc": rc,
                          "poll_undo": poll_undo,
                          "async_undo": async_undo}))
    finally:
        if not installed: cg.uninstall()
        os.environ.pop("TUAN_CHILD_GUARD_DISABLE", None)
except Exception as e:
    print(json.dumps({"error": type(e).__name__, "msg": str(e)[:200]}))
''' % {"root": str(ROOT)}


def _calls_in(fn_name: str, path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return set()
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == fn_name:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    f = sub.func
                    out.add(f.id if isinstance(f, ast.Name)
                            else f.attr if isinstance(f, ast.Attribute) else "")
    return out


def wiring() -> dict:
    calls = _calls_in("_patched_popen_init", CHILD_GUARD)
    ae = _calls_in("_async_exec_wrapper", CHILD_GUARD)   # 外层函数体, 内层另查文本
    ash = _calls_in("_async_shell_wrapper", CHILD_GUARD)
    text = CHILD_GUARD.read_text(encoding="utf-8") if CHILD_GUARD.exists() else ""
    # 内层 _wrapped 定义在两个工厂函数体里, 用函数体文本核对 (AST 只取外层)
    a_exec = ast.parse(text)
    inner_exec = inner_shell = inner_after = False
    for n in ast.walk(a_exec):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "_wrapped":
            seg = ast.unparse(n)
            if "_regret_before" in seg and "_regret_await" in seg:
                # 按源码位置归属到外层工厂
                if n.lineno < next((x.lineno for x in ast.walk(a_exec)
                                    if isinstance(x, ast.FunctionDef)
                                    and x.name == "_async_shell_wrapper"), 10**9):
                    inner_exec = True
                else:
                    inner_shell = True
        if isinstance(n, ast.FunctionDef) and n.name == "_regret_after":
            inner_after = '"poll"' in ast.unparse(n) or "'poll'" in ast.unparse(n)
    paths_src = ""
    for n in ast.walk(a_exec):
        if isinstance(n, ast.FunctionDef) and n.name == "_regret_paths":
            paths_src = ast.unparse(n)
    items = {
        "engine_exists": ENGINE.is_file(),
        "capture_in_hook": "_regret_before" in calls,
        "commit_in_hook": "_regret_after" in calls,
        "async_exec_pill": inner_exec,
        "async_shell_pill": inner_shell,
        "poll_hook": inner_after,
        "redirect_paths": ("explicit.append" in paths_src
                           and "re.finditer" in paths_src
                           and "m.group(1)" in paths_src
                           and "must_exist=False" in paths_src),
        "cli_pill_status": "pill_status" in (CLI.read_text(encoding="utf-8") if CLI.exists() else ""),
        "parser_options": "pill-undo" in (PARSER.read_text(encoding="utf-8") if PARSER.exists() else ""),
        "ci_gate": "check_regret.py" in _effective_ci(),
        "day1_group": "regret" in (DAY1.read_text(encoding="utf-8") if DAY1.exists() else ""),
    }
    return {"ok": all(items.values()), "items": items}


def runtime() -> dict:
    try:
        p = subprocess.run([sys.executable, "-c", _RUNTIME_PROBE],
                           capture_output=True, text=True, timeout=120)
        out = (p.stdout or "").strip().splitlines()
        d = json.loads(out[-1]) if out else {"error": "no output"}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
        d = {"error": type(exc).__name__}
    d["ok"] = bool(d.get("mutated") and d.get("records", 0) >= 1
                   and d.get("undone") == 1 and d.get("restored")
                   and d.get("why", 0) >= 1 and d.get("backend") == "fs_snapshot"
                   and d.get("redirect_undo") and d.get("poll_records", 0) >= 1
                   and d.get("poll_rc") is not None and d.get("poll_undo")
                   and d.get("async_undo"))
    return d


def boundaries() -> dict:
    t = DOC.read_text(encoding="utf-8") if DOC.exists() else ""
    need = ("EXTERNALLY_IRREVERSIBLE", "补偿", "漂移检测", "保留窗口", "符号链接",
            "文件系统一致", "不执行子进程")
    missing = [k for k in need if k not in t]
    return {"ok": not missing, "missing": missing}


def check(*, with_runtime: bool = True) -> dict:
    w, b = wiring(), boundaries()
    r = runtime() if with_runtime else {"ok": True, "skipped": True}
    return {"ok": w["ok"] and b["ok"] and r["ok"],
            "wiring": w, "runtime": r, "boundaries": b}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--doc", action="store_true")
    ap.add_argument("--no-runtime", action="store_true")
    a = ap.parse_args()
    v = check(with_runtime=not a.no_runtime)
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=2))
    elif a.doc:
        print("# 后悔药门禁状态\n")
        print("> 由 `python scripts/check_regret.py --doc` 生成, 请勿手改。\n")
        print("| 项 | 值 |", "\n|---|---|")
        for k, x in v["wiring"]["items"].items():
            print(f"| {k} | {x} |")
        for k in ("mutated", "records", "undone", "restored", "why", "backend"):
            print(f"| runtime.{k} | {v['runtime'].get(k)} |")
        print(f"\n结论: {'OK' if v['ok'] else 'FAIL'}")
    else:
        print("后悔药门禁: wiring=%s runtime=%s boundaries=%s" %
              (v["wiring"]["ok"], v["runtime"]["ok"], v["boundaries"]["ok"]))
        for k, x in v["wiring"]["items"].items():
            if not x:
                print("  接线缺失:", k)
        if not v["runtime"]["ok"]:
            print("  真跑证据:", v["runtime"])
        if not v["boundaries"]["ok"]:
            print("  边界文档缺:", ", ".join(v["boundaries"]["missing"]))
        if v["ok"]:
            print("OK: 后悔药接线完整 / 真跑还原成立 / 边界如实")
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
