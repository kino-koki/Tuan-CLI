"""用户接管与在途动作取消。

对齐方案：鼠标移动超过 6px 或敲一下键盘立即叫停，并作废还在半路
上传回来的旧指令，避免「人已抢回鼠标，AI 上一秒的点击突然落下来」。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional
from . import diag

@dataclass
class InterruptState:
    stopped: bool = False
    paused: bool = False
    reason: str = ""
    epoch: int = 0                 # 每次打断 +1，用于作废旧指令
    last_pointer: tuple[int, int] | None = None
    events: list[dict] = field(default_factory=list)

class InterruptController:
    def __init__(self, threshold_px: int = 6, esc_window: float = 1.0,
                 on_stop: Optional[Callable[[str], None]] = None) -> None:
        self.threshold = threshold_px
        self.esc_window = esc_window
        self.on_stop = on_stop
        self.state = InterruptState()
        self._lock = threading.RLock()
        self._esc_times: list[float] = []
        self._cond = threading.Condition(self._lock)

    # --- 用户侧输入 ---
    def pointer_moved(self, x: int, y: int) -> bool:
        with self._lock:
            last = self.state.last_pointer
            self.state.last_pointer = (x, y)
            if last is None:
                return False
            if abs(x - last[0]) + abs(y - last[1]) > self.threshold:
                self._trigger("pointer_moved")
                return True
            return False

    def key_pressed(self, key: str = "") -> None:
        with self._lock:
            if key.lower() in ("esc", "escape"):
                now = time.monotonic()
                self._esc_times = [t for t in self._esc_times if now - t < self.esc_window]
                self._esc_times.append(now)
                if len(self._esc_times) >= 2:
                    self._trigger("double_esc")
                return
            self._trigger("keyboard")

    def stop(self, reason: str = "user_stop") -> None:
        with self._lock:
            self._trigger(reason)

    def _trigger(self, reason: str) -> None:
        # 可被外部直接调用（如抢占管理器），必须自己持 Cond 的锁；
        # RLock 可重入，因此 stop()/key_pressed() 内的持锁调用同样安全。
        with self._cond:
            self.state.stopped = True
            self.state.paused = True
            self.state.reason = reason
            self.state.epoch += 1
            self.state.events.append({"t": time.monotonic(), "reason": reason,
                                      "epoch": self.state.epoch})
            self._cond.notify_all()
        if self.on_stop:
            try:
                self.on_stop(reason)
            except Exception as ex:
                diag.record("interrupt.on_stop", ex)

    def bump_epoch(self, reason: str = "override") -> int:
        """仅推进 epoch 作废旧指令，不进入 stopped 状态。

        用户「插话改需求」不是急停：旧计划作废，新计划应能立刻继续。
        """
        with self._cond:
            self.state.epoch += 1
            self.state.reason = reason
            self.state.events.append({"t": time.monotonic(), "reason": reason,
                                      "epoch": self.state.epoch})
            self._cond.notify_all()
            return self.state.epoch

    def resume(self) -> None:
        with self._lock:
            self.state.stopped = False
            self.state.paused = False
            self.state.epoch += 1       # 新一轮，旧指令仍作废
            self._cond.notify_all()

    def is_valid(self, epoch: int) -> bool:
        """动作执行前检查所属 epoch 是否仍有效（竞态守卫）。"""
        with self._lock:
            return (not self.state.stopped) and epoch == self.state.epoch

    def epoch(self) -> int:
        with self._lock:
            return self.state.epoch

    def wait(self, seconds: float) -> bool:
        """可被急停打断的等待；False 表示被打断。"""
        with self._cond:
            self._cond.wait_for(lambda: self.state.stopped, timeout=seconds)
            return not self.state.stopped
