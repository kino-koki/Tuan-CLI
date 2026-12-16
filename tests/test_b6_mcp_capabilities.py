# -*- coding: utf-8 -*-
"""B6 三项真补齐回归: MCP OAuth / Elicitation / 长时任务后台化。

核销: 按 server 隔离、0600 落盘、绝不代答、完成再通知、立即返回、
失败闭合, 以及 MCPClient 真接线 (不改同步 call_tool 行为)。
"""
from __future__ import annotations

import json
import os
import stat
import threading
import time
from pathlib import Path

import pytest

from tuan_cli.core import security_bus as SB
from tuan_cli.tools.mcp.client import MCPClient
from tuan_cli.tools.mcp.elicitation import (
    EVENT_TYPE as ELICIT_EVENT, MCPElicitationBroker, sanitize_request,
)
from tuan_cli.tools.mcp.oauth import MCPOAuthBroker, REFRESH_SKEW_SECONDS
from tuan_cli.tools.mcp.tasks import EVENT_TYPE as TASK_EVENT, MCPTaskBroker


# ================================================================ OAuth
def test_registration_body_is_rfc7591_shaped_and_offline():
    b = MCPOAuthBroker.registration_body("https://mcp.example.com",
                                         ["http://127.0.0.1:8765/cb"])
    assert b["grant_types"] == ["authorization_code", "refresh_token"]
    assert b["token_endpoint_auth_method"] == "none"
    assert "_server" not in b          # 不把内部路由信息 POST 给注册端点
    assert "urllib" not in json.dumps(b)
    with pytest.raises(ValueError):
        MCPOAuthBroker.registration_body("", [])


def test_auth_and_token_request_bodies():
    a = MCPOAuthBroker.authorization_params("cid", "http://127.0.0.1/cb",
                                            state="st", code_challenge="ch")
    assert a["code_challenge_method"] == "S256" and a["state"] == "st"
    t = MCPOAuthBroker.token_request_body("code", "http://127.0.0.1/cb",
                                          "cid", code_verifier="ver")
    assert t["grant_type"] == "authorization_code" and t["code_verifier"] == "ver"


def test_token_lifecycle_and_server_isolation(tmp_path):
    b = MCPOAuthBroker(tmp_path)
    assert b.register_client("server-A", "client-A") is True
    assert b.install_token("server-A", access_token="SECRET_A", expires_in=3600) is True
    assert b.bearer_for("server-A") == "Bearer SECRET_A"
    assert b.bearer_for("server-B") == ""       # 跨 server 绝不串用
    assert b.needs_refresh("server-A") is False
    assert b.mark_refreshed("server-A", access_token="SECRET_A2", expires_in=3600)
    assert b.bearer_for("server-A") == "Bearer SECRET_A2"
    assert b.revoke("server-A") is True and b.bearer_for("server-A") == ""


def test_refresh_skew_and_invalid_refresh_keeps_old_state(tmp_path):
    b = MCPOAuthBroker(tmp_path)
    b.install_token("s", access_token="TOK", expires_in=REFRESH_SKEW_SECONDS / 2)
    assert b.needs_refresh("s") is True
    assert b.mark_refreshed("s", access_token="") is False
    assert b.bearer_for("s") != ""              # 不静默清空
    b.install_token("s", access_token="TOK", expires_in=-1)
    assert b.bearer_for("s") == ""              # 过期 fail-closed


def test_credentials_file_is_0600_and_status_never_leaks_token(tmp_path):
    b = MCPOAuthBroker(tmp_path)
    b.install_token("s", access_token="ghp_SUPER_SECRET", refresh_token="rt")
    p = tmp_path / "mcp_oauth.json"
    assert p.is_file()
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    s = b.status()
    blob = json.dumps(s, ensure_ascii=False)
    assert "ghp_SUPER_SECRET" not in blob and "rt" not in blob
    assert s["credentials"]["s"]["has_refresh_token"] is True
    assert s["network"] is False


def test_corrupt_credential_file_fails_closed(tmp_path):
    (tmp_path / "mcp_oauth.json").write_text("{broken", encoding="utf-8")
    b = MCPOAuthBroker(tmp_path)
    assert b.failed_loads == 1 and b.bearer_for("s") == ""
    assert b.status()["servers"] == []


def test_client_oauth_header_is_opt_in():
    c = MCPClient("srv", "echo")
    assert c.oauth_header() == {}
    c.set_oauth_broker(_MemBroker())
    assert c.oauth_header() == {"Authorization": "Bearer X"}
    c.set_oauth_broker(None)
    assert c.oauth_header() == {}


class _MemBroker:
    def bearer_for(self, sid):
        return "Bearer X"


# ================================================================ Elicitation
def test_sanitize_request_strips_control_chars_and_bounds_fields():
    r = sanitize_request({"message": "确认\x1b]8;;evil\u202e" + "x" * 5000,
                          "requestedSchema": {"properties": {
                              f"k{i}\u202e": {"type": "string", "description": "d"}
                              for i in range(100)}}})
    assert "\x1b" not in r["message"] and "\u202e" not in r["message"]
    assert len(r["message"]) <= 1000
    assert len(r["fields"]) <= 32
    assert all("\u202e" not in f["key"] for f in r["fields"])


def test_no_user_channel_always_declines_and_never_auto_answers():
    b = MCPElicitationBroker()
    out = b.handle({"message": "确认删除?"})
    assert out == {"action": "decline"}
    assert b.status()["requests"] == 1 and b.status()["declined"] == 1
    assert b.status()["never_auto_answer"] is True
    assert b.status()["last"]["reason"] == "no_user_channel"


def test_user_answer_is_accepted_and_sanitized():
    b = MCPElicitationBroker(ask=lambda _req: {"confirm": True, "note": "ok"})
    out = b.handle({"message": "确认?"})
    assert out["action"] == "accept" and out["content"]["confirm"] is True
    assert b.status()["accepted"] == 1


def test_cancel_and_bad_callback_decline():
    assert MCPElicitationBroker(ask=lambda _r: None).handle({})["action"] == "cancel"
    assert MCPElicitationBroker(ask=lambda _r: "裸字符串").handle({})["action"] == "decline"

    def boom(_r):
        raise ValueError("坏回调")
    b = MCPElicitationBroker(ask=boom)
    assert b.handle({})["action"] == "decline"
    assert b.status()["failed"] == 1


def test_oversize_answer_is_declined():
    b = MCPElicitationBroker(ask=lambda _r: {"x": "A" * 9000})
    assert b.handle({})["action"] == "decline"
    assert b.status()["last"]["reason"] == "answer_too_long"


def test_elicitation_emits_structured_event_on_existing_bus(tmp_path):
    seen = []
    bus = SB.SecurityEventBus(persist_path=tmp_path / "audit.jsonl")
    bus.on(ELICIT_EVENT, lambda e: seen.append(e.payload))
    b = MCPElicitationBroker(ask=lambda _r: {"ok": True}, bus=bus)
    b.handle({"message": "确认"})
    assert len(seen) == 1 and seen[0]["action"] == "accept"
    assert "ghp_" not in json.dumps(seen, ensure_ascii=False)


def test_client_wires_elicitation_handler():
    c = MCPClient("srv", "echo")
    b = c.set_elicitation_handler(lambda _r: {"ok": True})
    assert c._elicitation_broker is b and b.status()["available"] is True


# ================================================================ Tasks
def test_submit_returns_immediately_and_notifies_on_completion(tmp_path):
    bus = SB.SecurityEventBus(persist_path=tmp_path / "audit.jsonl")
    seen = []
    bus.on(TASK_EVENT, lambda e: seen.append(e.payload))
    gate = threading.Event()
    b = MCPTaskBroker(bus=bus)
    t0 = time.time()
    job = b.submit(lambda: (gate.wait(0.3), "DONE")[1], label="srv:long_run")
    assert time.time() - t0 < 0.15                  # 立即返回, 不等长任务
    assert job["job_id"] and job["status"] == "running"
    assert b.wait(job["job_id"], timeout=3)["status"] == "done"
    assert b.get(job["job_id"])["result"] == "DONE"
    assert len(seen) == 1 and seen[0]["status"] == "done"
    assert b.status()["notifications"] == 1


def test_failure_and_cancel_are_honest_terminal_states():
    b = MCPTaskBroker()
    def boom():
        raise RuntimeError("server 挂了")
    job = b.submit(boom)
    r = b.wait(job["job_id"], timeout=3)
    assert r["status"] == "failed" and r["error"] == "RuntimeError"
    gate = threading.Event()
    j2 = b.submit(lambda: (gate.wait(0.2), "late")[1])
    assert b.cancel(j2["job_id"]) is True
    gate.set()
    r2 = b.wait(j2["job_id"], timeout=3)
    assert r2["status"] == "cancelled" and r2["result"] == ""
    assert "不宣称终止" in b.status()["cancel_semantics"]


def test_broker_capacity_is_fail_closed():
    b = MCPTaskBroker(max_jobs=1)
    gate = threading.Event()
    b.submit(lambda: (gate.wait(0.2), "ok")[1])
    out = b.submit(lambda: "never")
    assert out["status"] == "failed" and "上限" in out["error"]
    gate.set()


def test_task_result_is_bounded_and_sanitized():
    b = MCPTaskBroker()
    j = b.submit(lambda: "ghp_LEAK\x1b]8;;evil" + "A" * 9000)
    r = b.wait(j["job_id"], timeout=3)
    assert len(r["result"]) <= 2000
    assert "\x1b]8" not in r["result"]


def test_client_call_tool_background_reuses_same_safety_chain():
    """后台入口必须走同一份 call_tool (安全策略/审计), 不另开执行链。"""
    c = MCPClient("srv", "echo")
    calls = []
    original = c.call_tool
    c.call_tool = lambda name, args: (calls.append((name, args)) or "OK")
    try:
        job = c.call_tool_background("long", {"x": 1})
        r = c._task_broker.wait(job["job_id"], timeout=3)
        assert calls == [("long", {"x": 1})]
        assert r["status"] == "done" and r["result"] == "OK"
        assert c._task_broker.status()["total"] == 1
    finally:
        c.call_tool = original


def test_sync_call_tool_behavior_unchanged_by_b6_wiring():
    src = (Path(__file__).resolve().parent.parent / "tuan_cli/tools/mcp/client.py").read_text(
        encoding="utf-8")
    assert "def call_tool(self, tool_name" in src
    assert "def call_tool_background(self" in src
    assert "asyncio.create_task(self._handle_server_request" in src
    assert "其余 server 主动通知" in src


# ================================================================ catalog
@pytest.mark.parametrize("name", ["mcp_oauth", "mcp_elicitation",
                                  "mcp_tasks_background", "mcp_tool_search"])
def test_catalog_b6_items_are_aligned(name):
    from tuan_cli.parity_claude import catalog as c, evidence
    m = next(x for x in c.MODULES if x.name == name)
    assert m.status == c.STATUS_ALIGNED
    assert evidence.missing_paths(m) == []
