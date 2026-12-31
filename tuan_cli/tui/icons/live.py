"""四类活动图标的**独立跨平台终端动画** —— PowerShell / Linux Shell / macOS Terminal。

与 TUI 的关系
-------------
``terminal.py`` 的帧序列由 prompt_toolkit 应用的 ``_animate`` 心跳驱动 (TUI 内)。
本模块是**不依赖 TUI / 不依赖 prompt_toolkit / 不依赖第三方库**的独立渲染器:
只用标准库 + ANSI/VT 转义序列, 在任何真终端里以自己的时钟连贯运行。

三种终端的共同点与差异
----------------------
共同: 都解析 ANSI CSI (``ESC[<n>A`` 上移 / ``ESC[2K`` 清行 / ``ESC[?25l`` 隐光标),
     都能输出 UTF-8。
差异: PowerShell 的 conhost 需显式开启 ``ENABLE_VIRTUAL_TERMINAL_PROCESSING``
     并把控制台代码页设为 65001 (Windows Terminal / pwsh 7 默认已支持);
     macOS Terminal 老版本无 truecolor (走 256 色);
     老 conhost 字体可能缺 Braille (自动降级 ASCII 点阵, 不出豆腐块)。

连贯性做法
----------
固定 4 行输出区 (每类一行), 每帧一次性 ``write`` + ``flush`` 后上移 4 行覆盖重写 ——
不刷屏、不堆叠、不撕裂。帧号由 ``time.monotonic()`` 单一时钟推导 (四类各自
相位偏移), 因此长时间运行也不会累积漂移。Ctrl+C / EOF 恢复光标与颜色。

用法 (三端一致)::

    python -m tuan_cli.tui.icons.live
    python -m tuan_cli.tui.icons.live --interval 0.09 --kind all
    python -m tuan_cli.tui.icons.live --frames 40 --ascii   # 无 Braille 字体

PowerShell 包装: ``scripts/icons-live.ps1``; Linux/macOS: ``scripts/icons-live.sh``
详见 ``docs/TUI_ICONS_LIVE.md``。
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, TextIO, Tuple

# 直接以文件路径运行时 (python tuan_cli/tui/icons/live.py) 补齐包根
if __package__ in (None, ""):
    sys.path.insert(0, os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))
    from tuan_cli.tui.icons.terminal import (  # type: ignore[no-redef]
        ICON_KINDS, ICON_SPECS, FRAME_COUNT, glyph)
else:
    from .terminal import ICON_KINDS, ICON_SPECS, FRAME_COUNT, glyph

__all__ = [
    "Capability", "detect_capabilities", "enable_windows_vt", "colorize",
    "render_frame", "AnimationLoop", "main", "PALETTE", "ASCII_FRAMES",
    "ESC", "CURSOR_HIDE", "CURSOR_SHOW", "RESET",
]

ESC = "\x1b"
CURSOR_HIDE = ESC + "[?25l"
CURSOR_SHOW = ESC + "[?25h"
RESET = ESC + "[0m"
CLEAR_LINE = ESC + "[2K"

#: TUI 图标层低饱和色板 (单一来源 palette.py, 与 svg/ 四张线稿的 stroke 同源)。
#: 不是 Web 工作台的 olive/moss 色系, 也不是高饱和强调色 —— 只给 TUI 设计。
from .palette import TUI_BREATH_RGB, TUI_RGB as PALETTE  # noqa: E402
from .terminal import (  # noqa: E402  (与 TUI 心跳同一套相位)
    MICRO_FRAMES, breath_step, micro_step)

#: 16 色档: ANSI 基本色里没有低饱和色, 强行挑 cyan/magenta/yellow/green
#: 会重新变鲜艳。统一降级到默认浅灰前景 (37), 靠标签与帧相位区分类别,
#: 与「不要鲜艳、和谐即可」一致; 256 色及以上才用 _xterm256 取柔和近似。
_BASIC: Dict[str, int] = {
    "output": 37,
    "thinking": 37,
    "tool": 37,
    "search": 37,
}

#: 极简微动的 ASCII 降级 (单点在相邻两格间挪动, 与 MICRO_FRAMES 同相位)
ASCII_MICRO: Dict[str, Tuple[str, ...]] = {
    "output": ("'", ","),      # 左列上下
    "thinking": ("`", "."),    # 右列上下
    "tool": ("-", "_"),        # 横向
    "search": (".", "-"),      # 底行横向
}

#: ASCII 降级帧 (Braille 字体缺失时), 与 Braille 同为 8 相位、连贯可辨
ASCII_FRAMES: Dict[str, Tuple[str, ...]] = {
    "output": ("-", "\\", "|", "/", "-", "\\", "|", "/"),
    # 8 相位接力点 (对齐 DeepSeek 点阵环: 8 格一圈, 亮度起伏代替 opacity)
    "thinking": (".", "o", "O", "o", ".", "o", "O", "o"),
    "tool": ("|", "/", "-", "\\", "|", "/", "-", "\\"),
    "search": ("+", "x", "*", "x", "+", "x", "*", "x"),
}


@dataclass(frozen=True)
class Capability:
    color: str      # truecolor / 256 / 16 / none
    glyphs: str     # braille / ascii
    is_windows: bool
    is_tty: bool


def _env(name: str) -> str:
    return (os.environ.get(name) or "").lower()


def detect_capabilities(*, is_tty: Optional[bool] = None,
                        env: Optional[Dict[str, str]] = None) -> Capability:
    """探测终端能力 (纯函数, 可用 env 覆写做跨平台断言)。

    优先级: ``TUAN_ICON_COLOR`` / ``TUAN_ICON_GLYPHS`` 显式强制 > 环境推断。
    推断规则覆盖 Windows Terminal / conhost / PowerShell / iTerm2 / macOS
    Terminal / xterm / screen / tmux / Linux 控制台。
    """
    e = dict(os.environ if env is None else env)
    win = os.name == "nt" or bool((e.get("OS") or "").startswith("Windows"))
    tty = bool(sys.stdout.isatty() if is_tty is None else is_tty)

    forced_color = (e.get("TUAN_ICON_COLOR") or "").strip().lower()
    forced_glyph = (e.get("TUAN_ICON_GLYPHS") or "").strip().lower()

    colorterm = (e.get("COLORTERM") or "").lower()
    term = (e.get("TERM") or "").lower()
    term_program = (e.get("TERM_PROGRAM") or "").lower()
    wt = bool(e.get("WT_SESSION") or e.get("WT_PROFILE_ID"))

    if forced_color in ("truecolor", "24bit"):
        color = "truecolor"
    elif forced_color in ("256", "16", "none"):
        color = forced_color
    elif "truecolor" in colorterm or "24bit" in colorterm:
        color = "truecolor"
    elif wt or term_program in ("iterm.app", "apple_terminal", "vscode") \
            or "256color" in term:
        # Windows Terminal / iTerm2 / macOS Terminal / VS Code / 现代 xterm
        # 均支持 24-bit; 256color TERM 是最稳的 truecolor 近似信号。
        color = "truecolor"
    elif win:
        color = "256"          # 老 conhost: 256 色但无 truecolor
    else:
        color = "16"

    if forced_glyph in ("ascii", "braille"):
        glyphs = forced_glyph
    elif win and not wt and not (e.get("TERM_PROGRAM") or ""):
        # 经典 conhost (不含 Windows Terminal): 字体常缺 U+2800
        glyphs = "ascii"
    else:
        glyphs = "braille"
    return Capability(color=color, glyphs=glyphs, is_windows=win, is_tty=tty)


def _xterm256(rgb: Tuple[int, int, int]) -> int:
    """RGB → xterm 256 色立方索引 (灰阶 6 级近似), 用于 256 色档。"""
    r, g, b = rgb

    def cube(v: int) -> int:
        return 0 if v < 48 else 1 if v < 115 else 2 if v < 155 else 3 if v < 195 else 4 if v < 235 else 5

    cr, cg, cb = cube(r), cube(g), cube(b)
    if cr == cg == cb and abs(r - g) < 18 and abs(g - b) < 18:
        gray = 232 + min(23, max(0, (r + g + b) // 3 - 8) // 10)
        return gray
    return 16 + 36 * cr + 6 * cg + cb


def colorize(text: str, kind: str, cap: Capability, step: int = 0) -> str:
    """按能力档给一段纯色文本上色 (纯函数, 不写终端)。

    ``step`` 是微呼吸亮度级: 只让 RGB 在 ±3% 内起伏, 字形/布局不变。
    16 色档没有低饱和亮度级, 保持统一默认浅灰 (完全静止的等价降级)。
    """
    if cap.color == "none":
        return text
    if cap.color == "16":
        return f"{ESC}[{_BASIC.get(kind, 37)}m{text}{RESET}"
    rgbv = TUI_BREATH_RGB[kind][step % len(TUI_BREATH_RGB[kind])]
    if cap.color == "256":
        return f"{ESC}[38;5;{_xterm256(rgbv)}m{text}{RESET}"
    r, g, b = rgbv
    return f"{ESC}[38;2;{r};{g};{b}m{text}{RESET}"


def enable_windows_vt() -> bool:
    """PowerShell / conhost: 开启 ANSI VT 解析 + UTF-8 代码页。

    Windows Terminal / pwsh 7 默认已开, 失败一律静默 (不影响 Linux/macOS)。
    返回是否成功设置过 VT 模式, 便于诊断与断言。
    """
    if os.name != "nt":
        return False
    ok = False
    try:
        import ctypes
        k = ctypes.windll.kernel32  # type: ignore[attr-defined]
        STD_OUTPUT_HANDLE = -11
        ENABLE_VT = 0x0004
        handle = k.GetStdHandle(STD_OUTPUT_HANDLE)
        mode = ctypes.c_ulong()
        if k.GetConsoleMode(handle, ctypes.byref(mode)):
            if not (mode.value & ENABLE_VT):
                ok = bool(k.SetConsoleMode(handle, mode.value | ENABLE_VT))
            else:
                ok = True
        try:
            k.SetConsoleOutputCP(65001)
            k.SetConsoleCP(65001)
        except Exception:  # noqa: BLE001 - 代码页失败不影响 VT
            pass
    except Exception:  # noqa: BLE001 - 非真控制台/无权限时静默
        return False
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass
    return ok


def _glyph(kind: str, frame: int, cap: Capability) -> str:
    """单点微动字形: 2 相位极缓来回, 与 TUI 的 micro_step 同源。"""
    step = micro_step(frame)
    if cap.glyphs == "ascii":
        seq = ASCII_MICRO.get(kind) or ASCII_MICRO["output"]
        return seq[step % len(seq)]
    seq = MICRO_FRAMES.get(kind) or MICRO_FRAMES["output"]
    return seq[step % len(seq)]


def _bar(frame: int, kind: str, width: int = 18) -> str:
    """[已下线] 连续流动的活动条 —— 极简口径下不再输出到终端。

    保留纯函数仅为兼容既有调用与回归断言; ``render_frame`` 不再使用它。
    三角波推进, 首尾相接不跳帧。

    每类相位偏移 2 格, 四类同屏但节奏独立; 用整数运算保证跨平台一致。
    """
    period = width * 2
    pos = (frame + ICON_KINDS.index(kind) * 2) % period
    head = pos if pos < width else period - 1 - pos
    seg = 4
    start = max(0, head - seg + 1)
    return "".join("#" if start <= i <= head else "-" for i in range(width))


def render_frame(frame: int, cap: Capability, kinds: Sequence[str] = ICON_KINDS,
                 *, first: bool = False, stream: Optional[TextIO] = None) -> str:
    """生成一帧完整输出 (纯函数: 返回字符串, 不写终端; stream 仅用于兼容)。

    - 首帧: 隐藏光标 + 预留 N 行;
    - 后续帧: 上移 N 行 + 每行 ``ESC[2K`` 清行后重写;
    - 末尾不含换行 (下一帧上移即可), 由 AnimationLoop.finish 收尾。
    """
    rows = len(kinds)
    out: List[str] = []
    if first:
        out.append(CURSOR_HIDE)
    else:
        out.append(f"{ESC}[{rows}A")
    for i, kind in enumerate(kinds):
        spec = ICON_SPECS[kind]
        # 轻微会动: 单点 2 相位极缓来回 + 亮度级微呼吸; 无活动条
        ch = _glyph(kind, frame, cap)
        step = breath_step(frame)
        left = colorize(f"  {ch}  {spec.label:<4s} ", kind, cap, step)
        out.append(CLEAR_LINE + left)
        if i < rows - 1:
            out.append("\n")
    return "".join(out)


class AnimationLoop:
    """独立时钟的连贯动画循环 (可注入 clock / out 便于测试)。"""

    def __init__(self, cap: Capability, *, interval: float = 0.09,
                 kinds: Sequence[str] = ICON_KINDS, out: Optional[TextIO] = None,
                 clock=time.monotonic, sleep=time.sleep):
        self.cap = cap
        self.interval = max(0.01, float(interval))
        self.kinds = tuple(kinds)
        self.out = out if out is not None else sys.stdout
        self.clock = clock
        self.sleep = sleep
        self.frames_written = 0
        self._last_text: Optional[str] = None

    def write_frame(self, frame: int) -> None:
        text = render_frame(frame, self.cap, self.kinds,
                            first=self.frames_written == 0)
        # 极简: 亮度级不变就不重绘 (心跳仍走, 但终端几乎什么都不做)
        if text != self._last_text:
            # 一次性写入 + flush: 三种终端都不会撕裂半帧
            self.out.write(text)
            self.out.flush()
            self._last_text = text
        self.frames_written += 1

    def finish(self) -> None:
        """恢复光标/颜色并把光标移到输出区下方 (Ctrl+C 或帧数用尽都调用)。"""
        self.out.write(RESET + CURSOR_SHOW + "\n")
        self.out.flush()

    def run(self, max_frames: Optional[int] = None) -> int:
        """运行到 Ctrl+C / 帧数用尽; 返回实际写入帧数。"""
        self.write_frame(0)
        t0 = self.clock()
        try:
            while max_frames is None or self.frames_written < max_frames:
                target = t0 + self.frames_written * self.interval
                delay = target - self.clock()
                if delay > 0:
                    self.sleep(delay)
                # 帧号由单一单调时钟推导: 慢帧不会累积漂移, 快帧自动追上
                frame = int((self.clock() - t0) / self.interval)
                self.write_frame(frame)
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            self.finish()
        return self.frames_written


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="TUAN 四类活动图标 · 跨平台动态终端渲染 (PowerShell / Linux / macOS)")
    ap.add_argument("--interval", type=float, default=0.09,
                    help="帧间隔秒 (默认 0.09, 与 TUI 心跳一致)")
    ap.add_argument("--frames", type=int, default=None,
                    help="运行 N 帧后退出 (便于 CI / 截图; 默认无限直到 Ctrl+C)")
    ap.add_argument("--kind", default="all",
                    choices=[*ICON_KINDS, "all"], help="只显示某一类")
    ap.add_argument("--ascii", action="store_true", help="强制 ASCII 降级帧")
    ap.add_argument("--color", default=None,
                    choices=["truecolor", "256", "16", "none"])
    ap.add_argument("--caps", action="store_true", help="只打印探测到的终端能力并退出")
    args = ap.parse_args(argv)

    if args.ascii:
        os.environ["TUAN_ICON_GLYPHS"] = "ascii"
    if args.color:
        os.environ["TUAN_ICON_COLOR"] = args.color
    enable_windows_vt()
    cap = detect_capabilities()
    if args.caps:
        print(f"color={cap.color} glyphs={cap.glyphs} "
              f"windows={cap.is_windows} tty={cap.is_tty}")
        return 0
    kinds = ICON_KINDS if args.kind == "all" else (args.kind,)
    loop = AnimationLoop(cap, interval=args.interval, kinds=kinds)
    loop.run(max_frames=args.frames)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
