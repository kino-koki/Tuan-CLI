"""豆包 (Doubao) 适配器。

调用方式: `doubao -p "<prompt>"` (字节跳动豆包 CLI; doubao-cli 式多模态识图)。
输出: 文本流 (stdout)。命令名兼容 `doubao` / `doubao-cli`;
如不同, 可通过环境变量 TUAN_DOUBAO_CMD 覆盖。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class DoubaoAdapter(AgentAdapter):
    id = "doubao"
    display_name = "Doubao"
    description = "字节豆包 CLI; 多模态识图与中文对话"
    command = ("doubao", "doubao-cli")
    verify = "doubao"
    # 打分权重: auto (中文创意/识图) 与 chat 兼顾
    weights = {"chat": 4, "sync": 3, "auto": 3, "yolo": 3}
    # 图标: 豆包豆豆 (字节蓝紫渐变气泡)
    icon = (
        '<defs><linearGradient id="db-g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#4E6EF2"/>'
        '<stop offset="100%" stop-color="#9B59F6"/>'
        '</linearGradient></defs>'
        '<path d="M12 3 C17 3 20 6.5 20 10.5 C20 14.5 17 17.5 12 17.5 '
        'C10.5 17.5 9.2 17.2 8 16.7 L4 19 L5.2 15.2 C4 13.8 4 12.2 4 10.5 '
        'C4 6.5 7 3 12 3 Z" fill="url(#db-g)"/>'
        '<circle cx="9" cy="10" r="1.4" fill="white" opacity="0.9"/>'
        '<circle cx="15" cy="10" r="1.4" fill="white" opacity="0.9"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_DOUBAO_CMD") or "doubao"
        return [cmd, "-p", task.prompt]
