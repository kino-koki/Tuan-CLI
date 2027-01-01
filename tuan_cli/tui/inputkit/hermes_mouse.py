"""Hermes Agent TUI 鼠标映射 —— 行为契约移植（替换 Tuan 自有键鼠映射）。

参考来源（全权参考，行为契约对齐，非源码逐字复制）:
  - NousResearch/hermes-agent ``ui-tui/src/lib/wheelAccel.ts``
    滚轮加速状态机: native / xterm.js 双路径、编码器 bounce 与 wheel-mode、
    frac 小数余量携带、速度旋钮。
  - NousResearch/hermes-agent ``ui-tui/src/app/useInputHandlers.ts``
    precision mode (修饰键 + sticky)、Shift+Up/Down 逐行、PageUp/PageDown 半屏、
    busy 时加速流式。
  - Hermes TUI 指南 ``/mouse [on|off|toggle|wheel|buttons|all]`` 与
    ``display.mouse_tracking`` 四态分级跟踪、启动优先级、Termux 默认。
  - Hermes Web dashboard ``fix(dashboard): pin TUI composer and restore wheel scroll``
    SGR 64/65 (button 64/65) 作为滚轮上报的标准编码。

许可说明: Hermes 侧为 Apache-2.0 (NOTICE 第 11 条); 本文件是 Python 行为契约
重写, 不含上游 TS/Rust 源码逐字复制。

替换掉的旧 Tuan 行为:
  - 固定 ``_MOUSE_WHEEL_LINES = 3`` 一格 3 行、无加速、无精度模式;
  - 二值 ``TUAN_NO_MOUSE`` 开关 (滚轮与拖拽选择互相抢);
  - ``Ctrl+↑/↓`` 作为事实上的主滚动路径;
  - 整屏 PageUp/PageDown (无 50% 连续性)。
保留的资产: ``_decode_mouse_data`` 的 X10 / SGR 1006 / Windows 三通道解码、
``_wheel_owner`` 卡片让位、``_on_click`` 点击映射 —— 这些是 Tuan 自己的正确部分。
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Any, Iterable, Optional

# --------------------------------------------------------------------------- #
# 常量 (逐值对齐 wheelAccel.ts / useInputHandlers.ts)
# --------------------------------------------------------------------------- #

# Native (Ghostty / iTerm2 / WezTerm / Windows Terminal ...)
WHEEL_ACCEL_WINDOW_MS = 40.0
WHEEL_ACCEL_STEP = 0.3
WHEEL_ACCEL_MAX = 6.0

# 机械编码器 bounce / wheel-mode
WHEEL_BOUNCE_GAP_MAX_MS = 200.0
WHEEL_MODE_STEP = 15.0
WHEEL_MODE_CAP = 15.0
WHEEL_MODE_RAMP = 3.0
WHEEL_MODE_IDLE_DISENGAGE_MS = 1500.0

# xterm.js (VS Code / Cursor / browser terminals)
WHEEL_DECAY_HALFLIFE_MS = 150.0
WHEEL_DECAY_STEP = 5.0
WHEEL_BURST_MS = 5.0
WHEEL_DECAY_GAP_MS = 80.0
WHEEL_DECAY_CAP_SLOW = 3.0
WHEEL_DECAY_CAP_FAST = 6.0
WHEEL_DECAY_IDLE_MS = 500.0

# Precision wheel (useInputHandlers.ts)
PRECISION_WHEEL_MIN_GAP_MS = 80.0
PRECISION_WHEEL_STICKY_MS = 80.0

# 速度旋钮: 默认 1, clamp (0, 20]
SCROLL_SPEED_MAX = 20.0
SCROLL_SPEED_ENV_KEYS = (
    "TUAN_TUI_SCROLL_SPEED",
    "HERMES_TUI_SCROLL_SPEED",      # 上游同名, 便于跨平台复用
    "CLAUDE_CODE_SCROLL_SPEED",     # 上游兼容别名
)

MOUSE_TRACKING_MODES = ("off", "wheel", "buttons", "all")
_TRUTHY = frozenset(("1", "true", "yes", "on"))
_FALSY = frozenset(("0", "false", "no", "off"))
_MODE_ALIASES = {
    "on": "all", "true": "all", "1": "all", "yes": "all",
    "off": "off", "false": "off", "0": "off", "no": "off",
    "wheel": "wheel", "buttons": "buttons", "all": "all",
}


# --------------------------------------------------------------------------- #
# 滚轮加速状态机 (wheelAccel.ts)
# --------------------------------------------------------------------------- #

@dataclass
class WheelAccelState:
    """一次滚轮 burst 的可变状态; 跨事件原地 mutate, 不随渲染重建。"""

    time: float = 0.0            # 上次事件时间 (ms, monotonic)
    mult: float = 1.0            # 当前倍率
    dir: int = 0                 # -1 上 / +1 下
    xterm_js: bool = False       # 走 xterm.js 衰减路径
    frac: float = 0.0            # xterm.js 路径携带的小数余量
    base: float = 1.0            # 速度旋钮基线行数
    pending_flip: bool = False   # 方向翻转待判 (bounce vs reversal)
    wheel_mode: bool = False     # 机械编码器 sticky 模式
    burst_count: int = 0         # 连续 <5ms 事件计数 (trackpad flick 判据)


def init_wheel_accel(xterm_js: bool = False, base: float = 1.0) -> WheelAccelState:
    # mult 是**相对倍率** (1.0 起步, cap 6/15); base 是速度旋钮的基线行数。
    # 二者相乘一次得到最终行数。旧实现让 mult 从 base 起步, 与 native 的
    # 绝对 cap 6 冲突 (base>6 时旋钮反被压回 6), 且两条路径口径不一致。
    return WheelAccelState(
        mult=1.0, base=max(0.01, float(base)),
        xterm_js=bool(xterm_js),
    )


def _env_toggle(name: str) -> bool:
    v = str(os.environ.get(name, "") or "").strip().lower()
    return v in _TRUTHY


def read_scroll_speed_base(default: float = 1.0) -> float:
    """速度旋钮 (wheelAccel.ts readScrollSpeedBase): 默认 1, clamp (0, 20]。"""
    for key in SCROLL_SPEED_ENV_KEYS:
        raw = os.environ.get(key)
        if raw is None or not str(raw).strip():
            continue
        try:
            n = float(str(raw).strip())
        except (TypeError, ValueError):
            continue
        if math.isfinite(n) and n > 0:
            return min(n, SCROLL_SPEED_MAX)
    return default


def is_xtermjs_host() -> bool:
    """xterm.js 宿主探测 (VS Code / Cursor / 浏览器 PTY), 可用环境变量强制。"""
    override = str(os.environ.get("TUAN_TUI_XTERMJS", "") or "").strip().lower()
    if override in _TRUTHY:
        return True
    if override in _FALSY:
        return False
    prog = str(os.environ.get("TERM_PROGRAM", "") or "").strip().lower()
    return prog in ("vscode", "cursor", "windsurf") or bool(
        os.environ.get("TUAN_DASHBOARD_TUI")
    )


def init_wheel_accel_for_host(base: Optional[float] = None) -> WheelAccelState:
    return init_wheel_accel(
        is_xtermjs_host(),
        read_scroll_speed_base() if base is None else base,
    )


def _reset(state: WheelAccelState, now: float, direction: int) -> None:
    state.mult = 1.0
    state.dir = direction
    state.time = now
    state.frac = 0.0
    state.burst_count = 0
    state.pending_flip = False


def native_step(state: WheelAccelState, direction: int, now: float) -> int:
    """Native 终端路径: gap<5ms burst → 1 行; <40ms ramp +0.3 cap 6。

    返回**最终行数** (相对倍率 mult × 速度旋钮 base), 调用方不得再乘 base。
    """
    gap = (now - state.time) if state.time else float("inf")

    # idle disengage 先跑, 避免 pending bounce 把"暂停后点一下"误判成翻转
    if state.wheel_mode and gap > WHEEL_MODE_IDLE_DISENGAGE_MS:
        state.wheel_mode = False
        state.burst_count = 0
        state.mult = 1.0

    if state.pending_flip:
        state.pending_flip = False
        if direction != state.dir or gap > WHEEL_BOUNCE_GAP_MAX_MS:
            # 真翻转: 清 ramp, 从基线重来
            _reset(state, now, direction)
            gap = 0.0
        else:
            # 翻转后 <=200ms 又翻回来 = 编码器 bounce → 进入 sticky wheel-mode
            state.wheel_mode = True
            state.mult = min(state.mult + WHEEL_MODE_RAMP, WHEEL_MODE_CAP)
            state.time = now
            return max(1, int(state.mult * state.base))

    if gap < WHEEL_BURST_MS:
        state.burst_count += 1
        if state.burst_count >= 5:  # trackpad flick → disengage wheel-mode
            state.wheel_mode = False
            state.mult = 1.0
    else:
        state.burst_count = 0

    if direction != state.dir and state.dir != 0:
        # 延迟一次翻转判定: 下一次事件决定 bounce 还是 reversal。
        # dir==0 是首事件 (初始化), 不能当成翻转, 否则第一次滚轮恒为 no-op。
        state.pending_flip = True
        state.time = now
        return 0

    if gap > WHEEL_ACCEL_WINDOW_MS:
        state.mult = 1.0
    else:
        state.mult = min(WHEEL_ACCEL_MAX, state.mult + WHEEL_ACCEL_STEP)
    if state.wheel_mode:
        state.mult = min(WHEEL_MODE_CAP, state.mult + WHEEL_MODE_RAMP)
    state.time = now
    state.dir = direction
    return max(1, int(state.mult * state.base))


def xtermjs_step(state: WheelAccelState, direction: int, now: float) -> int:
    """xterm.js 路径: 150ms 半衰期衰减, cap 3 slow / 6 fast, frac 携带余量。

    同样返回最终行数 (mult × base + frac), 与 native 口径一致。
    """
    gap = (now - state.time) if state.time else float("inf")
    if gap > WHEEL_DECAY_IDLE_MS or direction != state.dir:
        _reset(state, now, direction)
        gap = 0.0
    decay = 0.5 ** (gap / WHEEL_DECAY_HALFLIFE_MS) if gap < WHEEL_DECAY_IDLE_MS else 0.0
    cap = WHEEL_DECAY_CAP_FAST if gap < WHEEL_DECAY_GAP_MS else WHEEL_DECAY_CAP_SLOW
    state.mult = min(cap, 1.0 + (state.mult - 1.0) * decay + WHEEL_DECAY_STEP * decay)
    state.time = now
    state.dir = direction
    rows = state.mult * state.base + state.frac
    whole = int(rows)
    state.frac = rows - whole
    return max(1, whole) if whole == 0 and state.mult >= 1 else whole


def compute_wheel_step(state: WheelAccelState, direction: int, now: float) -> int:
    """返回本次滚轮应滚动的**最终行数** (已含速度旋钮 base)。

    0 = 方向翻转待判, 调用方应 no-op。调用方不要再乘 base —— 旋钮只在
    这里生效一次, 否则 base=3 会变成 9 行、base=20 会变成 400 行。
    """
    if direction not in (-1, 1):
        return 0
    return xtermjs_step(state, direction, now) if state.xterm_js \
        else native_step(state, direction, now)


# --------------------------------------------------------------------------- #
# Precision wheel (useInputHandlers.ts)
# --------------------------------------------------------------------------- #

@dataclass
class PrecisionWheel:
    """修饰键滚轮: 80ms 内至多一步, 释放后 sticky 80ms 防 momentum 串档。"""

    active: bool = False
    dir: int = 0
    last_modifier_at_ms: float = 0.0   # 修饰键**最后一次**按下的时刻 (sticky 起点)
    last_scroll_at_ms: float = 0.0

    def step(self, direction: int, now: float, *, has_modifier: bool) -> Optional[int]:
        """返回 1 = 精度滚动一步, 0 = 节流 no-op, None = 走加速路径。

        Hermes 的 sticky 是「释放修饰键后固定 80ms 窗口」, 防止 momentum 中途
        串档。窗口起点必须是**最后一次带修饰键的事件**, 不能随无修饰事件续期:
        否则滚轮 momentum 的事件间隔通常 <80ms, sticky 会被自己不断续命,
        加速状态机永远拿不到事件 —— 表现为"滚轮被锁死在逐行慢速"。
        """
        sticky = self.active and (
            now - self.last_modifier_at_ms < PRECISION_WHEEL_STICKY_MS)
        if has_modifier or sticky:
            self.active = True
            if has_modifier:
                self.last_modifier_at_ms = now   # 只在这里推进窗口起点
            if direction == self.dir and now - self.last_scroll_at_ms < PRECISION_WHEEL_MIN_GAP_MS:
                return 0
            self.last_scroll_at_ms = now
            self.dir = direction
            return 1
        self.active = False
        return None


def has_precision_modifier(modifiers: Optional[Iterable[Any]]) -> bool:
    """SGR/X10 只携带 shift/meta/ctrl 位; Shift 保留给选择扩展, 不进精度模式。"""
    if not modifiers:
        return False
    try:
        for m in modifiers:
            name = (getattr(m, "name", "") or str(m)).upper()
            if name in ("CONTROL", "CTRL", "META", "ALT", "OPTION", "SUPER"):
                return True
    except TypeError:
        return False
    return False


def page_step(viewport_rows: float) -> int:
    """PageUp/PageDown 半屏: 保持 50% 连续性, 且落在 Ink DECSTBM 快路径阈值下。"""
    return max(4, math.floor(float(viewport_rows) / 2))


# --------------------------------------------------------------------------- #
# 分级鼠标跟踪 (Hermes ``/mouse`` 与 display.mouse_tracking)
# --------------------------------------------------------------------------- #

def is_termux_tui_mode() -> bool:
    return bool(os.environ.get("TERMUX_VERSION") or os.environ.get("TUAN_TERMUX_TUI_MODE"))


def normalize_mouse_tracking(value: object) -> str:
    v = str(value or "").strip().lower()
    return _MODE_ALIASES.get(v, "all") if v in _MODE_ALIASES else "all"


def resolve_mouse_tracking(configured: object = None) -> str:
    """启动期解析, 优先级对齐 Hermes ``ui-tui/src/config/env.ts``:

    env 显式覆盖 > legacy kill switch > config.yaml 的 ui.mouse_tracking >
    Termux 默认 off / Desktop 默认 all。
    """
    for key in ("TUAN_TUI_MOUSE_TRACKING", "HERMES_TUI_MOUSE_TRACKING"):
        raw = str(os.environ.get(key, "") or "").strip().lower()
        if not raw:
            continue
        if raw in _TRUTHY:
            return "all"
        if raw in _FALSY:
            return "off"
        if raw in MOUSE_TRACKING_MODES:
            return raw
    if _env_toggle("TUAN_NO_MOUSE") or _env_toggle("HERMES_TUI_DISABLE_MOUSE"):
        return "off"
    if configured is not None and str(configured).strip():
        v = str(configured).strip().lower()
        if v in MOUSE_TRACKING_MODES:
            return v
        if v in _MODE_ALIASES:   # on/true/1/yes -> all; off/false/0/no -> off
            return _MODE_ALIASES[v]
    if is_termux_tui_mode():
        return "off"
    return "all"


def mouse_tracking_sequences(mode: str) -> tuple[str, ...]:
    """DECSET 序列: wheel = 1000+1006 (无悬停事件), buttons 加 1002, all 加 1003。"""
    m = normalize_mouse_tracking(mode)
    if m == "off":
        return ()
    seq = ["1000", "1006"]           # SGR 1006 滚轮 + 点击, 不产生悬停事件
    if m in ("buttons", "all"):
        seq.append("1002")           # 拖拽选择
    if m == "all":
        seq.append("1003")           # 悬停驱动 UI
    return tuple(f"\x1b[?{s}h" for s in seq)


def reset_mouse_tracking_sequences() -> tuple[str, ...]:
    """DECRST: 先关派生能力, 再关基础滚轮, 避免残留悬停事件。

    1015 (urxvt) 一并撤销: prompt_toolkit 的 ``enable_mouse_support()`` 会开它,
    同一进程里若曾以 ``mouse_support=True`` 起过 TUI (或宿主终端被别的程序开过),
    残留 1015 会让滚轮改走 urxvt 编码上报, 且退出后污染宿主终端。
    """
    return tuple(f"\x1b[?{s}l" for s in ("1003", "1002", "1015", "1006", "1000"))


def tracking_allows_buttons(mode: str) -> bool:
    """wheel 档不使用点击/拖拽映射 (交回终端原生复制手势)。"""
    return normalize_mouse_tracking(mode) in ("buttons", "all")


def describe_mouse_tracking(mode: str) -> str:
    return {
        "off": "关闭鼠标上报, 恢复终端原生选择/滚动",
        "wheel": "1000+1006 滚轮滚动 (无悬停/拖拽, 推荐 tmux 内使用)",
        "buttons": "加 1002 拖拽选择",
        "all": "加 1003 悬停驱动 UI (默认)",
    }.get(normalize_mouse_tracking(mode), "")
