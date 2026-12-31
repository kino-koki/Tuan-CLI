#!/usr/bin/env python3
"""把 Feather (MIT) 原始线条图标装配成 TUAN 四类「自配 SMIL 动画」SVG。

来源: https://github.com/feathericons/feather (MIT, Cole Bemis)
原始几何逐字保留; 只做以下修改:
  - stroke="currentColor" → TUI 语义色板单一纯色 (保持 fill="none" 线条样式)
  - 加 <title>/<desc>/role/aria-label
  - 加自配 SMIL 动画: **极简微动** (opacity ±3% 起伏 + 0.35 单位位移)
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
        'SMIL micro-motion: an opacity triangle wave (0.97/0.99/1/0.99) plus '
        'a 0.35-unit translate sway (2.88s), both on the whole group; geometry '
        'shifts less than one stroke width. '
        'Single muted TUI stroke color, fill=none. '
        'Terminal counterpart: {kind} Braille frames in icons/terminal.py.</desc>\n')

# ---- 自配动画 (与 scripts/icons-animated-gif.py 同源相位) ----
# 流动描边: dasharray 取 "1.25L 0.25L" (L≈路径长度), dashoffset 线性
# 0 → -1.5L 循环。首帧整条实线; 之后仅一段 0.25L 的缺口沿路径匀速行进,
# 轮廓始终 80% 以上可见 —— 既连贯流动又不出现"残缺半截图标"。
# 极简口径: 几何只做 0.35 单位极轻位移 (viewBox 24 的 1.5%, 小于线宽 2),
# 加一组 4 级亮度三角波; 同为 2.88s 一轮。无流动描边 / 点阵环 / 摆动 /
# 扫描 / 活动条 —— 轻微地会动, 但不表演。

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


# ---- 极简微呼吸 (与 TUI 的 BREATH_MULTIPLIERS / BREATH_STEPS 同源) ----
# 只包一层 <g> 做 opacity 三角波; Feather 几何逐字放在里面, 不做任何变换。
BREATH_VALUES = "0.97;0.99;1;0.99;0.97"
BREATH_DUR = "2.88s"
#: 极轻位移: 0.35/24 ≈ 1.5% 图标尺寸, 小于线宽 2; 2 相位与终端单点微动同节奏
MICRO_SHIFT = "0.35"
SWAY_VALUES = f"0 0;{MICRO_SHIFT} 0;0 0"


def breath_anim(geom: str) -> str:
    return (
        f'  <g opacity="0.97">\n'
        f'    <animate attributeName="opacity" values="{BREATH_VALUES}"\n'
        f'             dur="{BREATH_DUR}" repeatCount="indefinite"/>\n'
        f'    <animateTransform attributeName="transform" type="translate"\n'
        f'                      values="{SWAY_VALUES}" dur="{BREATH_DUR}"\n'
        f'                      calcMode="spline"\n'
        f'                      keySplines="0.45 0 0.55 1;0.45 0 0.55 1"\n'
        f'                      repeatCount="indefinite"/>\n'
        f'    {geom}\n'
        f'  </g>')


ANIM = {kind: breath_anim(rec[3]) for kind, rec in FEATHER.items()}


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
