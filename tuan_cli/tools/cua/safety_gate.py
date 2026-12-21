# -*- coding: utf-8 -*-
"""安全闸门 v2：策略引擎 + 事务账本 + 动作预算 + 审计。

逐条命令流式检查（不等整段回复结束）；敏感动作二次确认 + 执行前暂停数秒；
密码框永不读取、危险 shell 文本拒绝、提示注入标记、可撤销动作优先。
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .protocol import Command
from .policy import PolicyEngine, Assessment, Risk, safe_alternative
from .ledger import UndoLedger

@dataclass
class Decision:
    allowed: bool
    reason: str = ""
    needs_confirm: bool = False
    pause_seconds: float = 0.0
    risk: str = "none"
    alternative: str = ""
    injection: bool = False

@dataclass
class AuditRecord:
    ts: float
    epoch: int
    command: str
    decision: str
    reason: str
    mode: str
    risk: str = "none"
    injection: bool = False

class SafetyGate:
    def __init__(self,
                 confirm: Optional[Callable[[Command, str], bool]] = None,
                 pause_seconds: float = 3.0,
                 max_actions: int = 300,
                 rate_per_second: float = 8.0,
                 ledger_size: int = 200,
                 policy: Optional[PolicyEngine] = None,
                 ledger: Optional[UndoLedger] = None,
                 bus: Any = None) -> None:
        self.confirm = confirm
        self.pause_seconds = pause_seconds
        self.max_actions = max_actions
        self.rate_per_second = rate_per_second
        self.audit: list[AuditRecord] = []
        self.ledger_size = ledger_size
        self.policy = policy or PolicyEngine(confirm_pause=pause_seconds)
        self.ledger = ledger
        self.bus = bus
        self._count = 0
        self._times: list[float] = []
        self.stats = {"allowed": 0, "denied": 0, "confirmed": 0,
                      "injections": 0, "undone": 0}

    def check(self, cmd: Command | None, epoch: int = 0, mode: str = "drive") -> Decision:
        a: Assessment = self.policy.assess(cmd)
        if a.injection:
            self.stats["injections"] += 1
        if cmd is None:
            return self._deny(cmd, epoch, mode, a, "不可解析命令，保守拒绝")
        if a.risk == Risk.CRITICAL:
            return self._deny(cmd, epoch, mode, a, "；".join(a.reasons))
        if self._count >= self.max_actions:
            return self._deny(cmd, epoch, mode, a, "动作预算耗尽")
        now = time.monotonic()
        self._times = [t for t in self._times if now - t < 1.0]
        if len(self._times) >= self.rate_per_second:
            return self._deny(cmd, epoch, mode, a, "动作速率限制")
        if a.requires_confirm:
            # 确认判定属于闸门职责：策略写在代码里，用户裁决在这里落地。
            # 返回 False 时按 deny 处理，调用方（runtime）只负责状态机与可打断暂停。
            if self.confirm is not None:
                try:
                    approved = bool(self.confirm(cmd, "；".join(a.reasons) or "敏感动作"))
                except Exception:
                    approved = False
                if not approved:
                    return self._deny(cmd, epoch, mode, a, "用户未确认敏感动作")
            d = Decision(True, "；".join(a.reasons) or "需确认", True,
                         a.pause_seconds or self.pause_seconds, a.risk.value,
                         safe_alternative(cmd), a.injection)
            self.stats["confirmed"] += 1
            self._log(cmd, epoch, mode, d, a)
            return d
        d = Decision(True, "ok", False, 0.0, a.risk.value, "", a.injection)
        self.stats["allowed"] += 1
        self._log(cmd, epoch, mode, d, a)
        return d

    def record_mutation(self, cmd: Command, epoch: int, target: str = "") -> Any:
        """结构化写入执行前留 before 快照，供 /undo 使用。"""
        if self.ledger is None:
            return None
        return self.ledger.record(cmd, epoch, target)

    def undo_last(self, epoch: Optional[int] = None) -> dict:
        if self.ledger is None:
            return {"ok": False, "reason": "未接入事务账本"}
        r = self.ledger.undo_last(epoch=epoch)
        if r["ok"]:
            self.stats["undone"] += 1
        self._emit("undo", r)
        return r

    def undo_turn(self, epoch: int) -> dict:
        if self.ledger is None:
            return {"ok": False, "reason": "未接入事务账本"}
        return self.ledger.undo_turn(epoch)

    def note_executed(self) -> None:
        self._count += 1
        self._times.append(time.monotonic())

    def _deny(self, cmd: Optional[Command], epoch: int, mode: str,
              a: Assessment, reason: str) -> Decision:
        d = Decision(False, reason, False, 0.0, a.risk.value,
                     safe_alternative(cmd), a.injection)
        self.stats["denied"] += 1
        self._log(cmd, epoch, mode, d, a)
        return d

    def _log(self, cmd: Optional[Command], epoch: int, mode: str,
             d: Decision, a: Assessment) -> None:
        self.audit.append(AuditRecord(time.monotonic(), epoch,
                                      cmd.to_line() if cmd else "<unparsed>",
                                      "allow" if d.allowed else "deny",
                                      d.reason, mode, d.risk, d.injection))
        if len(self.audit) > self.ledger_size:
            self.audit = self.audit[-self.ledger_size:]
        self._emit("gate_decision", {"cmd": d.reason, "allowed": d.allowed,
                                     "risk": d.risk, "injection": d.injection,
                                     "alternative": d.alternative})

    def _emit(self, kind: str, payload: dict) -> None:
        if self.bus:
            self.bus.emit("audit", kind, payload)

    def export(self) -> list[dict]:
        return [r.__dict__ for r in self.audit]
