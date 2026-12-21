"""MCP HTTP 客户端 —— 通过 JSON-RPC over HTTP 与远端 MCP server 通信。

用 httpx 实现，不依赖官方 ``mcp`` SDK：
- 请求：POST ``application/json``，body 为 JSON-RPC 信封；``Accept`` 同时声明
  ``application/json, text/event-stream`` 以兼容 Streamable HTTP。
- 响应：JSON 直接解析；``text/event-stream`` 取 ``data:`` 行聚合为 JSON。
- 会话：捕获响应头 ``Mcp-Session-Id`` 并在后续请求回传。
- 鉴权：``bearerTokenEnvVar`` 注入 ``Authorization: Bearer <token>``。
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Callable, Dict, List, Optional

from ... import _http as httpx  # 零依赖传输层 (stdlib 实现 httpx 表面)
from .config import build_remote_headers
from .errors import (McpConnectionError, McpError, McpMalformedResultError,
                     McpTimeoutError)
from .types import (
    MCPClient,
    MCPContentBlock,
    MCPToolDefinition,
    MCPToolResult,
    UnexpectedCloseReason,
)
import logging
log = logging.getLogger(__name__)



def _cfg(config: Any, key: str, default: Any = None) -> Any:
    if isinstance(config, dict):
        return config.get(key, default)
    return getattr(config, key, default)


class HttpMcpClient:
    """经 Streamable HTTP 与 MCP server 通信的客户端（对应 ``HttpMcpClient``）。"""

    CLIENT_NAME = "tuan_cli"
    CLIENT_VERSION = "0.4"
    PROTOCOL_VERSION = "2024-11-05"

    def __init__(
        self,
        config: Any,
        *,
        startup_timeout_ms: int = 30_000,
        tool_timeout_ms: Optional[int] = None,
        env_lookup: Optional[Callable[[str], str]] = None,
        client_name: Optional[str] = None,
        client_version: Optional[str] = None,
    ) -> None:
        self._url = str(_cfg(config, "url"))
        self.startup_timeout = (startup_timeout_ms or 30_000) / 1000.0
        self.tool_timeout = (tool_timeout_ms / 1000.0) if tool_timeout_ms else 30.0
        self._env_lookup = env_lookup or (lambda n: os.environ.get(n) or "")
        self._headers = build_remote_headers(config, self._env_lookup) or {}
        self._client_name = client_name or self.CLIENT_NAME
        self._client_version = client_version or self.CLIENT_VERSION
        self._req_id = 0
        self._session_id: Optional[str] = None
        self._closed = False
        self._ready = False
        self._last_error: Optional[BaseException] = None
        self._unexpected_close_listener: Optional[Callable[[UnexpectedCloseReason], None]] = None
        self._client = httpx.AsyncClient(timeout=self.tool_timeout)

    # ------------------------------------------------------------- 生命周期

    async def connect(self) -> None:
        if self._closed:
            raise McpError("MCP HTTP client is closed")
        if self._ready:
            return
        try:
            await asyncio_wait_for_optional(
                self._rpc(
                    "initialize",
                    {
                        "protocolVersion": self.PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": self._client_name, "version": self._client_version},
                    },
                ),
                self.startup_timeout,
            )
        except McpTimeoutError:
            raise
        except Exception as exc:
            raise McpError(f"MCP HTTP 握手失败: {exc}") from exc
        await self._rpc_notify("notifications/initialized", {})
        self._ready = True

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._ready:
            try:
                await self._rpc("shutdown", {})
            except Exception as exc:
                log.warning("HttpMcpClient.close(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            try:
                await self._rpc_notify("exit", {})
            except Exception as exc:
                log.warning("HttpMcpClient.close(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        try:
            await self._client.aclose()
        except Exception as exc:
            log.warning("HttpMcpClient.close(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    # ------------------------------------------------------------- MCP 接口

    async def list_tools(self) -> list[MCPToolDefinition]:
        result = await self._rpc("tools/list", {})
        raw = (result or {}).get("tools", []) if isinstance(result, dict) else []
        out: list[MCPToolDefinition] = []
        for t in raw:
            if not isinstance(t, dict):
                continue
            out.append(
                MCPToolDefinition(
                    name=t.get("name", ""),
                    description=t.get("description", "") or "",
                    inputSchema=t.get("inputSchema", {}) or {},
                )
            )
        return out

    async def call_tool(
        self,
        name: str,
        args: dict[str, Any],
        signal: Any = None,
    ) -> MCPToolResult:
        params = {"name": name, "arguments": args or {}}
        try:
            result = await self._rpc("tools/call", params)
        except asyncio.TimeoutError:
            raise McpTimeoutError(f"MCP call_tool 超时: {name}")
        if not isinstance(result, dict):
            result = {}
        content = result.get("content", []) or []
        if not isinstance(content, list):
            raise McpMalformedResultError("MCP tools/call content must be a list")
        blocks = [MCPContentBlock.from_dict(b) for b in content]
        return MCPToolResult(
            content=blocks,
            isError=bool(result.get("isError", False)),
            structuredContent=result.get("structuredContent"),
            meta=result.get("_meta") if isinstance(result.get("_meta"), dict) else None,
        )

    async def ping(self) -> None:
        try:
            await self._rpc("ping", {})
        except asyncio.TimeoutError:
            raise McpTimeoutError("MCP ping 超时")

    def on_unexpected_close(self, listener: Callable[[UnexpectedCloseReason], None]) -> None:
        self._unexpected_close_listener = listener

    # ------------------------------------------------------------- 传输

    async def _rpc(self, method: str, params: dict[str, Any]) -> Any:
        self._req_id += 1
        rid = self._req_id
        body = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
        envelope = await self._post(body)
        # JSON-RPC 2.0: 响应是信封 {"jsonrpc","id","result"|"error"}。
        # 这里解包出 result, 与 stdio MCPClient 的读循环语义对齐
        # (stdio 端 fut.set_result(msg.get("result")) 同样只回传 result 段)。
        # 此前直接返回整个信封, 导致 list_tools/call_tool 取到空 payload。
        if isinstance(envelope, dict):
            if envelope.get("error") is not None:
                err = envelope["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                raise McpError(f"MCP 远程错误: {msg}")
            return envelope.get("result")
        return envelope

    async def _rpc_notify(self, method: str, params: dict[str, Any]) -> None:
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        try:
            await self._post(body, expect_response=False)
        except Exception as exc:
            log.warning("HttpMcpClient._rpc_notify(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    async def _post(self, body: dict[str, Any], expect_response: bool = True) -> Any:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        headers.update(self._headers)
        try:
            resp = await self._client.post(
                self._url, content=json.dumps(body, ensure_ascii=False), headers=headers
            )
        except httpx.HTTPError as exc:
            self._last_error = exc
            raise McpConnectionError(f"MCP HTTP 请求失败: {exc}") from exc
        if "Mcp-Session-Id" in resp.headers:
            self._session_id = resp.headers["Mcp-Session-Id"]
        if expect_response:
            return self._parse_response(resp)
        return None

    @staticmethod
    def _parse_response(resp: httpx.Response) -> Any:
        resp.raise_for_status()
        ct = resp.headers.get("content-type") or ""
        text = resp.text
        # 判定是否 SSE: 优先看 Content-Type 显式声明 text/event-stream;
        # 否则退回"body 以 SSE 字段行开头"的精确形态判断 (旧实现用裸子串
        # ``"data:" in text``, 会把含 "data:" 子串的合法 JSON body 误判为 SSE,
        # 结果 data 行聚合后 json.loads 失败 → 静默返回 None, 数据丢失)。
        is_sse = "text/event-stream" in ct
        if not is_sse:
            stripped = text.lstrip()
            is_sse = stripped.startswith("event:") or stripped.startswith("data:")
        if is_sse:
            data_parts: list[str] = []
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("data:"):
                    data_parts.append(line[len("data:") :].strip())
            combined = "\n".join(data_parts)
            if not combined:
                return None
            try:
                return json.loads(combined)
            except json.JSONDecodeError:
                return None
        try:
            return resp.json()
        except json.JSONDecodeError as exc:
            raise McpError(f"MCP HTTP 响应不是合法 JSON: {exc}") from exc


def asyncio_wait_for_optional(coro: Any, timeout: Optional[float]) -> Any:
    import asyncio

    if timeout is None:
        return coro
    return asyncio.wait_for(coro, timeout)
