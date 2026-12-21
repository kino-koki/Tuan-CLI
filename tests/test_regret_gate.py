# -*- coding: utf-8 -*-
"""后悔药门禁不空转: 删接线 / 删边界文档都必须判红。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / "scripts" / "check_regret.py"


def _copy(tmp: Path) -> Path:
    dst = tmp / "repo"
    (dst / "scripts").mkdir(parents=True)
    (dst / "tuan_cli" / "core").mkdir(parents=True)
    (dst / "tuan_cli" / "cli").mkdir(parents=True)
    (dst / "docs").mkdir(parents=True)
    (dst / ".github" / "workflows").mkdir(parents=True)
    for rel in ("scripts/check_regret.py", "scripts/day1_verify.py",
                "tuan_cli/child_guard.py", "tuan_cli/core/regret.py",
                "tuan_cli/cli/cmd_rewind.py", "tuan_cli/cli/parser_commands.py",
                "docs/regret-pill.md", ".github/workflows/ci.yml"):
        shutil.copy2(ROOT / rel, dst / rel)
    return dst


def _run(dst: Path, *args: str):
    return subprocess.run([sys.executable, str(dst / "scripts/check_regret.py"), *args],
                          cwd=str(dst), capture_output=True, text=True, timeout=120)


def test_gate_is_green():
    r = subprocess.run([sys.executable, str(GATE), "--no-runtime"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout
    assert "OK" in r.stdout


def test_removing_hook_turns_gate_red(tmp_path):
    dst = _copy(tmp_path)
    p = dst / "tuan_cli/child_guard.py"
    p.write_text(p.read_text(encoding="utf-8").replace(
        "ctx = _regret_before(args, kw.get(\"cwd\"))", "ctx = None", 1), encoding="utf-8")
    r = _run(dst, "--no-runtime")
    assert r.returncode == 1
    assert "capture_in_hook" in r.stdout


def test_removing_boundary_turns_gate_red(tmp_path):
    dst = _copy(tmp_path)
    p = dst / "docs/regret-pill.md"
    p.write_text(p.read_text(encoding="utf-8").replace(
        "EXTERNALLY_IRREVERSIBLE", "IRREVERSIBLE", 1), encoding="utf-8")
    r = _run(dst, "--no-runtime")
    assert r.returncode == 1
    assert "EXTERNALLY_IRREVERSIBLE" in r.stdout


def test_runtime_proof_is_real(tmp_path):
    """门禁真跑证据必须是独立子进程实测, 不是硬编码 OK。"""
    r = subprocess.run([sys.executable, str(GATE), "--json"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    import json
    d = json.loads(r.stdout)
    assert d["ok"] is True
    ev = d["runtime"]
    assert ev["mutated"] and ev["restored"] and ev["undone"] == 1
    assert ev["backend"] == "fs_snapshot" and ev["why"] >= 1


def test_removing_async_exec_pill_turns_gate_red(tmp_path):
    dst = _copy(tmp_path)
    p = dst / "tuan_cli/child_guard.py"
    s = p.read_text(encoding="utf-8")
    # 只删 async exec 工厂里的 _regret_before 调用 (保留 Popen 钩子的)
    i = s.index("def _async_exec_wrapper")
    j = s.index("def _async_shell_wrapper")
    seg = s[i:j].replace("ctx = _regret_before(list(args), kwargs.get(\"cwd\"))", "ctx = None", 1)
    p.write_text(s[:i] + seg + s[j:], encoding="utf-8")
    r = _run(dst, "--no-runtime")
    assert r.returncode == 1
    assert "async_exec_pill" in r.stdout


def test_removing_poll_hook_turns_gate_red(tmp_path):
    dst = _copy(tmp_path)
    p = dst / "tuan_cli/child_guard.py"
    p.write_text(p.read_text(encoding="utf-8").replace(
        '_wrap("poll", only_when_exited=True)', 'pass  # poll removed', 1), encoding="utf-8")
    r = _run(dst, "--no-runtime")
    assert r.returncode == 1
    assert "poll_hook" in r.stdout


def test_removing_redirect_parse_turns_gate_red(tmp_path):
    dst = _copy(tmp_path)
    p = dst / "tuan_cli/child_guard.py"
    p.write_text(p.read_text(encoding="utf-8").replace(
        'explicit.append(m.group(1))', 'pass  # redirect removed', 1), encoding="utf-8")
    r = _run(dst, "--no-runtime")
    assert r.returncode == 1
    assert "redirect_paths" in r.stdout


def test_runtime_covers_all_three_new_faces():
    """门禁真跑证据必须同时覆盖重定向 / poll / asyncio 三个面。"""
    import json
    r = subprocess.run([sys.executable, str(GATE), "--json"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    ev = json.loads(r.stdout)["runtime"]
    assert ev["ok"] is True
    assert ev["redirect_undo"] and ev["poll_undo"] and ev["async_undo"]
    assert ev["poll_records"] >= 1 and ev["poll_rc"] is not None
