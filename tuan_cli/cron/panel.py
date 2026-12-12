"""统一后台任务面板: 定时任务 + 后台 agent 作业的只读汇总。

``tuan cron panel`` 的数据层。设计原则:
- **只读**: 不启动/停止守护, 不改任务状态, 不清理任何文件;
  心跳超时只做「可疑」标注 (``stale``), 真正回收仍由 ``reconcile_stale`` 负责。
- **可注入 now**: 时间全部由参数传入, 测试无需 monkeypatch 全局时钟。
- **坏数据不炸**: 单个任务条目缺字段/类型非法时跳过该条, 不让整块面板失败。
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any, Optional

from ..core.background_store import BackgroundStore, _is_process_alive
from .schedule import CronParseError, parse as parse_cron
from .store import CronStore

# 后台任务心跳超过该秒数且进程不在, 视为「可疑残留」(与 reconcile_stale 默认一致)。
STALE_AFTER_SECONDS = 90.0


def _fmt_ts(ts: Any) -> str:
    """时间戳 → 本地 ``MM-DD HH:MM``; 0/非法返回空串。"""
    try:
        value = float(ts)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    try:
        return _dt.datetime.fromtimestamp(value).strftime("%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def _cron_job_view(job: dict[str, Any], now: _dt.datetime) -> dict[str, Any]:
    """把一条 cron 任务转成面板行; 坏数据返回最小安全行。"""
    schedule = job.get("schedule") or ""
    cadence = ""
    next_run = ""
    due = False
    if schedule:
        cadence = f"cron {schedule}"
        try:
            sched = parse_cron(schedule)
        except (CronParseError, ValueError):
            cadence = f"cron {schedule} (非法)"
        else:
            nxt = sched.next_fire(now)
            next_run = nxt.strftime("%m-%d %H:%M") if nxt else "永不"
            fired = sched.last_fire(now)
            due = bool(fired and fired.timestamp() > float(job.get("last_run", 0) or 0))
    else:
        interval = job.get("interval_minutes")
        if isinstance(interval, (int, float)) and not isinstance(interval, bool):
            cadence = f"每 {interval:g} 分钟"
            last = float(job.get("last_run", 0) or 0)
            now_ts = now.timestamp()
            # 从未跑过 (last_run=0) 的间隔任务: 下次执行就是「现在」,
            # 不能把 1970 年的 last+interval 当成排期展示。
            next_run = "现在" if last <= 0 else (_fmt_ts(last + interval * 60) or "")
            due = (now_ts - last) >= interval * 60
        else:
            cadence = "间隔非法"
    return {
        "id": str(job.get("id", "")),
        "name": str(job.get("name", "")),
        "enabled": bool(job.get("enabled", True)),
        "cadence": cadence,
        "last_run": _fmt_ts(job.get("last_run")),
        "next_run": next_run,
        "due": due and bool(job.get("enabled", True)),
    }


def _background_job_view(job: dict[str, Any], now_ts: float) -> dict[str, Any]:
    """把一条后台作业转成面板行; pid 存活与心跳可疑度都如实标注。"""
    pid = job.get("pid")
    alive: Optional[bool]
    try:
        alive = _is_process_alive(int(pid)) if pid else None
    except (TypeError, ValueError):
        alive = None
    status = str(job.get("status", ""))
    heartbeat = job.get("heartbeat", job.get("updated_at", 0))
    try:
        age = now_ts - float(heartbeat or 0)
    except (TypeError, ValueError):
        age = 0.0
    stale = bool(status in ("running", "cancel_requested")
                 and age > STALE_AFTER_SECONDS and not alive)
    task = str(job.get("task", ""))
    if len(task) > 60:
        task = task[:57] + "…"
    return {
        "job_id": str(job.get("job_id", "")),
        "status": status,
        "task": task,
        "workspace": str(job.get("workspace", "")),
        "pid": pid,
        "pid_alive": alive,
        "heartbeat_age": round(max(age, 0.0), 1),
        "stale": stale,
        "started_at": _fmt_ts(job.get("started_at")),
    }


def collect_panel(home: Path, *, now: Optional[_dt.datetime] = None,
                  stale_after: float = STALE_AFTER_SECONDS) -> dict[str, Any]:
    """汇总 cron 与后台作业, 返回可直接 JSON 序列化的面板数据。

    ``home`` 为用户级目录 (``~/.tuan``); 不存在时两块都返回空列表,
    而不是抛异常 —— 面板本身必须永远可用。
    """
    now = now or _dt.datetime.now()
    # 心跳年龄与任务到期都用同一个注入时钟, 测试/回放时结果可复现。
    now_ts = now.timestamp()

    cron_jobs: list[dict[str, Any]] = []
    try:
        cron_jobs = [_cron_job_view(j, now) for j in CronStore(home).list()]
    except Exception:  # noqa: BLE001 - 面板不因单个存储损坏而整体失败
        cron_jobs = []

    bg_jobs: list[dict[str, Any]] = []
    try:
        for job in BackgroundStore(home).list():
            bg_jobs.append(_background_job_view(job, now_ts))
    except Exception:  # noqa: BLE001
        bg_jobs = []

    counts: dict[str, int] = {}
    for job in bg_jobs:
        counts[job["status"] or "unknown"] = counts.get(job["status"] or "unknown", 0) + 1

    return {
        "cron": {
            "jobs": cron_jobs,
            "total": len(cron_jobs),
            "enabled": sum(1 for j in cron_jobs if j["enabled"]),
            "due": sum(1 for j in cron_jobs if j["due"]),
        },
        "background": {
            "jobs": bg_jobs,
            "total": len(bg_jobs),
            "by_status": counts,
            "stale": sum(1 for j in bg_jobs if j["stale"]),
        },
        "totals": {
            "cron_jobs": len(cron_jobs),
            "background_jobs": len(bg_jobs),
            "attention": sum(1 for j in cron_jobs if j["due"]) + sum(
                1 for j in bg_jobs if j["stale"]),
        },
    }
