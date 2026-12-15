"""人设名静态清单 —— 包外零依赖, 供 CLI 帮助文本在冷启动时读取。

``cli/parser_commands.py`` 与 ``cli/subcommands/trust_policy.py`` 为了在
``personality set`` 的 help 里列出可选人设名, 原本用
``__import__("tuan_cli.core.personality")`` 动态导入整个 core 人设系统
(连带 ``tuan_cli.core`` 包初始化, 实测 ~54ms 冷启动)。人设名本身是 10 个
常量字符串, 没必要为此拉起一个 300+ 行模块。

单一真源仍是 ``core/personality.py`` 的 ``PERSONALITIES``: 该模块把静态清单
与派生的名字逐项比对, 不一致就显式报错 (不静默漂移);
``tests/test_cold_start_registry.py`` 也固化了这条一致性。
"""
from __future__ import annotations

PERSONALITY_NAMES: tuple[str, ...] = (
    "专业", "元气", "傲娇", "温柔", "幽默",
    "毒舌", "学霸", "极客", "禅师", "邻家",
)

__all__ = ["PERSONALITY_NAMES"]
