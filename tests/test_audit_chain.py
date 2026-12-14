"""事件总线 JSONL 的 append-only 哈希链回归。

项目原有的 ``SecurityAuditor`` 加密日志已有 HMAC 链; 但 ``SecurityEventBus``
持久化的 ``security-audit.jsonl`` (``tuan sandbox trace`` 读的那条) 此前只是
逐行 JSON, 改一行 / 删一行 / 重排都看不出来。本轮给它补可离线核验的哈希链,
并把执行终态事件的 plan_digest 一起纳入摘要。
"""
from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from tuan_cli.core import security_bus as sb


def _event(i: int) -> sb.SecurityEvent:
    return sb.SecurityEvent(
        event_type=sb.SecurityEventType.SANDBOX_EXECUTED,
        timestamp=1_700_000_000.0 + i,
        payload={"command": f"cmd-{i}", "plan_digest": f"{i:064x}",
                 "enforced": True},
        source="sandbox-exec", severity="info")


def _emit(bus: sb.SecurityEventBus, n: int) -> None:
    for i in range(n):
        bus.emit(_event(i))
        bus.flush()


# ================================================================ 基本链
def test_chain_fields_are_only_on_persisted_events():
    e = _event(0)
    assert set(e.to_dict()) == {"event_type", "timestamp", "source",
                                "severity", "payload"}
    assert sb.canonical_for_chain(e.to_dict()) == json.dumps(
        e.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def test_chain_is_contiguous_and_verifiable(tmp_path: Path):
    p = tmp_path / "audit.jsonl"
    bus = sb.SecurityEventBus(persist_path=p)
    _emit(bus, 6)
    lines = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    assert len(lines) == 6
    assert [x["seq"] for x in lines] == list(range(1, 7))
    assert lines[0]["prev_digest"] == sb.GENESIS
    for a, b in zip(lines, lines[1:]):
        assert b["prev_digest"] == a["digest"]
        assert b["digest"] == sb.chain_digest(b, a["digest"], b["seq"])
    r = sb.verify_audit_chain(p)
    assert r["ok"] and r["lines"] == 6 and r["first_bad_line"] is None
    assert r["head"] == lines[-1]["digest"]


def test_chain_resumes_across_bus_instances(tmp_path: Path):
    p = tmp_path / "audit.jsonl"
    _emit(sb.SecurityEventBus(persist_path=p), 3)
    _emit(sb.SecurityEventBus(persist_path=p), 2)
    lines = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    assert [x["seq"] for x in lines] == [1, 2, 3, 4, 5]
    assert sb.verify_audit_chain(p)["ok"]


# ================================================================ 篡改检测
def _tamper(tmp_path: Path, mutate) -> tuple[Path, dict]:
    p = tmp_path / "audit.jsonl"
    _emit(sb.SecurityEventBus(persist_path=p), 5)
    lines = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    mutate(lines)
    q = tmp_path / "tampered.jsonl"
    q.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n",
                 encoding="utf-8")
    return q, sb.verify_audit_chain(q)


def test_detect_content_edit(tmp_path: Path):
    q, r = _tamper(tmp_path, lambda ls: ls[2].update(enforced=False))
    assert not r["ok"] and r["first_bad_line"] == 3
    assert "digest=不匹配" in r["reason"]


def test_detect_deleted_middle_line(tmp_path: Path):
    q, r = _tamper(tmp_path, lambda ls: ls.pop(2))
    assert not r["ok"] and "链断裂" in r["reason"]


def test_detect_reorder(tmp_path: Path):
    q, r = _tamper(tmp_path, lambda ls: ls.insert(0, ls.pop(3)))
    assert not r["ok"] and "链断裂" in r["reason"]


def test_detect_seq_jump(tmp_path: Path):
    q, r = _tamper(tmp_path, lambda ls: ls[3].update(seq=99))
    assert not r["ok"] and "seq=99" in r["reason"]


def test_detect_invalid_json(tmp_path: Path):
    p = tmp_path / "bad.jsonl"
    p.write_text('{"digest": "x"\n', encoding="utf-8")
    r = sb.verify_audit_chain(p)
    assert not r["ok"] and r["first_bad_line"] == 1
    assert "非法 JSON" in r["reason"]


def test_missing_file_is_not_reported_as_chain_failure(tmp_path: Path):
    r = sb.verify_audit_chain(tmp_path / "never-created.jsonl")
    assert r["ok"] and r["lines"] == 0 and "尚不存在" in r["reason"]


def test_legacy_lines_are_not_claimed_as_verified(tmp_path: Path):
    """旧格式行不冒充已核验, 但与新链行混排时也不得静默放行断裂。"""
    p = tmp_path / "legacy.jsonl"
    p.write_text(json.dumps({"event_type": "old", "payload": {}}) + "\n",
                 encoding="utf-8")
    r = sb.verify_audit_chain(p)
    assert r["ok"] and not r["has_chain"] and "旧格式" in r["reason"]


# ================================================================ 可观测面
def test_trace_json_exposes_chain_result(tmp_path: Path, monkeypatch):
    p = tmp_path / "audit.jsonl"
    bus = sb.SecurityEventBus(persist_path=p)
    _emit(bus, 3)
    monkeypatch.setattr(sb, "get_security_bus", lambda *a, **k: bus)
    from tuan_cli.cli.cmd_sandbox import _sandbox_trace
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = _sandbox_trace(SimpleNamespace(json=True, limit=20))
    assert rc == 0
    d = json.loads(buf.getvalue())
    assert d["chain"]["ok"] and d["chain"]["lines"] == 3
    assert d["records"], "执行终态记录应能同时回读"
