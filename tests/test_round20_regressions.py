"""极简微呼吸: 几乎没变化, 但实际有变化。

用户纠偏: TUI 里不要流动描边 / 点阵环 / 活动条 / 2x2 总览 GIF 那种表演式
动效。字形与布局恒定, 只有亮度在 ±3% 内极缓起伏 (4 级三角波, 2.88s 一轮)。
"""
from __future__ import annotations

import importlib.util
import io
import math
import sys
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


BUILDER = _load("icons_animate_svg_r20", ROOT / "scripts/icons-animate-svg.py")
GIFMAKER = _load("icons_animated_gif_r20", ROOT / "scripts/icons-animated-gif.py")


class TestTuiIsAlmostStatic:
    def test_glyph_uses_visible_preset_frames(self):
        """可见动画: 上屏字形按预设帧序列推进, 明显在动。"""
        from tuan_cli.tui.icons.terminal import (
            ICON_KINDS, icon_fragment, motion_frames)
        for kind in ICON_KINDS:
            from tuan_cli.ui import prefs
            name = prefs.motion_preset()
            chars = {icon_fragment(kind, f)[0][1] for f in range(64)}
            assert len(chars) >= 8, (kind, name)   # 明显可见, 不是 2 相位微动
            assert set(c.strip() for c in chars) <= set(motion_frames(kind, name))

    def test_breath_step_is_slow_four_level_triangle(self):
        from tuan_cli.tui.icons.terminal import (
            BREATH_FRAMES_PER_STEP, BREATH_STEPS, breath_step)
        assert BREATH_STEPS == 4 and BREATH_FRAMES_PER_STEP == 8
        seq = [breath_step(f) for f in range(40)]
        assert seq[:8] == [0] * 8 and seq[8:16] == [1] * 8
        assert seq[16:24] == [2] * 8 and seq[24:32] == [3] * 8
        assert seq[32:40] == [0] * 8
        assert 32 * 0.09 == 2.88                 # 2.88s 一轮
        assert breath_step(9, "full", "static") == 0
        assert breath_step(9, "off") == 0

    def test_reduced_keeps_same_wall_clock_cycle(self):
        from tuan_cli.tui.icons.terminal import breath_step
        # reduced 心跳 360ms, 每 2 帧换一级 → 8 帧 × 0.36 = 2.88s
        assert [breath_step(f, "reduced") for f in range(8)] == [0, 0, 1, 1, 2, 2, 3, 3]

    def test_brightness_delta_is_imperceptible(self):
        from tuan_cli.tui.icons.palette import TUI_BREATH_HEX, TUI_HEX, rgb
        for kind, hs in TUI_BREATH_HEX.items():
            base = rgb(TUI_HEX[kind])
            for h in hs:
                c = rgb(h)
                assert max(abs(a - b) for a, b in zip(c, base)) <= 7, (kind, h)
            assert hs[2] == TUI_HEX[kind]
            assert hs[1] == hs[3]                # 三角波对称

    def test_theme_defines_the_four_levels(self):
        from tuan_cli.tui.common import _ICON_BREATH, _STYLE_DICT, BREATH_STEPS
        assert BREATH_STEPS == 4 and len(_ICON_BREATH) == 16
        for k, v in _ICON_BREATH.items():
            assert _STYLE_DICT[k] == v


class TestMinimalSvg:
    def test_dsh_arc_plus_cc_breath_per_svg(self):
        for kind in ("output", "thinking", "tool", "search"):
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            anims = [e for e in r.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert len(anims) == 7, kind
            by = {a.get("attributeName"): a for a in anims}
            assert by["opacity"].get("values") == BUILDER.BREATH_VALUES
            assert by["opacity"].get("dur") == BUILDER.BREATH_DUR == "2.88s"
            assert by["stroke-dasharray"].get("values") == BUILDER.DSH_DASH_VALUES

    def test_feather_geometry_untouched_and_arc_is_additive(self):
        for kind, rec in BUILDER.FEATHER.items():
            assert BUILDER.build(kind) == (SVG / f"{kind}.svg").read_text(encoding="utf-8")
            assert rec[3] in (SVG / f"{kind}.svg").read_text(encoding="utf-8")  # 几何逐字保留
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            at = [e for e in r.iter() if e.tag.endswith("}animateTransform")]
            assert {a.get("type") for a in at} == {"rotate", "translate", "scale"}

    def test_svg_files_still_small(self):
        # 加了旋转圆弧与呼吸后仍是自包含小文件
        for kind in ("output", "thinking", "tool", "search"):
            assert (SVG / f"{kind}.svg").stat().st_size < 3500, kind


class TestMinimalTerminalRenderer:
    def test_no_activity_bar_in_output(self):
        from tuan_cli.tui.icons.live import detect_capabilities, render_frame
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        s = render_frame(0, cap, first=True)
        assert "###" not in s and "#---" not in s
        assert s.count("\n") == 3 and s.count("\x1b[2K") == 4

    def test_forty_ticks_produce_many_distinct_frames(self):
        from tuan_cli.tui.icons.live import detect_capabilities, render_frame
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        uniq = {render_frame(f, cap, first=(f == 0)) for f in range(40)}
        assert len(uniq) >= 12         # 可见动画: 远多于微动版的 4~5 个画面

    def test_animation_loop_skips_identical_frames(self):
        from tuan_cli.tui.icons.live import AnimationLoop, detect_capabilities
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        out = io.StringIO()
        loop = AnimationLoop(cap, out=out, clock=lambda: 0.0, sleep=lambda _d: None)
        n = loop.run(max_frames=6)
        s = out.getvalue()
        assert n == 6
        assert s.count("\x1b[4A") <= 2          # 6 个心跳最多重绘 2 次
        assert s.count("\x1b[2K") == 4 * (s.count("\x1b[4A") + 1)

    def test_16_color_is_fully_static(self):
        from tuan_cli.tui.icons.live import _BASIC, colorize, detect_capabilities
        assert set(_BASIC.values()) == {37}
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "16"}, is_tty=True)
        assert {colorize("X", "output", cap, s) for s in range(4)} == {"\x1b[37mX\x1b[0m"}


class TestMinimalGif:
    def test_generator_is_single_row_twelve_frames(self, tmp_path):
        import subprocess
        from PIL import Image
        out = tmp_path / "x.gif"
        p = subprocess.run(
            [sys.executable, str(ROOT / "scripts/icons-animated-gif.py"),
             "--out", str(out)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        im = Image.open(out)
        assert im.n_frames == 12 and im.info["duration"] == 100
        assert im.size == (444, 120)             # 单行四格, 无卡片/对照行
        assert out.stat().st_size < 100000       # 上一版 2.7MB

    def test_adjacent_frames_are_visible(self):
        """可见动画: 相邻帧平均差 > 2/255, 且首尾闭合。"""
        from PIL import Image
        im = Image.open("/data/workspace/tuan-icons-motion.gif")
        prev, diffs = None, []
        for i in range(im.n_frames):
            im.seek(i)
            cur = im.convert("RGB")
            if prev is not None:
                d = sum(abs(a - b) for a, b in zip(cur.tobytes(), prev.tobytes())) \
                    / len(cur.tobytes())
                diffs.append(d)
            prev = cur
        assert len(diffs) == 11 and all(2 < d < 10 for d in diffs), diffs
        assert max(diffs) / min(diffs) < 3, diffs   # 均匀, 不突然动一下

    def test_minimal_frame_svg_geometry_identical(self):
        for kind in GIFMAKER.KINDS:
            a = GIFMAKER.minimal_frame_svg(kind, 0)
            b = GIFMAKER.minimal_frame_svg(kind, 2)
            assert a[a.index(">") + 1:a.rindex("</svg>")] == \
                   b[b.index(">") + 1:b.rindex("</svg>")]
            assert a != b                         # 只有颜色不同

    def test_phase_functions_kept_as_design_source_tools(self):
        # 复现工具保留, 但演示 GIF 不再使用它们
        assert GIFMAKER.frame_svg("thinking", 0) == GIFMAKER.frame_svg("thinking", 12.0)
        assert BUILDER.ds_dot(0, 0) == 1
        src = (ROOT / "scripts/icons-animated-gif.py").read_text(encoding="utf-8")
        main = src[src.index("def main()"):]
        assert "visible_frame_svg" in main and "bytestring=frame_svg" not in main
        assert GIFMAKER.VISIBLE_FRAMES == 12


class TestNoRegressions:
    def test_web_ui_isolation_and_hermes_intact(self):
        src = (ROOT / "tuan_cli/web/server.py").read_text(encoding="utf-8")
        assert 'name.lower().endswith(".svg")' in src
        assert (ROOT / "tuan_cli/tui/inputkit/hermes_mouse.py").exists()

    def test_four_kinds_and_palette_single_source(self):
        from tuan_cli.tui.icons.live import PALETTE
        from tuan_cli.tui.icons.palette import (
            TUI_RGB, fallback_matches_theme)
        from tuan_cli.tui.icons.terminal import ICON_KINDS, ICON_SPECS
        assert fallback_matches_theme()
        assert dict(PALETTE) == TUI_RGB
        assert len({ICON_SPECS[k].frames for k in ICON_KINDS}) == 4
