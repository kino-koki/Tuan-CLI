"""MCP 长时 task 后台化测试 (B6 mcp_tasks_background)。

对标 Claude Code v2.1.319「长时 MCP task 立即转后台、完成再通知」。
不依赖真实 MCP server: 用可编程 call_fn 模拟同步/失败/长时调用。
"""

from __future__ import annotations

import threading
import time
import uuid

import pytest

from tuan_cli.tools.mcp.tasks import MCPBackgroundTasks
from tuan_cli.tools.mcp.plugin import register_mcp_tool
from tuan_cli.tools.base import Tool, ToolRegistry


class _FakeHooks:
    """记录 run_notify 调用的假 hooks。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.lock = threading.Lock()

    def run_notify(self, event: str, payload: dict) -> None:
        with self.lock:
            self.calls.append((event, payload))


@pytest.fixture()
def tasks_dir(tmp_path):
    return tmp_path


def _make_executor(home, hooks=None, notify=True):
    return MCPBackgroundTasks(home=home, hooks=hooks, notify=notify)


# ---------------------------------------------------------------- 提交/完成

def test_submit_returns_immediately_and_completes(tasks_dir):
    """提交立即返回 running task, 后台线程完成后落成 done + 结果。"""
    hooks = _FakeHooks()
    ex = _make_executor(tasks_dir, hooks=hooks)

    def slow_call(tool: str, args: dict) -> str:
        time.sleep(0.1)
        return f"result-{tool}"

    task = ex.submit(slow_call, "do_work", {"a": 1}, server="fs")
    assert task.status == "running"          # 立即返回, 不阻塞
    assert task.server == "fs"
    assert task.tool == "do_work"

    done = ex.wait(task.task_id, timeout=5.0)
    assert done is not None
    assert done.status == "done"
    assert done.result == "result-do_work"
    assert done.finished_at > 0
    assert done.elapsed >= 0.0

    # 完成通知经 Notification 通道 (既有白名单通道, 非新造派发点)
    notify = [c for c in hooks.calls if c[0] == "Notification"]
    assert notify, "应派发 Notification 完成通知"
    assert notify[0][1]["task_id"] == task.task_id
    assert notify[0][1]["status"] == "done"


def test_submit_failure_marks_failed(tasks_dir):
    """call_fn 抛异常 → task 落成 failed + error 记录, 通知仍派发。"""
    hooks = _FakeHooks()
    ex = _make_executor(tasks_dir, hooks=hooks)

    def boom(tool: str, args: dict) -> str:
        raise RuntimeError("server exploded")

    task = ex.submit(boom, "crash", {}, server="srv")
    done = ex.wait(task.task_id, timeout=5.0)
    assert done.status == "failed"
    assert "server exploded" in (done.error or "")
    notify = [c for c in hooks.calls if c[0] == "Notification"]
    assert notify and notify[0][1]["status"] == "failed"


def test_notify_disabled_suppresses(tasks_dir):
    """notify=False 时完成不派发通知。"""
    hooks = _FakeHooks()
    ex = _make_executor(tasks_dir, hooks=hooks, notify=False)

    task = ex.submit(lambda t, a: "ok", "t", {}, server="s")
    done = ex.wait(task.task_id, timeout=5.0)
    assert done.status == "done"
    assert hooks.calls == []


# ---------------------------------------------------------------- 查询/持久化

def test_get_and_list_across_restart(tasks_dir):
    """重启后从 manifest 重建 task 视图 (list/get 不丢终态)。"""
    ex = _make_executor(tasks_dir)
    task = ex.submit(lambda t, a: "persisted", "tool", {"k": "v"}, server="srv")
    ex.wait(task.task_id, timeout=5.0)

    # 新实例 (模拟重启): 内存空, 从 manifest 读
    ex2 = _make_executor(tasks_dir)
    got = ex2.get(task.task_id)
    assert got is not None
    assert got.status == "done"
    assert got.result == "persisted"
    assert got.server == "srv"
    ids = [t.task_id for t in ex2.list_tasks()]
    assert task.task_id in ids


def test_get_unknown_returns_none(tasks_dir):
    ex = _make_executor(tasks_dir)
    assert ex.get("mctp-nonexistent") is None


# ---------------------------------------------------------------- 取消

def test_cancel_marks_cancel_requested(tasks_dir):
    """cancel 置 cancel_requested; 线程跑完后落成 cancelled (见模块说明: 无法真正中断)。"""
    ex = _make_executor(tasks_dir)
    release = threading.Event()

    def blocking_call(tool: str, args: dict) -> str:
        release.wait(5.0)
        return "done-after-release"

    task = ex.submit(blocking_call, "slow", {}, server="s")
    assert ex.cancel(task.task_id) is True
    assert task.cancel_requested is True
    release.set()
    done = ex.wait(task.task_id, timeout=5.0)
    assert done.status == "cancelled"
    assert done.cancel_requested is True


def test_cancel_non_running_returns_false(tasks_dir):
    ex = _make_executor(tasks_dir)
    task = ex.submit(lambda t, a: "ok", "t", {}, server="s")
    ex.wait(task.task_id, timeout=5.0)
    assert ex.cancel(task.task_id) is False  # 已结束, 不可取消


# ---------------------------------------------------------------- register_mcp_tool 接线

def _mk_registry() -> ToolRegistry:
    return ToolRegistry()


def test_register_tool_background_routes_to_executor():
    """register_mcp_tool(long_running=True, background_tasks=...) 把 handler 接后台。"""
    registry = _mk_registry()
    calls: list[tuple[str, dict]] = []

    def call_fn(tool: str, args: dict) -> str:
        calls.append((tool, args))
        return "sync-result"

    ex = MCPBackgroundTasks(home="/tmp/does-not-matter-for-reg")
    tool = register_mcp_tool(
        registry,
        "fs",
        {"name": "read_file", "description": "read", "inputSchema": {"type": "object"}},
        None,
        call_fn,
        background_tasks=ex,
        long_running=True,
    )
    assert tool is not None
    assert tool.long_running is True

    # 调用 handler → 立即返回「已提交」而非同步结果
    out = tool.handler(None, path="/x")
    assert out.startswith("[MCP 后台]")
    assert "mctp-" in out
    # 后台线程仍调用真实 call_fn
    assert calls == [("read_file", {"path": "/x"})]


def test_register_tool_sync_without_executor():
    """未接 background_tasks 时走原同步路径 (行为不变)。"""
    registry = _mk_registry()
    calls: list[tuple[str, dict]] = []

    def call_fn(tool: str, args: dict) -> str:
        calls.append((tool, args))
        return "sync-result"

    tool = register_mcp_tool(
        registry,
        "fs",
        {"name": "read_file", "description": "read", "inputSchema": {"type": "object"}},
        None,
        call_fn,
        long_running=True,   # 但无 executor → 不后台化
    )
    assert tool is not None
    out = tool.handler(None, path="/x")
    assert out == "sync-result"
    assert calls == [("read_file", {"path": "/x"})]


def test_register_tool_non_long_running_stays_sync():
    """long_running=False 即便接了 executor 也走同步。"""
    registry = _mk_registry()
    ex = MCPBackgroundTasks(home="/tmp/does-not-matter-for-reg")
    tool = register_mcp_tool(
        registry,
        "fs",
        {"name": "fast", "description": "fast", "inputSchema": {"type": "object"}},
        None,
        lambda t, a: "fast-result",
        background_tasks=ex,
        long_running=False,
    )
    assert tool is not None
    assert tool.handler(None) == "fast-result"
