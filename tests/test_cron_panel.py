"""``tuan cron panel`` 与 ``CronSchedule.next_fire`` 回归。

覆盖:
- next_fire 的分钟/小时/星期跳表语义 (含「当前分钟命中」与「永不命中」);
- 面板汇总 cron 任务 (排期/到期/下次执行) 与后台作业 (pid/心跳/可疑);
- 坏数据隔离: 单条损坏 JSON 不能让面板整体失败;
- CLI ``--json`` 输出可被机器消费。
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tuan_cli.core.background_store import BackgroundStore
from tuan_cli.cron.panel import collect_panel
from tuan_cli.cron.schedule import parse
from tuan_cli.cron.store import CronStore


# ============================================================ next_fire


class TestNextFire:
    def test_every_five_minutes(self):
        sched = parse("*/5 * * * *")
        got = sched.next_fire(dt.datetime(2026, 12, 13, 10, 2))
        assert got == dt.datetime(2026, 12, 13, 10, 5)

    def test_current_minute_is_inclusive(self):
        sched = parse("*/5 * * * *")
        got = sched.next_fire(dt.datetime(2026, 12, 13, 10, 5, 42))
        assert got == dt.datetime(2026, 12, 13, 10, 5)

    def test_weekday_morning_rolls_to_next_week(self):
        sched = parse("0 9 * * 1-5")  # 周一至周五 09:00
        friday_after = dt.datetime(2026, 12, 11, 10, 0)  # 周五 10:00
        got = sched.next_fire(friday_after)
        assert got == dt.datetime(2026, 12, 14, 9, 0)  # 下周一 09:00
        assert got.weekday() == 0

    def test_same_day_later_hour(self):
        sched = parse("30 18 * * *")
        got = sched.next_fire(dt.datetime(2026, 12, 13, 9, 0))
        assert got == dt.datetime(2026, 12, 13, 18, 30)

    def test_impossible_date_returns_none_quickly(self):
        sched = parse("0 0 30 2 *")  # 2 月 30 日永远不存在
        import time
        t0 = time.monotonic()
        got = sched.next_fire(dt.datetime(2026, 1, 1))
        elapsed = time.monotonic() - t0
        assert got is None
        # 跳表实现: 最多 366 天迭代, 必须远快于逐分钟 (52 万次)
        assert elapsed < 1.0, f"next_fire 病态表达式耗时 {elapsed:.2f}s"

    def test_dom_dow_or_semantics(self):
        sched = parse("0 0 1 * 1")  # 每月 1 日 或 每周一
        got = sched.next_fire(dt.datetime(2026, 12, 13, 12, 0))  # 周日中午
        assert got == dt.datetime(2026, 12, 14, 0, 0)  # 周一 00:00


# ============================================================ panel data


def _seed_cron(home: Path, *, schedule: str, interval: int = 60,
               last_run: float = 0.0, enabled: bool = True) -> dict:
    store = CronStore(home)
    job = store.add("nightly", "run tests", interval, schedule=schedule)
    if last_run:
        store.update(job["id"], last_run=last_run)
    if not enabled:
        store.set_enabled(job["id"], False)
    return job


def _seed_background(home: Path, *, status: str = "queued",
                     pid=None, heartbeat: float | None = None) -> dict:
    store = BackgroundStore(home)
    job = store.create("bg-test01", "build the thing", str(home))
    changes: dict = {"status": status, "pid": pid}
    if heartbeat is not None:
        changes["heartbeat"] = heartbeat
    store.update("bg-test01", **changes)
    return store.get("bg-test01") or {}


class TestPanel:
    def test_empty_home(self, tmp_path):
        data = collect_panel(tmp_path)
        assert data["cron"]["total"] == 0
        assert data["background"]["total"] == 0
        assert data["totals"]["attention"] == 0

    def test_cron_job_views(self, tmp_path):
        _seed_cron(tmp_path, schedule="*/5 * * * *")
        data = collect_panel(tmp_path, now=dt.datetime(2026, 12, 13, 10, 2))
        job = data["cron"]["jobs"][0]
        assert job["cadence"] == "cron */5 * * * *"
        assert job["next_run"] == "12-13 10:05"
        assert job["due"] is True  # last_run=0, 已过首个命中分钟
        assert data["cron"]["due"] == 1

    def test_interval_job_views(self, tmp_path):
        _seed_cron(tmp_path, schedule="", interval=30, last_run=1000.0)
        data = collect_panel(tmp_path, now=dt.datetime.now())
        job = data["cron"]["jobs"][0]
        assert job["cadence"] == "每 30 分钟"
        assert job["next_run"]  # last_run + 30min 仍是过去时间, 但字段非空
        assert job["due"] is True

    def test_interval_job_never_run_shows_now(self, tmp_path):
        """从未跑过的间隔任务: 下次执行是「现在」, 不是 1970 年的时间戳。"""
        _seed_cron(tmp_path, schedule="", interval=30, last_run=0.0)
        data = collect_panel(tmp_path, now=dt.datetime(2026, 12, 13, 10, 0))
        job = data["cron"]["jobs"][0]
        assert job["next_run"] == "现在"
        assert job["last_run"] == ""
        assert job["due"] is True

    def test_disabled_job_never_due(self, tmp_path):
        _seed_cron(tmp_path, schedule="*/1 * * * *", enabled=False)
        data = collect_panel(tmp_path)
        assert data["cron"]["jobs"][0]["enabled"] is False
        assert data["cron"]["jobs"][0]["due"] is False
        assert data["cron"]["due"] == 0

    def test_background_running_stale(self, tmp_path):
        _seed_background(tmp_path, status="running", pid=999999,
                         heartbeat=0.0)
        data = collect_panel(tmp_path)
        job = data["background"]["jobs"][0]
        assert job["status"] == "running"
        assert job["pid_alive"] is False
        assert job["stale"] is True
        assert data["background"]["stale"] == 1
        assert data["totals"]["attention"] == 1

    def test_background_queued_not_stale(self, tmp_path):
        _seed_background(tmp_path, status="queued", pid=None, heartbeat=0.0)
        data = collect_panel(tmp_path)
        job = data["background"]["jobs"][0]
        assert job["stale"] is False
        assert job["pid_alive"] is None

    def test_corrupt_background_json_isolated(self, tmp_path):
        _seed_background(tmp_path, status="queued")
        bad = BackgroundStore(tmp_path).jobs_dir / "bg-broken.json"
        bad.write_text("{not json", encoding="utf-8")
        data = collect_panel(tmp_path)  # 不得抛异常
        assert data["background"]["total"] == 1


# ============================================================ CLI


class TestPanelCli:
    def _run(self, monkeypatch, tmp_path, capsys, **kw):
        from tuan_cli.cli import cmd_cron as P

        cfg = SimpleNamespace(home=tmp_path)
        monkeypatch.setattr(P, "Config", lambda **k: cfg)
        base = dict(cron_cmd="panel", profile="default", patch=None, json=False)
        base.update(kw)
        args = SimpleNamespace(**base)
        rc = P.cmd_cron(args)
        return rc, capsys.readouterr().out

    def test_json_output(self, monkeypatch, tmp_path, capsys):
        _seed_cron(tmp_path, schedule="*/5 * * * *")
        rc, out = self._run(monkeypatch, tmp_path, capsys, **{"json": True})
        assert rc == 0
        payload = json.loads(out)
        assert payload["cron"]["total"] == 1
        assert payload["cron"]["daemon"]["alive"] is False
        assert payload["background"]["total"] == 0

    def test_human_output_mentions_sections(self, monkeypatch, tmp_path, capsys):
        _seed_cron(tmp_path, schedule="*/5 * * * *")
        _seed_background(tmp_path, status="queued")
        rc, out = self._run(monkeypatch, tmp_path, capsys)
        assert rc == 0
        assert "后台任务面板" in out
        assert "定时任务" in out
        assert "后台作业" in out
