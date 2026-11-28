"""DeepSeek Harness 适配器。

调用方式: `dsh --prompt "<prompt>"` (DeepSeek Harness 是当前的编码代理运行环境)。
输出: 文本流 (stdout); 有 subagent / workflow 能力, 适合复杂编排。
"""
from __future__ import annotations

from ..base import AgentAdapter, TaskRequest


class DeepSeekHarnessAdapter(AgentAdapter):
    id = "deepseek-harness"
    display_name = "DeepSeek Harness"
    description = "DeepSeek Harness; 复杂编排与 subagent 调度"
    command = ("dsh", "deepseek-harness")
    verify = "deepseek"  # dsh/deepseek-harness 的版本输出含 deepseek 标识
    # 打分权重: yolo (yolo) 模式最契合, 因 DSH 有完整 workflow/subagent
    weights = {"chat": 3, "sync": 3, "auto": 4, "yolo": 5}
    # 图标: DeepSeek 鲸鱼简笔 (品牌蓝 #4D6BFE)
    icon = (
        '<ellipse cx="12" cy="13" rx="9" ry="6" fill="#4D6BFE"/>'
        '<path d="M3 13 C3 9 7 5 12 5 C17 5 21 9 21 13" fill="#4D6BFE"/>'
        '<path d="M18 8 L22 5 L21 10 Z" fill="#4D6BFE"/>'
        '<circle cx="8" cy="13" r="1.5" fill="white"/>'
        '<circle cx="16" cy="13" r="1.5" fill="white"/>'
        '<circle cx="8" cy="13" r="0.6" fill="#1A1A2E"/>'
        '<circle cx="16" cy="13" r="0.6" fill="#1A1A2E"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        # --prompt: 非交互模式, 一次性执行; --no-tui 禁用 TUI
        return ["dsh", "--prompt", task.prompt]
