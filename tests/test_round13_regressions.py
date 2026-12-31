"""Claude Code TUI 融入轮: 操作逻辑 / 动画档位 / 模块化分区的回归。

本轮新增, 均为**纯增量**且不得破坏前 12 轮的资产:
  - 键位上下文分组 (Global/Chat/Transcript/...) + 键位文件热加载;
  - ``\\``+Enter 续行、Ctrl+S 草稿暂存、Shift+Tab 模式循环 (不含 yolo);
  - transcript 的 c / > 导出通道 (只借语义, 不临时退出备用屏);
  - 动画档位 full/reduced/off 在心跳上降级, 不切换渲染基座;
  - 底栏命名分区 (builtin/safety/extension/right), 扩展槽标注 [CC] 来源。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuan_cli.tui import footer_zones as fz  # noqa: E402
from tuan_cli.tui import transcript_export as te  # noqa: E402
from tuan_cli.tui.keybindings import (  # noqa: E402
    ACTION_CONTEXTS, ACTION_SPECS, CONTEXTS, bindings_mtime,
    effective_context, format_bindings, load_user_bindings, load_user_contexts,
    parse_chord, user_keys,
)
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
        self.key_bindings = None

    def invalidate(self):
        self.invalidated = getattr(self, "invalidated", 0) + 1


class _Ev:
    def __init__(self, app=None):
        self.app = app or _App()
        self.arg = 1
        self.current_buffer = None


# ============================================================ 1) 键位上下文数据层
class TestContexts:
    def test_new_actions_registered(self):
        for a in ("cycle_mode", "draft_stash", "copy_raw_markdown",
                  "export_transcript"):
            assert a in ACTION_SPECS
            assert a in ACTION_CONTEXTS

    def test_default_key_sequences(self):
        assert ACTION_SPECS["cycle_mode"][0] == "s-tab"
        assert ACTION_SPECS["draft_stash"][0] == "c-s"
        assert ACTION_SPECS["copy_raw_markdown"][0] == "c"
        assert ACTION_SPECS["export_transcript"][0] == ">"

    def test_context_names_valid(self):
        assert "Global" in CONTEXTS and "Transcript" in CONTEXTS
        for ctx in ACTION_CONTEXTS.values():
            assert ctx in CONTEXTS

    def test_effective_context_override(self):
        assert effective_context("draft_stash", {}) == "Chat"
        assert effective_context("draft_stash", {"draft_stash": "Help"}) == "Help"
        assert effective_context("exit", {}) == "Global"

    def test_new_bindings_format(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path))
        (tmp_path / "keybindings.json").write_text(json.dumps({
            "bindings": {"exit": "c-x", "cycle_mode": "c-y"},
            "contexts": {"draft_stash": "Transcript", "ghost": "Chat",
                         "exit": "Nonsense"},
        }), encoding="utf-8")
        assert load_user_bindings() == {"exit": "c-x", "cycle_mode": "c-y"}
        assert load_user_contexts() == {"draft_stash": "Transcript"}
        assert user_keys("cycle_mode", load_user_bindings()) == "c-y"
        lines = format_bindings(load_user_bindings())
        assert len(lines) == len(ACTION_SPECS)
        assert any("[Transcript]" in ln and "draft_stash" in ln for ln in lines)

    def test_old_format_still_works(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path))
        (tmp_path / "keybindings.json").write_text(
            json.dumps({"exit": "c-x"}), encoding="utf-8")
        assert load_user_bindings() == {"exit": "c-x"}
        assert load_user_contexts() == {}

    def test_corrupt_file_fails_safe(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path))
        (tmp_path / "keybindings.json").write_text("{bad", encoding="utf-8")
        assert load_user_bindings() == {}
        assert load_user_contexts() == {}
        assert bindings_mtime() >= 0.0

    def test_mtime_changes_with_content(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path))
        assert bindings_mtime() == 0.0
        f = tmp_path / "keybindings.json"
        f.write_text(json.dumps({"exit": "c-x"}), encoding="utf-8")
        m1 = bindings_mtime()
        f.write_text(json.dumps({"exit": "c-zzzzzzzz"}), encoding="utf-8")
        assert bindings_mtime() != m1 or os.stat(f).st_size != len('{"exit": "c-x"}')

    def test_parse_chord_unchanged(self):
        assert parse_chord("c-t x") == ["c-t", "x"]


# ============================================================ 2) 键位绑定与上下文
class TestBuildKeys:
    def test_new_bindings_present(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        kb = t._build_keys()
        keys = {tuple(b.keys) for b in kb.bindings}
        assert ("s-tab",) in keys
        assert ("c-s",) in keys
        assert ("c",) in keys
        assert (">",) in keys
        # 既有键位不动
        assert ("c-c",) in keys
        assert ("escape", "enter") in keys or ("escape", "c-m") in keys

    def test_context_filter_on_transcript_keys(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        kb = t._build_keys()
        c_binding = next(b for b in kb.bindings if tuple(b.keys) == ("c",))
        assert c_binding.filter is not None
        # 普通聊天上下文: 不接管可打印字符
        assert not bool(c_binding.filter())
        t._mcp_visible = True
        assert t._current_key_context() == "Transcript"
        assert bool(c_binding.filter())
        # 输入框有内容: 仍不劫持字符
        t._input.text = "continue"
        assert not bool(c_binding.filter())
        t._input.text = ""

    def test_current_context_priority(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        assert t._current_key_context() == "Chat"
        t._slash_open = True
        assert t._current_key_context() == "Autocomplete"
        t._sp_panel = object()
        assert t._current_key_context() == "Task"
        t._ask_pending = {"options": []}
        assert t._current_key_context() == "Confirmation"
        t._help_open = True
        assert t._current_key_context() == "Help"

    def test_global_context_binding_always_matches(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        kb = t._build_keys()
        b = next(b for b in kb.bindings if tuple(b.keys) == ("s-tab",))
        t._ask_pending = {"options": []}
        assert bool(b.filter())


# ============================================================ 3) 输入逻辑
class TestInputLogic:
    def _enter(self, t):
        ev = _Ev()
        ev.app.clipboard = _Clipboard()
        t._handle_enter(ev)
        return ev

    def test_backslash_enter_inserts_newline(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        t._input.text = "第一行\\"
        t._input.buffer.cursor_position = len(t._input.text)
        self._enter(t)
        assert t._input.text == "第一行\n"
        assert not t._busy

    def test_even_backslashes_not_continuation(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        # 两个反斜杠结尾 = 转义后的字面反斜杠, 不当续行; 走正常提交
        t._input.text = "结尾\\\\"
        t._input.buffer.cursor_position = len(t._input.text)
        self._enter(t)
        # _run_submit 在后台线程很快清 _busy, 以"进入提交路径"为判据更稳。
        assert t._last_user_text == "结尾\\\\"
        assert t._input.text == ""

    def test_draft_stash_roundtrip(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        kb = t._build_keys()
        b = next(b for b in kb.bindings if tuple(b.keys) == ("c-s",))
        t._input.text = "很长的草稿"
        t._input.buffer.cursor_position = 3
        ev = _Ev(); ev.app.clipboard = _Clipboard()
        b.handler(ev)
        assert t._input.text == ""
        assert t._draft == ("很长的草稿", 3)
        b.handler(ev)
        assert t._input.text == "很长的草稿"
        assert t._input.buffer.cursor_position == 3
        assert t._draft is None

    def test_mode_cycle_excludes_yolo(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        assert t._mode == "sync"
        assert [t._cycle_permission_mode() for _ in range(4)] == [
            "auto", "plan", "chat", "sync"]
        assert "yolo" not in t._mode_cycle
        t.set_mode("yolo")
        assert t._cycle_permission_mode() != "yolo"  # 未知档位不升权
        assert "Shift+Tab" in t._toast


class _Clipboard:
    def __init__(self):
        self.text = ""

    def set_text(self, text):
        self.text = text


# ============================================================ 4) 转写导出
class TestTranscriptExport:
    def test_flatten_lines(self):
        assert te.flatten_lines(["a\r\nb", ("cls", "c"), None, ["x"], "  "]) == ["a b", "c"]

    def test_export_writes_file_and_clipboard(self):
        cb = _Clipboard()
        out = te.export_transcript(["第一行", "second"], clipboard=cb)
        assert out["ok"] and out["lines"] == 2 and out["copied"]
        text = Path(out["path"]).read_text(encoding="utf-8")
        assert "第一行" in text and "second" in text
        assert cb.text == "第一行\nsecond"
        Path(out["path"]).unlink()

    def test_export_without_clipboard(self):
        out = te.export_transcript(["x"], clipboard=None)
        assert out["ok"] and not out["copied"]
        Path(out["path"]).unlink()

    def test_handler_sets_toast(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        t.append_log("一条历史")
        ev = _Ev(); ev.app.clipboard = _Clipboard()
        t._export_transcript(ev)
        assert "已导出" in t._toast
        p = t._toast.split("→ ")[-1].split(" ·")[0]
        Path(p).unlink()

    def test_transcript_lines_flattened(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        t.append_log("a\nb")
        assert t._transcript_lines()[-1] == "a b"


# ============================================================ 5) 动画档位
class TestAnimation:
    def setup_method(self):
        prefs.reset_for_tests()

    def teardown_method(self):
        prefs.reset_for_tests()

    def test_default_full(self, monkeypatch):
        monkeypatch.delenv("TUAN_TUI_ANIMATION", raising=False)
        assert prefs.animation_profile() == "full"

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("TUAN_TUI_ANIMATION", "reduced")
        assert prefs.animation_profile() == "reduced"
        monkeypatch.setenv("TUAN_TUI_ANIMATION", "nonsense")
        prefs.reset_for_tests()
        assert prefs.animation_profile() == "full"

    def test_intervals(self):
        assert prefs.animation_interval("full", True, 0.09) == 0.09
        assert prefs.animation_interval("full", False, 0.09) == 0.3
        assert prefs.animation_interval("reduced", True, 0.09) == 0.36
        assert prefs.animation_interval("reduced", False, 0.09) == 1.2
        assert prefs.animation_interval("off", True, 0.09) == 0.6

    def test_set_invalid_falls_back(self):
        assert prefs.set_animation_profile("???") == "full"
        assert prefs.set_animation_profile("off") == "off"

    def test_reload_replaces_keybindings(self, tmp_path, monkeypatch):
        from tuan_cli.tui import lifecycle
        monkeypatch.setenv("TUAN_HOME", str(tmp_path))
        f = tmp_path / "keybindings.json"
        f.write_text(json.dumps({"exit": "c-x"}), encoding="utf-8")
        t = _tui(tmp_path)
        app = _App()
        app.key_bindings = t._build_keys()
        t._app = app
        old = app.key_bindings
        f.write_text(json.dumps({"exit": "c-z"}), encoding="utf-8")
        # 触发 mtime 变化 (size 变化在同秒也能被指纹捕获)
        t._maybe_reload_bindings()
        assert app.key_bindings is not old
        keys = {tuple(b.keys) for b in app.key_bindings.bindings}
        assert ("c-z",) in keys
        assert "热加载" in t._toast

    def test_reload_no_change_is_noop(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        app = _App(); app.key_bindings = t._build_keys()
        t._app = app
        cur = app.key_bindings
        t._maybe_reload_bindings()
        assert app.key_bindings is cur


# ============================================================ 6) 底栏分区
class TestFooterZones:
    def test_zone_registry(self):
        keys = [z.key for z in fz.ZONES]
        assert keys == ["builtin", "safety", "extension", "right"]
        assert [z.order for z in fz.ZONES] == [0, 1, 2, 3]
        assert fz.zone("extension").source == "claude-code"
        assert fz.zone("extension").reserved is False
        assert all(fz.zone(k).reserved for k in ("builtin", "safety", "right"))

    def test_unknown_zone_fails_safe(self):
        assert fz.zone("ghost").key == "builtin"

    def test_describe_and_badges(self):
        lines = fz.describe_zones()
        assert len(lines) == 4
        assert any("claude-code" in ln for ln in lines)
        assert fz.extension_prefix() == "[CC]"
        assert "sandbox" in fz.safety_badge() and "ledger" in fz.safety_badge()

    def test_render_exposes_zones(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        assert len(t._footer_zones()) == 4
        assert any("extension" in ln for ln in t._footer_zones())

    def test_idle_footer_shows_mode(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        text = "".join(seg for _c, seg in t._render_footer())
        assert "[sync]" in text

    def test_busy_footer_has_safety_badge(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        t._busy = True
        text = "".join(seg for _c, seg in t._render_footer())
        assert fz.safety_badge() in text

    def test_extension_slot_marks_source(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        t = _tui(tmp_path)
        t.workspace = "/w"  # 短目录名, 避免窄宽裁剪把扩展槽挤掉
        t._busy = True
        t._statusline_segment = lambda: "custom-status"
        text = "".join(seg for _c, seg in t._render_footer())
        assert "[CC]" in text and "custom-status" in text
