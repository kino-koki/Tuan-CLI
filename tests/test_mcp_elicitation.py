"""B6 mcp_elicitation 协议层通道测试。

验证 MCPClient._read_loop **不再静默丢弃** server 主动发来的 JSON-RPC 请求:
  - elicitation 请求 -> on_elicitation 回调 -> 答案写回 server;
  - 未知方法 -> -32601 method not found 响应 (不悬挂 server);
  - 无回调 -> 回空串 (server 按跳过处理)。

用 tests/fixtures/mcp_elicitation_server.py (纯标准库) 做端到端验证,
不依赖任何外部网络 / 第三方 MCP server。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "mcp_elicitation_server.py"
sys.path.insert(0, str(ROOT))

from tuan_cli.tools.mcp.client import MCPClient  # noqa: E402
from tuan_cli.tools.mcp.plugin import _build_stdio_clients, _ask_mcp_elicitation  # noqa: E402


class FakeConfig:
    def __init__(self, data):
        self.data = data

    def get(self, dotted, default=None):
        node = self.data
        for k in dotted.split("."):
            if not isinstance(node, dict) or k not in node:
                return default
            node = node[k]
        return node


@pytest.fixture
def client():
    c = MCPClient(
        name="elicitation",
        command=sys.executable,
        args=[str(FIXTURE)],
        timeout=6.0,
    )
    c.start()
    yield c
    try:
        c.stop()
    except Exception:
        pass


# ------------------------------------------------------------------ client 端到端

def test_elicitation_request_is_answered(client):
    """server 主动 elicitation 请求 -> 回调 -> 答案写回 -> server 拿到答案。"""
    got = {}
    client.on_elicitation = lambda q, opts, server: (got.update(
        {"q": q, "opts": opts, "server": server}) or "green")
    out = client.call_tool("ask_me", {"question": "pick a color"})
    # server 把答案嵌进 tools/call 结果, 客户端读到 "answer=green"
    assert "answer=green" in out
    assert got["q"] == "pick a color"
    assert got["opts"] == ["red", "green", "blue"]
    assert got["server"] == "elicitation"


def test_elicitation_no_callback_returns_empty(client):
    """无回调: 回空串, server 按「用户跳过」处理 (不悬挂)。"""
    client.on_elicitation = None
    out = client.call_tool("ask_me", {"question": "pick a color"})
    assert "answer=" in out


def test_elicitation_callback_exception_returns_empty(client):
    """回调抛异常: 非致命, 回空串 (server 不卡死)。"""
    def boom(q, opts, server):
        raise RuntimeError("boom")
    client.on_elicitation = boom
    out = client.call_tool("ask_me", {"question": "q"})
    assert "answer=" in out


class _FakeStdin:
    """捕获 write/drain 的假 stdin (仅测试 _send_error 写回路径)。"""
    def __init__(self):
        self.lines = []

    def write(self, data):
        self.lines.append(data.decode("utf-8"))

    async def drain(self):
        return None


class _FakeProc:
    def __init__(self):
        self.stdin = _FakeStdin()


def test_unknown_server_request_gets_method_not_found():
    """未知方法回 -32601, 而非静默丢弃/悬挂。直接驱动 _dispatch_server_request。

    用未启动的 client (不 start/不 stop), 避免与真实子进程 proc 冲突。
    """
    c = MCPClient(name="x", command=sys.executable, args=[], timeout=5.0)
    c._proc = _FakeProc()
    import asyncio

    async def _run():
        await c._dispatch_server_request(
            {"jsonrpc": "2.0", "id": 7, "method": "bogus", "params": {}}, 7)

    asyncio.run(_run())
    sent = c._proc.stdin.lines[-1]
    msg = json.loads(sent)
    assert msg["id"] == 7
    assert msg["error"]["code"] == -32601
    assert "method not found" in msg["error"]["message"]


# ------------------------------------------------------------------ _build_stdio_clients 接线

def test_build_stdio_clients_wires_on_elicitation():
    cfg = FakeConfig({
        "mcp": {
            "enabled": True,
            "timeout": 10.0,
            "servers": [{
                "name": "elicitation",
                "command": sys.executable,
                "args": [str(FIXTURE)],
            }],
        }
    })
    called = {}
    clients = _build_stdio_clients(cfg, multitransport_enabled=False,
                                   on_elicitation=lambda q, o, s: called.update(
                                       {"q": q, "s": s}) or "x")
    assert len(clients) == 1
    c = clients[0]
    try:
        c.start()
        out = c.call_tool("ask_me", {"question": "color?"})
        assert "answer=x" in out
        assert called["q"] == "color?"
        assert called["s"] == "elicitation"
    finally:
        try:
            c.stop()
        except Exception:
            pass


# ------------------------------------------------------------------ _ask_mcp_elicitation 终端兜底

def test_ask_mcp_elicitation_headless_returns_empty(monkeypatch):
    """非交互终端: 回空串, 不阻塞 (不 print/input)。"""
    import io
    fake_stdin = io.StringIO("")
    fake_stdout = io.StringIO("")
    monkeypatch.setattr(sys, "stdin", type("_S", (), {"isatty": lambda self: False})())
    monkeypatch.setattr(sys, "stdout", type("_S", (), {"isatty": lambda self: False})())
    assert _ask_mcp_elicitation("q", ["a", "b"]) == ""
