"""Tests for tuan_cli.ports.telemetry (kimi-code telemetry port)."""
from __future__ import annotations

import asyncio
import os
import tempfile
import time
from dataclasses import asdict

import pytest

# Some sandboxes pre-seed ``tempfile.tempdir`` to a shared system %TEMP% that
# contains a stale, permission-locked ``pytest-current`` junction, which makes
# pytest's session-finish temp cleanup raise PermissionError and fail the run
# (this affects the whole repo's suite, not just this file). Redirect pytest's
# temp root to a writable, project-local directory so the suite can finish
# cleanly. Harmless in a normal environment.
# 该问题只出现在 Windows / 预置共享 %TEMP% 的环境: Linux/普通 CI 上
# tempfile 自有 tempdir 就是干净可写的, 强行指向项目内 .pytest-tmp 反而会
# 让 pytest 9 的 basetemp 属主校验在容器(uid 与挂载层属主不一致)里整体报错。
_original_tempdir = tempfile.tempdir
if os.name == "nt":
    _TEMP_ROOT = os.path.join(os.path.dirname(__file__), "..", ".pytest-tmp")
    os.makedirs(_TEMP_ROOT, exist_ok=True)
    tempfile.tempdir = os.path.abspath(_TEMP_ROOT)


# The import-time override only needs to be active while pytest resolves its
# session basetemp (project-local, avoids a stale permission-locked junction in
# the shared %TEMP%). After that it would silently hijack every other test
# module's NamedTemporaryFile calls (N.B. paths here contain spaces, which
# breaks path-splitting logic in the shell TOCTOU guard). Restore it once this
# module's own tests finish.
@pytest.fixture(scope="module", autouse=True)
def _restore_global_tempdir():
    yield
    tempfile.tempdir = _original_tempdir

from tuan_cli.ports.telemetry import (
    EnrichedTelemetryEvent,
    EventSink,
    EventSinkContextOptions,
    OtlpTransport,
    TelemetryClient,
    TelemetryContextIds,
    TelemetryTransport,
    TransientTelemetryError,
    apply_server_prefix,
    build_otlp_metrics_payload,
    build_otlp_traces_payload,
    build_payload,
    build_user_id,
    end_span,
    flatten_event,
    handle_status,
    is_telemetry_primitive,
    normalize_remote,
    otel_available,
    record_counter,
    record_span,
    reset_counters,
    sanitize_properties,
    snapshot_counters,
    track,
)
from tuan_cli.ports.telemetry.types import TelemetryEvent


class InMemoryTransport(TelemetryTransport):
    def __init__(self) -> None:
        self.sent: list[EnrichedTelemetryEvent] = []
        self.disk: list[EnrichedTelemetryEvent] = []

    async def send(self, events, signal=None):
        self.sent.extend(events)

    def save_to_disk(self, events):
        self.disk.extend(events)

    async def retry_disk_events(self):
        return None


def _context_options() -> EventSinkContextOptions:
    return EventSinkContextOptions(app_name="tuan", version="1.0.0")


# --------------------------------------------------------------------------
# Primitive validation
# --------------------------------------------------------------------------
def test_is_telemetry_primitive():
    assert is_telemetry_primitive(None)
    assert is_telemetry_primitive(True)
    assert is_telemetry_primitive("x")
    assert is_telemetry_primitive(1)
    assert is_telemetry_primitive(1.5)
    assert not is_telemetry_primitive([1, 2])
    assert not is_telemetry_primitive({"a": 1})
    assert not is_telemetry_primitive(float("inf"))
    assert not is_telemetry_primitive(float("nan"))


def test_is_telemetry_primitive_magnitude():
    big = 2.0**53  # Number.MAX_SAFE_INTEGER + 1
    assert not is_telemetry_primitive(big)


def test_sanitize_properties_drops_non_primitives():
    out = sanitize_properties({"a": 1, "b": "x", "c": [1], "d": {"k": 1}, "e": None, "f": True})
    assert out == {"a": 1, "b": "x", "e": None, "f": True}


# --------------------------------------------------------------------------
# Client -> sink -> transport capture
# --------------------------------------------------------------------------
def test_client_emits_to_sink():
    client = TelemetryClient()
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    client.attach_sink(sink)
    client.set_context(TelemetryContextIds(device_id="dev", session_id="sess"))
    client.track("my_event", {"k": "v", "bad": [1, 2, 3]})

    asyncio.run(sink.flush())

    assert len(transport.sent) == 1
    event = transport.sent[0]
    assert event.event == "my_event"
    assert event.properties == {"k": "v"}  # bad list was sanitized
    assert event.device_id == "dev"
    assert event.session_id == "sess"
    assert event.event_id  # generated uuid hex
    assert event.context["app_name"] == "tuan"
    assert event.context["runtime"] == "python"


def test_queue_before_sink_then_emit():
    client = TelemetryClient()
    client.track("queued")  # no sink yet -> buffered in client queue

    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    client.attach_sink(sink)
    asyncio.run(sink.flush())

    assert len(transport.sent) == 1
    assert transport.sent[0].event == "queued"


def test_device_session_filled_on_attach():
    client = TelemetryClient()
    client.set_context(TelemetryContextIds(device_id="d1", session_id="s1"))
    client.track("pre")  # queued without explicit ids
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    client.attach_sink(sink)
    asyncio.run(sink.flush())
    assert transport.sent[0].device_id == "d1"
    assert transport.sent[0].session_id == "s1"


def test_disabled_client_drops_events():
    client = TelemetryClient()
    client.disable()
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    client.attach_sink(sink)
    client.track("dropped")
    asyncio.run(sink.flush())
    assert len(transport.sent) == 0


# --------------------------------------------------------------------------
# Scoped context (with_context)
# --------------------------------------------------------------------------
def test_with_context_override():
    client = TelemetryClient()
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    client.attach_sink(sink)
    client.set_context(TelemetryContextIds(session_id="base"))

    scoped: TelemetryClient = client.with_context(TelemetryContextIds(device_id="d1"))
    scoped.track("e")
    asyncio.run(sink.flush())

    event = transport.sent[0]
    assert event.device_id == "d1"
    assert event.session_id == "base"  # inherited from parent


def test_scoped_override_is_not_global():
    client = TelemetryClient()
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    client.attach_sink(sink)
    client.set_context(TelemetryContextIds(device_id="global"))

    scoped = client.with_context(TelemetryContextIds(device_id="scoped"))
    scoped.track("s")
    client.track("g")
    asyncio.run(sink.flush())

    by_event = {e.event: e for e in transport.sent}
    assert by_event["s"].device_id == "scoped"
    assert by_event["g"].device_id == "global"


def test_nested_scopes_merge():
    client = TelemetryClient()
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    client.attach_sink(sink)
    outer = client.with_context(TelemetryContextIds(device_id="d1"))
    inner = outer.with_context(TelemetryContextIds(session_id="s2"))
    inner.track("deep")
    asyncio.run(sink.flush())
    event = transport.sent[0]
    assert event.device_id == "d1"
    assert event.session_id == "s2"


# --------------------------------------------------------------------------
# Sink buffering
# --------------------------------------------------------------------------
def test_flush_sync_persists_to_disk():
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    sink.accept(
        TelemetryEvent(event="x", timestamp=1.0, properties={"a": 1})
    )
    sink.flush_sync()
    assert len(transport.disk) == 1
    assert len(sink._buffer) == 0


def test_flush_empty_is_noop():
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    asyncio.run(sink.flush())
    assert transport.sent == []


def test_periodic_flush_emits():
    transport = InMemoryTransport()
    sink = EventSink(
        transport=transport, context=_context_options(), flush_interval_ms=50
    )
    sink.accept(TelemetryEvent(event="tick", timestamp=1.0, properties={}))
    sink.start_periodic_flush()
    time.sleep(0.3)
    sink.stop_periodic_flush()
    assert len(transport.sent) >= 1


# --------------------------------------------------------------------------
# Serialization
# --------------------------------------------------------------------------
def test_build_payload_and_flatten():
    events = [
        EnrichedTelemetryEvent(
            event_id="e1",
            device_id="d",
            session_id="s",
            event="ping",
            timestamp=1.5,
            properties={"a": "b", "n": 2},
            context={"app": "tuan", "ui_mode": "shell"},
        )
    ]
    payload = build_payload(events, "dev")
    assert payload["user_id"] == build_user_id("dev") == "kfc_device_id_dev"
    flat = payload["events"][0]
    assert flat["event"] == "kfc_ping"  # server prefix applied
    assert flat["property_a"] == "b"
    assert flat["property_n"] == 2
    assert flat["context_app"] == "tuan"
    assert flat["context_ui_mode"] == "shell"
    assert flat["device_id"] == "d"
    assert flat["timestamp"] == 1.5


def test_apply_server_prefix_idempotent():
    ev = EnrichedTelemetryEvent(
        event="kfc_ping", timestamp=0.0, properties={}, context={}
    )
    assert apply_server_prefix(ev).event == "kfc_ping"


def test_flatten_rejects_non_primitive():
    bad = EnrichedTelemetryEvent(
        event="x", timestamp=0.0, properties={"bad": [1]}, context={}
    )
    with pytest.raises(TypeError):
        flatten_event(bad)


def test_handle_status_transient():
    with pytest.raises(TransientTelemetryError):
        handle_status(500)
    with pytest.raises(TransientTelemetryError):
        handle_status(429)
    handle_status(200)  # no raise
    handle_status(400)  # no raise


def test_event_round_trip():
    event = EnrichedTelemetryEvent(
        event_id="abc",
        device_id="d",
        session_id="s",
        event="ping",
        timestamp=123.0,
        properties={"a": 1, "b": "x"},
        context={"app": "tuan"},
    )
    restored = EnrichedTelemetryEvent(**asdict(event))
    assert restored == event


# --------------------------------------------------------------------------
# Remote normalization
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("", ""),
        ("git@github.com:org/repo.git", "github.com/org/repo"),
        ("https://github.com/org/repo.git", "github.com/org/repo"),
        ("https://github.com/org/repo", "github.com/org/repo"),
        ("  https://gitlab.com/a/b.git  ", "gitlab.com/a/b"),
        ("ssh://git@github.com/org/repo.git", "github.com/org/repo"),
        ("org/repo", "org/repo"),
    ],
)
def test_normalize_remote(raw, expected):
    assert normalize_remote(raw) == expected


# --------------------------------------------------------------------------
# Default client module-level API
# --------------------------------------------------------------------------
def test_default_client_module_api():
    from tuan_cli.ports.telemetry import (
        attach_sink,
        get_default_telemetry_client,
        reset_default_telemetry_client_for_tests,
    )

    client = get_default_telemetry_client()
    transport = InMemoryTransport()
    sink = EventSink(transport=transport, context=_context_options())
    attach_sink(sink)
    track("module_event", {"x": 1})
    asyncio.run(sink.flush())
    assert any(e.event == "module_event" for e in transport.sent)
    reset_default_telemetry_client_for_tests()


# --------------------------------------------------------------------------
# B9 otel_metrics: 标准 OTLP exporter 可达性 (OtlpTransport + payload 构建)
# --------------------------------------------------------------------------
def test_otel_available_is_bool():
    """otel_available 返回 bool, 不抛 (无副作用 import)。"""
    assert otel_available() in (True, False)


def test_build_otlp_traces_payload_structure():
    """traces payload 应含标准 resourceSpans/scopeSpans/spans 与 span 字段。"""
    ev = EnrichedTelemetryEvent(
        event="agent.run", timestamp=123.0,
        properties={"status": "ok", "duration_ms": 10.5},
        context={"trace_id": "aabbcc", "span_id": "dd", "parent_span_id": "ee"},
    )
    payload = build_otlp_traces_payload([ev], service_name="tuan_test")
    rs = payload["resourceSpans"][0]
    assert rs["resource"]["attributes"][0] == {
        "key": "service.name", "value": {"stringValue": "tuan_test"}}
    span = rs["scopeSpans"][0]["spans"][0]
    assert span["name"] == "agent.run"
    assert span["traceId"] == "aabbcc"
    assert span["spanId"] == "dd"
    assert span["parentSpanId"] == "ee"
    assert span["kind"] == 3
    assert span["startTimeUnixNano"] == "123000000000"
    keys = {a["key"] for a in span["attributes"]}
    assert {"status", "duration_ms"} <= keys


def test_build_otlp_traces_payload_batch_shares_trace():
    """显式 trace_id 应聚合整批到同一 trace。"""
    evs = [
        EnrichedTelemetryEvent(event="a", timestamp=1.0, properties={}, context={}),
        EnrichedTelemetryEvent(event="b", timestamp=2.0, properties={}, context={}),
    ]
    payload = build_otlp_traces_payload(evs, trace_id="fixed123")
    spans = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert {s["traceId"] for s in spans} == {"fixed123"}


def test_build_otlp_metrics_payload_structure():
    """metrics payload 应把计数器聚合为 OTLP Sum。"""
    payload = build_otlp_metrics_payload({"tok_used": 100, "tool_calls": 3}, "svc")
    sums = payload["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]
    by_name = {m["name"]: m["sum"] for m in sums}
    assert by_name["tok_used"]["value"] == 100
    assert by_name["tool_calls"]["value"] == 3
    assert by_name["tok_used"]["isMonotonic"] is True
    assert by_name["tok_used"]["aggregationTemporality"] == 2


def test_otlp_transport_send_falls_back_to_disk_on_failure(tmp_path):
    """OTLP POST 失败应落盘, 不静默吞掉数据。"""
    from tuan_cli.ports.telemetry.otel import _post_json

    def fake_post(url, payload):
        return False

    import tuan_cli.ports.telemetry.otel as otel_mod
    original = otel_mod._post_json
    otel_mod._post_json = fake_post
    try:
        fallback = tmp_path / "fallback.jsonl"
        tr = OtlpTransport(endpoint="http://127.0.0.1:1/v1/traces",
                           fallback_path=str(fallback))
        ev = EnrichedTelemetryEvent(
            event="x", timestamp=1.0, properties={"k": "v"}, context={})
        asyncio.run(tr.send([ev]))
        assert fallback.exists()
        line = fallback.read_text(encoding="utf-8").strip()
        assert '"event": "x"' in line
    finally:
        otel_mod._post_json = original


def test_otlp_transport_sample_rate_zero_drops():
    """sample_rate=0 应丢弃全部事件 (既不发送也不落盘)。"""
    import tuan_cli.ports.telemetry.otel as otel_mod

    called = {"post": False, "disk": False}
    original_post = otel_mod._post_json
    original_save = otel_mod.OtlpTransport.save_to_disk

    def fake_post(url, payload):
        called["post"] = True
        return True

    def fake_save(self, events):
        called["disk"] = True

    otel_mod._post_json = fake_post
    otel_mod.OtlpTransport.save_to_disk = fake_save
    try:
        tr = OtlpTransport(sample_rate=0.0)
        ev = EnrichedTelemetryEvent(event="x", timestamp=1.0, properties={}, context={})
        asyncio.run(tr.send([ev]))
        assert called == {"post": False, "disk": False}
    finally:
        otel_mod._post_json = original_post
        otel_mod.OtlpTransport.save_to_disk = original_save


def test_record_counter_and_snapshot():
    """record_counter 累计, snapshot 取快照, reset 清空。"""
    reset_counters()
    record_counter("tok", 5)
    record_counter("tok", 3)
    assert snapshot_counters() == {"tok": 8}
    reset_counters()
    assert snapshot_counters() == {}


def test_span_stack_nested():
    """record_span/end_span 支持嵌套 (LIFO 弹栈)。"""
    import tuan_cli.ports.telemetry.otel as otel_mod

    otel_mod._tls.spans = []
    outer = record_span("outer", {"a": 1})
    inner = record_span("inner", {"b": 2})
    assert outer.start <= inner.start
    assert otel_mod._current_stack() == [outer, inner]
    end_span()
    assert otel_mod._current_stack() == [outer]
    end_span()
    assert otel_mod._current_stack() == []
    # 空栈上 end_span 安全 no-op
    end_span()
    assert otel_mod._current_stack() == []
