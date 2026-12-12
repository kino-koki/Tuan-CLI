# -*- coding: utf-8 -*-
"""runtime/mcp/client_http._parse_response 单测 (阶段 16 深度补齐)。

锁定的语义:
  - application/json 但 body 含 "data:" 子串 → 必须走 JSON 分支, 不得误判 SSE
    (旧实现裸子串判断, 把合法 JSON 聚合后 json.loads 失败 → 静默 None, 丢数据);
  - 显式 text/event-stream → SSE 分支, 聚合 data: 行解析;
  - 以 event:/data: 开头的 body (无 content-type 声明) → SSE 分支;
  - 非法 JSON 且非 SSE → McpError (fail-closed)。
"""
from __future__ import annotations

import pytest

from tuan_cli.runtime.mcp.client_http import HttpMcpClient
from tuan_cli.runtime.mcp.errors import McpError


class _Resp:
    def __init__(self, text: str, content_type: str = "application/json"):
        self._text = text
        self._ct = content_type

    @property
    def headers(self):
        return {"content-type": self._ct}

    @property
    def text(self) -> str:
        return self._text

    def raise_for_status(self) -> None:
        pass

    def json(self):
        import json
        return json.loads(self._text)


def test_json_body_with_data_substring_parses_as_json():
    """合法 JSON body 含 'data:' 子串, 必须解析为 JSON (回归: 曾静默返回 None)。"""
    body = '{"id":1,"result":{"message":"please see data: here"}}'
    out = HttpMcpClient._parse_response(_Resp(body, "application/json"))
    assert out == {"id": 1, "result": {"message": "please see data: here"}}


def test_plain_json_still_parses():
    out = HttpMcpClient._parse_response(_Resp('{"id":1,"result":{"value":"x"}}'))
    assert out == {"id": 1, "result": {"value": "x"}}


def test_explicit_event_stream_parses_data_lines():
    body = "event: message\ndata: {\"id\":1,\"result\":{\"ok\":true}}\n\n"
    out = HttpMcpClient._parse_response(_Resp(body, "text/event-stream"))
    assert out == {"id": 1, "result": {"ok": True}}


def test_body_starting_with_data_line_is_sse():
    # 无 content-type 声明, 但 body 以 data: 开头 → SSE 分支。
    body = 'data: {"id":1,"result":{"ok":true}}\n\n'
    out = HttpMcpClient._parse_response(_Resp(body, "text/plain"))
    assert out == {"id": 1, "result": {"ok": True}}


def test_invalid_json_non_sse_raises():
    with pytest.raises(McpError):
        HttpMcpClient._parse_response(_Resp("{not json", "application/json"))
