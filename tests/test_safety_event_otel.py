# -*- coding: utf-8 -*-
"""B9 ``safety_event_otel`` —— 安全事件标准 OTel schema 导出测试。

对标 Claude Code 的 ``claude_code.safety_event`` / ``tool_decision`` OTel 事件。
本测试验证:

1. 序列化正确性: ``CorrelationAlert`` -> ``claude_code.safety_event``,
   ``AuditRecord`` -> ``tool_decision``, 字段映射与截断。
2. 零遥测默认: 未启用时 ``record_*_globally`` 立即返回 None, 不缓冲不发送。
3. 导出契约: 无 transport 时 ``export()`` no-op 返回 0; 有 transport 时发送
   并清空缓冲; 同步/异步/落盘三种 transport 契约都兼容。
4. 失败静默: transport 抛异常时 ``export()`` 返回 0 且缓冲保留 (不丢数据)。
5. 有界缓冲: 超过 max_buffer 时丢弃最旧, ``dropped_total`` 计数。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tuan_cli.core.audit_correlation import CorrelationAlert  # noqa: E402
from tuan_cli.core.security_auditor import AuditRecord  # noqa: E402
from tuan_cli.ports.telemetry import safety_events as se  # noqa: E402
from tuan_cli.ports.telemetry.types import EnrichedTelemetryEvent  # noqa: E402


# ---------------------------------------------------------------- fixtures


def _make_alert(**over: Any) -> CorrelationAlert:
    base = dict(
        kind="burst",
        fingerprint="cmd:rm",
        module="security_gate",
        action="deny",
        severity="high",
        count=5,
        sessions=("s1", "s2"),
        message="repeated denied command rm -rf",
        first_ts=1000.0,
        last_ts=2000.0,
    )
    base.update(over)
    return CorrelationAlert(**base)


def _make_record(**over: Any) -> AuditRecord:
    base = dict(
        seq=42,
        ts=1500.0,
        module="security_gate",
        action="deny",
        severity="critical",
        input_summary="rm -rf /tmp/x",
        reasons=["deny_by_rule", "no_allow"],
        session_id="sess-7",
        agent_id="a1",
        prev_hash="h0",
        record_hash="h42",
    )
    base.update(over)
    return AuditRecord(**base)


# ---------------------------------------------------------------- 序列化


def test_alert_serializes_to_claude_code_safety_event():
    ev = se.SafetyEventExporter().record_alert(_make_alert())
    assert ev is not None
    assert ev.event == se.EVENT_SAFETY  # claude_code.safety_event
    p = ev.properties
    assert p["event_type"] == "safety_event"
    assert p["alert_kind"] == "burst"
    assert p["fingerprint"] == "cmd:rm"
    assert p["module"] == "security_gate"
    assert p["action"] == "deny"
    assert p["severity"] == "high"
    assert p["count"] == 5
    assert p["sessions_count"] == 2
    assert "s1" in p["sessions"]
    assert p["message"].startswith("repeated denied")
    assert ev.timestamp == 1000.0


def test_record_serializes_to_tool_decision():
    ev = se.SafetyEventExporter().record_tool_decision(_make_record())
    assert ev is not None
    assert ev.event == se.EVENT_TOOL_DECISION  # tool_decision
    p = ev.properties
    assert p["event_type"] == "tool_decision"
    assert p["module"] == "security_gate"
    assert p["action"] == "deny"
    assert p["severity"] == "critical"
    assert p["seq"] == 42
    assert "deny_by_rule" in p["reasons"]
    assert ev.context.get("session_id") == "sess-7"


def test_record_truncates_input_summary():
    rec = _make_record(input_summary="x" * 5000)
    ev = se.SafetyEventExporter().record_tool_decision(rec)
    assert ev is not None
    assert len(ev.properties["input_summary"]) <= 500


def test_non_safety_object_returns_none():
    """既非 alert 也非 record 的对象 (缺全部关键字段) -> None, 不产生垃圾事件。"""
    ex = se.SafetyEventExporter()
    assert ex.record_alert(object()) is None
    assert ex.record_tool_decision(object()) is None


# ---------------------------------------------------------------- 零遥测


def test_globally_disabled_by_default_no_buffer():
    """未启用时 record_*_globally 立即返回 None —— 本地零遥测优先, 零缓冲。"""
    try:
        se._config_enabled = None
        assert se.is_export_enabled() is False
        assert se.record_alert_globally(_make_alert()) is None
        assert se.record_tool_decision_globally(_make_record()) is None
        ex = se.global_exporter()
        assert ex.pending_count == 0
    finally:
        se.reset_global_exporter_for_tests()


def test_globally_enabled_via_flag_buffers():
    """显式启用后 record_*_globally 进入全局导出器缓冲。"""
    try:
        se.reset_global_exporter_for_tests()
        se._config_enabled = True
        se.record_alert_globally(_make_alert())
        se.record_tool_decision_globally(_make_record())
        ex = se.global_exporter()
        assert ex.pending_count == 2
    finally:
        se.reset_global_exporter_for_tests()


# ---------------------------------------------------------------- 导出契约


def test_export_noop_without_transport():
    ex = se.SafetyEventExporter()
    ex.record_alert(_make_alert())
    assert ex.export() == 0  # 无 transport -> no-op
    assert ex.pending_count == 1  # 缓冲保留


def test_export_sync_transport_sends_and_clears():
    sent: list[list[EnrichedTelemetryEvent]] = []

    class SyncT:
        def send(self, events: list[EnrichedTelemetryEvent]) -> None:
            sent.append(events)

    ex = se.SafetyEventExporter(transport=SyncT())
    ex.record_alert(_make_alert())
    ex.record_tool_decision(_make_record())
    n = ex.export()
    assert n == 2
    assert sent and len(sent[0]) == 2
    assert ex.pending_count == 0
    assert ex.sent_total == 2


def test_export_async_transport():
    sent: list[list[EnrichedTelemetryEvent]] = []

    class AsyncT:
        async def send(self, events: list[EnrichedTelemetryEvent]) -> None:
            sent.append(events)

    ex = se.SafetyEventExporter(transport=AsyncT())
    ex.record_alert(_make_alert())
    ex.export()
    # asyncio.run 已在 _send 内执行, 同步断言即可
    assert sent and len(sent[0]) == 1


def test_export_transport_error_silent_and_keeps_buffer():
    """transport 抛异常: export 返回 0, 缓冲保留 (不丢数据), 不抛给调用方。"""

    class BadT:
        def send(self, events: list[EnrichedTelemetryEvent]) -> None:
            raise RuntimeError("boom")

    ex = se.SafetyEventExporter(transport=BadT())
    ex.record_alert(_make_alert())
    assert ex.export() == 0
    assert ex.pending_count == 1  # 缓冲保留


def test_export_save_to_disk_fallback():
    saved: list[list[EnrichedTelemetryEvent]] = []

    class DiskT:
        def save_to_disk(self, events: list[EnrichedTelemetryEvent]) -> None:
            saved.append(events)

    ex = se.SafetyEventExporter(transport=DiskT())
    ex.record_alert(_make_alert())
    assert ex.export() == 1
    assert saved and len(saved[0]) == 1


# ---------------------------------------------------------------- 有界缓冲


def test_bounded_buffer_drops_oldest():
    ex = se.SafetyEventExporter(max_buffer=3)
    for i in range(5):
        ex.record_alert(_make_alert(first_ts=float(i)))
    assert ex.pending_count == 3
    assert ex.dropped_total == 2
    events = ex.pending_events()
    # 保留的是最新 3 条
    assert len(events) == 3
    assert events[0].timestamp == 2.0
    assert events[-1].timestamp == 4.0


# ---------------------------------------------------------------- 真实接线
# 通过真实 SecurityAuditor 验证: 未启用时零缓冲, 启用后审计决策被记录。


def test_security_auditor_wiring_disabled_by_default(tmp_path):
    """真实审计链: 未启用时 record() 不产生任何 safety 事件 (零遥测)。"""
    from tuan_cli.core.security_auditor import SecurityAuditor

    try:
        se.reset_global_exporter_for_tests()
        se._config_enabled = None
        aud = SecurityAuditor(home=tmp_path, session_id="s", agent_id="a")
        aud.record("security_gate", "deny", "high", "rm -rf /tmp")
        ex = se.global_exporter()
        assert ex.pending_count == 0  # 未启用 -> 不缓冲
    finally:
        se.reset_global_exporter_for_tests()


def test_security_auditor_wiring_enabled(tmp_path):
    """真实审计链: 启用后 record() 的决策进入全局导出器 (tool_decision)。"""
    from tuan_cli.core.security_auditor import SecurityAuditor

    try:
        se.reset_global_exporter_for_tests()
        se._config_enabled = True
        aud = SecurityAuditor(home=tmp_path, session_id="s", agent_id="a")
        aud.record("security_gate", "deny", "high", "rm -rf /tmp")
        ex = se.global_exporter()
        events = ex.pending_events()
        assert len(events) >= 1
        assert events[-1].event == se.EVENT_TOOL_DECISION
        assert events[-1].properties["action"] == "deny"
    finally:
        se.reset_global_exporter_for_tests()
