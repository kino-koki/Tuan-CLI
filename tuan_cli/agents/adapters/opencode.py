"""OpenCode 适配器 (SST opencode, 开源 github.com/sst/opencode)。

调用方式: `opencode run "<prompt>"` (非交互 run 子命令)。
输出: 文本流 (stdout)。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class OpenCodeAdapter(AgentAdapter):
    id = "opencode"
    display_name = "OpenCode"
    description = "SST OpenCode; 开源终端编码 agent"
    command = ("opencode",)
    verify = "opencode"
    # 打分权重: auto (代码) 最契合, sync 次之
    weights = {"chat": 3, "sync": 4, "auto": 5, "yolo": 3}
    # 图标: OpenCode 方括号 + 光标 (青绿)
    icon = (
        '<rect x="3" y="4" width="18" height="16" rx="2" fill="none" '
        'stroke="#12A594" stroke-width="2"/>'
        '<path d="M7 9 L10 12 L7 15" fill="none" stroke="#12A594" '
        'stroke-width="2" stroke-linecap="round"/>'
        '<line x1="12" y1="15" x2="17" y2="15" stroke="#12A594" '
        'stroke-width="2" stroke-linecap="round"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_OPENCODE_CMD") or "opencode"
        return [cmd, "run", task.prompt]