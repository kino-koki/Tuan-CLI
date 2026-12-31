"""迭代轮: TUI 布局 / 操作逻辑 / 动画 + 四类独立动态图标（SVG 源 + 终端帧）。

用户要求"输出 / 思考 / 调用工具 / 联网搜索都要独立可在终端中正常显示的
svg 图标（最好动态）"。终端不渲染 SVG, 故本轮交付两种同源形态:

- ``tui/icons/svg/*.svg``: 四类自包含 SMIL 动态 SVG (文档/网页/设计源);
- ``tui/icons/terminal.py``: 相位等价的 Braille 帧序列, 由既有心跳驱动,
  任意终端 (含 tmux/conpty/无字体环境) 都能正常显示且宽度恒为 1 列。

同时迭代: 对话区独立活动行、状态行/底栏/工具行图标化、``c-y`` 与 ``/icons``
档位操作、动画档与图标帧联动, 以及思考审计标题的独立图标。
"""
from __future__ import annotations

import os
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuan_cli.tui import icons  # noqa: E402
from tuan_cli.tui.icons import terminal as T  # noqa: E402
from tuan_cli.ui import prefs  # noqa: E402


def _tui(tmp_path):
    from tuan_cli.tui.tui import QxtTUI
    t = QxtTUI(on_submit=lambda _x: "ok", workspace=str(tmp_path))
    t._booting = False
    t._boot_error = None
    return t


class _App:
    def __init__(self):
        self.is_running = True
        self.clipboard = None

    def invalidate(self):
        pass


class _Ev:
    def __init__(self):
        self.app = _App()
        self.arg = 1
        self.current_buffer = None


# ============================================================ 1) SVG 资产
class TestSvgAssets:
    def test_four_independent_files(self):
        paths = [Path(T.svg_path(k)) for k in icons.ICON_KINDS]
        assert len(set(paths)) == 4
        assert all(p.exists() and p.suffix == ".svg" for p in paths)

    def test_each_svg_parses_and_is_animated(self):
        for kind in icons.ICON_KINDS:
            root = ET.parse(T.svg_path(kind)).getroot()
            assert root.tag.endswith("}svg") or root.tag == "svg"
            anims = [e for e in root.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert anims, f"{kind} 不是动态 SVG"
            assert any("indefinite" in (a.get("repeatCount") or "") for a in anims)
            assert (root.find("{http://www.w3.org/2000/svg}title") is not None)

    def test_svg_has_viewbox_and_label(self):
        for kind in icons.ICON_KINDS:
            root = ET.parse(T.svg_path(kind)).getroot()
            assert root.get("viewBox") == "0 0 24 24"
            assert kind in (root.get("aria-label") or "")


# ============================================================ 2) 终端帧
class TestTerminalFrames:
    def test_four_kinds_with_distinct_frames(self):
        assert icons.ICON_KINDS == ("output", "thinking", "tool", "search")
        sets = [set(icons.ICON_SPECS[k].frames) for k in icons.ICON_KINDS]
        assert all(len(icons.ICON_SPECS[k].frames) == T.FRAME_COUNT
                   for k in icons.ICON_KINDS)
        # 四类图案彼此可辨 (不是同一套 spinner 换个名字)
        for i in range(4):
            for j in range(i + 1, 4):
                assert sets[i] != sets[j]

    def test_braille_width_is_always_one_column(self):
        """终端正常显示的核心: 不用 emoji / ambiguous 宽度几何字符。"""
        for kind in icons.ICON_KINDS:
            for ch in icons.ICON_SPECS[kind].frames:
                assert 0x2800 <= ord(ch) <= 0x28FF
                assert unicodedata.east_asian_width(ch) == "N"

    def test_independent_labels_styles_svgs(self):
        assert len({icons.ICON_SPECS[k].label for k in icons.ICON_KINDS}) == 4
        assert len({icons.ICON_SPECS[k].style for k in icons.ICON_KINDS}) == 4
        assert len({icons.ICON_SPECS[k].svg for k in icons.ICON_KINDS}) == 4

    def test_glyph_and_unknown_failsafe(self):
        assert T.glyph("search", 3) == icons.ICON_SPECS["search"].frames[3]
        assert T.glyph("ghost", 99) == icons.ICON_SPECS["output"].frames[0]
        assert T.glyph("tool", 99) == icons.ICON_SPECS["tool"].frames[99 % 8]
        assert T.glyph("tool", 99) == icons.ICON_SPECS["tool"].frames[99 % 8]

    def test_icon_frame_profiles(self):
        assert T.icon_frame(5, "full", "dynamic") == 5
        # reduced 档不再二次降频: 心跳本身已放慢 4 倍
        assert T.icon_frame(5, "reduced", "dynamic") == 5
        assert T.icon_frame(5, "full", "static") == 0
        assert T.icon_frame(5, "off", "dynamic") == 0

    def test_icon_fragment_off_is_empty(self):
        assert T.icon_fragment("tool", 3, mode="off") == []
        frag = T.icon_fragment("search", 3, with_label=True)
        assert frag[0][0] == "class:iconsearch0" and frag[1][1] == "联网 "

    def test_detect_activity_priority(self):
        assert T.detect_activity(running=["web_search"]) == "search"
        assert T.detect_activity(running=["fetch_url"]) == "search"
        assert T.detect_activity(running=["read_file"]) == "tool"
        assert T.detect_activity(running=["联网搜索"]) == "search"
        # 工具优先于思考缓冲 (begin_tool 会同时置 _busy)
        assert T.detect_activity(running=["bash"], thinking=True) == "tool"
        assert T.detect_activity(thinking=True) == "thinking"
        assert T.detect_activity(streaming=True) == "output"
        assert T.detect_activity() is None

    def test_describe_icons_showable(self):
        lines = T.describe_icons("dynamic")
        assert len(lines) == 4
        assert all("svg/" in ln for ln in lines)
        assert all(unicodedata.east_asian_width(ln[0]) == "N" for ln in lines)
        assert "隐藏" in T.describe_icons("off")[0]


# ============================================================ 3) 档位偏好与操作逻辑
class TestIconModes:
    def setup_method(self):
        prefs.reset_for_tests()

    def teardown_method(self):
        prefs.reset_for_tests()
        os.environ.pop("TUAN_TUI_ICONS", None)

    def test_default_and_cycle(self):
        assert prefs.activity_icons() == "dynamic"
        assert [prefs.cycle_activity_icons() for _ in range(4)] == [
            "static", "off", "dynamic", "static"]

    def test_env_override_and_invalid(self, monkeypatch):
        monkeypatch.setenv("TUAN_TUI_ICONS", "static")
        assert prefs.activity_icons() == "static"
        prefs.reset_for_tests()
        monkeypatch.setenv("TUAN_TUI_ICONS", "???")
        assert prefs.activity_icons() == "dynamic"

    def test_set_invalid(self):
        assert prefs.set_activity_icons("???") == "dynamic"
        assert prefs.set_activity_icons("off") == "off"

    def test_cycle_icons_action_registered(self):
        from tuan_cli.tui.keybindings import ACTION_CONTEXTS, ACTION_SPECS
        assert ACTION_SPECS["cycle_icons"][0] == "c-y"
        assert ACTION_CONTEXTS["cycle_icons"] == "Global"

    def test_c_y_binding_cycles_mode(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        kb = t._build_keys()
        b = next(x for x in kb.bindings if tuple(x.keys) == ("c-y",))
        assert bool(b.filter())       # Global 上下文恒匹配
        before = prefs.activity_icons()
        b.handler(_Ev())
        assert prefs.activity_icons() != before
        assert "活动图标" in t._toast

    def test_icons_command_registered(self):
        from tuan_cli.cli import cmd_slash, slash_tier
        assert "/icons" in cmd_slash.SLASH_COMMAND_NAMES
        assert "/icons" in cmd_slash.list_slash_commands()
        assert "/icons" in cmd_slash.slash_command_meta()
        assert slash_tier.slash_command_tier("/icons") == "expert"
        assert "/icons" in slash_tier.filter_slash_commands(
            list(cmd_slash.SLASH_COMMAND_NAMES), include_expert=True)

    def test_icons_command_changes_mode(self):
        from tuan_cli.cli.cmd_slash import _handle_slash
        assert _handle_slash("/icons static", None, None, ".") is True
        assert prefs.activity_icons() == "static"
        assert _handle_slash("/icons toggle", None, None, ".") is True
        assert prefs.activity_icons() == "off"
        assert _handle_slash("/icons status", None, None, ".") is True
        assert prefs.activity_icons() == "off"
        assert _handle_slash("/icons nonsense", None, None, ".") is True
        assert prefs.activity_icons() == "off"


# ============================================================ 4) 布局与渲染
class TestLayout:
    @pytest.fixture(autouse=True)
    def _clean(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        prefs.reset_for_tests()
        yield
        prefs.reset_for_tests()

    def test_activity_kind_from_state(self, tmp_path):
        t = _tui(tmp_path)
        assert t._activity_kind() is None
        t._streaming = True
        assert t._activity_kind() == "output"
        t._streaming = False
        t._reason_full = "在想"
        assert t._activity_kind() == "thinking"
        t._running.append("web_search")
        assert t._activity_kind() == "search"

    def test_activity_line_and_off_mode(self, tmp_path):
        t = _tui(tmp_path)
        t._streaming = True
        t._stream_buf = "hi"
        line = t._activity_line()
        assert line and line[0][0] == "class:iconoutput0" and line[1][1] == "输出 "
        prefs.set_activity_icons("off")
        assert t._activity_line() is None

    def test_working_line_uses_category_icon(self, tmp_path):
        t = _tui(tmp_path)
        t._busy = True
        t._running = ["web_search"]
        parts = t._working_status_line()
        assert parts[0][0] == "class:iconsearch0"       # 联网搜索语义色
        assert parts[0][1] == T.motion_glyph("search", 0) + " "
        assert any("Working" in seg for _c, seg in parts)

    def test_working_line_falls_back_to_moon_when_off(self, tmp_path):
        from tuan_cli.tui.common import _MOON_FRAMES
        prefs.set_activity_icons("off")
        t = _tui(tmp_path)
        t._busy = True
        first = t._working_status_line()[0][1].strip()
        assert first in _MOON_FRAMES

    def test_footer_contains_activity_icon(self, tmp_path):
        t = _tui(tmp_path)
        t._busy = True
        t._running = ["read_file"]
        text = "".join(seg for _c, seg in t._render_footer())
        assert T.motion_glyph("tool", 0) in text
        assert "sync " + T.motion_glyph("tool", 0) in text  # 与模式徽标分开

    def test_streaming_screen_has_activity_line(self, tmp_path):
        t = _tui(tmp_path)
        t._streaming = True
        t._stream_buf = "正在输出的内容"
        screen = t._scrolled_lines()
        assert any(any("输出 " == seg for _c, seg in line) for line in screen
                   if isinstance(line, list))

    def test_tool_line_has_search_icon(self, tmp_path):
        t = _tui(tmp_path)
        t._running = ["web_search"]
        t._tool_start_times["web_search"] = __import__("time").monotonic()
        screen = t._scrolled_lines()
        lines = [line for line in screen if isinstance(line, list)]
        assert any(line and line[0][0] == "class:iconsearch0"
                   and line[0][1] == T.motion_glyph("search", 0) + " " for line in lines)

    def test_thinking_audit_title_has_icon(self, tmp_path):
        t = _tui(tmp_path)
        t._reason_full = "思考内容"
        t.end_stream()
        assert any("思考 (本轮)" in str(x[1]) and T.motion_glyph("thinking", 0) in str(x[1])
                   for x in t._audit_log if isinstance(x, tuple))

    def test_help_panel_mentions_c_y(self):
        from tuan_cli.tui.tui import QxtTUI
        groups = QxtTUI._HELP_GROUPS
        assert any(key == "c-y" for _g, items in groups for key, _d in items)


# ============================================================ 5) 动画联动与资产不退化
class TestAnimationAndAssets:
    def test_reduced_heartbeat_slower_but_frame_not_double_slowed(self):
        assert prefs.animation_interval("reduced", True, 0.09) == 0.36
        assert T.icon_frame(7, "reduced") == 7

    def test_off_animation_freezes_icon(self):
        assert T.icon_frame(7, "off") == 0
        assert T.icon_fragment("tool", 7, profile="off")[0][1] == T.motion_glyph("tool", 0) + " "

    def test_previous_round_assets_untouched(self):
        from tuan_cli.tui.keybindings import ACTION_SPECS
        for a in ("cycle_mode", "draft_stash", "copy_raw_markdown",
                  "export_transcript"):
            assert a in ACTION_SPECS
        assert prefs.animation_profile() in ("full", "reduced", "off")
        from tuan_cli.tui.footer_zones import ZONES
        assert [z.key for z in ZONES] == ["builtin", "safety", "extension", "right"]

    def test_hermes_mouse_contract_files_present(self):
        root = Path(__file__).resolve().parent.parent
        assert (root / "tuan_cli/tui/inputkit/hermes_mouse.py").exists()
        assert (root / "docs/HERMES_MOUSE_MAPPING.md").exists()
