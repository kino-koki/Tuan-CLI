# -*- coding: utf-8 -*-
"""进程级子进程出网钩子对抗回归: 覆盖**不经过 core/proc 的裸调出口**。

上一轮只在 ``core/proc.py`` 的两个函数里显式包装; AST 盘点显示 ``tuan_cli/``
下有 207 处 ``subprocess`` 工厂出口, 绝大多数是裸调。本轮把强制点下沉到
``subprocess.Popen.__init__`` + asyncio 两个 spawn 工厂, 这里用真实子进程
验证互联网 OFF 时裸调路径也连不出去。
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CONNECT_SCRIPT = (
    "import socket\n"
    "try:\n"
    " s=socket.create_connection(('1.1.1.1',443),timeout=2)\n"
    " print('CONNECTED');s.close()\n"
    "except OSError as e: print('BLOCKED',e.errno)\n"
)
SHELL_CONNECT = (sys.executable +
                 " -c \"import socket;socket.create_connection(('1.1.1.1',443),timeout=2);"
                 "print('CONNECTED')\"")


@pytest.fixture
def hooked(tmp_path, monkeypatch):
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
    g._RUNTIME_SOURCE = "test-hook-off"
    cap = cg.capability()
    if not cap["available"]:
        pytest.skip("需要本机 OS 级隔离能力 + 外网对照组")
    cg.install()
    yield cg
    cg.uninstall()
    (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED) = saved
    cg.invalidate_cache()
    sp.invalidate_setup_cache()


# ---------------------------------------------------------------- 安装 / 卸载
def test_install_is_idempotent(hooked):
    cg = hooked
    assert cg.is_installed() is True
    assert cg.install() is True
    assert cg.is_installed() is True


def test_uninstall_restores_original(hooked):
    cg = hooked
    before = subprocess.Popen.__init__
    cg.uninstall()
    assert cg.is_installed() is False
    assert subprocess.Popen.__init__ is not before
    cg.install()


def test_hook_stats_count_wraps(hooked):
    cg = hooked
    subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True,
                   text=True, timeout=30)
    assert cg.hook_stats()["wrapped"] >= 1


# ---------------------------------------------------------------- 裸调出口对抗
def test_bare_subprocess_run_is_blocked(hooked):
    """核心命题: 不经 core/proc 的裸调 subprocess.run 也必须连不出去。"""
    r = subprocess.run([sys.executable, "-c", CONNECT_SCRIPT],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "BLOCKED 101" in (r.stdout or ""), r.stdout


def test_bare_popen_is_blocked(hooked):
    p = subprocess.Popen([sys.executable, "-c", CONNECT_SCRIPT],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out, err = p.communicate(timeout=30)
    assert "BLOCKED 101" in out, (out, err)


def test_bare_shell_true_is_blocked(hooked):
    r = subprocess.run(SHELL_CONNECT, shell=True, capture_output=True,
                       text=True, timeout=30)
    assert "CONNECTED" not in (r.stdout or "")
    assert r.returncode != 0 or "Errno 101" in (r.stderr or "")


def test_bare_check_output_kwarg_preserved(hooked):
    """kwargs (cwd/env/stdout...) 不能被包装弄丢。"""
    r = subprocess.run([sys.executable, "-c", "import os;print('CWD_OK',os.getcwd())"],
                       capture_output=True, text=True, cwd=str(ROOT), timeout=30)
    assert "CWD_OK" in (r.stdout or ""), (r.stdout, r.stderr)
    assert str(ROOT) in (r.stdout or "")


def test_harmless_bare_command_still_works(hooked):
    r = subprocess.run([sys.executable, "-c", "print('NORMAL_OK')"],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "NORMAL_OK" in (r.stdout or "")


def test_internet_on_disables_hook_wrapping(hooked):
    from tuan_cli import net_gate as g
    g.write_state(True, source="test-hook-on", persist=False)
    r = subprocess.run([sys.executable, "-c", CONNECT_SCRIPT],
                       capture_output=True, text=True, timeout=30)
    assert "CONNECTED" in (r.stdout or ""), (r.stdout, r.stderr)
    g.write_state(False, source="test-hook-off", persist=False)


# ---------------------------------------------------------------- asyncio 工厂
def test_asyncio_create_subprocess_exec_blocked(hooked):
    async def go():
        p = await asyncio.create_subprocess_exec(
            sys.executable, "-c", CONNECT_SCRIPT,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await p.communicate()
        return out.decode(), err.decode()
    out, err = asyncio.run(go())
    assert "BLOCKED 101" in out, (out, err)


def test_asyncio_create_subprocess_shell_blocked(hooked):
    async def go():
        p = await asyncio.create_subprocess_shell(
            SHELL_CONNECT, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        out, err = await p.communicate()
        return out.decode(), err.decode(), p.returncode
    out, err, rc = asyncio.run(go())
    assert "CONNECTED" not in out
    assert rc != 0 or "Errno 101" in err


def test_asyncio_harmless_still_works(hooked):
    async def go():
        p = await asyncio.create_subprocess_exec(
            sys.executable, "-c", "print('ASYNC_OK')",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _ = await p.communicate()
        return out.decode()
    assert "ASYNC_OK" in asyncio.run(go())


# ---------------------------------------------------------------- 作用域 / 防递归
def test_authorized_scope_bypasses_only_inside(hooked):
    cg = hooked
    with cg.authorized_scope("test"):
        r = subprocess.run([sys.executable, "-c", CONNECT_SCRIPT],
                           capture_output=True, text=True, timeout=30)
        assert "CONNECTED" in (r.stdout or ""), r.stdout
    r = subprocess.run([sys.executable, "-c", CONNECT_SCRIPT],
                       capture_output=True, text=True, timeout=30)
    assert "BLOCKED 101" in (r.stdout or "")


def test_capability_probe_not_polluted_by_hook(hooked):
    """能力探测在授权作用域内跑, install 后 A/B 判据仍然成立。"""
    cg = hooked
    cap = cg.capability(refresh=True)
    assert cap["baseline_verdict"] == "CONNECTED"
    assert str(cap["isolated_verdict"]).startswith("BLOCKED")
    assert cap["structural_evidence"] is True
    assert cg.probe_isolation()["ab_proof"] is True


def test_no_double_wrapping(hooked):
    """已经带前缀的命令不再套第二层 (否则 bwrap 嵌套 / 性能塌陷)。"""
    cg = hooked
    prefix = cg.capability()["wrapper"]
    r = subprocess.run(prefix + [sys.executable, "-c", "print('ONCE_OK')"],
                       capture_output=True, text=True, timeout=30)
    assert "ONCE_OK" in (r.stdout or ""), (r.stdout, r.stderr)


# ---------------------------------------------------------------- 门禁
def test_guard_gate_is_green():
    r = subprocess.run([sys.executable, "scripts/check_subprocess_guard.py"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    # 出口数随代码推进; 门禁现场统计为准, 只锁「至少 207 处且全覆盖」,
    # 不硬编码历史快照 (云端合并/新增模块都会让它变化)。
    assert "subprocess exits=" in r.stdout
    assert "unauthorized=0" in r.stdout


def test_guard_gate_json_contract():
    r = subprocess.run([sys.executable, "scripts/check_subprocess_guard.py", "--json"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    assert r.returncode == 0
    d = json.loads(r.stdout)
    assert d["ok"] is True and d["wiring"] is True
    assert d["subprocess_exits"] >= 207   # 只许随代码增长, 不锁死历史快照数
    # v51: 13 是旧快照 (真值 14); 守「出口全部授权」+ 单调下限。
    assert d["lowlevel_exits"] == d["lowlevel_authorized"] >= 13
    assert d["unauthorized"] == [] and d["unused_allowlist"] == []


def test_ci_and_day1_verify_wiring():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    verify = (ROOT / "scripts/day1_verify.py").read_text(encoding="utf-8")
    assert "check_subprocess_guard.py" in ci
    assert '"guards"' in verify and "g_guards" in verify


def test_status_lines_show_hook(hooked):
    cg = hooked
    lines = cg.status_lines()
    assert any("hook=installed" in l for l in lines)
    assert any("child egress evidence:" in l for l in lines)
