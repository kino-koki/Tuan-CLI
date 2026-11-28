"""Claude Code 适配器。

调用方式: `claude -p "<prompt>"` (print 模式, 非交互, 一次性输出)。
Claude Code 是 Anthropic 官方 CLI, 用于代码编辑与对话。

输出: 纯文本流 (stdout 每行一个片段)。
"""
from __future__ import annotations

from ..base import AgentAdapter, TaskRequest


class ClaudeCodeAdapter(AgentAdapter):
    id = "claude-code"
    display_name = "Claude Code"
    description = "Anthropic 官方 CLI; 代码编辑与对话"
    command = ("claude", "claude-code")
    verify = "claude"  # --version 输出如 "1.2.3 (Claude Code)" 含此标识
    # 打分权重: chat 模式最强, 其他模式也可用
    weights = {"chat": 5, "sync": 4, "auto": 3, "yolo": 2}
    # 图标: Claude 星芒 (Anthropic clay 橙)
    icon = (
        '<path d="M12 2 L13.2 9.2 L20.4 8 L14.4 12 L20.4 16 L13.2 14.8 '
        'L12 22 L10.8 14.8 L3.6 16 L9.6 12 L3.6 8 L10.8 9.2 Z" '
        'fill="#D97757"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        # -p / --print: 一次性输出, 不进入交互 REPL
        return ["claude", "-p", task.prompt]
