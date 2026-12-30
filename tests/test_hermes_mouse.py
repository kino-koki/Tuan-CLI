"""Hermes Agent TUI 键鼠映射回归测试 (行为契约移植)。

覆盖: 加速状态机 native / xterm.js 双路径、bounce / wheel-mode、frac 携带、
precision mode、速度旋钮、分级跟踪四态、DECSET/DECRST 序列、以及
"真实 SGR 序列 → 绑定 → 解码 → 视口" 的端到端链路 (旧测试只测内部函数)。
"""
from __future__ import annotations

import pytest
from prompt_toolkit.data_structures import Point
from prompt_toolkit.key_binding.key_processor import KeyPress
from prompt_toolkit.keys import Keys
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType

from tuan_cli.tui.inputkit.hermes_mouse import (
    PrecisionWheel, compute_wheel_step, describe_mouse_tracking,
    has_precision_modifier, init_wheel_accel, init_wheel_accel_for_host,
    mouse_tracking_sequences, normalize_mouse_tracking, page_step,
    read_scroll_speed_base, reset_mouse_tracking_sequences,
    resolve_mouse_tracking, tracking_allows_buttons,
)
from tuan_cli.tui.tui import QxtTUI


class _FakeEvent:
    def __init__(self, keypress):
        self.data = keypress.data
        self.key_sequence = keypress.key
        self.invalidated = 0
        self.app = self

    def invalidate(self):
        self.invalidated += 1


def _mouse_event(etype, button=MouseButton.NONE):
    return MouseEvent(position=Point(x=10, y=10), event_type=etype,
                      button=button, modifiers=frozenset())


def _vt100_handler(tui):
    from prompt_toolkit.keys import Keys as _K
    kb = tui._build_keys()
    handlers = [b.handler for b in kb.bindings
                if b.keys and str(getattr(b.keys[0], "value", "")) == _K.Vt100MouseEvent.value]
    assert handlers, "Vt100 鼠标通道未注册绑定"
    return handlers[-1]


def _tui():
    from tests.test_tui_mouse_wheel import _tui as _make_tui
    return _make_tui()


# ============================================================ 加速状态机
def test_native_ramp_and_cap():
    st = init_wheel_accel(False, 1.0)
    rows = [compute_wheel_step(st, 1, float(i * 20)) for i in range(1, 30)]
    assert rows[0] == 1
    assert max(rows) <= 6
    assert max(rows) >= 2, "40ms 窗口内应逐步 ramp"


def test_native_burst_is_one_row():
    st = init_wheel_accel(False, 1.0)
    st.time = 1000.0
    st.dir = 1
    rows = [compute_wheel_step(st, 1, 1000.0 + i) for i in range(5)]
    assert all(r <= 2 for r in rows), "<5ms 同批 burst 不应瞬移"


def test_direction_flip_is_deferred_once():
    st = init_wheel_accel(False, 1.0)
    assert compute_wheel_step(st, 1, 0.0) >= 1
    assert compute_wheel_step(st, -1, 20.0) == 0, "翻转首事件应 defer 给 bounce 判定"
    assert compute_wheel_step(st, 1, 30.0) >= 1, "flop-back 应进入 wheel-mode"


def test_xtermjs_frac_carries_remainder():
    st = init_wheel_accel(True, 1.0)
    st.mult = 1.5
    rows = [compute_wheel_step(st, 1, 100.0 + i * 100.0) for i in range(8)]
    assert all(r >= 1 for r in rows)
    assert 0.0 <= st.frac < 1.0


def test_read_scroll_speed_base_clamped(monkeypatch):
    monkeypatch.delenv("TUAN_TUI_SCROLL_SPEED", raising=False)
    monkeypatch.delenv("HERMES_TUI_SCROLL_SPEED", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SCROLL_SPEED", raising=False)
    assert read_scroll_speed_base() == 1
    monkeypatch.setenv("TUAN_TUI_SCROLL_SPEED", "99")
    assert read_scroll_speed_base() == 20
    monkeypatch.setenv("TUAN_TUI_SCROLL_SPEED", "0")
    assert read_scroll_speed_base() == 1


def test_init_for_host_uses_speed_knob(monkeypatch):
    monkeypatch.setenv("TUAN_TUI_SCROLL_SPEED", "3")
    st = init_wheel_accel_for_host()
    assert st.base == 3 and st.mult == 1.0, "mult 是相对倍率, base 是旋钮; 二者不得混用"


# ============================================================ precision / page
def test_precision_wheel_throttles_in_burst():
    pw = PrecisionWheel()
    assert pw.step(1, 1000.0, has_modifier=True) == 1
    assert pw.step(1, 1010.0, has_modifier=True) == 0
    assert pw.step(1, 1090.0, has_modifier=True) == 1
    assert pw.step(1, 1170.0, has_modifier=False) is None


def test_precision_sticky_after_modifier_release():
    pw = PrecisionWheel()
    pw.step(1, 1000.0, has_modifier=True)
    # sticky 窗口内不切回加速路径 (仍为精度模式, 但 80ms 节流照常生效)。
    assert pw.step(1, 1040.0, has_modifier=False) == 0
    assert pw.active is True
    assert pw.step(1, 1130.0, has_modifier=False) is None, "sticky 已过期, 交回加速路径"


def test_has_precision_modifier():
    class M:
        def __init__(self, n): self.name = n
    assert has_precision_modifier([M("CONTROL")])
    assert has_precision_modifier([M("META")])
    assert not has_precision_modifier([M("SHIFT")])
    assert not has_precision_modifier(None)


def test_page_step_is_half_viewport():
    assert page_step(20) == 10
    assert page_step(9) == 4
    assert page_step(2) == 4


# ============================================================ 分级跟踪
def test_mouse_tracking_modes_and_sequences():
    assert mouse_tracking_sequences("off") == ()
    assert mouse_tracking_sequences("wheel") == ("\x1b[?1000h", "\x1b[?1006h")
    assert "\x1b[?1002h" in mouse_tracking_sequences("buttons")
    assert "\x1b[?1003h" in mouse_tracking_sequences("all")
    assert len(reset_mouse_tracking_sequences()) == 5
    assert "\x1b[?1015l" in reset_mouse_tracking_sequences(), \
        "pt enable_mouse_support 会开 1015, 退出时也必须撤销"


def test_tracking_buttons_gating():
    assert tracking_allows_buttons("all")
    assert tracking_allows_buttons("buttons")
    assert not tracking_allows_buttons("wheel")
    assert not tracking_allows_buttons("off")


def test_resolve_mouse_tracking_priority(monkeypatch):
    for k in ("TUAN_TUI_MOUSE_TRACKING", "HERMES_TUI_MOUSE_TRACKING",
              "TUAN_NO_MOUSE", "HERMES_TUI_DISABLE_MOUSE", "TERMUX_VERSION"):
        monkeypatch.delenv(k, raising=False)
    assert resolve_mouse_tracking() == "all"
    assert resolve_mouse_tracking("wheel") == "wheel"
    monkeypatch.setenv("TUAN_NO_MOUSE", "1")
    assert resolve_mouse_tracking("wheel") == "off"
    monkeypatch.setenv("TUAN_TUI_MOUSE_TRACKING", "buttons")
    assert resolve_mouse_tracking("wheel") == "buttons"
    monkeypatch.setenv("TUAN_TUI_MOUSE_TRACKING", "0")
    assert resolve_mouse_tracking() == "off"


def test_normalize_aliases():
    assert normalize_mouse_tracking("on") == "all"
    assert normalize_mouse_tracking("false") == "off"
    assert normalize_mouse_tracking("nonsense") == "all"
    assert describe_mouse_tracking("wheel")


# ============================================================ 端到端链路
def test_sgr_end_to_end_moves_viewport():
    """真实终端 SGR 序列 → Vt100 绑定 → _decode_mouse_data → 加速 → 视口。"""
    tui = _tui()
    tui._scroll_to_bottom()
    before = tui._scroll_state()[1]
    handler = _vt100_handler(tui)
    ev = _FakeEvent(KeyPress(Keys.Vt100MouseEvent, "\x1b[<64;40;10M"))
    assert handler(ev) is None
    handler(_FakeEvent(KeyPress(Keys.Vt100MouseEvent, "\x1b[<64;40;10M")))
    assert tui._scroll_state()[1] < before, "连续滚轮必须朝历史方向移动视口"


def test_wheel_mode_still_scrolls_off_does_not():
    tui = _tui()
    tui._scroll_to_bottom()
    handler = _vt100_handler(tui)
    before = tui._scroll_state()[1]
    tui.set_mouse_tracking("wheel")
    assert handler(_FakeEvent(KeyPress(Keys.Vt100MouseEvent, "\x1b[<64;40;10M"))) is None
    assert tui._scroll_state()[1] < before
    tui.set_mouse_tracking("off")
    before = tui._scroll_state()[1]
    assert handler(_FakeEvent(KeyPress(Keys.Vt100MouseEvent, "\x1b[<64;40;10M"))) is NotImplemented
    assert tui._scroll_state()[1] == before


def test_mouse_tracking_runtime_setter_and_bridge():
    from tuan_cli.ui.tui_bridge import TuiUI
    tui = _tui()
    bridge = TuiUI(tui)
    assert bridge.set_mouse_tracking("buttons") == "buttons"
    assert bridge.current_mouse_tracking() == "buttons"


def test_tui_wheel_base_matches_hermes_default():
    assert QxtTUI._MOUSE_WHEEL_LINES == 1


# ============================================================ 命令可发现性
def test_mouse_slash_is_discoverable_in_tui():
    """/mouse 必须在权威清单 / meta / 专家层里, 否则补全菜单判 hidden 永不可见。"""
    from tuan_cli.cli import cmd_slash, slash_tier

    assert "/mouse" in cmd_slash.list_slash_commands()
    assert "/mouse" in cmd_slash.slash_command_meta()
    assert cmd_slash.slash_command_tiers()["/mouse"] == "expert"
    assert slash_tier.slash_command_tier("/mouse") == "expert", (
        "slash_tier 缺登记会被判 hidden, filter_slash_commands 永不返回")
    assert "/mouse" in slash_tier.filter_slash_commands(
        ["/mouse"], include_expert=True)
