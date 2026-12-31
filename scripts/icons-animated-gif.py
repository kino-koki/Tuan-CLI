#!/usr/bin/env python3
"""四类图标的**可见动画**演示 GIF (默认 DSH 预设)。

TUI 要的是 DSH StateDot 那样**明显在动**的动画, 不是几乎看不出来的微动。
这里按 `icons/motion.py` 的预设逐帧展开: 默认 `dsh` 生成 12 帧 × 100ms
= 1.2s 一圈的旋转圆弧 (DSH 新版规格 12→24→12 dash) + Claude Code 式
图标呼吸; 也可 `--preset claude|codex|hermes|opencode|minimal`。
布局仍是单行四张线条图标并排深底, 不做 2x2 总览 / 活动条 / 对照行。

    python scripts/icons-animated-gif.py --out tuan-icons-minimal.gif

配色仍是 TUI 图标层低饱和和谐色 (palette.py 单一来源), 深底 #1E1E1E。
默认 12 帧 × 100ms = 1.2s 精确闭合; 圆弧旋转 360°、dash 12→24→12、
图标呼吸 1→1.06→1, 逐帧都可见。``frame_svg`` 及 ``flow`` / ``sway`` /
``ds_dot`` 等相位函数保留为**设计源相位复现工具** (回归与可复现性),
不再用于这张演示 GIF。
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import math
import sys
from pathlib import Path

import cairosvg
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tuan_cli.tui.icons.palette import (  # noqa: E402  (TUI 单一色源)
    TUI_BG, TUI_BORDER, TUI_CARD, TUI_HEX, TUI_TEXT)
from tuan_cli.tui.icons.terminal import ICON_SPECS  # noqa: E402  (终端帧同源)

# 与 SVG 装配脚本共用同一套 DeepSeek 点阵规格 (单一来源, 不复制常量)
_spec = importlib.util.spec_from_file_location(
    "tuan_icons_animate_svg", ROOT / "scripts/icons-animate-svg.py")
_builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_builder)
ds_dot = _builder.ds_dot
DS_LEVELS = _builder.DS_LEVELS
DS_PINS = _builder.DS_PINS

# 线稿是 TUI 专属设计: GIF 也用 TUI 深底/语义色呈现, 不套 Web 工作台暖纸色板。
BG = TUI_BG
LINE = TUI_BORDER
INK = TUI_TEXT
CARD = TUI_CARD
KINDS = ("output", "thinking", "tool", "search")
COLORS = dict(TUI_HEX)
LABELS = {"output": "输出 · 雾蓝", "thinking": "思考 · 灰紫",
          "tool": "工具 · 米沙", "search": "联网 · 灰绿"}
GEOM = {
    "output": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    "thinking": ('<rect x="4" y="4" width="16" height="16" rx="2" ry="2"/>'
                 '<rect x="9" y="9" width="6" height="6"/>'),
    "tool": '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
    "search": ('<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/>'
               '<path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>'),
}


def ease(u: float) -> float:
    """cubic-bezier(.45,0,.55,1) 的 smoothstep 近似。"""
    return u * u * (3 - 2 * u)


# 各类 dasharray 与 SMIL 的 values 逐字对应 (1.25L 实线 + 0.25L 缺口)
FLOWS = {
    "output": (120, 24, 144), "thinking": (80, 16, 96),
    "tool": (75, 15, 90), "search": (79, 16, 95),
}


def flow(kind: str, t: float, span: float | None = None) -> float:
    """dashoffset 0 → -span, 周期 2.4s, 首尾视觉等价 (span = dasharray 周期)。"""
    sp = span if span is not None else FLOWS[kind][2]
    return -sp * ((t % 2.4) / 2.4)


def sway(t: float, dur: float, lo: float, hi: float) -> float:
    """SMIL spline 三角波 (-7;7;-7 或 4;20;4 形式)。"""
    u = (t % dur) / dur
    w = ease(u * 2) if u < 0.5 else 1 - ease((u - 0.5) * 2)
    return lo + (hi - lo) * w




def frame_svg(kind: str, t: float) -> str:
    """与 icons-animate-svg.py 的 SMIL 在时刻 t 等价的静态 SVG (无 animate 元素)。"""
    c = COLORS[kind]
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            f'width="24" height="24" fill="none" stroke="{c}" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round">')
    if kind == "output":
        u = (t % 2.4) / 2.4
        a, b, sp = FLOWS[kind]
        box = GEOM[kind].replace('/>', f' stroke-dasharray="{a} {b}" stroke-dashoffset="{flow(kind,t):.2f}"/>')
        lines = (f'<line x1="7" y1="8.5" x2="16" y2="8.5" stroke-dasharray="12 3" stroke-dashoffset="{flow(kind,t,15):.2f}"/>'
                 f'<line x1="7" y1="12" x2="14" y2="12" stroke-dasharray="9 2" stroke-dashoffset="{-2-11*u:.2f}"/>'
                 f'<line x1="7" y1="15.5" x2="12" y2="15.5" stroke-dasharray="7 2" stroke-dashoffset="{-5-9*u:.2f}"/>')
        return head + box + lines + "</svg>"
    if kind == "thinking":
        g, rest = GEOM[kind].split('<rect x="9"', 1)
        a, b, _sp = FLOWS[kind]
        box = g.replace('/>', f' stroke-dasharray="{a} {b}" stroke-dashoffset="{flow(kind,t):.2f}"/>')
        core = '<rect x="9" y="9" width="6" height="6"/>'
        # DeepSeek 官方 StateDot: 8 格 x 125ms, 1s 一圈, 四档渐隐尾迹
        pins = "".join(
            f'<g opacity="{ds_dot(i, t):g}">{line}</g>'
            for i, line in enumerate(DS_PINS))
        return head + box + core + pins + "</svg>"
    if kind == "tool":
        rot = sway(t, 2.4, -7, 7)
        a, b, _sp = FLOWS[kind]
        path = GEOM[kind].replace('/>', f' stroke-dasharray="{a} {b}" stroke-dashoffset="{flow(kind,t):.2f}"/>')
        return head + f'<g transform="rotate({rot:.2f} 12 12)">' + path + "</g></svg>"
    # search
    a, b, _sp = FLOWS[kind]
    circle = (f'<circle cx="12" cy="12" r="10" stroke-dasharray="{a} {b}" '
              f'stroke-dashoffset="{flow(kind,t):.2f}"/>')
    stat = ('<line x1="2" y1="12" x2="22" y2="12"/>'
            '<path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>')
    dx = sway(t, 2.4, -3.5, 3.5)
    y = sway(t, 2.4, 4, 20)
    dyn = (f'<g clip-path="url(#c)" opacity="0.75">'
           f'<path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10" '
           f'transform="translate({dx:.2f} 0)"/>'
           f'<line x1="2" y1="{y:.2f}" x2="22" y2="{y:.2f}" opacity="0.5"/>'
           f'</g>')
    return (head + '<defs><clipPath id="c"><circle cx="12" cy="12" r="10"/></clipPath></defs>'
            + circle + stat + dyn + "</svg>")


#: 可见动画帧数 (默认 12 帧 × 100ms = 1.2s 一圈)
VISIBLE_FRAMES = 12


def visible_frame_svg(kind: str, frame: int, preset: str = "dsh") -> str:
    """按预设展开成静态 SVG 帧 (与 icons/animate-svg.py 的 SMIL 同源相位)。

    dsh: 旋转圆弧 (360° × frame/12) + 12→24→12 dash + 图标 scale 呼吸;
    其余预设把 motion.py 的帧序列做成显式的动态几何/亮带表达。
    """
    from tuan_cli.tui.icons.motion import get_preset, frames_for, step_at
    from tuan_cli.tui.icons.palette import TUI_HEX, TUI_BREATH_HEX
    pr = get_preset(preset)
    n = VISIBLE_FRAMES
    f = frame % n
    c = TUI_BREATH_HEX[kind][(f * 4 // n) % 4]
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            f'width="24" height="24" fill="none" stroke="{c}" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round">')
    if pr.name == "dsh":
        # DSH 新版 StateDot: 25% 完整圆环 + 旋转灰色圆弧, dash 12→24→12
        angle = 360.0 * f / n
        # 三角波: 0→1→0 对应 dash 12→24→12
        tri = 1 - abs(2 * f / n - 1)
        dash = 12 + 12 * tri
        offset = -6 * tri
        scale = 1 + 0.06 * __import__("math").sin(2 * __import__("math").pi * f / n)
        arc = (f'<circle cx="12" cy="12" r="11" stroke-width="1" opacity="0.25"/>'
               f'<g transform="rotate({angle:.1f} 12 12)">'
               f'<circle cx="12" cy="12" r="11" stroke-width="2" '
               f'stroke-dasharray="{dash:.1f} 60" stroke-dashoffset="{offset:.1f}"/>'
               f'</g>')
        geom = (f'<g transform="translate(12 12) scale({scale:.3f}) '
                f'translate(-12 -12)">{GEOM[kind]}</g>')
        return head + arc + geom + "</svg>"
    # 其他预设: 沿用 DSH 圆弧语言但按各自帧序列调整角度/dash, 保证逐帧可见
    seq = frames_for(kind, pr.name)
    ch = seq[step_at(f, pr.name, heartbeat_ms=100) % len(seq)]
    angle = 360.0 * f / n
    dash = 10 + 14 * (1 - abs(2 * f / n - 1))
    scale = 1 + 0.06 * __import__("math").sin(2 * __import__("math").pi * f / n)
    band = __import__("tuan_cli.tui.icons.motion", fromlist=["x"]).shimmer_band(f, 8, pr.name)
    ring = f'<circle cx="12" cy="12" r="11" stroke-width="1" opacity="0.25"/>'
    arc = (f'<g transform="rotate({angle:.1f} 12 12)">'
           f'<circle cx="12" cy="12" r="11" stroke-width="2" '
           f'stroke-dasharray="{dash:.1f} 60"/></g>')
    glow = ring + (f'<circle cx="12" cy="12" r="11" stroke-width="2" opacity="0.8"/>'
                   if band and band[0] <= 4 <= band[1] else "")
    geom = (f'<g transform="translate(12 12) scale({scale:.3f}) '
            f'translate(-12 -12)">{GEOM[kind]}</g>')
    return head + glow + arc + geom + f'<!-- {pr.name} frame {ch} --></svg>'


#: 8 帧序列: 4 级亮度三角波 + 0.35 单位位移的渐进三角波 (每帧只挪 ~0.09 单位)。
#: 位移分摊到每一帧, 避免某一帧突然"动一下"; 首尾 0.09→0 也闭合。
BREATH_SEQ = (0, 1, 2, 3, 3, 2, 1, 0)
MICRO_SHIFT_SEQ = (0.0, 0.09, 0.18, 0.26, 0.35, 0.26, 0.18, 0.09)


def minimal_frame_svg(kind: str, step: int, shift: float = 0.0) -> str:
    """极简帧: 4 级亮度 + 渐进微位移, 几何本身一字不动。"""
    from tuan_cli.tui.icons.palette import TUI_BREATH_HEX
    c = TUI_BREATH_HEX[kind][step % len(TUI_BREATH_HEX[kind])]
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            f'width="24" height="24" fill="none" stroke="{c}" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round">')
    return head + f'<g transform="translate({shift:g} 0)">' + GEOM[kind] + "</g></svg>"


def font(size: int):
    for p in ("/usr/share/fonts/truetype/alibaba-puhuiti/AlibabaPuHuiTi-2-75-SemiBold.ttf",
              "/usr/share/fonts/truetype/noto-serif/NotoSerifSC-VF.ttf",
              "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def braille_font(size: int):
    """终端帧对照行用含 U+2800 的字体 (中文字体通常缺 Braille)。"""
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/freefont/FreeSans.ttf"):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "tuan-icons-motion.gif"))
    ap.add_argument("--frames", type=int, default=VISIBLE_FRAMES,
                    help="帧数 (默认 12 = 一圈)")
    ap.add_argument("--duration", type=int, default=100,
                    help="帧间隔 ms (默认 100ms, 12 帧 = 1.2s 一圈)")
    ap.add_argument("--preset", default="dsh",
                    choices=list(__import__(
                        "tuan_cli.tui.icons.motion", fromlist=["x"]).PRESET_NAMES))
    a = ap.parse_args()
    cell, pad = 96, 12
    W = cell * len(KINDS) + pad * (len(KINDS) + 1)
    H = cell + pad * 2
    rgb_frames = []
    for i in range(a.frames):
        canvas = Image.new("RGB", (W, H), BG)
        for idx, kind in enumerate(KINDS):
            svg = visible_frame_svg(kind, i, a.preset)
            png = cairosvg.svg2png(bytestring=svg.encode(),
                                   output_width=cell - 16, output_height=cell - 16)
            im = Image.open(io.BytesIO(png)).convert("RGBA")
            bg = Image.new("RGBA", im.size, BG)
            bg.alpha_composite(im)
            canvas.paste(bg.convert("RGB"),
                         (pad + idx * (cell + pad) + 8, pad + 8))
        rgb_frames.append(canvas)
    # 统一调色板: 逐帧各自 ADAPTIVE 会让局部色表漂移, 首帧出现整幅色偏
    palette_img = rgb_frames[0].convert("P", palette=Image.ADAPTIVE, colors=64)
    frames = [f.quantize(palette=palette_img, dither=Image.NONE)
              for f in rgb_frames]
    out = Path(a.out)
    frames[0].save(out, save_all=True, append_images=frames[1:],
                   duration=a.duration, loop=0, optimize=True, disposal=2)
    print("wrote", out, out.stat().st_size, "bytes |", len(frames),
          "frames |", canvas.size, "| duration", a.duration,
          "| preset", a.preset, "| loop", len(frames) * a.duration, "ms")


if __name__ == "__main__":
    main()
