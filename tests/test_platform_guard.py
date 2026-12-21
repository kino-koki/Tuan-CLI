# -*- coding: utf-8 -*-
"""全平台 OS 级强制能力探测回归 (零编译, 纯 Python/ctypes + 文本 profile)。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("TUAN_DATA_DRIVE", raising=False)
    from tuan_cli import storage_paths as sp
    sp.invalidate_setup_cache()
    yield
    sp.invalidate_setup_cache()


def test_current_platform_is_one_of_three():
    from tuan_cli import platform_guard as pg
    assert pg.current_platform() in ("windows", "linux", "macos", "unknown")


def test_detect_structure_and_honesty():
    from tuan_cli import platform_guard as pg
    d = pg.detect()
    assert d["platform"] == pg.current_platform()
    assert isinstance(d["mechanisms"], list) and d["mechanisms"]
    assert set(d["available"]) <= {m["name"] for m in d["mechanisms"]}
    assert set(d["kernel_mechanisms"]) <= set(d["available"])
    assert d["enforced"] == (bool(d["kernel_mechanisms"]) and not d["is_admin"])
    # 不可用机制必须在姿态行里如实列出, 不冒充已生效
    lines = pg.posture_lines()
    assert any("os enforcement:" in l for l in lines)
    missing = [m["name"] for m in d["mechanisms"] if not m["available"]]
    if missing:
        assert any("os layers unavailable:" in l for l in lines)


def test_linux_detection_on_this_host():
    from tuan_cli import platform_guard as pg
    if pg.current_platform() != "linux":
        pytest.skip("非 Linux 主机")
    d = pg.detect()
    names = {m["name"]: m for m in d["mechanisms"]}
    assert set(names) >= {"bwrap", "seccomp", "landlock", "user_namespaces"}
    # 本机内核未编译 Landlock (ABI=0) 是已知事实, 必须如实标注
    if names["landlock"]["abi"] == 0:
        assert names["landlock"]["available"] is False
        assert any("Landlock 不可用" in n or "不猜测" in n
                   for n in d["notes"] + [names["landlock"]["note"]])
    assert "landlock_create_ruleset" not in str(d) or "ABI" in str(d)


def test_landlock_abi_arch_mismatch_is_not_guessed(monkeypatch):
    from tuan_cli import platform_guard as pg
    monkeypatch.setattr(pg.platform, "machine", lambda: "aarch64")
    abi, note = pg._linux_landlock_abi()
    assert abi == 0
    assert "不猜测" in note or "无已验证" in note


def test_seatbelt_profile_is_strict_by_default():
    from tuan_cli import platform_guard as pg
    p = pg.seatbelt_profile(["/d/tuan downloads", "/d/tuan workspace"])
    assert "(version 1)" in p and "(deny default)" in p
    assert "(deny network*)" in p
    assert '(subpath "/d/tuan downloads")' in p
    assert "(allow network*" not in p.replace("(allow network* (local", "").replace(
        "(allow network* (remote", "")
    p2 = pg.seatbelt_profile(["/x"], allow_network=True)
    assert "(allow network*)" in p2 and "(deny network*)" not in p2


def test_windows_acl_script_is_generated_not_executed():
    from tuan_cli import platform_guard as pg
    s = pg.windows_acl_script(r"D:\tuan downloads", r"D:\tuan workspace")
    assert "icacls" in s and "New-Item" in s
    assert "tuan downloads" in s and "tuan workspace" in s
    assert "管理员" in s
    # 只生成脚本文本, 不做任何权限变更
    assert "subprocess" not in s and "Start-Process" not in s


def test_windows_api_probe_is_safe(monkeypatch):
    from tuan_cli import platform_guard as pg
    monkeypatch.setattr(pg, "current_platform", lambda: "windows")
    # 在 Linux 上 ctypes.WinDLL 会抛, 必须优雅返回而不是掀翻启动
    out = pg._windows_api()
    assert any(m["name"] == "icacls/ACL" for m in out)


def test_detect_windows_branch(monkeypatch):
    from tuan_cli import platform_guard as pg
    monkeypatch.setattr(pg, "current_platform", lambda: "windows")
    d = pg.detect()
    assert d["platform"] == "windows"
    assert isinstance(d["mechanisms"], list)
    assert all("note" in m for m in d["mechanisms"])


def test_detect_macos_branch(monkeypatch):
    from tuan_cli import platform_guard as pg
    monkeypatch.setattr(pg, "current_platform", lambda: "macos")
    d = pg.detect()
    assert d["platform"] == "macos"
    assert any(m["name"] == "sandbox-exec" for m in d["mechanisms"])


def test_ensure_generated_config_is_idempotent(tmp_path):
    from tuan_cli import platform_guard as pg
    a = pg.ensure_generated_config(tmp_path / "home")
    b = pg.ensure_generated_config(tmp_path / "home")
    assert a["dir"] == b["dir"]
    assert a["written"] == b["written"]
    for f in a["written"]:
        assert Path(f).is_file()
    if pg.current_platform() == "windows":
        assert a["pending_user_action"]


def test_capability_summary_is_readable():
    from tuan_cli import platform_guard as pg
    s = pg.capability_summary()
    assert "可用" in s and pg.current_platform() in s


def test_setup_lines_in_runtime_posture():
    from tuan_cli.core.runtime_posture import setup_lines
    lines = setup_lines()
    assert any("security setup:" in l for l in lines)
    assert any("os enforcement:" in l for l in lines)
