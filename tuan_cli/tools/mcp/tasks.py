"""长时 MCP task 立即转后台、完成再通知 (B6 ``mcp_tasks_background`` 真补齐)。

差距口径: ``core/background.py`` 的 ``BackgroundRunner`` 已有 Agent 级后台任务
基建, 但 **MCP ``tools/call``** 仍是 ``MCPClient.call_tool`` 的同步阻塞调用
(``fut.result(timeout)`` 卡住整个调用方)。CC v2.1.319 把长时 MCP task 立即转
后台、完成再通知; 本模块把这层语义接到既有 MCP 工具面。

设计约束:
1. **不改同步链路**: ``call_tool`` 行为逐字不变; 新增 ``call_tool_background()``
   作为唯一后台入口 (由 ``MCPClient`` 挂接, 复用同一份安全策略/审计)。
2. **立即返回**: 提交后马上给 ``job_id``, 工作线程跑原 call_tool; 不等待、
   不占调用方超时预算。
3. **完成再通知**: 终态通过既有 ``SecurityEventBus`` 发
   ``security.mcp.task_completed`` 结构化事件 (Notification 语义), 载荷脱敏、
   有界; 不弹窗、不阻塞、不反噬裁决。
4. **可查 / 可取消**: ``status()`` / ``get()`` / ``cancel()`` / ``wait()``;
   取消只是"不再采纳结果", **不谎称已杀掉 server 侧任务** (如实边界)。
5. **失败闭合**: 调用异常收敛为 ``failed`` 终态并留结构化原因, 不掀翻线程。

用法::

    broker = MCPTaskBroker()
    job = broker.submit(lambda: client.call_tool("long_run", {}))
    # job["job_id"] 立即返回; broker.wait(job["job_id"]) 取终态
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from ...core.safe_text import safe_hook_text

log = logging.getLogger(__name__)

EVENT_TYPE = "security.mcp.task_completed"
TERMINAL = ("done", "failed", "cancelled")
MAX_RESULT = 2000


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


__all__ = ["MCPTaskBroker", "MCPTask", "EVENT_TYPE"]
