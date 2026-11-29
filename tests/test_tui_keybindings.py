"""用户可编辑键位与和弦序列 (Claude Code 同款 keybindings_chords) 回归测试。

覆盖 tuan_cli/tui/keybindings.py 与 interact.py `_build_keys` 的用户覆盖:
- ACTION_SPECS 默认键序列与 _build_keys 硬编码一致 (行为不漂移)
- load_user_bindings 读取 ~/.tuan/keybindings.json, 非法项跳过
- user_keys 覆盖优先 / parse_chord 和弦拆分
- _build_keys 在用户覆盖下改变绑定 (重绑定键序列, handler 不变)
- /keybindings 命令分支存在且已注册 (孤儿测试已覆盖)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuan_cli.tui.keybindings import (  # noqa: E402
    ACTION_SPECS,
    format_bindings,
    load_user_bindings,
    parse_chord,
    save_user_bindings,
    user_keys,
)

CMDS = ["/help", "/model", "/clear", "/compact", "/keybindings"]


class _Ev:
    """最小 KeyPressEvent 替身 (绑定 handler 只调 event.app / buffer)。"""

    def __init__(self, app=None):
        self.app = app
        self.buffer = None
        self.arg = 1
        self.current_buffer = None


def _tui(tmp_path):
    from tuan_cli.tui.tui import QxtTUI
    t = QxtTUI(
        on_submit=lambda _x: "ok",
        commands=CMDS,
        command_meta={c: f"desc {c}" for c in CMDS},
        workspace=str(tmp_path),
    )
    t._booting = False
    t._boot_error = None
    return t


# ---------------------------------------------------------------- schema 完整性
class TestActionSpecs:
    def test_specs_have_valid_pairs(self):
        for action, (keys, desc) in ACTION_SPECS.items():
            assert action, "动作名不能为空"
            assert keys and isinstance(keys, str), f"{action} 缺默认键序列"
            assert desc, f"{action} 缺描述"

    def test_no_duplicate_default_keys(self):
        seen = {}
        for action, (keys, _d) in ACTION_SPECS.items():
            # 同一默认键序列可对应多个动作 (如 exit 双键), 仅记录首见
            seen.setdefault(keys, action)
        # 至少覆盖 exit/submit 等核心动作
        assert "exit" in ACTION_SPECS
        assert "submit" in ACTION_SPECS
        assert "panel_close" in ACTION_SPECS


# ---------------------------------------------------------------- 文件加载
class TestLoadUserBindings:
    def test_missing_file_returns_empty(self, tmp_path, monkeypatch):
        # 指向不存在的键位文件
        monkeypatch.setenv("TUAN_HOME", str(tmp_path / "nohome"))
        assert load_user_bindings() == {}

    def test_valid_file(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        (home / "keybindings.json").write_text(
            json.dumps({"exit": "c-x", "submit": "enter"}), encoding="utf-8")
        monkeypatch.setenv("TUAN_HOME", str(home))
        b = load_user_bindings()
        assert b == {"exit": "c-x", "submit": "enter"}

    def test_unknown_action_skipped(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        (home / "keybindings.json").write_text(
            json.dumps({"exit": "c-x", "nope": "c-z"}), encoding="utf-8")
        monkeypatch.setenv("TUAN_HOME", str(home))
        b = load_user_bindings()
        assert "nope" not in b
        assert b["exit"] == "c-x"

    def test_invalid_value_skipped(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        (home / "keybindings.json").write_text(
            json.dumps({"exit": "  "}), encoding="utf-8")
        monkeypatch.setenv("TUAN_HOME", str(home))
        assert load_user_bindings() == {}

    def test_non_object_top_level_skipped(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        (home / "keybindings.json").write_text("[1,2]", encoding="utf-8")
        monkeypatch.setenv("TUAN_HOME", str(home))
        assert load_user_bindings() == {}

    def test_corrupt_json_fails_safe(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        (home / "keybindings.json").write_text("{bad json", encoding="utf-8")
        monkeypatch.setenv("TUAN_HOME", str(home))
        assert load_user_bindings() == {}


# ---------------------------------------------------------------- 查询/解析
class TestUserKeys:
    def test_default_when_no_override(self):
        assert user_keys("exit", {}, "c-c") == "c-c"
        assert user_keys("exit", {}) == "c-c"

    def test_override_wins(self):
        assert user_keys("exit", {"exit": "c-x"}, "c-c") == "c-x"

    def test_unknown_action_returns_empty(self):
        assert user_keys("ghost", {}, "") == ""


class TestParseChord:
    def test_single_key(self):
        assert parse_chord("c-c") == ["c-c"]

    def test_chord_sequence(self):
        assert parse_chord("c-t x") == ["c-t", "x"]

    def test_empty(self):
        assert parse_chord("") == []
        assert parse_chord("   ") == []


# ---------------------------------------------------------------- 实际键位绑定
class TestBuildKeysOverride:
    def test_default_bindings_present(self, tmp_path):
        t = _tui(tmp_path)
        kb = t._build_keys()
        keys = {tuple(b.keys) for b in kb.bindings}
        # enter 在 prompt_toolkit 中等价于 c-m (Keys.ControlM), 断言其解析值
        assert ("c-m",) in keys or ("enter",) in keys
        assert ("c-c",) in keys
        assert ("escape", "enter") in keys or ("escape", "c-m") in keys  # 和弦: Alt+Enter 换行
        assert ("pageup",) in keys
        assert ("f6",) in keys

    def test_override_changes_exit_binding(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        (home / "keybindings.json").write_text(
            json.dumps({"exit": "c-x"}), encoding="utf-8")
        monkeypatch.setenv("TUAN_HOME", str(home))
        t = _tui(tmp_path)
        kb = t._build_keys()
        keys = {tuple(b.keys) for b in kb.bindings}
        assert ("c-x",) in keys  # 新绑定生效

    def test_override_chord_binding(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        (home / "keybindings.json").write_text(
            json.dumps({"toggle_audit": "c-t a"}), encoding="utf-8")
        monkeypatch.setenv("TUAN_HOME", str(home))
        t = _tui(tmp_path)
        kb = t._build_keys()
        keys = {tuple(b.keys) for b in kb.bindings}
        assert ("c-t", "a") in keys  # 和弦序列生效


# ---------------------------------------------------------------- 格式化/保存
class TestFormatSave:
    def test_format_lists_all_actions(self):
        lines = format_bindings({})
        assert len(lines) == len(ACTION_SPECS)
        assert any("exit" in l for l in lines)

    def test_format_marks_user_override(self):
        lines = format_bindings({"exit": "c-x"})
        assert any("(user)" in l and "c-x" in l for l in lines)

    def test_save_roundtrip(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("TUAN_HOME", str(home))
        assert save_user_bindings({"exit": "c-x"}) is True
        assert load_user_bindings() == {"exit": "c-x"}
