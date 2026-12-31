"""TUI 活动动画预设 (可见、连贯、跨平台)。

用户纠偏: 之前的「微呼吸 / 单点微动」几乎看不出来; 要的是 DSH 那种
**明显在动**的动画, 同时参照 Claude Code 与其他优秀开源 Agent TUI。

借鉴来源 (均为公开产物/文档可核对的规格):
  - DSH `@deepseek-ai/dsh-client-ui-primitives` `StateDot(state=ongoing)`:
    10x10 点阵 8 个 2x2 方块围成一圈, delay=(i-8)*125ms, 1s 一圈,
    静止 .15, 关键帧 1/.6/.35/.15; 后续版本改为 1.5s 旋转圆弧
    (25% 完整圆环 + 灰色圆弧, 12→24→12 dash, 首尾偏移均为 0)。
  - Claude Code `SpinnerGlyph`: 6 字符 `· ✢ ✳ ✶ ✻ ✽` 正反镜像,
    120ms/帧, 1.44s 一次呼吸; 50ms 主时钟; shimmer 只涂 3 字亮带;
    3s stalled 阈值; reducedMotion 切断时钟。
  - Codex CLI: cosine 波 shimmer 扫过状态文字 (TrueColor 向背景混合),
    基本终端降级 `•`/`◦`; 不用 frame-based spinner。
  - OpenCode: `mini.work_spinner` 的 block 系 (block-soft-sweep 等),
    `▁▂▃▄▅▆▇█` pulsing bar 是同类语言。
  - Hermes Agent: Braille `⠋⠙⠹…` 忙碌动画, **思考与工具用不同帧集**,
    状态栏 `⏱ Ns` 已用时间; ASCII `| / - \\` 降级。

终端受字符网格限制, 不照搬像素/圆弧绘制, 而是取**同一运动语言**的
等宽字符帧序列; 每类活动仍给独立帧集, 一眼能分辨在做什么。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

__all__ = [
    "MotionPreset", "PRESETS", "PRESET_NAMES", "DEFAULT_PRESET",
    "get_preset", "frames_for", "step_at", "shimmer_band", "ascii_frames_for",
    "format_elapsed", "DSH_LEVELS", "CC_FRAMES", "HERMES_FRAMES",
]

ICON_KINDS: Tuple[str, ...] = ("output", "thinking", "tool", "search")

#: DSH 点阵关键帧 (1/.6/.35/.15, 每档 12.5% = 125ms)
DSH_LEVELS: Tuple[float, ...] = (1.0, .6, .35, .15, .15, .15, .15, .15)

#: Claude Code SpinnerGlyph (darwin) 及其正反镜像呼吸序列
CC_FRAMES: Tuple[str, ...] = (
    "·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢",
)

#: Hermes 忙碌加载动画; 思考与工具用不同帧集 (见官方文档「命令行符号术语表」)
HERMES_FRAMES: Tuple[str, ...] = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
HERMES_THINKING: Tuple[str, ...] = ("⠁", "⠂", "⠄", "⡀", "⢀", "⠠", "⠐", "⠈")


def _braille_arc(head: int = 0, tail: int = 3) -> Tuple[str, ...]:
    """DSH 8 格追逐在 Braille 8 点位上的等价: 顺时针 3 点弧带渐隐尾巴。

    终端无 opacity, 用连续 3 点表达尾迹; 8 个相位 = 8 格一圈。
    ``head`` 是各类别的起始相位偏移 (让四类同屏不同步、一眼可分辨)。
    """
    order = (0, 1, 2, 4, 5, 6, 3, 7)  # dot1,2,3,5,6,7,4,8 顺时针
    out = []
    for h in range(8):
        bits = 0
        for k in range(tail):
            bits |= 1 << order[(h + head - k) % 8]
        out.append(chr(0x2800 + bits))
    return tuple(out)


#: DSH 新版旋转圆弧 (12→24→12 dash) 在终端的等价: 象限圆 8 帧
DSH_ARC_FRAMES: Tuple[str, ...] = ("◜", "◝", "◟", "◞", "◜", "◝", "◟", "◞")

#: OpenCode block 系 pulsing bar
OPENCODE_BLOCK: Tuple[str, ...] = (
    "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█", "▇", "▆", "▅", "▄", "▃", "▂",
)

#: Codex 基本终端降级 (无 truecolor shimmer 时)
CODEX_FALLBACK: Tuple[str, ...] = ("•", "◦")

#: Claude Code 原文字符在中文/日文/韩文 locale 下是 ambiguous 宽度,
#: 会占 2 列撑歪底栏; 提供等宽 N 的 Braille 等价呼吸序列。
CC_NARROW: Tuple[str, ...] = (
    ".", "⠂", "⠆", "⠖", "⠷", "⡿", "⠷", "⠖", "⠆", "⠂",
)

ASCII_FALLBACK: Dict[str, Tuple[str, ...]] = {
    "dsh": ("|", "/", "-", "\\", "|", "/", "-", "\\"),
    "claude": (".", "o", "O", "*", "o", ".", "o", "*", "O", "o"),
    "codex": ("o", "."),
    "hermes": ("|", "/", "-", "\\", "|", "/", "-", "\\", "|", "/"),
    "opencode": ("_", ".", "-", "'", "-", ".", "_", "'", "-", "."),
    "minimal": ("'", ","),
}


@dataclass(frozen=True)
class MotionPreset:
    name: str
    source: str
    interval_ms: int          # 每帧毫秒 (以 90ms 心跳折算成 step)
    frames: Tuple[str, ...]   # 默认帧序列
    per_kind: Dict[str, Tuple[str, ...]] = None  # 每类活动独立帧集
    shimmer: bool = False     # 是否对状态文字做亮带扫描
    elapsed: bool = False     # 是否显示已用时间 (Hermes / Claude Code)
    narrow_frames: Optional[Tuple[str, ...]] = None  # ambiguous 宽度 locale 用


_PRESET_TABLE: Tuple[MotionPreset, ...] = (
    MotionPreset(
        name="dsh",
        source="DSH StateDot(state=ongoing) 8-cell chase / 1s, 125ms per cell",
        interval_ms=120,
        frames=_braille_arc(0),
        per_kind={
            "output": _braille_arc(0),
            "thinking": _braille_arc(2),
            "tool": _braille_arc(4),
            "search": _braille_arc(6),
        },
    ),
    MotionPreset(
        name="claude",
        source="Claude Code SpinnerGlyph 6-char reverse-mirror, 120ms/frame",
        interval_ms=120,
        frames=CC_FRAMES,
        narrow_frames=CC_NARROW,
        shimmer=True,
        elapsed=True,
    ),
    MotionPreset(
        name="codex",
        source="Codex CLI cosine-wave shimmer over status text, TrueColor",
        interval_ms=100,
        frames=CODEX_FALLBACK,
        shimmer=True,
    ),
    MotionPreset(
        name="hermes",
        source="Hermes Agent braille busy indicator; distinct thinking/tool sets",
        interval_ms=100,
        frames=HERMES_FRAMES,
        per_kind={
            "output": HERMES_FRAMES,
            "thinking": HERMES_THINKING,
            "tool": tuple(reversed(HERMES_FRAMES)),
            "search": HERMES_FRAMES[4:] + HERMES_FRAMES[:4],
        },
        elapsed=True,
    ),
    MotionPreset(
        name="opencode",
        source="OpenCode mini.work_spinner block family / pulsing bar",
        interval_ms=100,
        frames=OPENCODE_BLOCK,
        per_kind={
            "output": OPENCODE_BLOCK,
            "thinking": OPENCODE_BLOCK[3:] + OPENCODE_BLOCK[:3],
            "tool": tuple(reversed(OPENCODE_BLOCK)),
            "search": OPENCODE_BLOCK[7:] + OPENCODE_BLOCK[:7],
        },
    ),
    MotionPreset(
        name="minimal",
        source="TUAN 极简单点微动 (保留给偏好静止的用户)",
        interval_ms=1440,
        frames=("⠁", "⠂"),
        per_kind={
            "output": ("⠁", "⠂"),
            "thinking": ("⠈", "⠐"),
            "tool": ("⠄", "⠠"),
            "search": ("⡀", "⢀"),
        },
    ),
)

PRESETS: Dict[str, MotionPreset] = {p.name: p for p in _PRESET_TABLE}
PRESET_NAMES: Tuple[str, ...] = tuple(p.name for p in _PRESET_TABLE)
DEFAULT_PRESET = "dsh"


def get_preset(name: Optional[str]) -> MotionPreset:
    """未知/空值一律回退默认 (fail-safe, 不抛给渲染帧)。"""
    return PRESETS.get((name or "").strip().lower()) or PRESETS[DEFAULT_PRESET]


def frames_for(kind: str, name: Optional[str] = None,
               *, narrow: bool = False) -> Tuple[str, ...]:
    """取某活动类别在预设下的帧序列 (窄宽度 locale 用等价集)。"""
    p = get_preset(name)
    if narrow and p.narrow_frames:
        return p.narrow_frames
    return (p.per_kind or {}).get(kind) or p.frames


def ascii_frames_for(kind: str, name: Optional[str] = None) -> Tuple[str, ...]:
    """ASCII 降级帧 (老 conhost / 字体缺字时), 与预设同相位。"""
    p = get_preset(name)
    seq = ASCII_FALLBACK.get(p.name) or ASCII_FALLBACK["dsh"]
    if p.per_kind and p.name in ("dsh", "hermes", "opencode", "minimal"):
        off = ICON_KINDS.index(kind) * 2
        return tuple(seq[(i + off) % len(seq)] for i in range(len(seq)))
    return seq


def step_at(frame: int, name: Optional[str] = None,
            heartbeat_ms: int = 90, profile: str = "full") -> int:
    """心跳帧 → 动画帧序号 (纯函数, 便于断言)。

    预设 ``interval_ms`` 按 90ms 心跳折算; ``reduced`` 档心跳已是 360ms,
    用 ``heartbeat_ms=360`` 传入即可保持同样的真实时间节奏。
    ``profile=off`` / 未知预设均给出确定值, 不抛异常。
    """
    p = get_preset(name)
    if profile == "off":
        return 0
    # 用累积真实毫秒推进, 而不是整除心跳: 120ms/格的预设在 90ms 心跳下
    # 得到 0,0,1,2,3,3,... 的节奏, 8 格 ≈ 960ms (贴合 DSH 官方 1s 一圈),
    # 不会被量化成 90ms 或 180ms。
    return int(frame) * max(1, heartbeat_ms) // max(1, p.interval_ms)


def shimmer_band(frame: int, width: int, name: Optional[str] = None,
                 *, band: int = 1) -> Optional[Tuple[int, int]]:
    """Claude Code 式 3 字亮带 / Codex 式 cosine 扫动的亮带窗口。

    返回 ``(start, end)`` (闭区间); 无 shimmer 的预设返回 None。
    Claude Code 50ms 一步、亮带 ±1; Codex 200ms 一步、波峰 ±1。
    """
    p = get_preset(name)
    if not p.shimmer or width <= 0:
        return None
    step_ms = 50 if p.name == "claude" else 200
    # frame 是 90ms 心跳; 用整数运算避免跨平台浮点漂移
    pos = (int(frame) * 90 // step_ms) % (width + 2 * band + 4)
    return (pos - band, pos + band)


def format_elapsed(seconds: float) -> str:
    """Hermes 式 `⏱ Ns` / `⏱ Nm Ns` 已用时间 (整数秒, 不闪烁)。"""
    n = max(0, int(seconds))
    if n < 60:
        return f"⏱ {n}s"
    return f"⏱ {n // 60}m {n % 60}s"
