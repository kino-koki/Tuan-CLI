"""DeepSeek Harness 适配器。

调用方式: `dsh --prompt "<prompt>"` (DeepSeek Harness 是当前的编码代理运行环境)。
输出: 文本流 (stdout); 有 subagent / workflow 能力, 适合复杂编排。

边界说明 (诚实记录): 本适配器是**委派桥** (把任务交给本机 `dsh` CLI 执行), 不是
原生工具融入。原因: 截至本版本, `dsh` 不在 PATH (本机为编译打包的 Electron 应用),
**无可验证的开源 CLI 命令面**。对齐其能力只能反编译或推测命令面 —— 前者项目不做,
后者会编造。因此这里只保留最小委派桥, 不像 CodeX-CLI (真开源, 见
``tools/codex_native.py``) 那样融入为原生工具。若 dsh 未来发布可验证的开源 CLI,
可据其 ``--help`` 补齐原生工具面。
"""
from __future__ import annotations

from ..base import AgentAdapter, TaskRequest


class DeepSeekHarnessAdapter(AgentAdapter):
    id = "deepseek-harness"
    display_name = "DeepSeek Harness"
    description = "DeepSeek Harness; 复杂编排与 subagent 调度"
    command = ("dsh", "deepseek-harness")
    verify = "deepseek"  # dsh/deepseek-harness 的版本输出含 deepseek 标识
    # 打分权重: yolo (yolo) 模式最契合, 因 DSH 有完整 workflow/subagent
    weights = {"chat": 3, "sync": 3, "auto": 4, "yolo": 5}
    # 图标: DeepSeek 鲸鱼简笔 (品牌蓝 #4D6BFE)
    icon = (
        '<ellipse cx="12" cy="13" rx="9" ry="6" fill="#4D6BFE"/>'
        '<path d="M3 13 C3 9 7 5 12 5 C17 5 21 9 21 13" fill="#4D6BFE"/>'
        '<path d="M18 8 L22 5 L21 10 Z" fill="#4D6BFE"/>'
        '<circle cx="8" cy="13" r="1.5" fill="white"/>'
        '<circle cx="16" cy="13" r="1.5" fill="white"/>'
        '<circle cx="8" cy="13" r="0.6" fill="#1A1A2E"/>'
        '<circle cx="16" cy="13" r="0.6" fill="#1A1A2E"/>'
    )

    async def build_command(self, task: TaskRequest) -> list:
        # --prompt: 非交互模式, 一次性执行; --no-tui 禁用 TUI
        return ["dsh", "--prompt", task.prompt]
