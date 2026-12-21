"""节点级执行缓存: 真实 LRU + 字节预算淘汰 + 持久化 + 命中统计。

对齐 ComfyUI 的 execution cache / partial re-execution 语义, 自研实现:
  * 按 cache_key 命中时跳过节点计算并发出 execution_cached 事件
  * OrderedDict 真实 LRU; 逐条目按实际像素字节估算 (Frame.data / 帧列表 / 标量)
  * 超过 max_bytes 或 max_entries 时从最久未用端淘汰, 统计 evictions
  * 重启后可 pickle 恢复 (仅加载引擎自身写出的缓存文件)
  * hits / misses / stores / evictions / bytes 全部可核验
"""
from __future__ import annotations

import hashlib
import pickle
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


def estimate_bytes(value: Any, _depth: int = 0) -> int:
    """真实估算一个输出元组的内存占用 (不靠 len(repr))。"""
    if _depth > 6:
        return 0
    if hasattr(value, "data") and isinstance(value.data, (bytes, bytearray)):
        return len(value.data)
    if isinstance(value, (bytes, bytearray)):
        return len(value)
    if isinstance(value, str):
        return len(value.encode("utf-8", "replace"))
    if isinstance(value, (int, float, bool)) or value is None:
        return 8
    if isinstance(value, (list, tuple)):
        return sum(estimate_bytes(v, _depth + 1) for v in value)
    if isinstance(value, dict):
        return sum(estimate_bytes(k, _depth + 1) + estimate_bytes(v, _depth + 1)
                   for k, v in value.items())
    if hasattr(value, "__dict__"):
        return sum(estimate_bytes(v, _depth + 1) for v in vars(value).values())
    return 64


class ExecutionCache:
    """线程安全的 LRU 执行缓存 (字节预算真实生效)。"""
    MAGIC = b"TUAN-MEDIA-CACHE-v1\x00"

    def __init__(self, *, max_bytes: int = 64 * 1024 * 1024,
                 max_entries: int = 512,
                 persist_path: Optional[str | Path] = None) -> None:
        self.max_bytes = max(1024, int(max_bytes))
        self.max_entries = max(1, int(max_entries))
        self.persist_path = Path(persist_path) if persist_path else None
        self._data: "OrderedDict[str, Tuple[Any, ...]]" = OrderedDict()
        self._sizes: Dict[str, int] = {}
        self._lock = threading.RLock()
        self.hits = 0
        self.misses = 0
        self.stores = 0
        self.evictions = 0
        self.loaded = 0
        self.last_error = ""
        if self.persist_path and self.persist_path.is_file():
            self.load()

    # -- 核心 --
    def get(self, key: str) -> Optional[Tuple[Any, ...]]:
        with self._lock:
            if key not in self._data:
                self.misses += 1
                return None
            self._data.move_to_end(key)
            self.hits += 1
            return self._data[key]

    def put(self, key: str, value: Tuple[Any, ...]) -> None:
        size = estimate_bytes(value)
        with self._lock:
            if key in self._data:
                self._data.pop(key, None)
                self._sizes.pop(key, None)
            self._data[key] = value
            self._sizes[key] = size
            self.stores += 1
            self._evict_locked()

    def _evict_locked(self) -> None:
        while (self._data and
               (sum(self._sizes.values()) > self.max_bytes
                or len(self._data) > self.max_entries)):
            k, _ = self._data.popitem(last=False)
            self._sizes.pop(k, None)
            self.evictions += 1

    def clear(self) -> int:
        with self._lock:
            n = len(self._data)
            self._data.clear(); self._sizes.clear()
            return n

    def __contains__(self, key: object) -> bool:
        with self._lock:
            return key in self._data

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    # -- 持久化 --
    def save(self) -> Dict[str, Any]:
        if not self.persist_path:
            return {"saved": False, "reason": "未配置 persist_path"}
        with self._lock:
            blob = pickle.dumps(dict(self._data), protocol=4)
        self.persist_path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.MAGIC + hashlib.sha256(blob).digest()[:8] + blob
        self.persist_path.write_bytes(payload)
        return {"saved": True, "path": str(self.persist_path),
                "entries": len(self._data), "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest()[:20]}

    def load(self) -> Dict[str, Any]:
        """只加载带本引擎 MAGIC 与校验和的缓存; 损坏则清空并记错, 不静默假成功。"""
        if not self.persist_path or not self.persist_path.is_file():
            return {"loaded": False}
        try:
            raw = self.persist_path.read_bytes()
            if not raw.startswith(self.MAGIC):
                raise ValueError("缓存文件 MAGIC 不符")
            digest, blob = raw[len(self.MAGIC):len(self.MAGIC) + 8], raw[len(self.MAGIC) + 8:]
            if hashlib.sha256(blob).digest()[:8] != digest:
                raise ValueError("缓存校验和不符")
            obj = pickle.loads(blob)  # 仅本引擎自身写出的本地文件
            if not isinstance(obj, dict):
                raise ValueError("缓存内容不是字典")
            with self._lock:
                self._data.clear(); self._sizes.clear()
                for k, v in obj.items():
                    self._data[str(k)] = tuple(v) if isinstance(v, (list, tuple)) else (v,)
                    self._sizes[str(k)] = estimate_bytes(self._data[str(k)])
                self._evict_locked()
                self.loaded = len(self._data)
            self.last_error = ""
            return {"loaded": True, "entries": self.loaded}
        except Exception as e:
            self.last_error = "%s: %s" % (type(e).__name__, e)
            with self._lock:
                self._data.clear(); self._sizes.clear()
            return {"loaded": False, "error": self.last_error}

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self.hits + self.misses
            return {"entries": len(self._data), "bytes": sum(self._sizes.values()),
                    "max_bytes": self.max_bytes, "max_entries": self.max_entries,
                    "hits": self.hits, "misses": self.misses, "stores": self.stores,
                    "evictions": self.evictions, "loaded": self.loaded,
                    "hit_rate": round(self.hits / total, 4) if total else 0.0,
                    "persist_path": str(self.persist_path) if self.persist_path else "",
                    "last_error": self.last_error, "updated_at": time.time()}
