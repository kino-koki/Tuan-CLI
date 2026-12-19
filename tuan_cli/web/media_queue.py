# -*- coding: utf-8 -*-
"""媒体任务队列 —— ComfyUI 式后台调度 (长耗时生成任务的排队/并发/取消)。

设计要点:
* 纯 Python stdlib, 不引入第三方队列库。
* 线程池并发 (默认 max_workers=2), 长耗时任务不阻塞主线程。
* 任务状态机: pending → running → done / error / cancelled。
* 每个任务记录 started_at / finished_at / result / error, 供前端轮询。
* 全局单例 ``MediaQueue()`` (由 WebServer 持有), 通过 ``/api/media/jobs`` 暴露。
"""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

_MAX_HISTORY = 200
_MAX_WORKERS = 2


class MediaJob:
    """单个媒体任务的运行时状态。"""

    __slots__ = ("id", "kind", "params", "status", "result", "error",
                 "created_at", "started_at", "finished_at", "future")

    def __init__(self, kind: str, params: dict[str, Any]) -> None:
        self.id = f"job_{uuid.uuid4().hex[:12]}"
        self.kind = str(kind)  # "t2i" / "t2v" / "i2v" / "tts" / "music" / "encode" / "codeanim"
        self.params = params or {}
        self.status = "pending"
        self.result: Any = None
        self.error: Optional[str] = None
        self.created_at = time.time()
        self.started_at: Optional[float] = None
        self.finished_at: Optional[float] = None
        self.future: Optional[Future] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "params": self.params,
            "status": self.status, "result": self.result, "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed": (self.finished_at or time.time()) - (self.started_at or self.created_at),
        }


class MediaQueue:
    """全局媒体任务队列 (线程池 + 状态追踪)。

    用法::

        q = MediaQueue()
        job = q.submit("t2i", {"prompt": "cat", "model": "FLUX.1-schnell"},
                       fn=lambda p: generate_image(p))
        # 前端轮询 q.get(job.id) 直到 status in ("done", "error", "cancelled")
    """

    def __init__(self, max_workers: int = _MAX_WORKERS) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers,
                                            thread_name_prefix="media-q")
        self._jobs: dict[str, MediaJob] = {}
        self._lock = threading.Lock()

    # -- 提交 --

    def submit(self, kind: str, params: dict[str, Any],
               fn: Callable[[dict[str, Any]], Any]) -> MediaJob:
        """提交一个任务。``fn(params) -> result`` 在后台线程执行。

        fn 返回值存入 job.result; 抛异常则 job.error + status="error"。
        """
        job = MediaJob(kind, params)
        with self._lock:
            self._jobs[job.id] = job
            self._prune_locked()
        job.future = self._executor.submit(self._run, job, fn)
        return job

    def _run(self, job: MediaJob, fn: Callable[[dict[str, Any]], Any]) -> None:
        if job.status == "cancelled":
            return
        job.status = "running"
        job.started_at = time.time()
        try:
            result = fn(job.params)
            if job.status == "cancelled":
                return
            job.result = result
            job.status = "done"
        except Exception as exc:  # noqa: BLE001
            job.error = str(exc)
            job.status = "error"
        finally:
            job.finished_at = time.time()

    # -- 查询 --

    def get(self, job_id: str) -> Optional[MediaJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self, limit: int = 50,
                  status: Optional[str] = None) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._jobs.values())
        if status:
            items = [j for j in items if j.status == status]
        items.sort(key=lambda j: j.created_at, reverse=True)
        return [j.to_dict() for j in items[:limit]]

    def stats(self) -> dict[str, int]:
        with self._lock:
            jobs = list(self._jobs.values())
        return {
            "total": len(jobs),
            "pending": sum(1 for j in jobs if j.status == "pending"),
            "running": sum(1 for j in jobs if j.status == "running"),
            "done": sum(1 for j in jobs if j.status == "done"),
            "error": sum(1 for j in jobs if j.status == "error"),
            "cancelled": sum(1 for j in jobs if j.status == "cancelled"),
        }

    # -- 控制 --

    def cancel(self, job_id: str) -> bool:
        """取消任务。已 running 的任务尝试 future.cancel() (可能失败)。"""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
            if job.status in ("done", "error", "cancelled"):
                return False
            job.status = "cancelled"
        if job.future is not None:
            job.future.cancel()
        return True

    def clear_finished(self) -> int:
        """清理已完成任务 (done/error/cancelled), 返回清理数。"""
        with self._lock:
            to_del = [jid for jid, j in self._jobs.items()
                      if j.status in ("done", "error", "cancelled")]
            for jid in to_del:
                del self._jobs[jid]
        return len(to_del)

    def _prune_locked(self) -> None:
        """超限清理最旧已完成任务。"""
        finished = [(jid, j) for jid, j in self._jobs.items()
                    if j.status in ("done", "error", "cancelled")]
        if len(finished) <= _MAX_HISTORY:
            return
        finished.sort(key=lambda x: x[1].finished_at or 0)
        for jid, _ in finished[:len(finished) - _MAX_HISTORY]:
            del self._jobs[jid]

    def shutdown(self, wait: bool = False) -> None:
        """优雅关闭 (进程退出时调用)。"""
        self._executor.shutdown(wait=wait)
