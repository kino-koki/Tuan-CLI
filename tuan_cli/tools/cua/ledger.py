# -*- coding: utf-8 -*-
"""事务化回滚账本：结构化写入的 snapshot + reverse_transform + checkpoint。

诚实口径与 Tuan-CLI 一致：
  - 任意 shell 副作用不做字节快照，不能 /undo；
  - 只保留最近 200 条，旧记录淘汰后不可回滚；
  - best-effort，不是奇迹药。
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .protocol import Command
from . import diag

@dataclass
class Mutation:
    id: int
    epoch: int
    cmd: str
    target: str = ""          # 文件/控件标识
    before: Any = None        # 快照
    after: Any = None
    t: float = field(default_factory=time.monotonic)
    undone: bool = False
    checkpoint: bool = False

    @property
    def digest(self) -> str:
        return hashlib.blake2b(repr((self.cmd, self.target, self.before)).encode(),
                               digest_size=8).hexdigest()

class UndoLedger:
    def __init__(self, capacity: int = 200,
                 read_fn: Optional[Callable[[str], Any]] = None,
                 write_fn: Optional[Callable[[str, Any], Any]] = None,
                 reverse_transform: Optional[Callable[[Mutation], Any]] = None) -> None:
        self.capacity = capacity
        self.read_fn = read_fn
        self.write_fn = write_fn
        self.reverse_transform = reverse_transform
        self.records: list[Mutation] = []
        self._id = 0
        self.stats = {"recorded": 0, "undone": 0, "evicted": 0, "failed": 0,
                      "checkpoints": 0}

    def checkpoint(self, epoch: int, label: str = "") -> Mutation:
        self._id += 1
        m = Mutation(self._id, epoch, "checkpoint", target=label or f"cp:{epoch}",
                     checkpoint=True)
        self._append(m)
        self.stats["checkpoints"] += 1
        return m

    def record(self, cmd: Command, epoch: int, target: str = "") -> Mutation:
        """执行前记录 before 快照；执行后由 commit() 填 after。"""
        self._id += 1
        before = None
        if target and self.read_fn:
            try:
                before = self.read_fn(target)
            except Exception:
                before = None
        m = Mutation(self._id, epoch, cmd.to_line(), target, before)
        self._append(m)
        self.stats["recorded"] += 1
        return m

    def commit(self, m: Mutation, after: Any = None) -> None:
        m.after = after
        if m.target and self.write_fn is None and self.read_fn:
            try:
                m.after = self.read_fn(m.target)
            except Exception as ex:
                diag.record("ledger.commit_read", ex, m.target)

    def _append(self, m: Mutation) -> None:
        self.records.append(m)
        while len(self.records) > self.capacity:
            self.records.pop(0)
            self.stats["evicted"] += 1

    def undo_last(self, *, epoch: Optional[int] = None) -> dict:
        for m in reversed(self.records):
            if m.undone or m.checkpoint:
                continue
            if epoch is not None and m.epoch != epoch:
                continue
            return self.undo(m)
        return {"ok": False, "reason": "无可回滚的结构化写入"}

    def undo(self, m: Mutation) -> dict:
        if m.undone:
            return {"ok": False, "reason": "已回滚"}
        try:
            if self.reverse_transform:
                self.reverse_transform(m)
            elif m.target and self.write_fn and m.before is not None:
                self.write_fn(m.target, m.before)
            elif m.before is None:
                return {"ok": False, "reason": "无 before 快照（shell 副作用不可回滚）"}
            m.undone = True
            self.stats["undone"] += 1
            return {"ok": True, "id": m.id, "cmd": m.cmd, "target": m.target}
        except Exception as e:
            self.stats["failed"] += 1
            return {"ok": False, "reason": f"回滚失败: {e}"}

    def undo_turn(self, epoch: int) -> dict:
        n = 0
        for m in reversed(list(self.records)):
            if m.epoch == epoch and not m.undone and not m.checkpoint:
                if self.undo(m)["ok"]:
                    n += 1
        return {"ok": n > 0, "undone": n}

    def export(self) -> list[dict]:
        return [{"id": m.id, "epoch": m.epoch, "cmd": m.cmd, "target": m.target,
                 "undone": m.undone, "checkpoint": m.checkpoint,
                 "has_snapshot": m.before is not None,
                 "digest": m.digest} for m in self.records]
