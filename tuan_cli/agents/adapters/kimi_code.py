"""Kimi Code 适配器。

调用方式: `kimi-code --prompt "<prompt>"` (Moonshot AI 官方 CLI)。
输出: 文本流 (stdout)。
"""
from __future__ import annotations

from ..base import AgentAdapter, TaskRequest


class KimiCodeAdapter(AgentAdapter):
    id = "kimi-code"
    display_name = "Kimi Code"
    description = "Moonshot AI 官方 CLI; 代码生成与对话"
    command = ("kimi-code", "kimi")
    verify = "kimi"
    # 打分权重: auto (代码) 模式次优先 (codex 第一)
    weights = {"chat": 3, "sync": 3, "auto": 4, "yolo": 2}
    # 图标: Kimi 月亮 (Moonshot 黑紫渐变, 月牙造型)
    icon = (
        '<defs><linearGradient id="km-g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#1A1A2E"/>'
        '<stop offset="100%" stop-color="#5B21B6"/>'
        '</linearGradient></defs>'
        '<path d="M17.5 3 A9 9 0 1 0 21 12 A7.5 7.5 0 1 1 17.5 3 Z" '
        'fill="url(#km-g)"/>'
        '<circle cx="18" cy="6" r="1.5" fill="#FCD34D" opacity="0.9"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        return ["kimi-code", "--prompt", task.prompt]
