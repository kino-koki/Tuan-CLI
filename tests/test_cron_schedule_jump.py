"""CronSchedule 跳表实现 (last_fire / next_fire) 的等价性与性能回归。

``last_fire`` 从逐分钟线性回溯改为按天/时/分跳表: 对稀疏表达式 (年度、
指定星期) 必须与暴力实现逐值一致, 且耗时与天数而不是分钟数成正比。
"""
from __future__ import annotations

import datetime as dt
import time

import pytest

from tuan_cli.cron.schedule import parse


def _brute_last_fire(expr: str, now: dt.datetime,
                     max_backtrack_minutes: int = 366 * 24 * 60):
    """参考实现: 逐分钟回溯 (与改造前算法逐字一致)。"""
    sched = parse(expr)
    cur = now.replace(second=0, microsecond=0)
    for _ in range(max_backtrack_minutes):
        if sched.matches(cur):
            return cur
        cur -= dt.timedelta(minutes=1)
    return None


CASES = [
    ("*/7 * * * *", dt.datetime(2026, 12, 13, 10, 3, 27)),
    ("0 9 * * 1-5", dt.datetime(2026, 12, 13, 8, 0)),
    ("0 9 * * 1-5", dt.datetime(2026, 12, 14, 9, 0)),
    ("15 3 1 * *", dt.datetime(2026, 12, 13, 10, 0)),
    ("0 0 1 1 *", dt.datetime(2026, 12, 31, 23, 59)),
    ("30 4 * * 0", dt.datetime(2026, 12, 13, 12, 0)),
    ("0 12 13 * 5", dt.datetime(2026, 12, 13, 12, 30)),
    ("59 23 31 12 *", dt.datetime(2027, 1, 1, 0, 0)),
]


@pytest.mark.parametrize("expr,now", CASES)
def test_last_fire_matches_brute_force(expr, now):
    assert parse(expr).last_fire(now) == _brute_last_fire(expr, now)


@pytest.mark.parametrize("expr,now", CASES)
def test_next_fire_is_consistent_with_matches(expr, now):
    sched = parse(expr)
    nxt = sched.next_fire(now)
    assert nxt is not None
    assert sched.matches(nxt)
    assert nxt >= now.replace(second=0, microsecond=0)
    # 严格性: 命中分钟之前的每一分钟都不命中 (抽样检查边界前 1 分钟)
    prev = nxt - dt.timedelta(minutes=1)
    if prev >= now.replace(second=0, microsecond=0):
        assert not sched.matches(prev)


def test_annual_schedule_last_fire_is_fast():
    """年度表达式在 12 月回溯: 跳表应远快于 52 万次逐分钟扫描。"""
    sched = parse("0 0 1 1 *")
    now = dt.datetime(2026, 12, 31, 23, 59)
    t0 = time.monotonic()
    got = sched.last_fire(now)
    elapsed = time.monotonic() - t0
    assert got == dt.datetime(2026, 1, 1, 0, 0)
    assert elapsed < 0.1, f"last_fire 仍在线性回溯, 耗时 {elapsed:.3f}s"


def test_impossible_schedule_last_fire_returns_none():
    sched = parse("0 0 30 2 *")
    t0 = time.monotonic()
    assert sched.last_fire(dt.datetime(2026, 3, 1)) is None
    assert time.monotonic() - t0 < 1.0
