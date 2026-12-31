"""可见动画预设: DSH / Claude Code / Codex / OpenCode / Hermes / minimal。

用户纠偏: 之前的微呼吸/单点微动「几乎看不出来」, 要的是 DSH 那样
**明显在动**的动画, 并参照 Claude Code 与其他优秀开源 Agent TUI。
本轮把动效抽象成可切换预设, 默认 dsh, 同步落到 TUI 上屏、独立三端
渲染器、SVG 设计源与 GIF 演示。
"""
from __future__ import annotations

import importlib.util
import io
import math
import re
import subprocess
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


BUILDER = _load("icons_animate_svg_r22", ROOT / "scripts/icons-animate-svg.py")
GIFMAKER = _load("icons_animated_gif_r22", ROOT / "scripts/icons-animated-gif.py")


class TestPresetRegistry:
    def test_six_presets_and_default(self):
        from tuan_cli.tui.icons import motion as M
        from tuan_cli.ui import prefs
        assert M.PRESET_NAMES == ("dsh", "claude", "codex", "hermes", "opencode", "minimal")
        assert M.DEFAULT_PRESET == "dsh"
        assert tuple(prefs.MOTION_PRESETS) == M.PRESET_NAMES
        assert prefs.motion_preset() == "dsh"

    def test_unknown_preset_falls_back_to_dsh(self):
        from tuan_cli.tui.icons import motion as M
        assert M.get_preset("nope").name == "dsh"
        assert M.get_preset(None).name == "dsh"
        assert M.frames_for("tool", "nope") == M.frames_for("tool", "dsh")

    def test_all_presets_except_minimal_are_clearly_visible(self):
        """至少 8 个不同帧 = 明显在动, 不是 2 相位微动。"""
        from tuan_cli.tui.icons import motion as M
        for name in M.PRESET_NAMES:
            if name in ("minimal", "codex"):
                continue  # codex 靠 shimmer 亮带可见, 不用 frame-based spinner
            seq = M.frames_for("output", name)
            assert len(seq) >= 8, (name, len(seq))
            assert len(set(seq)) >= 4, (name, seq)

    def test_four_kinds_have_distinct_baselines(self):
        from tuan_cli.tui.icons import motion as M
        for name in ("dsh", "hermes", "opencode", "minimal"):
            base = [M.frames_for(k, name)[0] for k in ("output", "thinking", "tool", "search")]
            assert len(set(base)) == 4, (name, base)

    def test_dsh_chase_is_braille_and_width_safe(self):
        from tuan_cli.tui.icons import motion as M
        for k in ("output", "thinking", "tool", "search"):
            for ch in M.frames_for(k, "dsh"):
                assert 0x2800 <= ord(ch) <= 0x28FF
                assert unicodedata.east_asian_width(ch) == "N"
                assert (ord(ch) - 0x2800).bit_count() == 3  # 主点 + 2 点尾迹

    def test_claude_narrow_frames_avoid_ambiguous_width(self):
        from tuan_cli.tui.icons import motion as M
        wide = M.frames_for("output", "claude")
        narrow = M.frames_for("output", "claude", narrow=True)
        assert wide == M.CC_FRAMES and narrow == M.CC_NARROW
        assert all(unicodedata.east_asian_width(c) in ("N", "Na", "H") for c in narrow)

    def test_hermes_uses_distinct_thinking_and_tool_sets(self):
        from tuan_cli.tui.icons import motion as M
        assert M.frames_for("thinking", "hermes") != M.frames_for("tool", "hermes")
        assert M.frames_for("thinking", "hermes") == M.HERMES_THINKING

    def test_ascii_fallback_matches_preset_phase(self):
        from tuan_cli.tui.icons import motion as M
        for name in M.PRESET_NAMES:
            seq = M.ascii_frames_for("output", name)
            assert seq and all(ord(c) < 128 for c in seq), name


class TestTimingContracts:
    def test_step_at_uses_real_milliseconds(self):
        """120ms 间隔 + 90ms 心跳: 0,0,1,2,3,3,... 一圈约 960ms ≈ DSH 1s。"""
        from tuan_cli.tui.icons import motion as M
        seq = [M.step_at(f, "dsh") for f in range(9)]
        assert seq == [0, 0, 1, 2, 3, 3, 4, 5, 6]
        assert 8 * 120 == 960

    def test_reduced_uses_360ms_heartbeat(self):
        from tuan_cli.tui.icons import motion as M
        assert M.step_at(4, "dsh", heartbeat_ms=360) == M.step_at(16, "dsh", heartbeat_ms=90)

    def test_off_profile_freezes_frame(self):
        from tuan_cli.tui.icons import terminal as T
        assert T.motion_step(99, "dsh", profile="off") == 0
        assert T.motion_step(99, "dsh", mode="static") == 0
        assert T.motion_glyph("tool", 99, name="dsh", profile="off") == \
               T.motion_glyph("tool", 0, name="dsh")

    def test_shimmer_band_is_three_characters(self):
        from tuan_cli.tui.icons import motion as M
        assert M.shimmer_band(0, 20, "dsh") is None
        band = M.shimmer_band(0, 20, "claude")
        assert band == (-1, 1)
        assert M.shimmer_band(0, 20, "codex") == (-1, 1)

    def test_format_elapsed(self):
        from tuan_cli.tui.icons import motion as M
        assert M.format_elapsed(0) == "⏱ 0s"
        assert M.format_elapsed(12.9) == "⏱ 12s"
        assert M.format_elapsed(125) == "⏱ 2m 5s"


class TestPrefsAndCommands:
    def test_env_and_config_priority(self):
        from tuan_cli.ui import prefs
        assert prefs.set_motion_preset("hermes") == "hermes"
        assert prefs.motion_preset() == "hermes"
        assert prefs.cycle_motion_preset() == "opencode"
        assert prefs.set_motion_preset("bogus") == "dsh"
        prefs.set_motion_preset("dsh")

    def test_icons_motion_branch_exists(self):
        src = (ROOT / "tuan_cli/cli/cmd_slash.py").read_text(encoding="utf-8")
        assert 'sub.startswith("motion")' in src
        assert '/icons motion <预设名> 或 /icons motion cycle' in src
        assert 'config.set_user("ui.motion_preset", got)' in src

    def test_render_layer_passes_preset(self):
        src = (ROOT / "tuan_cli/tui/render.py").read_text(encoding="utf-8")
        assert "preset=_p.motion_preset()" in src

    def test_audit_title_uses_same_preset(self):
        src = (ROOT / "tuan_cli/tui/state.py").read_text(encoding="utf-8")
        assert "motion_glyph" in src and "_p.motion_preset()" in src


class TestVisibleSvgAndGif:
    def test_svg_has_dsh_arc_and_cc_breath(self):
        for kind in ("output", "thinking", "tool", "search"):
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            anims = [e for e in r.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert len(anims) == 7, kind
            by = {a.get("attributeName"): a for a in anims}
            assert by["stroke-dasharray"].get("values") == BUILDER.DSH_DASH_VALUES
            assert by["stroke-dashoffset"].get("values") == BUILDER.DSH_OFFSET_VALUES
            assert by["opacity"].get("values") == BUILDER.BREATH_VALUES
            types = [a.get("type") for a in anims if a.tag.endswith("}animateTransform")]
            assert types.count("rotate") == 1 and types.count("scale") == 1
            assert all(a.get("repeatCount") == "indefinite" for a in anims)
            assert BUILDER.build(kind) == (SVG / f"{kind}.svg").read_text(encoding="utf-8")

    def test_dash_offset_starts_and_ends_at_zero(self):
        """DSH 官方规格: 偏移首尾都为零, 循环边界不重置第二段圆周运动。"""
        v = BUILDER.DSH_OFFSET_VALUES.split(";")
        assert v[0] == "0" and v[-1] == "0"
        assert BUILDER.DSH_DASH_VALUES == "12 60;24 48;12 60"

    def test_visible_frame_svg_is_uniform_rotation(self):
        angles = []
        for i in range(12):
            svg = GIFMAKER.visible_frame_svg("output", i, "dsh")
            angles.append(float(re.search(r"rotate\(([\d.]+) 12 12\)", svg).group(1)))
        diffs = [(angles[(i + 1) % 12] - angles[i]) % 360 for i in range(12)]
        assert all(abs(d - 30) < 0.2 for d in diffs), diffs
        assert GIFMAKER.visible_frame_svg("output", 0, "dsh") == \
               GIFMAKER.visible_frame_svg("output", 12, "dsh")

    def test_gif_generator_preset_switch(self, tmp_path):
        from PIL import Image
        out = tmp_path / "x.gif"
        p = subprocess.run(
            [sys.executable, str(ROOT / "scripts/icons-animated-gif.py"),
             "--out", str(out), "--preset", "hermes"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        im = Image.open(out)
        assert im.n_frames == 12 and im.info["duration"] == 100
        assert im.size == (444, 120)


class TestLiveRenderer:
    def test_caps_reports_preset(self):
        p = subprocess.run(
            [sys.executable, "-m", "tuan_cli.tui.icons.live",
             "--caps", "--preset", "hermes"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=30)
        assert p.returncode == 0 and "preset=hermes" in p.stdout

    def test_shimmer_label_brightens_band_only(self):
        from tuan_cli.tui.icons.live import detect_capabilities, shimmer_label
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        s = shimmer_label("输出 ", "output", 2, cap, "claude")
        assert "输" in s and "38;2;" in s
        # 亮带内颜色比基准亮 (同一色相向白提亮, 不引入新色)
        rgbs = [tuple(map(int, m)) for m in re.findall(r"38;2;(\d+);(\d+);(\d+)m", s)]
        assert len(set(rgbs)) >= 2, rgbs

    def test_16_color_shimmer_is_bullet_fallback(self):
        from tuan_cli.tui.icons.live import detect_capabilities, shimmer_label
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "16"}, is_tty=True)
        s = shimmer_label("输出 ", "output", 2, cap, "codex")
        assert "输出 " in s and ("•" in s or "◦" in s)
        assert "38;2;" not in s

    def test_elapsed_only_on_presets_that_ask_for_it(self):
        from tuan_cli.tui.icons.live import detect_capabilities, render_frame
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        assert "⏱" in render_frame(0, cap, first=True, preset="hermes", elapsed=12)
        assert "⏱" in render_frame(0, cap, first=True, preset="claude", elapsed=12)
        assert "⏱" not in render_frame(0, cap, first=True, preset="dsh", elapsed=12)

    def test_every_preset_produces_many_distinct_frames(self):
        from tuan_cli.tui.icons.live import detect_capabilities, render_frame
        cap = detect_capabilities(env={"TUAN_ICON_COLOR": "truecolor"}, is_tty=True)
        for name in ("dsh", "claude", "codex", "hermes", "opencode"):
            frames = {render_frame(f, cap, first=(f == 0), preset=name,
                                   elapsed=f * 0.09) for f in range(32)}
            assert len(frames) >= 10, (name, len(frames))


class TestNoRegressions:
    def test_palette_single_source_and_web_isolation(self):
        from tuan_cli.tui.icons.live import PALETTE
        from tuan_cli.tui.icons.palette import TUI_RGB, fallback_matches_theme
        assert fallback_matches_theme() and dict(PALETTE) == TUI_RGB
        src = (ROOT / "tuan_cli/web/server.py").read_text(encoding="utf-8")
        assert 'name.lower().endswith(".svg")' in src

    def test_hermes_mouse_and_feather_geometry_intact(self):
        assert (ROOT / "tuan_cli/tui/inputkit/hermes_mouse.py").exists()
        for kind, rec in BUILDER.FEATHER.items():
            assert rec[3] in (SVG / f"{kind}.svg").read_text(encoding="utf-8")

    def test_design_source_phase_tools_still_reproducible(self):
        assert GIFMAKER.frame_svg("thinking", 0) == GIFMAKER.frame_svg("thinking", 12.0)
        assert BUILDER.DS_LEVELS == GIFMAKER.DS_LEVELS
        assert math.isclose(math.lcm(24, 10) / 10, 12.0)
