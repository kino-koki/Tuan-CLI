# -*- coding: utf-8 -*-
"""事件总线：输入 / 视觉 / 动作 / 审查四类流的统一骨干。

不是简单 pub/sub：每条事件带 epoch、单调时间戳、因果 parent 与幂等键，
支持回溯重放（用于 post-mortem 与错误恢复），并带背压上限防止无界堆积。
"""
from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from dataclasses import dataclass, field, asdict
from typing import Callable, Iterable, Optional

TOPICS = ("input", "visual", "action", "review", "control", "audit")

@dataclass(frozen=True)
class Event:
    seq: int
    topic: str
    kind: str
    t: float                       # 单调时钟秒
    epoch: int
    payload: dict = field(default_factory=dict)
    parent: Optional[int] = None   # 因果来源 seq
    key: str = ""                  # 幂等键

    def as_dict(self) -> dict:
        return asdict(self)

class EventBus:
    def __init__(self, capacity: int = 4096, clock: Callable[[], float] = time.monotonic) -> None:
        self.capacity = capacity
        self.clock = clock
        self._seq = itertools.count(1)
        self._lock = threading.RLock()
        self._subs: dict[str, list[Callable[[Event], None]]] = {t: [] for t in TOPICS}
        self._any: list[Callable[[Event], None]] = []
        self._log: deque[Event] = deque(maxlen=capacity)
        self._by_key: dict[str, Event] = {}
        self.epoch = 0

    def subscribe(self, topic: str, fn: Callable[[Event], None]) -> Callable[[], None]:
        if topic not in self._subs:
            raise ValueError(f"unknown topic {topic}")
        with self._lock:
            self._subs[topic].append(fn)
        def unsub():
            with self._lock:
                if fn in self._subs[topic]:
                    self._subs[topic].remove(fn)
        return unsub

    def subscribe_any(self, fn: Callable[[Event], None]) -> None:
        with self._lock:
            self._any.append(fn)

    def set_epoch(self, epoch: int) -> None:
        with self._lock:
            self.epoch = epoch

    def emit(self, topic: str, kind: str, payload: dict | None = None,
             parent: Optional[int] = None, key: str = "", epoch: Optional[int] = None) -> Event:
        if topic not in self._subs:
            raise ValueError(f"unknown topic {topic}")
        with self._lock:
            ev = Event(next(self._seq), topic, kind, self.clock(),
                       self.epoch if epoch is None else epoch,
                       dict(payload or {}), parent, key)
            if key:
                self._by_key[key] = ev
            self._log.append(ev)
            listeners = list(self._subs[topic]) + list(self._any)
        for fn in listeners:
            try:
                fn(ev)
            except Exception:
                # 订阅者异常不得打断主链路（fail-open 禁止出现在这层）
                self.emit("audit", "subscriber_error",
                          {"topic": topic, "kind": kind, "fn": getattr(fn, "__name__", "?")},
                          parent=ev.seq)
        return ev

    def seen(self, key: str) -> bool:
        with self._lock:
            return key in self._by_key

    def since(self, t: float, topic: Optional[str] = None) -> list[Event]:
        with self._lock:
            return [e for e in self._log if e.t >= t and (topic is None or e.topic == topic)]

    def by_topic(self, topic: str) -> list[Event]:
        with self._lock:
            return [e for e in self._log if e.topic == topic]

    def replay(self, events: Iterable[Event]) -> None:
        """重放历史事件（不重新分配 seq），用于恢复会话状态。"""
        with self._lock:
            for e in events:
                self._log.append(e)
                if e.key:
                    self._by_key[e.key] = e

    def causal_chain(self, seq: int) -> list[Event]:
        """沿 parent 回溯一条因果链：从视觉变化到那次点击。"""
        with self._lock:
            idx = {e.seq: e for e in self._log}
        out = []
        cur = idx.get(seq)
        while cur is not None:
            out.append(cur)
            cur = idx.get(cur.parent) if cur.parent else None
        return list(reversed(out))

    def snapshot(self) -> dict:
        with self._lock:
            return {"epoch": self.epoch, "count": len(self._log),
                    "topics": {t: sum(1 for e in self._log if e.topic == t) for t in TOPICS}}
