"""tuan_cli.sdk — 可嵌入的公开 Python Agent SDK 门面。

对标 Claude Code Agent SDK (``@anthropic-ai/claude-agent-sdk`` 的
``query()``) 的**进程内**等价面：外部 Python 脚本 / CI / notebook 可以在
当前进程内构造 agent、注册回调式 hooks、注入 permissions、拿到事件流，
无需拉起 CLI 子进程。

能力映射（真实接线，非模拟）：
- **进程内 agent**：``SdkAgent.run()`` 调用真实 ``core.agent.Agent.run()``
  （经 ``app.create_agent`` 装配），复用 ReAct 循环、上下文压缩、
  Goal/Plan/YOLO 模式、会话事件流。
- **回调式 hooks**：``SdkConfig.hooks`` 里的 ``(event, matcher, fn)`` 通过
  ``HookManager.register_inproc()`` 挂在 **真实** ``agent.ctx.hooks``
  （create_agent 已注入、tools/base.py 执行链已消费），与配置驱动的
  外部脚本 hook 共用同一裁决语义（exit-code-2 真值表 + fail-closed）。
- **permissions**：``SdkConfig.permission_mode`` / ``confirm`` / 
  ``allowed_tools`` 直接注入 ``create_agent(confirm=...)`` 与
  ``ctx.allowed_tools`` —— 这是 Agent 权限闸门的真实注入点。
- **事件流**：``Agent.run(on_token/on_tool/on_tool_result/on_error)`` 的
  真实回调面转成 :class:`SdkEvent` 列表，供 CI 断言 / 测试消费。

设计约束：
- 默认 fail-closed：``confirm`` 未提供且非 bypass 时，危险工具被拒绝。
- ``bare``（CI 纯净）或 ``safe_mode`` 下 ``agent.ctx.hooks`` 为 None，
  此时进程内回调 hooks 无法挂载——如实降级（记录于 ``warnings``），
  不伪造注册。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

__all__ = [
    "SdkConfig",
    "SdkAgent",
    "SdkEvent",
    "SdkResult",
    # v56: B9 agent_sdk 客户端面 (原 tuan_cli/sdk.py 被同名包遮蔽, 迁入
    # sdk/client.py 后从包重导出, 两套门面在同一个 import 面上都可达)。
    "TuanClient",
    "create_client",
    "PERMISSION_MODES",
    "SDK_VERSION",
]

# 放在 __all__ 之后、类定义之前: 纯重导出, 不改变本模块任何既有语义。
from .client import (  # noqa: E402
    PERMISSION_MODES,
    SDK_VERSION,
    TuanClient,
    create_client,
)


@dataclass
class SdkConfig:
    """可嵌入 SDK 的配置 (对标 Claude Code Agent SDK 的 query() options)。

    字段语义:
    - ``workspace``: 工作目录 (默认当前目录)。
    - ``permission_mode``: ``"default"`` | ``"bypassPermissions"`` |
      ``"plan"`` (只读) | ``"acceptEdits"`` (写工具免确认)。
    - ``confirm``: 权限回调 ``Callable[[str], bool]`` (None=默认 fail-closed)。
    - ``allowed_tools``: ``--allowedTools`` 语法字符串 (如
      ``"Bash(npm test),Read,Edit,Write"``)。
    - ``hooks``: 进程内回调 hooks 列表，每项 ``(event, matcher, fn)`` 或
      ``{"event":..., "matcher":..., "fn":...}``；``fn(payload) -> dict|str|None``。
    - ``model`` / ``system_extra`` / ``max_iterations`` / ``session_id``: 直通。
    - ``bare`` / ``safe_mode``: 传 ``app.build_kernel`` (CI 纯净 / 安全模式)。
    """

    workspace: str = "."
    permission_mode: str = "default"
    confirm: Optional[Callable[[str], bool]] = None
    allowed_tools: str = ""
    hooks: list = field(default_factory=list)
    model: str = ""
    system_extra: str = ""
    user_mode: bool = False
    max_iterations: Optional[int] = None
    session_id: Optional[str] = None
    bare: bool = False
    safe_mode: bool = False
    exclude_tools: tuple = ()
    # 高级/测试扩展点: build_kernel 之后、create_agent 之前调用, 允许注入
    # 自定义模型 / 调整配置 (如替换 model_adapter)。不改变公开语义。
    kernel_patch: Optional[Callable[[Any], None]] = None


@dataclass
class SdkEvent:
    """进程内会话事件 (对标 Claude Code Agent SDK 的 stream_event)。

    ``type`` 取值:
    - ``"user"``: 用户消息; ``"assistant"``: 模型回复 (``text``)。
    - ``"tool_use"``: 工具调用 (``tool`` + ``args``);
    - ``"tool_result"``: 工具结果 (``tool`` + ``result``);
    - ``"error"``: 执行错误 (``error``); ``"system"``: 系统事件。
    """

    type: str
    text: str = ""
    tool: str = ""
    args: str = ""
    result: str = ""
    error: str = ""
    usage: dict = field(default_factory=dict)


@dataclass
class SdkResult:
    """一次 ``SdkAgent.run()`` 的完整结果。

    - ``text``: 最终回复文本 (与 ``Agent.run()`` 返回值一致)。
    - ``events``: 事件流 (``SdkEvent`` 列表)。
    - ``usage``: 本会话 token 用量 (``prompt_tokens``/``completion_tokens``)。
    - ``turn_count``: 回合数; ``context_stats``: 上下文统计;
      ``resilience``: 韧性状态; ``messages``: 会话消息 (只读快照)。
    - ``warnings``: 降级记录 (如 hooks 未挂载)。
    """

    text: str = ""
    events: list[SdkEvent] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    turn_count: int = 0
    context_stats: dict = field(default_factory=dict)
    resilience: dict = field(default_factory=dict)
    messages: list = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class SdkAgent:
    """可嵌入的进程内 agent (对标 Claude Code Agent SDK 的 ``query()``)。

    用法::

        from tuan_cli.sdk import SdkAgent, SdkConfig

        agent = SdkAgent(SdkConfig(
            workspace=".",
            permission_mode="bypassPermissions",
            allowed_tools="Bash(npm test),Read,Edit,Write",
            hooks=[("PreToolUse", "Bash", lambda p: {"decision": "block"})],
        ))
        result = agent.run("写一个 hello 文件")
        for ev in result.events:
            print(ev.type, ev.text or ev.tool or "")
    """

    def __init__(self, config: SdkConfig) -> None:
        self.config = config
        self._agent: Any = None
        self._kernel: Any = None
        self._closed = False
        self.warnings: list[str] = []

    # ------------------------------------------------------------ 装配

    def _ensure(self) -> Any:
        """惰性装配真实 Agent (kernel + create_agent + hooks + permissions)。"""
        if self._closed:
            # 已 close(): 不允许再装配, 返回 None 表示关闭态。
            return None
        if self._agent is not None:
            return self._agent
        from ..app import build_kernel, create_agent

        kernel = build_kernel(bare=self.config.bare,
                              safe_mode=self.config.safe_mode)
        self._kernel = kernel
        conf = kernel.require("config")

        # 扩展点: build_kernel 后、create_agent 前回调 (模型替换/配置调整)。
        if self.config.kernel_patch is not None:
            try:
                self.config.kernel_patch(kernel)
            except Exception as exc:  # noqa: BLE001
                self.warnings.append(f"kernel_patch 失败: {exc}")

        # 模型切换 (可选)
        if self.config.model:
            try:
                from ..models.plugin import ModelPlugin
                from ..models.base import ModelAdapter
                ModelPlugin.switch_model(kernel, {"model": self.config.model})
            except Exception as exc:  # noqa: BLE001
                self.warnings.append(f"模型切换失败: {exc}")

        # 权限回调: bypass -> 全放行; 显式 confirm -> 用之; 否则 fail-closed 拒绝。
        if self.config.permission_mode == "bypassPermissions":
            confirm: Callable[[str], bool] = lambda _q: True
        elif self.config.permission_mode == "acceptEdits":
            confirm = self._confirm_accept_edits
        elif self.config.confirm is not None:
            confirm = self.config.confirm
        else:
            confirm = self._confirm_default

        # 真实注入点: create_agent(confirm=...) 是 Agent.ctx.confirm 的权限闸门。
        agent = create_agent(
            kernel,
            self.config.workspace or ".",
            confirm=confirm,
            exclude_tools=self.config.exclude_tools or (),
            system_extra=self.config.system_extra or "",
            user_mode=self.config.user_mode,
        )

        # allowed_tools / denied_tools 真实接线 (作用域白名单, 免确认加分项)。
        if self.config.allowed_tools:
            from ..core.allowed_tools import AllowedTools
            agent.ctx.allowed_tools = AllowedTools.parse(self.config.allowed_tools)

        # plan 模式: 只读 (对标 Claude Code --permission-mode plan)。
        if self.config.permission_mode == "plan":
            agent.plan_mode = True
            agent.ctx.plan_mode = True

        # 进程内回调式 hooks: 挂在真实 agent.ctx.hooks (create_agent 已注入)。
        # bare/safe_mode 下 create_agent 不注入 HookManager —— 此时 SDK 作为
        # 嵌入方自行装配一个 (enabled 默认 True, 仅承载进程内回调), 保证
        # 回调有真实消费者 (tools/base.py 读 ctx.hooks)。如实记录来源。
        hm = getattr(agent.ctx, "hooks", None)
        if hm is None:
            if self.config.hooks:
                from ..hooks.manager import HookManager
                try:
                    hm = HookManager({}, self.config.workspace or ".",
                                     kernel=kernel)
                    agent.ctx.hooks = hm
                    setattr(conf, "_hooks", hm)
                    self.warnings.append(
                        "hooks 挂载来源: sdk (bare/safe_mode 下 "
                        "create_agent 未注入, SDK 自行装配)")
                except Exception as exc:  # noqa: BLE001
                    hm = None
                    self.warnings.append(f"hooks 挂载失败: {exc}")
            else:
                hm = None
        if hm is None:
            if self.config.hooks:
                self.warnings.append(
                    "hooks 未挂载: 无法装配 HookManager, 进程内回调已跳过 "
                    "(降级, 不伪造)")
        else:
            for spec in self.config.hooks:
                self._register_hook(hm, spec)

        self._agent = agent
        return agent

    def _register_hook(self, hm: Any, spec: Any) -> None:
        """把一条 hooks 配置项注册到真实 HookManager。"""
        if callable(spec):
            hm.register_inproc("PreToolUse", "*", spec)
            return
        if isinstance(spec, tuple) and len(spec) >= 2:
            event, matcher = spec[0], spec[1]
            fn = spec[2] if len(spec) > 2 else None
            if fn is not None:
                hm.register_inproc(str(event), str(matcher or "*"), fn)
            return
        if isinstance(spec, dict):
            event = spec.get("event", "PreToolUse")
            fn = spec.get("fn") or spec.get("callback")
            matcher = spec.get("matcher", "*")
            if fn is not None:
                hm.register_inproc(str(event), str(matcher or "*"), fn)
            else:
                self.warnings.append(
                    f"hooks 条目缺 fn: {event!r} (已跳过)")
            return
        self.warnings.append(f"未知 hooks 条目类型: {type(spec).__name__}")

    def _confirm_default(self, _question: str) -> bool:
        """默认 fail-closed: 未显式授权时拒绝危险工具。"""
        return False

    def _confirm_accept_edits(self, question: str) -> bool:
        """acceptEdits: 写类工具免确认, 其余仍需回调。"""
        if self.config.confirm is not None:
            return self.config.confirm(question)
        lowered = question.lower()
        write_keys = ("write", "edit", "create", "delete", "append")
        if any(k in lowered for k in write_keys):
            return True
        return False

    # ------------------------------------------------------------ 运行

    def run(self, prompt: str, on_event: Optional[Callable[[SdkEvent], None]] = None) -> SdkResult:
        """运行一轮完整会话，返回事件流 + 用量快照。

        事件流来自 ``Agent.run(on_token/on_tool/on_tool_result/on_error)``
        的**真实回调面**；``on_event`` 为同步观察回调 (每个事件触发一次)。
        """
        agent = self._ensure()
        if agent is None:
            return SdkResult(text="", warnings=list(self.warnings) + [
                "sdk 已关闭, 无法运行"])
        events: list[SdkEvent] = []

        def emit(ev: SdkEvent) -> None:
            events.append(ev)
            if on_event is not None:
                try:
                    on_event(ev)
                except Exception:  # noqa: BLE001 - 观察回调异常不掀翻会话
                    pass

        def on_token(text: str) -> None:
            emit(SdkEvent(type="assistant", text=text))

        def on_tool(name: str, args: str) -> None:
            emit(SdkEvent(type="tool_use", tool=name, args=args))

        def on_tool_result(name: str, result: str) -> None:
            emit(SdkEvent(type="tool_result", tool=name, result=result))

        def on_error(message: str) -> None:
            emit(SdkEvent(type="error", error=message))

        answer = agent.run(
            prompt,
            stream=True,
            on_token=on_token,
            on_tool=on_tool,
            on_tool_result=on_tool_result,
            on_error=on_error,
            max_iterations=self.config.max_iterations,
            session_id=self.config.session_id,
        )
        return self._result(agent, answer, events)

    def _result(self, agent: Any, answer: str, events: list[SdkEvent]) -> SdkResult:
        usage = dict(getattr(agent, "total_usage", {}) or {})
        ctx = {}
        res = {}
        try:
            ctx = dict(agent.context_stats() or {})
        except Exception:  # noqa: BLE001
            ctx = {}
        try:
            res = dict(agent.resilience_status() or {})
        except Exception:  # noqa: BLE001
            res = {}
        messages = []
        try:
            messages = list(getattr(agent, "messages", []) or [])
        except Exception:  # noqa: BLE001
            messages = []
        return SdkResult(
            text=answer,
            events=events,
            usage=usage,
            turn_count=int(getattr(agent, "turn_count", 0) or 0),
            context_stats=ctx,
            resilience=res,
            messages=messages,
            warnings=list(self.warnings),
        )

    # ------------------------------------------------------------ 代理

    def cancel(self) -> None:
        """取消当前运行 (调用真实 Agent.cancel)。"""
        if self._agent is not None:
            try:
                self._agent.cancel()
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        """释放 kernel 资源 (幂等)。

        尽力而为：调用 kernel 的 ``shutdown``/``close`` 钩子 (若存在)，
        不抛异常。不做 session 深度清理 —— 那属于 CLI 生命周期,
        SDK 只保证自身引用不泄漏。
        """
        if self._kernel is not None:
            for hook_name in ("shutdown", "close", "stop"):
                hook = getattr(self._kernel, hook_name, None)
                if callable(hook):
                    try:
                        hook()
                    except Exception:  # noqa: BLE001 - 清理失败不掀翻
                        pass
            self._kernel = None
        self._agent = None
        self._closed = True

    @property
    def agent(self) -> Any:
        """底层真实 ``core.agent.Agent`` (仅供高级用法, 懒装配)。"""
        return self._ensure()

    @property
    def kernel(self) -> Any:
        """底层真实 ``Kernel`` (仅供高级用法, 懒装配)。"""
        self._ensure()
        return self._kernel