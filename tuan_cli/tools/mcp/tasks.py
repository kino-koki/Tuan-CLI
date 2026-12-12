"""MCP 长时 task 后台化 (B6 ``mcp_tasks_background``)。

对标 Claude Code v2.1.319 的「MCP tasks backgrounded in terminal」：
长时 MCP task **立即转后台**、**完成后再通知**，而不是让主循环同步阻塞
在 ``MCPClient.call_tool`` 的 ``fut.result(timeout)`` 上。

为什么必须单独一层 (而不是直接复用 ``core/background.py`` 的
``BackgroundRunner``):

- ``BackgroundRunner.submit`` 的产物是一次**自主 Agent 循环** (模型多轮推进
  一个自然语言任务)，需要 kernel / config / workspace / 模型适配器;
- 而这里的「task」是**一次具体的 MCP ``tools/call``**：同步、阻塞、有超时，
  由 stdio 子进程在另一线程的事件循环里跑。它不需要 Agent，只需要一个
  线程池 + 一个持久化 manifest + 一个完成通知。

两条「长时」判定路径 (与 CC 的终端侧判定对应):

1. **配置显式声明** (权威路径): server 级 ``long_running: true`` 或
   ``long_running_tools: [name...]``，由 ``register_mcp_tool`` 标成
   ``Tool.long_running``，命中即后台化;
2. **超时推断** (兜底): server 级 ``timeout`` 达到 ``mcp.tasks.
   long_threshold_seconds`` (默认 30s) 时视为长时任务。单次 MCP 调用的
   同步等待上限就是这个 timeout，超过阈值就意味着用户会盯着终端空转
   半分钟以上 —— 与 CC「长时 task 转后台」的动机一致。

完成通知走 ``hooks.run_notify("Notification", ...)`` —— ``Notification``
已在 ``_NOTIFY_EVENTS`` 白名单内 (hooks/manager.py)，是既有通知通道，
不新造第二套派发点。派发失败只记日志 (非致命)，task 结果仍以 manifest
为准。

取消说明 (如实): stdio 协议这一版没有 ``tasks/cancel`` 方法，无法真正
中断已在跑的 ``tools/call``。``cancel`` 只置 ``cancel_requested`` 标记，
线程跑完后按标记落成 ``cancelled``，绝不假装已中断。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)


@dataclass
class MCPBackgroundTask:
    """一个后台化的 MCP ``tools/call``。"""

    task_id: str
    server: str
    tool: str
    arguments: dict[str, Any]
    started_at: float = field(default_factory=time.time)
    status: str = "running"            # running | done | failed | cancelled
    result: str = ""
    error: Optional[str] = None
    finished_at: float = 0.0
    cancel_requested: bool = False
    thread: Optional[threading.Thread] = None
    _path: Optional[Path] = field(default=None, repr=False)

    @property
    def elapsed(self) -> float:
        end = self.finished_at or time.time()
        return round(end - self.started_at, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "server": self.server,
            "tool": self.tool,
            "arguments": self.arguments,
            "status": self.status,
            "started_at": self.started_at,
            "elapsed": self.elapsed,
            "result": self.result,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
        }

    def to_public_dict(self) -> dict[str, Any]:
        """对外查询用的紧凑视图 (供 CLI / 通知载荷，不带完整参数回显)。"""
        return {
            "task_id": self.task_id,
            "server": self.server,
            "tool": self.tool,
            "status": self.status,
            "elapsed": self.elapsed,
            "error": self.error,
        }


class MCPBackgroundTasks:
    """MCP 长时 task 的后台执行器 (线程池 + manifest 持久化 + 完成通知)。"""

    def __init__(
        self,
        home: Any,
        hooks: Optional[Any] = None,
        notify: bool = True,
        poll_interval: float = 0.1,
    ) -> None:
        self._home = Path(str(home))
        self._root = self._home / "mcp-tasks"
        self._root.mkdir(parents=True, exist_ok=True)
        self._hooks = hooks
        self._notify = notify
        self._poll_interval = poll_interval
        self._tasks: dict[str, MCPBackgroundTask] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 提交

    def submit(
        self,
        call_fn: Any,
        tool: str,
        arguments: dict[str, Any],
        server: Optional[str] = None,
    ) -> MCPBackgroundTask:
        """把一次 MCP ``tools/call`` 转后台，立即返回 task 句柄 (不阻塞)。

        ``call_fn(tool, arguments) -> str`` 是实际调用器 (native 传
        ``client.call_tool``，融合层传 ``MultiTransportMCP.call_tool`` 包装)，
        必须在后台线程可安全调用。
        """
        task_id = "mctp-" + uuid.uuid4().hex[:8]
        task = MCPBackgroundTask(
            task_id=task_id,
            server=str(server if server is not None else "?"),
            tool=tool,
            arguments=dict(arguments or {}),
        )
        task._path = self._path(task_id)
        self._persist(task)
        t = threading.Thread(
            target=self._run, args=(task, call_fn), name=f"mctp-{task_id}", daemon=True)
        task.thread = t
        t.start()
        with self._lock:
            self._tasks[task_id] = task
        return task

    def _run(self, task: MCPBackgroundTask, call_fn: Any) -> None:
        """执行后台调用。状态翻转必须是**最后一步** (在 persist+notify 之后):

        ``wait()``/``get()`` 观察到终态时, manifest 已落盘、通知已派发,
        避免「终态可见但副作用未完成」的竞态 (见测试跨重启重建)。
        """
        result = ""
        error: Optional[str] = None
        try:
            result = call_fn(task.tool, task.arguments)
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
        final_status = "cancelled" if task.cancel_requested else (
            "done" if error is None else "failed")
        task.result = result
        task.error = error
        task.finished_at = time.time()
        self._persist(task, status=final_status)
        self._notify_done(task, status=final_status)
        # 最后一步: 翻转可见状态 (观测者此时才看到终态)
        task.status = final_status

    # ------------------------------------------------------------ 通知

    def _notify_done(self, task: MCPBackgroundTask, status: Optional[str] = None) -> None:
        """完成后派发 Notification 钩子事件 (既有通知通道)。非致命。"""
        if not self._notify or self._hooks is None:
            return
        final_status = status or task.status
        payload = {
            "hook_event_name": "Notification",
            "source": "mcp_task",
            "task_id": task.task_id,
            "server": task.server,
            "tool": task.tool,
            "status": final_status,
            "elapsed": task.elapsed,
            "message": (
                f"MCP task {task.task_id} ({task.server}/{task.tool}) "
                f"已完成: {final_status}, 耗时 {task.elapsed}s"
            ),
        }
        try:
            self._hooks.run_notify("Notification", payload)
        except Exception as exc:  # noqa: BLE001
            log.warning("MCP task 完成通知派发失败(非致命): %s", exc)

    # ------------------------------------------------------------ 查询/取消

    def get(self, task_id: str) -> Optional[MCPBackgroundTask]:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is not None:
            return task
        data = self._load(task_id)
        if data is None:
            return None
        task = MCPBackgroundTask(
            task_id=data.get("task_id", task_id),
            server=data.get("server", ""),
            tool=data.get("tool", ""),
            arguments=dict(data.get("arguments", {})),
            started_at=float(data.get("started_at", time.time())),
        )
        task.status = data.get("status", "unknown")
        task.result = data.get("result", "")
        task.error = data.get("error")
        task.finished_at = float(data.get("finished_at", 0.0) or 0.0)
        task.cancel_requested = bool(data.get("cancel_requested", False))
        task._path = self._path(task_id)
        return task

    def list_tasks(self) -> list[MCPBackgroundTask]:
        """按启动时间倒序列出所有已知 task (内存 + manifest 并集)。"""
        with self._lock:
            known = set(self._tasks)
        out: dict[str, MCPBackgroundTask] = {
            tid: t for tid, t in list(self._tasks.items())
        }
        for path in self._root.glob("mctp-*.json"):
            tid = path.stem
            if tid in known:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            out[tid] = MCPBackgroundTask(
                task_id=tid, server=data.get("server", ""), tool=data.get("tool", ""),
                arguments=dict(data.get("arguments", {})),
                started_at=float(data.get("started_at", time.time())),
            )
            out[tid].status = data.get("status", "unknown")
            out[tid].result = data.get("result", "")
            out[tid].error = data.get("error")
            out[tid].finished_at = float(data.get("finished_at", 0.0) or 0.0)
        return sorted(out.values(), key=lambda t: t.started_at, reverse=True)

    def wait(self, task_id: str, timeout: Optional[float] = None) -> Optional[MCPBackgroundTask]:
        """阻塞等待 task 结束 (可选超时)。超时返回当前快照。"""
        task = self.get(task_id)
        if task is None:
            return None
        deadline = None if timeout is None else time.time() + timeout
        while task.status == "running":
            if deadline is not None and time.time() >= deadline:
                break
            time.sleep(self._poll_interval)
        return self.get(task_id) or task

    def cancel(self, task_id: str) -> bool:
        """请求取消。见模块说明: 无法真正中断 stdio 调用，只置标记。"""
        task = self.get(task_id)
        if task is None or task.status != "running":
            return False
        task.cancel_requested = True
        with self._lock:
            live = self._tasks.get(task_id)
            if live is not None:
                live.cancel_requested = True
        return True

    # ------------------------------------------------------------ 持久化

    def _path(self, task_id: str) -> Path:
        return self._root / f"{task_id}.json"

    def _persist(self, task: MCPBackgroundTask, status: Optional[str] = None) -> None:
        data = task.to_dict()
        if status is not None:
            data["status"] = status
        data["finished_at"] = task.finished_at
        target = task._path or self._path(task.task_id)
        try:
            target.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        except OSError as exc:
            log.warning("MCP task manifest 落盘失败 (非致命, 内存仍为权威): %s", exc)

    def _load(self, task_id: str) -> Optional[dict[str, Any]]:
        try:
            return cast_json(self._path(task_id).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None


def cast_json(text: str) -> dict[str, Any]:
    return json.loads(text)
