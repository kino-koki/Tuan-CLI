"""Google Antigravity (反重力) CLI 适配器。

调用方式: `antigravity --prompt "<prompt>"` (Google Antigravity 非交互 prompt 模式)。
输出: 文本流 (stdout)。命令名兼容 `antigravity` / `antigravity-cli`;
如不同, 可通过环境变量 TUAN_ANTIGRAVITY_CMD 覆盖。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class AntigravityAdapter(AgentAdapter):
    id = "antigravity"
    display_name = "Antigravity"
    description = "Google 反重力 CLI; Agentic 编码与多文件重构"
    command = ("antigravity", "antigravity-cli")
    verify = "antigravity"
    # 打分权重: auto (代码) 与 yolo (自主) 模式最契合
    weights = {"chat": 4, "sync": 3, "auto": 5, "yolo": 5}

    # 图标: 反重力向上箭头 (Google 蓝→红渐变, 仿 logo 双色)
    icon = (
        '<defs><linearGradient id="ag-g" x1="0" y1="1" x2="1" y2="0">'
        '<stop offset="0%" stop-color="#4285F4"/>'
        '<stop offset="100%" stop-color="#EA4335"/>'
        '</linearGradient></defs>'
        '<path d="M12 3 L21 12 H16 V20 H8 V12 H3 Z" fill="url(#ag-g)" '
        'stroke="url(#ag-g)" stroke-width="1" stroke-linejoin="round"/>'
        '<circle cx="12" cy="7" r="1.5" fill="#FBBC05" opacity="0.9"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_ANTIGRAVITY_CMD") or "antigravity"
        return [cmd, "--prompt", task.prompt]
