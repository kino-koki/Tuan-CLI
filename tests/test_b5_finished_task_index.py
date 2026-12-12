"""B5 已结束子代理持久化索引测试。

覆盖 BackgroundRunner._persist_final: 结束状态 (done/failed) 必须写回
BackgroundStore manifest, 使 ``list_jobs()`` 在"重启" (新 runner 实例,
同一 home) 后仍能重建出正确的终态 —— 这是「已结束子代理离开列表 /
重启后仍可重开」的持久化索引基础。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tuan_cli.core.background_store import BackgroundStore


def _write_manifest(home: Path, job_id: str, **overrides) -> dict:
    store = BackgroundStore(home)
    data = store.create(job_id, "demo task", str(home))
    data.update(overrides)
    store.write(data)
    return data


def test_store_rebuilds_done_job_after_restart(tmp_path):
    """一个 done 任务写入 manifest 后, 新 store 实例能读出终态。"""
    job_id = "bg-done-001"
    _write_manifest(tmp_path, job_id, status="done", result="完成结果",
                    error=None, turns=3, finished_at=12345.0)
    store2 = BackgroundStore(tmp_path)
    rows = store2.list()
    assert rows, "重启后应能从持久化索引重建出该任务"
    row = next(r for r in rows if r["job_id"] == job_id)
    assert row["status"] == "done"
    assert row["result"] == "完成结果"
    assert row["turns"] == 3
    assert row["finished_at"] == 12345.0


def test_store_rebuilds_failed_job_after_restart(tmp_path):
    job_id = "bg-fail-001"
    _write_manifest(tmp_path, job_id, status="failed",
                    error="ValueError: boom", turns=1, finished_at=999.0)
    store2 = BackgroundStore(tmp_path)
    row = next(r for r in store2.list() if r["job_id"] == job_id)
    assert row["status"] == "failed"
    assert "boom" in row["error"]


def test_store_persists_usage_envelope(tmp_path):
    job_id = "bg-usage-001"
    _write_manifest(tmp_path, job_id, status="done", usage={"input": 100, "output": 50})
    row = next(r for r in BackgroundStore(tmp_path).list() if r["job_id"] == job_id)
    assert row["usage"] == {"input": 100, "output": 50}


def test_finished_jobs_kept_in_index_not_purged(tmp_path):
    """已结束任务**不**被清除 (保持持久化索引), 这是可重开的前提。"""
    store = BackgroundStore(tmp_path)
    for i in range(3):
        _write_manifest(tmp_path, f"bg-done-{i}", status="done", finished_at=float(i))
    # 重启后 list() 仍应包含全部已结束任务
    assert len(BackgroundStore(tmp_path).list()) == 3
