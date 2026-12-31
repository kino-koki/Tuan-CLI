#!/usr/bin/env python3
"""四类图标的**极简微动**演示 GIF。

TUI 里要的是「轻微地会动, 但不表演」: 布局恒定, 几何只做 0.35 单位位移
(viewBox 24 的 1.5%, 小于线宽), 同时亮度在 ±3% 内起伏。因此 GIF 也不再做
2x2 总览 / 活动条 / 终端帧对照行, 而是单行四张线条图标并排深底,
逐帧只改一点点。

    python scripts/icons-animated-gif.py --out tuan-icons-minimal.gif

配色仍是 TUI 图标层低饱和和谐色 (palette.py 单一来源), 深底 #1E1E1E。
8 帧 × 360ms = 2.88s 精确闭合 (与 TUI 的 4 级亮度 × 2 相位单点微动同轮次),
相邻帧只变一样: 要么亮度换一级, 要么几何挪 0.35 单位。
``frame_svg`` 及 ``flow`` / ``sway`` / ``ds_dot`` 等相位函数保留为
**设计源相位复现工具** (回归与可复现性), 不再用于这张演示 GIF。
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
    ap.add_argument("--out", default=str(ROOT / "tuan-icons-minimal.gif"))
    ap.add_argument("--frames", type=int, default=8,
                    help="帧数 (默认 8 = 4 级亮度 × 2 相位微动, 无重复帧)")
    ap.add_argument("--duration", type=int, default=360,
                    help="帧间隔 ms (默认 360ms, 8 帧 = 2.88s 一轮)")
    ap.add_argument("--cell", type=int, default=96)
    a = ap.parse_args()
    cell, pad = a.cell, 12
    W = cell * len(KINDS) + pad * (len(KINDS) + 1)
    H = cell + pad * 2
    frames = []
    for i in range(a.frames):
        step = BREATH_SEQ[i % 8]    # 与 TUI BREATH_STEPS 一致的 4 级三角波
        shift = MICRO_SHIFT_SEQ[i % 8]   # 0.35 单位位移分摊到每帧, 不跳变
        canvas = Image.new("RGB", (W, H), BG)
        for idx, kind in enumerate(KINDS):
            png = cairosvg.svg2png(
                bytestring=minimal_frame_svg(kind, step, shift).encode(),
                output_width=cell - 16, output_height=cell - 16)
            im = Image.open(io.BytesIO(png)).convert("RGBA")
            bg = Image.new("RGBA", im.size, BG)
            bg.alpha_composite(im)
            canvas.paste(bg.convert("RGB"),
                         (pad + idx * (cell + pad) + 8, pad + 8))
        frames.append(canvas.convert("P", palette=Image.ADAPTIVE, colors=64))
    out = Path(a.out)
    frames[0].save(out, save_all=True, append_images=frames[1:],
                   duration=a.duration, loop=0, optimize=True, disposal=2)
    print("wrote", out, out.stat().st_size, "bytes |", len(frames),
          "frames |", canvas.size, "| duration", a.duration,
          "| loop", len(frames) * a.duration, "ms")


if __name__ == "__main__":
    main()
