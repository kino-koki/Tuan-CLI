#!/usr/bin/env python3
"""把 Feather (MIT) 原始线条图标装配成 TUAN 四类「自配 SMIL 动画」SVG。

来源: https://github.com/feathericons/feather (MIT, Cole Bemis)
原始几何逐字保留; 只做以下修改:
  - stroke="currentColor" → TUI 语义色板单一纯色 (保持 fill="none" 线条样式)
  - 加 <title>/<desc>/role/aria-label
  - 加自配 SMIL 动画 (描边流动 / DeepSeek 点阵环 / 摆动 / 扫描 / 逐行输出)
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
        'SMIL stroke-dashoffset flow, DeepSeek-style 8-cell dot-ring (1s, '
        '125ms/cell, opacity 1/.6/.35/.15), rotate sway and clipped scan lines. '
        'Single stroke color, fill=none. '
        'Terminal counterpart: {kind} Braille frames in icons/terminal.py.</desc>\n')

# ---- 自配动画 (与 scripts/icons-animated-gif.py 同源相位) ----
# 流动描边: dasharray 取 "1.25L 0.25L" (L≈路径长度), dashoffset 线性
# 0 → -1.5L 循环。首帧整条实线; 之后仅一段 0.25L 的缺口沿路径匀速行进,
# 轮廓始终 80% 以上可见 —— 既连贯流动又不出现"残缺半截图标"。
# 周期 2.4s; thinking 另用 DeepSeek 官方点阵环 1s 周期 (8 格 x 125ms),
# 二者在 12s 处闭合 (2.4x5 = 1x12 = 12), GIF 用 96 帧 x 125ms 表达。

# ---- DeepSeek 官方「运行中」点阵环规格 (参考 @deepseek-ai/dsh-client-ui-primitives) ----
# 官方 StateDot 在 state=ongoing 时是 10x10 点阵: 8 个 2x2 方块围成一圈,
#   坐标 [[0,0],[4,0],[8,0],[8,4],[8,8],[4,8],[0,8],[0,4]];
#   每格 animation-delay = (i - 8) * 125ms, 周期 1s (8 格刚好一圈);
#   静止 opacity .15, 关键帧 1 / .6 / .35 / .15 (每档 12.5% = 125ms)。
# 这里把 Feather cpu.svg 的 8 条引脚按顺时针映射成这 8 格 (几何逐字保留),
# 用 SMIL calcMode=discrete + 负 begin 精确复刻「一圈亮点带渐隐尾巴绕行」。
# 颜色仍用 TUI 语义纯色 (plan), 不引入 DeepSeek 品牌蓝 —— 线稿只给 TUI 设计。
DS_LEVELS = (1, .6, .35, .15, .15, .15, .15, .15)
DS_PINS = (
    '<line x1="9" y1="1" x2="9" y2="4"/>',    # 0 上左
    '<line x1="15" y1="1" x2="15" y2="4"/>',  # 1 上右
    '<line x1="20" y1="9" x2="23" y2="9"/>',  # 2 右上
    '<line x1="20" y1="14" x2="23" y2="14"/>',# 3 右下
    '<line x1="15" y1="20" x2="15" y2="23"/>',# 4 下右
    '<line x1="9" y1="20" x2="9" y2="23"/>',  # 5 下左
    '<line x1="1" y1="14" x2="4" y2="14"/>',  # 6 左下
    '<line x1="1" y1="9" x2="4" y2="9"/>',    # 7 左上
)


def ds_dot(i: int, t: float) -> float:
    """官方规格在时刻 t 的格 i 亮度 (与 GIF 生成器同源)。

    格 i 已运行 (8-i)*125ms; 周期 1000ms 分 8 档、每档 125ms。
    按 1ms 整数单位取模, 避免循环边界浮点误差。
    """
    step = (round(t * 1000 + (8 - i) * 125) // 125) % 8
    return DS_LEVELS[step]


def ds_pin_groups() -> str:
    """生成 8 个带 SMIL 的引脚分组 (确定性字符串, 供 build() 复现)。"""
    levels = ";".join(str(x) for x in DS_LEVELS)
    out = []
    for i, line in enumerate(DS_PINS):
        begin = f"-{(8 - i) * 0.125:g}s"
        out.append(
            f'    <g opacity="0.15">\n'
            f'      <animate attributeName="opacity" calcMode="discrete"\n'
            f'               values="{levels}" dur="1s" begin="{begin}"\n'
            f'               repeatCount="indefinite"/>\n'
            f'      {line}\n'
            f'    </g>')
    return "\n".join(out)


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

    # 思考: DeepSeek 官方点阵环 (8 格 x 125ms, 1s 一圈) + CPU 外框流动描边
    "thinking": f'''
  <g>
    <rect x="4" y="4" width="16" height="16" rx="2" ry="2"
          stroke-dasharray="80 16" stroke-dashoffset="0">
      <animate attributeName="stroke-dashoffset" values="0;-96"
               dur="2.4s" repeatCount="indefinite"/>
    </rect>
    <rect x="9" y="9" width="6" height="6"/>
{ds_pin_groups()}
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
