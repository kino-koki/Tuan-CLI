# -*- coding: utf-8 -*-
"""B2 最后三个 partial 收口回归: 凭据隧道不变量 / 出厂禁网+逐命令强绑定 /
写边界 TOCTOU 锚定 + 命令层重定向的 OS 边界覆盖。"""
from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from tuan_cli._policy_defaults import DEFAULT_DENY_NETWORK_BY_DEFAULT
from tuan_cli.core.write_boundary import (
    anchored_dir_fd, anchored_replace, boundary_enabled,
)
from tuan_cli.sandbox.egress_allowlist import (
    claim_from_values, claim_to_verdict_extra,
)
from tuan_cli.sandbox.egress_plan import (
    MODE_PROXY, MODE_UNPROVABLE, plan_egress,
)
from tuan_cli.sandbox.egress_proxy import EgressProxy
from tuan_cli.sandbox.verdict import Verdict


def _proxy_request(px: EgressProxy, raw: bytes) -> bytes:
    s = socket.create_connection(("127.0.0.1", px._server.server_address[1]), 5)
    try:
        s.sendall(raw)
        out = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            out += chunk
        return out
    finally:
        s.close()


# ================================================================ credential_masking
def test_credential_posture_is_honest_and_structured():
    px = EgressProxy(claim_from_values(["api.github.com"]))
    p = px.credential_posture()
    assert p["child_env"] == "masked_by_plan_egress"
    assert p["plain_http"] == "inject_headers_via_CredentialBroker"
    assert p["connect_tunnel"] == "no_credentials_in_tunnel"
    assert p["tls_mitm"] is False and p["injection_enabled"] is True
    assert "main_process" in p["provider_channel"]
    assert "不做 TLS 中间人" in p["honest"]
    assert p["network"] is False


@pytest.mark.parametrize("hdr", [
    b"Proxy-Authorization: tuan-egress-sentinel-v1:deadbeef\r\n",
    b"Authorization: Bearer REAL_SECRET\r\n",
])
def test_connect_credential_smuggling_is_403_with_audit(hdr):
    with EgressProxy(claim_from_values(["api.github.com"]), timeout=2.0) as px:
        req = (b"CONNECT api.github.com:443 HTTP/1.1\r\n" + hdr + b"\r\n")
        resp = _proxy_request(px, req)
        assert resp.startswith(b"HTTP/1.1 403")
        audit = px.audit()
        assert any(r["kind"] == "connect" and not r["allowed"]
                   and "凭据头" in r["reason"] for r in audit)
        assert "REAL_SECRET" not in json.dumps(audit)
        p = px.credential_posture()
        assert p["connect_denied_credentials"] >= 1
        assert p["connect_header_smuggling"] == "403 + audit"


def test_connect_tunnel_never_injects_headers():
    """隧道内只转发加密字节; inject_headers 只在明文 HTTP 分支被调用。"""
    import tuan_cli.sandbox.egress_proxy as mod
    assert "inject_headers" not in mod._ProxyHandler._relay.__code__.co_names
    assert "inject_headers" in mod._ProxyHandler._handle_plain_http.__code__.co_names


def test_manager_records_credential_posture_when_proxy_used(tmp_path):
    from tuan_cli.sandbox.manager import SandboxManager
    claim = claim_from_values(["api.github.com"], source="tool_args")
    v = Verdict(isolate=True, backend="local", network=True,
                extra=claim_to_verdict_extra(claim))
    policy = {"resource": {"egress_proxy_enabled": True,
                           "deny_network_by_default": False}}
    m = SandboxManager(policy)
    with patch("tuan_cli.sandbox.egress_plan.EgressGuard") as _eg, \
         patch("tuan_cli.net_gate.is_enabled", return_value=True), \
         patch("tuan_cli.net_gate.gate_allows_host", return_value=True):
        _eg.from_policy.return_value.prepare.return_value = SimpleNamespace(
            allowed=True, reason="", env={}, broker=None,
            to_audit_dict=lambda: {})
        m.execute_isolated("echo hi", v, SimpleNamespace(workspace=str(tmp_path)),
                           timeout=5.0)
    assert m.last_credential_posture.get("connect_tunnel") == "no_credentials_in_tunnel"


# ================================================================ network_default_deny
def test_factory_default_is_deny_and_single_source():
    from tuan_cli.config.defaults import DEFAULT_CONFIG
    assert DEFAULT_DENY_NETWORK_BY_DEFAULT is True
    assert DEFAULT_CONFIG["sandbox"]["resource"]["deny_network_by_default"] is True
    assert DEFAULT_CONFIG["sandbox"]["resource"]["legacy_network_allow"] is False


def test_per_command_claim_is_proxy_bound_or_denied_not_text_only():
    claim = claim_from_values(["api.github.com"], source="tool_args")
    v = Verdict(isolate=True, network=True, extra=claim_to_verdict_extra(claim))
    res = {"egress_proxy_enabled": True, "deny_network_by_default": True}
    with patch("tuan_cli.net_gate.is_enabled", return_value=True), \
         patch("tuan_cli.net_gate.gate_allows_host", return_value=True):
        p1 = plan_egress(v, "local", {"resource": res}, {})
        p2 = plan_egress(v, "bwrap-hardened", {"resource": res}, {})
        p3 = plan_egress(v, "docker", {"resource": dict(
            res, strict_claim_strong_backend="metadata_only")}, {})
    assert p1.mode == MODE_PROXY and p1.wants_proxy and p1.claim.strict
    assert p2.mode == MODE_UNPROVABLE and not p2.allowed
    assert p3.degraded is True and p3.allowed


def test_net_gate_rejects_off_target_claim_at_plan_layer():
    claim = claim_from_values(["evil.example"], source="tool_args")
    v = Verdict(isolate=True, network=True, extra=claim_to_verdict_extra(claim))
    with patch("tuan_cli.sandbox.egress_plan.EgressGuard") as eg, \
         patch("tuan_cli.net_gate.is_enabled", return_value=False), \
         patch("tuan_cli.net_gate.gate_allows_host", return_value=False):
        eg.from_policy.return_value.prepare.return_value = SimpleNamespace(
            allowed=True, reason="", env={}, broker=None,
            to_audit_dict=lambda: {})
        p = plan_egress(v, "local", {"resource": {"egress_proxy_enabled": True}}, {})
    assert p.mode == MODE_UNPROVABLE and not p.allowed
    assert "Internet 未开启" in p.reason


# ================================================================ block_writes_outside_wd
def _ctx(workspace: Path, enabled: bool):
    cfg = {"permissions.blockWritesOutsideWorkingDirectories": enabled}
    return SimpleNamespace(workspace=str(workspace),
                           config=lambda k, d=None: cfg.get(k, d))


def test_boundary_enabled_default_matches_cc():
    from tuan_cli.config.defaults import DEFAULT_CONFIG
    perm = DEFAULT_CONFIG.get("permissions", {})
    assert perm.get("blockWritesOutsideWorkingDirectories", False) is False
    assert boundary_enabled(_ctx(Path("."), False))[0] is False


def test_anchored_dir_fd_and_replace_eliminate_parent_window(tmp_path):
    ctx = _ctx(tmp_path, True)
    (tmp_path / "a.txt").write_text("OLD", encoding="utf-8")
    target = tmp_path / "a.txt"
    fd, err = anchored_dir_fd(ctx, target)
    assert err == "" and isinstance(fd, int) and fd >= 0
    try:
        tmp = tmp_path / ".a.txt.new.tmp"
        tmp.write_text("NEW", encoding="utf-8")
        ok, why = anchored_replace(tmp_path, str(tmp), target, fd)
        assert ok is True and why == ""
        assert (tmp_path / "a.txt").read_text() == "NEW"
    finally:
        os.close(fd)
    assert anchored_replace(tmp_path, "x.tmp", target, -1)[0] is False


def test_anchored_dir_fd_rejects_symlink_target(tmp_path):
    ctx = _ctx(tmp_path, True)
    outside = tmp_path.parent / "outside_target.txt"
    outside.write_text("SECRET", encoding="utf-8")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("平台不支持符号链接")
    fd, err = anchored_dir_fd(ctx, link)
    assert fd is None and "符号链接" in err


def test_write_file_with_boundary_uses_anchor(tmp_path):
    from tuan_cli.tools import filesystem as fs
    ctx = _ctx(tmp_path, True)
    out = fs.write_file(ctx, "new.txt", "CONTENT")
    assert "已写入" in out
    assert (tmp_path / "new.txt").read_text() == "CONTENT"
    assert getattr(ctx, "_write_anchor_fd", None) is not None
    bad = fs.write_file(ctx, str(tmp_path.parent / "escape.txt"), "X")
    assert "[已拒绝]" in bad


def test_command_layer_redirect_is_covered_by_os_boundary(tmp_path):
    """命令层重定向由 OS 边界接管 (不再裸跑), 消除原 partial 的第 1 条理由。"""
    from tuan_cli.tools import shell
    mgr = MagicMock()
    mgr.policy = {"backend": "auto", "os_boundary": {"mode": "auto"}}
    mgr.execute_isolated.return_value = SimpleNamespace(
        decided=True, returncode=0, error="", as_shell_text=lambda: "done")
    ctx = _ctx(tmp_path, False)
    with patch("tuan_cli.sandbox.manager.SandboxManager", return_value=mgr), \
         patch("tuan_cli.sandbox.os_boundary.OsBoundary._probe_backend",
               return_value=("bwrap-hardened", True)):
        out = shell._route_sandbox_isolation(
            ctx, f"echo x > {tmp_path.parent / 'out.txt'}", 10)
    assert mgr.execute_isolated.call_count == 1
    v = mgr.execute_isolated.call_args[0][1]
    assert v.isolate and v.enforced and v.backend == "bwrap-hardened"
    assert ctx._os_boundary["status"] == "enforced"
    assert out.startswith("exit=0")
