"""并行墙钟判据的自检: 抗机器负载抖动, 但不放过真·串行化回归。

背景: 原断言 `elapsed < 2.5` 用绝对秒数卡并行, CI 负载抖动会偶发判红
(3.11 实测一次, 重跑转绿)。改为同进程内与实测串行基准比值的
``parallel_ok`` 后, 必须证明: (1) 共同负载放大不会误判; (2) 并行组
退化成串行时仍然判红 —— 即修 flaky 不等于放宽检出能力。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))
from test_subagent_parallel import PARALLEL_RATIO, parallel_ok  # noqa: E402


def test_ideal_parallel_passes():
    # 3 任务, 构建串行 + 单任务 sleep ≈ 3.0s; 串行基准 ≈ 5.4s
    assert parallel_ok(5.4, 3.0) is True


def test_common_load_does_not_cause_false_red():
    """两组按同一倍数变慢 (CI 负载 / 慢 CPU), 比值不变 -> 仍通过。"""
    for factor in (1.0, 1.5, 2.0, 3.0, 5.0):
        assert parallel_ok(5.4 * factor, 3.0 * factor) is True, factor


def test_serialized_parallel_group_is_red():
    """并行组退化成串行 -> 比值≈1, 必须判红 (检出能力未放宽)。"""
    assert parallel_ok(5.4, 5.4) is False
    assert parallel_ok(5.4, 5.0) is False
    assert parallel_ok(5.4, 4.5) is False  # 0.83 > 0.75


def test_boundary_is_strict():
    assert parallel_ok(4.0, 4.0 * PARALLEL_RATIO) is False  # 严格小于
    assert parallel_ok(4.0, 4.0 * PARALLEL_RATIO - 0.001) is True


def test_invalid_measurement_fails_closed():
    """测量无效 (串行基准未跑 / 计时器异常) 不许当作通过。"""
    assert parallel_ok(0.0, 1.0) is False
    assert parallel_ok(-1.0, 0.1) is False


def test_ratio_threshold_is_conservative():
    """阈值必须明显低于 1, 否则检不出串行化。"""
    assert 0 < PARALLEL_RATIO < 0.8
