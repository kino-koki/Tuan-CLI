"""多行输入回归 (Claude Code / Codex 同款: Alt+Enter / Ctrl+J 换行, Enter 提交)。

覆盖:
  1. 输入框以 multiline=True 构造 (pt 3.0.53 下 _newline 只在 multiline 时生效)
  2. Alt+Enter (escape+enter) 与 Ctrl+J 绑定为插入换行 (event.current_buffer.newline)
  3. Enter 仍绑定为提交 (kb.add("enter") 覆盖 pt 默认的 is_multiline new-line)
  4. 高度随显式 \n 行数增长 (1..10), 驱动 Dimension.preferred
"""
from __future__ import annotations

from typing import Any, Optional

import pytest

pt = pytest.importorskip("prompt_toolkit")  # noqa: F401
from prompt_toolkit.layout import Dimension  # noqa: E402

from tuan_cli.tui.tui import QxtTUI  # noqa: E402


def _make_tui() -> QxtTUI:
    class _Ctx:  # pragma: no cover - 桩
        confirm = None

    class _Agent:  # pragma: no cover - 桩
        ctx = _Ctx()
        plan_mode = False

    class _Cfg:  # pragma: no cover - 桩
        _d = {"model.provider": "x", "model.model": "y", "agent.effort": "high"}

        def get(self, k: str, d: Any = None) -> Any:
            return self._d.get(k, d)

        def api_key(self) -> Optional[str]:
            return None

    tui = QxtTUI(
        on_submit=lambda s: "ok",
        title="t",
        workspace=".",
        on_cancel=lambda: None,
        on_command=lambda c: None,
    )
    tui.set_ready(_Cfg(), _Agent(), ".")
    # KeyBindings 通过 Application(key_bindings=...) 注入, 存取走 app.key_bindings
    tui._kb = tui._app.key_bindings
    return tui


class TestMultilineInputEnabled:
    def test_buffer_is_multiline(self):
        """pt 3.0.53 把 multiline 存为 Filter(Always==True), 非裸 bool。"""
        from prompt_toolkit.filters import Always
        tui = _make_tui()
        ml = tui._input.buffer.multiline
        assert bool(ml()) is True, "buffer.multiline 应求值为 True"

    def _bindings_by_key(self, tui: QxtTUI) -> dict[str, list]:
        """收集所有 kb 绑定, 以 key 字符串索引 (兼容 "enter" / Keys.ControlM 双重表示)。"""
        kb = tui._app.key_bindings
        out: dict[str, list] = {}
        for b in kb.bindings:
            for k in b.keys:
                key_str = str(getattr(k, "value", k))
                out.setdefault(key_str, []).append(b)
        return out

    def test_enter_still_bound_for_submit(self):
        """Enter (ControlM) 仍绑定到提交逻辑 (_handle_enter), 非默认换行。

        handler 是 interact.py 里匿名的内嵌 `def _(event)` 调用 self._handle_enter,
        __name__ 是 "_"。用 handler 源码文本确认调用 _handle_enter。
        """
        import inspect
        tui = _make_tui()
        handlers = tui._app.key_bindings.get_bindings_for_keys((pt.keys.Keys.ControlM,))
        assert handlers, "Enter (ControlM) 应有绑定"
        # 至少有一个 handler 调用 self._handle_enter
        assert any(
            "_handle_enter" in inspect.getsource(b.handler)
            for b in handlers
        ), "Enter 的处理应调用 self._handle_enter (提交), 非默认 newline"

    def test_alt_enter_inserts_newline(self):
        """Alt+Enter (Escape, ControlM) → buffer.newline (不提交)。"""
        tui = _make_tui()
        nl = tui._app.key_bindings.get_bindings_for_keys(
            (pt.keys.Keys.Escape, pt.keys.Keys.ControlM))
        assert nl, "Alt+Enter (Escape, ControlM) 应有换行绑定"

    def test_ctrl_j_inserts_newline(self):
        """Ctrl+J (c-j, \n) 是所有终端都可达的换行兜底键。"""
        tui = _make_tui()
        bindings = self._bindings_by_key(tui)
        assert bindings.get("c-j"), "Ctrl+J (c-j) 应有换行绑定"


class TestMultilineHeight:
    def test_empty_input_height_is_one(self):
        tui = _make_tui()
        tui._input.text = ""
        assert tui._input_preferred_height() == 1

    def test_single_newline_gives_two_rows(self):
        tui = _make_tui()
        tui._input.text = "line one\nline two"
        assert tui._input_preferred_height() == 2

    def test_height_capped_at_ten(self):
        tui = _make_tui()
        tui._input.text = "\n".join(f"l{i}" for i in range(50))
        assert tui._input_preferred_height() == 10

    def test_height_never_below_one(self):
        tui = _make_tui()
        tui._input.text = "single line, no newline"
        assert tui._input_preferred_height() == 1

    def test_dimension_bounds(self):
        """TextArea 的 height 应是 1..10 的 Dimension (非固定 int)。

        pt 3.0.53 把 height 存在 Window 上 (TextArea 不直接存)。
        """
        tui = _make_tui()
        h = tui._input.window.height
        # preferred 必须是可调用对象: 每次布局期重新按当前文本求值,
        # 固定快照会导致输入多行后高度不再增长。
        assert callable(h), "height 应是布局期 callable, 而不是构造时固化"
        h = h()
        assert isinstance(h, Dimension)
        assert h.min == 1 and h.max == 10
        assert h.preferred == tui._input_preferred_height()
        tui._input.text = "a\nb\nc"
        assert h.preferred == 1  # 已固化的快照不应变化 —— 布局期会重新调用
        assert tui._input.window.height().preferred == 3


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
