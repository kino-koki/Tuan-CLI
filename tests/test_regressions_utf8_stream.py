"""继续完善轮: 流式 UTF-8 跨 chunk 截断 / 400 自愈重试失控。

两条都直接命中原始诉求:
  - "模型输出不反 TUI": 中文/emoji 落在 4096 字节 chunk 边界时被替换成 U+FFFD,
    TUI 里随机出现乱码方块;
  - "模型调用总是失败": 400 自愈 ``body.pop(field)`` 无白名单无上限, 核心字段
    可能被剔掉后重发残缺请求甚至反复循环。
"""
from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

from tuan_cli import _http, _openai_sdk


class _ChunkStream:
    def __init__(self, chunks):
        self._chunks = list(chunks)

    def read(self, n=None):
        return self._chunks.pop(0) if self._chunks else b""


def _lines(chunks):
    return list(_http.Response(200, [], stream=_ChunkStream(chunks)).iter_lines())


# ============================================================ 1) 增量 UTF-8 解码
@pytest.mark.parametrize("cut", [4094, 4095, 4096, 4097])
def test_multibyte_char_survives_chunk_boundary(cut):
    """中文 3 字节 / emoji 4 字节落在任意 chunk 边界都不得变成 U+FFFD。"""
    payload = ("a" * (cut - 1) + "中" + "😀" + "尾" + "\n").encode("utf-8")
    chunks = [payload[:cut], payload[cut:cut + 3], payload[cut + 3:]]
    out = _lines(chunks)
    assert len(out) == 1, out
    assert "中" in out[0] and "😀" in out[0] and "尾" in out[0], repr(out[0][-20:])
    assert "\ufffd" not in out[0], "chunk 边界截断了多字节字符"


def test_sse_chinese_tokens_across_many_chunks():
    """逐 token 的 SSE 流, 每个 chunk 只有几字节 (最贴近真实模型输出)。"""
    frame = ("data: " + json.dumps({"choices": [{"delta": {"content": "你好，世界🌍"}}]},
                                   ensure_ascii=False) + "\n\n").encode("utf-8")
    chunks = [frame[i:i + 2] for i in range(0, len(frame), 2)]
    lines = _lines(chunks)
    joined = "\n".join(lines)
    assert "你好，世界🌍" in joined, joined
    assert "\ufffd" not in joined


def test_half_line_plus_half_char_combined():
    """同时跨 chunk 切断一行和多字节字符 (最恶劣的边界组合)。"""
    payload = ("x" * 4094 + "中" + "y" * 20 + "\n" + "尾行\n").encode("utf-8")
    out = _lines([payload[:4096], payload[4096:4099], payload[4099:]])
    assert "\ufffd" not in "\n".join(out)
    assert any("中" in l for l in out)
    assert out[-1] == "尾行", out


def test_incomplete_tail_flushed_as_replacement():
    """流末尾残缺的多字节序列由 final=True 冲刷, 不静默丢字节。"""
    out = _lines([b"abc\xe4\xb8"])
    assert out == ["abc\ufffd"], out


def test_ascii_and_crlf_unaffected():
    out = _lines([b"data: 1\r\n\r\ndata: 2\r\n"])
    assert out == ["data: 1", "", "data: 2"], out


# ============================================================ 2) 400 自愈重试
class _FakeResp:
    def __init__(self, status, payload):
        self.status_code = status
        self.is_success = 200 <= status < 300
        self._payload = payload

    @property
    def text(self):
        return json.dumps(self._payload, ensure_ascii=False)

    def json(self):
        return self._payload

    def iter_lines(self):
        return iter(())


class _FakeHttp:
    """记录每次 stream() 的 body; 按队列返回 400 或成功。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.bodies = []

    @contextmanager
    def stream(self, method, url, *, json=None, headers=None, timeout=None):
        self.bodies.append(dict(json or {}))
        yield self.responses.pop(0)


class _FakeClient:
    def __init__(self, http):
        self._http = http
        self._timeout = None

    def _endpoint(self, p):
        return "https://example.com/v1" + p

    def _headers(self, stream):
        return {"Accept": "text/event-stream" if stream else "application/json"}


def _err(field):
    return {"error": {"message": f"Unrecognized request argument: {field}"}}


def _completions(responses):
    return _openai_sdk._Completions(_FakeClient(_FakeHttp(responses)))


def test_drops_only_whitelisted_field_then_succeeds():
    http = _completions([
        _FakeResp(400, _err("stream_options")),
        _FakeResp(200, {}),
    ])._client._http
    c = _openai_sdk._Completions(_FakeClient(http))
    list(c._stream({"model": "m", "messages": [{"role": "user", "content": "hi"}],
                    "stream_options": {"include_usage": True}}))
    assert len(http.bodies) == 2
    assert "stream_options" in http.bodies[0]
    assert "stream_options" not in http.bodies[1]
    assert http.bodies[1]["model"] == "m" and "messages" in http.bodies[1]


def test_core_field_is_never_dropped():
    http = _completions([_FakeResp(400, _err("model"))])._client._http
    c = _openai_sdk._Completions(_FakeClient(http))
    with pytest.raises(_openai_sdk.OpenAIError, match="HTTP 400"):
        list(c._stream({"model": "m", "messages": []}))
    assert len(http.bodies) == 1, "核心字段不得触发重试"
    assert http.bodies[0]["model"] == "m"


def test_messages_field_is_never_dropped():
    http = _completions([_FakeResp(400, _err("messages"))])._client._http
    c = _openai_sdk._Completions(_FakeClient(http))
    with pytest.raises(_openai_sdk.OpenAIError):
        list(c._stream({"model": "m", "messages": [{"role": "user"}]}))
    assert len(http.bodies) == 1


def test_retry_bounded_by_max():
    """连续 400 提不同扩展字段时, 重试不得超过 _MAX_FIELD_RETRIES。"""
    fields = ["stream_options", "temperature", "top_p", "seed", "n", "user"]
    responses = [_FakeResp(400, _err(f)) for f in fields]
    http = _completions(responses)._client._http
    c = _openai_sdk._Completions(_FakeClient(http))
    body = {"model": "m", "messages": [],
            **{f: 1 for f in fields}}
    with pytest.raises(_openai_sdk.OpenAIError):
        list(c._stream(body))
    assert len(http.bodies) == _openai_sdk._MAX_FIELD_RETRIES + 1, http.bodies
    assert http.bodies[-1]["model"] == "m", "核心字段始终保留"


def test_non_400_error_not_retried():
    http = _completions([_FakeResp(429, _err("temperature"))])._client._http
    c = _openai_sdk._Completions(_FakeClient(http))
    with pytest.raises(_openai_sdk.OpenAIError, match="HTTP 429"):
        list(c._stream({"model": "m", "messages": [], "temperature": 0.5}))
    assert len(http.bodies) == 1


def test_droppable_set_excludes_core_fields():
    assert not ({"model", "messages", "stream"} &
                _openai_sdk._DROPPABLE_FIELDS)
    assert "stream_options" in _openai_sdk._DROPPABLE_FIELDS
