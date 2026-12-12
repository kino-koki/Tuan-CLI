# -*- coding: utf-8 -*-
"""B3 续轮 XVII —— StopFailure 生产侧接线验证。

CC 官方语义: ``StopFailure`` = "When the turn ends due to an API error.
Output and exit code are ignored"。Tuan 此前只派发 ``Stop`` (正常结束),
回合因 API 错误结束 (``[模型错误]`` 标记) 时**零事件** —— 精确缺口。

本测试证明:

  * ``StopFailure`` 属通知类, ``run_notify`` 不会把它当未知/决策事件拒绝;
  * ``_teardown_run`` 在 ``answer.startswith("[模型错误]")`` 时派发
    ``StopFailure``, 且**不**派发 ``Stop`` (两者互斥);
  * 正常结束时仍派发 ``Stop`` 而**不**派发 ``StopFailure``;
  * ``lifecycle`` 登记与三表核销自洽 (29 wired + 4 no_local + 0 not_wired)。
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tuan_cli.core.agent_turn import AgentTurnMixin
from tuan_cli.hooks import lifecycle as LC
from tuan_cli.hooks.exit_semantics import (
    DECISION_CAPABLE_EVENTS,
    NOTIFY_ONLY_EVENTS,
    OFFICIAL_EVENTS,
)


def test_stop_failure_is_notify_class():
    """StopFailure 必须是通知类 (output/exit 均忽略)。"""
    assert "StopFailure" in OFFICIAL_EVENTS
    assert "StopFailure" in NOTIFY_ONLY_EVENTS
    assert "StopFailure" not in DECISION_CAPABLE_EVENTS


def test_run_notify_accepts_stop_failure():
    """run_notify('StopFailure') 不得被当作未知/决策事件拒绝。"""
    from tuan_cli.hooks.manager import HookManager

    mgr = HookManager.__new__(HookManager)
    mgr.enabled = True
    mgr._specs = [SimpleNamespace(event="StopFailure")]
    calls = []
    mgr._audit = lambda *a, **k: calls.append(("audit", a, k))
    mgr._exec_notify = lambda spec, pl, kind: calls.append(("exec", pl, kind))

    mgr.run_notify("StopFailure", {"reason": "stop_failure", "answer": "x"})
    assert any(c[0] == "exec" for c in calls), \
        "StopFailure 未被派发: 白名单分类错误 (应属 NOTIFY_ONLY_EVENTS)"


def _make_mixin(notify_events: list) -> SimpleNamespace:
    """构造可驱动 _teardown_run 的最小对象 (注入 hook 探针)。"""
    m = SimpleNamespace()
    m._notify_hook = lambda ev, payload: notify_events.append((ev, payload))
    m._cancel_event = MagicMock()
    m._cancel_event.is_set.return_value = False
    m._chunk_flusher = None
    m._should_nudge = lambda: False
    m._session_append = lambda *a, **k: None
    m._obs = MagicMock()
    m._obs.finish_trace = lambda t: None
    m._auto_memory_extract = lambda a: None
    return m


def test_teardown_run_emits_stop_failure_on_model_error():
    """回合因 API 错误结束 → 派发 StopFailure, 且不派发 Stop。"""
    events: list = []
    m = _make_mixin(events)
    AgentTurnMixin._teardown_run(
        m, "[模型错误] provider exploded", None, None, None)
    fired = [ev for ev, _ in events]
    assert "StopFailure" in fired, f"StopFailure 未派发: {fired}"
    assert "Stop" not in fired, f"Stop 与 StopFailure 不应同回合共存: {fired}"
    ev, payload = events[-1]
    assert payload["reason"] == "stop_failure"
    assert payload["answer"].startswith("[模型错误]")


def test_teardown_run_emits_stop_when_ok():
    """正常结束 → 派发 Stop, 且**不**派发 StopFailure (互斥)。"""
    events: list = []
    m = _make_mixin(events)
    AgentTurnMixin._teardown_run(
        m, "任务已完成", None, None, None)
    fired = [ev for ev, _ in events]
    assert "Stop" in fired
    assert "StopFailure" not in fired


def test_teardown_run_emits_nothing_when_cancelled():
    """用户取消 → 既不 Stop 也不 StopFailure (既有契约)。"""
    events: list = []
    m = _make_mixin(events)
    m._cancel_event.is_set.return_value = True
    AgentTurnMixin._teardown_run(m, "回答", None, None, None)
    assert [ev for ev, _ in events] == []


def test_stop_failure_registered_in_lifecycle():
    """登记自洽: StopFailure 已接线, not_wired 清零, 三表相加。"""
    assert "StopFailure" in LC.LIFECYCLE_WIRED_EVENTS
    c = LC.coverage()
    assert c["not_wired"] == 0 and c["not_wired_events"] == []
    assert c["wired"] + c["no_local_lifecycle"] + c["not_wired"] == 33
    assert LC.validate() == []


def test_stop_failure_semantics_ignored():
    """exit code 与 stderr 均被忽略 (EXIT2_IGNORED), 不阻断。"""
    from tuan_cli.hooks.exit_semantics import semantics_for
    sem = semantics_for("StopFailure")
    assert sem is not None
    assert sem.exit_ignored is True
    assert sem.blocks_on_exit2 is False
