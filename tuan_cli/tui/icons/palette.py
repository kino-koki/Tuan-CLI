"""TUI 图标的**单一色源** —— 从 ``tuan_cli.tui.common._STYLE_DICT`` 取值。

四类图标用的颜色不是 Web 工作台色板, 也不是 TUI 的高饱和强调色,
而是 TUI 主题内派生的**低饱和图标层** (语义色与正文灰混合, 明度接近、
彼此和谐): ``ICON_SPECS[kind].style`` 是 ``class:iconoutput`` /
``class:iconthinking`` / ``class:icontool`` / ``class:iconsearch``,
这里把它们解析成真实 hex 与 RGB, 并派生 4 级微呼吸亮度级
(``_STYLE_DICT`` 的 ``icon*0..3`` 键, 由 TUI 主题生成), 供三处消费且只允许
这一处定义:

  - ``svg/*.svg`` 的单一 ``stroke`` (线条设计源, TUI 专属);
  - ``live.py`` 的 ``PALETTE`` (独立终端动画的 truecolor/256 序列);
  - ``scripts/icons-animated-gif.py`` (GIF 演示, 深底 TUI 观感)。

这样 SVG 与终端帧、GIF 演示不会出现"两套颜色", 且换 TUI 主题时只改
``common.py`` 一处。``common.py`` 只用标准库 + 优雅降级, 本模块同样不引入
第三方依赖 (import 失败时回退到内置常量, 保证脚本/CI 可用)。
"""
from __future__ import annotations

from typing import Dict, Tuple

__all__ = [
    "TUI_HEX", "TUI_RGB", "TUI_BG", "TUI_CARD", "TUI_TEXT", "TUI_BORDER",
    "STYLE_CLASS_FOR_KIND", "hex_for_style", "rgb", "fallback_matches_theme",
    "TUI_BREATH_HEX", "TUI_BREATH_RGB", "BREATH_STEPS",
]

#: 深底 (ROOT STYLE 的 ``""`` 项), TUI 的整体观感底色
TUI_BG = "#1E1E1E"
TUI_CARD = "#262626"     # 略抬一层的卡片/浮层底 (GIF 演示用)
TUI_TEXT = "#D4D4D4"     # 正文浅灰
TUI_BORDER = "#3A3A3A"   # 极细线

#: ICON_SPECS 的样式 class → TUI 图标层低饱和色 (与 _STYLE_DICT 同名键对应)
#: 这些键由 common.py::_mute_icon() 从 TUI 语义色 + 正文灰降饱和派生,
#: 明度接近、彼此和谐, 不再用高饱和强调色。
STYLE_CLASS_FOR_KIND: Dict[str, str] = {
    "output": "iconoutput",
    "thinking": "iconthinking",
    "tool": "icontool",
    "search": "iconsearch",
}

# 回退常量: common.py 暂不可导入时 (例如独立拷贝脚本运行) 仍得到同一组柔和色,
# 数值必须与 common.py 的 _ICON_TONES 保持一致 (fallback_matches_theme 自检)。
_FALLBACK: Dict[str, str] = {
    "iconoutput": "#ACC5E1",
    "iconthinking": "#DBB4E1",
    "icontool": "#D9C8A1",
    "iconsearch": "#B6D4BD",
}


def _style_dict() -> Dict[str, str]:
    try:
        from ..common import _STYLE_DICT  # type: ignore[import-not-found]
        return dict(_STYLE_DICT)
    except Exception:  # noqa: BLE001 - 降级不阻断图标生成
        return {}


def hex_for_style(style: str) -> str:
    """把 ``class:primary`` 这类样式名解析成 TUI 主题 hex。"""
    key = style.split(":", 1)[-1] if ":" in style else style
    return _style_dict().get(key) or _FALLBACK.get(key, "#ACC5E1")


def rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


TUI_HEX: Dict[str, str] = {
    kind: hex_for_style("class:" + cls)
    for kind, cls in STYLE_CLASS_FOR_KIND.items()
}
TUI_RGB: Dict[str, Tuple[int, int, int]] = {
    kind: rgb(c) for kind, c in TUI_HEX.items()
}


def fallback_matches_theme() -> bool:
    """自检: 回退常量是否与 TUI 主题 _STYLE_DICT 完全一致。

    独立拷贝脚本 / common.py 暂不可导入时会用 _FALLBACK; 若主题换色而
    回退没跟上, 终端动画与 SVG 会出现两套颜色。供 CI 与诊断显式调用,
    不在 import 时执行 (零启动开销、不改变降级行为)。
    """
    style = _style_dict()
    if not style:
        return True      # 无法导入时无从比对, 不算漂移
    return all(style.get(cls) == color for cls, color in _FALLBACK.items())


try:
    from ..common import BREATH_STEPS  # TUI 主题内的亮度级数
except Exception:  # noqa: BLE001
    BREATH_STEPS = 4

_STYLE = _style_dict()

#: 微呼吸亮度级 (单一来源: 直接读 _STYLE_DICT 的 icon* 派生键)。
#: TUI 上屏字形恒定, 只有这些 RGB 在 ±3% 内极缓起伏。
TUI_BREATH_HEX: Dict[str, Tuple[str, ...]] = {
    kind: tuple(_STYLE.get(f"{cls}{i}") or TUI_HEX[kind]
                for i in range(BREATH_STEPS))
    for kind, cls in STYLE_CLASS_FOR_KIND.items()
}
TUI_BREATH_RGB: Dict[str, Tuple[Tuple[int, int, int], ...]] = {
    kind: tuple(rgb(h) for h in hs)
    for kind, hs in TUI_BREATH_HEX.items()
}
