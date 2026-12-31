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

**可见动画预设**: TUI 里布局恒定, 但字形按 ``icons/motion.py`` 的预设
帧序列**明显地动** —— 默认 ``dsh`` (DSH StateDot 8 格追逐的 Braille 等价,
约 1s 一圈), 另可切 ``claude`` (6 字符正反镜像呼吸 + 文字亮带)、
``codex`` (cosine shimmer)、``hermes`` (思考/工具不同 Braille 集 + 已用时间)、
``opencode`` (block pulsing bar)、``minimal`` (此前的单点微动)。
颜色亮度仍在 ±3% 内起伏 (4 级三角波), 不抢眼但看得出在动。
``ICON_SPECS[kind].frames`` 保留完整 8 帧供设计源/GIF 相位复现与诊断。

宽度安全: 默认帧取自 U+2800 Braille 块 (East Asian Width = N, 恒占 1 列);
``claude`` 预设原文字符是 ambiguous 宽度, 中文/日文/韩文 locale 自动走
``CC_NARROW`` 等价 Braille 集, 不会撑歪底栏。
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
    "micro_step", "micro_glyph", "MICRO_FRAMES", "MICRO_STEPS",
    "MICRO_FRAMES_PER_STEP",
    "motion_preset", "motion_glyph", "motion_step", "motion_frames",
    "MOTION_PRESET_NAMES", "DEFAULT_MOTION_PRESET",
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

# ---- 轻微会动: 单点在相邻两格间极缓来回 (不是 spinner / 点阵环) ----
# 每类一个独立点位, 两个字符只差 1 个 Braille 点位 (popcount 相同 = 点在移动,
# 不是忽明忽暗); 四类基线互不相同, 顺带解决极简收敛后 thinking 与 search
# 上屏同为 ⠇ 无法区分的问题。幅度只有一个点位, 远小于此前 8 帧 spinner。
MICRO_STEPS = 2
MICRO_FRAMES_PER_STEP = 16   # 16 心跳 = 1.44s 挪一格; 2 级 = 2.88s 一个来回
MICRO_FRAMES: Dict[str, Tuple[str, ...]] = {
    "output":   ("⠁", "⠂"),   # dot1 → dot2  左列下移一格
    "thinking": ("⠈", "⠐"),   # dot4 → dot5  右列下移一格
    "tool":     ("⠄", "⠠"),   # dot3 → dot6  第 3 行横移一格
    "search":   ("⡀", "⢀"),   # dot7 → dot8  底行横移一格
}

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

# ---- 可见动画预设 (单一来源: icons/motion.py) ----
from . import motion as _motion  # noqa: E402  (置于常量区下方便于集中查阅)

MOTION_PRESET_NAMES: Tuple[str, ...] = _motion.PRESET_NAMES
DEFAULT_MOTION_PRESET: str = _motion.DEFAULT_PRESET


def motion_preset(name: Optional[str] = None) -> str:
    """当前动画预设名 (未指定时读 ui.motion_preset / 环境变量)。"""
    if name:
        return _motion.get_preset(name).name
    try:
        from ..ui import prefs as _p
        return _motion.get_preset(_p.motion_preset()).name
    except Exception:  # noqa: BLE001 - 偏好不可用时用默认档
        return DEFAULT_MOTION_PRESET


def motion_frames(kind: str, name: Optional[str] = None,
                  *, narrow: bool = False) -> Tuple[str, ...]:
    return _motion.frames_for(kind, name, narrow=narrow)


def motion_step(frame: int, name: Optional[str] = None,
                profile: str = "full", mode: str = "dynamic") -> int:
    """心跳帧 → 预设帧序号; static / off / profile=off 恒定首帧。"""
    if mode == "static" or mode == "off" or profile == "off":
        return 0
    return _motion.step_at(frame, name,
                           heartbeat_ms=360 if profile == "reduced" else 90,
                           profile=profile)


def motion_glyph(kind: str, frame: int = 0, *, name: Optional[str] = None,
                 narrow: bool = False, profile: str = "full",
                 mode: str = "dynamic") -> str:
    """取某类别在当前预设/心跳下的**可见**动画字符。"""
    seq = motion_frames(kind, name, narrow=narrow)
    return seq[motion_step(frame, name, profile, mode) % len(seq)]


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
                  profile: str = "full", mode: str = "dynamic",
                  preset: Optional[str] = None) -> List[Tuple[str, str]]:
    """返回可直接送进 prompt_toolkit ``FormattedTextControl`` 的 fragment 对。

    未知类别 → output; ``mode=off`` → 空列表 (绝不抛给渲染帧)。
    """
    if mode == "off":
        return []
    spec = ICON_SPECS.get(kind) or ICON_SPECS["output"]
    # 可见动画: 按预设帧序列推进; 亮度级微呼吸仍作为次级变化
    ch = motion_glyph(kind, frame, name=preset, profile=profile, mode=mode)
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

    返回的是**亮度级**, 不是字形帧 (字形由 motion_step 独立推进)。
    """
    if mode == "static" or mode == "off" or profile == "off":
        return 0
    per = 2 if profile == "reduced" else BREATH_FRAMES_PER_STEP
    return (int(frame) // per) % BREATH_STEPS


def micro_step(frame: int, profile: str = "full",
               mode: str = "dynamic") -> int:
    """把心跳帧折算成单点微动相位 (纯函数, 便于断言)。

    - ``static`` / ``off`` / ``profile=off`` → 恒 0 (完全静止);
    - ``reduced`` 心跳已降频 4 倍, 每 4 帧挪一格, 保持 2.88s 来回;
    - 其余每 16 帧 (1.44s) 挪一格, 2 级走完 2.88s 一个来回。

    比亮度步慢一倍: 每 8 心跳变亮度、每 16 心跳才动一次点, 一轮 32 心跳里
    最多 8 个不同画面, 且每次只变一样 —— 轻微, 绝不繁杂。
    """
    if mode == "static" or mode == "off" or profile == "off":
        return 0
    per = 4 if profile == "reduced" else MICRO_FRAMES_PER_STEP
    return (int(frame) // per) % MICRO_STEPS


def micro_glyph(kind: str, step: int = 0) -> str:
    """取某类别某一微动相位的单字符 (未知类别回退 output 相位 0)。"""
    seq = MICRO_FRAMES.get(kind) or MICRO_FRAMES["output"]
    return seq[int(step) % len(seq)]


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


def describe_icons(mode: str = "dynamic",
                   preset: Optional[str] = None) -> List[str]:
    """终端里可查询/可显示的四类图标清单 (供 ``/icons`` 与诊断)。

    每行带一个真实可在终端显示的字符 (当前预设首帧), 证明不是"豆腐块"。
    """
    name = motion_preset(preset)
    out: List[str] = []
    for kind in ICON_KINDS:
        spec = ICON_SPECS[kind]
        shown = "隐藏" if mode == "off" else motion_glyph(kind, 0, name=name)
        phase = _motion.get_preset(name).name if mode == "dynamic" else "静态"
        out.append(f"{shown}  {kind:9s} {spec.label:4s} {phase}  svg/{spec.svg}")
    return out
