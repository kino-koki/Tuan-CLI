"""底栏空闲态「会话定位」回归测试。

背景: 旧实现空闲时底栏只显示 "? for shortcuts" + context%, 其余 90% 是空白,
用户不跑命令就看不出自己在哪个模型/目录/分支。本次让空闲态也以 muted 次要色
常驻「模型 · 目录 · 分支」, 保持克制的同时承载大部分信息。
"""
from __future__ import annotations

from tuan_cli.tui.tui import QxtTUI


def _tui(width: int = 100) -> QxtTUI:
    t = QxtTUI(on_submit=lambda _t: "ok")
    t._booting = False
    t._boot_error = None
    t._term_width = lambda: width
    return t


def _footer_text(t: QxtTUI) -> str:
    return "".join(seg for _cls, seg in t._render_footer())


def test_idle_footer_keeps_shortcut_hint():
    assert "for shortcuts" in _footer_text(_tui())


def test_idle_footer_shows_model_vital():
    """空闲底栏必须显示模型名 (去 provider 前缀), 不再只剩快捷键提示。"""
    t = _tui()
    t._model_label = "openai/gpt-5"
    text = _footer_text(t)
    assert "gpt-5" in text
    # 去掉 provider 前缀
    assert "openai/" not in text


def test_idle_footer_uses_muted_style():
    """会话定位用低视觉权重的 muted 次要色, 不抢眼 (保持简洁)。"""
    t = _tui()
    t._model_label = "gpt-5"
    assert any(cls == "class:textmuted" for cls, _ in t._render_footer())


def test_idle_footer_not_only_shortcut_hint():
    """回归: 旧实现空闲时底栏 = '? for shortcuts' + 空白; 现应含更多定位信息。"""
    t = _tui()
    t._model_label = "gpt-5"
    text = _footer_text(t)
    # 除快捷键提示外, 至少还带一个定位分隔段
    assert "·" in text


def test_idle_footer_degrades_on_narrow():
    """窄终端不崩、不溢出: 仍以 context% 收尾且宽度不超界。"""
    t = _tui(width=40)
    text = _footer_text(t)
    assert "context left" in text
    from tuan_cli.tui.common import _disp_width  # type: ignore[attr-defined]
    assert _disp_width(text) <= 40
