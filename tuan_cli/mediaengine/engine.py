"""自研异步执行引擎: 多工作流并发、部分重执行、中断、事件流与历史。

对齐 ComfyUI 最新版本执行语义里的**架构能力** (自定义实现, 不调用其代码):
  * 提交期校验返回 node_errors; 拓扑顺序由图结构决定, 与画布坐标无关
  * 节点级缓存 + execution_cached; 改一个参数只重算下游
  * Multiple Concurrent Workflows: 线程池真并发, 每图独立状态与取消令牌
  * 事件: execution_start / executing / progress / executed / execution_cached /
    execution_error / execution_interrupted / execution_success / status
  * prompt cache / model prefetch / 编译缓存由 ModelManager 提供
  * 历史与队列状态可查询; 中断为协作式, 节点边界检查
"""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .backends import (BackendContext, InferenceBackend, MemoryPolicy,
                       ModelManager, PrecisionPolicy, ReferenceBackend,
                       SparseAttentionPolicy, negotiate_caps)
from .execution_cache import ExecutionCache
from .graph import cache_key, resolve_inputs, topological_order, validate_workflow
from .nodes import NodeRegistry, default_registry
from .types import (BackendError, ExecutionEvent, Interrupted, MediaEngineError,
                    Workflow, WorkflowError)

EventListener = Callable[[ExecutionEvent], None]


@dataclass
class Job:
    """一次工作流提交的运行态。"""
    id: str
    wf: Workflow
    status: str = "pending"        # pending | running | done | error | interrupted
    number: int = 0
    result: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    node_errors: Dict[str, List[str]] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    cancel: threading.Event = field(default_factory=threading.Event)
    future: Optional[Future] = None
    events: List[ExecutionEvent] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"prompt_id": self.id, "number": self.number, "status": self.status,
                "client_id": self.wf.client_id, "result": self.result,
                "error": self.error, "node_errors": self.node_errors,
                "created_at": self.created_at, "started_at": self.started_at,
                "finished_at": self.finished_at,
                "elapsed": (self.finished_at or time.time()) - (self.started_at or self.created_at)}


class MediaEngine:
    """自研媒体生成引擎 (单进程、多工作流并发)。"""

    def __init__(self, *, registry: Optional[NodeRegistry] = None,
                 backend: Optional[InferenceBackend] = None,
                 models: Optional[ModelManager] = None,
                 max_workers: int = 2,
                 workdir: Optional[str | Path] = None,
                 history_limit: int = 200,
                 cache_bytes: int = 64 * 1024 * 1024,
                 cache_entries: int = 512) -> None:
        self.registry = registry or default_registry()
        self.backend = backend or ReferenceBackend()
        self.models = models or ModelManager()
        self.memory: MemoryPolicy = self.models.memory
        self.precision: PrecisionPolicy = self.models.precision
        self.sparse = SparseAttentionPolicy()
        self.workdir = Path(workdir or (Path.cwd() / ".tuan" / "mediaengine"))
        self.workdir.mkdir(parents=True, exist_ok=True)
        self._max_workers = max_workers
        self._pool = ThreadPoolExecutor(max_workers=max_workers,
                                        thread_name_prefix="mediaengine")
        self._jobs: Dict[str, Job] = {}
        self._order: List[str] = []
        self._listeners: List[EventListener] = []
        self.cache = ExecutionCache(
            max_bytes=cache_bytes, max_entries=cache_entries,
            persist_path=self.workdir / "execution_cache.bin")
        self._lock = threading.RLock()
        self._history_limit = max(1, history_limit)
        self._counter = 0

    # -- 事件 --

    def subscribe(self, fn: EventListener) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(fn)
        def off() -> None:
            with self._lock:
                if fn in self._listeners:
                    self._listeners.remove(fn)
        return off

    def _emit(self, event: str, job: Job, *, node_id: Optional[str] = None,
              node_type: Optional[str] = None, **data: Any) -> None:
        ev = ExecutionEvent(event=event, prompt_id=job.id, node_id=node_id,
                            node_type=node_type, data=data)
        with self._lock:
            job.events.append(ev)
            listeners = list(self._listeners)
            remaining = len([j for j in self._jobs.values()
                             if j.status in ("pending", "running")])
        for fn in listeners:
            try:
                fn(ev)
            except Exception:
                pass
        if event in ("execution_start", "execution_success", "execution_error",
                     "execution_interrupted", "status"):
            self._emit_status(job, remaining)

    def _emit_status(self, job: Job, remaining: int) -> None:
        ev = ExecutionEvent(event="status", prompt_id=job.id,
                            data={"exec_info": {"queue_remaining": remaining}})
        with self._lock:
            job.events.append(ev)
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(ev)
            except Exception:
                pass

    # -- 提交 --

    def submit(self, wf: Workflow) -> Job:
        """提交工作流; 校验失败抛 WorkflowError(带 node_errors), 不入队。"""
        errs = validate_workflow(wf, self.registry)
        if errs:
            raise WorkflowError("工作流校验失败: " + repr(errs))
        with self._lock:
            self._counter += 1
            job = Job(id=wf.prompt_id or ("p_" + uuid.uuid4().hex[:12]),
                      wf=wf, number=self._counter)
            self._jobs[job.id] = job
            self._order.append(job.id)
            while len(self._order) > self._history_limit:
                old = self._order.pop(0)
                if self._jobs.get(old) and self._jobs[old].status in ("done", "error", "interrupted"):
                    self._jobs.pop(old, None)
        job.future = self._pool.submit(self._run, job)
        self._emit("status", job)
        return job

    def interrupt(self, prompt_id: Optional[str] = None) -> int:
        """协作式中断; 不传 id 则中断当前所有运行中任务。返回受影响数。"""
        with self._lock:
            targets = [j for j in self._jobs.values() if j.status in ("pending", "running")
                       and (prompt_id is None or j.id == prompt_id)]
        for j in targets:
            j.cancel.set()
        return len(targets)

    def clear_pending(self) -> int:
        """仅清除尚未开始的任务 (协作式取消, 不强行终止线程)。"""
        with self._lock:
            targets = [j for j in self._jobs.values() if j.status == "pending"]
        for j in targets:
            j.cancel.set()
        return len(targets)

    def clear_history(self) -> int:
        """只清理已结束的历史记录, 运行中任务不动。"""
        with self._lock:
            done = [k for k, j in self._jobs.items()
                    if j.status in ("done", "error", "interrupted")]
            for k in done:
                self._jobs.pop(k, None)
                if k in self._order:
                    self._order.remove(k)
        return len(done)

    def set_backend(self, backend: InferenceBackend, *,
                    required_caps: Tuple[str, ...] = ()) -> Dict[str, Any]:
        """切换推理后端并做能力协商; 缺必需能力时拒绝切换 (fail-closed)。"""
        if not isinstance(backend, InferenceBackend):
            raise BackendError("后端必须实现 InferenceBackend 协议")
        neg = negotiate_caps(backend.caps, required=required_caps)
        with self._lock:
            self.backend = backend
        return neg

    def stats(self) -> Dict[str, Any]:
        """引擎运行统计 (缓存命中 / 模型 / 队列 / 后端)。"""
        return {"execution_cache": self.cache.stats(), "models": self.models.stats(),
                "queue": self.queue_status(), "backend": self.backend.capabilities(),
                "precision": self.precision.to_dict(), "history": len(self._jobs),
                "max_workers": self._max_workers}

    def save_cache(self) -> Dict[str, Any]:
        return self.cache.save()

    def shutdown(self, wait: bool = True) -> None:
        self._pool.shutdown(wait=wait)

    # -- 查询 --

    def get(self, prompt_id: str) -> Optional[Job]:
        with self._lock:
            return self._jobs.get(prompt_id)

    def history(self, prompt_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if prompt_id:
                j = self._jobs.get(prompt_id)
                return {prompt_id: j.to_dict()} if j else {}
            return {k: v.to_dict() for k, v in self._jobs.items()}

    def events(self, prompt_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            jobs = [self._jobs[prompt_id]] if prompt_id and prompt_id in self._jobs \
                else list(self._jobs.values())
            out: List[ExecutionEvent] = []
            for j in jobs:
                out.extend(j.events)
            return [e.to_dict() for e in out]

    def queue_status(self) -> Dict[str, Any]:
        with self._lock:
            return {"queue_running": [j.id for j in self._jobs.values()
                                      if j.status == "running"],
                    "queue_pending": [j.id for j in self._jobs.values()
                                      if j.status == "pending"],
                    "total": len(self._jobs),
                    "max_workers": self._max_workers}

    # -- 执行 --

    def _run(self, job: Job) -> None:
        wf = job.wf
        with self._lock:
            job.status = "running"
            job.started_at = time.time()
        self._emit("execution_start", job, timestamp=time.time())
        order = topological_order(wf)
        if order is None:
            self._fail(job, "拓扑排序失败", None)
            return
        outputs: Dict[str, Tuple[Any, ...]] = {}
        upstream_keys: Dict[str, str] = {}
        cached_nodes: List[str] = []
        nid: Optional[str] = None
        try:
            for nid in order:
                if job.cancel.is_set():
                    raise Interrupted("execution_interrupted")
                node = wf.nodes[nid]
                spec = self.registry.get(node.ntype)
                if spec is None:
                    raise WorkflowError("未注册节点: " + node.ntype)

                if node.mode == "bypass":
                    # bypass: 把第一个链接输入透传为输出 (与画布 bypass 语义一致)
                    first = next((v for v in node.inputs.values()
                                  if isinstance(v, (list, tuple)) and len(v) == 2), None)
                    if first is None:
                        outputs[nid] = tuple(None for _ in spec.outputs)
                    else:
                        src, slot = first[0], first[1]
                        val = outputs[src][slot] if src in outputs and slot < len(outputs[src]) else None
                        outputs[nid] = (val,) + tuple(None for _ in range(len(spec.outputs) - 1))
                    upstream_keys[nid] = "bypass:" + nid
                    continue

                resolved = resolve_inputs(node, spec, outputs)
                deps = {k: upstream_keys.get(v[0], "") for k, v in node.inputs.items()
                        if isinstance(v, (list, tuple)) and len(v) == 2}
                ck = cache_key(node, spec, resolved, deps)
                upstream_keys[nid] = ck

                hit = self.cache.get(ck)
                if hit is not None:
                    outputs[nid] = hit
                    cached_nodes.append(nid)
                    self._emit("execution_cached", job, nodes=[nid], node_type=node.ntype)
                    continue

                self._emit("executing", job, node_id=nid, node_type=node.ntype)
                prec = self.precision.for_node(nid, node.precision)
                ctx = BackendContext(
                    backend=self.backend, models=self.models,
                    workdir=self.workdir / job.id,
                    progress=lambda v, m, name, j=job, n=nid: self._emit(  # type: ignore[misc]
                        "progress", j, node_id=n, value=v, max=m, name=name),
                    cancelled=job.cancel.is_set, precision=prec,
                    sparse=self.sparse, node_id=nid)
                t0 = time.time()
                out = self.registry.execute(node, resolved, ctx)
                outputs[nid] = tuple(out)
                self.cache.put(ck, outputs[nid])
                self._emit("executed", job, node_id=nid, node_type=node.ntype,
                           output=_ui_summary(out), elapsed=round(time.time() - t0, 4))
        except Interrupted as e:
            self._interrupted(job, str(e), order.index(nid) if nid and nid in order else 0)
            return
        except (BackendError, WorkflowError, MediaEngineError, ValueError,
                OSError, KeyError, TypeError) as e:
            self._fail(job, str(e), nid if order else None, type(e).__name__,
                       "".join(traceback.format_exception_only(type(e), e)).strip())
            return
        except Exception as e:  # 兜底: 绝不静默吞掉
            self._fail(job, "%s: %s" % (type(e).__name__, e),
                       nid if order else None, type(e).__name__,
                       traceback.format_exc(limit=4))
            return

        with self._lock:
            job.status = "done"
            job.finished_at = time.time()
            job.result = {"outputs": {k: _ui_summary(v) for k, v in outputs.items()},
                          "cached_nodes": cached_nodes,
                          "assets": _collect_assets(outputs),
                          "prompt_cache_entries": self.models.stats()["prompt_cache"],
                          "execution_cache": self.cache.stats()}
        self._emit("execution_success", job, timestamp=time.time())

    def _fail(self, job: Job, msg: str, node_id: Optional[str],
              kind: str = "Error", detail: str = "") -> None:
        with self._lock:
            job.status = "error"
            job.error = msg
            job.finished_at = time.time()
            if node_id:
                job.node_errors.setdefault(node_id, []).append(msg)
        self._emit("execution_error", job, node_id=node_id,
                   exception_type=kind, exception_message=msg, detail=detail)

    def _interrupted(self, job: Job, msg: str, idx: int) -> None:
        with self._lock:
            job.status = "interrupted"
            job.error = msg
            job.finished_at = time.time()
        order = topological_order(job.wf) or []
        self._emit("execution_interrupted", job,
                   node_id=order[idx] if idx < len(order) else None,
                   executed=order[:idx])


def _ui_summary(out: Tuple[Any, ...]) -> Dict[str, Any]:
    """给前端的轻量 UI 摘要, 不序列化大像素缓冲。"""
    d: Dict[str, Any] = {"count": len(out)}
    items: List[Any] = []
    for v in out:
        if hasattr(v, "to_dict"):
            items.append(v.to_dict())
        elif hasattr(v, "width") and hasattr(v, "height"):
            items.append({"type": "frame", "width": v.width, "height": v.height})
        elif isinstance(v, list):
            items.append({"type": "frames", "count": len(v)})
        elif isinstance(v, (str, int, float, bool)) or v is None:
            items.append(v)
        else:
            items.append({"type": type(v).__name__})
    d["items"] = items
    return d


def _collect_assets(outputs: Dict[str, Tuple[Any, ...]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    def walk(v: Any) -> None:
        if hasattr(v, "to_dict") and hasattr(v, "sha256"):
            out.append(v.to_dict())
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    for tup in outputs.values():
        walk(tup)
    return out
