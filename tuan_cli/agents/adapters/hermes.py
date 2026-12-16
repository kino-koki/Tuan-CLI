"""hermes 适配器。

调用方式: `hermes chat -q "<prompt>"` (Hermes Agent 的单次查询/非交互模式)。
输出: 文本流 (stdout)。

实测口径 (Hermes Agent v0.23.0 "The Hearth Release", 2026-11-05):
顶层 `-z PROMPT` 与 `hermes chat -q QUERY` 等价, 取后者——子命令形式语义
最明确 ("Single query (non-interactive mode)")。v0.23.0 起会话由单 gateway
拥有, `hermes mcp serve` 已改名为 `hermes mcp-serve` (CLI 调用面不变),
付费 MCP 工具有硬支出上限且 YOLO 同样生效; 本适配器仍走非交互单次查询,
不引入常驻 gateway。命令名可用 TUAN_HERMES_CMD 覆盖; 需要绕过工具审批时
可追加 --yolo (本适配器不加, 交由调用方策略)。
"""
from __future__ import annotations

import os

from ..base import AgentAdapter, TaskRequest


class HermesAdapter(AgentAdapter):
    id = "hermes"
    display_name = "Hermes"
    description = "本地通用代理; 任务执行与编排"
    command = ("hermes",)
    verify = "hermes"
    # 打分权重: auto (创意工坊) 模式最契合; 通用任务也可用
    weights = {"chat": 3, "sync": 2, "auto": 2, "yolo": 3}
    # 图标: Hermes 翼杖 (希腊蓝, 简化信使翼)
    icon = (
        '<path d="M12 2 L12 22" stroke="#2563EB" stroke-width="2" '
        'stroke-linecap="round"/>'
        '<path d="M12 4 L19 7 L12 7 Z" fill="#2563EB" opacity="0.7"/>'
        '<path d="M12 4 L5 7 L12 7 Z" fill="#2563EB" opacity="0.7"/>'
        '<circle cx="12" cy="3" r="2" fill="#2563EB"/>'
        '<path d="M8 10 L16 10 M9 14 L15 14" stroke="#2563EB" '
        'stroke-width="1.3" stroke-linecap="round" opacity="0.6"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        # 允许用户通过环境变量覆盖命令名 (如 hermes-agent / my-hermes)
        cmd = os.environ.get("TUAN_HERMES_CMD") or "hermes"
        return [cmd, "chat", "-q", task.prompt]
