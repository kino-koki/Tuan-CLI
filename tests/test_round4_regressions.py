"""继续完善轮: precision sticky / 旋钮接线 / 1015 残留 / detach 复位 / schema。

四条都是「Hermes 映射已落地后才暴露」的行为偏差, 全部锁成断言。
"""
from __future__ import annotations

import json
import os
import sys

import pytest
from prompt_toolkit.data_structures import Point
from prompt_toolkit.key_binding.key_processor import KeyPress
from prompt_toolkit.keys import Keys
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType

from tuan_cli.tui.inputkit import hermes_mouse as hm


class _FakeEvent:
    def __init__(self, keypress):
        self.data = keypress.data
        self.key_sequence = keypress.key
        self.invalidated = 0
        self.app = self

    def invalidate(self):
        self.invalidated += 1


def _tui():
    from tests.test_tui_mouse_wheel import _tui as _make_tui
    return _make_tui()


def _wheel_sgr(up=True):
    btn = 64 if up else 65
    return _FakeEvent(KeyPress(Keys.Vt100MouseEvent,
                               f"\x1b[<{btn};40;10M"))


# ============================================================ 1) sticky 不续命
def test_precision_sticky_does_not_renew_after_release():
    pw = hm.PrecisionWheel()
    t = 1000.0
    assert pw.step(1, t, has_modifier=True) == 1
    # 释放修饰键后 momentum 每 50ms 一个事件; sticky 只能维持 80ms
    assert pw.step(1, t + 40, has_modifier=False) == 0
    assert pw.active is True
    assert pw.step(1, t + 80, has_modifier=False) is None, \
        "sticky 窗口起点是最后一次带修饰键事件, 不得随无修饰事件续期"
    assert pw.active is False
    assert pw.step(1, t + 130, has_modifier=False) is None


def test_precision_long_momentum_returns_to_accel(monkeypatch):
    """端到端: 长串 momentum 必须让 compute_wheel_step 真正被调用。"""
    tui = _tui()
    tui._scroll_to_bottom()
    calls = []
    orig = hm.compute_wheel_step

    def spy(state, direction, now):
        calls.append(now)
        return orig(state, direction, now)

    monkeypatch.setattr("tuan_cli.tui.interact.compute_wheel_step", spy)

    class _Clock:
        """只替换 interact 命名空间的 time, 不改全局 time 模块。"""
        def __init__(self): self.t = 1000.0
        def monotonic(self): return self.t

    clock = _Clock()
    monkeypatch.setattr("tuan_cli.tui.interact.time", clock)

    # 先用一个带 CONTROL 修饰的 SGR 滚轮进入精度模式 (code 64|16=80)
    tui._mouse_wheel(_FakeEvent(KeyPress(
        Keys.Vt100MouseEvent, "\x1b[<80;40;10M")), up=True,
        modifiers=_mod_control())
    assert calls == [], "精度模式不应走加速状态机"
    for _ in range(6):
        clock.t += 0.05     # momentum 每 50ms 一个事件
        tui._mouse_wheel(_wheel_sgr(), up=True, modifiers=frozenset())
    assert calls, "释放修饰键后必须回到加速路径, 否则滚轮锁死在逐行慢速"


def _mod_control():
    from prompt_toolkit.mouse_events import MouseModifier
    return frozenset({MouseModifier.CONTROL})


# ============================================================ 2) 旋钮在 TUI 生效
def test_scroll_speed_knob_applies_to_real_wheel(monkeypatch):
    """TUAN_TUI_SCROLL_SPEED 必须作用到 QxtTUI._mouse_wheel, 不只是单元测试。"""
    monkeypatch.setenv("TUAN_TUI_SCROLL_SPEED", "3")
    tui = _tui()
    # 清掉可能残留的状态, 强制走 init_wheel_accel_for_host()
    tui._wheel_accel = None
    tui._precision_wheel = None
    tui._scroll_to_bottom()
    before = tui._scroll_state()[1]
    tui._mouse_wheel(_wheel_sgr(), up=True, modifiers=frozenset())
    moved = before - tui._scroll_state()[1]
    assert moved == 3, f"旋钮=3 时首格应恰好 3 行 (双重缩放会给 9), 实际 {moved}"
    assert tui._wheel_accel.base == 3


def test_scroll_speed_knob_clamp_in_tui(monkeypatch):
    monkeypatch.setenv("TUAN_TUI_SCROLL_SPEED", "99")
    tui = _tui()
    tui._wheel_accel = None
    tui._mouse_wheel(_wheel_sgr(), up=True, modifiers=frozenset())
    assert tui._wheel_accel.base == hm.SCROLL_SPEED_MAX


# ============================================================ 3) 1015 撤销
def test_reset_sequences_cover_urxvt_1015():
    seqs = hm.reset_mouse_tracking_sequences()
    assert "\x1b[?1015l" in seqs
    # 顺序: 先关派生能力, 再关基础滚轮
    assert seqs[-1] == "\x1b[?1000l"


def test_close_writes_reset_sequences(monkeypatch):
    from tuan_cli.tui.tui import QxtTUI

    tui = _tui()
    written = []

    class _Out:
        def write_raw(self, s): written.append(s)
        def flush(self): pass

    monkeypatch.setattr(tui._app, "output", _Out(), raising=False)
    tui.set_mouse_tracking("all")
    written.clear()
    # close() 会调 _slogan_dispatch / take_owner_log, QxtTUI 测试实例有这些方法
    try:
        tui.close()
    except Exception as exc:  # noqa: BLE001 - 只验写出的序列
        pass
    assert "\x1b[?1015l" in written, written


# ============================================================ 4) detach 复位
def test_detach_ui_resets_tracking_applied():
    tui = _tui()
    tui.set_mouse_tracking("wheel")
    assert getattr(tui, "_mouse_tracking_applied", False) is True
    tui.detach_ui()
    assert getattr(tui, "_mouse_tracking_applied", False) is False, \
        "重新 attach 时 _animate 首帧必须能再发 DECSET"


# ============================================================ 5) schema 登记
def test_config_schema_declares_mouse_tracking():
    d = json.load(open("/data/workspace/tuan-cli/config.schema.json", encoding="utf-8"))
    prop = d["properties"]["ui"]["properties"].get("mouse_tracking")
    assert prop is not None, "ui.mouse_tracking 应显式登记, 不能只靠 additionalProperties 放行"
    assert set(prop["enum"]) == {"off", "wheel", "buttons", "all"}
    assert prop["default"] == "all"
