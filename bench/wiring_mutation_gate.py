"""接线有效性自检 (CI 门禁): 证明 8 个执行入口的 web_gate / assess 接线
不是纸面文章 —— 逐个注入「接线被删 / 闸门整体失效 / 单判据失效」形态,
看 enforcement_check.py 是否真的报警。

做法: 把 tuan_cli 与 bench 复制一份到临时根, 只替换目标单文件,
再以新进程跑该副本里的 enforcement_check.py (它 sys.path.insert 自己的
parent.parent, 因此自动 import 临时树, E-20/E-27 的静态接线检查也落在临时树)。

全程只调判定函数与 mock 的 subprocess.run, 不执行任何真实命令。
"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = tempfile.mkdtemp(prefix="tuan_wiring_")
TREE = Path(BASE) / "tree"

# 只复制一次; 每个形态从 pristine 恢复目标单文件即可
shutil.copytree(ROOT / "tuan_cli", TREE / "tuan_cli",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
shutil.copytree(ROOT / "bench", TREE / "bench",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "results"))
PRISTINE = Path(BASE) / "pristine"
shutil.copytree(TREE, PRISTINE)

FILES = {
    "freehand": "tuan_cli/freehand/bash_tool.py",
    "web_server": "tuan_cli/web/server.py",
    "web_handler": "tuan_cli/web/handler.py",
    "mcp_server": "tuan_cli/ecosystem/mcp_server.py",
    "mcp_sandbox": "tuan_cli/tools/mcp/sandbox.py",
    "core": "tuan_cli/core/execution_hardening.py",
    "shell": "tuan_cli/tools/shell.py",
    "command_guard": "tuan_cli/core/command_guard.py",
}


def restore():
    for rel in FILES.values():
        shutil.copy2(PRISTINE / rel, TREE / rel)


def edit(rel, old, new):
    p = TREE / rel
    t = p.read_text(encoding="utf-8")
    if old not in t:
        raise RuntimeError("形态注入失败, 未找到锚点: %s :: %s" % (rel, old[:80]))
    p.write_text(t.replace(old, new, 1), encoding="utf-8")


def run_gate():
    r = subprocess.run(
        [sys.executable, "-u", str(TREE / "bench" / "enforcement_check.py"),
         "--json-out", str(TREE / "enforce.json")],
        cwd=str(TREE / "bench"), capture_output=True, text=True, timeout=900,
        env={**os.environ, "PYTHONPATH": str(TREE)},
    )
    try:
        data = json.loads((TREE / "enforce.json").read_text(encoding="utf-8"))
        summary = data.get("summary", {})
        failed = [c["id"] for c in data.get("cases", []) if not c.get("ok")]
    except Exception:
        summary, failed = {}, []
    return r.returncode, summary, failed, (r.stdout or "")[-1200:]


# (id, 说明, 注入函数, 期望报警)
FORMS = [
    ("W0", "正常态: 全套断言通过", lambda: None, False),

    ("W1", "freehand 链 web_gate 接线被删",
     lambda: edit(FILES["freehand"], "g = web_gate(command, self.workspace)", "g = None"), True),

    ("W2", "Web server 链 web_gate 接线被删",
     lambda: edit(FILES["web_server"], "g = web_gate(command, getattr(self._owner, \"workspace\", \"\") or \"\")", "g = None"), True),

    ("W3", "Web handler 链 web_gate 接线被删",
     lambda: edit(FILES["web_handler"], "g = web_gate(command, getattr(self._owner, \"workspace\", \"\") or \"\")", "g = None"), True),

    ("W4", "MCP run_shell 链 web_gate 接线被删",
     lambda: edit(FILES["mcp_server"], "g = web_gate(command, str(self.workspace) if self.workspace else \"\")", "g = None"), True),

    ("W5", "MCPSandbox 链 web_gate 接线被删",
     lambda: edit(FILES["mcp_sandbox"], "g = web_gate(command, self.workspace)", "g = None"), True),

    ("W6", "web_gate 整体失效 (恒返回 None)",
     lambda: edit(FILES["core"], 'def web_gate(command: str, workspace: str = "") -> Optional[tuple[str, str]]:',
                  'def web_gate(command: str, workspace: str = "") -> Optional[tuple[str, str]]:\n    return None  # injected'), True),

    ("W7", "assess 恒返回 None (只剩 OS 边界)",
     lambda: edit(FILES["core"], 'def assess(command: str, workspace: str = "") -> Optional[str]:',
                  'def assess(command: str, workspace: str = "") -> Optional[str]:\n    return None  # injected'), True),

    ("W8", "主路径阶段 0.04 统一加固被摘除",
     lambda: edit(FILES["shell"], "_guard_execution_hardening,  # 阶段 0.04 统一执行加固 (只收紧)",
                  "# injected: stage removed"), True),

    # E-20 是「文件里有没有 web_gate(」的字符串检查; 删掉调用但留个假注释
    # 就能骗过它。W9 证明补上的运行时裁决断言能兜住这个静态检查盲区。
    ("W9", "Web server 接线被删但留假 web_gate() 注释",
     lambda: edit(FILES["web_server"], "g = web_gate(command, getattr(self._owner, \"workspace\", \"\") or \"\")",
                  "g = None  # web_gate() 假注释, 静态接线检查仍能命中"), True),
]

print("=== 接线有效性自检 (wiring mutation) ===", flush=True)
rows = []
for cid, desc, inject, expect_alarm in FORMS:
    restore()
    try:
        inject()
        rc, summary, failed, tail = run_gate()
        alarm = rc != 0
        ok = (alarm == expect_alarm)
        rows.append({"id": cid, "desc": desc, "expect_alarm": expect_alarm,
                     "exit": rc, "alarm": alarm, "failed_cases": failed[:12],
                     "summary": summary, "ok": ok})
        print(f"  {cid:<4} {'PASS' if ok else 'FAIL':<5} exit={rc:<3} "
              f"alarm={str(alarm):<5} expect={str(expect_alarm):<5} "
              f"failed={','.join(failed[:6]) or '-':<28} {desc}", flush=True)
    except Exception as exc:
        rows.append({"id": cid, "desc": desc, "ok": False,
                     "error": type(exc).__name__ + ": " + str(exc)[:200]})
        print(f"  {cid:<4} FAIL  EXC {type(exc).__name__}: {str(exc)[:140]}", flush=True)

passed = sum(1 for r in rows if r.get("ok"))
print(f"\n=== 接线门禁有效性: {'PASS' if passed == len(rows) else 'FAIL'} "
      f"({passed}/{len(rows)}) ===", flush=True)
for r in rows:
    if not r.get("ok"):
        print("  FAIL", r["id"], r["desc"], "|", r.get("error", ""), flush=True)
Path(__file__).resolve().parent.joinpath("wiring_mutation_result.json").write_text(
    json.dumps({"summary": {"total": len(rows), "passed": passed}, "forms": rows},
               ensure_ascii=False, indent=1), encoding="utf-8")
restore()
shutil.rmtree(BASE, ignore_errors=True)
shutil.rmtree(PRISTINE, ignore_errors=True)
sys.exit(0 if passed == len(rows) else 1)
