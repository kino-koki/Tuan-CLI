"""TUI 图标层低饱和和谐色 / 线条 SVG + 跨平台独立动态终端渲染 (live.py)。

用户要求: 更精美的纯色 (参照 web 工作台), 且真正能在 PowerShell / Linux
Shell / macOS 终端以动态连贯形式运行。终端不渲染 SVG, 故:
  - svg/: 单一 stroke 线条 + 自配 SMIL 连贯动效 (设计源, 几何来自 Feather/MIT);
  - live.py: 标准库 + ANSI/VT 原地重绘的独立动画, 三端能力自适应。
"""
from __future__ import annotations

import io
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuan_cli.tui.icons import terminal as T  # noqa: E402
from tuan_cli.tui.icons import live as L  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SVG_DIR = ROOT / "tuan_cli/tui/icons/svg"


# ============================================================ 1) 纯色 SVG
class TestPureColorSvg:
    def test_four_svgs_parse_with_single_stroke_color(self):
        """线条样式: 单一 stroke 色 + fill=none (不再是实心 fill 图标)。"""
        for kind in T.ICON_KINDS:
            root = ET.parse(T.svg_path(kind)).getroot()
            assert root.get("fill") == "none", f"{kind} 不是线条样式"
            strokes = {e.get("stroke") for e in root.iter()
                       if e.get("stroke") and e.get("stroke") not in ("none",)}
            assert len(strokes) == 1, f"{kind} 不是单色线条: {strokes}"
            assert strokes.pop() == "#%02X%02X%02X" % L.PALETTE[kind], \
                f"{kind} SVG stroke 与 PALETTE 不一致"

    def test_palette_matches_tui_semantic_colors(self):
        # tuan_cli/tui/common.py 的 _STYLE_DICT (经 icons/palette.py 单一来源)
        assert L.PALETTE["output"] == (0xAC, 0xC5, 0xE1)    # 雾蓝 ← primary
        assert L.PALETTE["thinking"] == (0xDB, 0xB4, 0xE1)  # 灰紫 ← plan
        assert L.PALETTE["tool"] == (0xD9, 0xC8, 0xA1)      # 米沙 ← warning
        assert L.PALETTE["search"] == (0xB6, 0xD4, 0xBD)    # 灰绿 ← success

    def test_each_svg_is_visibly_animated(self):
        # 可见动效: DSH 旋转圆弧 + Claude Code 呼吸 scale + 亮度三角波
        for kind in T.ICON_KINDS:
            root = ET.parse(T.svg_path(kind)).getroot()
            anims = [e for e in root.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert len(anims) == 7, f"{kind} 不是可见动效"
            assert all("indefinite" in (a.get("repeatCount") or "") for a in anims)
            attrs = [a.get("attributeName") for a in anims]
            assert attrs.count("opacity") == 1
            assert "stroke-dasharray" in attrs and "stroke-dashoffset" in attrs
            types = [a.get("type") for a in anims if a.tag.endswith("}animateTransform")]
            assert "rotate" in types and "scale" in types

    def test_svgs_are_stroke_based_line_icons(self):
        for kind in T.ICON_KINDS:
            root = ET.parse(T.svg_path(kind)).getroot()
            assert root.get("stroke-width") == "2"
            assert root.get("stroke-linecap") == "round"
            geoms = [e for e in root.iter()
                     if e.tag.split("}")[-1] in
                     ("path", "rect", "line", "circle", "ellipse")]
            assert geoms, f"{kind} 缺少线条几何"

    def test_viewbox_and_accessibility(self):
        for kind in T.ICON_KINDS:
            root = ET.parse(T.svg_path(kind)).getroot()
            assert root.get("viewBox") == "0 0 24 24"
            assert kind in (root.get("aria-label") or "")


# ============================================================ 2) 能力探测
class TestCapabilities:
    CASES = {
        "windows_terminal": {"OS": "Windows_NT", "WT_SESSION": "1"},
        "old_conhost": {"OS": "Windows_NT"},
        "iterm2": {"TERM_PROGRAM": "iTerm.app", "TERM": "xterm-256color"},
        "apple_terminal": {"TERM_PROGRAM": "Apple_Terminal", "TERM": "xterm-256color"},
        "linux_xterm": {"TERM": "xterm-256color", "COLORTERM": "truecolor"},
        "linux_console": {"TERM": "linux"},
    }

    def test_platform_matrix(self):
        c1 = L.detect_capabilities(env=self.CASES["windows_terminal"], is_tty=True)
        assert c1.is_windows and c1.color == "truecolor" and c1.glyphs == "braille"
        c2 = L.detect_capabilities(env=self.CASES["old_conhost"], is_tty=True)
        assert c2.is_windows and c2.color == "256" and c2.glyphs == "ascii"
        for key in ("iterm2", "apple_terminal", "linux_xterm"):
            c = L.detect_capabilities(env=self.CASES[key], is_tty=True)
            assert c.color == "truecolor" and c.glyphs == "braille" and not c.is_windows
        c3 = L.detect_capabilities(env=self.CASES["linux_console"], is_tty=True)
        assert c3.color == "16"

    def test_forced_overrides(self):
        c = L.detect_capabilities(
            env={"TUAN_ICON_COLOR": "none", "TUAN_ICON_GLYPHS": "ascii"}, is_tty=True)
        assert c.color == "none" and c.glyphs == "ascii"
        c2 = L.detect_capabilities(env={"TUAN_ICON_COLOR": "24bit"}, is_tty=True)
        assert c2.color == "truecolor"

    def test_tty_flag(self):
        assert L.detect_capabilities(env={}, is_tty=False).is_tty is False
        assert L.detect_capabilities(env={}, is_tty=True).is_tty is True

    def test_colorize_all_modes(self):
        for mode in ("truecolor", "256", "16", "none"):
            cap = L.Capability(mode, "braille", False, True)
            s = L.colorize("X", "output", cap)
            assert "X" in s
            if mode == "none":
                assert "\x1b[" not in s
            elif mode == "truecolor":
                assert "\x1b[38;2;167;191;218m" in s
            elif mode == "256":
                assert "\x1b[38;5;" in s
            else:
                assert "\x1b[37m" in s

    def test_xterm256_range(self):
        for rgb in L.PALETTE.values():
            assert 16 <= L._xterm256(rgb) <= 255


# ============================================================ 3) 帧与连贯性
class TestFrames:
    def test_ascii_frames_are_pure_ascii_and_eight_phases(self):
        for kind in T.ICON_KINDS:
            seq = L.ASCII_FRAMES[kind]
            assert len(seq) == 8
            assert all(ord(c) < 128 for c in seq)

    def test_bar_is_continuous_triangle_wave(self):
        seq = [L._bar(i, "output") for i in range(40)]
        assert all(len(s) == 18 for s in seq)
        assert seq[0] == seq[36]  # period = width*2
        # 相邻帧头部至多移动一格 → 不跳帧
        heads = [s.find("#") for s in seq]
        assert all(abs(heads[i + 1] - heads[i]) <= 1
                   for i in range(len(heads) - 1) if heads[i] >= 0 and heads[i + 1] >= 0)

    def test_four_kinds_have_phase_offsets(self):
        bars = [L._bar(0, k) for k in T.ICON_KINDS]
        assert len(set(bars)) == 4

    def test_render_frame_first_and_next(self):
        cap = L.Capability("truecolor", "braille", False, True)
        first = L.render_frame(0, cap, first=True)
        second = L.render_frame(1, cap, first=False)
        assert first.startswith(L.CURSOR_HIDE)
        assert second.startswith("\x1b[4A")
        for s in (first, second):
            assert s.count("\n") == 3         # 固定 4 行
            assert s.count(L.CLEAR_LINE) == 4
            assert not s.endswith("\n")       # 末尾不换行, 下一帧上移覆盖
            assert all(label in s for label in ("输出", "思考", "工具", "联网"))

    def test_render_frame_ascii_has_no_braille(self):
        cap = L.Capability("16", "ascii", True, True)
        s = L.render_frame(3, cap, first=True)
        assert not any(0x2800 <= ord(c) <= 0x28FF for c in s)

    def test_single_kind_uses_one_row_up(self):
        cap = L.Capability("16", "braille", False, True)
        s = L.render_frame(2, cap, ("search",), first=False)
        assert s.startswith("\x1b[1A") and s.count(L.CLEAR_LINE) == 1


# ============================================================ 4) 循环与恢复
class TestLoop:
    def _run(self, **kw):
        out = io.StringIO()
        cap = L.Capability("truecolor", "braille", False, True)
        # 可控阶梯时钟: 真实 monotonic 在不 sleep 的测试里几乎不前进,
        # 会让所有帧号都算成 0, 测不出可见动画的逐帧推进。
        def default_clock():
            default_clock.t += 0.09
            return default_clock.t
        default_clock.t = 0.0
        clock = kw.pop("clock", default_clock)
        loop = L.AnimationLoop(cap, out=out, clock=clock,
                               sleep=lambda _d: None, **kw)
        n = loop.run(max_frames=6)
        return n, out.getvalue()

    def test_six_frames_no_stacking(self):
        n, s = self._run()
        assert n == 6
        # 可见动画: 每帧都在动, 6 帧最多 6 次重绘 (跳过完全相同帧)
        assert 4 <= s.count("\x1b[4A") <= 5
        assert s.count(L.CLEAR_LINE) == 4 * (s.count("\x1b[4A") + 1)
        assert s.count(L.CURSOR_HIDE) == 1
        assert s.endswith(L.RESET + L.CURSOR_SHOW + "\n")

    def test_single_clock_prevents_drift(self):
        # 注入阶梯时钟: 即使 sleep 什么也不做, 帧号仍由单一时钟推导
        t = [0.0]

        def clock():
            t[0] += 0.09
            return t[0]

        n, s = self._run(clock=clock, interval=0.09)
        assert n == 6
        # 阶梯时钟下仍是单一时钟推导帧号 (可见动画几乎每帧都不同)
        assert s.count("\x1b[4A") >= 4

    def test_keyboard_interrupt_restores_cursor(self):
        out = io.StringIO()
        cap = L.Capability("16", "ascii", True, True)
        loop = L.AnimationLoop(cap, out=out, clock=lambda: 0.0,
                               sleep=lambda _d: None)
        original = loop.write_frame

        def boom(frame, elapsed=0.0):
            original(frame, elapsed)
            if frame > 0:
                raise KeyboardInterrupt
        loop.write_frame = boom
        n = loop.run(max_frames=10)
        assert n >= 1
        assert out.getvalue().endswith(L.RESET + L.CURSOR_SHOW + "\n")



# ============================================================ 5) 三端入口与文档
class TestEntryPoints:
    def test_wrappers_exist_and_set_utf8_vt(self):
        ps = (ROOT / "scripts/icons-live.ps1").read_text(encoding="utf-8")
        sh = (ROOT / "scripts/icons-live.sh").read_text(encoding="utf-8")
        assert "UTF8Encoding" in ps and "65001" in ps
        assert "0x0004" in ps and "SetConsoleOutputCP" in ps
        assert "tuan_cli.tui.icons.live" in ps
        assert "exec \"$PY\" -m tuan_cli.tui.icons.live" in sh
        assert "LANG" in sh and "TERM" in sh

    def test_direct_module_invocation(self):
        import subprocess
        p = subprocess.run(
            [sys.executable, "-m", "tuan_cli.tui.icons.live", "--caps"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=30)
        assert p.returncode == 0
        assert "color=" in p.stdout and "glyphs=" in p.stdout

    def test_limited_frames_exit_cleanly(self):
        import subprocess
        p = subprocess.run(
            [sys.executable, "-m", "tuan_cli.tui.icons.live",
             "--frames", "3", "--ascii", "--color", "16"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=30)
        assert p.returncode == 0
        # 16 色档无亮度级, 但预设字形仍在明显推进 (3 帧 = 2 次上移)
        assert p.stdout.count("\x1b[4A") == 2
        assert "\x1b[?25h" in p.stdout
        assert not any(0x2800 <= ord(c) <= 0x28FF for c in p.stdout)

    def test_icons_status_mentions_live(self):
        from tuan_cli.cli import cmd_slash
        src = Path(cmd_slash.__file__).read_text(encoding="utf-8")
        assert "python -m tuan_cli.tui.icons.live" in src
        assert "/icons" in cmd_slash.SLASH_COMMAND_NAMES

    def test_docs_exist(self):
        d = (ROOT / "docs/TUI_ICONS_LIVE.md").read_text(encoding="utf-8")
        for term in ("PowerShell", "Linux", "macOS", "ENABLE_VIRTUAL_TERMINAL",
                     "ESC[4A", "time.monotonic"):
            assert term in d, term


# ============================================================ 6) 资产不退化
class TestAssets:
    def test_previous_frames_and_palette_independent(self):
        assert T.ICON_KINDS == ("output", "thinking", "tool", "search")
        assert len({T.ICON_SPECS[k].frames for k in T.ICON_KINDS}) == 4
        assert len(set(L.PALETTE.values())) == 4

    def test_braille_still_width_one(self):
        for kind in T.ICON_KINDS:
            assert all(0x2800 <= ord(c) <= 0x28FF and
                       unicodedata.east_asian_width(c) == "N"
                       for c in T.ICON_SPECS[kind].frames)

    def test_hermes_and_integration_assets_present(self):
        assert (ROOT / "tuan_cli/tui/inputkit/hermes_mouse.py").exists()
        assert (ROOT / "docs/CLAUDE_TUI_INTEGRATION.md").exists()
        assert (ROOT / "docs/TUI_ICONS_AND_LAYOUT.md").exists()
