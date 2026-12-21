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

本模块同时提供两套后台执行面 (合并自两条独立实现线, 互不替代):

- ``MCPBackgroundTasks`` —— 带 manifest 持久化 / 跨重启重建 / hooks
  Notification 通知的执行器, 由 ``tools/mcp/plugin.py`` 接线;
- ``MCPTaskBroker`` —— 进程内轻量 broker, 完成经既有 ``SecurityEventBus``
  发 ``security.mcp.task_completed`` 结构化事件, 由 ``tools/mcp/client.py``
  接线。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from ...core.safe_text import safe_hook_text

log = logging.getLogger(__name__)

# MCPTaskBroker 的结构化完成事件 (SecurityEventBus 事件类型)
EVENT_TYPE = "security.mcp.task_completed"
TERMINAL = ("done", "failed", "cancelled")
MAX_RESULT = 2000


# ============================================================================
# 执行器 A: MCPBackgroundTasks —— 持久化 manifest + hooks Notification
# ============================================================================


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
    return json.loads(text)  # type: ignore[no-any-return]


# ============================================================================
# 执行器 B: MCPTaskBroker —— 进程内 broker + SecurityEventBus 完成事件
# ============================================================================


@dataclass
class MCPTask:
    job_id: str
    submitted_at: float
    status: str = "running"        # running | done | failed | cancelled
    result: str = ""
    error: str = ""
    finished_at: float = 0.0
    _thread: Optional[threading.Thread] = field(default=None, repr=False)
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"job_id": self.job_id, "status": self.status,
                "submitted_at": self.submitted_at,
                "finished_at": self.finished_at,
                "elapsed_ms": round(
                    ((self.finished_at or time.time()) - self.submitted_at) * 1000, 1),
                "result": self.result[:MAX_RESULT], "error": self.error}


class MCPTaskBroker:
    """MCP 长时调用的后台化与完成通知 (进程内, 零额外服务)。"""

    def __init__(self, *, bus: Any = None, max_jobs: int = 64) -> None:
        self._bus = bus
        self.max_jobs = int(max_jobs)
        self._jobs: Dict[str, MCPTask] = {}
        self._lock = threading.Lock()
        self.notifications = 0
        self.failed_notifications = 0

    def submit(self, fn: Callable[[], str], *, label: str = "") -> Dict[str, Any]:
        """立即返回 job_id; 工作线程跑 ``fn`` (通常是 call_tool)。"""
        jid = uuid.uuid4().hex[:12]
        task = MCPTask(job_id=jid, submitted_at=time.time())
        with self._lock:
            if sum(1 for t in self._jobs.values() if t.status == "running") >= self.max_jobs:
                return {"job_id": "", "status": "failed",
                        "error": "后台 MCP 任务已达上限, 拒绝提交 (fail-closed)"}
            self._jobs[jid] = task

        def _work() -> None:
            try:
                out = fn()
                text = out if isinstance(out, str) else str(out)
            except (TypeError, ValueError, AttributeError, OSError, RuntimeError) as exc:
                text = ""
                task.error = type(exc).__name__
            with self._lock:
                if task._cancel.is_set():
                    task.status = "cancelled"
                elif task.error:
                    task.status = "failed"
                else:
                    task.status = "done"
                    task.result = safe_hook_text(text, limit=MAX_RESULT)
                task.finished_at = time.time()
            self._emit(task, label)

        th = threading.Thread(target=_work, name="mcp-task-" + jid, daemon=True)
        task._thread = th
        th.start()
        return {"job_id": jid, "status": "running", "submitted_at": task.submitted_at}

    def _emit(self, task: MCPTask, label: str) -> None:
        """完成通知走既有总线; 失败只计数, 不改任务终态。"""
        bus = self._bus
        if bus is None:
            return
        try:
            from ...core.security_bus import SecurityEvent
            bus.emit(SecurityEvent(
                event_type=EVENT_TYPE, timestamp=task.finished_at,
                payload={"job_id": task.job_id, "status": task.status,
                         "label": safe_hook_text(label, limit=200),
                         "result": task.result[:MAX_RESULT], "error": task.error},
                source="mcp_tasks_background",
                severity="info" if task.status == "done" else "low"))
            self.notifications += 1
        except (ImportError, AttributeError, TypeError, ValueError, OSError) as exc:
            self.failed_notifications += 1
            log.debug("MCPTaskBroker._emit(): 完成通知失败已忽略: %s",
                      type(exc).__name__)

    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            t = self._jobs.get(str(job_id or ""))
            return t.to_dict() if t else None

    def wait(self, job_id: str, timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            t = self._jobs.get(str(job_id or ""))
        if t is None or t._thread is None:
            return None
        t._thread.join(timeout)
        with self._lock:
            return t.to_dict() if t.status in TERMINAL else {
                "job_id": t.job_id, "status": "running"}

    def cancel(self, job_id: str) -> bool:
        """标记取消 (不再采纳结果); **不宣称已终止 MCP server 侧执行**。"""
        with self._lock:
            t = self._jobs.get(str(job_id or ""))
            if t is None or t.status in TERMINAL:
                return False
            t._cancel.set()
            return True

    def status(self) -> Dict[str, Any]:
        with self._lock:
            rows = [t.to_dict() for t in self._jobs.values()]
        return {"total": len(rows),
                "running": sum(1 for r in rows if r["status"] == "running"),
                "done": sum(1 for r in rows if r["status"] == "done"),
                "failed": sum(1 for r in rows if r["status"] == "failed"),
                "cancelled": sum(1 for r in rows if r["status"] == "cancelled"),
                "notifications": self.notifications,
                "failed_notifications": self.failed_notifications,
                "cancel_semantics": "不采纳结果, 不宣称终止 server 侧任务"}


__all__ = [
    "MCPBackgroundTask", "MCPBackgroundTasks",
    "MCPTask", "MCPTaskBroker", "EVENT_TYPE", "cast_json",
]
