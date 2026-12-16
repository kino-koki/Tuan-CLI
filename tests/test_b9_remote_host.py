# -*- coding: utf-8 -*-
"""B9 remote_control 真补齐回归: session host + reconnect 语义 + CLI 真接线。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tuan_cli.core.remote_control import (
    MAX_RECONNECTS, RemoteControl, _resume_fingerprint,
)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


def test_host_session_issues_token_without_persisting_plaintext(home):
    rc = RemoteControl(home)
    r = rc.host_session("sess-1", device_name="pixel", device_type="mobile")
    assert r["ok"] and r["status"] == "hosted" and r["hosted"]
    assert r["resume_token"] and r["expires_in"] > 0
    assert r["max_reconnects"] == MAX_RECONNECTS
    disk = (home / "remote_sessions.json").read_text(encoding="utf-8")
    assert r["resume_token"] not in disk and "resume_fingerprint" in disk
    row = rc.get_session("sess-1")
    assert row["hosted"] is True and row["reconnect_count"] == 0
    assert "resume_token" not in row


def test_reconnect_same_device_succeeds_and_fires_callback(home):
    rc = RemoteControl(home)
    tok = rc.host_session("s", device_name="pixel", device_type="mobile")["resume_token"]
    seen = []
    rc.on("on_reconnect", lambda sid, n: seen.append((sid, n)))
    out = rc.reconnect("s", tok, device_name="pixel", device_type="mobile")
    assert out["ok"] and out["status"] == "reconnected"
    assert out["reconnect_count"] == 1 and out["new_pairing_token_issued"] is False
    assert seen == [("s", 1)]
    assert rc.get_status("s")["reconnect_count"] == 1


@pytest.mark.parametrize("dev,typ,tok_bad", [("other", "mobile", False),
                                             ("pixel", "desktop", False),
                                             ("pixel", "mobile", True)])
def test_reconnect_device_or_token_mismatch_fail_closed(home, dev, typ, tok_bad):
    rc = RemoteControl(home)
    tok = rc.host_session("s", device_name="pixel", device_type="mobile")["resume_token"]
    out = rc.reconnect("s", "wrong-token" if tok_bad else tok,
                       device_name=dev, device_type=typ)
    assert out["ok"] is False
    assert out["status"] in ("device_or_token_mismatch",)
    assert rc.get_status("s")["reconnect_count"] == 0


def test_reconnect_survives_process_restart(home):
    rc = RemoteControl(home)
    tok = rc.host_session("s", device_name="d", device_type="desktop")["resume_token"]
    rc2 = RemoteControl(home)
    rc2._load_sessions()
    assert rc2.get_session("s")["hosted"] is True
    out = rc2.reconnect("s", tok, device_name="d", device_type="desktop")
    assert out["ok"] and out["reconnect_count"] == 1
    assert _resume_fingerprint(tok, "d", "desktop") == rc2.get_session("s")["resume_fingerprint"]


def test_reconnect_limit_revokes(home):
    rc = RemoteControl(home)
    tok = rc.host_session("s")["resume_token"]
    for i in range(MAX_RECONNECTS):
        assert rc.reconnect("s", tok)["ok"] is True
    out = rc.reconnect("s", tok)
    assert out["status"] == "reconnect_limit" and out["limit"] == MAX_RECONNECTS
    assert rc.get_status("s")["revoked"] is True
    assert rc.reconnect("s", tok)["status"] == "revoked"


def test_revoke_and_expiry_and_not_hosted(home):
    rc = RemoteControl(home)
    tok = rc.host_session("s")["resume_token"]
    assert rc.revoke_host("s") is True
    assert rc.reconnect("s", tok)["status"] == "revoked"
    assert rc.revoke_host("missing") is False
    assert rc.reconnect("nope", tok)["status"] == "not_hosted"
    rc2 = RemoteControl(home)
    tok2 = rc2.host_session("t", ttl=60.0)["resume_token"]
    rs = rc2._sessions["t"]
    rs.resume_expires_at = time.time() - 1
    assert rc2.reconnect("t", tok2)["status"] == "resume_expired"


def test_hosted_session_is_not_killed_by_5min_pairing_window(home):
    rc = RemoteControl(home)
    rc.host_session("s", ttl=86400.0)
    rs = rc._sessions["s"]
    rs.created_at = time.time() - 3600     # 模拟已运行 1 小时
    assert rs.is_active is True and rs.is_expired is False
    #  paired-only 会话仍是 5 分钟窗口, 既有语义未被改动
    pair = rc.start_pairing("p")
    rs2 = rc._sessions["p"]
    assert rs2.is_expired is False
    rs2.created_at = time.time() - 301
    assert rs2.is_expired is True


def test_existing_pairing_flow_still_works(home):
    rc = RemoteControl(home)
    info = rc.start_pairing("p")
    assert rc.confirm_pairing(info["token"], device_name="phone") is True
    assert rc.confirm_pairing(info["token"], device_name="phone") is False  # 一次性
    assert rc.disconnect("p") is True
    assert rc.get_status("p")["connected"] is False


# ---------------------------------------------------------------- CLI 真接线
def test_cli_host_reconnect_revoke_wired(home, capsys):
    from tuan_cli.cli import cmd_remote
    with patch("tuan_cli.cli.cmd_remote._get_rc", side_effect=lambda: RemoteControl(home)):
        rc = RemoteControl(home)
        with patch("tuan_cli.cli.cmd_remote._get_rc", return_value=rc):
            assert cmd_remote.cmd_remote(SimpleNamespace(
                remote_cmd="host", session="cli-s", device="cli-dev",
                device_type="desktop", ttl=86400.0, json=True)) == 0
            out = json.loads(capsys.readouterr().out)
            tok = out["resume_token"]
            assert cmd_remote.cmd_remote(SimpleNamespace(
                remote_cmd="reconnect", session="cli-s", token=tok,
                device="cli-dev", device_type="desktop", json=True)) == 0
            assert json.loads(capsys.readouterr().out)["status"] == "reconnected"
            assert cmd_remote.cmd_remote(SimpleNamespace(
                remote_cmd="revoke", session="cli-s", json=True)) == 0
            assert json.loads(capsys.readouterr().out)["ok"] is True
    assert rc.get_status("cli-s")["revoked"] is True


def test_parser_wiring_and_catalog_status():
    root = Path(__file__).resolve().parent.parent
    src = (root / "tuan_cli/cli/subcommands/observe_verify.py").read_text(encoding="utf-8")
    assert 'rsub.add_parser("host"' in src and 'rsub.add_parser("reconnect"' in src
    assert 'rsub.add_parser("revoke"' in src
    cmd = (root / "tuan_cli/cli/cmd_remote.py").read_text(encoding="utf-8")
    assert 'if sub in ("host", "reconnect", "revoke")' in cmd
