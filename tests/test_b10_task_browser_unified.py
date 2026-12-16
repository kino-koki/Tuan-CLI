# -*- coding: utf-8 -*-
"""B10 ``scheduled_tasks_ui`` 真缺口补齐: 统一后台任务面板。

旧 ``collect_tasks`` 只聚合 BackgroundStore 的后台 agent 任务, cron 定时任务
只能 ``tuan cron list`` 单独看 —— 不算 Claude Code 同款的统一任务面板。本轮把
CronStore 投影成第二类 TaskView, 这里用真实落盘存储逐项自证 (不是 mock 文本)。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tuan_cli.cron.store import CronStore
from tuan_cli.tui.kimi_modules import (
    TaskView, collect_cron_tasks, collect_tasks, format_task_choice,
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("TUAN_HOME", str(h))
    return h


def _agent_job(h: Path, job_id: str, task: str, updated_at: float = 100.0):
    d = h / "background" / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{job_id}.json").write_text(json.dumps({
        "job_id": job_id, "task": task, "status": "running",
        "started_at": 10.0, "updated_at": updated_at, "pid": 4242,
        "workspace": str(h), "result": "ok",
    }), encoding="utf-8")


# ---------------------------------------------------------------- cron 投影
def test_cron_task_is_projected(home):
    CronStore(home).add("每日构建", "run tests", 60, schedule="0 9 * * *")
    views = collect_cron_tasks(home)
    assert len(views) == 1
    v = views[0]
    assert v.kind == "cron"
    assert v.task_id.startswith("cron:")
    assert "每日构建" in v.description
    assert "0 9 * * *" in v.description
    assert v.status == "enabled"
    assert v.pid is None           # 无可 kill 的运行进程
    assert v.result == "run tests"


def test_paused_and_interval_forms(home):
    s = CronStore(home)
    j = s.add("每刻钟", "tick", 15)
    s.add("周报", "report", 60, schedule="0 9 * * 1")
    s.set_enabled(j["id"], False)
    views = {v.task_id.split(":", 1)[1]: v for v in collect_cron_tasks(home)}
    assert len(views) == 2
    assert views[j["id"]].status == "paused"
    assert "每 15 分钟" in views[j["id"]].description
    assert views[next(k for k in views if k != j["id"])].status == "enabled"


def test_cron_bad_data_is_skip_not_crash(home):
    (home / "cron").mkdir(parents=True, exist_ok=True)
    (home / "cron" / "jobs.json").write_text(
        json.dumps([{"id": "ok", "name": "好任务", "enabled": True},
                    "not-a-dict", {"name": "无 id"}, {"id": ""}]),
        encoding="utf-8")
    views = collect_cron_tasks(home)
    assert len(views) == 1 and views[0].task_id == "cron:ok"


def test_cron_corrupt_store_returns_empty(home):
    (home / "cron").mkdir(parents=True, exist_ok=True)
    (home / "cron" / "jobs.json").write_text("{broken", encoding="utf-8")
    assert collect_cron_tasks(home) == []


# ---------------------------------------------------------------- 合并视图
def test_unified_panel_contains_both_sources(home):
    _agent_job(home, "A1", "后台跑测试", updated_at=200.0)
    CronStore(home).add("定时构建", "build", 30)
    views = collect_tasks(home)
    kinds = {v.kind for v in views}
    assert kinds == {"agent", "cron"}
    assert len(views) == 2
    # 有 updated_at 的 agent 排在没有运行记录的 cron 之前
    assert views[0].kind == "agent"
    assert views[0].pid == 4242


def test_cron_source_survives_broken_agent_source(home, monkeypatch):
    """一路坏了不影响另一路: 不能让 cron 视图被后台任务源拖没。"""
    CronStore(home).add("定时", "x", 5)
    from tuan_cli.tui import kimi_modules as km
    monkeypatch.setattr(
        "tuan_cli.core.background_store.BackgroundStore",
        lambda _h: (_ for _ in ()).throw(RuntimeError("后端炸了")))
    views = km.collect_tasks(home)
    assert len(views) == 1 and views[0].kind == "cron"


def test_agent_source_survives_broken_cron_source(home, monkeypatch):
    _agent_job(home, "A2", "只看 agent", updated_at=300.0)
    from tuan_cli.tui import kimi_modules as km
    # 即便定时源被异常打挂, 合并函数也必须保住后台任务源
    monkeypatch.setattr(km, "collect_cron_tasks",
                        lambda _h: (_ for _ in ()).throw(ValueError("cron 炸了")))
    views = km.collect_tasks(home)
    assert [v.kind for v in views] == ["agent"]
    assert views[0].task_id == "A2"


def test_empty_home_returns_empty(home):
    assert collect_tasks(home) == []
    assert collect_cron_tasks(home) == []


def test_format_task_choice_renders_cron(home):
    CronStore(home).add("每日", "x", 60, schedule="0 9 * * *")
    text = format_task_choice(collect_cron_tasks(home)[0])
    assert "[enabled]" in text and "cron" in text and "每日" in text


# ---------------------------------------------------------------- 面板停止语义
def test_cron_view_never_kills_daemon(home):
    """cron 项 pid=None, _tb_stop 走可操作提示分支而不是 kill_process_tree。"""
    CronStore(home).add("定时", "x", 5)
    v = collect_cron_tasks(home)[0]
    assert v.pid is None
    src = (Path(__file__).resolve().parent.parent / "tuan_cli/tui/panels.py").read_text(
        encoding="utf-8")
    assert 'sel.kind == "cron"' in src
    assert "tuan cron 管理" in src


def test_catalog_scheduled_tasks_ui_is_aligned():
    from tuan_cli.parity_claude import catalog as c, evidence
    m = next(x for x in c.MODULES if x.name == "scheduled_tasks_ui")
    assert m.status == c.STATUS_ALIGNED
    assert evidence.missing_paths(m) == []
    assert "tests/test_b10_task_browser_unified.py" in m.evidence
