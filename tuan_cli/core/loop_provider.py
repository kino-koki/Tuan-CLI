"""可插拔 Loop 架构 —— Agent 主循环的策略模式。

设计原则:
  1. Kernel 默认装载 ReActLoop, 但用户/插件可替换为任何 LoopProvider
  2. 替换方式: kernel.provide("loop_provider", MyLoop()) 或 config loop.provider
  3. LoopProvider 是纯策略: 它接收 Agent 引用 + 配置, 返回字符串结果
  4. Agent.run() 委托给当前 LoopProvider, 保持 Agent 本体精简

三种内置实现:
  - ReActLoop: 默认 think→tool→observe 循环 (从 agent.py 抽出)
  - PlannerExecuteLoop: 先用强模型规划, 再用便宜模型逐步执行
  - DevLoopProvider: 包装现有 DevLoop, 增加自主迭代能力
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional, TYPE_CHECKING

from .loop_guard import LoopGuard, LoopVerdict, TurnObservation

if TYPE_CHECKING:
    from .agent import Agent

log = logging.getLogger(__name__)


def _render_model_error(exc: Exception) -> str:
    """模型调用异常的对外文案: 业务错误走 C-2 固定友好模板 (❌ 开头), 其余保留原文。

    on_error 收到 ❌ 模板会原样输出给用户, 收到其它文案则补 ``[模型错误]`` 前缀;
    业务错误 (缺 Key / 配置损坏 / 模型不存在 / Key 无效) 因此呈现为可读性更强的
    固定提示, 而非一坨原始异常信息。
    """
    try:
        from .errors import friendly_for
        tmpl = friendly_for(exc)
        if tmpl is not None:
            return tmpl.render()
    except Exception as _fb_exc:  # noqa: BLE001
        log.warning("_render_model_error(): 非致命异常已忽略(设计内降级, 不改控制流): %s", _fb_exc)
    return str(exc)


class _ModelTurnError(Exception):
    """模型单回合调用失败。rendered 为用户可读文案, raw 为原始异常。"""

    def __init__(self, rendered: str, raw: Exception) -> None:
        super().__init__(rendered)
        self.rendered = rendered
        self.raw = raw


# ================================================================ LoopProvider 基类

class LoopProvider(ABC):
    """Loop 策略基类。

    子类实现 run_loop(), Agent 调用 current_loop.run_loop() 驱动主循环。
    """

    name: str = "base"
    description: str = ""

    @abstractmethod
    def run_loop(
        self,
        agent: Agent,
        user_input: str,
        *,
        stream: bool = True,
        on_token: Optional[Callable[[str], None]] = None,
        on_tool: Optional[Callable[[str, str], None]] = None,
        on_reason: Optional[Callable[[str], None]] = None,
        on_tool_result: Optional[Callable[[str, str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        max_iterations: Optional[int] = None,
        session_id: Optional[str] = None,
    ) -> str:
        """执行一轮完整对话, 返回最终答案文本。

        Args:
            agent: Agent 实例 (提供 model/messages/registry/ctx/session 等)
            user_input: 用户本轮输入
            stream: 是否流式
            on_token/tool/reason/tool_result/error: 回调
            max_iterations: 最大迭代次数 (None=使用 config)
            session_id: 会话 ID (供 A4 事件溯源)
        """
        ...

    def should_nudge(self, agent: Agent) -> bool:
        """是否应该触发技能蒸馏提醒。可在子类中自定义策略。"""
        from .agent_helpers import should_nudge
        interval = int(agent.config.get("agent.skill_nudge_interval", 3))
        return should_nudge(agent.turn_count, interval)

    def on_task_start(self, agent: Agent, user_input: str) -> None:
        """任务开始钩子。子类可覆写。"""

    def on_task_end(self, agent: Agent, answer: str, iteration: int) -> None:
        """任务结束钩子。子类可覆写。"""

    @staticmethod
    def _tool_messages_of_turn(messages: list, after_index: int) -> list:
        """取出某轮工具执行后新增的消息 (用于观察是否卡住)。"""
        return messages[after_index:] if 0 <= after_index < len(messages) else []

    @staticmethod
    def _maybe_override_model(agent: Agent, user_input: str) -> None:
        """自动路由覆盖: plan_execute / 卡住升级时由 AutoRouter 决定是否切换模型。

        与 ReAct 主循环保持一致: 仅当 override 非 0 时才真正切换模型,
        避免每步都做昂贵的难度分类。
        """
        auto = agent._auto
        if not auto.enabled or not (auto.plan_execute or auto.escalate):
            return
        override = auto.decide_override(agent._route_session)
        if override:
            keep_vision = getattr(getattr(agent.model, "capabilities", None), "vision", False)
            # 规划阶段强制模型 (router.plan_provider/plan_model): 仅规划首轮且已配置时返回
            # (provider, model), 否则空元组让路由按难度 tier 自行决定。
            force_target = auto.plan_target(agent._route_session)
            agent._maybe_route_model(
                user_input, override=override, has_images=keep_vision,
                force_target=force_target or None,
            )

    def _chat_turn(
        self,
        agent: Agent,
        *,
        stream: bool,
        on_token: Optional[Callable[[str], None]],
        on_reason: Optional[Callable[[str], None]],
    ) -> Optional[dict[str, Any]]:
        """执行一次「调用模型 → usage 记账 → 解析 → 落消息」的完整回合。

        ReAct / PlannerExecute 两个 Loop 的重复逻辑统一收口到这里, 避免双份漂移。
        返回解析后的 assistant 消息 dict; 模型返回 None (重试中) 时返回 None;
        模型调用失败抛 _ModelTurnError (文案已渲染为用户可读)。
        """
        try:
            result = agent._chat_with_retry(
                agent.messages, tools=agent._schemas(),
                stream=stream, on_token=on_token, on_reason=on_reason,
            )
        except Exception as exc:
            raise _ModelTurnError(_render_model_error(exc), exc) from exc
        if result is None:
            return None
        usage = getattr(result, "usage", None)
        if usage:
            agent._accumulate_usage(usage)
        msg_dict = agent._parse_assistant_message(result)
        agent.messages.append(msg_dict)
        agent._session_append("assistant", message=msg_dict)
        return msg_dict

    def _execute_tool_calls(
        self,
        agent: Agent,
        tool_calls: list[Any],
        *,
        on_tool: Optional[Callable[[str, str], None]],
        on_tool_result: Optional[Callable[[str, str], None]],
        on_token: Optional[Callable[[str], None]],
    ) -> None:
        """执行工具调用 + 验证回路 + 自动路由观察 (ReAct / PlannerExecute 共用)。"""
        n_before = len(agent.messages)
        agent._execute_tools(tool_calls, on_tool=on_tool, on_tool_result=on_tool_result)
        agent._run_verify_loop(tool_calls, on_token=on_token)
        agent._auto.observe_turn(
            agent._route_session,
            self._tool_messages_of_turn(agent.messages, n_before),
        )


# ================================================================ 默认: ReAct Loop

class ReActLoop(LoopProvider):
    """默认 ReAct 循环: think→tool→observe→think... 直到完成。

    这是从 agent.py 的 run() 方法抽出的标准实现。
    """

    name = "react"
    description = "标准 ReAct 循环: think → tool → observe → think"

    def run_loop(
        self,
        agent: Agent,
        user_input: str,
        *,
        stream: bool = True,
        on_token: Optional[Callable[[str], None]] = None,
        on_tool: Optional[Callable[[str, str], None]] = None,
        on_reason: Optional[Callable[[str], None]] = None,
        on_tool_result: Optional[Callable[[str, str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        max_iterations: Optional[int] = None,
        session_id: Optional[str] = None,
    ) -> str:
        self.on_task_start(agent, user_input)

        # 迭代上限: 与内联 ReAct 循环同源 (fusion.agent_loop_max_iterations, 默认 40)。
        # 早期这里写死 agent.max_iterations (默认 20) —— 复杂任务跑到一半就被掐断,
        # 也是"Agent 干一会儿活就停"的另一来源。
        from .agent_loop_fusion import resolve_max_iterations

        max_iter = resolve_max_iterations(agent.config, max_iterations)
        answer = ""
        # 续跑兜底计数 (防止"中途说句话就停"被无限续跑)
        agent._continue_nudges = 0
        continue_nudge_max = int(agent.config.get("fusion.continue_nudge_max", 3) or 0)

        # 循环守卫 (LoopGuard): 检测"原地打转/反复横跳"—— 同工具同参数反复、
        # 输出签名连续相同、A→B→A 振荡, 而非真正推进。命中则注入纠偏指令让模型
        # 换路, 而不是空转到 max_iter。可用 agent.loop_guard_enabled=False 关闭。
        guard = None
        if getattr(agent, "loop_guard_enabled", True):
            guard = LoopGuard()

        for iteration in range(1, max_iter + 1):
            if agent._cancel_event.is_set():
                break

            # 预算控制
            budget = float(agent.config.get("router.budget_limit", 0.0) or 0.0)
            if budget > 0:
                current_cost = agent._estimate_total_cost()
                if current_cost >= budget:
                    if on_token:
                        on_token(f"\n[预算已用尽] 已花费 ${current_cost:.4f} >= 上限 ${budget:.2f}, 自动停止。\n")
                    agent._session_append("budget.exceeded", cost=current_cost, budget=budget)
                    break

            agent.turn_count += 1

            # 自动模型路由
            self._maybe_override_model(agent, user_input)

            # 上下文压缩
            if agent.context_manager.needs_compact(agent.messages):
                agent._notify_hook("PreCompact", {"trigger": "auto"})
            agent.messages, _ = agent.context_manager.compact_if_needed(agent.messages)

            # 调用模型 + 记账 + 解析 + 落消息 (与 PlannerExecute 共用)
            try:
                msg_dict = self._chat_turn(
                    agent, stream=stream, on_token=on_token, on_reason=on_reason,
                )
            except _ModelTurnError as exc:
                if on_error:
                    on_error(exc.rendered)
                answer = f"[模型错误] {exc.raw}"
                break

            if msg_dict is None:
                continue

            tool_calls = msg_dict.get("tool_calls", [])
            if not tool_calls:
                answer = msg_dict.get("content", "")
                # ---- 续跑兜底: 模型可能在任务中途"说了一句话就停" ----
                # 纯文本回复历来被当作最终答案直接 break; 弱模型经常在多步任务中途
                # 输出一段解释/计划文本而不带工具调用, 循环随即终止 —— 用户观感
                # "Agent 干一会儿活就停下来, 任务还没干完"。
                #
                # 三段式判定 (文本线索不可靠, 最终以模型自己的确认为准):
                #   a) 文本明确表达"已完成" → 直接结束 (省一次往返);
                #   b) 这是对我们 DONE 询问的回应且给出完成答复 → 结束;
                #   c) 刚才在干工具活且还有续跑额度 → 注入询问, 让模型自己确认。
                had_tool_activity = any(
                    m.get("role") == "assistant" and m.get("tool_calls")
                    for m in agent.messages[-8:]
                )
                awaiting = getattr(agent, "_awaiting_done", False)
                if not agent._looks_unfinished(answer):
                    agent._awaiting_done = False
                    break
                if awaiting and ("done" in answer.lower()[:30]
                                 or any(c in answer for c in agent._DONE_CUES)):
                    agent._awaiting_done = False
                    break
                if had_tool_activity and agent._continue_nudges < continue_nudge_max:
                    agent._continue_nudges += 1
                    agent._awaiting_done = True
                    agent._session_append("continue_nudge", nudge=agent._continue_nudges)
                    agent.messages.append({"role": "user", "content": (
                        "若任务已经全部完成, 请只回复 DONE 并简述结果; "
                        "否则不要停下来解释, 直接继续执行下一步。")})
                    continue
                agent._awaiting_done = False
                break

            # 执行工具 (与 PlannerExecute 共用)
            self._execute_tool_calls(
                agent, tool_calls, on_tool=on_tool, on_tool_result=on_tool_result,
                on_token=on_token,
            )

            # 循环守卫: 喂本轮观测, 检测"原地打转/反复横跳"。命中则注入纠偏指令
            # (让模型换路), 而非空转到 max_iter。连续纠偏仍无效则放弃纠偏 (交 max_iter 兜底),
            # 避免纠偏本身死循环。
            if guard is not None:
                _out = msg_dict.get("content", "") or ""
                try:
                    check = guard.observe(TurnObservation(
                        output=_out,
                        tool_calls=[
                            (tc.get("function", {}).get("name", ""),
                             tc.get("function", {}).get("arguments", ""))
                            for tc in tool_calls
                        ],
                    ))
                except Exception as exc:  # noqa: BLE001 - 守卫失败不影响主循环
                    log.debug("LoopGuard.observe 失败已忽略: %s", exc)
                    check = None
                if check is not None and check.needs_correction:
                    agent._loop_corrections = getattr(agent, "_loop_corrections", 0) + 1
                    if agent._loop_corrections > 5:
                        # 连续纠偏仍卡住 → 停止纠偏, 交 max_iter 兜底 (不空转)
                        log.debug("LoopGuard 连续纠偏超限, 停止纠偏")
                    else:
                        hint = getattr(check, "correction_hint", "") or ""
                        agent._session_append("loop_correction",
                                              verdict=check.verdict.value,
                                              evidence=getattr(check, "evidence", ""))
                        agent.messages.append({"role": "user", "content":
                            f"[循环守卫] 检测到可能在原地打转 ({check.verdict.value})。"
                            f"{hint}\n请换一个思路或方案继续完成任务, 不要重复刚才的做法。"})
                        if on_token:
                            on_token(f"\n[循环守卫] 检测到原地打转, 已注入纠偏提示。\n")
                        continue

        # 达到最大迭代
        if not answer and iteration >= max_iter:
            answer = "(达到最大迭代次数, 已停止。)"

        # 技能蒸馏
        if self.should_nudge(agent):
            agent._nudge_round(on_token=on_token, on_reason=on_reason, on_error=on_error)

        self.on_task_end(agent, answer, iteration)
        return answer


# ================================================================ PlannerExecute Loop

class PlannerExecuteLoop(LoopProvider):
    """先规划后执行: 用强模型拆解任务为步骤, 再逐步用便宜模型执行。

    比纯 ReAct 省 token (规划只做一次), 适合复杂多步任务。
    """

    name = "plan_execute"
    description = "先规划后执行: 强模型规划 → 便宜模型逐步执行"

    def run_loop(
        self,
        agent: Agent,
        user_input: str,
        *,
        stream: bool = True,
        on_token: Optional[Callable[[str], None]] = None,
        on_tool: Optional[Callable[[str, str], None]] = None,
        on_reason: Optional[Callable[[str], None]] = None,
        on_tool_result: Optional[Callable[[str, str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        max_iterations: Optional[int] = None,
        session_id: Optional[str] = None,
    ) -> str:
        self.on_task_start(agent, user_input)

        # Phase 1: 规划 (用强模型)
        plan = self._plan(agent, user_input, on_token=on_token)
        if on_token:
            on_token(f"\n📋 规划:\n{plan}\n\n")

        # Phase 2: 逐步执行 (用便宜模型)
        max_iter = max_iterations or agent.config.get("agent.max_iterations", 20)
        steps = self._parse_plan(plan)
        answer = ""

        for i, step in enumerate(steps):
            if agent._cancel_event.is_set():
                break
            if i >= max_iter:
                break

            agent.turn_count += 1

            # 自动模型路由: 与 ReAct 主循环保持一致
            self._maybe_override_model(agent, user_input)

            # 注入当前步骤
            step_msg = f"[步骤 {i+1}/{len(steps)}] {step}\n请执行此步骤, 完成后汇报结果。"
            agent.messages.append({"role": "user", "content": step_msg})
            agent._session_append("user", message={"role": "user", "content": step_msg})

            # 压缩
            if agent.context_manager.needs_compact(agent.messages):
                agent.messages, _ = agent.context_manager.compact_if_needed(agent.messages)

            # 调用模型 + 记账 + 解析 + 落消息 + 工具执行 (与 ReAct 共用)
            try:
                msg_dict = self._chat_turn(
                    agent, stream=stream, on_token=on_token, on_reason=on_reason,
                )
            except _ModelTurnError as exc:
                if on_error:
                    on_error(exc.rendered)
                answer = f"[步骤 {i+1} 失败] {exc.raw}"
                break

            if msg_dict is None:
                continue

            tool_calls = msg_dict.get("tool_calls", [])
            if tool_calls:
                self._execute_tool_calls(
                    agent, tool_calls, on_tool=on_tool, on_tool_result=on_tool_result,
                    on_token=on_token,
                )

            answer = msg_dict.get("content", "")

        self.on_task_end(agent, answer, len(steps))
        return answer

    def _plan(self, agent: Agent, task: str, on_token: Any = None) -> str:
        """用强模型规划任务步骤。"""
        plan_prompt = (
            "你是资深工程师, 负责把任务拆解成可执行计划。要求:\n"
            "1. 拆成 3-8 个**具体可执行**的步骤, 每步一行, 以数字编号 (1. / 2. / 3.)。\n"
            "2. 每步写清『做什么 + 在哪个文件/位置 + 完成标准』, 避免空泛 (如只写『分析代码』)。\n"
            "3. 步骤按依赖顺序排列 (前一步的产出是后一步的输入); 有风险或易错的步骤标注注意点。\n"
            "4. 只输出编号步骤列表, 不要额外解释或寒暄。\n\n"
            f"任务: {task}"
        )
        try:
            # 尝试用 worker 模型规划 (如果配置了)
            plan_result = agent._chat_with_retry(
                [{"role": "user", "content": plan_prompt}],
                tools=[], stream=False, on_token=None, on_reason=None,
            )
            if hasattr(plan_result, "content"):
                return plan_result.content or task
            elif isinstance(plan_result, dict):
                return plan_result.get("content", task) if isinstance(plan_result.get("content"), str) else task
            return str(plan_result) if plan_result else task
        except Exception as exc:
            log.debug("PlannerExecuteLoop._plan(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return task  # 规划失败, 把原任务当单步执行

    @staticmethod
    def _parse_plan(plan: str) -> list[str]:
        """从规划文本中解析步骤列表。"""
        import re
        steps = []
        for line in plan.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            # 匹配 "1. xxx" / "1) xxx" / "步骤1: xxx"
            m = re.match(r"^\d+[\.\)]\s*(.+)$", line)
            if m:
                steps.append(m.group(1).strip())
                continue
            m = re.match(r"^步骤\s*\d+[：:]\s*(.+)$", line)
            if m:
                steps.append(m.group(1).strip())
                continue
            # 非编号行: 如果已有步骤, 这是补充说明
            if steps and not line[0].isdigit():
                steps[-1] += " " + line
        return steps if steps else [plan.strip()]


# ================================================================ DevLoop Provider

class DevLoopProvider(LoopProvider):
    """包装现有 DevLoop, 提供自主迭代能力。

    DevLoop 在 ReAct 基础上增加: 反思、降级、用户检查点、收敛检测。
    """

    name = "devloop"
    description = "自主开发循环: ReAct + 反思 + 降级 + 用户检查点"

    def run_loop(
        self,
        agent: Agent,
        user_input: str,
        *,
        stream: bool = True,
        on_token: Optional[Callable[[str], None]] = None,
        on_tool: Optional[Callable[[str, str], None]] = None,
        on_reason: Optional[Callable[[str], None]] = None,
        on_tool_result: Optional[Callable[[str, str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        max_iterations: Optional[int] = None,
        session_id: Optional[str] = None,
    ) -> str:
        from .devloop import DevLoop

        self.on_task_start(agent, user_input)

        def _on_checkpoint(report: str) -> str:
            """检查点: 在 TUI 中展示并获取用户反馈。"""
            if on_token:
                on_token(f"\n--- 检查点 ---\n{report[:500]}\n---\n")
            return ""  # headless: 继续循环

        loop = DevLoop(
            agent=agent,
            config=agent.config,
            on_checkpoint=_on_checkpoint,
        )
        answer = loop.run(
            task=user_input,
            stream=stream,
            on_token=on_token,
            on_tool=on_tool,
            on_reason=on_reason,
        )

        self.on_task_end(agent, answer, agent.turn_count)
        return answer


# ================================================================ Loop 注册表

class LoopRegistry:
    """Loop 实例注册表: 管理可用的 LoopProvider 并按名称切换。

    Kernel 默认注册 ReActLoop; 用户可通过 config loop.provider 切换。
    """

    def __init__(self) -> None:
        self._loops: dict[str, LoopProvider] = {}
        self._current: Optional[LoopProvider] = None

    def register(self, loop: LoopProvider) -> None:
        self._loops[loop.name] = loop
        if self._current is None:
            self._current = loop

    def set_current(self, name: str) -> None:
        if name in self._loops:
            self._current = self._loops[name]
        else:
            raise ValueError(f"未知 Loop: {name}. 可用: {list(self._loops.keys())}")

    def get_current(self) -> LoopProvider:
        return self._current or self._loops.get("react", ReActLoop())

    def list_available(self) -> list[dict[str, str]]:
        return [{"name": l.name, "description": l.description} for l in self._loops.values()]

    @property
    def current_name(self) -> str:
        return self._current.name if self._current else "react"
