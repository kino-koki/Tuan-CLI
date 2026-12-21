# -*- coding: utf-8 -*-
"""B7 managed_dropins 真补齐回归: 组织下发发现/固定/装载/吊销/锁定 + 真接线。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tuan_cli.config.managed_dropins import (
    MANIFEST_NAME, ManagedDropins, dropin_lines, parse_manifest, source_dirs,
)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _make(src: Path, org: str, name: str, files: dict[str, bytes],
          *, kind="skill", required=False, revoked=False,
          sha_override=None, extra=None) -> Path:
    d = src / org / name
    d.mkdir(parents=True, exist_ok=True)
    listing = []
    for rel, body in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
        listing.append({"path": rel,
                        "sha256": (sha_override or {}).get(rel, _sha(body))})
    mf = {"name": name, "version": "1.2.3", "kind": kind,
          "issuer": "org-it", "required": required, "revoked": revoked,
          "files": listing}
    mf.update(extra or {})
    (d / MANIFEST_NAME).write_text(json.dumps(mf, ensure_ascii=False),
                                   encoding="utf-8")
    return d / MANIFEST_NAME


def _client(home: Path, src: Path) -> ManagedDropins:
    return ManagedDropins(home, sources=[src])


# ---------------------------------------------------------------- 发现 / 校验
def test_discover_verifies_sha256_and_metadata(tmp_path):
    src, home = tmp_path / "org_src", tmp_path / "home"
    mf = _make(src, "acme", "rules", {"SKILL.md": b"RULE"})
    c = _client(home, src)
    recs = c.discover()
    assert len(recs) == 1 and recs[0].status == "verified"
    assert recs[0].kind == "skill" and recs[0].version == "1.2.3"
    assert recs[0].digest and recs[0].files[0]["sha256"] == _sha(b"RULE")
    assert c.status()["dropins"] == 1 and c.status()["auto_approve"] is False


@pytest.mark.parametrize("case", ["bad_sha", "traversal", "bad_kind", "no_pin",
                                  "missing_file", "symlink"])
def test_bad_manifest_is_rejected_fail_closed(tmp_path, case):
    src = tmp_path / "org_src"; home = tmp_path / "home"
    kwargs, files, extra = {}, {"a.md": b"A"}, {}
    if case == "bad_sha":
        kwargs["sha_override"] = {"a.md": "0" * 64}
    elif case == "traversal":
        files = {"../escape.md": b"A"}
    elif case == "bad_kind":
        kwargs["kind"] = "arbitrary-code"
    elif case == "no_pin":
        kwargs["sha_override"] = {"a.md": "not-a-sha"}
    elif case == "missing_file":
        extra = {"files": [{"path": "gone.md", "sha256": "0" * 64}]}
    elif case == "symlink":
        d = src / "acme" / "rules"; d.mkdir(parents=True)
        (tmp_path / "outside.md").write_text("SECRET", encoding="utf-8")
        try:
            (d / "a.md").symlink_to(tmp_path / "outside.md")
        except (OSError, NotImplementedError):
            pytest.skip("平台不支持符号链接")
        _make(src, "acme", "rules", {"a.md": b"A"}, extra={
            "files": [{"path": "a.md", "sha256": _sha(b"A")}]})
        c = _client(home, src)
        assert c.discover()[0].status == "rejected"
        assert "符号链接" in c.discover()[0].reason
        return
    _make(src, "acme", "rules", files, extra=extra or None, **kwargs)
    c = _client(home, src)
    r = c.discover()[0]
    assert r.status == "rejected" and r.reason, case
    mf = (src / "acme" / "rules" / MANIFEST_NAME)
    assert parse_manifest(mf, org="acme").status == "rejected"


def test_source_dirs_respects_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TUAN_MANAGED_DROPINS", str(tmp_path))
    assert source_dirs() == [tmp_path]
    monkeypatch.delenv("TUAN_MANAGED_DROPINS")
    assert len(source_dirs()) >= 1


def test_missing_source_is_empty_not_fake(tmp_path):
    c = _client(tmp_path / "home", tmp_path / "nope")
    assert c.discover() == [] and c.status()["dropins"] == 0


# ---------------------------------------------------------------- 装载 / 吊销
def test_apply_writes_only_managed_area_and_runs_no_hook(tmp_path):
    src, home = tmp_path / "org_src", tmp_path / "home"
    home.mkdir()
    (home / "settings.json").write_text("USER-SETTINGS", encoding="utf-8")
    _make(src, "acme", "rules", {"SKILL.md": b"RULE", "sub/x.md": b"X"})
    c = _client(home, src)
    res = c.apply()
    assert res["ok"] and res["applied"] == 1 and res["rejected"] == 0
    dest = home / "dropins" / "acme" / "rules"
    assert (dest / "SKILL.md").read_bytes() == b"RULE"
    assert (dest / "sub" / "x.md").read_bytes() == b"X"
    assert json.loads((dest / MANIFEST_NAME).read_text())["digest"]
    assert (home / "settings.json").read_text() == "USER-SETTINGS"
    st = c.status()
    assert st["install_hook"] == "never_executed" and st["auto_approve"] is False
    assert st["network"] is False
    assert c.records[0].to_dict()["user_disable_allowed"] is True


def test_required_is_locked(tmp_path):
    src, home = tmp_path / "org_src", tmp_path / "home"
    _make(src, "acme", "locked", {"a.md": b"A"}, required=True)
    c = _client(home, src)
    assert c.apply()["applied"] == 1
    row = c.records[0].to_dict()
    assert row["user_disable_allowed"] is False
    assert "locked" in c.status()["locked"]


def test_revoked_removes_managed_copy(tmp_path):
    src, home = tmp_path / "org_src", tmp_path / "home"
    _make(src, "acme", "rules", {"a.md": b"A"})
    c = _client(home, src); c.apply()
    dest = home / "dropins" / "acme" / "rules"
    assert dest.is_dir()
    _make(src, "acme", "rules", {"a.md": b"A"}, revoked=True)
    c2 = _client(home, src)
    res = c2.apply()
    assert res["revoked"] == 1 and not dest.exists()
    assert c2.records[0].status == "revoked"


def test_content_drift_after_verify_is_not_applied(tmp_path):
    src, home = tmp_path / "org_src", tmp_path / "home"
    mf = _make(src, "acme", "rules", {"a.md": b"A"})
    c = _client(home, src)
    assert c.discover()[0].status == "verified"
    (mf.parent / "a.md").write_bytes(b"MUTATED")
    res = c.apply()
    assert res["applied"] == 0 and res["rejected"] == 1
    assert "sha256" in c.records[0].reason


# ---------------------------------------------------------------- CLI / doctor
def test_cli_status_and_apply_are_really_wired(tmp_path, capsys):
    from tuan_cli.cli import cmd_ecosystem as ce
    src, home = tmp_path / "org_src", tmp_path / "home"; home.mkdir()
    _make(src, "acme", "rules", {"a.md": b"A"})
    with patch("tuan_cli.config.loader.home_dir", return_value=home), \
         patch("tuan_cli.config.managed_dropins.source_dirs", return_value=[src]):
        assert ce.cmd_ecosystem(SimpleNamespace(ecosystem_cmd="dropins",
                                                apply=False, json=True)) == 0
        out = capsys.readouterr().out
        assert "managed dropins" in out or "dropins" in out
        assert ce.cmd_ecosystem(SimpleNamespace(ecosystem_cmd="dropins",
                                                apply=True, json=False)) == 0
    assert (home / "dropins" / "acme" / "rules" / "a.md").read_bytes() == b"A"


def test_doctor_lines_and_parser_wiring(tmp_path):
    lines = dropin_lines(tmp_path)
    assert len(lines) == 1 and "managed dropins:" in lines[0]
    assert "auto_approve=false" in lines[0]
    from tuan_cli.core.runtime_posture import managed_dropin_lines
    assert "managed dropins:" in managed_dropin_lines(home=tmp_path)[0]
    root = Path(__file__).resolve().parent.parent
    for f in ("tuan_cli/cli/parser_commands.py",
              "tuan_cli/cli/subcommands/kernel_models.py"):
        assert 'add_parser("dropins"' in (root / f).read_text(encoding="utf-8")
    assert "_cmd_dropins" in (root / "tuan_cli/cli/cmd_ecosystem.py").read_text(encoding="utf-8")
    assert "for _line in _dropin_lines():" in (root / "tuan_cli/cli/cmd_doctor.py").read_text(encoding="utf-8")
