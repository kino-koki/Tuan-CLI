"""轻微地会动: 单点在相邻两格间极缓来回 + 亮度微呼吸。

用户纠偏: 上一版只有亮度变化太静, 「还是要轻微的会动」, 但不得回到
表演式动效。实现: TUI 上屏字形只在 2 个近邻 Braille 相位间挪一个点
(1.44s 挪一格, 2.88s 来回), SVG/GIF 加 0.35 单位渐进位移, 亮度
4 级三角波保留; 一轮最多 4~5 个画面。
"""
from __future__ import annotations

import importlib.util
import io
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


BUILDER = _load("icons_animate_svg_r21", ROOT / "scripts/icons-animate-svg.py")
GIFMAKER = _load("icons_animated_gif_r21", ROOT / "scripts/icons-animated-gif.py")


class TestSingleDotMicroMotion:
    def test_each_pair_moves_exactly_one_dot(self):
        from tuan_cli.tui.icons.terminal import ICON_KINDS, MICRO_FRAMES
        assert set(MICRO_FRAMES) == set(ICON_KINDS)
        for k, (a, b) in MICRO_FRAMES.items():
            assert len((a, b)) == 2
            va, vb = ord(a) - 0x2800, ord(b) - 0x2800
            assert 0x2800 <= ord(a) <= 0x28FF and 0x2800 <= ord(b) <= 0x28FF
            assert unicodedata.east_asian_width(a) == "N"
            assert bin(va ^ vb).count("1") == 2, k      # 关一个 + 开一个
            assert bin(va).count("1") == bin(vb).count("1") == 1, k  # 单点

    def test_four_baselines_are_distinct(self):
        """修掉极简收敛后 thinking 与 search 上屏同为 ⠇ 无法区分的问题。"""
        from tuan_cli.tui.icons.terminal import ICON_KINDS, micro_glyph
        base = [micro_glyph(k, 0) for k in ICON_KINDS]
        assert len(set(base)) == 4, base

    def test_micro_step_is_slow_and_two_phase(self):
        from tuan_cli.tui.icons.terminal import (
            MICRO_FRAMES_PER_STEP, MICRO_STEPS, micro_step)
        assert MICRO_STEPS == 2 and MICRO_FRAMES_PER_STEP == 16
        seq = [micro_step(f) for f in range(64)]
        assert seq[:16] == [0] * 16 and seq[16:32] == [1] * 16
        assert seq[32:48] == [0] * 16 and seq[48:64] == [1] * 16
        assert 16 * 0.09 == 1.44 and 32 * 0.09 == 2.88
        assert micro_step(9, "full", "static") == 0
        assert micro_step(9, "off") == 0

    def test_reduced_keeps_same_wall_clock_cycle(self):
        from tuan_cli.tui.icons.terminal import micro_step
        assert [micro_step(f, "reduced") for f in range(8)] == [0] * 4 + [1] * 4
        assert 8 * 0.36 == 2.88

    def test_micro_is_slower_than_brightness(self):
        """每 8 心跳变亮度、每 16 心跳才动一次点, 一轮最多 4 个组合。"""
        from tuan_cli.tui.icons.terminal import (
            ICON_KINDS, breath_step, icon_fragment, micro_step)
        assert all(micro_step(f) == f // 16 % 2 and breath_step(f) == f // 8 % 4
                   for f in range(64))
        for k in ICON_KINDS:
            states = {(icon_fragment(k, f)[0][1], icon_fragment(k, f)[0][0])
                      for f in range(64)}
            assert len(states) == 4, k

    def test_status_shows_micro_baseline(self):
        from tuan_cli.tui.icons.terminal import ICON_KINDS, describe_icons, micro_glyph
        lines = describe_icons("dynamic")
        for k, line in zip(ICON_KINDS, lines):
            assert line.startswith(micro_glyph(k, 0)) and "微动" in line


class TestRendererMovesGently:
    def test_glyph_uses_micro_not_design_frames(self):
        from tuan_cli.tui.icons.live import _glyph, detect_capabilities
        from tuan_cli.tui.icons.terminal import ICON_KINDS, MICRO_FRAMES
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        for k in ICON_KINDS:
            assert {_glyph(k, f, cap) for f in range(64)} == set(MICRO_FRAMES[k])

    def test_ascii_micro_is_two_phase_and_pure_ascii(self):
        from tuan_cli.tui.icons.live import ASCII_MICRO
        assert set(ASCII_MICRO) == {"output", "thinking", "tool", "search"}
        for seq in ASCII_MICRO.values():
            assert len(seq) == 2 and all(ord(c) < 128 for c in seq)

    def test_few_distinct_frames_and_no_bar(self):
        from tuan_cli.tui.icons.live import detect_capabilities, render_frame
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        frames = {render_frame(f, cap, first=(f == 0)) for f in range(64)}
        assert len(frames) <= 5
        assert all("###" not in s and "#---" not in s for s in frames)
        assert all(s.count("\x1b[2K") == 4 for s in frames)

    def test_loop_skips_identical_frames(self):
        from tuan_cli.tui.icons.live import AnimationLoop, detect_capabilities
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        out = io.StringIO()
        loop = AnimationLoop(cap, out=out, clock=lambda: 0.0, sleep=lambda _d: None)
        assert loop.run(max_frames=6) == 6
        s = out.getvalue()
        assert s.count("\x1b[4A") <= 2
        assert s.endswith("\x1b[0m\x1b[?25h\n")

    def test_16_color_still_has_gentle_motion(self):
        """16 色档颜色静止, 但字形仍轻微会动。"""
        from tuan_cli.tui.icons.live import _BASIC, colorize, detect_capabilities
        assert set(_BASIC.values()) == {37}
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "16"}, is_tty=True)
        assert len({colorize("X", "output", cap, s) for s in range(4)}) == 1
        frames = {__import__("tuan_cli.tui.icons.live", fromlist=["x"]).render_frame(
            f, cap, first=(f == 0)) for f in range(64)}
        assert len(frames) == 3     # 2 个字形相位 + 首帧光标隐藏


class TestSvgTinySway:
    def test_two_animations_opacity_and_subpixel_sway(self):
        for kind in ("output", "thinking", "tool", "search"):
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            anims = [e for e in r.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert len(anims) == 2, kind
            by = {a.get("attributeName"): a for a in anims}
            assert by["opacity"].get("values") == BUILDER.BREATH_VALUES
            assert by["transform"].get("values") == BUILDER.SWAY_VALUES == "0 0;0.35 0;0 0"
            assert by["transform"].get("type") == "translate"
            assert all(a.get("dur") == "2.88s" for a in anims)

    def test_shift_is_smaller_than_stroke_width(self):
        # viewBox 24, 线宽 2; 0.35 位移 ≈ 1.5% 图标尺寸
        assert 0.35 / 24 < 0.02 and 0.35 < 2
        assert BUILDER.MICRO_SHIFT == "0.35"

    def test_no_complex_motion_came_back(self):
        for kind in BUILDER.FEATHER:
            assert BUILDER.build(kind) == (SVG / f"{kind}.svg").read_text(encoding="utf-8")
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            assert not any(e.get("stroke-dasharray") or e.get("stroke-dashoffset")
                           for e in r.iter())
            assert not any(a.get("calcMode") == "discrete"
                           for a in r.iter() if a.tag.endswith("}animate"))
            assert (SVG / f"{kind}.svg").stat().st_size < 1700


class TestGifGentleLoop:
    def test_eight_frames_close_at_2_88s(self):
        assert GIFMAKER.BREATH_SEQ == (0, 1, 2, 3, 3, 2, 1, 0)
        assert len(GIFMAKER.MICRO_SHIFT_SEQ) == 8
        assert GIFMAKER.MICRO_SHIFT_SEQ[0] == 0.0
        assert GIFMAKER.MICRO_SHIFT_SEQ[4] == 0.35
        assert 8 * 360 == 2880

    def test_shift_is_gradual_no_single_jump(self):
        seq = GIFMAKER.MICRO_SHIFT_SEQ
        diffs = [abs(seq[(i + 1) % 8] - seq[i]) for i in range(8)]
        assert max(diffs) <= 0.1, diffs            # 每帧只挪 ~0.09 单位
        assert max(diffs) / min(diffs) < 1.5, diffs  # 均匀, 不突然动一下

    def test_adjacent_pixel_differences_are_uniformly_tiny(self):
        from PIL import Image
        im = Image.open("/data/workspace/tuan-icons-micro.gif")
        assert im.n_frames == 8 and im.info["duration"] == 360
        prev, diffs = None, []
        for i in range(im.n_frames):
            im.seek(i)
            cur = im.convert("RGB")
            if prev is not None:
                diffs.append(sum(abs(a - b) for a, b in zip(cur.tobytes(), prev.tobytes()))
                             / len(cur.tobytes()))
            prev = cur
        assert len(diffs) == 7 and all(0.5 < d < 2 for d in diffs), diffs
        assert max(diffs) / min(diffs) < 2, diffs

    def test_minimal_frame_svg_geometry_identical(self):
        for kind in GIFMAKER.KINDS:
            a = GIFMAKER.minimal_frame_svg(kind, 0, 0.0)
            b = GIFMAKER.minimal_frame_svg(kind, 2, 0.26)
            # 去掉颜色与位移包装后, 内部 Feather 几何一字不差
            ga = a[a.index("<g"):a.rindex("</svg>")]
            gb = b[b.index("<g"):b.rindex("</svg>")]
            assert ga[ga.index(">") + 1:] == gb[gb.index(">") + 1:]


class TestNoRegressions:
    def test_palette_and_theme_intact(self):
        from tuan_cli.tui.icons.live import PALETTE
        from tuan_cli.tui.icons.palette import TUI_RGB, fallback_matches_theme
        assert fallback_matches_theme() and dict(PALETTE) == TUI_RGB

    def test_web_ui_isolation_and_hermes_intact(self):
        src = (ROOT / "tuan_cli/web/server.py").read_text(encoding="utf-8")
        assert 'name.lower().endswith(".svg")' in src
        assert (ROOT / "tuan_cli/tui/inputkit/hermes_mouse.py").exists()

    def test_audit_title_uses_micro_baseline(self):
        src = (ROOT / "tuan_cli/tui/state.py").read_text(encoding="utf-8")
        assert "micro_glyph(\"thinking\", 0)" in src
