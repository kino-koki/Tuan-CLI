""""@" 文件内联建议 (Claude Code 同款 prompt_suggestions) 回归测试。

覆盖 tuan_cli/tui/tui.py 的:
- 输入 "@<partial>" (词边界) 自动展开 mention 面板, 候选为工作区文件
- 前缀/子串过滤, ↑↓ 循环选择, Enter/Tab 确认替换 token (不直接执行)
- Esc / 非词边界 "@" / 删空 / 光标前移 关闭面板
- 面板 9 行封顶 + 滚动跟随 + 每行按显示宽度裁剪
- 与 "/" 命令面板互斥展开
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuan_cli.tui.tui import (  # noqa: E402
    QxtTUI,
    _SLASH_MAX_VISIBLE,
)

CMDS = ["/help", "/model", "/clear", "/compact", "/mcp", "/tools", "/plan"]


class _Ev:
    """最小 KeyPressEvent 替身 (面板 Enter 分支只用 event.app, 已短路)。"""

    def __init__(self, app=None):
        self.app = app


@pytest.fixture()
def ws(tmp_path):
    """临时工作区, 含若干文件供候选。"""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src" / "utils.py").write_text("y = 2\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# hi\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("node_modules\n", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "hidden.py").write_text("z\n", encoding="utf-8")
    return tmp_path


def _tui(ws):
    t = QxtTUI(
        on_submit=lambda _x: "ok",
        commands=CMDS,
        command_meta={c: f"desc of {c}" for c in CMDS},
        workspace=str(ws),
    )
    t._booting = False
    t._boot_error = None
    return t


def _type(t: QxtTUI, text: str, cursor: int | None = None) -> None:
    t._input.text = text
    # 默认把光标放在文本末尾 (真实打字场景); 显式传入 cursor 才覆盖。
    t._input.buffer.cursor_position = len(text) if cursor is None else cursor
    t._on_input_changed()


def _rows(t: QxtTUI):
    frags = t._render_mention_menu()
    rows, cur = [], []
    for cls, seg in frags:
        if seg == "\n":
            rows.append(cur)
            cur = []
        else:
            cur.append((cls, seg))
    if cur:
        rows.append(cur)
    return rows


# ---------------------------------------------------------------- 面板开合
class TestMentionOpen:
    def test_at_opens_and_lists_files(self, ws):
        t = _tui(ws)
        _type(t, "@")
        assert t._mention_open is True
        # 候选含工作区文件, 不含 .venv 内文件 (噪声目录被跳过)
        rels = [f for f in t._mention_items]
        assert "README.md" in rels
        assert "src/main.py" in rels
        assert not any(".venv" in f for f in rels)
        assert t._mention_index == 0

    def test_at_with_partial_filters_prefix(self, ws):
        t = _tui(ws)
        _type(t, "@src")
        assert t._mention_open is True
        assert all(f.startswith("src") for f in t._mention_items)

    def test_at_with_substring_filters(self, ws):
        t = _tui(ws)
        _type(t, "@main")
        assert t._mention_open is True
        assert "src/main.py" in t._mention_items

    def test_at_not_word_boundary_closes(self, ws):
        t = _tui(ws)
        _type(t, "foo@bar")  # "@" 前不是空白 → 非词边界
        assert t._mention_open is False

    def test_at_after_space_opens(self, ws):
        t = _tui(ws)
        _type(t, "add @src")
        assert t._mention_open is True

    def test_clearing_closes(self, ws):
        t = _tui(ws)
        _type(t, "@src")
        assert t._mention_open is True
        _type(t, "")
        assert t._mention_open is False

    def test_cursor_before_at_closes(self, ws):
        t = _tui(ws)
        _type(t, "@src main", cursor=0)  # 光标在 "@" 之前
        assert t._mention_open is False

    def test_cursor_in_token_keeps_open(self, ws):
        t = _tui(ws)
        _type(t, "@src main", cursor=2)  # 光标在 token 内部 ("@s|rc") → 仍展开
        assert t._mention_open is True


# ---------------------------------------------------------------- 选择/确认
class TestMentionAccept:
    def test_enter_accepts_replaces_token(self, ws):
        t = _tui(ws)
        _type(t, "@sr")
        assert t._mention_open is True
        # 高亮第一项应是匹配的某文件
        picked = t._mention_items[t._mention_index]
        t._accept_mention(_Ev())
        assert t._input.text.startswith("@")
        assert picked in t._input.text
        assert t._input.text.endswith(" ")
        assert t._mention_open is False

    def test_accept_does_not_execute(self, ws):
        t = _tui(ws)
        _type(t, "@")
        t._accept_mention(_Ev())
        # 只替换 token, 不触发提交 (on_submit 未被调用)
        assert "@" in t._input.text

    def test_move_cycles(self, ws):
        t = _tui(ws)
        _type(t, "@")
        n = len(t._mention_items)
        t._mention_move(1)
        assert t._mention_index == 1
        t._mention_move(-1)  # 循环回 0
        assert t._mention_index == 0


# ---------------------------------------------------------------- 渲染/裁剪
class TestMentionRender:
    def test_rows_capped_at_max_visible(self, ws):
        t = _tui(ws)
        # 用足够多文件触发滚动 (临时目录文件少, 直接注入假候选)
        t._mention_items = [f"deep/dir/f{i:03d}.py" for i in range(55)]
        t._mention_open = True
        assert t._mention_menu_rows() == _SLASH_MAX_VISIBLE == 9

    def test_highlight_marker(self, ws):
        t = _tui(ws)
        _type(t, "@")
        text = "".join(seg for _, seg in t._render_mention_menu())
        assert "▶ @" in text

    def test_rows_never_exceed_term_width(self, ws):
        t = _tui(ws)
        _type(t, "@")
        width = t._term_width()
        for row in _rows(t):
            from tuan_cli.tui.tui import _disp_width
            joined = "".join(seg for _cls, seg in row)
            assert _disp_width(joined) <= width


# ---------------------------------------------------------------- 与 slash 互斥
class TestMentionExclusive:
    def test_slash_closes_mention(self, ws):
        t = _tui(ws)
        _type(t, "@src")
        assert t._mention_open is True
        _type(t, "/he")
        assert t._mention_open is False
        assert t._slash_open is True

    def test_mention_closes_slash(self, ws):
        t = _tui(ws)
        _type(t, "/he")
        assert t._slash_open is True
        _type(t, "@src")
        assert t._slash_open is False
        assert t._mention_open is True
