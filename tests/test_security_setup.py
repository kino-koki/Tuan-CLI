# -*- coding: utf-8 -*-
"""首次启动 / 升级安全姿态向导回归 (全平台配置真源 + 各子系统接线)。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("TUAN_HOME", str(h))
    monkeypatch.delenv("TUAN_DATA_DRIVE", raising=False)
    monkeypatch.delenv("TUAN_SKIP_SECURITY_SETUP", raising=False)
    monkeypatch.delenv("TUAN_ALLOW_SYSTEM_DRIVE", raising=False)
    from tuan_cli import net_gate as g
    from tuan_cli import storage_paths as sp
    saved = (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED)
    g._RUNTIME_INITIALIZED = False
    sp.invalidate_setup_cache()
    yield h
    (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED) = saved
    sp.invalidate_setup_cache()


@pytest.fixture
def fake_drive(tmp_path, monkeypatch):
    d = tmp_path / "d_drive"
    d.mkdir()
    monkeypatch.setenv("TUAN_DATA_DRIVE", str(d))
    return d


# ---------------------------------------------------------------- 阶段检测
def test_fresh_phase(home):
    from tuan_cli import security_setup as ss
    assert ss.detect_phase() == "fresh"
    assert ss.read_setup() is None
    assert ss.posture()["configured"] is False


def test_upgrade_phase_from_onboarding_marker(home):
    from tuan_cli import security_setup as ss
    (home / ss.ONBOARDING_MARKER).write_text("done\n", encoding="utf-8")
    assert ss.detect_phase() == "upgrade"


def test_upgrade_phase_from_legacy_state(home):
    from tuan_cli import security_setup as ss
    (home / "config.yaml").write_text("model: x\n", encoding="utf-8")
    (home / "sessions").mkdir()
    assert ss.detect_phase() == "upgrade"


def test_disabled_phase(home, monkeypatch):
    from tuan_cli import security_setup as ss
    monkeypatch.setenv("TUAN_SKIP_SECURITY_SETUP", "1")
    assert ss.detect_phase() == "disabled"


def test_done_phase(home):
    from tuan_cli import security_setup as ss
    ss.apply_setup(ss.default_profile())
    assert ss.detect_phase() == "done"


def test_corrupt_or_wrong_schema_not_done(home):
    from tuan_cli import security_setup as ss
    p = ss.setup_path()
    p.write_text("{broken", encoding="utf-8")
    assert ss.read_setup() is None and ss.detect_phase() == "fresh"
    p.write_text(json.dumps({"schema": 999, "completed_at": 1,
                             "profile": "strict"}), encoding="utf-8")
    assert ss.read_setup() is None


# ---------------------------------------------------------------- 档位与校验
def test_default_profiles():
    from tuan_cli import security_setup as ss
    s = ss.default_profile(ss.PROFILE_STRICT)
    assert s["internet_enabled"] is False
    assert s["privacy_scope"] == ss.PRIVACY_DOCS_CREDS
    assert s["os_enforcement"] == ss.OS_AUTO
    assert s["auto_clean"] is False       # 删除不可逆, 任何档都不擅开
    b = ss.default_profile(ss.PROFILE_BALANCED)
    assert b["privacy_scope"] == ss.PRIVACY_CREDS
    l = ss.default_profile(ss.PROFILE_LEGACY)
    assert l["internet_enabled"] is True
    assert l["data_location"] == ss.DATA_CURRENT
    assert l["privacy_scope"] == ss.PRIVACY_OFF
    assert l["os_enforcement"] == ss.OS_PYTHON_ONLY
    assert ss.default_profile("bogus")["profile"] == ss.PROFILE_STRICT


def test_validate_rejects_dirty_values():
    from tuan_cli import security_setup as ss
    ok, _ = ss.validate(ss.default_profile())
    assert ok
    for key, val in (("profile", "bogus"), ("privacy_scope", "bogus"),
                     ("os_enforcement", "bogus"), ("data_location", "bogus"),
                     ("internet_enabled", "false"), ("retention_days", -1)):
        cfg = dict(ss.default_profile()); cfg[key] = val
        ok, errs = ss.validate(cfg)
        assert ok is False, (key, val)
        assert any(key in e for e in errs)
    cfg = dict(ss.default_profile()); cfg["data_location"] = ss.DATA_CUSTOM
    assert ss.validate(cfg)[0] is False


def test_merge_choices():
    from tuan_cli import security_setup as ss
    out = ss.merge_choices(ss.default_profile(), internet_enabled=True,
                           privacy_scope=ss.PRIVACY_CREDS)
    assert out["internet_enabled"] is True
    assert out["privacy_scope"] == ss.PRIVACY_CREDS
    assert out["profile"] == ss.PROFILE_STRICT


# ---------------------------------------------------------------- 应用接线
def test_apply_setup_wires_all_subsystems(home):
    from tuan_cli import net_gate as g, security_setup as ss
    from tuan_cli import storage_paths as sp
    cfg = ss.default_profile(ss.PROFILE_STRICT)
    cfg["auto_clean"] = False
    saved = ss.apply_setup(cfg, source="test")
    assert saved["_roots"]["using_data_drive"] is False
    assert ss.detect_phase() == "done"
    assert g.is_enabled() is False
    assert json.loads((home / "internet.json").read_text())["enabled"] is False
    c = sp.auto_clean_config()
    assert c["auto_clean"] is False and c["retention_days"] == 7.0
    assert json.loads(ss.setup_path().read_text())["source"] == "test"


def test_apply_legacy_opens_internet(home):
    from tuan_cli import net_gate as g, security_setup as ss
    ss.apply_setup(ss.default_profile(ss.PROFILE_LEGACY))
    assert g.is_enabled() is True
    p = ss.posture()
    assert p["healthy"] is False
    assert len(p["downgrade_reasons"]) >= 4


def test_apply_invalid_raises_and_leaves_no_marker(home):
    from tuan_cli import security_setup as ss
    cfg = dict(ss.default_profile()); cfg["privacy_scope"] = "bogus"
    with pytest.raises(ValueError):
        ss.apply_setup(cfg)
    assert ss.detect_phase() == "fresh"


def test_posture_lines_mark_degraded(home):
    from tuan_cli import security_setup as ss
    ss.apply_setup(ss.default_profile(ss.PROFILE_LEGACY))
    lines = ss.posture_lines()
    assert any("security setup health: DEGRADED" in l for l in lines)
    assert any("security setup: legacy" in l for l in lines)


def test_configured_data_drive_auto_custom_current(home, fake_drive):
    from tuan_cli import security_setup as ss
    from tuan_cli import storage_paths as sp
    cfg = ss.default_profile()
    cfg["data_location"] = ss.DATA_CUSTOM
    cfg["data_drive"] = str(fake_drive)
    ss.apply_setup(cfg)
    assert ss.configured_data_drive() == str(fake_drive)
    assert sp.data_drive() == fake_drive
    cfg2 = ss.default_profile(); cfg2["data_location"] = ss.DATA_CURRENT
    ss.apply_setup(cfg2)
    assert ss.configured_data_drive() == "__current__"
    assert sp.data_drive() is None


# ---------------------------------------------------------------- 隐私范围接线
def test_privacy_scopes_change_guard(home, fake_drive, monkeypatch):
    from tuan_cli import security_setup as ss
    from tuan_cli import storage_paths as sp
    monkeypatch.setattr(sp, "system_drive", lambda: ":")
    assert sp.using_data_drive() is True
    ss.apply_setup(ss.default_profile(ss.PROFILE_STRICT))
    assert sp.guard_system_drive("/etc/passwd", write=True)[0] is False
    assert sp.guard_system_drive("/home/me/Documents/a.txt")[0] is False

    ss.apply_setup(ss.default_profile(ss.PROFILE_BALANCED))
    assert sp.guard_system_drive("/home/me/Documents/a.txt")[0] is True
    assert sp.guard_system_drive("/home/me/.ssh/id_rsa")[0] is False
    assert sp.guard_system_drive("/home/me/AppData/tokens")[0] is False

    ss.apply_setup(ss.default_profile(ss.PROFILE_LEGACY))
    assert sp.guard_system_drive("/etc/passwd", write=True)[0] is True


def test_privacy_guard_active_and_os_requested(home):
    from tuan_cli import security_setup as ss
    assert ss.privacy_guard_active() is True       # 未配置 = 最严格
    assert ss.os_enforcement_requested() is True
    ss.apply_setup(ss.default_profile(ss.PROFILE_LEGACY))
    assert ss.privacy_guard_active() is False
    assert ss.os_enforcement_requested() is False


# ---------------------------------------------------------------- 向导
def test_interactive_wizard_default_strict(home, monkeypatch, capsys):
    from tuan_cli.cli import cmd_security_setup as w
    from tuan_cli import security_setup as ss
    answers = iter(["", "n"])   # 档位回车(严格) + 不自定义
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    rc = w.run_security_setup(interactive=True)
    assert rc == 0
    out = capsys.readouterr().out
    assert "首次启动: 选一套安全姿态" in out
    assert "已选定" in out
    cfg = ss.read_setup()
    assert cfg["profile"] == ss.PROFILE_STRICT
    assert cfg["source"] == "wizard"


def test_upgrade_wizard_explains_new_boundaries(home, monkeypatch, capsys):
    from tuan_cli.cli import cmd_security_setup as w
    from tuan_cli import security_setup as ss
    (home / ss.ONBOARDING_MARKER).write_text("done\n", encoding="utf-8")
    answers = iter(["2", "n"])   # 平衡档
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    assert w.run_security_setup(interactive=True) == 0
    out = capsys.readouterr().out
    assert "从旧版本升级" in out and "出网总闸" in out and "隐私边界" in out
    assert ss.read_setup()["profile"] == ss.PROFILE_BALANCED
    assert ss.read_setup()["phase"] == "upgrade"


def test_interactive_custom_choices(home, monkeypatch):
    from tuan_cli.cli import cmd_security_setup as w
    from tuan_cli import security_setup as ss
    answers = iter(["1", "y", "y", "2", "3", "1", "30", "64", "n"])
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    assert w.run_security_setup(interactive=True) == 0
    c = ss.read_setup()
    assert c["internet_enabled"] is True
    assert c["data_location"] == ss.DATA_CURRENT
    assert c["privacy_scope"] == ss.PRIVACY_OFF
    assert c["os_enforcement"] == ss.OS_AUTO
    assert c["retention_days"] == 30.0 and c["max_mb"] == 64.0


def test_noninteractive_does_not_consume_first_run(home, capsys):
    from tuan_cli.cli import cmd_security_setup as w
    from tuan_cli import security_setup as ss
    assert w.run_security_setup(interactive=False) == 0
    assert ss.detect_phase() == "fresh"      # 交互首次启动仍会弹
    assert ss.read_setup() is None
    assert "按最严格档临时运行" in capsys.readouterr().err


def test_upgrade_noninteractive_is_explicit(home, capsys):
    from tuan_cli.cli import cmd_security_setup as w
    from tuan_cli import security_setup as ss
    (home / ss.ONBOARDING_MARKER).write_text("done\n", encoding="utf-8")
    assert w.run_security_setup(interactive=False) == 0
    assert "从旧版本升级" in capsys.readouterr().err
    assert ss.detect_phase() == "upgrade"    # 不静默消费, 下次仍弹


def test_should_prompt():
    from tuan_cli.cli import cmd_security_setup as w
    assert w.should_prompt([]) is w._interactive()
    assert w.should_prompt(["doctor", "--compact"]) is False
    assert w.should_prompt(["security-setup"]) is False
    assert w.should_prompt(["--version"]) is False
    assert w.should_prompt(["run", "hi"]) is w._interactive()


def test_maybe_run_returns_zero_when_done(home):
    from tuan_cli import security_setup as ss
    from tuan_cli.cli import cmd_security_setup as w
    ss.apply_setup(ss.default_profile())
    assert w.maybe_run_security_setup([]) == 0


# ---------------------------------------------------------------- CLI
def test_cli_subcommand_registered():
    from tuan_cli.cli.parser import _resolve_func, build_parser
    p = build_parser()
    a = p.parse_args(["security-setup", "--show"])
    assert a.func == "cmd_security_setup" and a.show is True
    b = p.parse_args(["security-setup", "--preset", "strict"])
    assert b.preset == "strict"
    assert callable(_resolve_func("cmd_security_setup"))


def test_cli_show_and_preset(home):
    from tuan_cli import security_setup as ss
    env = {**os.environ, "TUAN_HOME": str(home)}

    def run(*args):
        return subprocess.run([sys.executable, "-m", "tuan_cli", *args],
                              cwd=str(ROOT), capture_output=True, text=True,
                              timeout=180, env=env)

    r = run("security-setup", "--show", "--json")
    assert r.returncode == 0, r.stderr[-400:]
    assert json.loads(r.stdout)["configured"] is False
    r = run("security-setup", "--preset", "strict", "--json")
    assert r.returncode == 0, r.stderr[-400:]
    assert json.loads(r.stdout)["profile"] == "strict"
    assert (home / "security_setup.json").is_file()
    r = run("security-setup", "--show", "--json")
    assert json.loads(r.stdout)["configured"] is True


def test_doctor_compact_reports_setup_and_os(home):
    r = subprocess.run(
        [sys.executable, "-c",
         "import sys;from tuan_cli.cli import main;"
         "sys.argv=['tuan','doctor','--compact'];sys.exit(main())"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        env={**os.environ, "TUAN_HOME": str(home)})
    assert r.returncode == 0, r.stderr[-600:]
    assert "security setup:" in r.stdout
    assert "os enforcement:" in r.stdout
    assert "internet gate:" in r.stdout
