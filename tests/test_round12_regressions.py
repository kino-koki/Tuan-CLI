"""继续完善轮: 备用/sticky 路径的 StreamInterrupted 守卫缺失。

`core/resilience.py` 的主路径早有 ``_guarded``: 已流出 token 后失败转成
StreamInterrupted, RetryPolicy 见即停止重试, 避免半截回答 + 重跑完整回答叠加。
但 ``_call_fallback`` 与 sticky 分支传的是**裸回调**, 完全裸露:

  - 备用模型吐了半截再失败 → _fallback_retry 会再打一次 → 重复输出;
  - sticky 窗口内备用中断 → 异常被吞、清 sticky 回主路径 → 主模型完整回答
    叠在半截备用回答上;
  - _failover 的备用中断被包成主异常 → 上层可能据此再发起一轮调用。

本轮把守卫扩到这两条路径, 并让外层共享 tokens_emitted 状态。
"""
from __future__ import annotations

import pytest

from tuan_cli.core.errors import ConfigError
from tuan_cli.core.resilience import AgentResilience
from tuan_cli.core.retry import StreamInterrupted


class _FakeKernel:
    def __init__(self):
        self.events = []

    def emit(self, name, payload=None):
        self.events.append((name, payload))

    def on(self, name, handler):
        pass


class _FakeCapabilities:
    vision = False


class _FakeModel:
    def __init__(self, chat_fn=None):
        self._chat_fn = chat_fn
        self.capabilities = _FakeCapabilities()

    def chat(self, messages, tools=None, stream=False, on_token=None, on_reason=None):
        if self._chat_fn:
            return self._chat_fn(messages, tools, stream, on_token, on_reason)
        return "primary-ok"


def _mk_config(**overrides):
    cfg = {
        "model.provider": "deepseek", "model.model": "deepseek-chat",
        "model.temperature": 0.7, "model.max_tokens": 8192,
        "model.timeout": 120, "model.connect_timeout": 10.0,
        "model.read_timeout": 300.0, "model.prompt_cache": True,
        "model.failover.enabled": True, "model.failover.sticky_seconds": 120.0,
        "agent.max_retries": 3, "agent.retry_backoff": 0.0,
        "agent.retry_jitter": 0.0, "agent.retry_on": [500, 503],
    }
    cfg.update(overrides)
    return cfg


def _mk_res(**overrides):
    res = AgentResilience(_mk_config(**overrides), _FakeKernel())
    # 不让任何测试真等待
    res.retry_policy._sleep = lambda _: None
    res._fallback_retry._sleep = lambda _: None
    return res


def _fb(adapter, provider="moonshot", model="m"):
    return {"provider": provider, "model": model, "adapter": adapter}


# ============================================================ 1) _call_fallback
def test_fallback_after_tokens_does_not_retry():
    res = _mk_res()
    calls, tokens = [], []

    class Backup:
        def chat(self, messages, tools=None, stream=False, on_token=None, on_reason=None):
            calls.append(1)
            if on_token:
                on_token("半截")
            raise ConnectionError("流断了")

    with pytest.raises(StreamInterrupted, match="流断了"):
        res._call_fallback(_fb(Backup()), [], [], True, tokens.append, None, "模型")
    assert len(calls) == 1, f"备用已输出后仍重试 {len(calls)} 次 → 重复输出"
    assert tokens == ["半截"]


def test_fallback_reasoning_token_also_marks_emitted():
    res = _mk_res()
    calls, reasons = [], []

    class Backup:
        def chat(self, messages, tools=None, stream=False, on_token=None, on_reason=None):
            calls.append(1)
            if on_reason:
                on_reason("思考")
            raise ConnectionError("断")

    with pytest.raises(StreamInterrupted):
        res._call_fallback(_fb(Backup()), [], [], True, None, reasons.append, "模型")
    assert len(calls) == 1
    assert reasons == ["思考"]


def test_fallback_without_tokens_still_retries():
    """守卫不能把正常的无输出失败也挡掉。"""
    res = _mk_res()
    calls = []

    class Backup:
        def chat(self, *a, **k):
            calls.append(1)
            raise ConnectionError("连接重置")

    with pytest.raises(RuntimeError, match="共尝试 2 次"):
        res._call_fallback(_fb(Backup()), [], [], False, None, None, "模型")
    assert len(calls) == 2, calls


def test_fallback_success_still_works():
    res = _mk_res()
    tokens = []

    class Backup:
        def chat(self, messages, tools=None, stream=False, on_token=None, on_reason=None):
            if on_token:
                on_token("完整回答")
            return "ok"

    assert res._call_fallback(_fb(Backup()), [], [], True, tokens.append, None, "模型") == "ok"
    assert tokens == ["完整回答"]


# ============================================================ 2) sticky 路径
def _sticky(res, adapter):
    res._sticky = {
        "provider": "moonshot", "model": "m", "adapter": adapter,
        "from_provider": "deepseek", "from_model": "deepseek-chat",
        "until": 10 ** 12,
    }


def test_sticky_stream_interrupted_does_not_return_to_primary():
    res = _mk_res()
    primary_calls, backup_calls, tokens = [], [], []

    class Backup:
        def chat(self, messages, tools=None, stream=False, on_token=None, on_reason=None):
            backup_calls.append(1)
            if on_token:
                on_token("半截备用")
            raise ConnectionError("备用流断")

    _sticky(res, Backup())
    model = _FakeModel(chat_fn=lambda *a: primary_calls.append(1) or "primary")

    with pytest.raises(StreamInterrupted):
        res.chat_with_retry(model, [], [], stream=True,
                            on_token=tokens.append, fallback=True)
    assert backup_calls == [1]
    assert primary_calls == [], "sticky 中断后回主路径会叠加第三份输出"
    assert tokens == ["半截备用"]
    assert res._sticky is not None, "中断不应清 sticky 让下一轮再打主模型"


def test_sticky_plain_failure_still_falls_back_to_primary():
    """无输出失败仍保持原降级语义: 清 sticky 回主路径。"""
    res = _mk_res()
    primary_calls = []

    class Backup:
        def chat(self, *a, **k):
            raise ConnectionError("备用挂了")

    _sticky(res, Backup())
    model = _FakeModel(chat_fn=lambda *a: primary_calls.append(1) or "primary-ok")
    assert res.chat_with_retry(model, [], [], stream=False, fallback=True) == "primary-ok"
    assert primary_calls == [1]
    assert res._sticky is None


# ============================================================ 3) _failover
def test_failover_surfaces_stream_interrupted_not_primary_error():
    res = _mk_res()
    tokens = []

    class Backup:
        def chat(self, messages, tools=None, stream=False, on_token=None, on_reason=None):
            if on_token:
                on_token("备用半截")
            raise ConnectionError("备用流断")

    res._build_fallback_adapter = lambda primary: _fb(Backup())
    primary_exc = ConnectionError("主模型故障")
    with pytest.raises(StreamInterrupted, match="备用流断"):
        res._failover(_FakeModel(), [], [], True, tokens.append, None,
                      "模型", primary_exc, tokens_emitted=[False])
    assert tokens == ["备用半截"]


def test_failover_plain_failure_still_raises_primary_exception():
    res = _mk_res()

    class Backup:
        def chat(self, *a, **k):
            raise ConnectionError("备用也挂")

    res._build_fallback_adapter = lambda primary: _fb(Backup())
    primary_exc = ConnectionError("主模型故障")
    with pytest.raises(ConnectionError, match="主模型故障"):
        res._failover(_FakeModel(), [], [], False, None, None, "模型", primary_exc)
    assert res._sticky is None


def test_chat_with_retry_failover_shares_tokens_emitted_guard():
    """主模型失败后转移, 备用中断不得被外层当成可再次转移。"""
    res = _mk_res()
    backup_calls = []

    class Backup:
        def chat(self, messages, tools=None, stream=False, on_token=None, on_reason=None):
            backup_calls.append(1)
            if on_token:
                on_token("半截")
            raise ConnectionError("备用流断")

    res._build_fallback_adapter = lambda primary: _fb(Backup())
    model = _FakeModel(chat_fn=lambda *a: (_ for _ in ()).throw(ConnectionError("主挂")))
    with pytest.raises(StreamInterrupted):
        res.chat_with_retry(model, [], [], stream=True, fallback=True)
    assert backup_calls == [1]


# ============================================================ 4) _should_failover
def test_should_failover_rejects_stream_interrupted():
    res = _mk_res()
    assert res._should_failover(StreamInterrupted("半截后断")) is False


def test_should_failover_still_allows_transient_and_rejects_config():
    res = _mk_res()
    assert res._should_failover(ConnectionError("reset")) is True
    assert res._should_failover(ConfigError("未配置 API Key。请运行 `tuan setup`")) is False


def test_should_failover_disabled():
    res = _mk_res(**{"model.failover.enabled": False})
    assert res._should_failover(StreamInterrupted("x")) is False
