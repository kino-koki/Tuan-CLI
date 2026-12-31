"""继续完善轮: SSE 流中错误 / 推理分片刷屏吞字 / 流式 content 解码。

三条都命中原始诉求里"最难排查"的那类失败:
  - 兼容网关在流中间用 ``event: error`` 报错, 旧实现 yield 空 chunk 静默吞掉;
  - 通用 _run_turn 路径的 on_reason 走 TuiUI.reason → append_log 逐 token 刷屏,
    且 _is_duplicate_event 把连续相同 token 当重复丢掉 (思考内容缺字);
  - 400 流式响应的 .text 不按 Content-Encoding 解码, gzip 时自愈正则匹配不上。
"""
from __future__ import annotations

import gzip
import json

import pytest

from tuan_cli import _http, _openai_sdk
from tuan_cli.ui.tui_bridge import TuiUI


def _sse(lines):
    return list(_openai_sdk._iter_sse_completions(iter(lines)))


def _chunk(content):
    return "data: " + json.dumps({"choices": [{"delta": {"content": content}}]},
                                 ensure_ascii=False)


# ============================================================ A) SSE 流中错误
def test_sse_event_error_raises_with_server_reason():
    lines = [
        _chunk("开头"),
        "event: error",
        'data: {"error":{"message":"上游配额已耗尽","code":"quota"}}',
        "",
        _chunk("不该出现"),
        "",
    ]
    with pytest.raises(_openai_sdk.OpenAIError, match="上游配额已耗尽"):
        _sse(lines)


def test_sse_data_with_error_field_raises_even_without_event_line():
    """不少网关只发 data: {"error":...}, 不带 event: 行。"""
    with pytest.raises(_openai_sdk.OpenAIError, match="rate limit"):
        _sse(['data: {"error":{"message":"rate limit exceeded"}}', ""])


def test_sse_error_variants_of_reason_extraction():
    for payload, expected in [
        ('{"error":"boom"}', "boom"),
        ('{"message":"plain msg"}', "plain msg"),
        ('{"detail":"d"}', "d"),
        ("not json at all", "not json at all"),
    ]:
        with pytest.raises(_openai_sdk.OpenAIError, match=expected):
            _sse(["event: error", "data: " + payload, ""])


def test_sse_error_in_unterminated_last_frame():
    with pytest.raises(_openai_sdk.OpenAIError, match="末尾错误"):
        _sse(['event: error', 'data: {"error":{"message":"末尾错误"}}'])


def test_sse_error_event_with_non_json_payload():
    with pytest.raises(_openai_sdk.OpenAIError, match="网关崩了"):
        _sse(["event: error", "data: 网关崩了", ""])


def test_sse_normal_event_message_not_mistaken_for_error():
    out = _sse(["event: message", _chunk("正常"), "", "data: [DONE]", ""])
    assert len(out) == 1
    assert out[0].choices[0].delta.content == "正常"


def test_sse_done_still_terminates_and_ignores_rest():
    out = _sse([_chunk("A"), "", "data: [DONE]", "", _chunk("B"), ""])
    assert [c.choices[0].delta.content for c in out] == ["A"]


def test_sse_multiline_data_and_id_retry_ignored():
    """SSE 多行 data 用 \\n 连接; id/retry/: 心跳等字段按规范忽略。"""
    out = _sse([
        ": heartbeat",
        "id: 42",
        "retry: 1000",
        'data: {"choices":[{"delta":{"content":"一"}}],',
        'data: "usage":null}',
        "",
    ])
    assert len(out) == 1
    assert out[0].choices[0].delta.content == "一"


def test_sse_error_frame_does_not_leak_into_next_frame():
    """event: 类型只在当前帧生效, 不跨空帧留存。"""
    out = _sse(["event: message", _chunk("A"), "", _chunk("B"), ""])
    assert len(out) == 2
    assert out[1].choices[0].delta.content == "B"


def test_sse_non_json_heartbeat_frame_ignored():
    a = _sse(["data: ping", "", _chunk("好"), ""])
    b = _sse([_chunk("好"), ""])
    assert [c.choices[0].delta.content for c in a] == \
           [c.choices[0].delta.content for c in b] == ["好"]


# ============================================================ B) TuiUI.reason
class _FakeTui:
    def __init__(self, with_reason=True):
        self.reason_chunks = []
        self.logs = []
        if with_reason:
            self.stream_reason = self.reason_chunks.append

    def append_log(self, text, cls=None):
        self.logs.append(text)


def test_tuiui_reason_forwards_to_stream_reason():
    tui = _FakeTui()
    ui = TuiUI(tui)
    for tok in ("思考", "片段", "片段"):   # 连续相同 token 最易被去重吞掉
        ui.reason(tok)
    assert tui.reason_chunks == ["思考", "片段", "片段"]
    assert tui.logs == [], "不得再逐 token 刷日志行"


def test_tuiui_reason_empty_is_noop():
    tui = _FakeTui()
    TuiUI(tui).reason("")
    assert tui.reason_chunks == [] and tui.logs == []


def test_tuiui_reason_falls_back_without_hook():
    tui = _FakeTui(with_reason=False)
    TuiUI(tui).reason("降级")
    assert tui.logs == ["  ? 降级"]


# ============================================================ C) 流式 content 解码
class _ChunkStream:
    def __init__(self, body):
        self._body = body
        self.closed = False

    def read(self, n=None):
        b, self._body = self._body, b""
        return b

    def close(self):
        self.closed = True


def test_streaming_content_decodes_gzip():
    raw = gzip.compress('{"error":{"message":"quota"}}'.encode("utf-8"))
    r = _http.Response(400, [("Content-Encoding", "gzip")],
                       stream=_ChunkStream(raw))
    assert r.text == '{"error":{"message":"quota"}}'
    assert r.json()["error"]["message"] == "quota"


def test_streaming_content_decodes_deflate_raw():
    import zlib
    comp = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    raw = comp.compress(b"plain") + comp.flush()
    r = _http.Response(200, [("Content-Encoding", "deflate")],
                       stream=_ChunkStream(raw))
    assert r.text == "plain"


def test_streaming_content_identity_unchanged():
    r = _http.Response(200, [], stream=_ChunkStream(b"abc"))
    assert r.text == "abc"


def test_streaming_content_decode_failure_falls_back_to_raw():
    r = _http.Response(200, [("Content-Encoding", "gzip")],
                       stream=_ChunkStream(b"not-gzip"))
    assert r.text == "not-gzip", "解码失败应退化为原文而非抛异常"


def test_gzipped_stream_400_can_be_matched_by_self_healing_regex():
    """串起 C 与 400 自愈: gzip 错误正文也应能提出被拒字段名。"""
    msg = "Unrecognized request argument: stream_options"
    raw = gzip.compress(json.dumps({"error": {"message": msg}}).encode("utf-8"))
    r = _http.Response(400, [("Content-Encoding", "gzip")],
                       stream=_ChunkStream(raw))
    assert _openai_sdk._UNRECOGNIZED_FIELD_RE.search(
        _openai_sdk._resp_error_text(r)).group(1) == "stream_options"
