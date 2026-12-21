# -*- coding: utf-8 -*-
"""抢占语义：用户中途插话改需求时的状态机。

Skydive 式交互最难的不是「停」，而是停完怎么继续：
旧动作是否撤销、新指令是否覆盖旧计划、屏幕状态是否稳定、敏感确认是否继承。
"""
from __future__ import annotations

import time
from enum import Enum
from typing import Any, Optional

class State(str, Enum):
    IDLE = "idle"
    STABLE = "stable"           # 画面稳定，可规划
    PLANNING = "planning"
    EXECUTING = "executing"
    PREEMPTING = "preempting"   # 用户插话，正在收尾
    REPLANNING = "replanning"
    CONFIRM = "confirm"         # 敏感动作等待确认
    STOPPED = "stopped"

class PreemptionManager:
    def __init__(self, bus: Any, queues: Any, controller: Any,
                 stability_window: float = 0.12, max_preempt_ms: float = 250.0) -> None:
        self.bus, self.queues, self.controller = bus, queues, controller
        self.stability_window = stability_window
        self.max_preempt_ms = max_preempt_ms
        self.state = State.IDLE
        self.epoch = controller.epoch()
        self.plan_id = 0
        self.active_utterance = ""
        self.pending_override: Optional[dict] = None
        self._last_visual_t = 0.0
        self._preempt_t0 = 0.0
        self._sensitive_pending = False
        self.transitions: list[dict] = []
        bus.subscribe("visual", self._on_visual)

    def _to(self, s: State, reason: str = "") -> None:
        old = self.state
        self.state = s
        self.transitions.append({"from": old.value, "to": s.value,
                                 "t": time.monotonic(), "reason": reason, "epoch": self.epoch})
        self.bus.emit("control", "state", {"state": s.value, "reason": reason})

    def _on_visual(self, ev: Any) -> None:
        if ev.kind in ("frame", "frame_changed"):
            self._last_visual_t = ev.t

    def note_utterance(self, text: str, *, is_override: bool = False) -> None:
        self.active_utterance = text
        self.bus.emit("input", "override" if is_override else "utterance", {"text": text})
        if is_override and self.state in (State.PLANNING, State.EXECUTING, State.CONFIRM):
            self.preempt(text)

    def begin_plan(self) -> int:
        self.plan_id += 1
        self.epoch = self.controller.epoch()
        self._to(State.PLANNING, f"plan#{self.plan_id}")
        return self.plan_id

    def begin_execute(self) -> None:
        self._to(State.EXECUTING, "first_action")

    def begin_confirm(self) -> None:
        self._sensitive_pending = True
        self._to(State.CONFIRM, "sensitive_action")

    def end_confirm(self, approved: bool) -> None:
        self._sensitive_pending = False
        self._to(State.EXECUTING if approved else State.STABLE,
                 "confirmed" if approved else "confirm_rejected")

    def preempt(self, text: str) -> dict:
        """收尾在途工作，切换到重新规划。返回决策摘要供审计。"""
        self._preempt_t0 = time.monotonic()
        self._to(State.PREEMPTING, "user_override")
        new_epoch = self.controller.bump_epoch("user_override")
        self.bus.emit("control", "preempt_bump", {"epoch": new_epoch, "text": text})
        cancelled = self.queues.on_epoch_change(new_epoch, reason="user_override")
        # 敏感确认不继承：新指令必须重新确认，避免「插一句话把删除放过去」
        inherited_confirm = False
        self.pending_override = {"text": text, "epoch": new_epoch,
                                 "cancelled": cancelled, "plan_id": self.plan_id}
        self.epoch = new_epoch
        self._to(State.REPLANNING, "override_accepted")
        decision = {
            "old_plan": self.plan_id,
            "cancelled_inflight": cancelled,
            "new_epoch": new_epoch,
            "screen_stable": self.screen_stable(),
            "sensitive_confirm_inherited": inherited_confirm,
            "preempt_ms": (time.monotonic() - self._preempt_t0) * 1000,
            "text": text,
        }
        self.bus.emit("audit", "preemption", decision)
        return decision

    def screen_stable(self) -> bool:
        """动作/插话期间画面是否还在变化：不稳定则需要重新观察再规划。"""
        if self._last_visual_t <= 0:
            return True
        return (time.monotonic() - self._last_visual_t) >= self.stability_window

    def valid(self, epoch: int) -> bool:
        return (not self.controller.state.stopped) and epoch == self.epoch

    def done(self) -> None:
        self._to(State.STABLE, "plan_complete")

    def stop(self) -> None:
        self.controller.stop("hard_stop")
        self.queues.on_epoch_change(self.controller.epoch(), "hard_stop")
        self._to(State.STOPPED, "hard_stop")

    def resume(self) -> None:
        self.controller.resume()
        self.epoch = self.controller.epoch()
        self._to(State.IDLE, "resume")

    def snapshot(self) -> dict:
        return {"state": self.state.value, "epoch": self.epoch,
                "plan_id": self.plan_id, "screen_stable": self.screen_stable(),
                "transitions": len(self.transitions),
                "pending_override": self.pending_override}
