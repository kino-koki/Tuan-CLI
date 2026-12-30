"""继续完善轮: 速度旋钮只生效一次 / 两条加速路径行数口径统一。

上一轮 `test_scroll_speed_knob_applies_to_real_wheel` 断言 `moved >= 3` 太松,
被双重缩放后的 9 行蒙混过关。本文件用捕获 `_scroll_log` 的 delta 精确锁定。
"""
from __future__ import annotations

import pytest
from prompt_toolkit.key_binding.key_processor import KeyPress
from prompt_toolkit.keys import Keys
from prompt_toolkit.mouse_events import MouseModifier

from tuan_cli.tui.inputkit import hermes_mouse as hm


class _FakeEvent:
    def __init__(self, keypress):
        self.data = keypress.data
        self.key_sequence = keypress.key
        self.app = self

    def invalidate(self):
        pass


def _wheel_sgr(up=True):
    btn = 64 if up else 65
    return _FakeEvent(KeyPress(Keys.Vt100MouseEvent,
                               f"\x1b[<{btn};40;10M"))


def _tui_with_base(base, xterm_js=False):
    from tests.test_tui_mouse_wheel import _tui as _make_tui
    tui = _make_tui()
    tui._wheel_accel = hm.init_wheel_accel(xterm_js, base)
    tui._precision_wheel = hm.PrecisionWheel()
    return tui


def _capture_scroll(tui, monkeypatch):
    deltas = []
    monkeypatch.setattr(tui, "_scroll_log", lambda d: deltas.append(d))
    return deltas


# ============================================================ 1) 不再二次缩放
def test_wheel_applies_speed_knob_exactly_once_native(monkeypatch):
    tui = _tui_with_base(3.0, xterm_js=False)
    deltas = _capture_scroll(tui, monkeypatch)
    tui._mouse_wheel(_wheel_sgr(), up=True, modifiers=frozenset())
    expected = hm.compute_wheel_step(hm.init_wheel_accel(False, 3.0), -1, 1000.0)
    assert deltas == [-expected], f"旋钮被应用两次: 实际 {deltas}, 应为 {-expected}"
    assert deltas == [-3], "base=3 首格应恰好 3 行, 不是 9 行"


def test_wheel_applies_speed_knob_exactly_once_xtermjs(monkeypatch):
    tui = _tui_with_base(3.0, xterm_js=True)
    deltas = _capture_scroll(tui, monkeypatch)
    tui._mouse_wheel(_wheel_sgr(), up=True, modifiers=frozenset())
    expected = hm.compute_wheel_step(hm.init_wheel_accel(True, 3.0), -1, 1000.0)
    assert deltas == [-expected], f"xterm.js 路径旋钮被应用两次: 实际 {deltas}"
    assert deltas == [-18], "base=3 xterm.js 首格应为 6*3=18 行, 不是 54 行"


def test_extreme_knob_does_not_multiply_twice(monkeypatch):
    """base=20 是旋钮上限, 一格最多 6*20=120 行, 不能到 400/2400 行。"""
    for xjs in (False, True):
        tui = _tui_with_base(20.0, xterm_js=xjs)
        deltas = _capture_scroll(tui, monkeypatch)
        tui._mouse_wheel(_wheel_sgr(), up=True, modifiers=frozenset())
        assert len(deltas) == 1 and abs(deltas[0]) <= 120, (xjs, deltas)
        assert abs(deltas[0]) >= 20, "旋钮=20 不应被相对倍率 cap 压回 6"


# ============================================================ 2) 两条路径口径一致
def test_mult_is_relative_multiplier_not_base():
    st = hm.init_wheel_accel(False, 3.0)
    assert st.mult == 1.0
    hm._reset(st, 1000.0, 1)
    assert st.mult == 1.0, "_reset 不得把相对倍率设成 base"


def test_native_and_xtermjs_share_final_rows_semantics():
    """两条路径的返回值都必须是'最终行数', 且随 base 同向缩放。"""
    for base in (1.0, 2.0, 5.0):
        n = hm.compute_wheel_step(hm.init_wheel_accel(False, base), 1, 1000.0)
        x = hm.compute_wheel_step(hm.init_wheel_accel(True, base), 1, 1000.0)
        assert n >= base * 0.9, (base, n)
        assert x >= base, (base, x)
        assert x <= 6 * base + 1, (base, x)


def test_native_ramp_cap_is_relative(monkeypatch):
    """native 的 cap 6 是相对倍率, 不是绝对行数上限。"""
    st = hm.init_wheel_accel(False, 4.0)
    rows = [hm.compute_wheel_step(st, 1, float(i * 20)) for i in range(1, 20)]
    assert max(rows) <= 6 * 4, rows
    assert max(rows) > 4, f"ramp 应能超过基线 4 行, 实际 {rows}"


# ============================================================ 3) precision 不受加速污染
def test_precision_step_equals_knob_not_squared(monkeypatch):
    tui = _tui_with_base(3.0, xterm_js=False)
    deltas = _capture_scroll(tui, monkeypatch)
    ctrl = frozenset({MouseModifier.CONTROL})
    # SGR code 64|16 = 80 (滚轮上 + CONTROL)
    ev = _FakeEvent(KeyPress(Keys.Vt100MouseEvent, "\x1b[<80;40;10M"))
    tui._mouse_wheel(ev, up=True, modifiers=ctrl)
    assert deltas == [-3], f"precision 一步应是一个 wheelStep=3 行, 不是 9 行: {deltas}"


def test_precision_does_not_enter_accel_state(monkeypatch):
    tui = _tui_with_base(3.0)
    before = (tui._wheel_accel.mult, tui._wheel_accel.time, tui._wheel_accel.dir)
    ctrl = frozenset({MouseModifier.CONTROL})
    tui._mouse_wheel(_FakeEvent(KeyPress(
        Keys.Vt100MouseEvent, "\x1b[<80;40;10M")), up=True, modifiers=ctrl)
    assert (tui._wheel_accel.mult, tui._wheel_accel.time,
            tui._wheel_accel.dir) == before, "精度模式不应推进加速状态机"
