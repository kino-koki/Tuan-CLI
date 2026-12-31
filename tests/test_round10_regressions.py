"""继续完善轮: 流式收尾帧崩溃 / tool index 混排 / n>1 choice 串台。

三条都在 OpenAICompatAdapter._chat_stream 里, 且都表现为"模型调用失败":
  - 只有 finish_reason 的收尾帧 -> delta 为 None -> AttributeError;
  - 无 index 的 tool delta 与带 index 混排 -> sorted() TypeError;
  - 多 choice 恒取 choices[0] -> 不同 choice 的 delta 串成一段回复。
"""
from __future__ import annotations

import json

import pytest

from tuan_cli import _openai_sdk as sdk
from tuan_cli.models import openai_compat as oc


class _FakeCompletions:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return iter(self._chunks)


class _FakeChat:
    def __init__(self, chunks):
        self.completions = _FakeCompletions(chunks)


class _FakeClient:
    def __init__(self, chunks):
        self.chat = _FakeChat(chunks)


def _adapter(chunks):
    a = oc.OpenAICompatAdapter(base_url="https://api.example.com/v1",
                               model="m", api_key="sk-test")
    a._client = _FakeClient(chunks)
    return a


def _completion(data):
    return sdk._Completion(data)


def _delta(content=None, reasoning=None, tool_calls=None, finish_reason=None,
           index=0):
    d = {}
    if content is not None:
        d["content"] = content
    if reasoning is not None:
        d["reasoning_content"] = reasoning
    if tool_calls is not None:
        d["tool_calls"] = tool_calls
    c = {"index": index, "delta": d}
    if finish_reason is not None:
        c["finish_reason"] = finish_reason
    return c


def _chat(chunks, **kw):
    return _adapter(chunks).chat([{"role": "user", "content": "hi"}],
                                 stream=True, **kw)


# ============================================================ A) 收尾帧
def test_finish_only_chunk_without_delta_does_not_crash():
    chunks = [
        _completion({"choices": [_delta(content="你好")]}),
        _completion({"choices": [{"index": 0, "finish_reason": "stop"}]}),
    ]
    r = _chat(chunks)
    assert r.content == "你好"
    assert r.finish_reason == "stop"


def test_finish_only_chunk_with_usage_and_callbacks():
    tokens, reasons = [], []
    chunks = [
        _completion({"choices": [_delta(content="甲", reasoning="思")] ,
                     "usage": {"prompt_tokens": 3, "completion_tokens": 5}}),
        _completion({"choices": [{"index": 0, "finish_reason": "tool_calls"}],
                     "usage": {"prompt_tokens": 3, "completion_tokens": 5}}),
    ]
    r = _chat(chunks, on_token=tokens.append, on_reason=reasons.append)
    assert tokens == ["甲"] and reasons == ["思"]
    assert r.finish_reason == "tool_calls"
    assert r.usage["prompt_tokens"] == 3


def test_message_style_stream_chunk_is_supported():
    """部分网关用 message 而非 delta 承载增量。"""
    chunks = [_completion({"choices": [
        {"index": 0, "message": {"content": "兼容形态"}}]})]
    assert _chat(chunks).content == "兼容形态"


def test_usage_only_chunk_keeps_usage():
    chunks = [
        _completion({"choices": [], "usage": {"prompt_tokens": 7,
                                             "prompt_cache_hit_tokens": 2}}),
        _completion({"choices": [_delta(content="x")]}),
    ]
    r = _chat(chunks)
    assert r.usage["prompt_cache_hit_tokens"] == 2
    assert r.content == "x"


# ============================================================ B) tool index
def test_tool_delta_without_index_does_not_crash_sorted():
    chunks = [
        _completion({"choices": [_delta(tool_calls=[
            {"id": "call_1", "function": {"name": "read", "arguments": '{"p"'}}])]}),
        _completion({"choices": [_delta(tool_calls=[
            {"function": {"arguments": ':1}'}}])]}),
        _completion({"choices": [{"index": 0, "finish_reason": "tool_calls"}]}),
    ]
    r = _chat(chunks)
    assert len(r.tool_calls) == 1
    assert r.tool_calls[0].id == "call_1"
    assert r.tool_calls[0].name == "read"
    assert json.loads(r.tool_calls[0].arguments) == {"p": 1}
    assert r.finish_reason == "tool_calls"


def test_mixed_none_and_int_tool_indices_do_not_crash():
    chunks = [
        _completion({"choices": [_delta(tool_calls=[
            {"index": 0, "id": "a", "function": {"name": "f1", "arguments": "{}"}},
            {"id": "b", "function": {"name": "f2", "arguments": "{}"}}])]}),
    ]
    r = _chat(chunks)
    assert {t.id for t in r.tool_calls} == {"a", "b"}, r.tool_calls
    assert [t.name for t in r.tool_calls] == ["f1", "f2"]


def test_explicit_indices_stay_ordered():
    chunks = [
        _completion({"choices": [_delta(tool_calls=[
            {"index": 2, "id": "c", "function": {"name": "f3", "arguments": "{}"}},
            {"index": 0, "id": "a", "function": {"name": "f1", "arguments": "{}"}},
            {"index": 1, "id": "b", "function": {"name": "f2", "arguments": "{}"}}])]}),
    ]
    assert [t.id for t in _chat(chunks).tool_calls] == ["a", "b", "c"]


def test_string_tool_index_is_coerced():
    chunks = [_completion({"choices": [_delta(tool_calls=[
        {"index": "1", "id": "x", "function": {"name": "f", "arguments": "{}"}}])]})]
    assert [t.id for t in _chat(chunks).tool_calls] == ["x"]


def test_tool_arguments_accumulate_across_chunks():
    parts = ['{"a"', ':1', ',', '"b":', '2}']
    chunks = [_completion({"choices": [_delta(tool_calls=[
        {"index": 0, "id": "call", "function": {"name": "f", "arguments": p}}])]})
        for p in parts]
    r = _chat(chunks)
    assert json.loads(r.tool_calls[0].arguments) == {"a": 1, "b": 2}


# ============================================================ C) choice 串台
def test_n_gt_1_choices_do_not_mix_deltas():
    chunks = [
        _completion({"choices": [_delta(content="A", index=0),
                                 _delta(content="B", index=1)]}),
        _completion({"choices": [_delta(content="B2", index=1),
                                 _delta(content="A2", index=0)]}),
    ]
    tokens = []
    r = _chat(chunks, on_token=tokens.append)
    assert r.content == "AA2", r.content
    assert tokens == ["A", "A2"], tokens


def test_choice_without_index_falls_back_to_first():
    chunks = [_completion({"choices": [{"delta": {"content": "唯一"}}]})]
    assert _chat(chunks).content == "唯一"


def test_finish_reason_taken_from_selected_choice():
    chunks = [_completion({"choices": [
        {"index": 1, "finish_reason": "length"},
        {"index": 0, "finish_reason": "stop"},
    ]})]
    assert _chat(chunks).finish_reason == "stop"


# ============================================================ D) 参数口径不变
def test_stream_kwargs_include_stream_and_usage():
    a = _adapter([_completion({"choices": []})])
    a.chat([{"role": "user", "content": "hi"}], stream=True)
    kw = a._client.chat.completions.kwargs
    assert kw["stream"] is True
    assert kw["stream_options"] == {"include_usage": True}
    assert kw["model"] == "m"


def test_reasoning_model_uses_max_completion_tokens_in_stream():
    a = oc.OpenAICompatAdapter(base_url="https://api.example.com/v1",
                               model="openai/gpt-5.6-sol", api_key="sk-test")
    a._client = _FakeClient([_completion({"choices": []})])
    a.chat([{"role": "user", "content": "hi"}], stream=True)
    kw = a._client.chat.completions.kwargs
    assert "max_completion_tokens" in kw
    assert "temperature" not in kw and "max_tokens" not in kw
