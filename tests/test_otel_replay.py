# -*- coding: utf-8 -*-
"""OTLP 磁盘兜底重放的真实回归。

锁定 ``retry_disk_events`` 从空壳变成可验证链路:
JSONL 严格校验 → 分批导出 → 退避重试 → 原子写回剩余行 → 结构化统计。
所有网络/SDK 出口都打桩, 只认本地文件与返回的证据。
"""
from __future__ import annotations

import asyncio
import json

import pytest

from tuan_cli.ports.telemetry import otel
from tuan_cli.ports.telemetry.types import EnrichedTelemetryEvent

_ZERO_BACKOFFS = (0, 0, 0)


def _ev(name: str = "agent.run", n: int = 0) -> EnrichedTelemetryEvent:
    return EnrichedTelemetryEvent(
        event=name, timestamp=1_700_000_000.0 + n,
        properties={"model": "x", "n": n}, context={"app": "t"},
    )


@pytest.fixture(autouse=True)
def _no_otel_sdk(monkeypatch):
    monkeypatch.setattr(otel, "otel_available", lambda: False)


def _transport(tmp_path, post_ok=True):
    path = tmp_path / "otel.jsonl"
    calls = []

    def fake_post(url, payload):
        calls.append((url, payload))
        return post_ok

    import tuan_cli.ports.telemetry.otel as mod
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(mod, "_post_json", fake_post)
    t = mod.OtlpTransport(endpoint="http://collector.invalid/v1/traces",
                          fallback_path=str(path))
    return t, path, calls, monkeypatch


def test_replay_success_clears_file_and_reports_evidence(tmp_path):
    t, path, calls, mp = _transport(tmp_path, post_ok=True)
    try:
        t.save_to_disk([_ev(), _ev("tool.read", 1)])
        assert len(path.read_text().strip().splitlines()) == 2
        asyncio.run(t.retry_disk_events(backoffs=_ZERO_BACKOFFS))
        s = t.last_retry_stats
        assert s["read"] == 2 and s["sent"] == 2 and s["failed"] == 0
        assert s["batches"] == 1 and s["ok"] == 1
        assert path.read_text().strip() == ""   # 成功行被移除, 文件不留尾巴
        assert len(calls) == 1
        spans = calls[0][1]["resourceSpans"][0]["scopeSpans"][0]["spans"]
        assert {sp["name"] for sp in spans} == {"agent.run", "tool.read"}
        assert not list(tmp_path.glob("*.retry-tmp"))
    finally:
        mp.undo()


def test_replay_failure_keeps_lines_with_attempt_counter(tmp_path):
    t, path, calls, mp = _transport(tmp_path, post_ok=False)
    try:
        asyncio.run(t.send([_ev()]))   # send 自身失败 -> 落盘
        calls.clear()
        # 重放: 3 档退避 => 共 4 次导出尝试 (全 0ms 便于回归)
        asyncio.run(t.retry_disk_events(backoffs=_ZERO_BACKOFFS))
        s = t.last_retry_stats
        assert s["failed"] == 1 and s["sent"] == 0 and s["ok"] == 0
        assert len(calls) == 4
        lines = path.read_text().strip().splitlines()
        assert len(lines) == 1 and json.loads(lines[0])["_attempts"] == 1
        # 第二次重放不追加、只把计数推进
        asyncio.run(t.retry_disk_events(backoffs=_ZERO_BACKOFFS))
        assert len(path.read_text().strip().splitlines()) == 1
        assert json.loads(path.read_text().strip())["_attempts"] == 2
    finally:
        mp.undo()


def test_replay_drops_exhausted_and_malformed_lines(tmp_path):
    t, path, calls, mp = _transport(tmp_path, post_ok=False)
    try:
        path.write_text(
            "\n".join([
                json.dumps({"event": "a", "ts": 1.0, "properties": {},
                            "context": {}, "_attempts": 99}),
                "{not json",
                json.dumps({"event": "b", "ts": True, "properties": {},
                            "context": {}}),
                json.dumps({"event": "c", "ts": 1.0, "properties": {"bad": [1]},
                            "context": {}}),
            ]) + "\n", encoding="utf-8")
        asyncio.run(t.retry_disk_events(backoffs=_ZERO_BACKOFFS))
        s = t.last_retry_stats
        assert s["read"] == 4
        assert s["dropped_exhausted"] == 1
        assert s["dropped_malformed"] == 3
        assert s["sent"] == 0 and s["failed"] == 0 and s["ok"] == 0
        assert path.read_text().strip() == ""
        assert calls == []  # 没有可投的事件就不打网络
    finally:
        mp.undo()


def test_replay_batches_and_does_not_reappend_on_failure(tmp_path):
    t, path, calls, mp = _transport(tmp_path, post_ok=False)
    try:
        t.save_to_disk([_ev("e%d" % i, i) for i in range(130)])
        before = len(path.read_text().strip().splitlines())
        asyncio.run(t.retry_disk_events(backoffs=_ZERO_BACKOFFS))
        s = t.last_retry_stats
        assert s["read"] == 130 and s["batches"] == 3 and s["failed"] == 130
        after = path.read_text().strip().splitlines()
        assert len(after) == before == 130   # 没有二次落盘膨胀
        assert all(json.loads(x)["_attempts"] == 1 for x in after)
    finally:
        mp.undo()


def test_replay_uses_sdk_branch_when_available(tmp_path, monkeypatch):
    monkeypatch.setattr(otel, "otel_available", lambda: True)
    seen = []
    monkeypatch.setattr(otel.OtlpTransport, "_send_via_sdk",
                        lambda self, events: seen.extend(events))
    path = tmp_path / "otel.jsonl"
    t = otel.OtlpTransport(fallback_path=str(path))
    t.save_to_disk([_ev()])
    asyncio.run(t.retry_disk_events(backoffs=_ZERO_BACKOFFS))
    assert [e.event for e in seen] == ["agent.run"]
    assert t.last_retry_stats["sent"] == 1
    assert path.read_text().strip() == ""


def test_replay_without_fallback_path_is_zero_stats():
    t = otel.OtlpTransport()
    asyncio.run(t.retry_disk_events(backoffs=_ZERO_BACKOFFS))
    assert t.last_retry_stats == {"read": 0, "sent": 0, "failed": 0,
                                  "batches": 0, "dropped_malformed": 0,
                                  "dropped_exhausted": 0, "ok": 0}


def test_sink_retry_delegates_to_transport(tmp_path):
    """sink.retry_disk_events() 必须真的把控制权交给 transport 重放。"""
    from tuan_cli.ports.telemetry.sink import EventSink, EventSinkContextOptions

    path = tmp_path / "otel.jsonl"
    t = otel.OtlpTransport(fallback_path=str(path))
    t.save_to_disk([_ev()])
    sink = EventSink(t, EventSinkContextOptions(app_name="t", version="0"))
    import tuan_cli.ports.telemetry.otel as mod
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(mod, "_post_json", lambda url, payload: True)
        asyncio.run(sink.retry_disk_events())
        assert path.read_text().strip() == ""
        assert t.last_retry_stats["sent"] == 1
    finally:
        mp.undo()


def test_disk_event_rejects_nonprimitive_and_unsafe_numbers():
    assert otel._disk_event_from_json({"event": "x", "ts": 1.0,
                                      "properties": {}, "context": {}}) is not None
    assert otel._disk_event_from_json(None) is None
    assert otel._disk_event_from_json({"event": "", "ts": 1.0}) is None
    assert otel._disk_event_from_json({"event": "x", "ts": float("inf")}) is None
    assert otel._disk_event_from_json({"event": "x", "ts": True}) is None
    assert otel._disk_event_from_json({"event": "x", "ts": 1.0,
                                      "properties": {"nested": [1]}}) is None
    assert otel._disk_event_from_json({"event": "x", "ts": 1.0,
                                      "context": {"n": 2**60}}) is None
