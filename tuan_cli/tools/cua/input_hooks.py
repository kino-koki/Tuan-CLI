# -*- coding: utf-8 -*-
"""真实用户输入钩子：6px 鼠标打断、双击 Esc、键盘接管。

多后端自动探测（pynput / Xlib / Quartz / 轮询模拟），
不可用时降级为「显式调用」模式，不假装监听成功。
"""
from __future__ import annotations

import platform
import threading
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .interrupt import InterruptController
from . import diag

@dataclass
class HookStatus:
    backend: str = "none"
    active: bool = False
    reason: str = ""
    events: int = 0

class InputHooks:
    def __init__(self, controller: InterruptController,
                 bus: Any = None, poll_ms: float = 16.0) -> None:
        self.controller = controller
        self.bus = bus
        self.poll_ms = poll_ms
        self.status = HookStatus()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    # --- 后端探测 ---
    def _detect(self) -> tuple[str, Any]:
        try:
            import pynput  # noqa: F401
            return "pynput", self._run_pynput
        except Exception as ex:
            diag.record("input_hooks.pynput_probe", ex)
        sysname = platform.system()
        if sysname == "Darwin":
            try:
                import Quartz  # noqa: F401
                return "quartz", self._run_quartz
            except Exception as ex:
                diag.record("input_hooks.quartz_probe", ex)
        if sysname == "Linux":
            try:
                import Xlib  # noqa: F401
                return "xlib", self._run_xlib
            except Exception as ex:
                diag.record("input_hooks.xlib_probe", ex)
        return "none", None

    def start(self) -> HookStatus:
        backend, runner = self._detect()
        self.status.backend = backend
        if runner is None:
            self.status.reason = "无可用原生输入监听库；使用显式 on_pointer/on_key 调用"
            return self.status
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, args=(runner,), daemon=True)
        self._thread.start()
        self.status.active = True
        self.status.reason = "原生监听已启动"
        return self.status

    def _loop(self, runner: Callable) -> None:
        try:
            runner()
        except Exception as e:
            self.status.active = False
            self.status.reason = f"监听异常退出: {e}"

    def _run_pynput(self) -> None:
        from pynput import mouse, keyboard
        def on_move(x, y):
            self.on_pointer(int(x), int(y))
        def on_key(k):
            key = getattr(k, "char", "") or str(k).replace("Key.", "")
            self.on_key(key)
        lm = mouse.Listener(on_move=on_move)
        lk = keyboard.Listener(on_press=on_key)
        lm.start(); lk.start()
        while not self._stop.wait(0.2):
            pass
        lm.stop(); lk.stop()

    def _run_quartz(self) -> None:
        # macOS：CGEventTap 轮询位置；真实实现需 run loop 权限
        import Quartz
        while not self._stop.wait(self.poll_ms/1000):
            p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
            self.on_pointer(int(p.x), int(p.y))

    def _run_xlib(self) -> None:
        from Xlib import display
        d = display.Display()
        while not self._stop.wait(self.poll_ms/1000):
            p = d.screen().root.query_pointer()
            self.on_pointer(p.root_x, p.root_y)

    # --- 显式喂入（测试 / 降级 / 沙盒）---
    def on_pointer(self, x: int, y: int) -> bool:
        self.status.events += 1
        hit = self.controller.pointer_moved(x, y)
        if hit:
            self._emit("pointer_interrupt", {"x": x, "y": y,
                                             "epoch": self.controller.epoch()})
        return hit

    def on_key(self, key: str = "") -> None:
        self.status.events += 1
        before = self.controller.state.reason
        self.controller.key_pressed(key)
        reason = self.controller.state.reason
        if reason != before:
            self._emit("keyboard_interrupt", {"key": key, "reason": reason,
                                              "epoch": self.controller.epoch()})

    def _emit(self, kind: str, payload: dict) -> None:
        if self.bus:
            self.bus.emit("control", kind, payload)

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self.status.active = False
