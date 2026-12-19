"""CodeX 适配器。

调用方式: `codex exec "<prompt>"` (OpenAI 官方 CodeX CLI 的 exec 子命令)。
输出: 文本流 (stdout)。

上游口径 (Codex CLI v0.177.4, 2026-12-12): `codex exec --cloud` 可从脚本
跑 Cloud 任务并 resume 线程, 默认共享 MCP 连接; 0.172.0 起斜杠命令参数
支持 Tab 补全。适配器保持稳定的本地 `exec` 非交互面, 不自动带 --cloud
(云端执行属显式行为变更, 交由调用方决定)。
"""
from __future__ import annotations

from ..base import AgentAdapter, TaskRequest


class CodeXAdapter(AgentAdapter):
    id = "codex"
    display_name = "Codex"
    description = "OpenAI 官方 CodeX CLI; 代码生成与执行"
    command = ("codex",)
    verify = "codex"  # --version 输出如 "codex-cli 0.44.0" 含此标识
    # 打分权重: auto (代码) 模式最契合
    weights = {"chat": 2, "sync": 3, "auto": 5, "yolo": 2}
    # 图标: Codex 六边形 (OpenAI 青绿)
    icon = (
        '<polygon points="12,2 20,7 20,17 12,22 4,17 4,7" fill="none" '
        'stroke="#10A37F" stroke-width="2"/>'
        '<polygon points="12,7 16,9.5 16,14.5 12,17 8,14.5 8,9.5" '
        'fill="#10A37F" opacity="0.25"/>'
        '<text x="12" y="15.5" text-anchor="middle" font-size="7" '
        'font-weight="bold" fill="#10A37F" font-family="monospace">O</text>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        return ["codex", "exec", task.prompt]
