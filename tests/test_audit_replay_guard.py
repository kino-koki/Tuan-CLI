"""审计链"失败后补写"回归：把静默空洞变成可恢复的延迟落盘。

旧设计里 ``_append_encrypted`` 写失败只 ``note_audit_failure()`` 然后关句柄，
那一行审计记录**永久丢失** —— 防篡改链出现无法事后补齐的空洞，而
``verify_integrity`` 只看落盘行，看不出少了行（seq 不连续也不校验）。

本轮：失败行（已加密字节）进 ``_pending_lines``，下次写入前按原序补写，
逐条成功即出队；失败次数、补写行数、队列超限丢弃数分别计数，如实区分
"恢复过"与"没失败过"。

验证方式：**不 mock 加解密**，用真实 software 后端写真实文件；通过把
``_log_file`` 临时指向不存在父目录的路径制造真实 ENOENT，恢复后用
``verify_integrity()`` 全量解密重放，检查 seq 连续且哈希链有效。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tuan_cli.core import security_auditor as sa


def _read_seqs(a: sa.SecurityAuditor, path: Path | None = None) -> list[int]:
    out: list[int] = []
    import base64
    with open(path or a._log_file, "rb") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            raw = base64.b64decode(line, validate=True)
            out.append(json.loads(a._provider.open_raw(raw, a._crypto_key))["seq"])
    return out


def _mk(tmp_path: Path) -> sa.SecurityAuditor:
    return sa.SecurityAuditor(home=tmp_path / "home",
                              passphrase="audit-replay-test-key")


def test_counters_start_and_exposed():
    assert isinstance(sa.audit_failure_count(), int)
    assert isinstance(sa.audit_replayed_count(), int)
    assert isinstance(sa.audit_dropped_count(), int)
    assert sa.MAX_PENDING_AUDIT == 200


def test_failed_write_is_replayed_and_chain_is_continuous(tmp_path):
    a = _mk(tmp_path)
    a.record("security_gate", "allow", "none", "first")
    assert _read_seqs(a) == [1]
    assert a.pending_audit_count() == 0

    f0, r0 = sa.audit_failure_count(), sa.audit_replayed_count()
    real_path = a._log_file
    a._close_log_fh()
    a._log_file = tmp_path / "no-such-dir" / "audit.aead"   # 真实 ENOENT
    a.record("security_gate", "deny", "high", "blocked-while-unwritable")
    assert sa.audit_failure_count() == f0 + 1
    assert a.pending_audit_count() == 1
    assert _read_seqs(a, real_path) == [1]   # 失败期间确实没落盘

    a._log_file = real_path
    a.record("security_gate", "allow", "none", "after-recovery")
    assert a.pending_audit_count() == 0
    assert sa.audit_replayed_count() == r0 + 1
    assert _read_seqs(a) == [1, 2, 3], "补写必须按 seq 原序, 无空洞无重排"
    v = a.verify_integrity()
    assert v["valid"], v
    assert v["checked"] == 3


def test_multiple_failures_replay_in_order_and_no_duplicates(tmp_path):
    a = _mk(tmp_path)
    a.record("security_gate", "allow", "none", "base")
    real_path = a._log_file
    r0 = sa.audit_replayed_count()
    for i in range(3):
        a._close_log_fh()
        a._log_file = tmp_path / "gone" / "audit.aead"
        a.record("security_gate", "confirm", "medium", f"pending-{i}")
    assert a.pending_audit_count() == 3
    a._log_file = real_path
    a.record("security_gate", "allow", "none", "final")
    assert _read_seqs(a) == [1, 2, 3, 4, 5]
    assert sa.audit_replayed_count() == r0 + 3
    assert a.verify_integrity()["valid"]


def test_verify_integrity_reports_seq_gap(tmp_path):
    """两种缺失面: 整行被删 → 哈希链断裂; 链自洽但 seq 跳跃 → gap 区间。"""
    import base64
    a = _mk(tmp_path)
    for i in range(3):
        a.record("security_gate", "allow", "none", f"line-{i}")
    assert a.verify_integrity()["seq_range"] == [1, 3]
    lines = a._log_file.read_bytes().splitlines()
    # (1) 删第 2 行后重写 (模拟整行缺失), 保持每行密文不变
    a._close_log_fh()
    a._log_file.write_bytes(b"\n".join([lines[0], lines[2]]) + b"\n")
    v = a.verify_integrity()
    assert v["valid"] is False and "断裂" in v["message"]

    # (2) 构造"prev_hash 链自洽但 seq 不连续"的文件: 用真实密钥重算
    # record_hash/prev_hash, 让哈希链判据通过、只留 seq 判据能抓到。
    recs = []
    for seq in (1, 3):
        r = sa.AuditRecord(seq=seq, ts=1.0, module="security_gate",
                           action="allow", severity="none",
                           input_summary="x", prev_hash=recs[-1].record_hash
                           if recs else "")
        r.record_hash = r.compute_hash(a._crypto_key)
        recs.append(r)
    blob = b"".join(
        base64.b64encode(a._provider.seal_raw(
            json.dumps(r.to_dict(), ensure_ascii=False).encode(),
            a._crypto_key)) + b"\n" for r in recs)
    a._log_file.write_bytes(blob)
    v = a.verify_integrity()
    assert v["valid"] is False
    assert v["expected_seq"] == 2 and v["gap"] == [2, 2]
    assert "不连续" in v["message"]


def test_pending_queue_is_bounded_and_drops_are_accounted(tmp_path):
    a = _mk(tmp_path)
    orig = sa.MAX_PENDING_AUDIT
    d0 = sa.audit_dropped_count()
    try:
        sa.MAX_PENDING_AUDIT = 3
        a._close_log_fh()
        a._log_file = tmp_path / "gone" / "audit.aead"
        for i in range(6):
            a.record("security_gate", "deny", "high", f"flood-{i}")
        assert a.pending_audit_count() == 3
        assert sa.audit_dropped_count() == d0 + 3
    finally:
        sa.MAX_PENDING_AUDIT = orig
    # 队列上限不等于"已恢复": 丢弃数独立记账, 不会被伪装成补写成功
    assert sa.audit_dropped_count() > d0

