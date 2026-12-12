"""Amp 适配器 (Sourcegraph Amp, ampcode.com)。

调用方式: `amp -x "<prompt>"` (非交互 execute 模式)。
输出: 文本流 (stdout)。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class AmpAdapter(AgentAdapter):
    id = "amp"
    display_name = "Amp"
    description = "Sourcegraph Amp; 代码检索增强 agent"
    command = ("amp",)
    verify = "amp"
    # 打分权重: auto (代码) 最契合 (Amp 强于代码检索/多文件编辑)
    weights = {"chat": 3, "sync": 4, "auto": 5, "yolo": 3}
    # 图标: Amp 闪电 (Sourcegraph 橙)
    icon = (
        '<path d="M13 2 L4 14 L11 14 L10 22 L20 9 L13 9 Z" fill="#FF6B35"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_AMP_CMD") or "amp"
        return [cmd, "-x", task.prompt]