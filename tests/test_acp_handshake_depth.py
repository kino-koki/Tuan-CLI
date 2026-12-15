# -*- coding: utf-8 -*-
"""ACP 两套 server 的"反向 RPC 可能永久挂死"深度回归。

旧实现:
- tuan_cli/acp/server.py 的 _confirm 用 ev.wait() 无超时; _handle_update 对
  任何 update 类型/错 toolCallId 都回 {} 成功 —— IDE 丢回执时 agent 线程挂死,
  客户端却以为权限已受理。
- tuan_cli/runtime/acp/server.py 的 request_permission / elicitation_create
  直接 await fut, 无超时; serve() 退出也不释放悬挂 future。

本测试只认真实返回值、写出帧与统计证据, 不依赖真实 LLM / IDE。
"""
from __future__ import annotations

import asyncio
import io
import json
import threading
import time

import pytest

from tuan_cli.acp.server import AcpServer as SimpleAcpServer
from tuan_cli.runtime.acp.server import AcpServer as FullAcpServer


class _Writer:
    def __init__(self):
        self.lines: list[str] = []

    def write(self, s):
        self.lines.append(s)

    def flush(self):
        pass

    def messages(self):
        return [json.loads(x) for x in self.lines if x.strip()]


def _simple(timeout=300.0):
    w = _Writer()
    srv = SimpleAcpServer(
        agent_provider=lambda c: None,
        agent_info={"name": "t", "version": "0"},
        model="m", model_info={"id": "m"},
        permission_timeout=timeout,
    )
    srv._writer = w
    return srv, w


def _wait_pending(srv, attr="_pending_perm", tries=200):
    for _ in range(tries):
        if getattr(srv, attr):
            return True
        time.sleep(0.005)
    return False


# ============================================================ 简版 ACP
def test_confirm_timeout_denies_and_leaves_evidence():
    srv, w = _simple(timeout=0.05)
    out = {}

    def waiter():
        out["ok"] = srv._confirm("run?")

    th = threading.Thread(target=waiter, daemon=True)
    th.start()
    assert _wait_pending(srv)
    th.join(timeout=2)
    assert not th.is_alive(), "超时后线程不应仍挂死"
    assert out["ok"] is False
    s = srv.permission_stats()
    assert s["requests"] == 1 and s["timeouts"] == 1 and s["answered"] == 0
    assert any(m.get("params", {}).get("type") == "permission_update"
               and m["params"].get("decision") == "timeout"
               for m in w.messages())
    assert not srv._pending_perm


def test_unknown_update_type_returns_error_not_fake_success():
    srv, w = _simple()
    srv._handle_update({"type": "command", "command": "/plan"}, req_id=7)
    resp = [m for m in w.messages() if m.get("id") == 7][0]
    assert "error" in resp and resp["error"]["code"] == -32602
    assert "result" not in resp


def test_missing_tool_call_id_returns_error():
    srv, w = _simple()
    srv._handle_update({"type": "permission_response", "decision": "approved"}, req_id=8)
    resp = [m for m in w.messages() if m.get("id") == 8][0]
    assert resp["error"]["code"] == -32602


def test_unmatched_tool_call_id_reports_error_and_keeps_pending():
    srv, w = _simple(timeout=2.0)
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("ok", srv._confirm("q")),
                          daemon=True)
    th.start()
    assert _wait_pending(srv)
    srv._handle_update(
        {"type": "permission_response", "toolCallId": "no-such-id",
         "decision": "approved"}, req_id=9)
    resp = [m for m in w.messages() if m.get("id") == 9][0]
    assert "error" in resp and "No pending permission" in resp["error"]["message"]
    assert srv.permission_stats()["unmatched"] == 1
    assert srv._pending_perm, "错回执不能把真正的 pending 消费掉"
    tid = next(iter(srv._pending_perm))
    srv._handle_update(
        {"type": "permission_response", "toolCallId": tid,
         "decision": "approved"}, req_id=10)
    th.join(timeout=2)
    assert out["ok"] is True
    assert srv.permission_stats()["answered"] == 1


def test_invalid_decision_is_conservatively_denied():
    srv, w = _simple(timeout=2.0)
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("ok", srv._confirm("q")),
                          daemon=True)
    th.start()
    assert _wait_pending(srv)
    tid = next(iter(srv._pending_perm))
    srv._handle_update(
        {"type": "permission_response", "toolCallId": tid,
         "decision": "approved_but_typo"}, req_id=11)
    th.join(timeout=2)
    assert out["ok"] is False
    assert srv.permission_stats()["invalid_decision"] == 1
    assert any(m.get("params", {}).get("decision") == "denied"
               for m in w.messages())


def test_duplicate_response_is_unmatched():
    srv, w = _simple(timeout=1.0)
    th = threading.Thread(target=lambda: srv._confirm("q"), daemon=True)
    th.start()
    assert _wait_pending(srv)
    tid = next(iter(srv._pending_perm))
    payload = {"type": "permission_response", "toolCallId": tid,
               "decision": "approved"}
    srv._handle_update(payload, req_id=12)
    th.join(timeout=2)
    srv._handle_update(payload, req_id=13)
    assert srv.permission_stats()["unmatched"] == 1
    assert [m for m in w.messages() if m.get("id") == 13][0].get("error")


def test_cancel_releases_pending_confirm():
    srv, w = _simple(timeout=30.0)
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("ok", srv._confirm("q")),
                          daemon=True)
    th.start()
    assert _wait_pending(srv)
    srv._handle_cancel({}, req_id=14)
    th.join(timeout=2)
    assert not th.is_alive()
    assert out["ok"] is False
    assert srv.permission_stats()["released"] == 1
    assert [m for m in w.messages() if m.get("id") == 14][0]["result"] == {"released": 1}
    assert any(m.get("params", {}).get("decision") == "cancelled"
               for m in w.messages())


def test_serve_eof_releases_pending():
    srv, w = _simple(timeout=30.0)
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("ok", srv._confirm("q")),
                          daemon=True)
    th.start()
    assert _wait_pending(srv)
    srv.serve(io.StringIO(""), w)
    th.join(timeout=2)
    assert not th.is_alive()
    assert out["ok"] is False
    assert srv.permission_stats()["released"] == 1


def test_permission_stats_shape():
    srv, _ = _simple()
    s = srv.permission_stats()
    assert set(s) == {"requests", "answered", "timeouts", "unmatched",
                      "invalid_decision", "released"}
    assert all(v == 0 for v in s.values())


# ============================================================ 完整版 runtime ACP
def _full(timeout=300.0):
    w = _Writer()
    srv = FullAcpServer(agent_provider=object(), rpc_timeout=timeout)
    srv._writer = w
    return srv, w


def test_request_permission_timeout_sends_cancel_and_raises():
    srv, w = _full(timeout=0.05)

    async def go():
        with pytest.raises(RuntimeError, match="timed out"):
            await srv.request_permission(
                session_id="s1", options=[], tool_call={"name": "shell"})

    asyncio.run(go())
    assert srv.rpc_stats()["timeouts"] == 1
    assert srv.rpc_stats()["pending"] == 0
    assert any(m.get("method") == "$/cancel_request" for m in w.messages())
    # 反向请求确实发出过
    assert any(m.get("method") == "session/request_permission" for m in w.messages())


def test_elicitation_timeout_sends_cancel_and_raises():
    srv, w = _full(timeout=0.05)

    async def go():
        with pytest.raises(RuntimeError, match="timed out"):
            await srv.elicitation_create(session_id="s2", message="选一个", options=[])

    asyncio.run(go())
    assert srv.rpc_stats()["timeouts"] == 1
    assert any(m.get("method") == "$/cancel_request" for m in w.messages())
    assert any(m.get("method") == "elicitation/create" for m in w.messages())


def test_request_permission_normal_response_still_works():
    srv, w = _full(timeout=2.0)

    async def go():
        task = asyncio.ensure_future(srv.request_permission(
            session_id="s1", options=[], tool_call={}))
        await asyncio.sleep(0)  # 让请求写出并登记 pending
        assert len(srv._pending) == 1
        rid = next(iter(srv._pending))
        srv._pending[rid].set_result(
            {"jsonrpc": "2.0", "id": rid, "result": {"outcome": "selected"}})
        return await task

    assert asyncio.run(go()) == {"outcome": "selected"}
    assert srv.rpc_stats()["timeouts"] == 0
    assert srv.rpc_stats()["pending"] == 0
    assert not srv._pending_sessions


def test_session_cancel_releases_only_that_session():
    srv, w = _full(timeout=30.0)

    async def go():
        t1 = asyncio.ensure_future(srv.request_permission(
            session_id="sA", options=[], tool_call={}))
        t2 = asyncio.ensure_future(srv.elicitation_create(
            session_id="sB", message="m", options=[]))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert len(srv._pending) == 2
        srv._h_session_cancel({"sessionId": "sA"})
        with pytest.raises(RuntimeError):
            await t1
        assert len(srv._pending) == 1
        assert srv.rpc_stats()["released"] == 1
        srv._release_all_pending("server_exit")
        with pytest.raises(RuntimeError):
            await t2
        assert srv.rpc_stats()["released"] == 2
        assert srv.rpc_stats()["pending"] == 0

    asyncio.run(go())


def test_cancel_request_notification_clears_session_index():
    srv, w = _full(timeout=30.0)

    async def go():
        t = asyncio.ensure_future(srv.request_permission(
            session_id="sX", options=[], tool_call={}))
        await asyncio.sleep(0)
        rid = next(iter(srv._pending))
        srv._h_cancel_request({"requestId": rid})
        with pytest.raises(RuntimeError):
            await t
        assert rid not in srv._pending
        assert rid not in srv._pending_sessions

    asyncio.run(go())


def test_serve_eof_releases_all_pending_futures():
    srv, w = _full(timeout=30.0)

    async def go():
        # 先起一个悬挂的反向 RPC, 再让 serve 读到 EOF
        task = asyncio.ensure_future(srv.request_permission(
            session_id="s1", options=[], tool_call={}))
        await asyncio.sleep(0)
        assert len(srv._pending) == 1
        await srv.serve(io.StringIO(""), w)
        with pytest.raises(RuntimeError):
            await task
        assert srv.rpc_stats()["pending"] == 0
        assert srv.rpc_stats()["released"] == 1

    asyncio.run(go())


def test_rpc_stats_shape():
    srv, _ = _full()
    assert srv.rpc_stats() == {"timeouts": 0, "released": 0, "pending": 0}
