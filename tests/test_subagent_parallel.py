"""Subagent 真并行执行 + 结构化结果回传 证明测试 (能力1)。

审计核实结论: subagents.py 具备完整链路 —— SubAgentPool 用 ThreadPoolExecutor
并发派出隔离子 Agent、各自独立 messages、结果经 SubResult.to_block/aggregate
带来源标注回传主 Agent。但既有 test_subagents_bg 的并发用例用的是无延迟
EchoModel, 并未从时序上证明"真并行" (串行/并行跑起来一样快)。

本测试用时序断言证明真并行:
- N 个各自 sleep 的子任务, 在 max_workers>=N 时, 整批墙钟时间远小于串行总和;
- 结果顺序与输入一致 (回传顺序确定);
- aggregate 把每个子结果带来源标注聚合成结构化报告 (供主 Agent 消费)。
"""

from __future__ import annotations

import time

from tuan_cli.app import build_kernel
from tuan_cli.core.subagents import SubAgentPool, SubTask
from tuan_cli.models.base import ModelAdapter, ModelResponse


class SlowEchoModel(ModelAdapter):
    """每个子 Agent 模型调用都 sleep `delay` 秒, 再回声 prompt。

    每个子任务会跑至少一轮模型调用, 故 N 个任务真并行时墙钟≈单任务延迟;
    串行时≈N×延迟。据此区分真并行与假并发。
    """

    name = "slow_echo"

    def __init__(self, delay: float = 0.4):
        self.delay = delay

    def chat(self, messages, tools=None, stream=False, on_token=None, **kwargs):
        time.sleep(self.delay)
        last = ""
        for m in reversed(messages):
            if m.get("role") == "user" and m.get("content"):
                last = m["content"]
                break
        return ModelResponse(content=f"回声[{last}]")


def _pool(tmp_path, tuan_home, model, max_workers: int):
    kernel = build_kernel()
    config = kernel.require("config")
    kernel.unprovide("model_adapter")
    kernel.provide("model_adapter", model, owner="test")
    return SubAgentPool(
        kernel=kernel, config=config, workspace=str(tmp_path),
        max_workers=max_workers, default_timeout=30.0, isolation="thread",
    )


# 并行判据: 与**同一进程内实测的串行基准**比, 而不是卡绝对墙钟秒数。
# 旧断言 `elapsed < 2.5` 在 CI 机器负载抖动时会偶发判红 (3.11 实测一次),
# 但负载同时作用于串行与并行两组, 比值不受影响; 真·串行化回归时比值≈1,
# 依旧判红。故这是抗抖动, 不是放宽检出能力。
PARALLEL_RATIO = 0.75


def parallel_ok(serial: float, parallel: float) -> bool:
    """并行组墙钟必须显著低于同机实测串行基准。serial<=0 视为测量无效。"""
    return serial > 0 and parallel < serial * PARALLEL_RATIO


def _timed(pool, tasks):
    start = time.perf_counter()
    results = pool.dispatch(tasks, stream=False)
    return time.perf_counter() - start, results


def test_subagents_run_truly_in_parallel(tmp_path, tuan_home):
    """3 个各 sleep 1.2s 的子任务, 与同机串行基准比, 并行墙钟应明显更短。

    子 Agent 构建是 CPU 密集段, 受 GIL 限制无法真并行; 但 sleep 段释放 GIL
    可真并行。串行基准 ≈ 3×(构建 + 1.2s), 真并行 ≈ 3×构建 + 1.2s, 比值约
    0.56; 若并行组退化成串行, 比值≈1, parallel_ok 判红。
    """
    model = SlowEchoModel(delay=1.2)
    tasks = [SubTask(task_id=f"P{i}", prompt=f"调研{i}") for i in range(3)]

    # 先测串行基准 (max_workers=1), 再测并行组; 两组共享同一时刻的机器负载。
    serial, _ = _timed(_pool(tmp_path, tuan_home, model, max_workers=1), tasks)
    parallel, results = _timed(_pool(tmp_path, tuan_home, model, max_workers=3), tasks)

    assert len(results) == 3
    assert all(r.ok for r in results)
    assert parallel_ok(serial, parallel), (
        f"并行墙钟应 <串行×{PARALLEL_RATIO}, 实际 串行={serial:.2f}s "
        f"并行={parallel:.2f}s 比值={parallel / serial if serial else 0:.2f} (疑似串行化)"
    )


def test_subagent_results_structured_and_sourced(tmp_path, tuan_home):
    """结果结构化回传: 每个 SubResult 带 task_id/ok/output, aggregate 带来源标注。"""
    pool = _pool(tmp_path, tuan_home, SlowEchoModel(delay=0.01), max_workers=2)
    tasks = [SubTask(task_id="ALPHA", prompt="Alpha任务"),
             SubTask(task_id="BETA", prompt="Beta任务")]
    results = pool.dispatch(tasks, stream=False)

    # 顺序与输入一致
    assert [r.task_id for r in results] == ["ALPHA", "BETA"]
    # 每个结果结构化: 独立上下文隔离, 不串味
    by_id = {r.task_id: r for r in results}
    assert "Alpha任务" in by_id["ALPHA"].output
    assert "Beta任务" not in by_id["ALPHA"].output
    assert by_id["ALPHA"].elapsed >= 0

    # to_block / aggregate 产出带来源标注的报告 (主 Agent 直接消费)
    report = SubAgentPool.aggregate(results, title="并行调研汇总")
    assert "并行调研汇总" in report
    assert "ALPHA" in report and "BETA" in report
    assert "回声[" in report  # 带来源标注的子结果块


def test_subagent_failure_does_not_crash_parallel_batch(tmp_path, tuan_home):
    """并行批里一个子任务抛错, 其余仍正常完成 (失败隔离, 结果结构化带回错误)。"""
    kernel = build_kernel()
    config = kernel.require("config")

    class MixedModel(ModelAdapter):
        name = "mixed"
        def chat(self, messages, tools=None, stream=False, on_token=None, **kwargs):
            last = next((m["content"] for m in reversed(messages)
                         if m.get("role") == "user" and m.get("content")), "")
            if "炸掉" in last:
                raise RuntimeError("boom on purpose")
            return ModelResponse(content=f"完成[{last}]")

    kernel.unprovide("model_adapter")
    kernel.provide("model_adapter", MixedModel(), owner="test")
    pool = SubAgentPool(kernel=kernel, config=config, workspace=str(tmp_path),
                        max_workers=2, isolation="thread")
    results = pool.dispatch([SubTask(task_id="G", prompt="正常任务"),
                             SubTask(task_id="B", prompt="炸掉任务")], stream=False)
    by_id = {r.task_id: r for r in results}
    assert by_id["G"].ok is True and "完成" in by_id["G"].output
    assert by_id["B"].ok is False and "boom" in (by_id["B"].error or "")
