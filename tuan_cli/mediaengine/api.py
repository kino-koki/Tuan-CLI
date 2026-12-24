"""自研引擎的 API 面 (无 ComfyUI 进程/端口依赖)。

路由语义对齐通用节点图服务的常见形状, 方便现有 Web 前端复用事件与轮询逻辑,
但**实现完全自有**: 没有 /ws 连接外部引擎、没有 8188 端口、没有桥接层。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .engine import MediaEngine
from .graph import diff_workflows, validate_workflow
from .providers import ProviderRegistry, default_providers
from .types import Workflow, WorkflowError


class MediaEngineAPI:
    """把 MediaEngine 暴露成可调用的 API 对象 (HTTP 层由调用方自行绑定)。"""
    def __init__(self, engine: Optional[MediaEngine] = None,
                 providers: Optional[ProviderRegistry] = None) -> None:
        self.engine = engine or MediaEngine()
        # 不可叫 self.providers: 会遮蔽下面的 providers() 方法 (真冲突)
        self.provider_registry = providers or default_providers()

    # -- 提交 (对齐 /prompt 的形状, 自研实现) --
    def submit(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            wf = Workflow.from_dict(payload)
        except (WorkflowError, ValueError, TypeError) as e:
            return {"error": str(e), "node_errors": {"_": [str(e)]}}
        errs = validate_workflow(wf, self.engine.registry)
        if errs:
            return {"error": "工作流校验失败", "node_errors": errs}
        job = self.engine.submit(wf)
        return {"prompt_id": job.id, "number": job.number,
                "node_errors": {}, "client_id": wf.client_id}

    def interrupt(self, prompt_id: Optional[str] = None) -> Dict[str, Any]:
        n = self.engine.interrupt(prompt_id)
        return {"interrupted": n}

    def history(self, prompt_id: Optional[str] = None) -> Dict[str, Any]:
        return self.engine.history(prompt_id)

    def queue(self) -> Dict[str, Any]:
        return self.engine.queue_status()

    def events(self, prompt_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.engine.events(prompt_id)

    def status(self) -> Dict[str, Any]:
        return {"queue": self.queue(), "features": self.features(),
                "models": self.engine.models.stats()}

    # -- 元信息 --
    def features(self) -> Dict[str, Any]:
        return {"engine": "tuan-mediaengine", "self_developed": True,
                "comfy_bridge": False, "external_process": False,
                "multi_workflow_concurrency": True,
                "partial_reexecution": True, "model_prefetch": True,
                "prompt_cache": True, "per_node_precision": True,
                "sparse_attention_vendor_agnostic": True,
                "offline_first": True,
                "backend": self.engine.backend.capabilities(),
                "node_types": len(self.engine.registry.catalog()),
                "max_workers": self.engine.queue_status()["max_workers"]}

    def object_info(self) -> List[Dict[str, Any]]:
        return self.engine.registry.catalog()

    def models(self, kind: str = "") -> List[Dict[str, str]]:
        return self.engine.models.list_models(kind)

    def providers(self, *, kind: str = "", task: str = "",
                  offline_only: bool = False) -> List[Dict[str, Any]]:
        return [p.to_dict() for p in self.provider_registry.list(
            kind=kind, task=task, offline_only=offline_only)]

    def task_matrix(self) -> Dict[str, List[str]]:
        return self.provider_registry.task_matrix()

    def diff(self, a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
        return diff_workflows(Workflow.from_dict(a), Workflow.from_dict(b))

    def view(self, path: str) -> Dict[str, Any]:
        """读取引擎产物元信息; 严格限制在 workdir 内, 防目录穿越。"""
        root = self.engine.workdir.resolve()
        try:
            p = Path(path).resolve()
        except (OSError, ValueError):
            return {"error": "非法路径"}
        if root not in p.parents and p != root:
            return {"error": "路径不在引擎产物目录内"}
        if not p.is_file():
            return {"error": "文件不存在"}
        if p.suffix == ".json":
            try:
                return {"path": str(p), "json": json.loads(p.read_text(encoding="utf-8"))}
            except (OSError, ValueError) as e:
                return {"error": str(e)}
        return {"path": str(p), "size": p.stat().st_size,
                "sha256": __import__("hashlib").sha256(p.read_bytes()).hexdigest()}
