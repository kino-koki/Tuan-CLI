"""Qwen Code 适配器。

调用方式: `qwen -p "<prompt>"` (Alibaba 通义千问代码 CLI, gemini-cli fork)。
输出: 文本流 (stdout)。命令名兼容 `qwen` / `qwen-code`;
如不同, 可通过环境变量 TUAN_QWEN_CMD 覆盖。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class QwenCodeAdapter(AgentAdapter):
    id = "qwen-code"
    display_name = "Qwen Code"
    description = "阿里通义千问代码 CLI; 中文代码助手"
    command = ("qwen", "qwen-code")
    verify = "qwen"
    # 打分权重: auto (中文代码/创意) 兼顾
    weights = {"chat": 4, "sync": 3, "auto": 4, "yolo": 3}
    # 图标: Qwen 圆环 + 中文字 (通义紫)
    icon = (
        '<circle cx="12" cy="12" r="9" fill="none" stroke="#615CED" '
        'stroke-width="2"/>'
        '<circle cx="12" cy="12" r="5" fill="none" stroke="#615CED" '
        'stroke-width="1.2" opacity="0.5"/>'
        '<text x="12" y="15" text-anchor="middle" font-size="7" '
        'font-weight="bold" fill="#615CED">通</text>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_QWEN_CMD") or "qwen"
        return [cmd, "-p", task.prompt]
