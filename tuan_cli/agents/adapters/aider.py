"""Aider 适配器。

调用方式: `aider --message "<prompt>" --yes-always --no-pretty` (AI 结对编程 CLI)。
输出: 文本流 (stdout)。Aider 默认交互式, 这里用 --message 跑单轮, --yes-always
自动接受 git 提交等确认, --no-pretty 关掉 ANSI 美化便于解析。
如命令名不同, 可通过环境变量 TUAN_AIDER_CMD 覆盖。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class AiderAdapter(AgentAdapter):
    id = "aider"
    display_name = "Aider"
    description = "AI 结对编程; 仓库内精准代码编辑"
    command = ("aider",)
    verify = "aider"
    # 打分权重: auto (代码编辑) 最契合; sync 次之
    weights = {"chat": 3, "sync": 4, "auto": 5, "yolo": 2}
    # 图标: Aider 代码方块 (Python 蓝黄双色)
    icon = (
        '<rect x="3" y="4" width="18" height="16" rx="2" fill="none" '
        'stroke="#6E9BCC" stroke-width="1.5"/>'
        '<path d="M8 10 L5.5 12 L8 14" stroke="#3776AB" stroke-width="1.8" '
        'fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M16 10 L18.5 12 L16 14" stroke="#FFD43B" stroke-width="1.8" '
        'fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
        '<line x1="13" y1="8" x2="11" y2="16" stroke="#FFD43B" '
        'stroke-width="1.5" stroke-linecap="round"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_AIDER_CMD") or "aider"
        return [cmd, "--message", task.prompt, "--yes-always", "--no-pretty"]
