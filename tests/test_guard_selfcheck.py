# -*- coding: utf-8 -*-
"""门禁自证回归: 覆盖门禁自己也不能"空转"。

上一轮的 ``check_subprocess_guard.py`` 只做静态盘点 (数 207 处出口 + 查主入口
字符串), 存在两个自欺面:
  - ``install()`` 里三个 patch 被删掉一个, 接线字符串还在, 门禁照样绿;
  - "全覆盖"是数出来的, 没有任何运行时证据。
本轮加入 AST 钩子完整性校验 + 真实 A/B 对抗, 这里用**变异测试**锁住:
故意破坏一个 patch, 门禁必须变红; 恢复后必须变绿。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / "scripts" / "check_subprocess_guard.py"


def _load_gate(**overrides):
    spec = importlib.util.spec_from_file_location("guard_gate_under_test", GATE)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    for k, v in overrides.items():
        setattr(mod, k, v)
    return mod


@pytest.fixture(scope="module")
def gate():
    return _load_gate()


# ---------------------------------------------------------------- 钩子完整性
def test_hook_completeness_is_green(gate):
    h = gate._hook_completeness()
    assert h["ok"] is True
    assert h["child_patch_count"] == h["child_patch_total"] == 3
    assert h["gate_patch_count"] == h["gate_patch_total"] == 3
    assert h["missing_child_patches"] == h["missing_gate_patches"] == []


def test_deleted_child_patch_is_detected(gate, tmp_path):
    """变异: 删掉 asyncio.create_subprocess_shell 的赋值, 门禁必须红。"""
    src = gate.CHILD_GUARD.read_text(encoding="utf-8")
    mutant = src.replace(
        "asyncio.create_subprocess_shell = _async_shell_wrapper(_ORIG_ASYNC_SHELL)",
        "# MUTANT: patch 被删掉, 接线字符串仍在", 1)
    assert mutant != src
    p = tmp_path / "child_guard_mutant.py"
    p.write_text(mutant, encoding="utf-8")
    g = _load_gate(CHILD_GUARD=p)
    h = g._hook_completeness()
    assert h["ok"] is False
    assert "asyncio.create_subprocess_shell" in h["missing_child_patches"]
    # 完整门禁也必须判红 (不是只有这个辅助函数发现)
    r = g.check(runtime=False)
    assert r["ok"] is False
    assert r["hook_completeness"]["ok"] is False


def test_deleted_socket_patch_is_detected(gate, tmp_path):
    """变异: 删掉 socket.getaddrinfo 的赋值 (DNS 旁路), 门禁必须红。"""
    src = gate.NET_GATE.read_text(encoding="utf-8")
    mutant = src.replace("socket.getaddrinfo = _patched_getaddrinfo",
                         "# MUTANT: DNS 钩子被删", 1)
    assert mutant != src
    p = tmp_path / "net_gate_mutant.py"
    p.write_text(mutant, encoding="utf-8")
    h = _load_gate(NET_GATE=p)._hook_completeness()
    assert h["ok"] is False
    assert "socket.getaddrinfo" in h["missing_gate_patches"]


def test_docstring_mention_does_not_count_as_patch(gate, tmp_path):
    """注释/docstring 里写了字样不算接线 (AST 只读真实赋值)。"""
    p = tmp_path / "child_guard_doconly.py"
    p.write_text('''"""socket.getaddrinfo = _patched_getaddrinfo"""
def install():
    # socket.socket.connect = _patched_connect
    pass
''', encoding="utf-8")
    h = _load_gate(CHILD_GUARD=p)._hook_completeness()
    assert h["child_patch_count"] == 0
    assert h["ok"] is False


# ---------------------------------------------------------------- A/B 对抗
def test_runtime_ab_returns_real_evidence(gate):
    ab = gate._runtime_ab()
    assert ab.get("error") is None, ab
    assert ab.get("available") is True
    assert ab.get("baseline") == "CONNECTED"
    assert ab.get("blocked") is True
    assert ab.get("ab_proof") is True


def test_check_includes_hook_and_ab_fields(gate):
    r = gate.check()
    assert r["ok"] is True, r
    assert r["hook_completeness"]["ok"] is True
    assert r["ab_proof"] is True
    assert r["ab_inconclusive"] is False
    # 出口数随代码推进; 只锁"至少 207 处且全覆盖", 不锁死历史快照数
    # (与 tests/test_child_guard_hook.py 同口径)。
    assert r["subprocess_exits"] >= 207


def test_no_runtime_is_labeled_inconclusive(gate):
    r = gate.check(runtime=False)
    assert r["ok"] is True
    assert r["ab_proof"] is False
    assert r["ab_detail"].get("skipped") is True


def test_ab_failure_would_be_red(tmp_path):
    """变异: 让 A/B 探测返回"能力可用但无对照证据", 门禁必须红。"""
    g = _load_gate()
    g._runtime_ab = lambda: {"ab_proof": False, "available": True,
                             "inconclusive": False, "blocked": False}
    r = g.check()
    assert r["ok"] is False
    assert r["ab_proof"] is False


def test_ab_inconclusive_is_honest_degradation():
    """环境本身无外网时如实降级不判红 (与既有口径一致)。"""
    g = _load_gate()
    g._runtime_ab = lambda: {"ab_proof": False, "available": True,
                             "inconclusive": True, "baseline": "BLOCKED:101"}
    r = g.check()
    assert r["ok"] is True
    assert r["ab_inconclusive"] is True


# ---------------------------------------------------------------- CLI 面
def test_cli_json_contract():
    r = subprocess.run([sys.executable, str(GATE), "--json"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(r.stdout)
    assert d["ok"] is True and d["ab_proof"] is True
    assert d["hook_completeness"]["ok"] is True


def test_cli_output_shows_hook_and_ab():
    r = subprocess.run([sys.executable, str(GATE)],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    assert r.returncode == 0
    assert "hooks=child 3/3 gate 3/3" in r.stdout
    assert "ab=PROOF" in r.stdout


def test_no_runtime_flag_is_labeled():
    r = subprocess.run([sys.executable, str(GATE), "--no-runtime"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    assert r.returncode == 0
    assert "ab=INCONCLUSIVE" in r.stdout


def test_day1_verify_consumes_json():
    verify = (ROOT / "scripts/day1_verify.py").read_text(encoding="utf-8")
    assert "check_subprocess_guard.py\", \"--json\"" in verify
    assert "probe_isolation()" not in verify


def test_doc_covers_new_checks(gate):
    gate.check_subprocess_guard_doc = None
    text = gate.doc_text(gate.check(runtime=False))
    assert "钩子完整性" in text
    assert "运行时 A/B 对抗" in text
    assert "3/3" in text


def test_doctor_shows_socket_hook():
    r = subprocess.run([sys.executable, "-c",
                        "import sys;sys.argv=['tuan','doctor','--compact'];"
                        "from tuan_cli.cli import main;sys.exit(main())"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert "socket_hook=installed" in (r.stdout or ""), (r.stdout or "")[-500:]
