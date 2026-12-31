"""继续完善轮: 重试策略的三处静默失效。

都直接落到"模型调用总是失败/一直转圈/卡住十几秒":
  - agent.max_retries=0 时 fn() 从未被调用且抛 UnboundLocalError;
  - 自研传输层超时异常被判成 other, max_timeout_retries 收敛分支形同虚设;
  - Retry-After 的 HTTP-date 形式被当成非法值丢弃, 限流退避不足。
"""
from __future__ import annotations

import datetime
import email.utils

import pytest

from tuan_cli import _http
from tuan_cli.core import retry as R


# ============================================================ 1) max_retries=0
def test_zero_retries_still_calls_once():
    p = R.RetryPolicy(max_retries=0, sleep=lambda _: None)
    calls = []
    assert p.call(lambda: calls.append(1) or "OK") == "OK"
    assert calls == [1]
    assert p.max_retries == 1


def test_zero_retries_does_not_retry_on_failure():
    p = R.RetryPolicy(max_retries=0, sleep=lambda _: None)
    calls = []

    def boom():
        calls.append(1)
        raise ValueError("boom")

    with pytest.raises(RuntimeError, match="共尝试 1 次"):
        p.call(boom)
    assert len(calls) == 1, "0 表示不重试, 但必须调用一次"


def test_negative_retries_clamped():
    assert R.RetryPolicy(max_retries=-3).max_retries == 1


def test_from_config_zero_retries():
    class C:
        def get(self, k, d=None):
            return {"agent.max_retries": 0, "agent.retry_backoff": 2.0,
                    "agent.retry_jitter": 0.0, "agent.retry_on": [429],
                    "agent.max_timeout_retries": 2}.get(k, d)
    assert R.RetryPolicy.from_config(C()).max_retries == 1


# ============================================================ 2) 超时分类与收敛
@pytest.mark.parametrize("exc_type,expected", [
    (_http.ReadTimeout, "timeout"),
    (_http.ConnectTimeout, "timeout"),
])
def test_http_timeout_is_classified_as_timeout(exc_type, expected):
    kind, status = R.classify_error(exc_type("请求超时"))
    assert kind == expected, (exc_type, kind, status)


def test_http_connect_error_stays_other():
    assert R.classify_error(_http.ConnectError("DNS 解析失败")) == ("other", None)


def test_timeout_convergence_actually_fires():
    """核心: _http.ReadTimeout 必须让 max_timeout_retries 生效, 不能满额重试。"""
    sleeps, emits = [], []
    p = R.RetryPolicy(max_retries=5, backoff=2.0, jitter=0.0,
                      max_timeout_retries=2,
                      sleep=sleeps.append)
    calls = []

    def boom():
        calls.append(1)
        raise _http.ReadTimeout("流式读取超时 (分片间隔过长)")

    with pytest.raises(RuntimeError, match="共尝试 2 次"):
        p.call(boom, emit=lambda name, data: emits.append((name, data)))
    assert len(calls) == 2, f"超时收敛未生效, 实际尝试 {len(calls)} 次"
    assert len(sleeps) == 1
    assert emits and emits[0][1]["kind"] == "timeout", emits


def test_timeout_message_keyword_still_classifies():
    """非 _http 但带 timeout 文案的异常, 走 adapter 的 msg 判定。"""
    from tuan_cli import _openai_sdk as sdk
    kind, _ = R.classify_error(sdk.OpenAIError("read timeout"))
    assert kind == "timeout"


def test_non_http_unknown_exception_stays_other():
    assert R.classify_error(ValueError("weird")) == ("other", None)


# ============================================================ 3) Retry-After
class _Exc(Exception):
    def __init__(self, headers):
        super().__init__("429")
        self.response = type("Resp", (), {"headers": _http.Headers(headers)})()


def test_retry_after_seconds_form():
    assert R.retry_after_seconds(_Exc([("retry-after", "7")])) == 7.0
    assert R.retry_after_seconds(_Exc([("Retry-After", "12.5")])) == 12.5


def test_retry_after_http_date_form():
    when = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=30)
    date = email.utils.format_datetime(when, usegmt=True)
    got = R.retry_after_seconds(_Exc([("Retry-After", date)]))
    assert got is not None and 25 <= got <= 30.5, got


def test_retry_after_past_date_is_zero():
    when = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=60)
    assert R.retry_after_seconds(_Exc([("Retry-After", email.utils.format_datetime(when, usegmt=True))])) == 0.0


@pytest.mark.parametrize("v", ["", "not-a-date", None, "abc"])
def test_retry_after_invalid_returns_none(v):
    hdrs = [] if v is None else [("Retry-After", v)]
    assert R.retry_after_seconds(_Exc(hdrs)) is None


def test_retry_after_negative_seconds_clamped_to_zero():
    assert R.retry_after_seconds(_Exc([("retry-after", "-3")])) == 0.0


def test_rate_limit_wait_uses_retry_after():
    exc = _Exc([("Retry-After", "9")])
    p = R.RetryPolicy(backoff=2.0, jitter=0.0, rng=lambda a, b: 0.0)
    assert p.wait_for(1, "rate_limit", exc) == 9.0
    assert p.wait_for(1, "server", exc) == 2.0


def test_wait_never_exceeds_cap():
    exc = _Exc([("Retry-After", "9999")])
    p = R.RetryPolicy(backoff=2.0, jitter=0.0)
    assert p.wait_for(1, "rate_limit", exc) == R.MAX_BACKOFF_WAIT


# ============================================================ 4) StreamInterrupted 不被回归破坏
def test_stream_interrupted_still_short_circuits():
    p = R.RetryPolicy(max_retries=4, sleep=lambda _: None)
    calls = []

    def boom():
        calls.append(1)
        raise R.StreamInterrupted("已流出半截")

    with pytest.raises(R.StreamInterrupted):
        p.call(boom)
    assert len(calls) == 1


def test_fatal_config_error_short_circuits():
    from tuan_cli.core.errors import ConfigError
    p = R.RetryPolicy(max_retries=4, sleep=lambda _: None)
    calls = []

    def boom():
        calls.append(1)
        raise ConfigError("未配置 API Key。请运行 `tuan setup`")

    with pytest.raises(ConfigError):
        p.call(boom)
    assert len(calls) == 1
