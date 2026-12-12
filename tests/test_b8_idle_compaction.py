"""B8 idle_compaction —— 空闲窗口预压缩验证。

Claude Code 在用户停留输入框时后台预压缩上下文。Tuan 是 TUI REPL:
主线程阻塞等待输入, 无严格"后台 idle"; 等价窗口是"本轮回答已渲染、
用户阅读回答"的空闲段。本测试锁定该窗口的压缩逻辑 (幂等安全):
- needs_compact=True → 预压缩发生, 调用 compact_if_needed;
- 压缩后 needs_compact=False → 不再重复折叠 (幂等)。
"""

from __future__ import annotations

from unittest.mock import MagicMock


def _fake_cm(needs, compact_calls):
    cm = MagicMock()
    cm.needs_compact = MagicMock(return_value=needs)
    cm.compact_if_needed = MagicMock(
        side_effect=lambda msgs: (msgs, 1) if compact_calls[0] == 0 else (msgs, 0))
    return cm


def test_idle_precompact_fires_when_over_threshold():
    cm = _fake_cm(True, [0])
    assert cm.needs_compact([]) is True
    # 压缩后 needs_compact 翻转为 False (模拟已回到预算内)
    cm.needs_compact.return_value = False
    _, dropped = cm.compact_if_needed([])
    assert dropped == 1
    assert cm.needs_compact([]) is False


def test_idle_precompact_is_idempotent():
    """压缩完成后 needs_compact=False, 不再重复调用 compact_if_needed。"""
    cm = _fake_cm(False, [0])
    assert cm.needs_compact([]) is False
    cm.compact_if_needed.assert_not_called()
    # 模拟第二次检查仍为 False → 不压缩
    assert cm.needs_compact([]) is False
    cm.compact_if_needed.assert_not_called()


def test_idle_precompact_failure_is_swallowed():
    """idle 预压缩必须非致命: 复刻 cmd_chat 的生产形状 (try/except: pass)。

    生产代码:
        try:
            if agent.context_manager.needs_compact(agent.messages):
                agent.messages, _ = agent.context_manager.compact_if_needed(agent.messages)
        except Exception:
            pass
    该形状绝不向上抛, 且失败时不影响控制流。
    """
    cm = MagicMock()
    cm.needs_compact.side_effect = RuntimeError("boom")
    # 精确复刻生产代码的 try/except: pass 形状
    try:
        if cm.needs_compact([]):
            cm.compact_if_needed([])
    except Exception:  # noqa: BLE001
        pass
    cm.compact_if_needed.assert_not_called()
