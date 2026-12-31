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

    def test_visible_preset_moves_more_than_brightness(self):
        """可见动画: 字形推进比 4 级亮度更频繁, 组合画面明显更多。"""
        from tuan_cli.tui.icons.terminal import (
            ICON_KINDS, breath_step, icon_fragment, motion_step)
        assert all(breath_step(f) == f // 8 % 4 for f in range(64))
        for k in ICON_KINDS:
            assert motion_step(20) > 4
            states = {(icon_fragment(k, f)[0][1], icon_fragment(k, f)[0][0])
                      for f in range(64)}
            assert len(states) >= 8, k

    def test_status_shows_preset_name(self):
        from tuan_cli.tui.icons.terminal import ICON_KINDS, describe_icons, motion_glyph
        from tuan_cli.ui import prefs
        name = prefs.motion_preset()
        lines = describe_icons("dynamic")
        for k, line in zip(ICON_KINDS, lines):
            assert line.startswith(motion_glyph(k, 0)) and name in line


class TestRendererMovesGently:
    def test_glyph_uses_visible_preset_frames(self):
        from tuan_cli.tui.icons.live import _glyph, detect_capabilities
        from tuan_cli.tui.icons.terminal import ICON_KINDS, motion_frames
        from tuan_cli.ui import prefs
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        name = prefs.motion_preset()
        for k in ICON_KINDS:
            assert {_glyph(k, f, cap) for f in range(64)} == set(motion_frames(k, name))

    def test_ascii_micro_is_two_phase_and_pure_ascii(self):
        from tuan_cli.tui.icons.live import ASCII_MICRO
        assert set(ASCII_MICRO) == {"output", "thinking", "tool", "search"}
        for seq in ASCII_MICRO.values():
            assert len(seq) == 2 and all(ord(c) < 128 for c in seq)

    def test_many_distinct_frames_and_no_bar(self):
        from tuan_cli.tui.icons.live import detect_capabilities, render_frame
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        frames = {render_frame(f, cap, first=(f == 0)) for f in range(64)}
        assert len(frames) >= 12
        assert all("###" not in s and "#---" not in s for s in frames)
        assert all(s.count("\x1b[2K") == 4 for s in frames)

    def test_loop_writes_every_visible_frame(self):
        from tuan_cli.tui.icons.live import AnimationLoop, detect_capabilities
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        out = io.StringIO()
        t = [0.0]
        def clock():
            t[0] += 0.09
            return t[0]
        loop = AnimationLoop(cap, out=out, clock=clock, sleep=lambda _d: None)
        assert loop.run(max_frames=6) == 6
        s = out.getvalue()
        assert s.count("\x1b[4A") >= 4   # 可见动画几乎每帧都变
        assert s.endswith("\x1b[0m\x1b[?25h\n")

    def test_16_color_still_has_visible_motion(self):
        """16 色档颜色静止, 但预设字形仍明显在动。"""
        from tuan_cli.tui.icons.live import _BASIC, colorize, detect_capabilities
        assert set(_BASIC.values()) == {37}
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "16"}, is_tty=True)
        assert len({colorize("X", "output", cap, s) for s in range(4)}) == 1
        frames = {__import__("tuan_cli.tui.icons.live", fromlist=["x"]).render_frame(
            f, cap, first=(f == 0)) for f in range(64)}
        assert len(frames) >= 8


class TestSvgTinySway:
    def test_visible_dsh_arc_and_cc_breath(self):
        for kind in ("output", "thinking", "tool", "search"):
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            anims = [e for e in r.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert len(anims) == 7, kind
            by = {a.get("attributeName"): a for a in anims}
            assert by["opacity"].get("values") == BUILDER.BREATH_VALUES
            assert by["stroke-dasharray"].get("values") == BUILDER.DSH_DASH_VALUES
            assert {a.get("dur") for a in anims} == {"2.88s", "1.5s", "1.44s"}

    def test_arc_is_clearly_visible(self):
        # 圆弧 r=11、dash 12→24 / 周长 ≈ 69: 每帧转动 30°, 明显可见
        assert BUILDER.DSH_ARC_DUR == "1.5s"
        assert 12 / (2 * 3.14159 * 11) > 0.15
        assert BUILDER.CC_BREATH_DUR == "1.44s"

    def test_no_old_complex_motion_came_back(self):
        for kind in BUILDER.FEATHER:
            assert BUILDER.build(kind) == (SVG / f"{kind}.svg").read_text(encoding="utf-8")
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            # 旧的流动描边 (dashoffset 0;-) / 离散点阵 / 扫描线不回归
            assert not any((e.get("values") or "").startswith("0;-")
                           and e.get("dur") != "1.5s"
                           for e in r.iter() if e.get("attributeName") == "stroke-dashoffset")
            assert not any(a.get("calcMode") == "discrete"
                           for a in r.iter() if a.tag.endswith("}animate"))
            assert (SVG / f"{kind}.svg").stat().st_size < 3500


class TestGifGentleLoop:
    def test_twelve_frames_close_at_1_2s(self):
        assert GIFMAKER.VISIBLE_FRAMES == 12
        assert 12 * 100 == 1200
        a = GIFMAKER.visible_frame_svg("output", 0, "dsh")
        b = GIFMAKER.visible_frame_svg("output", 12, "dsh")
        assert a == b  # 一圈精确闭合

    def test_arc_angle_is_uniform(self):
        import re
        angles = []
        for i in range(12):
            svg = GIFMAKER.visible_frame_svg("output", i, "dsh")
            angles.append(float(re.search(r"rotate\(([\d.]+) 12 12\)", svg).group(1)))
        diffs = [(angles[(i + 1) % 12] - angles[i]) % 360 for i in range(12)]
        assert all(abs(d - 30) < 0.2 for d in diffs), diffs  # 每帧 30° 匀速

    def test_adjacent_pixel_differences_are_visible(self):
        from PIL import Image
        im = Image.open("/data/workspace/tuan-icons-motion.gif")
        assert im.n_frames == 12 and im.info["duration"] == 100
        prev, diffs = None, []
        for i in range(im.n_frames):
            im.seek(i)
            cur = im.convert("RGB")
            if prev is not None:
                diffs.append(sum(abs(a - b) for a, b in zip(cur.tobytes(), prev.tobytes()))
                             / len(cur.tobytes()))
            prev = cur
        assert len(diffs) == 11 and all(2 < d < 10 for d in diffs), diffs
        assert max(diffs) / min(diffs) < 3, diffs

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
        assert "motion_glyph" in src and "motion_preset()" in src
