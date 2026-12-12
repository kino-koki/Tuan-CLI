"""MCP 长时 task 后台化测试 (B6 mcp_tasks_background)。

对标 Claude Code v2.1.319「长时 MCP task 立即转后台、完成再通知」。
不依赖真实 MCP server: 用可编程 call_fn 模拟同步/失败/长时调用。
"""

from __future__ import annotations

import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pytest

from tuan_cli.tools.mcp.tasks import MCPBackgroundTasks
from tuan_cli.tools.mcp.plugin import register_mcp_tool
from tuan_cli.tools.base import Tool, ToolRegistry

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "mcp_demo_server.py"
sys.path.insert(0, str(ROOT))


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


# ---------------------------------------------------------------- 插件端到端接线


class _Cfg:
    """与 test_mcp.py 的 FakeConfig 同语义 (点路径 get/set), 另带 .home 供执行器定位。"""

    def __init__(self, data, home=None):
        self.data = data
        self.home = home

    def get(self, dotted, default=None):
        node = self.data
        for k in dotted.split("."):
            if not isinstance(node, dict) or k not in node:
                return default
            node = node[k]
        return node


class _Reg:
    def __init__(self):
        self.tools: dict[str, Tool] = {}
        self.tool_search_engine = None

    def register(self, tool: Tool) -> None:
        self.tools[tool.name] = tool


class _Kern:
    def __init__(self):
        self._p: dict[str, Any] = {}

    def provide(self, name, obj, owner=None):
        self._p[name] = obj

    def require(self, name):
        return self._p[name]

    def get(self, name):
        return self._p.get(name)


def _activate(data: dict, hooks=None, home=None):
    from tuan_cli.tools.mcp.plugin import MCPPlugin

    kern = _Kern()
    kern.provide("config", _Cfg(data, home=home))
    reg = _Reg()
    kern.provide("tool_registry", reg)
    if hooks is not None:
        kern.provide("hooks", hooks)
    plugin = MCPPlugin()
    plugin.activate(kern)
    return plugin, kern, reg


def test_plugin_provides_task_executor_and_background_routes(tmp_path):
    """activate 后 kernel 提供 mcp_tasks; long_running server 的工具走后台。"""
    hooks = _FakeHooks()
    data = {
        "mcp": {
            "enabled": True,
            "timeout": 15.0,
            "tasks": {"enabled": True, "notify": True},
            "servers": [{
                "name": "demo", "command": sys.executable, "args": [str(FIXTURE)],
                "long_running_tools": ["echo_text"],
            }],
        }
    }
    plugin, kern, reg = _activate(data, hooks, home=str(tmp_path))
    try:
        assert kern.get("mcp_tasks") is not None, "activate 应把执行器 provide 到 kernel"
        tools = set(reg.tools)
        assert "mcp__demo__echo_text" in tools
        assert "mcp__demo__add_numbers" in tools

        # 声明长时 → 标 long_running, handler 立即返回「已提交」
        long_tool = reg.tools["mcp__demo__echo_text"]
        assert long_tool.long_running is True
        out = long_tool.handler(None, text="bg")
        assert out.startswith("[MCP 后台]") and "mctp-" in out

        # 未声明长时 → 保持同步
        sync_tool = reg.tools["mcp__demo__add_numbers"]
        assert sync_tool.long_running is False
        assert sync_tool.handler(None, a=1, b=2) == "3"

        # 后台调用最终落到真实 server 并产生完成通知
        executor = kern.get("mcp_tasks")
        tasks = executor.list_tasks()
        assert len(tasks) == 1
        done = executor.wait(tasks[0].task_id, timeout=8.0)
        assert done.status == "done"
        assert done.result == "echo: bg"
        notify = [c for c in hooks.calls if c[0] == "Notification"]
        assert notify and notify[0][1]["server"] == "demo"
    finally:
        plugin.deactivate(kern)


def test_plugin_tasks_disabled_keeps_sync_path():
    """mcp.tasks.enabled=false → 不建执行器, 长时工具也走同步 (行为不变)。"""
    data = {
        "mcp": {
            "enabled": True,
            "timeout": 15.0,
            "tasks": {"enabled": False},
            "servers": [{
                "name": "demo", "command": sys.executable, "args": [str(FIXTURE)],
                "long_running_tools": ["echo_text"],
            }],
        }
    }
    plugin, kern, reg = _activate(data)
    try:
        assert kern.get("mcp_tasks") is None
        tool = reg.tools["mcp__demo__echo_text"]
        assert tool.handler(None, text="sync") == "echo: sync"
    finally:
        plugin.deactivate(kern)


def test_plugin_timeout_inference_marks_long_running():
    """无显式声明时, server 超时 >= 阈值即推断为长时任务 (client.timeout 参与判定)。"""
    from tuan_cli.tools.mcp.plugin import MCPPlugin

    plugin = MCPPlugin()
    kern = _Kern()
    data = {
        "mcp": {
            "enabled": True,
            "tasks": {"enabled": True, "long_threshold_seconds": 15.0},
            "servers": [{"name": "demo", "command": sys.executable, "args": [str(FIXTURE)]}],
        }
    }
    kern.provide("config", _Cfg(data))
    kern.provide("tool_registry", _Reg())
    plugin.activate(kern)
    try:
        # _build_background_tasks 把阈值读进插件 (self._long_threshold=15)
        class _FakeClient:
            timeout = 15.0
            name = "demo"

        spec = {"name": "echo_text"}
        # client.timeout(15) >= 阈值(15) → 推断长时
        assert plugin._is_long_running("demo", spec, _FakeClient()) is True
        # 无 client (不应触发) 或 timeout 低于阈值 → 不长时
        assert plugin._is_long_running("demo", spec, None) is False
        low = _FakeClient()
        low.timeout = 10.0
        assert plugin._is_long_running("demo", spec, low) is False
    finally:
        plugin.deactivate(kern)
