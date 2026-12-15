# -*- coding: utf-8 -*-
"""MCP 畸形结果分类: 从恒 False 的死分类变成可判定、可追溯的真实类型。

旧 ``is_mcp_malformed_result_error`` 直接 return False 且全仓无调用点;
``result_to_output`` 也不校验 result 形状, 畸形值会被静默折叠成"空输出"。
本测试锁定分类语义、形状校验与"不误触重连"三件事。
"""
from __future__ import annotations

import pytest

from tuan_cli.runtime.mcp.errors import (
    McpConnectionError,
    McpMalformedResultError,
    McpTransportError,
    is_mcp_connection_closed_error,
    is_mcp_malformed_result_error,
    is_mcp_transport_failure,
)
from tuan_cli.runtime.mcp.output import result_to_output
from tuan_cli.runtime.mcp.types import MCPContentBlock, MCPToolResult


def test_classification_is_real():
    err = McpMalformedResultError("bad shape")
    assert err.code == "mcp.malformed_result"
    assert is_mcp_malformed_result_error(err)
    assert not is_mcp_malformed_result_error(McpConnectionError())
    assert not is_mcp_malformed_result_error(RuntimeError("bad shape"))
    assert not is_mcp_malformed_result_error(None)


def test_malformed_result_is_not_a_transport_failure():
    """畸形结果不能被当成断线重连 (否则会对同一畸形响应重试一次)。"""
    err = McpMalformedResultError("bad shape")
    assert not is_mcp_transport_failure(err)
    assert not is_mcp_connection_closed_error(err)
    assert is_mcp_transport_failure(McpConnectionError())
    assert is_mcp_transport_failure(McpTransportError())


@pytest.mark.parametrize("bad", [
    None, {}, "text", 42,
    MCPToolResult(content="oops"),              # type: ignore[arg-type]
    MCPToolResult(content=[{"type": "text"}]),   # type: ignore[list-item]
    MCPToolResult(content=[], isError="false"),  # type: ignore[arg-type]
    MCPToolResult(content=[], meta=["bad"]),     # type: ignore[arg-type]
])
def test_result_to_output_rejects_malformed(bad):
    with pytest.raises(McpMalformedResultError):
        result_to_output(bad, "srv.tool")  # type: ignore[arg-type]


def test_result_to_output_still_accepts_valid():
    res = MCPToolResult(content=[MCPContentBlock(type="text", text="hello")],
                        isError=False, meta={"a": 1})
    out = result_to_output(res, "srv.tool")
    assert out["output"] == "hello" or "hello" in str(out["output"])
    assert out["is_error"] is False


def test_retry_after_reconnect_does_not_retry_malformed_result():
    import asyncio
    from tuan_cli.runtime.mcp import tool as tool_mod

    called = {"reconnect": 0}

    async def reconnect(signal):
        called["reconnect"] += 1
        return object()

    class Client:
        async def ping(self):
            raise AssertionError("不该探活")

        async def call_tool(self, *a, **k):
            raise AssertionError("不该重发")

    class Ctx:
        signal = None

    async def go():
        with pytest.raises(McpMalformedResultError):
            await tool_mod._retry_after_reconnect(
                McpMalformedResultError("bad"), Client(), "t", {}, Ctx(),
                {"reconnect": reconnect})
        assert called["reconnect"] == 0

    asyncio.run(go())


def test_http_client_rejects_non_list_content(monkeypatch):
    import asyncio
    from tuan_cli.runtime.mcp.client_http import HttpMcpClient

    cli = HttpMcpClient.__new__(HttpMcpClient)

    async def fake_rpc(method, params):
        return {"content": "not-a-list"}

    monkeypatch.setattr(cli, "_rpc", fake_rpc)

    async def go():
        with pytest.raises(McpMalformedResultError, match="must be a list"):
            await cli.call_tool("t", {}, None)

    asyncio.run(go())


def test_stdio_client_rejects_non_list_content(monkeypatch):
    import asyncio
    from tuan_cli.runtime.mcp.client_stdio import StdioMcpClient

    cli = StdioMcpClient.__new__(StdioMcpClient)
    cli.tool_timeout = 5.0

    async def fake_request(method, params):
        return {"content": {"oops": 1}}

    monkeypatch.setattr(cli, "_request", fake_request)

    async def go():
        with pytest.raises(McpMalformedResultError, match="must be a list"):
            await cli.call_tool("t", {}, None)

    asyncio.run(go())
