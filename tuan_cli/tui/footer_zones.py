"""底栏模块化分区注册表 —— Claude Code statusLine 分区原则的 Tuan 落地。

CC 官方明确「状态列会在内建页脚徽章上方的自己的列中呈现, 不会取代它们」
[8], 且扩展点分工稳定 (CLAUDE.md / Skills / MCP / Hooks / 子代理各司其职)
[2]。Tuan 的 ``_render_footer`` 历史是一条不断 append 的线性链, 内建徽章、
用户脚本输出、Tuan 自有安全徽章、右缘 context 提示混在一起, 没有可查询的
分区契约 —— 后续每次加一段都得读懂整个函数。

本模块把这条链拆成**命名分区** (纯数据, 无 prompt_toolkit 依赖):

===========  ==========================  ============  ==================
zone         内容                        source        可覆盖?
===========  ==========================  ============  ==================
builtin      模式/模型/目录/分支徽章      tuan          否 (reserved)
safety       沙箱滤网 / 账本影响半径      tuan          否 (reserved)
extension    /statusline 用户脚本输出    claude-code   是 (独立槽)
right        context/cost 右缘提示       tuan          否 (reserved)
===========  ==========================  ============  ==================

关键约束: ``extension`` 槽**永不取代**内建徽章与 Tuan 自有安全徽章 —— 用户
脚本异常/超时只会让该槽为空, 不会把沙箱裁决与账本影响半径挤掉。渲染侧通过
``extension_prefix()`` 在槽内容前标注来源, 让「复用自 Claude」与「Tuan 自有」
在 UI 上显式分区, 而不是悄悄混排。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

__all__ = ["FooterZone", "ZONES", "zone", "describe_zones",
           "extension_prefix", "safety_badge"]

SOURCE_CLAUDE = "claude-code"
SOURCE_TUAN = "tuan"


@dataclass(frozen=True)
class FooterZone:
    key: str
    title: str
    source: str
    order: int
    reserved: bool          # True = 内建, 用户脚本不得覆盖
    badge: str = ""         # 常驻徽章文本 (可为空)


ZONES: Tuple[FooterZone, ...] = (
    FooterZone("builtin", "内建徽章 (模式/模型/目录/分支)", SOURCE_TUAN, 0, True),
    FooterZone("safety", "Tuan 自有常驻徽章 (沙箱滤网/账本)", SOURCE_TUAN, 1, True,
               "[sandbox·ledger]"),
    FooterZone("extension", "/statusline 扩展槽 (CC statusLine 语义)",
               SOURCE_CLAUDE, 2, False, "[CC]"),
    FooterZone("right", "右缘 context / cost 提示", SOURCE_TUAN, 3, True),
)

_BY_KEY: Dict[str, FooterZone] = {z.key: z for z in ZONES}


def zone(key: str) -> FooterZone:
    """按 key 取分区; 未知 key 返回 builtin (fail-safe, 不抛给渲染帧)。"""
    return _BY_KEY.get(key, ZONES[0])


def describe_zones() -> List[str]:
    """可查询的分区清单 (供 /status、诊断与测试断言)。"""
    return [f"{z.order}. {z.key:10s} {z.source:12s} "
            f"{'reserved' if z.reserved else 'slot':8s} {z.title}"
            for z in ZONES]


def extension_prefix() -> str:
    """扩展槽的来源标记: 明确「复用自 Claude」, 不与 Tuan 自有徽章混排。"""
    return zone("extension").badge


def safety_badge() -> str:
    """Tuan 自有常驻徽章 (沙箱裁决 + 账本影响半径), 用户脚本无法覆盖。"""
    return zone("safety").badge
