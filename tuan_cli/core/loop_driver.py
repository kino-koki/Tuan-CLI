"""loop_driver —— 长程自主驱动器 (最长 24h, 带错误循环检测 + 自动纠偏)。

定位: 与只读诊断的 ``/loop`` (见 cli/cmd_loop.py) 是**两件事**。``/loop`` 告诉你
"当前跑的是哪种循环策略 (react / plan_execute)"; 本驱动器则是**真的让模型连续
干很久** —— 给一个目标, 它一轮轮推进, 最长 24 小时, 期间用
:class:`~tuan_cli.core.loop_guard.LoopGuard` 判别"是在正确迭代, 还是原地打转",
一旦检出错误循环就**自动注入纠偏指令**把模型拉回正轨 (而非直接终止)。

为什么需要它: 长程任务 (大规模重构 / 长时间视频流水线 / 深度调研) 单轮
ReAct 的 max_iterations 根本不够; 但单纯"跑到 max_turns"会白烧预算 —— 模型
常在某个死胡同反复横跳还自以为在推进。本驱动器的价值就是"跑得久 **且**
跑得对": 时间是硬上限, 纠偏是软导向。

设计 (与全仓语义一致):
  * **时间硬上限** —— ``max_hours`` (默认 24) 每轮检查, 到点优雅收尾 (非崩溃)。
  * **软纠偏** —— 检出 STUCK/OSCILLATING → 把 LoopGuard 的纠偏指令注入下一轮
    prompt; 连续 ``max_corrections`` 次纠偏仍卡 → 升级 (暂停并标记需人介入),
    而不是无限空转。
  * **可取消** —— 复用 Agent 的 cancel_event; 外部置位即优雅退出。
  * **可持久化 + 可观测** —— 每轮把状态 (迭代/耗时/verdict/纠偏次数) 写入
    注入的 ``state_cb``, 供 worker 落 manifest、``/drive status`` 轮询。
  * **产物计数** —— 每轮快照工作区文件数, 新增即视为"在推进" (喂给 LoopGuard
    的 artifact_grace 豁免), 避免误杀"文本相似但确在产出"的正确 loop。
  * **无网/无模型可测** —— agent 经参数注入, 单测用 stub agent 即可驱动。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, List, Optional

from .loop_guard import LoopCheck, LoopGuard, LoopVerdict, TurnObservation

log = logging.getLogger(__name__)

#: 默认硬上限 (小时)。24h = 长程驱动的产品语义上限。
DEFAULT_MAX_HOURS = 24.0


@dataclass
class DriveResult:
    """一次驱动运行的最终结果。"""

    status: str                     # done / deadline / cancelled / escalated / error / max_turns
    iterations: int = 0
    corrections: int = 0            # 注入纠偏的次数
    last_output: str = ""
    elapsed_sec: float = 0.0
    reason: str = ""                # 人可读收尾原因

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "iterations": self.iterations,
            "corrections": self.corrections,
            "elapsed_sec": round(self.elapsed_sec, 1),
            "reason": self.reason,
            "last_output": self.last_output[:2000],
        }


class LoopDriver:
    """长程驱动器: 时间硬上限 + LoopGuard 软纠偏。

    用法 (worker 进程内)::

        driver = LoopDriver(agent, goal, workspace=ws, max_hours=24,
                            state_cb=lambda s: store.update(**s))
        result = driver.run()
    """

    def __init__(
        self,
        agent: Any,
        goal: str,
        *,
        workspace: Optional[str] = None,
        max_hours: float = DEFAULT_MAX_HOURS,
        max_turns: int = 100_000,
        max_corrections: int = 5,
        max_cost: Optional[float] = None,
        guard: Optional[LoopGuard] = None,
        resume_from: Optional[dict[str, Any]] = None,
        state_cb: Optional[Callable[[dict[str, Any]], None]] = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        stream: bool = False,
    ) -> None:
        """Args:
            agent: Agent 实例 (提供 .run / .cancel_event / .workspace)。
            goal: 长程目标 (自然语言), 作为首轮 prompt 与纠偏上下文。
            workspace: 工作区路径 (产物计数快照用); 缺省取 agent.workspace。
            max_hours: 硬时间上限 (小时), 到点优雅收尾。
            max_turns: 轮次安全网 (防止单轮极快导致轮数爆炸)。
            max_corrections: 连续纠偏多少次仍卡 → 升级暂停 (需人介入)。
            max_cost: 成本硬上限 (美元, 复用 router.budget_limit 语义); None=不限制。
                24h 长跑的费用安全网 —— 经 agent._estimate_total_cost() 每轮检查,
                超限优雅收尾 (status=over_budget), 防止烧穿预算。
            guard: 注入 LoopGuard (测试可注入)。
            state_cb: 每轮回调 {status 字段} (供持久化 / 轮询); 异常吞掉不影响主流程。
            sleep / clock: 可注入, 便于测试时间上限逻辑。
            stream: 传给 agent.run (worker 内默认 False, 不需要 TUI 流式)。
        """
        self.agent = agent
        self.goal = str(goal or "").strip()
        self.workspace = Path(str(workspace or getattr(agent, "workspace", ".") or "."))
        self.max_hours = float(max_hours)
        self.max_turns = int(max_turns)
        self.max_corrections = max(1, int(max_corrections))
        self.max_cost = float(max_cost) if max_cost else None
        self.guard = guard or LoopGuard()
        # 中断续跑: 携带上次中断时的进度 (iterations/corrections), 让首轮 prompt
        # 变成「接着上次继续」而非从头开始。None = 全新驱动。
        self.resume_from = resume_from
        self._state_cb = state_cb
        self._sleep = sleep
        self._clock = clock
        self._stream = bool(stream)
        # 产物基线: 启动时的工作区文件路径集合。之后每轮只统计「基线里没有的
        # 新路径」, 这样已有文件的 mtime/pyc/cache 抖动不会伪造"在推进"信号
        # (否则仓库一编译就产生假 PROGRESS, 让卡死检测永久失效)。新路径计入后
        # 折进基线, 保证每个新文件只算一次产物。
        self._artifact_baseline: Optional[set] = None

    # -- 公开入口 --

    def run(self) -> DriveResult:
        """驱动到完成 / 到点 / 取消 / 升级。绝不抛 (异常折叠为 status=error)。"""
        start = self._clock()
        deadline = start + self.max_hours * 3600.0
        iterations = 0
        corrections = 0
        consecutive_stuck = 0
        last_output = ""
        prompt = self._initial_prompt()
        # 产物基线在启动时取一次 (不在 __init__, 避免 worker import 阶段就扫盘)。
        self._artifact_baseline = self._scan_paths()

        self._emit(status="running", iterations=0, corrections=0,
                   elapsed_sec=0.0, phase="start")

        try:
            while True:
                # --- 取消 ---
                if self._is_cancelled():
                    return self._finish("cancelled", iterations, corrections,
                                        last_output, start, "外部请求取消")

                # --- 时间硬上限 ---
                now = self._clock()
                if now >= deadline:
                    return self._finish("deadline", iterations, corrections,
                                        last_output, start,
                                        f"已达 {self.max_hours}h 时间上限, 优雅收尾")

                # --- 轮次安全网 ---
                if iterations >= self.max_turns:
                    return self._finish("max_turns", iterations, corrections,
                                        last_output, start,
                                        f"达到轮次安全网 ({self.max_turns})")

                # --- 预算硬上限 (费用安全网, 复用 router.budget_limit 语义) ---
                if self.max_cost is not None:
                    cost = self._estimate_cost()
                    if cost >= self.max_cost:
                        return self._finish(
                            "over_budget", iterations, corrections, last_output, start,
                            f"已花费 ${cost:.4f} >= 上限 ${self.max_cost:.2f}, 优雅收尾")

                # --- 执行一轮 ---
                artifacts_before = self._snapshot_artifacts()
                on_tool = _ToolCapture()
                try:
                    last_output = self.agent.run(
                        prompt, stream=self._stream,
                        on_tool=on_tool, session_id=None,
                    ) or ""
                except Exception as exc:  # noqa: BLE001
                    return self._finish("error", iterations, corrections,
                                        last_output, start,
                                        f"agent.run 异常: {type(exc).__name__}: {exc}")

                iterations += 1
                artifacts_gained = max(0, self._snapshot_artifacts() - artifacts_before)

                # --- 判别: 错误循环 vs 正确 loop ---
                check = self.guard.observe(TurnObservation(
                    output=last_output,
                    tool_calls=on_tool.calls,
                    new_artifacts=artifacts_gained,
                ))

                # 完成标记 → 真完成
                if check.verdict is LoopVerdict.DONE:
                    return self._finish("done", iterations, corrections,
                                        last_output, start, "模型声明完成")

                # 卡住 / 振荡 → 纠偏
                if check.needs_correction:
                    corrections += 1
                    consecutive_stuck += 1
                    self._emit(status="running", iterations=iterations,
                               corrections=corrections,
                               elapsed_sec=self._clock() - start,
                               phase="correct", verdict=check.verdict.value,
                               evidence=check.evidence,
                               cost_spent=self._estimate_cost())
                    # 连续纠偏仍无效 → 升级暂停 (需人介入), 不再空转
                    if consecutive_stuck > self.max_corrections:
                        return self._finish(
                            "escalated", iterations, corrections, last_output, start,
                            f"连续 {consecutive_stuck} 次纠偏仍卡住, 暂停待人工介入")
                    prompt = self.guard.correction_prompt(check, self.goal)
                    continue

                # 正常推进 → 重置卡住计数, 下一轮继续原目标
                consecutive_stuck = 0
                prompt = self._continuation_prompt(last_output)
                self._emit(status="running", iterations=iterations,
                           corrections=corrections,
                           elapsed_sec=self._clock() - start,
                           phase="progress", verdict=check.verdict.value,
                           cost_spent=self._estimate_cost())

            # unreachable
        except Exception as exc:  # noqa: BLE001 —— 防御: 驱动器自身绝不崩
            log.error("LoopDriver.run 未捕获异常: %s", exc)
            return self._finish("error", iterations, corrections, last_output,
                                start, f"驱动器内部异常: {type(exc).__name__}: {exc}")

    # -- 内部 --

    def _initial_prompt(self) -> str:
        if self.resume_from:
            prev_iter = int(self.resume_from.get("iterations", 0) or 0)
            prev_corr = int(self.resume_from.get("corrections", 0) or 0)
            return (f"[中断续跑] 你之前在长程自主驱动模式下推进目标: {self.goal}\n"
                    f"上次已做了约 {prev_iter} 轮 (期间纠偏 {prev_corr} 次) 后中断。"
                    f"请**接着上次的进度继续**, 不要从头重来: 先快速确认当前工作区状态 "
                    f"(已完成了什么 / 还差什么), 再继续向目标推进下一小步。\n"
                    f"完成时输出完成标记 (如【已完成】)。避免原地重复同样做法。")
        return (f"你进入长程自主驱动模式。目标: {self.goal}\n"
                f"请持续推进该目标, 每轮做一小步实质进展。完成时输出完成标记"
                f"(如【已完成】)。避免原地重复同样做法 —— 驱动守卫会检测无效循环并纠偏。")

    def _continuation_prompt(self, last: str) -> str:
        return (f"[继续长程驱动] 上一轮结果摘要:\n{last[:1500]}\n\n"
                f"请继续向目标推进下一小步, 直到完成 (完成输出【已完成】)。")

    def _is_cancelled(self) -> bool:
        ev = getattr(self.agent, "cancel_event", None)
        return bool(ev is not None and ev.is_set())

    def _estimate_cost(self) -> float:
        """估算本次驱动已花费成本 (美元)。

        复用 Agent 的 ``_estimate_total_cost()`` (与 ReAct 内联预算同一来源);
        agent 不提供该方法时安全返回 0 (不限制), 绝不让成本探测崩溃主流程。
        """
        fn = getattr(self.agent, "_estimate_total_cost", None)
        if fn is None:
            return 0.0
        try:
            return float(fn() or 0.0)
        except Exception as exc:  # noqa: BLE001
            log.debug("_estimate_cost(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return 0.0

    #: 产物计数时排除的噪声目录 (缓存/构建产物/版本控制 —— 它们会自己变, 不代表
    #: 模型在产出, 若计入会让"卡死"被误判为"推进")。
    _NOISE_DIRS = {
        "__pycache__", ".git", ".svn", ".hg", "node_modules", ".venv", "venv",
        ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tuan", ".cache",
        "dist", "build", ".idea", ".vscode", ".opencode",
    }

    def _scan_paths(self) -> set:
        """扫描工作区文件相对路径集合 (排除噪声目录)。失败安全返回空集。"""
        try:
            out: set = set()
            for p in self.workspace.rglob("*"):
                if not p.is_file():
                    continue
                rel = p.relative_to(self.workspace)
                if any(part in self._NOISE_DIRS for part in rel.parts):
                    continue
                out.add(str(rel))
            return out
        except OSError:
            return set()

    def _snapshot_artifacts(self) -> int:
        """本轮新增产物数 = 当前路径集合相对基线的差集大小。

        只认「基线里没有的新文件」(排除噪声目录), 并把新路径折进基线 —— 每个新
        文件只算一次产物。这样仓库编译/cache 抖动不会伪造"在推进", 而模型真写出
        新文件 (图片/视频/报告/代码) 时仍被正确识别为推进。
        """
        if self._artifact_baseline is None:
            self._artifact_baseline = self._scan_paths()
            return 0
        current = self._scan_paths()
        gained = current - self._artifact_baseline
        if gained:
            self._artifact_baseline |= gained
        return len(gained)

    def _finish(self, status: str, iterations: int, corrections: int,
                last: str, start: float, reason: str) -> DriveResult:
        result = DriveResult(
            status=status, iterations=iterations, corrections=corrections,
            last_output=last, elapsed_sec=self._clock() - start, reason=reason,
        )
        self._emit(status=status, iterations=iterations, corrections=corrections,
                   elapsed_sec=result.elapsed_sec, phase="end", reason=reason)
        return result

    def _emit(self, **fields: Any) -> None:
        """把状态推给 state_cb (异常吞掉, 不影响主流程)。"""
        if self._state_cb is None:
            return
        try:
            self._state_cb(fields)
        except Exception as exc:  # noqa: BLE001
            log.debug("LoopDriver state_cb 异常已忽略: %s", exc)


class _ToolCapture:
    """采集一轮的工具调用 (喂给 LoopGuard 的动作指纹)。

    agent.run 的 on_tool 回调签名是 (tool_name, tool_args_str); 这里把参数
    字符串原样留作指纹输入 (LoopGuard 内部会归一化)。
    """

    def __init__(self) -> None:
        self.calls: List[Any] = []

    def __call__(self, tool_name: str, tool_args: Any) -> None:
        try:
            self.calls.append((tool_name, tool_args))
        except Exception:  # noqa: BLE001
            pass
