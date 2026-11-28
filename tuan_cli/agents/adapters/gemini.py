"""Gemini CLI 适配器。

调用方式: `gemini -p "<prompt>"` (Google Gemini CLI 非交互 prompt 模式)。
输出: 文本流 (stdout)。部分版本用 `--prompt`; 这里统一用 `-p` (与 claude 一致)。
如用户机器命令名不同, 可通过环境变量 TUAN_GEMINI_CMD 覆盖。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class GeminiAdapter(AgentAdapter):
    id = "gemini"
    display_name = "Gemini CLI"
    description = "Google Gemini CLI; 多模态代码与推理"
    command = ("gemini",)
    verify = "gemini"
    # 打分权重: yolo (yolo) 创意/多模态最契合, chat/通用次之
    weights = {"chat": 4, "sync": 3, "auto": 2, "yolo": 5}
    # 图标: Gemini 四角星 (Google 渐变蓝紫)
    icon = (
        '<defs><linearGradient id="gm-g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#4285F4"/>'
        '<stop offset="100%" stop-color="#A855F7"/>'
        '</linearGradient></defs>'
        '<path d="M12 2 C12.8 8.2 15.8 11.2 22 12 C15.8 12.8 12.8 15.8 '
        '12 22 C11.2 15.8 8.2 12.8 2 12 C8.2 11.2 11.2 8.2 12 2 Z" '
        'fill="url(#gm-g)"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        cmd = os.environ.get("TUAN_GEMINI_CMD") or "gemini"
        return [cmd, "-p", task.prompt]
