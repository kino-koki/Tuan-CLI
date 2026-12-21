# -*- coding: utf-8 -*-
"""``tuan Internet`` / ``/Internet`` 进程级出网总闸回归。

核心契约: 开关 OFF (出厂默认) 时, 主进程任何系统都无法对**供应商以外**
的地址建立出站连接; 子进程由 SandboxManager 统一禁网 + netns/proxy 承担。
开关 ON 需显式操作, 且状态落盘给后续进程。
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _isolated_gate(tmp_path, monkeypatch):
    """每个用例独立 TUAN_HOME + 干净的进程级运行时状态。"""
    from tuan_cli import net_gate as g
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    monkeypatch.delenv(g.ENV_SWITCH, raising=False)
    saved = (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED,
             g._CONFIGURED_HOSTS)
    g._RUNTIME_INITIALIZED = False
    g._CONFIGURED_HOSTS = None
    yield tmp_path
    (g._RUNTIME_ENABLED, g._RUNTIME_SOURCE, g._RUNTIME_INITIALIZED,
     g._CONFIGURED_HOSTS) = saved
    g.uninstall()


# ---------------------------------------------------------------- 供应商清单
def test_provider_hosts_generated_from_catalog():
    from tuan_cli import net_gate as g
    hosts = g.provider_hosts()
    assert len(hosts) >= 50
    assert "api.anthropic.com" in hosts
    assert "api.openai.com" in hosts
    assert "evil.example.com" not in hosts
    assert any(h.startswith("*.") for h in hosts)  # 占位符转后缀通配


def test_classify_host_categories():
    from tuan_cli import net_gate as g
    assert g.classify_host("api.anthropic.com")[0] == "provider"
    assert g.classify_host("api.anthropic.com")[1] is True
    assert g.classify_host("127.0.0.1")[0] == "local"
    assert g.classify_host("evil.example.com")[0] == "internet"
    assert g.classify_host("evil.example.com")[1] is False
    assert g.classify_host("")[1] is False  # 空主机 fail-closed


def test_placeholder_suffix_matching():
    from tuan_cli import net_gate as g
    assert g._host_matches("foo.snowflakecomputing.com", g.provider_hosts())
    assert not g._host_matches("snowflakecomputing.com.evil.test", g.provider_hosts())


# ---------------------------------------------------------------- 开关状态
def test_default_is_off():
    from tuan_cli import net_gate as g
    assert g.is_enabled() is False
    st = g.status()
    assert st["enabled"] is False
    assert st["file_enabled"] is False
    assert st["provider_host_count"] >= 50


def test_write_state_on_off_persists(_isolated_gate):
    from tuan_cli import net_gate as g
    g.write_state(True, source="test")
    assert g.is_enabled() is True
    p = _isolated_gate / g.STATE_FILENAME
    assert p.is_file()
    assert json.loads(p.read_text(encoding="utf-8"))["enabled"] is True
    # 新进程读同一状态
    g._RUNTIME_INITIALIZED = False
    assert g.is_enabled() is True
    g.write_state(False, source="test")
    assert g.is_enabled() is False
    g._RUNTIME_INITIALIZED = False
    assert g.is_enabled() is False


def test_session_only_does_not_persist(_isolated_gate, monkeypatch):
    from tuan_cli import net_gate as g
    g.write_state(True, persist=False)
    assert g.is_enabled() is True
    assert not (_isolated_gate / g.STATE_FILENAME).exists()
    g._RUNTIME_INITIALIZED = False
    assert g.is_enabled() is False


def test_env_switch_is_explicit_on(monkeypatch):
    from tuan_cli import net_gate as g
    monkeypatch.setenv(g.ENV_SWITCH, "1")
    g._RUNTIME_INITIALIZED = False
    assert g.is_enabled() is True
    assert g.status()["source"] == "env"


def test_ttl_expires(monkeypatch):
    import time
    from tuan_cli import net_gate as g
    g.write_state(True, ttl_seconds=0.05)
    assert g.is_enabled() is True
    time.sleep(0.08)
    g._RUNTIME_INITIALIZED = False
    assert g.is_enabled() is False


def test_corrupt_state_fails_closed(_isolated_gate):
    from tuan_cli import net_gate as g
    (_isolated_gate / g.STATE_FILENAME).write_text("{ not json", encoding="utf-8")
    st = g.read_state()
    assert st["enabled"] is False
    g._RUNTIME_INITIALIZED = False
    assert g.is_enabled() is False


# ---------------------------------------------------------------- socket 强制点
def test_socket_hook_denies_non_provider_while_off():
    from tuan_cli import net_gate as g
    g.install()
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("evil.example.com", 443)
    s = socket.socket()
    try:
        with pytest.raises(PermissionError):
            s.connect(("8.8.8.8", 53))
    finally:
        s.close()
    assert g.stats()["denied"] >= 2
    assert g.stats()["installed"] is True


def test_socket_hook_allows_provider_and_loopback_while_off():
    from tuan_cli import net_gate as g
    g.install()
    # 供应商域名解析必须可用 (模型调用是本职功能)
    res = socket.getaddrinfo("api.anthropic.com", 443)
    assert res
    ok, _ = g.check_connect(("127.0.0.1", 8090))
    assert ok is True
    assert g.stats()["allowed_provider"] >= 1


def test_socket_hook_allows_non_provider_when_on():
    from tuan_cli import net_gate as g
    g.write_state(True)
    g.install()
    ok, why = g.check_connect(("8.8.8.8", 53))
    assert ok is True, why
    # 进程内真实 getaddrinfo 不再被闸门拒绝 (DNS 不可达属另一回事)
    try:
        socket.getaddrinfo("evil.example.com", 443)
    except socket.gaierror as exc:
        assert "net-gate" not in str(exc)


def test_approved_dns_result_allows_ip_connect():
    """已批准域名的近期解析结果允许 connect(IP), 但裸 IP 仍拒绝。"""
    from tuan_cli import net_gate as g
    g.install()
    res = socket.getaddrinfo("api.anthropic.com", 443)
    ip = res[0][4][0]
    assert g.check_connect((ip, 443))[0] is True
    assert g.check_connect(("8.8.8.8", 53))[0] is False


def test_authorized_scope_is_narrow():
    from tuan_cli import net_gate as g
    g.install()
    assert g.check_connect(("8.8.8.8", 53))[0] is False
    with g.authorized_scope("test"):
        assert g._in_scope() is True
    assert g._in_scope() is False


# ---------------------------------------------------------------- CLI 子命令
def test_cli_subcommand_registered():
    from tuan_cli.cli.parser import _resolve_func, build_parser
    p = build_parser()
    a = p.parse_args(["Internet"])
    assert a.func == "cmd_internet" and a.internet_cmd == "on"
    assert callable(_resolve_func("cmd_internet"))
    assert "Internet" in p._subparsers._group_actions[0].choices  # noqa: SLF001


def test_cli_on_off_status_roundtrip(_isolated_gate):
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "tuan_cli", *args],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120,
            env={**__import__("os").environ, "TUAN_HOME": str(_isolated_gate)})

    r = run("Internet", "status", "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["enabled"] is False
    r = run("Internet", "on")
    assert r.returncode == 0 and "已开启" in r.stdout
    assert json.loads((_isolated_gate / "internet.json").read_text())["enabled"] is True
    r = run("Internet", "off")
    assert r.returncode == 0 and "已关闭" in r.stdout
    assert json.loads((_isolated_gate / "internet.json").read_text())["enabled"] is False


# ---------------------------------------------------------------- TUI /Internet
def test_slash_internet_registered_and_core():
    from tuan_cli.cli.cmd_slash import SLASH_COMMAND_NAMES, slash_command_meta
    from tuan_cli.cli.slash_tier import slash_command_tier
    assert "/internet" in SLASH_COMMAND_NAMES
    assert slash_command_tier("/internet") == "core"
    assert "出厂 OFF" in slash_command_meta()["/internet"]


def test_slash_internet_branch_handles_on_off():
    """``/Internet`` 大小写不敏感 (head 已 lower), 与 CLI 共用同一开关。"""
    import re
    from pathlib import Path as P
    src = (P(ROOT) / "tuan_cli/cli/cmd_slash.py").read_text(encoding="utf-8")
    assert 'elif head == "/internet":' in src
    assert re.search(r'elif head == "/internet":.*?write_state', src, re.S)


# ---------------------------------------------------------------- 各系统接线
def test_resource_filter_respects_internet_switch():
    from tuan_cli import net_gate as g
    from tuan_cli.sandbox.filters import Payload, ResourceFilter
    rf = ResourceFilter()
    v = rf.check(Payload(text=["curl https://example.com"]))
    assert v.network is False  # OFF: 出厂禁网
    g.write_state(True)
    v2 = rf.check(Payload(text=["curl https://example.com"]))
    assert v2.network is not False  # ON: 不再一律标禁网


def test_plan_egress_denies_non_provider_claim_when_off():
    from tuan_cli.sandbox.egress_allowlist import claim_to_verdict_extra
    from tuan_cli.sandbox.egress_plan import MODE_UNPROVABLE, plan_egress
    from tuan_cli.sandbox.verdict import Verdict
    v = Verdict()
    v.extra = claim_to_verdict_extra(
        __import__("tuan_cli.sandbox.egress_allowlist", fromlist=["x"])
        .claim_from_values(["evil.example.com"]))
    plan = plan_egress(v, "local", {}, {})
    assert plan.mode == MODE_UNPROVABLE or not plan.allowed
    assert "Internet 未开启" in plan.reason


def test_manager_tightens_child_network_when_off(monkeypatch):
    from tuan_cli.sandbox import manager as m
    from tuan_cli.sandbox.verdict import Verdict
    mgr = m.SandboxManager()
    seen = {}

    def fake_raw(command, verdict, cwd, timeout):
        seen["network"] = verdict.network
        return m.SandboxExecResult(returncode=0)

    monkeypatch.setattr(mgr, "_execute_backend_raw", fake_raw)
    monkeypatch.setattr(mgr, "_emit_execution_audit", lambda *a, **k: None)
    mgr._execute_backend("echo hi", Verdict(network=True), "", 1.0)
    assert seen["network"] is False


def test_manager_does_not_tighten_when_on(monkeypatch):
    from tuan_cli import net_gate as g
    from tuan_cli.sandbox import manager as m
    from tuan_cli.sandbox.verdict import Verdict
    g.write_state(True)
    mgr = m.SandboxManager()
    seen = {}

    def fake_raw(command, verdict, cwd, timeout):
        seen["network"] = verdict.network
        return m.SandboxExecResult(returncode=0)

    monkeypatch.setattr(mgr, "_execute_backend_raw", fake_raw)
    monkeypatch.setattr(mgr, "_emit_execution_audit", lambda *a, **k: None)
    mgr._execute_backend("echo hi", Verdict(network=True), "", 1.0)
    assert seen["network"] is True


def test_doctor_compact_reports_gate(_isolated_gate):
    r = subprocess.run(
        [sys.executable, "-c",
         "import sys;from tuan_cli.cli import main;"
         "sys.argv=['tuan','doctor','--compact'];sys.exit(main())"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        env={**__import__("os").environ, "TUAN_HOME": str(_isolated_gate)})
    assert r.returncode == 0, r.stderr[-800:]
    assert "internet gate:" in r.stdout
    assert "OFF" in r.stdout
    assert "internet denials:" in r.stdout


def test_egress_proxy_checks_gate():
    import inspect
    from tuan_cli.sandbox import egress_proxy
    src = inspect.getsource(egress_proxy._ProxyHandler._handle_connect)
    assert "net_gate.classify_host" in src
    assert "authorized_scope" in src
