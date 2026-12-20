"""短期工作记忆 (session-scoped working memory) —— 长期记忆之前的那一层。

既有 :class:`~tuan_cli.memory.store.MemoryStore` 是**长期**记忆: MEMORY.md /
USER.md / FTS 索引 / Auto Memory (SQLite) 都跨会话持久化, 写入即常驻。
``search_by_time(hours=24)`` 只是「查询视角」, 不是记忆层 —— 自动抽取的
每一条都直接进长期库, 没有「先短期、有价值再提升」的中间态。

本模块补这层, 纪律与全仓一致:

1. **不落盘**: 纯进程内 (会话生命周期), 重启即空; 与长期库物理隔离,
   短期条目绝不会偷偷写进 MEMORY.md / FTS / USER.md。
2. **有界 + TTL**: 定容 ring (默认 50), 超容淘汰最旧; 每次访问先清过期
   (默认 30min), 不让临时上下文无限膨胀。
3. **可提升**: ``promote(id, store)`` 显式把一条短期记忆交给长期库的
   ``add_auto_memory``; 去重拦截/写入失败如实返回, 不谎报成功。
4. **可召回**: ``recall(query)`` 做轻量关键词打分, 供
   ``MemoryStore.recall_context(..., working=self)`` 优先注入。
5. **失败闭合**: 异常只记日志, 绝不反噬 Agent 主循环; 纯 stdlib, 不联网。

用法::

    wm = WorkingMemory()
    eid = wm.add("本轮先别改 utils 的签名", kind="feedback")
    wm.recall("utils 签名")            # 短期命中
    wm.promote(eid, store)             # 显式提升为长期 (成功即从短期移除)
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

DEFAULT_CAPACITY = 50
DEFAULT_TTL = 1800.0
MAX_TEXT = 500


@dataclass
class WorkingEntry:
    id: int
    text: str
    kind: str
    ts: float
    source: str = "turn"

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "text": self.text, "kind": self.kind,
                "ts": self.ts, "source": self.source}


class WorkingMemory:
    """有界、带 TTL 的会话级短期记忆; 线程安全 (agent 后台线程可共享)。"""

    def __init__(self, capacity: int = DEFAULT_CAPACITY,
                 ttl: float = DEFAULT_TTL, clock: Any = None) -> None:
        self.capacity = max(1, int(capacity))
        self.ttl = float(ttl)
        self._clock = clock or time.time
        self._entries: List[WorkingEntry] = []
        self._next_id = 1
        self._expired = 0
        self._evicted = 0
        self._promoted = 0
        self._lock = threading.RLock()

    # -- 写入 / 淘汰 --

    def _now(self) -> float:
        try:
            return float(self._clock())
        except Exception as exc:  # noqa: BLE001 - 注入 clock 异常时退回真实时间
            log.debug("WorkingMemory clock 异常, 用 time.time(): %s", exc)
            return time.time()

    def _expire(self, now: float) -> None:
        before = len(self._entries)
        self._entries = [e for e in self._entries if now - e.ts <= self.ttl]
        self._expired += before - len(self._entries)

    def add(self, text: str, kind: str = "reference",
            source: str = "turn") -> Optional[int]:
        """写入一条短期记忆, 返回 id; 空文本/脱敏后为空则返回 None。"""
        from ..core.security_utils import redact_sensitive
        try:
            clean = redact_sensitive(str(text or "")).strip()[:MAX_TEXT]
        except Exception as exc:  # noqa: BLE001 - 脱敏失败不反噬, 但也不收原文
            log.debug("WorkingMemory 脱敏失败, 跳过该条: %s", exc)
            return None
        if not clean:
            return None
        with self._lock:
            now = self._now()
            self._expire(now)
            eid = self._next_id
            self._next_id += 1
            self._entries.append(WorkingEntry(eid, clean, kind, now, source))
            while len(self._entries) > self.capacity:
                self._entries.pop(0)
                self._evicted += 1
            return eid

    # -- 查询 --

    def recall(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """轻量关键词打分召回 (短期层内部, 不碰长期库)。"""
        with self._lock:
            self._expire(self._now())
            q = str(query or "").lower()
            terms = [x for x in _tokens(q) if x]
            scored: List[tuple[float, WorkingEntry]] = []
            for e in self._entries:
                body = e.text.lower()
                score = sum(1.0 for t in terms if t in body)
                # 同分时新的优先 (短期记忆越近越相关)
                scored.append((score, e))
            hits = [(s, e) for s, e in scored if s > 0]
            if not hits:
                # 无关键词命中时给最近若干条, 保持「短期上下文」可见
                hits = [(0.0, e) for e in self._entries[-limit:]]
            hits.sort(key=lambda x: (x[0], x[1].ts), reverse=True)
            return [{"id": e.id, "text": e.text, "kind": e.kind,
                     "score": s, "source": e.source, "age_sec": round(self._now() - e.ts, 1),
                     "layer": "short"} for s, e in hits[:limit]]

    def list_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._expire(self._now())
            now = self._now()
            return [{"id": e.id, "text": e.text, "kind": e.kind,
                     "age_sec": round(now - e.ts, 1), "source": e.source,
                     "layer": "short"} for e in self._entries]

    # -- 提升到长期 --

    def promote(self, entry_id: int, store: Any) -> Dict[str, Any]:
        """显式把一条短期记忆交给长期 MemoryStore, 成功即从短期移除。

        返回 {ok, reason, long_id, entry_id}; 去重拦截/写入失败保留在短期,
        不谎报成功 (与 add_auto_memory 的 None 语义一致)。
        """
        with self._lock:
            self._expire(self._now())
            hit = next((e for e in self._entries if e.id == int(entry_id)), None)
            if hit is None:
                return {"ok": False, "reason": "短期条目不存在或已过期",
                        "entry_id": entry_id, "long_id": None}
            try:
                long_id = store.add_auto_memory(hit.text, kind=hit.kind,
                                                source="promoted_short")
            except Exception as exc:  # noqa: BLE001 - 长期库异常不反噬
                log.debug("WorkingMemory.promote 写入长期失败: %s", exc)
                return {"ok": False, "reason": "长期库写入异常 (保留在短期)",
                        "entry_id": entry_id, "long_id": None}
            if long_id is None:
                return {"ok": False, "reason": "长期库去重拦截 (保留在短期)",
                        "entry_id": entry_id, "long_id": None}
            self._entries = [e for e in self._entries if e.id != hit.id]
            self._promoted += 1
            return {"ok": True, "reason": "已提升为长期记忆",
                    "entry_id": entry_id, "long_id": long_id,
                    "kind": hit.kind, "text_digest": _digest(hit.text)}

    def clear(self) -> int:
        with self._lock:
            n = len(self._entries)
            self._entries = []
            return n

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            self._expire(self._now())
            return {"layer": "short", "entries": len(self._entries),
                    "capacity": self.capacity, "ttl_sec": self.ttl,
                    "expired": self._expired, "evicted": self._evicted,
                    "promoted": self._promoted,
                    "persistent": False, "network": False}


def _tokens(text: str) -> List[str]:
    """极简分词: 空白切分 + CJK 二元切分 (不引第三方依赖)。"""
    out: List[str] = []
    for chunk in text.split():
        if len(chunk) <= 4:
            out.append(chunk)
        else:
            out.extend(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return out


def _digest(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8", "replace")).hexdigest()[:16]


__all__ = ["WorkingMemory", "WorkingEntry"]
