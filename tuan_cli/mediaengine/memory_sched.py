"""自研权重块内存调度: 真字节预算、prefetch、LRU 卸载、从 safetensors 真重载。

把"显存/内存调度"从策略声明推进为**可执行记账**:
  * ``MemoryScheduler`` 按 Tensor 实际字节数记账 (shape × dtype 字节, 非虚报)
  * 超预算时按 LRU 真丢弃常驻块 (真释放引用), 需要时从 safetensors 真读回
  * ``prefetch`` 按即将执行的节点顺序预装载, 预算内优先保留热块
  * loads / evictions / hits / prefetches / bytes_used / peak_bytes 全部可核验
  * ``execute_plan``: 给一份节点计划, 真按序装载/卸载并输出可审计轨迹

诚实边界: 这是**进程内 CPU 内存调度**, 不是 CUDA/ROCm 显存分配或 GPU 张量卸载;
后者仍需真实推理后端。本模块不虚报 GPU 占用。
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from . import tensor, weights
from .backends import MemoryPolicy


@dataclass
class ResidentBlock:
    name: str
    t: tensor.Tensor
    nbytes: int
    loaded_at: float

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "shape": list(self.t.shape),
                "dtype": self.t.dtype, "nbytes": self.nbytes,
                "sha256": self.t.sha256()}


class MemoryScheduler:
    """线程安全的字节预算调度器 (真 LRU 卸载 + 真文件重载)。"""
    def __init__(self, manifest: weights.WeightManifest, *,
                 budget_bytes: int = 4096,
                 policy: Optional[MemoryPolicy] = None) -> None:
        self.manifest = manifest
        self.budget = max(64, int(budget_bytes))
        self.policy = policy or MemoryPolicy()
        self._resident: "OrderedDict[str, ResidentBlock]" = OrderedDict()
        self._lock = threading.RLock()
        self.loads = 0
        self.hits = 0
        self.evictions = 0
        self.prefetches = 0
        self.peak_bytes = 0
        self.trace: List[Dict[str, Any]] = []

    def _nbytes(self, t: tensor.Tensor) -> int:
        return t.size * weights._DTYPE_BYTES.get(t.dtype, 4)

    def _evict_to_fit(self, need: int) -> None:
        while (sum(b.nbytes for b in self._resident.values()) + need > self.budget
               and self._resident):
            name, blk = self._resident.popitem(last=False)
            self.evictions += 1
            self.trace.append({"op": "evict", "name": name,
                               "bytes": blk.nbytes, "ts": time.time()})

    def get(self, name: str) -> tensor.Tensor:
        """取用张量: 命中常驻或真从 safetensors 重载, 超预算按 LRU 卸载。"""
        with self._lock:
            if name in self._resident:
                self._resident.move_to_end(name)
                self.hits += 1
                self.trace.append({"op": "hit", "name": name, "ts": time.time()})
                return self._resident[name].t
            t = tensor.load_tensor(self.manifest, name)
            nb = self._nbytes(t)
            if nb > self.budget:
                raise ValueError("张量 %s (%dB) 超过预算 %dB" % (name, nb, self.budget))
            self._evict_to_fit(nb)
            self._resident[name] = ResidentBlock(name, t, nb, time.time())
            self.loads += 1
            used = sum(b.nbytes for b in self._resident.values())
            self.peak_bytes = max(self.peak_bytes, used)
            self.trace.append({"op": "load", "name": name, "bytes": nb,
                               "used": used, "ts": time.time()})
            return t

    def prefetch(self, names: List[str]) -> Dict[str, Any]:
        """按计划顺序预装载 (预算内, 不驱逐刚预取的热块之外的最小 LRU)。"""
        with self._lock:
            before = self.loads
            skipped: List[str] = []
            for n in names:
                if n not in self._resident:
                    try:
                        self.get(n)
                        self.prefetches += 1
                    except ValueError:
                        # 单块超预算: prefetch 是尽力而为, 不阻断计划
                        skipped.append(n)
                        self.trace.append({"op": "prefetch_skip_over_budget",
                                           "name": n, "ts": time.time()})
            return {"requested": len(names), "loaded": self.loads - before,
                    "skipped": skipped, "resident": len(self._resident)}

    def execute_plan(self, plan: List[List[str]]) -> Dict[str, Any]:
        """按节点顺序真装载/命中, 输出可审计轨迹与统计。"""
        with self._lock:
            start = len(self.trace)
            for step, names in enumerate(plan):
                if self.policy.model_prefetch and step + 1 < len(plan):
                    self.prefetch(list(dict.fromkeys(plan[step + 1]))[:4])
                for n in names:
                    self.get(n)
            return {"steps": len(plan), "trace": self.trace[start:],
                    "stats": self.stats()}

    def resident(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [b.to_dict() for b in self._resident.values()]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            used = sum(b.nbytes for b in self._resident.values())
            return {"budget_bytes": self.budget, "bytes_used": used,
                    "peak_bytes": self.peak_bytes, "resident": len(self._resident),
                    "loads": self.loads, "hits": self.hits,
                    "evictions": self.evictions, "prefetches": self.prefetches,
                    "hit_rate": round(self.hits / max(1, self.hits + self.loads), 4),
                    "policy": self.policy.to_dict(),
                    "manifest": self.manifest.path,
                    "tensor_count": self.manifest.tensor_count,
                    "trace_len": len(self.trace),
                    "device": "cpu-process-memory (not GPU VRAM)"}
