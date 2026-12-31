"""Tuan TUI 活动图标: SVG 设计源 + 终端帧实现。

``svg/`` 下四类独立动态 SVG (SMIL 动画), ``terminal.py`` 提供与之同源、
能在任意终端正常显示的 Braille 帧序列与类别判定。二者是同一套图标的两种
呈现形态 —— 终端不渲染矢量图, 故运行时走字符帧; SVG 用于文档/网页/设计稿。
"""
from .terminal import (  # noqa: F401
    FRAME_COUNT, ICON_KINDS, ICON_SPECS, IconSpec, SEARCH_KEYWORDS,
    describe_icons, detect_activity, glyph, icon_frame, icon_fragment, svg_path,
)

__all__ = [
    "ICON_KINDS", "ICON_SPECS", "FRAME_COUNT", "IconSpec", "SEARCH_KEYWORDS",
    "glyph", "icon_frame", "icon_fragment", "detect_activity", "svg_path",
    "describe_icons",
]
