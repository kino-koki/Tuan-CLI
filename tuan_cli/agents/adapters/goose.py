"""Goose 适配器 (Block goose, 开源 github.com/block/goose)。

调用方式: `goose run -t "<prompt>"` (非交互 run 子命令, -t/--text 传指令)。
输出: 文本流 (stdout)。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class GooseAdapter(AgentAdapter):
    id = "goose"
    display_name = "Goose"
    description = "Block Goose; 开源可扩展编码 agent"
    command = ("goose",)
    verify = "goose"
    # 打分权重: auto (代码) 最契合, yolo (自主) 次之 (goose 偏自主执行)
    weights = {"chat": 3, "sync": 3, "auto": 5, "yolo": 4}
    # 图标: Goose 鹅颈简笔 (Block 紫)
    icon = (
        '<path d="M6 20 C6 13 9 9 14 8 C17 7.5 19 6 19 4" fill="none" '
        'stroke="#7C5CFF" stroke-width="2" stroke-linecap="round"/>'
        '<circle cx="19" cy="4" r="2" fill="#7C5CFF"/>'
        '<path d="M6 20 L4 20" stroke="#7C5CFF" stroke-width="2" '
        'stroke-linecap="round"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_GOOSE_CMD") or "goose"
        return [cmd, "run", "-t", task.prompt]