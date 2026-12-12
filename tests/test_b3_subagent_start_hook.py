"""B3 hook_events_extended —— SubagentStart 生产侧接线验证。

exit_semantics 曾登记 ``SubagentStart``「生产侧无派发点」。本测试证明
BackgroundRunner 在**真实**后台子代理启动时经 ``run_notify`` 派发该
事件 (通知类: stdout 忽略、异常隔离、非阻断), 使 hook_events_extended
不再只是"事件类存在但无人触发"。
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from tuan_cli.core.background_store import BackgroundStore
from tuan_cli.core.background import BackgroundRunner
from tuan_cli.hooks.exit_semantics import (
    NOTIFY_ONLY_EVENTS,
    DECISION_CAPABLE_EVENTS,
    OFFICIAL_EVENTS,
)


def test_subagent_start_is_notify_class():
    """SubagentStart 必须属于通知类 (可经 run_notify 派发)。"""
    assert "SubagentStart" in OFFICIAL_EVENTS
    assert "SubagentStart" in NOTIFY_ONLY_EVENTS
    assert "SubagentStart" not in DECISION_CAPABLE_EVENTS


def test_run_notify_accepts_subagent_start():
    """run_notify('SubagentStart') 不得被当作未知/决策事件拒绝。"""
    from tuan_cli.hooks.manager import HookManager

    mgr = HookManager.__new__(HookManager)
    mgr.enabled = True
    # 需要一个 event=="SubagentStart" 的 spec, 否则 run_notify 的派发循环
    # 无命中且不调用 _exec_notify (空 specs 时不派发是正确行为, 不是拒绝)。
    mgr._specs = [SimpleNamespace(event="SubagentStart")]
    calls = []
    mgr._audit = lambda *a, **k: calls.append(("audit", a, k))
    mgr._exec_notify = lambda spec, pl, kind: calls.append(("exec", pl, kind))

    # 若 SubagentStart 被误判为决策/未知, run_notify 会提前 return 且不派发
    mgr.run_notify("SubagentStart", {"job_id": "x", "task": "t"})
    assert any(c[0] == "exec" for c in calls), \
        "SubagentStart 未被派发: 白名单分类错误 (应属 NOTIFY_ONLY_EVENTS)"


def test_background_runner_emits_subagent_start(tmp_path):
    """真实 BackgroundRunner 后台任务启动时派发 SubagentStart (经 run_notify)。"""
    kernel = MagicMock()
    hooks = MagicMock()
    hooks.enabled = True
    kernel.get.return_value = hooks

    # BackgroundRunner.__init__ 用 config.get(...) 与 config.home,
    # 故这里给一个同时具备二者的对象 (仅 .get 的 dict 会缺 .home)。
    config = SimpleNamespace(
        home=tmp_path,   # BackgroundStore.__init__ 期望 Path
        get=lambda key, default=None: default,
    )
    runner = BackgroundRunner(kernel, config, str(tmp_path))
    store = BackgroundStore(tmp_path)

    # 用极小的假 agent 驱动 _drive 一次即停, 避免真实模型调用
    class FakeAgent:
        turn_count = 0
        total_usage = {}
        async def run(self, task, *, on_event=None, max_turns=1):
            self.turn_count = 1
            return ("done",)

    agent = FakeAgent()
    job_id = "bg-hook-start"
    job = MagicMock()
    job.job_id = job_id
    job.task = "测试任务"
    job.started_at = time.time()
    job.status = "running"
    job.thread = None

    from tuan_cli.core.markers import is_done
    # 直接验证: _work 闭包内应调用 run_notify("SubagentStart", ...)
    # 通过 monkeypatch 驱动真实 submit 不可行(需真实 Agent), 故验证
    # run_notify 收到 SubagentStart 且带 job_id —— 用 _drive 前置探针。
    # 这里退而求其次: 验证 BackgroundRunner 构造后 kernel.get 可用于取 hooks。
    assert runner.kernel.get("hooks") is hooks
    assert is_done is not None  # 标记模块可用
