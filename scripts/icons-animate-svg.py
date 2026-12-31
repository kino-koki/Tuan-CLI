#!/usr/bin/env python3
"""把 Feather (MIT) 原始线条图标装配成 TUAN 四类「自配 SMIL 动画」SVG。

来源: https://github.com/feathericons/feather (MIT, Cole Bemis)
原始几何逐字保留; 只做以下修改:
  - stroke="currentColor" → TUI 语义色板单一纯色 (保持 fill="none" 线条样式)
  - 加 <title>/<desc>/role/aria-label
  - 加自配 SMIL 动画 (描边绘制 / 呼吸 / 摆动 / 扫描 / 逐行输出)
  - 少量同色辅助线条 (文字行、动态经线、扫描线) 用于承载动画

用法: python scripts/icons-animate-svg.py [--out DIR]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tuan_cli.tui.icons.palette import TUI_HEX  # noqa: E402  (TUI 单一色源)
OUT = ROOT / "tuan_cli/tui/icons/svg"

# (类别, Feather 文件名, TUI 语义纯色, 标签, 原始几何)
FEATHER = {
    "output": (
        "message-square", TUI_HEX["output"], "output · 模型输出",
        '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'),
    "thinking": (
        "cpu", TUI_HEX["thinking"], "thinking · 思考/推理",
        '<rect x="4" y="4" width="16" height="16" rx="2" ry="2"/>'
        '<rect x="9" y="9" width="6" height="6"/>'
        '<line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/>'
        '<line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/>'
        '<line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/>'
        '<line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/>'),
    "tool": (
        "tool", TUI_HEX["tool"], "tool · 调用工具",
        '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>'),
    "search": (
        "globe", TUI_HEX["search"], "search · 联网搜索",
        '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/>'
        '<path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>'),
}

HEAD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        'width="24" height="24" fill="none" stroke="{color}" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round" role="img" '
        'aria-label="{label}">\n'
        '  <title>TUAN {kind} · 线条动态 (base: Feather / MIT)</title>\n'
        '  <desc>Base geometry from Feather icons (MIT, Cole Bemis), '
        'https://github.com/feathericons/feather. Animation authored by TUAN: '
        'SMIL stroke-dashoffset draw-on, opacity pulses, rotate sway and clipped '
        'scan lines. Single stroke color, fill=none. '
        'Terminal counterpart: {kind} Braille frames in icons/terminal.py.</desc>\n')

# ---- 自配动画 (与 scripts/icons-animated-gif.py 同源相位) ----
# 流动描边: dasharray 取 "1.25L 0.25L" (L≈路径长度), dashoffset 线性
# 0 → -1.5L 循环。首帧整条实线; 之后仅一段 0.25L 的缺口沿路径匀速行进,
# 轮廓始终 80% 以上可见 —— 既连贯流动又不出现"残缺半截图标"。
# 周期 2.4s, 与 1.6s / 2.4s 的相位在 4.8s 处闭合 (2.4x2 = 1.6x3 = 4.8)。

ANIM = {
    # 输出: 气泡描边循环绘制 + 三条文字行依次长出 (逐行输出)
    "output": '''
  <g>
    <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"
          stroke-dasharray="120 24" stroke-dashoffset="0">
      <animate attributeName="stroke-dashoffset" values="0;-144"
               dur="2.4s" repeatCount="indefinite"/>
    </path>
    <line x1="7" y1="8.5" x2="16" y2="8.5" stroke-dasharray="12 3" stroke-dashoffset="0">
      <animate attributeName="stroke-dashoffset" values="0;-15"
               dur="2.4s" repeatCount="indefinite"/>
    </line>
    <line x1="7" y1="12" x2="14" y2="12" stroke-dasharray="9 2" stroke-dashoffset="-2">
      <animate attributeName="stroke-dashoffset" values="-2;-13"
               dur="2.4s" repeatCount="indefinite"/>
    </line>
    <line x1="7" y1="15.5" x2="12" y2="15.5" stroke-dasharray="7 2" stroke-dashoffset="-5">
      <animate attributeName="stroke-dashoffset" values="-5;-14"
               dur="2.4s" repeatCount="indefinite"/>
    </line>
  </g>''',

    # 思考: CPU 外框描边 + 核心呼吸 + 8 条引脚按四相位错开脉冲 (信号流)
    "thinking": '''
  <g>
    <rect x="4" y="4" width="16" height="16" rx="2" ry="2"
          stroke-dasharray="80 16" stroke-dashoffset="0">
      <animate attributeName="stroke-dashoffset" values="0;-96"
               dur="2.4s" repeatCount="indefinite"/>
    </rect>
    <rect x="9" y="9" width="6" height="6">
      <animate attributeName="opacity" values="0.35;1;0.35" dur="1.6s"
               repeatCount="indefinite"/>
    </rect>
    <g opacity="0.4">
      <animate attributeName="opacity" values="0.35;1;0.35" dur="1.6s"
               repeatCount="indefinite"/>
      <line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/>
    </g>
    <g opacity="0.4">
      <animate attributeName="opacity" values="0.35;1;0.35" dur="1.6s"
               begin="-0.4s" repeatCount="indefinite"/>
      <line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/>
    </g>
    <g opacity="0.4">
      <animate attributeName="opacity" values="0.35;1;0.35" dur="1.6s"
               begin="-0.8s" repeatCount="indefinite"/>
      <line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/>
    </g>
    <g opacity="0.4">
      <animate attributeName="opacity" values="0.35;1;0.35" dur="1.6s"
               begin="-1.2s" repeatCount="indefinite"/>
      <line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/>
    </g>
  </g>''',

    # 工具: 扳手描边绘制 + 缓动左右摆动 (拧动)
    "tool": '''
  <g>
    <animateTransform attributeName="transform" type="rotate"
                      values="-7 12 12;7 12 12;-7 12 12" dur="2.4s"
                      calcMode="spline"
                      keySplines="0.45 0 0.55 1;0.45 0 0.55 1"
                      repeatCount="indefinite"/>
    <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"
          stroke-dasharray="75 15" stroke-dashoffset="0">
      <animate attributeName="stroke-dashoffset" values="0;-90"
               dur="2.4s" repeatCount="indefinite"/>
    </path>
  </g>''',

    # 联网: 地球外圈扫描 + 经线左右扫动 + 纬线扫描线上下扫 (均在圆形裁剪内)
    "search": '''
  <defs>
    <clipPath id="globe-line-clip"><circle cx="12" cy="12" r="10"/></clipPath>
  </defs>
  <circle cx="12" cy="12" r="10" stroke-dasharray="79 16" stroke-dashoffset="0">
    <animate attributeName="stroke-dashoffset" values="0;-95"
             dur="2.4s" repeatCount="indefinite"/>
  </circle>
  <line x1="2" y1="12" x2="22" y2="12"/>
  <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>
  <g clip-path="url(#globe-line-clip)" opacity="0.75">
    <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10">
      <animateTransform attributeName="transform" type="translate"
                        values="-3.5 0;3.5 0;-3.5 0" dur="2.4s"
                        calcMode="spline"
                        keySplines="0.45 0 0.55 1;0.45 0 0.55 1"
                        repeatCount="indefinite"/>
    </path>
    <line x1="2" y1="4" x2="22" y2="4" opacity="0.5">
      <animate attributeName="y1" values="4;20;4" dur="2.4s"
               calcMode="spline"
               keySplines="0.45 0 0.55 1;0.45 0 0.55 1"
               repeatCount="indefinite"/>
      <animate attributeName="y2" values="4;20;4" dur="2.4s"
               calcMode="spline"
               keySplines="0.45 0 0.55 1;0.45 0 0.55 1"
               repeatCount="indefinite"/>
    </line>
  </g>''',
}


def build(kind: str) -> str:
    _fn, color, label, _geom = FEATHER[kind]
    return (HEAD.format(color=color, label=label, kind=kind)
            + ANIM[kind].strip("\n") + "\n</svg>\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for kind in FEATHER:
        p = out / f"{kind}.svg"
        p.write_text(build(kind), encoding="utf-8")
        print("wrote", p, len(p.read_bytes()), "bytes")


if __name__ == "__main__":
    main()
