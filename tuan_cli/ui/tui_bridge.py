# -*- coding: utf-8 -*-
"""TUI UI 桥接 —— 让 slash 命令 / 后台线程的输出进入全屏 TUI 界面。

问题: cmd_slash 里所有 ui.info/ui.success 以及 WebServer.serve_forever 的
print() 都直接写 stdout。在 QxtTUI (prompt_toolkit 全屏 Application) 运行时,
这些输出绕过渲染层直接打进终端, 表现为"新输出挤爆 TUI 界面"。

解决: QxtTUI 启动后调用 attach_ui(), 把 _ui_singleton._ui 替换为本桥接实例。
桥接把所有 UI 方法转发为 QxtTUI.append_log() —— 由 TUI 渲染层安全绘制,
从任意线程调用都不会破坏界面 (append_log 内部只做 invalidate)。
"""
from __future__ import annotations

import time
from typing import Any, List, Optional

import logging
log = logging.getLogger(__name__)


class TuiUI:
    """把 REPL UI 接口转发到 QxtTUI 日志区的桥接实现。

    覆盖 _ui_singleton.ui 在 slash 命令路径中会用到的全部方法;
    未覆盖的方法 (状态条更新等) 由 cmd_chat 直接调用 tui, 不经 ui。
    """

    def __init__(self, tui: Any) -> None:
        self._tui = tui
        self._tokens = 0
        self._streamed_chars = 0      # 本轮已流式上屏的字符数 (answer_md 去重)
        self._last_stream_at = 0.0

    # ------------------------------------------------------------ 文本输出
    def info(self, text: str) -> None:
        self._tui.append_log(str(text), cls="class:textdim")

    def agent_info(self, text: str, cls: str = "class:textdim") -> None:
        """后台自主任务输出 (经 @agent 徽章, OpenCode 风格)。

        供 /superagent 的子命令把「后台任务视角」的文本 (如 status/panel)
        以 @agent 青绿徽章推入对话区, 与用户主动发起的普通命令输出区分。
        """
        if hasattr(self._tui, "_append_agent_line"):
            self._tui._append_agent_line(str(text), cls=cls)
        else:
            self._tui.append_log(str(text), cls=cls)

    def error(self, text: str) -> None:
        self._tui.append_log(f"  ✗ {text}", cls="class:error")

    def success(self, text: str) -> None:
        self._tui.append_log(f"  ✓ {text}", cls="class:success")

    def begin_turn(self) -> None:
        """一轮对话开始: 由 cmd_chat._run_turn 在 agent.run 之前调用。"""
        self._streamed_chars = 0
        self._last_stream_at = 0.0

    def answer_md(self, text: str) -> None:
        # 本轮 token 已由 stream() 转发进 stream_assistant → 只做收尾,
        # 不再把整段回答 append_log 一遍 (避免 TUI 里输出重复两遍)。
        # 旧实现是纯 pass 的 stream + 无条件 append_log, 流式模式下 answer
        # 通常为空, 于是整轮模型输出凭空消失 —— 这就是"模型输出不反 TUI"。
        if self._streamed_chars:
            try:
                end = getattr(self._tui, "end_stream", None)
                if end:
                    end()
            except Exception as exc:  # noqa: BLE001
                log.debug("TuiUI.answer_md(): end_stream 失败: %s", exc)
            self.begin_turn()
            return
        # 非流式 / 命令输出: TUI 日志区按纯文本渲染, markdown 源码保留可读性
        self._tui.append_log(str(text))

    def think_start(self) -> None:
        pass  # TUI 自带思考月亮动画

    def stream(self, token: str) -> None:
        """token 统一转发到 TUI 流式渲染层, 不再吞掉 (Hermes/Claude Code 同款)。

        旧实现是 pass, 注释称"由 stream_assistant 负责", 但通用 _run_turn 路径
        的 on_token 只到 ui.stream, 与 submit_in_tui 的专有接线互不相通。
        """
        if not token:
            return
        text = str(token)
        self._streamed_chars += len(text)
        self._last_stream_at = time.monotonic()
        fn = getattr(self._tui, "stream_assistant", None)
        if fn is not None:
            fn(text)
        else:
            self._tui.append_log(text, cls="class:textdim")

    def reason(self, text: str) -> None:
        """推理分片累积进审计面板, 与 submit_in_tui 的 stream_reason 同路径。

        旧实现逐 token ``append_log("  ? ...")``: 思考文本被拆成成百上千条
        独立日志行刷屏, 且 append_log 的 _is_duplicate_event 只比对最近一条,
        连续两个相同 token (中文极常见) 第二条会被当重复丢掉 —— 思考内容
        静默缺字。TUI 有 stream_reason 时一律走它, 无此钩子才降级。
        """
        if not text:
            return
        fn = getattr(self._tui, "stream_reason", None)
        if fn is not None:
            fn(str(text))
        else:
            self._tui.append_log(f"  ? {text}", cls="class:textdim")

    def tool_call(self, name: str, args: dict) -> None:
        self._tui.append_log(f"  tool {name} {str(args)[:120]}", cls="class:warning")

    def tool_result(self, name: str, result: str) -> None:
        failed = any(k in result for k in ("[错误]", "[已拒绝]", "Error", "error:", "Traceback", "失败"))
        icon = "✗" if failed else "✓"
        flat = (result or "").replace("\n", " ").strip()
        s = flat[:200] + ("…" if len(flat) > 200 else "")
        self._tui.append_log(f"  └─ {icon} {s}", cls="class:error" if failed else "class:textdim")

    def usage(self, usage: dict) -> None:
        # Kimi 风格配额面板 (复用 kimi_modules.render_usage_panel)
        if hasattr(self._tui, "append_usage_panel"):
            self._tui.append_usage_panel(usage)
            return
        pt = usage.get("prompt_tokens", 0)
        ct = usage.get("completion_tokens", 0)
        self._tui.append_log(f"  tokens: prompt {pt} / completion {ct}", cls="class:textdim")

    def show_more(self) -> None:
        pass

    # ------------------------------------------------------------ 状态/计数
    def add_tokens(self, n: int) -> None:
        self._tokens += max(0, int(n))

    def set_context_pct(self, pct: float, used: int = 0, budget: int = 0) -> None:
        pass  # TUI 底部 context 条由 tui.set_context_info 维护

    def context_bar(self, info: dict) -> None:
        pass

    def mascot_set(self, state: str) -> None:
        pass

    # ------------------------------------------------------------ 模型提问
    def ask_user(self, question: str, options: Optional[list[str]] = None) -> str:
        """TUI 内提问: 渲染可选择卡片并阻塞等待 (与 QxtTUI.ask_user 同路径)。

        `ask_user` 工具 (session_tools._ask_user_handler) 优先探测 `ctx.ui` 上的
        本钩子; 命中即走对话区卡片 (↑↓ 选择 / Enter 确认), 不再 print()+input()
        把文本直接写进全屏 TUI 的屏幕。
        """
        try:
            return str(self._tui.ask_user(question, options or []) or "")
        except Exception as exc:  # noqa: BLE001
            log.debug("TuiUI.ask_user(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return ""

    # ------------------------------------------------------------ 鼠标跟踪 (/mouse)
    def set_mouse_tracking(self, mode: str) -> str:
        """转发运行时分级跟踪到 TUI (Hermes ``/mouse`` 同款)。"""
        fn = getattr(self._tui, "set_mouse_tracking", None)
        if fn is None:
            return ""
        return str(fn(mode))

    def current_mouse_tracking(self) -> str:
        fn = getattr(self._tui, "current_mouse_tracking", None)
        return str(fn()) if fn else ""

    # ------------------------------------------------------------ 交互确认
    def confirm(self, prompt: str, *, expected: Optional[str] = None,
                position: Optional[int] = None) -> bool:
        """TUI 内确认: 挂起应用读一次性确认码 (与 QxtTUI.confirm 同路径)。"""
        try:
            result = self._tui.confirm(prompt, expected=expected, position=position)
            return bool(result)
        except Exception:  # noqa: BLE001
            from ..core.whitelist import interactive_confirm
            return bool(interactive_confirm(prompt, expected=expected, position=position))
