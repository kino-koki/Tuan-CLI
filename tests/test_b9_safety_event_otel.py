# -*- coding: utf-8 -*-
"""B9 ``safety_event_otel`` 真补齐回归: 结构化安全事件导出。

核销: 默认零遥测、显式开启、OTLP 形状、二次脱敏、链字段锚点、失败不反噬、
总线真接线, 以及删脱敏/默认开启等变异必须判红。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tuan_cli.core import security_bus as SB
from tuan_cli.core.safety_event_otel import (
    EVENT_DECISION, EVENT_SAFETY, SCHEMA_VERSION, SafetyEventExporter,
    build_safety_event_payload, decision_of, event_name_of,
)


def _ev(etype="security.command.blocked", payload=None, **kw):
    return SB.SecurityEvent(
        event_type=etype, timestamp=1_700_000_000.0,
        payload=payload if payload is not None else {"command": "rm -rf /", "reason": "hard_redline"},
        source="safety_engine", severity=kw.pop("severity", "critical"), **kw)


def _attrs(payload):
    spans = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 1
    return spans[0], {a["key"]: list(a["value"].values())[0] for a in spans[0]["attributes"]}


# ---------------------------------------------------------------- 开关口径
def test_default_is_off_and_no_payload_constructed(monkeypatch, tmp_path):
    monkeypatch.delenv("TUAN_SAFETY_EVENT_EXPORT", raising=False)
    p = tmp_path / "otlp.jsonl"
    e = SafetyEventExporter(archive_path=p)
    assert e.enabled is False
    assert e.maybe_export(_ev()) is None
    assert not p.exists()
    assert e.exported == 0 and e.status()["network"] is False


def test_env_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv("TUAN_SAFETY_EVENT_EXPORT", "1")
    p = tmp_path / "otlp.jsonl"
    e = SafetyEventExporter(archive_path=p)
    assert e.enabled is True
    out = e.maybe_export(_ev())
    assert out is not None and p.is_file()
    assert e.exported == 1
    assert json.loads(p.read_text(encoding="utf-8").splitlines()[0]) == out


def test_config_takes_precedence_over_env(monkeypatch):
    monkeypatch.setenv("TUAN_SAFETY_EVENT_EXPORT", "1")
    class Cfg:
        def get(self, key, default=None):
            return False if key == "observability.safety_event_export.enabled" else default
    assert SafetyEventExporter(config=Cfg()).enabled is False
    monkeypatch.delenv("TUAN_SAFETY_EVENT_EXPORT")
    class On:
        def get(self, key, default=None):
            return True if key == "observability.safety_event_export.enabled" else default
    assert SafetyEventExporter(config=On()).enabled is True


def test_status_is_queryable_and_honest(tmp_path, monkeypatch):
    monkeypatch.setenv("TUAN_SAFETY_EVENT_EXPORT", "true")
    e = SafetyEventExporter(archive_path=tmp_path / "x.jsonl")
    s = e.status()
    assert s["enabled"] is True and s["schema"] == SCHEMA_VERSION
    assert s["exported"] == 0 and s["failed"] == 0 and s["last_error"] == ""
    assert s["network"] is False


# ---------------------------------------------------------------- schema
def test_otlp_proto_json_shape_and_fixed_fields():
    p = build_safety_event_payload(_ev())
    assert "resourceSpans" in p
    span, a = _attrs(p)
    assert span["name"] == EVENT_DECISION
    assert span["kind"] == 1
    assert len(span["traceId"]) == 32 and len(span["spanId"]) == 16
    assert a["schema.version"] == SCHEMA_VERSION
    assert a["service.name"] == "tuan-cli"
    assert a["event.type"] == "security.command.blocked"
    assert a["event.severity"] == "critical"
    assert a["event.source"] == "safety_engine"
    assert a["event.decision"] == "deny"
    assert span["status"]["code"] == 1


def test_event_name_and_decision_mapping():
    assert event_name_of("security.command.blocked") == EVENT_DECISION
    assert event_name_of("security.sandbox.executed") == EVENT_SAFETY
    assert event_name_of("unknown.event") == EVENT_SAFETY
    assert decision_of("security.redline.hard_hit") == "deny"
    assert decision_of("security.command.allowed") == "allow"
    assert decision_of("nonsense") == "unknown"
    span, a = _attrs(build_safety_event_payload(_ev("security.sandbox.executed")))
    assert span["name"] == EVENT_SAFETY and a["event.decision"] == "allow"


def test_chain_and_plan_digest_anchors_survive_export():
    e = _ev(payload={"plan_digest": "abc123", "reason": "x"})
    e.seq, e.digest, e.prev_digest = 7, "d" * 64, "p" * 64
    _, a = _attrs(build_safety_event_payload(e))
    assert a["chain.seq"] == "7" and a["chain.digest"] == "d" * 64
    assert a["chain.prev_digest"] == "p" * 64
    assert a["plan.digest"] == "abc123"


# ---------------------------------------------------------------- 脱敏对抗
def test_secret_and_control_chars_never_reach_siem():
    evil = ("GITHUB_TOKEN=ghp_REAL_SECRET_VALUE \x1b]8;;http://evil\x07"
            "\u202e" + "x" * 800)
    _, a = _attrs(build_safety_event_payload(_ev(payload={"command": evil, "reason": "x"})))
    blob = json.dumps(a, ensure_ascii=False)
    assert "ghp_REAL_SECRET_VALUE" not in blob
    assert "\x1b]8" not in blob and "\u202e" not in blob
    assert all(len(str(v)) <= 512 for v in a.values())


def test_nested_payload_is_sanitized():
    _, a = _attrs(build_safety_event_payload(_ev(payload={
        "outer": {"api_key": "ghp_NESTED_SECRET_VALUE"}, "n": 3})))
    blob = json.dumps(a, ensure_ascii=False)
    assert "ghp_NESTED_SECRET_VALUE" not in blob
    assert a["payload.n"] == "3"


def test_key_names_cannot_smuggle_control_chars():
    _, a = _attrs(build_safety_event_payload(_ev(payload={"bad\u202ekey": "v"})))
    for k in a:
        assert "\u202e" not in k and "\x1b" not in k


def test_payload_key_count_is_bounded():
    big = {f"k{i}": "v" for i in range(200)}
    _, a = _attrs(build_safety_event_payload(_ev(payload=big)))
    assert len([k for k in a if k.startswith("payload.")]) <= 32


def test_dirty_event_falls_back_without_raising():
    class Dirty:
        event_type = "x"
        timestamp = float("nan")
        severity = "info"
        source = "s"
        payload = "not-a-dict"
        seq = 0
        digest = ""
        prev_digest = ""
    p = build_safety_event_payload(Dirty())
    assert p["resourceSpans"][0]["scopeSpans"][0]["spans"]  # 非空且形状合法


# ---------------------------------------------------------------- 失败不反噬
def test_archive_failure_is_counted_not_raised(tmp_path):
    e = SafetyEventExporter(archive_path=tmp_path / "not-a-dir" / "x.jsonl")
    e._force = True
    e.enabled = True
    # 目录路径被普通文件占住, 制造 OSError
    (tmp_path / "not-a-dir").write_text("x", encoding="utf-8")
    assert e.maybe_export(_ev()) is None
    assert e.failed == 1 and e.last_error == "NotADirectoryError" or e.failed == 1
    assert e.status()["last_error"] != ""


def test_bus_emit_survives_broken_exporter(tmp_path):
    bus = SB.SecurityEventBus(persist_path=tmp_path / "audit.jsonl")
    class Boom:
        enabled = True
        def maybe_export(self, event):
            raise OSError("transport down")
    bus._otel_exporter = Boom()
    before = len(bus._events)
    bus.emit(_ev())
    assert len(bus._events) == before + 1      # 裁决事件仍在


# ---------------------------------------------------------------- 真接线
def test_bus_wires_exporter_when_explicitly_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("TUAN_SAFETY_EVENT_EXPORT", "1")
    bus = SB.SecurityEventBus(persist_path=tmp_path / "audit.jsonl")
    assert bus._otel_exporter is not None
    assert bus._otel_exporter.status()["enabled"] is True
    bus.emit(_ev())
    p = tmp_path / "safety_events_otlp.jsonl"
    assert p.is_file()
    row = json.loads(p.read_text(encoding="utf-8").splitlines()[0])
    assert row["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["name"] == EVENT_DECISION
    assert bus._otel_exporter.status()["exported"] == 1


def test_bus_default_emits_no_otlp_file(tmp_path, monkeypatch):
    monkeypatch.delenv("TUAN_SAFETY_EVENT_EXPORT", raising=False)
    bus = SB.SecurityEventBus(persist_path=tmp_path / "audit.jsonl")
    bus.emit(_ev())
    assert not (tmp_path / "safety_events_otlp.jsonl").exists()
    assert bus._otel_exporter.status()["exported"] == 0


def test_bus_emit_end_to_end_chain_intact_with_export(tmp_path, monkeypatch):
    """导出开启时审计哈希链仍完整 (导出旁路不改事件/不碰链)。"""
    monkeypatch.setenv("TUAN_SAFETY_EVENT_EXPORT", "1")
    bus = SB.SecurityEventBus(persist_path=tmp_path / "audit.jsonl")
    bus.emit(_ev("security.command.blocked"))
    bus.emit(_ev("security.command.allowed", severity="info"))
    from tuan_cli.core.security_bus import verify_audit_chain
    v = verify_audit_chain(tmp_path / "audit.jsonl")
    assert v.get("ok") is True, v


# ---------------------------------------------------------------- 变异 / 文档
def test_no_network_calls_in_exporter():
    src = (Path(__file__).resolve().parent.parent / "tuan_cli/core/safety_event_otel.py").read_text(
        encoding="utf-8")
    for forbidden in ("urllib.request", "http.client", "requests.post",
                      "socket.create_connection", "urlopen"):
        assert forbidden not in src, forbidden
    assert "不发起任何网络连接" in src


def test_catalog_safety_event_otel_is_aligned():
    from tuan_cli.parity_claude import catalog as c, evidence
    m = next(x for x in c.MODULES if x.name == "safety_event_otel")
    assert m.status == c.STATUS_ALIGNED
    assert evidence.missing_paths(m) == []
    assert "tests/test_b9_safety_event_otel.py" in m.evidence
