"""审计日志后端测试。"""

from __future__ import annotations

import json

import pytest

from tuan_cli.audit.store import (
    AuditStore, AuditQuery, redact, _redact_text,
)
from tuan_cli.audit.plugin import AuditPlugin
from tuan_cli.core.kernel import Kernel


# ---------------------------------------------------------------- 脱敏

def test_redact_masks_api_key():
    out = redact({"api_key": "sk-1234567890abcdef", "model": "deepseek"})
    assert out["api_key"] == "***"
    assert out["model"] == "deepseek"


def test_redact_masks_nested_and_lists():
    out = redact({
        "auth": {"token": "abc123secret"},
        "items": [{"password": "hunter2"}, {"name": "ok"}],
    })
    assert out["auth"]["token"] == "***"
    assert out["items"][0]["password"] == "***"
    assert out["items"][1]["name"] == "ok"


def test_redact_text_catches_bearer_and_sk():
    txt = "call with Bearer eyJhbGciOiJIUzI1NiIs and sk-ABCdefGHIjklMNO"
    red = _redact_text(txt)
    assert "eyJhbGci" not in red
    assert "sk-ABCdefGHI" not in red
    assert "***" in red


def test_redact_masks_compound_suffix_names():
    """复合名末段命中: user_api_key / session_token / db_password 都要脱敏。"""
    out = redact({
        "user_api_key": "sk-live-1234567890abcd",
        "session_token": "sess-abc123xyz",
        "db_password": "hunter2-secret",
        "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----",
        "x.api.key": "nested-dot-key",
    })
    assert out["user_api_key"] == "***"
    assert out["session_token"] == "***"
    assert out["db_password"] == "***"
    assert out["private_key"] == "***"
    assert out["x.api.key"] == "***"


def test_redact_does_not_mask_lookalike_names():
    """回归: endswith('key') 曾把 monkey / turkey / session_id 误打成 ***。

    审计日志是给排障用的 —— 把正常字段脱敏成 *** 等于让审计失效。
    """
    out = redact({
        "monkey": "patched-attr",
        "turkey": "3.2",
        "donkey": "kong",
        "keyboard_layout": "us",
        "monkeypatch": "fixture-name",
        "session_id": "sess_20261015_abc",
        "key_id": "key-000123",
        "cookie_name": "remember_me",
        "tokenizer": "tiktoken-cl100k",
        "hockey_score": 5,
    })
    assert out == {
        "monkey": "patched-attr",
        "turkey": "3.2",
        "donkey": "kong",
        "keyboard_layout": "us",
        "monkeypatch": "fixture-name",
        "session_id": "sess_20261015_abc",
        "key_id": "key-000123",
        "cookie_name": "remember_me",
        "tokenizer": "tiktoken-cl100k",
        "hockey_score": 5,
    }


def test_redact_keeps_value_side_masking_for_benign_keys():
    """键名干净但值里嵌着密钥时, 值侧正则仍要兜底脱敏。"""
    out = redact({"note": "user said password=hunter2secret in chat"})
    assert "hunter2secret" not in out["note"]
    assert "***" in out["note"]


def test_redact_masks_whole_subtree_under_sensitive_key():
    """敏感键下的容器: 内层键名不敏感也不能漏明文。"""
    out = redact({
        "password": {"value": "hunter2", "hint": "pet name"},
        "credentials": [{"user": "alice", "pass": "s3cr3t"}],
    })
    assert out["password"] == {"value": "***", "hint": "***"}
    assert out["credentials"] == [{"user": "***", "pass": "***"}]


def test_redact_keeps_empty_and_none_under_sensitive_key():
    out = redact({"token": {"value": ""}, "api_key": None})
    assert out["token"] == {"value": ""}
    assert out["api_key"] is None


# ---------------------------------------------------------------- 落盘

def test_log_persists_and_excludes_raw(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    store.log("tool.executed", {"name": "run_shell", "api_key": "sk-secret", "status": "ok"})
    store.close()
    log_file = tmp_path / "audit" / "audit.log"
    assert log_file.exists()
    line = log_file.read_text(encoding="utf-8").strip().splitlines()[-1]
    rec = json.loads(line)
    # 落盘内容必须已脱敏, 明文密钥绝不出现
    assert "sk-secret" not in line
    assert rec["payload"]["api_key"] == "***"
    assert rec["payload"]["name"] == "run_shell"
    assert rec["type"] == "tool.executed"


def test_raw_not_leaked_in_memory(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    store.log("model.request", {"model": "gpt-4o", "api_key": "sk-raw"})
    ev = store.recent(1)[0]
    # 内存 raw 保留原文 (供调试), 但 to_line 落盘只用 payload (脱敏)
    assert ev.raw.get("api_key") == "sk-raw"
    assert "sk-raw" not in ev.to_line()


# ---------------------------------------------------------------- 查询

def test_query_filters_by_type(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    store.log("tool.executed", {"name": "a"})
    store.log("model.response", {"model": "x"})
    store.log("tool.executed", {"name": "b"})
    by_tool = store.query(AuditQuery(types=("tool.executed",)))
    assert len(by_tool) == 2
    assert all(e.type == "tool.executed" for e in by_tool)


def test_query_filters_by_keyword(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    store.log("task.started", {"job_id": "j-1", "task": "build"})
    store.log("task.started", {"job_id": "j-2", "task": "deploy"})
    hits = store.query(AuditQuery(keyword="deploy"))
    assert len(hits) == 1
    assert hits[0].payload["job_id"] == "j-2"


# ---------------------------------------------------------------- 插件接入

def test_audit_plugin_subscribes_and_logs(tmp_path):
    kernel = Kernel()
    # 提供一个临时 home 的 config 桩
    class _Cfg:
        home = tmp_path / "home"
        mode = "standard"
        def get(self, k, d=None):
            if k == "audit.enabled":
                return True
            if k == "audit.persist":
                return True
            return d
    kernel.provide("config", _Cfg())
    plugin = AuditPlugin()
    plugin.activate(kernel)
    # 通配订阅: 任意 emit 都应被审计捕获
    kernel.emit("tool.executed", {"name": "run_shell", "status": "ok", "token": "sk-x"})
    events = plugin.store.recent()
    assert any(e.type == "tool.executed" for e in events)
    # 敏感字段已脱敏
    ev = next(e for e in events if e.type == "tool.executed")
    assert ev.payload.get("token") == "***"
    # 跳过类型不被记录
    assert not any(e.type == "turn.step" for e in plugin.store.recent(50))


# ---------------------------------------------------------------- 去重 / limit / stats

def test_query_dedupes_buffer_and_disk(tmp_path):
    """回归: 缓冲与落盘合并时同一 seq 只计一次, 不翻倍。"""
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    for i in range(3):
        store.log("tool.executed", {"n": i})
    # 同一实例: 缓冲 3 条 + 磁盘 3 条, 必须恰好 3 条
    assert len(store.query()) == 3
    store.close()
    # 新实例 (空缓冲) 从磁盘读也恰好各一次
    fresh = AuditStore(home=tmp_path, enabled=True, persist=True)
    again = fresh.query()
    assert len(again) == 3
    assert [e.seq for e in again] == sorted(e.seq for e in again)
    assert len({e.seq for e in again}) == 3


def test_query_limit_returns_earliest(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    for i in range(3):
        store.log("tool.executed", {"n": i})
    hits = store.query(AuditQuery(limit=2))
    assert len(hits) == 2
    # limit 取最早的前 N 条
    assert [e.payload["n"] for e in hits] == [0, 1]


def test_stats_counts_disk_after_clear_buffer(tmp_path):
    """stats 必须算上落盘记录: 清掉内存缓冲后 total 不应归零。"""
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    store.log("model.request", {"model": "a"})
    store.log("tool.executed", {"name": "b"})
    store.clear_buffer()
    st = store.stats()
    assert st["buffered"] == 0
    assert st["total"] == 2
    assert st["by_type"] == {"model.request": 1, "tool.executed": 1}
    assert st["oldest_iso"] and st["newest_iso"]
    assert st["oldest_iso"] <= st["newest_iso"]


# ---------------------------------------------------------------- 导出

def test_export_three_formats_redacted(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    store.log("tool.executed", {"name": "run_shell", "api_key": "sk-export-secret"})
    q = AuditQuery()
    jl = tmp_path / "out.jsonl"
    js = tmp_path / "out.json"
    cs = tmp_path / "out.csv"
    r1 = store.export(jl, fmt="jsonl", query=q)
    r2 = store.export(js, fmt="json", query=q)
    r3 = store.export(cs, fmt="csv", query=q)
    assert (r1["count"], r1["fmt"]) == (1, "jsonl")
    assert (r2["count"], r2["fmt"]) == (1, "json")
    assert (r3["count"], r3["fmt"]) == (1, "csv")

    lines = jl.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == r1["count"]
    arr = json.loads(js.read_text(encoding="utf-8"))
    assert isinstance(arr, list) and len(arr) == 1
    assert arr[0]["payload"]["api_key"] == "***"
    header = cs.read_text(encoding="utf-8").splitlines()[0]
    assert header == "seq,ts,iso,type,payload_json"
    # 三种格式全程无明文密钥
    for f in (jl, js, cs):
        content = f.read_text(encoding="utf-8")
        assert "sk-export-secret" not in content


def test_export_unknown_fmt_raises(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    with pytest.raises(ValueError):
        store.export(tmp_path / "out.xml", fmt="xml")


# ---------------------------------------------------------------- 轮转

def test_rotation_archives_when_over_size(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True,
                       max_bytes=1024, max_files=2)
    # 写约 200 条, 单条 ~10B 的 payload → 必然超过 1KB 触发轮转
    for i in range(200):
        store.log("tool.executed", {"n": i, "pad": "x" * 50})
    log_file = tmp_path / "audit" / "audit.log"
    assert log_file.exists()
    assert log_file.stat().st_size < 1024 * 2  # 本体不膨胀
    rotated = [tmp_path / "audit" / "audit.log.1", tmp_path / "audit" / "audit.log.2"]
    assert any(p.exists() for p in rotated)
    # 最多保留 max_files 个轮转文件
    assert not (tmp_path / "audit" / "audit.log.3").exists()


def test_rotation_query_still_sees_all(tmp_path):
    store = AuditStore(home=tmp_path, enabled=True, persist=True,
                       max_bytes=512, max_files=3)
    for i in range(150):
        store.log("tool.executed", {"n": i})
    all_events = store.query()
    # 轮转后查询仍覆盖全部 150 条 (缓冲 + 所有轮转文件)
    assert len(all_events) == 150
    seqs = sorted(e.seq for e in all_events)
    assert seqs == list(range(1, 151))
    # stats 全量一致
    st = store.stats()
    assert st["total"] == 150


def test_rotation_seq_recovers_across_rotated(tmp_path):
    """重启后从轮转文件恢复最大 seq, 不产生碰撞丢失。

    轮转会淘汰最旧文件 (磁盘有界), 因此断言核心不变量而非总数:
    - 重启后新事件 seq 不碰撞 (max seq == 120+1);
    - 全局 seq 唯一 (无静默吞事件);
    - 重启后写入的新事件可被查询到。
    """
    store = AuditStore(home=tmp_path, enabled=True, persist=True,
                       max_bytes=512, max_files=3)
    for i in range(120):
        store.log("tool.executed", {"n": i})
    store.close()

    fresh = AuditStore(home=tmp_path, enabled=True, persist=True,
                       max_bytes=512, max_files=3)
    fresh.log("model.request", {"model": "after-restart"})
    all_events = fresh.query()
    # 新事件 seq = 120+1, 且可查询到 (未因去重/碰撞被吞)
    assert max(e.seq for e in all_events) == 121
    assert any(e.type == "model.request" for e in all_events)
    # seq 全局唯一: 无碰撞吞事件
    assert len({e.seq for e in all_events}) == len(all_events)
    # 重启后 seq 指针从磁盘最大 seq 恢复: 新事件取 121, 下一事件取 122
    assert fresh._seq == 121


def test_query_skips_corrupt_lines(tmp_path):
    """磁盘上混入损坏行时, 查询逐行容错跳过, 绝不抛 JSONDecodeError。

    审计日志是 append-only 长文件, 尾部截断/写入中断可能留下半个 JSON 行;
    读取必须 fail-safe (跳过坏行, 保留好行), 否则一次半写就让整段审计不可查。
    """
    store = AuditStore(home=tmp_path, enabled=True, persist=True)
    store.log("tool.executed", {"name": "good-before"})
    store.close()
    log_file = tmp_path / "audit" / "audit.log"

    # 追加 3 种损坏形态: 半个 JSON / 非法控制字符 / 空行噪声
    log_file.write_text(
        log_file.read_text(encoding="utf-8")
        + '{"seq": 1, "iso": "2026-12-12T00:00:00+08:00", "type": "t"\n'
        + '\xff\xfe\x00garbage\n'
        + '\n',
        encoding="utf-8", errors="replace",
    )

    fresh = AuditStore(home=tmp_path, enabled=True, persist=True)
    # 查询不抛, 且只返回那条好事件
    events = fresh.query()
    assert [e.type for e in events] == ["tool.executed"]
    assert events[0].payload["name"] == "good-before"
    # stats 同样容忍 (走 _iter_disk_events)
    assert fresh.stats()["total"] >= 1
