# -*- coding: utf-8 -*-
"""数据盘专用目录 / 下载清理 / 系统盘隐私边界回归。

沙盒是 Linux, 用 ``TUAN_DATA_DRIVE`` 指向临时目录**模拟**可写数据盘;
``storage_paths.system_drive`` 被 patch 成 ":" 时可模拟"目标落在系统盘",
从而在不依赖真 Windows 的情况下验证隐私边界判定逻辑。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def drive(tmp_path, monkeypatch):
    d = tmp_path / "fake_d_drive"
    d.mkdir()
    monkeypatch.setenv("TUAN_DATA_DRIVE", str(d))
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("TUAN_RESPECT_CWD", raising=False)
    monkeypatch.delenv("TUAN_ALLOW_SYSTEM_DRIVE", raising=False)
    monkeypatch.delenv("TUAN_AUTO_CLEAN", raising=False)
    from tuan_cli import paths as p
    p.reset_workspace_cache()
    yield d
    p.reset_workspace_cache()


# ---------------------------------------------------------------- 路径
def test_dir_names_and_detection(drive):
    from tuan_cli import storage_paths as sp
    assert sp.using_data_drive() is True
    assert sp.data_drive() == drive
    assert sp.downloads_dir() == drive / "tuan downloads"
    assert sp.workspace_dir() == drive / "tuan workspace"
    assert sp.temp_downloads_dir() == sp.downloads_dir() / ".tmp"


def test_no_drive_falls_back_honestly(tmp_path, monkeypatch):
    from tuan_cli import storage_paths as sp
    monkeypatch.delenv("TUAN_DATA_DRIVE", raising=False)
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "home"))
    # Linux 沙盒无 Windows D 盘
    assert sp.data_drive() is None
    assert sp.using_data_drive() is False
    assert sp.downloads_dir() == tmp_path / "home" / "downloads"
    assert sp.workspace_dir() == tmp_path / "home" / "workspace"
    assert sp.guard_system_drive("/etc/passwd")[0] is True
    assert "不适用" in sp.guard_system_drive("/etc/passwd")[1]


def test_ensure_storage_roots_creates_both(drive):
    from tuan_cli import storage_paths as sp
    st = sp.ensure_storage_roots()
    assert (drive / "tuan downloads").is_dir()
    assert (drive / "tuan workspace").is_dir()
    assert sp.temp_downloads_dir().is_dir()
    assert st["using_data_drive"] is True
    assert not st["errors"]
    assert len(st["created"]) == 2
    # 幂等
    st2 = sp.ensure_storage_roots()
    assert st2["created"] == [] and not st2["errors"]


def test_safe_download_name():
    from tuan_cli import storage_paths as sp
    assert sp.safe_download_name("a.txt") == "a.txt"
    assert sp.safe_download_name("../../etc/passwd") == "passwd"
    assert sp.safe_download_name("C:\\Users\\me\\x.zip") == "x.zip"
    assert sp.safe_download_name("..") is None
    assert sp.safe_download_name("") is None
    assert sp.safe_download_name("a\x00b") is None


def test_download_target_dedupes(drive):
    from tuan_cli import storage_paths as sp
    a = sp.download_target("x.bin")
    assert a == sp.downloads_dir() / "x.bin"
    a.write_bytes(b"a")
    b = sp.download_target("x.bin")
    assert b.name == "x (1).bin"
    assert sp.download_target("../oops") == sp.downloads_dir() / "oops"


# ---------------------------------------------------------------- 清理
def test_clean_respects_age_and_dry_run(drive, tmp_path):
    from tuan_cli import storage_paths as sp
    sp.ensure_storage_roots()
    root = sp.downloads_dir()
    old = root / "old.bin"
    new = root / "new.bin"
    old.write_bytes(b"o" * 100)
    new.write_bytes(b"n" * 100)
    os.utime(old, (time.time() - 10 * 86400, time.time() - 10 * 86400))
    # dry-run 不动文件
    r = sp.clean_downloads(older_than_days=7, dry_run=True)
    assert r["deleted"] == 1 and old.exists() and new.exists()
    r = sp.clean_downloads(older_than_days=7)
    assert r["deleted"] == 1 and r["freed_bytes"] == 100
    assert not old.exists() and new.exists()
    assert r["kept_bytes"] == 100


def test_clean_all_and_scope(drive):
    from tuan_cli import storage_paths as sp
    sp.ensure_storage_roots()
    root = sp.downloads_dir()
    (root / "a").write_bytes(b"1")
    (root / "b").write_bytes(b"2")
    outside = drive / "must_not_touch"
    outside.write_bytes(b"3")
    r = sp.clean_downloads(older_than_days=None, max_total_mb=None)
    assert r["deleted"] == 2
    assert outside.read_bytes() == b"3"
    assert sp.download_stats()["files"] == 0


def test_clean_skips_symlinks(drive):
    from tuan_cli import storage_paths as sp
    sp.ensure_storage_roots()
    root = sp.downloads_dir()
    victim = drive / "victim"
    victim.write_bytes(b"v")
    link = root / "link"
    try:
        link.symlink_to(victim)
    except (OSError, NotImplementedError):
        pytest.skip("该环境不支持符号链接")
    r = sp.clean_downloads(older_than_days=None)
    assert victim.read_bytes() == b"v"
    assert link.is_symlink()


def test_clean_max_mb_evicts_oldest(drive):
    from tuan_cli import storage_paths as sp
    sp.ensure_storage_roots()
    root = sp.downloads_dir()
    for i in range(4):
        p = root / f"f{i}.bin"
        p.write_bytes(b"x" * 1024)
        os.utime(p, (time.time() - (10 - i) * 86400,) * 2)
    r = sp.clean_downloads(max_total_mb=0.002)  # ~2KB, 需删 ~2 个
    assert r["deleted"] >= 1
    assert sp.download_stats()["bytes"] <= 0.002 * 1024 * 1024 + 1


def test_auto_clean_config_and_throttle(drive):
    from tuan_cli import storage_paths as sp
    assert sp.auto_clean_config()["auto_clean"] is False
    assert sp.maybe_auto_clean()["skipped"] == "auto_clean disabled"
    sp.write_auto_clean_config(enabled=True, retention_days=3, max_mb=64)
    cfg = sp.auto_clean_config()
    assert cfg["auto_clean"] is True and cfg["retention_days"] == 3
    r = sp.maybe_auto_clean()
    assert "skipped" not in r
    assert sp.auto_clean_config()["last_auto_clean"] > 0
    assert sp.maybe_auto_clean()["skipped"] == "throttled (24h)"
    assert "skipped" not in sp.maybe_auto_clean(force=True)


def test_auto_clean_env_off(drive, monkeypatch):
    from tuan_cli import storage_paths as sp
    sp.write_auto_clean_config(enabled=True)
    monkeypatch.setenv("TUAN_AUTO_CLEAN", "0")
    assert "skipped" in sp.maybe_auto_clean(force=True)


def test_corrupt_config_fails_closed(drive):
    from tuan_cli import storage_paths as sp
    p = sp._state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{broken", encoding="utf-8")
    assert sp.auto_clean_config()["auto_clean"] is False


# ---------------------------------------------------------------- 隐私边界
def test_guard_blocks_system_drive_with_whitelist(drive, monkeypatch):
    from tuan_cli import storage_paths as sp
    monkeypatch.setattr(sp, "system_drive", lambda: ":")
    (sp.downloads_dir() / "x").write_bytes(b"1") if sp.downloads_dir().is_dir() else None
    ok, why = sp.guard_system_drive("/etc/passwd", write=False)
    assert ok is False and "系统盘隐私边界" in why
    ok2, why2 = sp.guard_system_drive(sp._fallback_root() / "config.yaml", write=True)
    assert ok2 is True and "状态目录" in why2
    monkeypatch.setenv("TUAN_ALLOW_SYSTEM_DRIVE", "1")
    assert sp.guard_system_drive("/etc/passwd", write=True)[0] is True


def test_write_boundary_applies_guard(drive, monkeypatch):
    from tuan_cli import storage_paths as sp
    from tuan_cli.core import write_boundary as wb

    monkeypatch.setattr(sp, "system_drive", lambda: ":")
    ctx = type("C", (), {"config": lambda self, k, d: False,
                         "workspace": str(sp.workspace_dir())})()
    err = wb.recheck_write(ctx, Path("/etc/passwd"), op="write")
    assert err and "系统盘隐私边界" in err


# ---------------------------------------------------------------- paths 集成
def test_default_workspace_is_data_drive(drive, monkeypatch):
    from tuan_cli import paths as p
    monkeypatch.delenv("TUAN_WORKSPACE", raising=False)
    p.reset_workspace_cache()
    ws = p.default_workspace()
    assert ws == str((drive / "tuan workspace").resolve())
    assert (drive / "tuan workspace").is_dir()
    assert p.workspace_source()[1].startswith("data-drive")


def test_respect_cwd_optout(drive, monkeypatch):
    from tuan_cli import paths as p
    monkeypatch.setenv("TUAN_RESPECT_CWD", "1")
    p.reset_workspace_cache()
    assert p.default_workspace() == os.path.abspath(os.getcwd())
    assert p.maybe_enter_default_workspace([]) is None


def test_explicit_workspace_wins(drive, tmp_path, monkeypatch):
    from tuan_cli import paths as p
    monkeypatch.setenv("TUAN_WORKSPACE", str(tmp_path / "explicit"))
    p.reset_workspace_cache()
    assert p.default_workspace() == str((tmp_path / "explicit").resolve())


def test_maybe_enter_enters_data_drive_workspace(drive):
    from tuan_cli import paths as p
    p.reset_workspace_cache()
    old = os.getcwd()
    try:
        target = p.maybe_enter_default_workspace([])
        assert target == str((drive / "tuan workspace").resolve())
        assert os.path.samefile(os.getcwd(), target)
    finally:
        os.chdir(old)
        p.reset_workspace_cache()


# ---------------------------------------------------------------- 下载落点接线
def test_coze_infra_uses_dedicated_dir(drive):
    from tuan_cli import storage_paths as sp
    from tuan_cli.tools import coze_infra as ci
    assert ci.DOWNLOADS_DIR == sp.downloads_dir()
    ok, errors, norm = ci.validate_download_request(
        {"taskId": "t1", "url": "https://example.com/a", "fileName": "a.bin"})
    assert ok, errors
    assert norm["savePath"].startswith(str(sp.downloads_dir()))
    assert Path(norm["savePath"]).parent == sp.downloads_dir()


def test_coze_infra_rejects_system_drive_savepath(drive, monkeypatch):
    from tuan_cli import storage_paths as sp
    from tuan_cli.tools import coze_infra as ci
    monkeypatch.setattr(sp, "system_drive", lambda: ":")
    ok, errors, _ = ci.validate_download_request(
        {"taskId": "t1", "url": "https://example.com/a", "fileName": "a.bin",
         "savePath": "/etc/passwd"})
    assert ok is False
    assert any("系统盘隐私边界" in e for e in errors)


# ---------------------------------------------------------------- CLI
def test_storage_cli_subcommands_registered():
    from tuan_cli.cli.parser import build_parser
    p = build_parser()
    a = p.parse_args(["storage", "clean", "--dry-run"])
    assert a.func == "cmd_storage" and a.storage_cmd == "clean"
    b = p.parse_args(["storage", "auto-clean", "on", "--retention-days", "3"])
    assert b.storage_cmd == "auto-clean" and b.retention_days == 3
    c = p.parse_args(["storage", "downloads"])
    assert c.storage_cmd == "downloads"


def test_storage_cli_roundtrip(drive):
    from tuan_cli import storage_paths as sp
    sp.ensure_storage_roots()
    (sp.downloads_dir() / "cli.bin").write_bytes(b"z" * 10)
    env = {**os.environ, "TUAN_DATA_DRIVE": str(drive),
           "TUAN_HOME": str(drive.parent / "home")}

    def run(*args):
        return subprocess.run([sys.executable, "-m", "tuan_cli", *args],
                              cwd=str(ROOT), capture_output=True, text=True,
                              timeout=180, env=env)

    r = run("storage", "downloads", "--json")
    assert r.returncode == 0, r.stderr[-500:]
    assert json.loads(r.stdout)["downloads"]["files"] == 1
    r = run("storage", "clean", "--dry-run", "--json")
    assert r.returncode == 0 and json.loads(r.stdout)["dry_run"] is True
    r = run("storage", "clean", "--all", "--json")
    assert r.returncode == 0 and json.loads(r.stdout)["deleted"] == 1
    assert sp.download_stats()["files"] == 0
    r = run("storage", "auto-clean", "on", "--json")
    assert r.returncode == 0 and json.loads(r.stdout)["config"]["auto_clean"] is True
    r = run("storage", "auto-clean", "now", "--json")
    assert r.returncode == 0 and "skipped" not in json.loads(r.stdout)
