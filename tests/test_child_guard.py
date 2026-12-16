# -*- coding: utf-8 -*-
"""子进程 OS 级出网强制层对抗回归 (真实起子进程, 非 mock 自证)。

核心命题: ``Internet OFF`` 时, **不经过 Python socket 钩子的原生子进程**
也必须连不出去。用 A/B 对照 (不包装 CONNECTED / 包装 BLOCKED:101) 证明
隔离来自内核 netns, 而不是"环境本来就没网"。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# 与 child_guard._PROBE_SCRIPT 同形, 但作为独立子进程脚本用
CHILD_SCRIPT = (
    "import socket\n"
    "try:\n"
    " s=socket.create_connection(('1.1.1.1',443),timeout=2)\n"
    " print('CONNECTED');s.close()\n"
    "except OSError as e: print('BLOCKED',e.errno)\n"
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("TUAN_HOME", str(home))
    for k in ("TUAN_INTERNET", "TUAN_CHILD_GUARD_DISABLE",
              "TUAN_CHILD_GUARD_FORCE", "TUAN_SKIP_SECURITY_SETUP",
              "TUAN_DATA_DRIVE"):
        monkeypatch.delenv(k, raising=False)
    from tuan_cli import child_guard as cg, net_gate as g, storage_paths as sp
    cg.invalidate_cache()
    sp.invalidate_setup_cache()
    saved = (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED)
    g._RUNTIME_INITIALIZED = True
    g._RUNTIME_ENABLED = False
    g._RUNTIME_SOURCE = "test-off"
    yield home
    (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED) = saved
    cg.invalidate_cache()
    sp.invalidate_setup_cache()


@pytest.fixture
def linux_bwrap(env):
    from tuan_cli import child_guard as cg
    cap = cg.capability()
    if cap["platform"] != "linux" or not cap["available"]:
        pytest.skip("需要可用 bwrap --unshare-net 且有外网对照组")
    return cap


# ---------------------------------------------------------------- 能力探测
def test_capability_has_ab_evidence(linux_bwrap):
    cap = linux_bwrap
    assert cap["mechanism"] == "bwrap --unshare-net"
    assert cap["baseline_verdict"] == "CONNECTED"
    assert str(cap["isolated_verdict"]).startswith("BLOCKED")
    assert cap["structural_evidence"] is True
    assert cap["wrapper"][1] == "--unshare-net"
    assert cap["wrapper"][-1] == "--"


def test_capability_is_cached_and_invalidatable(linux_bwrap):
    from tuan_cli import child_guard as cg
    a = cg.capability()
    assert cg.capability() is a
    cg.invalidate_cache()
    assert cg.capability() is not a


def test_capability_macos_branch(monkeypatch, env, tmp_path):
    from tuan_cli import child_guard as cg, security_setup as ss
    cg.invalidate_cache()
    monkeypatch.setattr(cg.sys, "platform", "darwin")
    monkeypatch.setattr(cg.os, "name", "posix")
    monkeypatch.setattr(cg.shutil, "which", lambda n: "/usr/bin/sandbox-exec"
                        if n == "sandbox-exec" else None)
    profile = ss.setup_path().parent / "sandbox" / "tuan.sb"
    profile.parent.mkdir(parents=True, exist_ok=True)
    from tuan_cli import platform_guard as pg
    profile.write_text(pg.seatbelt_profile(["/d/tuan downloads"]), encoding="utf-8")
    cap = cg.capability()
    assert cap["platform"] == "macos" and cap["available"] is True
    assert "sandbox-exec" in cap["wrapper"][0]
    assert cap["structural_evidence"] is True
    cg.invalidate_cache()
    monkeypatch.undo()


def test_capability_windows_is_honest(monkeypatch, env):
    from tuan_cli import child_guard as cg
    cg.invalidate_cache()
    monkeypatch.setattr(cg.os, "name", "nt")
    cap = cg.capability()
    assert cap["platform"] == "windows"
    assert cap["available"] is False
    assert cap["pending_user_action"]
    assert "UAC" in cap["reason"] or "授权" in cap["reason"]
    cg.invalidate_cache()
    monkeypatch.undo()


# ---------------------------------------------------------------- 包装判定
def test_should_wrap_off_by_default(env, linux_bwrap):
    from tuan_cli import child_guard as cg
    assert cg.should_wrap() == (True, "bwrap --unshare-net")


def test_internet_on_disables_wrap(env, linux_bwrap, monkeypatch):
    from tuan_cli import child_guard as cg, net_gate as g
    g.write_state(True, source="test-on", persist=False)
    ok, reason = cg.should_wrap()
    assert ok is False and "已开启" in reason
    assert cg.wrap_argv([sys.executable, "-c", "print(1)"]) is None
    g.write_state(False, source="test-off", persist=False)


def test_explicit_disable_env(env, linux_bwrap, monkeypatch):
    from tuan_cli import child_guard as cg
    monkeypatch.setenv("TUAN_CHILD_GUARD_DISABLE", "1")
    assert cg.should_wrap()[0] is False
    assert cg.wrap_argv(["echo", "x"]) is None


def test_force_env_wraps_even_when_internet_on(env, linux_bwrap, monkeypatch):
    from tuan_cli import child_guard as cg, net_gate as g
    g.write_state(True, source="test-on", persist=False)
    monkeypatch.setenv("TUAN_CHILD_GUARD_FORCE", "1")
    assert cg.should_wrap()[0] is True
    g.write_state(False, source="test-off", persist=False)


def test_python_only_posture_disables_wrap(env, linux_bwrap):
    from tuan_cli import child_guard as cg, security_setup as ss
    ss.apply_setup(ss.default_profile(ss.PROFILE_LEGACY))
    # legacy 档同时把 Internet 打开了; 单独验证 os_enforcement=python_only 时,
    # 关回总闸再看这一档是否仍按"仅 Python 闸门"处理。
    from tuan_cli import net_gate as g
    g.write_state(False, source="test-posture", persist=False)
    ok, reason = cg.should_wrap()
    assert ok is False and "Python 闸门" in reason


def test_capability_unavailable_is_fail_closed_honest(env, monkeypatch):
    from tuan_cli import child_guard as cg
    cg.invalidate_cache()
    monkeypatch.setattr(cg, "capability",
                        lambda *a, **k: {"available": False, "mechanism": "none",
                                         "reason": "模拟不可用", "wrapper": [],
                                         "structural_evidence": False,
                                         "pending_user_action": [],
                                         "inconclusive": False})
    ok, reason = cg.should_wrap()
    assert ok is False and "不可用" in reason
    assert cg.wrap_argv(["echo"]) is None
    for line in cg.status_lines():
        assert "冒充" in line or "child egress guard:" in line
    cg.invalidate_cache()
    monkeypatch.undo()


# ---------------------------------------------------------------- argv 形态
def test_wrap_argv_shapes(env, linux_bwrap):
    from tuan_cli import child_guard as cg
    prefix = cg.capability()["wrapper"]
    assert cg.wrap_argv(["echo", "x"]) == prefix + ["echo", "x"]
    assert cg.wrap_argv("echo") == prefix + ["echo"]
    assert cg.wrap_argv("echo x", shell=True) == prefix + ["/bin/sh", "-c", "echo x"]
    assert cg.wrap_argv(["echo"], shell=True) is None   # 异常组合交原路径
    assert cg.wrap_argv([]) is None
    assert cg.wrap_argv(None) is None
    assert cg.wrap_argv(prefix + ["echo", "x"]) is None   # 防递归
    assert cg.wrap_argv(["bwrap", "--unshare-net"]) is None


def test_probe_isolation_ab_proof(env, linux_bwrap):
    from tuan_cli import child_guard as cg
    r = cg.probe_isolation()
    assert r["wrapped"] is True and r["blocked"] is True
    assert r["ab_proof"] is True
    assert r["baseline_verdict"] == "CONNECTED"
    assert str(r["evidence"]["verdict"]).startswith("BLOCKED")


def test_status_lines_show_real_evidence(env, linux_bwrap):
    from tuan_cli import child_guard as cg
    lines = cg.status_lines()
    assert any("enforced=true" in l for l in lines)
    assert any("CONNECTED -> BLOCKED" in l for l in lines)


# ---------------------------------------------------------------- 真实执行路径
def test_run_with_tree_kill_blocks_native_child(env, linux_bwrap):
    """核心对抗: 通用执行入口拉起的原生 Python 子进程必须连不出去。"""
    from tuan_cli.core.proc import run_with_tree_kill
    r = run_with_tree_kill([sys.executable, "-c", CHILD_SCRIPT], timeout=30)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "BLOCKED 101" in (r.stdout or ""), r.stdout


def test_run_with_tree_kill_shell_command_blocked(env, linux_bwrap):
    from tuan_cli.core.proc import run_with_tree_kill
    r = run_with_tree_kill(
        "python3 -c \"import socket;s=socket.create_connection(('1.1.1.1',443),timeout=2);print('CONNECTED')\"",
        shell=True, timeout=30)
    assert "CONNECTED" not in (r.stdout or "")
    assert r.returncode != 0 or "CONNECTED" not in (r.stdout or "")


def test_harmless_command_still_works(env, linux_bwrap):
    """隔离不能把正常命令弄坏 (否则用户会关掉整个强制层)。"""
    from tuan_cli.core.proc import run_with_tree_kill
    r = run_with_tree_kill([sys.executable, "-c", "print('NORMAL_OK')"], timeout=30)
    assert r.returncode == 0 and "NORMAL_OK" in (r.stdout or "")


def test_internet_on_restores_connectivity(env, linux_bwrap):
    from tuan_cli import net_gate as g
    from tuan_cli.core.proc import run_with_tree_kill
    g.write_state(True, source="test-on", persist=False)
    r = run_with_tree_kill([sys.executable, "-c", CHILD_SCRIPT], timeout=30)
    assert "CONNECTED" in (r.stdout or ""), (r.stdout, r.stderr)
    g.write_state(False, source="test-off", persist=False)


def test_popen_new_session_also_wrapped(env, linux_bwrap):
    from tuan_cli.core.proc import popen_new_session, wait_with_tree_kill
    p = popen_new_session([sys.executable, "-c", CHILD_SCRIPT],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True)
    assert wait_with_tree_kill(p, 30) is not None
    out = p.stdout.read() if p.stdout else ""
    assert "BLOCKED 101" in out, out


def test_apply_setup_invalidates_child_cache(env, linux_bwrap):
    from tuan_cli import child_guard as cg, security_setup as ss
    before = cg.capability()
    ss.apply_setup(ss.default_profile(ss.PROFILE_STRICT))
    after = cg.capability()
    assert after is not before


def test_runtime_posture_includes_child_lines(env, linux_bwrap):
    from tuan_cli.core.runtime_posture import setup_lines
    lines = setup_lines()
    assert any("child egress guard:" in l for l in lines)
    assert any("child egress evidence:" in l for l in lines)
