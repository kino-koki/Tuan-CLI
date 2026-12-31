"""活动图标的*终端*实现 —— 与 ``svg/`` 同源的独立动态图标。

为什么不是把 SVG 直接画到终端
------------------------------
终端是字符网格 + ANSI 转义序列, **不渲染 SVG**。要在终端里"正常显示"并保持
动态, 只能二选一:

1. 图形协议 (Sixel / iTerm2 inline image / Kitty image protocol) —— 需要终端
   支持、按协议栅格化 SVG、处理单元格对齐与回滚, 与 prompt_toolkit 的双缓冲
   diff / 自管 DECSET-DECRST 严重冲突, 且绝大多数 SSH / tmux 场景不可用;
2. 把每个 SVG 的**动画相位**映射成等宽字符帧序列, 由既有 ``_animate`` 心跳
   驱动 —— 与现有渲染管线完全同构, 任何终端 (含 Windows conpty / tmux / 无
   字体环境) 都能正常显示。

本模块取 (2), 并把 SVG 保留为**设计源与文档/网页资产**: ``svg/`` 下四类各一个
自包含 SMIL 动态 SVG (Feather/MIT 线条几何 + TUAN 自配动画), 终端帧是
它们的相位等价物 (thinking 参考 DeepSeek 官方 8 格点阵环规格; 见每个 SVG
的 ``<desc>`` 与 ``ATTRIBUTION.md``)。
四种类别彼此独立: 不同图案、不同标签、不同语义色、不同 SVG。

**极简微呼吸**: TUI 里字形与布局恒定, 不旋转、不流动、不加活动条, 只有
颜色亮度在 ±3% 内极缓起伏 (4 级三角波, 2.88s 一轮) —— 几乎没变化,
但实际有变化。``ICON_SPECS[kind].frames`` 仍保留完整 8 帧供 SVG/GIF 设计源
与诊断使用, ``icon_fragment`` 恒取首帧。

宽度安全: 帧全部取自 U+2800 Braille 块 (East Asian Width = N, 恒占 1 列),
不用 emoji / 几何图形 (ambiguous 宽度在中文 locale 会占 2 列导致布局错位)。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

__all__ = [
    "ICON_KINDS", "ICON_SPECS", "FRAME_COUNT", "IconSpec",
    "glyph", "icon_frame", "icon_fragment", "detect_activity",
    "svg_path", "describe_icons", "SEARCH_KEYWORDS",
    "breath_step", "BREATH_STEPS", "BREATH_FRAMES_PER_STEP",
]

ICON_KINDS: Tuple[str, ...] = ("output", "thinking", "tool", "search")
FRAME_COUNT = 8  # 设计源/GIF 仍用 8 相位; TUI 上屏只用首帧

# 微呼吸: 心跳 90ms, 每 8 个心跳换一级 → 720ms/级, 4 级 = 2.88s 一轮。
# reduced 档心跳已放大 4 倍到 360ms, 故每 2 个心跳换一级, 轮次不变。
BREATH_FRAMES_PER_STEP = 8
try:
    from ..common import BREATH_STEPS  # TUI 主题内的亮度级数 (单一来源)
except Exception:  # noqa: BLE001 - common 不可导入时用同一默认值
    BREATH_STEPS = 4  # 与 _MOON_FRAMES 长度一致, 直接复用心跳帧索引

#: 工具名命中这些关键词 → 归类为"联网搜索"而非普通"调用工具"
SEARCH_KEYWORDS: Tuple[str, ...] = (
    "search", "web", "fetch", "url", "browse", "http", "net", "google",
    "bing", "crawl", "scrape", "联网", "搜索", "网页", "抓取",
)


@dataclass(frozen=True)
class IconSpec:
    kind: str
    label: str
    style: str
    svg: str
    frames: Tuple[str, ...]     # 8 帧 Braille, 与 svg 的动画相位对应
    keywords: Tuple[str, ...] = ()


ICON_SPECS: Dict[str, IconSpec] = {
    "output": IconSpec(
        "output", "输出", "class:iconoutput", "output.svg",
        ("⠒", "⠤", "⠖", "⠲", "⠓", "⠦", "⠴", "⠢")),
    # thinking 帧 = DeepSeek 官方 8 格点阵环的 Braille 等价物:
    # Braille 天然 8 点位 (顺时针 dot1,4,5,6,8,7,3,2), 每帧亮连续 3 点
    # (主点 + 2 点渐隐尾迹), 8 帧绕行一圈 —— 与 SVG 的 8 格 x 125ms /
    # 1s 周期 / 1-.6-.35-.15 四档亮度同一语义; 终端无 opacity 故用点数表达。
    "thinking": IconSpec(
        "thinking", "思考", "class:iconthinking", "thinking.svg",
        ("⠇", "⠋", "⠙", "⠸", "⢰", "⣠", "⣄", "⡆")),
    "tool": IconSpec(
        "tool", "工具", "class:icontool", "tool.svg",
        ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧")),
    "search": IconSpec(
        "search", "联网", "class:iconsearch", "search.svg",
        ("⠇", "⠏", "⠋", "⠙", "⠹", "⠸", "⠼", "⠴"), SEARCH_KEYWORDS),
}

# 档位: dynamic=按心跳帧动 / static=首帧静态 / off=完全不显示
ICON_MODES: Tuple[str, ...] = ("dynamic", "static", "off")


def glyph(kind: str, frame: int = 0) -> str:
    """取某类别某一帧的单字符图标; 未知类别回退 output 首帧 (fail-safe)。"""
    spec = ICON_SPECS.get(kind)
    if spec is None:  # 未知类别: 严格回退 output 首帧, 不沿未知帧相位乱跳
        return ICON_SPECS["output"].frames[0]
    return spec.frames[int(frame) % len(spec.frames)]


def icon_frame(frame: int, profile: str = "full",
               mode: str = "dynamic") -> int:
    """把心跳帧与动画档位折算成图标帧索引 (纯函数, 便于断言)。

    - ``off`` / ``mode=off`` → 不显示 (由 icon_fragment 返回空);
    - ``mode=static`` / ``profile=off`` → 恒定首帧;
    - 其余按心跳帧原样推进。``reduced`` 档不再二次降频: ``_animate`` 已把
      心跳间隔放大 4 倍 (90ms→360ms), 每帧仍推进一次, 再 //4 会变成 16 倍
      慢、看起来像卡死; 图标与月亮共享同一帧源即自动获得同档降频。
    """
    if mode == "static" or profile == "off":
        return 0
    return int(frame)


def icon_fragment(kind: str, frame: int = 0, *, with_label: bool = False,
                  profile: str = "full", mode: str = "dynamic") -> List[Tuple[str, str]]:
    """返回可直接送进 prompt_toolkit ``FormattedTextControl`` 的 fragment 对。

    未知类别 → output; ``mode=off`` → 空列表 (绝不抛给渲染帧)。
    """
    if mode == "off":
        return []
    spec = ICON_SPECS.get(kind) or ICON_SPECS["output"]
    # 字形恒定 (首帧), 唯一变化是 style 的亮度级别 —— 极简微呼吸
    ch = glyph(kind, 0)
    step = breath_step(frame, profile, mode)
    out: List[Tuple[str, str]] = [(f"{spec.style}{step}", ch + " ")]
    if with_label:
        out.append(("class:textdim", spec.label + " "))
    return out


def breath_step(frame: int, profile: str = "full",
                mode: str = "dynamic") -> int:
    """把心跳帧折算成微呼吸亮度级 (纯函数, 便于断言)。

    - ``static`` / ``off`` / ``profile=off`` → 恒 0 (完全静止);
    - ``reduced`` 心跳已降频 4 倍, 每 2 帧换一级, 保持 2.88s 轮次;
    - 其余每 8 帧换一级, 4 级三角波走完约 2.88s。

    返回的是**亮度级**, 不是字形帧: TUI 上屏永远同一个字符。
    """
    if mode == "static" or mode == "off" or profile == "off":
        return 0
    per = 2 if profile == "reduced" else BREATH_FRAMES_PER_STEP
    return (int(frame) // per) % BREATH_STEPS


def detect_activity(*, streaming: bool = False, thinking: bool = False,
                    running: Iterable[str] = ()) -> Optional[str]:
    """从当前回合状态判定活动类别 (纯函数, 不依赖 TUI 实例)。

    优先级: 在途工具 (联网关键词→search, 否则 tool) > 思考分片 > 流式输出
    > 无活动。工具优先是因为 ``begin_tool`` 会同时置 ``_busy=True``, 而思考
    文本可能仍在缓冲里 —— 屏幕上应该显示"正在跑哪个工具"而非"还在想"。
    """
    tools = [str(x) for x in running if x]
    if tools:
        name = tools[-1].lower()
        spec = ICON_SPECS["search"]
        if any(k in name for k in spec.keywords):
            return "search"
        return "tool"
    if thinking:
        return "thinking"
    if streaming:
        return "output"
    return None


def svg_path(kind: str) -> str:
    """该类别对应的动态 SVG 资产绝对路径; 未知类别回退 output。"""
    spec = ICON_SPECS.get(kind) or ICON_SPECS["output"]
    return str(Path(__file__).parent / "svg" / spec.svg)


def describe_icons(mode: str = "dynamic") -> List[str]:
    """终端里可查询/可显示的四类图标清单 (供 ``/icons`` 与诊断)。

    每行带一个真实可在终端显示的字符 (静态首帧), 证明不是"豆腐块"。
    """
    out: List[str] = []
    for kind in ICON_KINDS:
        spec = ICON_SPECS[kind]
        shown = "隐藏" if mode == "off" else glyph(kind, 0)
        phase = "微动" if mode == "dynamic" else "静态"
        out.append(f"{shown}  {kind:9s} {spec.label:4s} {phase}  svg/{spec.svg}")
    return out
