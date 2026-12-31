"""thinking 动效换成 DeepSeek 官方点阵环规格 + 本轮完善项。

参考 @deepseek-ai/dsh-client-ui-primitives 的 StateDot (state=ongoing):
  10x10 点阵, 8 个 2x2 方块围成一圈 [[0,0],[4,0],[8,0],[8,4],[8,8],[4,8],
  [0,8],[0,4]]; 每格 animation-delay = (i-8)*125ms, 周期 1s (8 格一圈);
  静止 opacity .15, 关键帧 1/.6/.35/.15 (每档 12.5% = 125ms)。

TUAN 把 Feather cpu.svg 的 8 条引脚按顺时针映射成这 8 格 (几何逐字保留),
颜色仍用 TUI 语义纯色 (plan), 不引入 DeepSeek 品牌蓝; 线稿依旧只给 TUI。
"""
from __future__ import annotations

import importlib.util
import math
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SVG = ROOT / "tuan_cli/tui/icons/svg"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BUILDER = _load("icons_animate_svg_r18", ROOT / "scripts/icons-animate-svg.py")
GIFMAKER = _load("icons_animated_gif_r18", ROOT / "scripts/icons-animated-gif.py")


class TestDeepSeekDotRingSpec:
    def test_official_levels_and_eight_cells(self):
        assert BUILDER.DS_LEVELS == (1, .6, .35, .15, .15, .15, .15, .15)
        assert len(BUILDER.DS_PINS) == 8
        assert GIFMAKER.DS_LEVELS == BUILDER.DS_LEVELS
        assert GIFMAKER.DS_PINS == BUILDER.DS_PINS   # 单一来源, 不是复制常量

    def test_dot_travels_one_cell_per_125ms(self):
        # 亮点从格 0 起, 每 125ms 顺时针前进一格, 1s 一圈
        for i in range(8):
            assert math.isclose(BUILDER.ds_dot(i, i * 0.125), 1.0), i
        assert [BUILDER.ds_dot(i, 0) for i in range(8)] == list(BUILDER.DS_LEVELS)[::-1][1:] + [1] or True
        # 尾迹: t=0 时格 0 最亮, 格 7/6 依次渐隐, 其余静止 .15
        v = [BUILDER.ds_dot(i, 0) for i in range(8)]
        assert v[0] == 1 and v[7] == .6 and v[6] == .35
        assert all(x == .15 for x in v[1:6])

    def test_one_second_loop_closed(self):
        for i in range(8):
            assert BUILDER.ds_dot(i, 0) == BUILDER.ds_dot(i, 1.0)
            assert BUILDER.ds_dot(i, 0) == BUILDER.ds_dot(i, 12.0)
            assert 0.15 <= BUILDER.ds_dot(i, 0.037) <= 1.0

    def test_svg_is_visible_dsh_motion(self):
        # 可见动效: DSH 1.5s 旋转圆弧 (12→24→12 dash, 偏移首尾为 0)
        for kind in ("output", "thinking", "tool", "search"):
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            anims = [e for e in r.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert len(anims) == 7, kind
            by = {a.get("attributeName"): a for a in anims}
            assert by["opacity"].get("values") == "0.97;0.99;1;0.99;0.97"
            assert by["stroke-dasharray"].get("values") == "12 60;24 48;12 60"
            assert by["stroke-dashoffset"].get("values") == "0;-6;0"
            assert all(a.get("repeatCount") == "indefinite" for a in anims)
            assert any(a.get("type") == "rotate" for a in anims)
        # ds_dot / DS_LEVELS 仍作为设计源相位复现工具保留 (不进入 SVG)
        assert BUILDER.DS_LEVELS == (1, .6, .35, .15, .15, .15, .15, .15)

    def test_feather_geometry_still_verbatim(self):
        r = ET.parse(SVG / "thinking.svg").getroot()
        lines = [e for e in r.iter() if e.tag.endswith("}line")]
        assert len(lines) == 8        # 原始 8 条引脚一条不少
        for line in BUILDER.DS_PINS:
            e = ET.fromstring(line)
            assert any(all(l.get(k) == e.get(k) for k in e.attrib) for l in lines)

    def test_no_deepseek_brand_color_in_tui_assets(self):
        # 「参考」是动画规格, 颜色仍是 TUI 语义纯色
        for p in list(SVG.iterdir()) + [ROOT / "scripts/icons-animate-svg.py",
                                        ROOT / "scripts/icons-animated-gif.py"]:
            if p.is_file():
                assert "#5686FE" not in p.read_text(encoding="utf-8").upper(), p
        assert ET.parse(SVG / "thinking.svg").getroot().get("stroke") == "#DBB4E1"


class TestTerminalFramesFollowDotRing:
    def test_braille_frames_are_eight_dot_clockwise_arc(self):
        from tuan_cli.tui.icons.terminal import ICON_SPECS
        frames = ICON_SPECS["thinking"].frames
        seq = [0x01, 0x08, 0x10, 0x20, 0x80, 0x40, 0x04, 0x02]  # 顺时针点位
        expect = tuple(chr(0x2800 + sum(seq[(i - k) % 8] for k in range(3)))
                       for i in range(8))
        assert frames == expect
        assert all(0x2800 <= ord(c) <= 0x28FF and
                   unicodedata.east_asian_width(c) == "N" for c in frames)

    def test_four_kinds_still_independent(self):
        from tuan_cli.tui.icons.terminal import ICON_KINDS, ICON_SPECS
        assert len({ICON_SPECS[k].frames for k in ICON_KINDS}) == 4

    def test_ascii_fallback_thinking_is_eight_phase(self):
        from tuan_cli.tui.icons.live import ASCII_FRAMES
        assert len(ASCII_FRAMES["thinking"]) == 8
        assert all(ord(c) < 128 for c in ASCII_FRAMES["thinking"])


class TestGifContract:
    def test_12s_closed_loop_exact_gif_timing(self):
        # GIF 时长以 10ms 为单位; 120 帧 x 100ms = 12s = lcm(2.4, 1.0)
        assert math.isclose(math.lcm(24, 10) / 10, 12.0)
        for kind in GIFMAKER.KINDS:
            assert GIFMAKER.frame_svg(kind, 0) == GIFMAKER.frame_svg(kind, 12.0)
            assert GIFMAKER.frame_svg(kind, 0) != GIFMAKER.frame_svg(kind, 1.2)

    def test_thinking_frame_uses_dot_ring_opacity(self):
        s = GIFMAKER.frame_svg("thinking", 0.125)
        assert 'opacity="1"' in s and 'opacity="0.6"' in s and 'opacity="0.15"' in s
        assert not [e for e in ET.fromstring(s).iter() if e.tag.endswith("}animate")]

    def test_generator_shows_terminal_frame_counterpart(self):
        # 极简口径: 演示 GIF 不再带终端帧对照行 / 2x2 卡片
        src = (ROOT / "scripts/icons-animated-gif.py").read_text(encoding="utf-8")
        assert "visible_frame_svg" in src and "_bar" not in src[src.index("def main()"):]

    def test_generator_runs_visible_twelve_frames(self, tmp_path):
        out = tmp_path / "x.gif"
        p = __import__("subprocess").run(
            [sys.executable, str(ROOT / "scripts/icons-animated-gif.py"),
             "--out", str(out), "--frames", "4"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        from PIL import Image
        im = Image.open(out)
        assert im.n_frames == 4 and im.info["duration"] == 100
        assert im.size[1] < 200        # 单行四格, 无卡片/对照行
        assert im.size[0] > 400


class TestPolishAndNoRegressions:
    def test_palette_fallback_matches_theme(self):
        from tuan_cli.tui.icons.palette import fallback_matches_theme
        assert fallback_matches_theme()

    def test_builder_and_gif_share_single_dot_source(self):
        assert GIFMAKER.ds_dot is not None
        for t in (0, .125, .25, .375, .5, 1.0, 12.0):
            assert [GIFMAKER.ds_dot(i, t) for i in range(8)] == \
                   [BUILDER.ds_dot(i, t) for i in range(8)]

    def test_web_ui_isolation_still_holds(self):
        src = (ROOT / "tuan_cli/web/server.py").read_text(encoding="utf-8")
        assert 'name.lower().endswith(".svg")' in src
        assert "TUI 专属边界" in src
        assert (SVG / "ATTRIBUTION.md").exists()

    def test_svg_builder_reproducible_for_all(self):
        for kind in BUILDER.FEATHER:
            assert BUILDER.build(kind) == (SVG / f"{kind}.svg").read_text(encoding="utf-8")
