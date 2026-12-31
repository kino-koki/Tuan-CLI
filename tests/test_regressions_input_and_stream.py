"""继续完善轮: 三条真实缺口的回归锁定。

B. KernelModelAdapter 的 stream=False 契约 (非流式不回调 token, 避免重复上屏)
C. 1002/1003 拖拽档松手不误触卡片/菜单选项
E. /mouse 在非 TUI 会话下不谎称"已切换", 落盘失败要明说
"""
from __future__ import annotations

import pytest
from prompt_toolkit.data_structures import Point
from prompt_toolkit.key_binding.key_processor import KeyPress
from prompt_toolkit.keys import Keys
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType

from tuan_cli.cli import cmd_slash


class _FakeEvent:
    """最小 KeyPressEvent 替身: 只需 app.invalidate 与 data。"""

    def __init__(self, keypress):
        self.data = keypress.data
        self.key_sequence = keypress.key
        self.invalidated = 0
        self.app = self

    def invalidate(self):
        self.invalidated += 1


def _mouse_ev(etype, x=10, y=10, channel=Keys.WindowsMouseEvent):
    me = MouseEvent(position=Point(x=x, y=y), event_type=etype,
                    button=MouseButton.LEFT, modifiers=frozenset())
    return _FakeEvent(KeyPress(channel, me))


def _mouse_handler(tui):
    kb = tui._build_keys()
    names = (Keys.WindowsMouseEvent.value, Keys.Vt100MouseEvent.value)
    handlers = [b.handler for b in kb.bindings
                if b.keys and str(getattr(b.keys[0], "value", "")) in names]
    assert handlers, "鼠标通道未注册绑定"
    return handlers[-1]


def _tui():
    from tests.test_tui_mouse_wheel import _tui as _make_tui
    return _make_tui()


# ============================================================ B: kernel stream 契约
def test_kernel_adapter_stream_false_does_not_callback(monkeypatch):
    from tuan_cli.models import kernel_adapter as ka

    seen = []

    class _Msg:
        content = "完整答案"
        tool_calls = []

        def text_content(self):
            return "完整答案"

    class _Usage:
        def to_dict(self):
            return {"prompt_tokens": 1}

    class _Result:
        message = _Msg()
        finish_reason = "stop"
        usage = _Usage()

    def fake_run_generate(provider, system, tools, history, callbacks, options):
        seen.append(callbacks)
        # generate() 内部总是 async for, 有回调就会沿途触发
        if callbacks.on_token:
            callbacks.on_token("片")
        if callbacks.on_reasoning:
            callbacks.on_reasoning("思")
        return _Result()

    monkeypatch.setattr(ka, "_run_generate", fake_run_generate)
    adapter = ka.KernelModelAdapter(object(), model="fake")

    tokens, reasons = [], []
    resp = adapter.chat([{"role": "user", "content": "hi"}], stream=False,
                        on_token=tokens.append, on_reason=reasons.append)
    assert resp.content == "完整答案"
    assert tokens == [] and reasons == [], "非流式模式不得再回调 token (会重复上屏)"
    assert seen[0].on_token is None and seen[0].on_reasoning is None

    tokens2 = []
    adapter.chat([{"role": "user", "content": "hi"}], stream=True,
                 on_token=tokens2.append)
    assert tokens2 == ["片"], "stream=True 时回调必须照常"


# ============================================================ C: 拖拽不误触点击
def test_drag_does_not_trigger_click(monkeypatch):
    tui = _tui()
    tui.set_mouse_tracking("all")
    handler = _mouse_handler(tui)
    called = []
    monkeypatch.setattr(tui, "_on_click",
                        lambda ev, pos=None: called.append(pos) or True)

    # 正常点击: 按下与释放同点 → 触发一次
    handler(_mouse_ev(MouseEventType.MOUSE_DOWN))
    handler(_mouse_ev(MouseEventType.MOUSE_UP))
    assert len(called) == 1

    # 拖拽选择: DOWN → button-motion MOVE → 异点 UP → 不得触发
    handler(_mouse_ev(MouseEventType.MOUSE_DOWN))
    handler(_mouse_ev(MouseEventType.MOUSE_MOVE, x=20, y=12))
    handler(_mouse_ev(MouseEventType.MOUSE_UP, x=20, y=12))
    assert len(called) == 1, "拖选松手落在卡片行上会误触选项"

    # 按下后异点释放 (无 MOVE 上报的终端) 也不算点击
    handler(_mouse_ev(MouseEventType.MOUSE_DOWN, x=3, y=3))
    handler(_mouse_ev(MouseEventType.MOUSE_UP, x=9, y=9))
    assert len(called) == 1

    # 之后再来一次正常点击仍然可用 (状态不粘滞)
    handler(_mouse_ev(MouseEventType.MOUSE_DOWN))
    handler(_mouse_ev(MouseEventType.MOUSE_UP))
    assert len(called) == 2


def test_wheel_mode_ignores_clicks(monkeypatch):
    """wheel 档不使用点击映射, 交回终端原生复制手势。"""
    tui = _tui()
    tui.set_mouse_tracking("wheel")
    handler = _mouse_handler(tui)
    called = []
    monkeypatch.setattr(tui, "_on_click",
                        lambda ev, pos=None: called.append(pos) or True)
    handler(_mouse_ev(MouseEventType.MOUSE_DOWN))
    assert handler(_mouse_ev(MouseEventType.MOUSE_UP)) is NotImplemented
    assert called == []


def test_drag_guard_does_not_break_wheel_scroll(monkeypatch):
    """加了按下/释放判定后, 滚轮仍必须照常翻历史。"""
    tui = _tui()
    tui.set_mouse_tracking("all")
    tui._scroll_to_bottom()
    before = tui._scroll_state()[1]
    handler = _mouse_handler(tui)
    handler(_mouse_ev(MouseEventType.MOUSE_DOWN))
    handler(_mouse_ev(MouseEventType.MOUSE_MOVE, x=20, y=12))
    handler(_mouse_ev(MouseEventType.MOUSE_UP, x=20, y=12))
    # SGR 滚轮上滚 (button 64)
    handler(_FakeEvent(KeyPress(Keys.Vt100MouseEvent, "\x1b[<64;40;10M")))
    assert tui._scroll_state()[1] < before


# ============================================================ E: /mouse 提示诚实性
def _capture_ui(monkeypatch):
    class _UI:
        def __init__(self):
            self.lines = []

        def info(self, text):
            self.lines.append(text)

        def current_mouse_tracking(self):
            raise RuntimeError("no TUI")

        def set_mouse_tracking(self, mode):
            raise RuntimeError("no TUI")

    ui = _UI()
    monkeypatch.setattr(cmd_slash, "ui", ui)
    return ui


def test_mouse_slash_non_tui_honest_message(monkeypatch, tmp_path):
    from tuan_cli.config.loader import Config

    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "tuanhome"))
    cfg = Config(bare=True)
    ui = _capture_ui(monkeypatch)
    assert cmd_slash._handle_slash("/mouse wheel", object(), cfg, str(tmp_path)) is True
    joined = " ".join(ui.lines)
    assert "当前非 TUI 会话" in joined, joined
    assert "已切换为" not in joined, "无渲染层时不能谎称当前会话已生效"
    assert cfg.get("ui.mouse_tracking") == "wheel"


def test_mouse_slash_reports_persist_failure(monkeypatch, tmp_path):
    class _Cfg:
        last_write_persisted = False

        def get(self, k, d=None):
            return d

        def set_user(self, k, v):
            self.last_write_persisted = False

    ui = _capture_ui(monkeypatch)
    assert cmd_slash._handle_slash("/mouse off", object(), _Cfg(), str(tmp_path)) is True
    joined = " ".join(ui.lines)
    assert "落盘失败" in joined and "不会保留" in joined, joined
