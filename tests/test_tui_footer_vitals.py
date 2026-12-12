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


# ---------------------------------------------------------------- cost 段
# Claude Code status line 同款「本会话累计花费」右端段 (B9 cost_budget 收尾)。
# 数据源复用 Agent._estimate_total_cost(), 与 /cost、ReAct 内联预算、
# loop_driver 费用安全网完全同源 —— 底栏显示值与硬上限判断必须一致。


class _FakeAgent:
    """只暴露 _estimate_total_cost 的最小替身 (底栏只依赖这一个入口)。"""

    def __init__(self, cost: float, raise_exc: bool = False) -> None:
        self._cost = cost
        self._raise = raise_exc

    def _estimate_total_cost(self) -> float:
        if self._raise:
            raise RuntimeError("boom")
        return self._cost


def _tui_with_agent(cost: float, width: int = 100, raise_exc: bool = False) -> QxtTUI:
    t = _tui(width=width)
    t._model_label = "openai/gpt-5"
    t._agent = _FakeAgent(cost, raise_exc=raise_exc)
    return t


def test_footer_shows_cost_when_usage_exists():
    """有 usage 时右端显示本会话累计花费, 且金额与估算源一致。"""
    text = _footer_text(_tui_with_agent(1.234))
    assert "$1.23" in text
    assert "context left" in text


def test_footer_hides_cost_when_zero():
    """花费为 0 时不显示该段 —— 不渲染误导性的 "$0.00"。"""
    text = _footer_text(_tui_with_agent(0.0))
    assert "$" not in text
    assert "context left" in text


def test_footer_cost_survives_estimation_failure():
    """估算抛异常必须静默降级 (隐藏该段), 绝不掀翻底栏渲染。"""
    text = _footer_text(_tui_with_agent(0.0, raise_exc=True))
    assert "context left" in text
    assert "$" not in text


def test_footer_omits_cost_segment_without_agent():
    """内核未就绪 (无 agent) 时不显示 cost 段, 布局与无成本态一致。"""
    text = _footer_text(_tui())
    assert "$" not in text
    assert "context left" in text


def test_footer_cost_does_not_overflow_narrow_terminal():
    """窄屏下 cost 段与 context 提示一起被裁剪, 总宽仍不越界。"""
    from tuan_cli.tui.common import _disp_width  # type: ignore[attr-defined]
    t = _tui_with_agent(1.234, width=40)
    text = _footer_text(t)
    assert _disp_width(text) <= 40


def test_footer_cost_sits_before_context_hint():
    """右端段次序: cost → 分隔 → context 提示 (cost 在 context 之前)。"""
    t = _tui_with_agent(1.234)
    text = _footer_text(t)
    assert text.index("$1.23") < text.index("context left")
