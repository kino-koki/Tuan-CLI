# -*- coding: utf-8 -*-
"""四套队列 + 统一语义：幂等、取消、超时、背压、epoch 失效。

报告里点名「真正困难的不只是每秒更多帧，而是把视觉变化、用户插话和
正在执行的动作放到同一时间线上」。这层就是那个状态机的承载物。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

class DropPolicy(str, Enum):
    BLOCK = "block"        # 背压时等待
    DROP_OLDEST = "drop_oldest"
    REJECT = "reject"

@dataclass
class Entry:
    id: int
    kind: str
    payload: Any
    key: str = ""
    epoch: int = 0
    created: float = field(default_factory=time.monotonic)
    deadline: float = 0.0
    state: str = "pending"   # pending | claimed | done | cancelled | expired | superseded
    result: Any = None
    error: str = ""

    @property
    def expired(self) -> bool:
        return self.deadline > 0 and time.monotonic() > self.deadline

class BoundedQueue:
    """线程安全有界队列，自带幂等键与 epoch 失效。"""
    def __init__(self, name: str, bus: Any, capacity: int = 256,
                 policy: DropPolicy = DropPolicy.DROP_OLDEST,
                 default_timeout: float = 0.0) -> None:
        self.name, self.bus = name, bus
        self.capacity, self.policy = capacity, policy
        self.default_timeout = default_timeout
        self._q: list[Entry] = []
        self._keys: dict[str, Entry] = {}
        self._id = 0
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self.stats = {"pushed": 0, "dedup": 0, "dropped": 0, "expired": 0,
                      "cancelled": 0, "superseded": 0, "done": 0}

    def push(self, kind: str, payload: Any, *, key: str = "", epoch: int = 0,
             timeout: float | None = None) -> Entry | None:
        ttl = self.default_timeout if timeout is None else timeout
        with self._cond:
            if key and key in self._keys and self._keys[key].state in ("pending", "claimed"):
                self.stats["dedup"] += 1
                self.bus.emit("review", "dedup", {"queue": self.name, "key": key})
                return None
            while len(self._q) >= self.capacity:
                if self.policy == DropPolicy.REJECT:
                    self.stats["dropped"] += 1
                    return None
                if self.policy == DropPolicy.DROP_OLDEST:
                    old = self._q.pop(0)
                    old.state = "dropped"
                    self.stats["dropped"] += 1
                    self.bus.emit("review", "backpressure_drop",
                                  {"queue": self.name, "id": old.id})
                    continue
                self._cond.wait(timeout=0.05)
            self._id += 1
            e = Entry(self._id, kind, payload, key, epoch,
                      deadline=(time.monotonic() + ttl) if ttl > 0 else 0.0)
            self._q.append(e)
            if key:
                self._keys[key] = e
            self.stats["pushed"] += 1
            self.bus.emit("review", "enqueue",
                          {"queue": self.name, "id": e.id, "kind": kind, "epoch": epoch},
                          key=f"q:{self.name}:{e.id}")
            self._cond.notify_all()
            return e

    def pop(self, epoch: Optional[int] = None, block: bool = False,
            wait: float = 0.05) -> Entry | None:
        with self._cond:
            if block:
                self._cond.wait_for(lambda: any(
                    x.state == "pending" and (epoch is None or x.epoch == epoch)
                    for x in self._q), timeout=wait)
            self._sweep(epoch)
            for e in self._q:
                if e.state == "pending" and (epoch is None or e.epoch == epoch):
                    e.state = "claimed"
                    return e
            return None

    def _sweep(self, epoch: Optional[int]) -> None:
        for e in self._q:
            if e.state not in ("pending", "claimed"):
                continue
            if e.expired:
                e.state = "expired"; e.error = "timeout"
                self.stats["expired"] += 1
                self.bus.emit("review", "expired", {"queue": self.name, "id": e.id})
            elif epoch is not None and e.epoch != epoch:
                e.state = "superseded"; e.error = "epoch_mismatch"
                self.stats["superseded"] += 1
                self.bus.emit("control", "stale_invalidated",
                              {"queue": self.name, "id": e.id, "old_epoch": e.epoch,
                               "new_epoch": epoch})

    def finish(self, e: Entry, result: Any = None, ok: bool = True) -> None:
        with self._cond:
            e.state = "done" if ok else "failed"
            e.result = result
            self.stats["done"] += 1
            self.bus.emit("action", "queue_finish",
                          {"queue": self.name, "id": e.id, "ok": ok}, parent=e.id)
            self._cond.notify_all()

    def cancel(self, *, key: str = "", epoch: Optional[int] = None,
               reason: str = "") -> int:
        with self._cond:
            n = 0
            for e in self._q:
                if e.state not in ("pending", "claimed"):
                    continue
                if (key and e.key == key) or (epoch is not None and e.epoch != epoch):
                    e.state = "cancelled"; e.error = reason or "cancelled"
                    n += 1
                    self.stats["cancelled"] += 1
                    self.bus.emit("control", "cancel",
                                  {"queue": self.name, "id": e.id, "reason": e.error})
            self._cond.notify_all()
            return n

    def pending(self, epoch: Optional[int] = None) -> list[Entry]:
        with self._lock:
            return [e for e in self._q if e.state == "pending"
                    and (epoch is None or e.epoch == epoch)]

    def __len__(self) -> int:
        with self._lock:
            return sum(1 for e in self._q if e.state == "pending")

class QueueSet:
    """四套队列的总装：输入事件 / 视觉状态 / 动作 / 安全审查。"""
    def __init__(self, bus: Any, capacity: int = 256,
                 action_timeout: float = 2.0, review_timeout: float = 0.5) -> None:
        self.bus = bus
        self.input = BoundedQueue("input", bus, capacity, DropPolicy.DROP_OLDEST)
        self.visual = BoundedQueue("visual", bus, capacity, DropPolicy.DROP_OLDEST)
        self.action = BoundedQueue("action", bus, capacity, DropPolicy.REJECT, action_timeout)
        self.review = BoundedQueue("review", bus, capacity, DropPolicy.REJECT, review_timeout)
        self.all = (self.input, self.visual, self.action, self.review)

    def on_epoch_change(self, new_epoch: int, reason: str = "") -> int:
        """用户插话/急停：一次作废全部在途工作，不留下半路动作。"""
        self.bus.set_epoch(new_epoch)
        n = 0
        for q in self.all:
            n += q.cancel(epoch=new_epoch, reason=reason or "epoch_change")
        self.bus.emit("control", "epoch_change", {"epoch": new_epoch, "cancelled": n})
        return n

    def snapshot(self) -> dict:
        return {q.name: {"len": len(q), **q.stats} for q in self.all}
