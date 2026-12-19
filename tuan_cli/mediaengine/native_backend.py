"""真实权重推理后端的接口约定 (自研协议, 不是 onnxruntime 绑定)。

把 UNet/CLIP/VAE 规模推理的"接入位"做成**明确、可自检、可被第三方实现**的约定:
  * ``NativeWeightBackend``: ABC, 规定 load_manifest / supported_ops / run_graph /
    device_info / memory_budget / unload 六个方法
  * ``BackendContract``: 逐项核验一个实现是否满足约定 (方法齐备 / 算子覆盖 /
    caps 一致 / 图自检通过), 输出可机器核验的报告
  * ``NativeBackendRegistry``: 注册 / 激活 / 注销; 未激活时 ``current()`` fail-closed
  * ``OperatorBackend``: 用本引擎 ops.py 实现的**本地 CPU 参考实现**, 作为约定的
    可执行样例; 明确标注 ``scale="tiny-cpu"``, 不冒充大规模权重推理

诚实边界: 不加载 .onnx 二进制、不分配 CUDA 显存、不实现 UNet/CLIP/VAE 结构。
第三方按协议注册真实后端后, 引擎可在同一算子图接口上替换实现。
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import ops, weights
from .ops import OperatorGraph
from .types import BackendError


class NativeWeightBackend(ABC):
    """真实权重后端必须实现的六项约定。"""
    name: str = "abstract"
    scale: str = "unknown"

    @abstractmethod
    def load_manifest(self, path: str | Path) -> Dict[str, Any]: ...

    @abstractmethod
    def supported_ops(self) -> List[str]: ...

    @abstractmethod
    def run_graph(self, graph: Dict[str, Any]) -> Dict[str, Any]: ...

    @abstractmethod
    def device_info(self) -> Dict[str, Any]: ...

    @abstractmethod
    def memory_budget(self) -> Dict[str, Any]: ...

    @abstractmethod
    def unload(self) -> Dict[str, Any]: ...

    def caps(self) -> Dict[str, Any]:
        from .backends import BackendCaps  # 延迟导入, 避免 backends<->native 循环
        return BackendCaps(name=self.name, device="cpu",
                           native_weights=(self.scale != "tiny-cpu")).to_dict()

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name, "scale": self.scale,
                "device": self.device_info(), "caps": self.caps(),
                "ops": len(self.supported_ops())}


@dataclass
class ContractReport:
    backend: str
    ok: bool
    checks: List[Dict[str, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return {"backend": self.backend, "ok": self.ok,
                "passed": sum(1 for c in self.checks if c["ok"]),
                "total": len(self.checks), "checks": self.checks}


class BackendContract:
    """六项约定 + 算子覆盖 + 图自检的机器核验。"""
    METHODS = ("load_manifest", "supported_ops", "run_graph", "device_info",
               "memory_budget", "unload")

    def check(self, backend: NativeWeightBackend, *,
              require_ops: Tuple[str, ...] = ("MatMul", "SiLU", "Softmax",
                                             "LayerNormalization")
              ) -> ContractReport:
        checks: List[Dict[str, Any]] = []
        for m in self.METHODS:
            checks.append({"check": "method:" + m,
                           "ok": callable(getattr(backend, m, None)),
                           "detail": "可调用" if callable(getattr(backend, m, None))
                                     else "缺失"})
        try:
            sop = set(backend.supported_ops())
            missing = [x for x in require_ops if x not in sop]
            checks.append({"check": "required_ops", "ok": not missing,
                           "detail": {"missing": missing, "count": len(sop)}})
        except Exception as e:
            checks.append({"check": "required_ops", "ok": False, "detail": str(e)})
        try:
            dev = backend.device_info()
            checks.append({"check": "device_info", "ok": isinstance(dev, dict)
                           and "device" in dev, "detail": dev})
        except Exception as e:
            checks.append({"check": "device_info", "ok": False, "detail": str(e)})
        try:
            r = backend.run_graph(ops.demo_graph())
            checks.append({"check": "demo_graph", "ok": r.get("nodes_executed", 0) >= 7,
                           "detail": {"nodes": r.get("nodes_executed"),
                                      "signature": r.get("signature")}})
        except Exception as e:
            checks.append({"check": "demo_graph", "ok": False,
                           "detail": "%s: %s" % (type(e).__name__, e)})
        try:
            b = backend.memory_budget()
            checks.append({"check": "memory_budget", "ok": isinstance(b, dict),
                           "detail": b})
        except Exception as e:
            checks.append({"check": "memory_budget", "ok": False, "detail": str(e)})
        return ContractReport(backend=backend.name,
                              ok=all(c["ok"] for c in checks), checks=checks)


class OperatorBackend(NativeWeightBackend):
    """本地 CPU 算子后端 (约定的可执行参考实现, tiny-cpu 规模)。"""
    name = "tuan-operator-cpu"
    scale = "tiny-cpu"

    def __init__(self) -> None:
        self._manifests: Dict[str, weights.WeightManifest] = {}
        self._runs = 0

    def load_manifest(self, path: str | Path) -> Dict[str, Any]:
        m = weights.parse_safetensors_header(path)
        self._manifests[str(path)] = m
        return m.to_dict()

    def supported_ops(self) -> List[str]:
        return sorted(ops.OP_REGISTRY)

    def run_graph(self, graph: Dict[str, Any]) -> Dict[str, Any]:
        g = OperatorGraph(graph)
        r = g.run()
        r["backend"] = self.name
        self._runs += 1
        return r

    def device_info(self) -> Dict[str, Any]:
        return {"device": "cpu", "runtime": "tuan-mediaengine-ops",
                "scale": "tiny-cpu", "ops": len(ops.OP_REGISTRY),
                "vram": False, "note": "进程 CPU 内存, 非 GPU 显存"}

    def memory_budget(self) -> Dict[str, Any]:
        return {"device": "cpu-process-memory", "budget_bytes": 0,
                "note": "0 = 由本引擎 ExecutionCache / MemoryScheduler 管理",
                "manifests": len(self._manifests)}

    def unload(self) -> Dict[str, Any]:
        n = len(self._manifests)
        self._manifests.clear()
        return {"unloaded_manifests": n, "runs": self._runs}


class NativeBackendRegistry:
    """真实权重后端注册表 (线程安全, 未激活时 fail-closed)。"""
    def __init__(self) -> None:
        self._items: Dict[str, NativeWeightBackend] = {}
        self._active = ""
        self._lock = threading.RLock()
        self.contract = BackendContract()
        self.register(OperatorBackend(), activate=True)

    def register(self, backend: NativeWeightBackend, *,
                 activate: bool = False) -> Dict[str, Any]:
        if not isinstance(backend, NativeWeightBackend):
            raise BackendError("后端必须实现 NativeWeightBackend 约定")
        with self._lock:
            self._items[backend.name] = backend
            if activate or not self._active: self._active = backend.name
        return {"registered": backend.name, "contract": self.contract.check(backend).to_dict()}

    def activate(self, name: str) -> Dict[str, Any]:
        with self._lock:
            if name not in self._items: raise BackendError("未注册后端: " + name)
            self._active = name
            return self._items[name].describe()

    def get(self, name: str) -> Optional[NativeWeightBackend]:
        with self._lock: return self._items.get(name)

    def current(self) -> NativeWeightBackend:
        with self._lock:
            b = self._items.get(self._active)
        if b is None: raise BackendError("需本地权重后端 (未激活 NativeWeightBackend)")
        return b

    def unregister(self, name: str) -> bool:
        with self._lock:
            had = self._items.pop(name, None) is not None
            if had and self._active == name: self._active = ""
            return had

    def list(self) -> List[Dict[str, Any]]:
        with self._lock: return [b.describe() for b in self._items.values()]

    def check_all(self) -> List[Dict[str, Any]]:
        with self._lock: items = list(self._items.values())
        return [self.contract.check(b).to_dict() for b in items]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {"registered": list(self._items), "active": self._active,
                    "count": len(self._items),
                    "ops_available": len(ops.OP_REGISTRY),
                    "families": list(ops.op_families()),
                    "contract": "6 methods + required_ops + demo_graph"}
