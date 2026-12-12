"""Crush 适配器 (Charm Crush, 开源 github.com/charmbracelet/crush)。

调用方式: `crush run "<prompt>"` (非交互 run 子命令)。
输出: 文本流 (stdout)。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class CrushAdapter(AgentAdapter):
    id = "crush"
    display_name = "Crush"
    description = "Charm Crush; 开源多模型终端编码 agent"
    command = ("crush",)
    verify = "crush"
    # 打分权重: auto (代码) 最契合, chat 次之 (Crush 多模型切换适合对话)
    weights = {"chat": 4, "sync": 3, "auto": 5, "yolo": 3}
    # 图标: Crush 心形 + 闪 (Charm 粉红)
    icon = (
        '<path d="M12 21 C5 15 2 11 2 7.5 C2 4.5 4.5 3 7 3 '
        'C9 3 11 4.5 12 6 C13 4.5 15 3 17 3 C19.5 3 22 4.5 22 7.5 '
        'C22 11 19 15 12 21 Z" fill="#FF6F91"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_CRUSH_CMD") or "crush"
        return [cmd, "run", task.prompt]