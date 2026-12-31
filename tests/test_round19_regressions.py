"""四类图标全部换成 TUI 图标层低饱和和谐色 (不鲜艳、明度接近)。

用户要求: 继续全部换为 TUI 的配色, 不要鲜艳的颜色, 和谐即可。
实现: common.py::_mute_icon() 把 TUI 语义色与正文灰混合降饱和, 作为
_STYLE_DICT 的 icon* 键; palette.py 仍是唯一读取点。
"""
from __future__ import annotations

import importlib.util
import math
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SVG = ROOT / "tuan_cli/tui/icons/svg"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BUILDER = _load("icons_animate_svg_r19", ROOT / "scripts/icons-animate-svg.py")
GIFMAKER = _load("icons_animated_gif_r19", ROOT / "scripts/icons-animated-gif.py")


def rgb_of(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def lum(h: str) -> float:
    r, g, b = rgb_of(h)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def chroma(h: str) -> float:
    c = rgb_of(h)
    return max(c) - min(c)


class TestTuiIconLayerTones:
    def test_derived_from_tui_semantic_and_text(self):
        from tuan_cli.tui.common import _ICON_TONES, _STYLE_DICT, _mute_icon
        assert _mute_icon("#63A8F8") == "#ACC5E1"
        assert _ICON_TONES == {
            "iconoutput": "#ACC5E1", "iconthinking": "#DBB4E1",
            "icontool": "#D9C8A1", "iconsearch": "#B6D4BD"}
        for k, v in _ICON_TONES.items():
            assert _STYLE_DICT[k] == v

    def test_not_vivid_low_chroma(self):
        """明度接近 + 低色度 = 和谐不鲜艳 (旧强调色 chroma≈0.5)。"""
        from tuan_cli.tui.icons.palette import TUI_HEX
        ls = [lum(v) for v in TUI_HEX.values()]
        assert max(ls) - min(ls) < 0.08, ls
        for k, v in TUI_HEX.items():
            assert chroma(v) < 0.22, (k, v, chroma(v))
            assert 0.65 < lum(v) < 0.90, (k, v, lum(v))
        # 对比: 旧高饱和色确实更艳
        assert chroma("#E879F9") > 0.45

    def test_no_vivid_semantic_hex_in_icon_assets(self):
        vivid = ("#63A8F8", "#E879F9", "#E3B341", "#7ED492")
        paths = list(SVG.iterdir()) + [
            ROOT / "tuan_cli/tui/icons/palette.py",
            ROOT / "tuan_cli/tui/icons/live.py",
            ROOT / "tuan_cli/tui/icons/terminal.py",
            ROOT / "scripts/icons-animate-svg.py",
            ROOT / "scripts/icons-animated-gif.py"]
        # 只检查生效资产 (SVG / .py); ATTRIBUTION 等文档会列出旧色作对照说明
        for p in paths:
            if p.is_file() and p.suffix in (".svg", ".py"):
                t = p.read_text(encoding="utf-8").upper()
                assert not any(v in t for v in vivid), p

    def test_palette_is_single_source_for_all_consumers(self):
        from tuan_cli.tui.icons.palette import (
            STYLE_CLASS_FOR_KIND, TUI_HEX, TUI_RGB, fallback_matches_theme, rgb)
        from tuan_cli.tui.icons.live import PALETTE
        from tuan_cli.tui.icons.terminal import ICON_SPECS
        assert fallback_matches_theme()
        assert dict(PALETTE) == TUI_RGB
        assert dict(GIFMAKER.COLORS) == TUI_HEX
        for kind, cls in STYLE_CLASS_FOR_KIND.items():
            assert ICON_SPECS[kind].style == "class:" + cls
            assert TUI_RGB[kind] == rgb(TUI_HEX[kind])
        for kind in TUI_HEX:
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            assert r.get("stroke") == TUI_HEX[kind]
            assert {e.get("stroke") for e in r.iter() if e.get("stroke")} == {TUI_HEX[kind]}
            assert r.get("fill") == "none"


class TestLowColorCapabilityFallback:
    def test_16_color_is_uniform_muted_white(self):
        from tuan_cli.tui.icons.live import _BASIC, colorize, detect_capabilities
        assert set(_BASIC.values()) == {37}
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "16"}, is_tty=True)
        assert colorize("X", "output", cap) == "\x1b[37mX\x1b[0m"
        assert colorize("X", "thinking", cap) == "\x1b[37mX\x1b[0m"

    def test_truecolor_uses_derived_rgb(self):
        from tuan_cli.tui.icons.live import colorize, detect_capabilities
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        # 微呼吸 step 0 (最暗一级), 与 palette.TUI_BREATH_RGB 同源
        assert colorize("X", "output", cap) == "\x1b[38;2;167;191;218mX\x1b[0m"
        assert colorize("X", "tool", cap) == "\x1b[38;2;210;194;156mX\x1b[0m"
        assert colorize("X", "output", cap, 2) == "\x1b[38;2;172;197;225mX\x1b[0m"

    def test_256_color_stays_muted(self):
        from tuan_cli.tui.icons.live import _xterm256
        from tuan_cli.tui.icons.palette import TUI_RGB
        # xterm256 近似不落回鲜艳基本色 (16 以下或高亮 8-15)
        for v in TUI_RGB.values():
            assert _xterm256(v) >= 16


class TestNoRegressions:
    def test_four_kinds_still_independent(self):
        from tuan_cli.tui.icons.terminal import ICON_KINDS, ICON_SPECS
        assert len({ICON_SPECS[k].frames for k in ICON_KINDS}) == 4
        assert len({ICON_SPECS[k].style for k in ICON_KINDS}) == 4
        assert all(unicodedata.east_asian_width(c) == "N"
                   for k in ICON_KINDS for c in ICON_SPECS[k].frames)

    def test_deepseek_dot_ring_and_12s_loop_intact(self):
        assert GIFMAKER.frame_svg("thinking", 0) == GIFMAKER.frame_svg("thinking", 12.0)
        assert BUILDER.DS_LEVELS == (1, .6, .35, .15, .15, .15, .15, .15)
        assert math.isclose(math.lcm(24, 10) / 10, 12.0)
        for kind in GIFMAKER.KINDS:
            assert BUILDER.build(kind) == (SVG / f"{kind}.svg").read_text(encoding="utf-8")

    def test_gif_labels_use_tone_names(self):
        assert GIFMAKER.LABELS == {"output": "输出 · 雾蓝", "thinking": "思考 · 灰紫",
                                  "tool": "工具 · 米沙", "search": "联网 · 灰绿"}

    def test_web_ui_isolation_and_docs_scope(self):
        src = (ROOT / "tuan_cli/web/server.py").read_text(encoding="utf-8")
        assert 'name.lower().endswith(".svg")' in src
        att = (SVG / "ATTRIBUTION.md").read_text(encoding="utf-8")
        assert "适用范围：仅 TUI，Web UI 不展现" in att
        assert "iconoutput/iconthinking/icontool/iconsearch" in att
        for rel in ("docs/TUI_ICONS_LINE.md", "docs/TUI_ICONS_LIVE.md",
                    "docs/TUI_ICONS_AND_LAYOUT.md"):
            t = (ROOT / rel).read_text(encoding="utf-8")
            assert "TUI" in t and ("Web UI 不展现" in t or "不进 Web UI" in t)
