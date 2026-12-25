"""深度融入 - Record & Replay (记录回放) 工具 (Python 重写)。

能力参考: F:\\Trae CN\\resources\\app\\extensions\\byted-solo.builtin-mcp
  dist\\core\\record-replay-server.js 与 @byted-solo/computer-use-mcp 的
  record-replay-runtime。Trae 的 record-replay MCP 工具面为：
    recordReplayStart({captureMode, includeAX, includeKeyboardText,
                       maxDurationSeconds, traceId, source})
    recordReplayStop({reason, traceId, source})
    recordReplayStatus({traceId, expectedSessionId})
  结果字段: status/sessionId/metadataPath/eventsPath/snapshotsPath/
            visualCapturesPath/cleanupStatus/endReason/isRecording。

本模块以 Python 原生实现：后台线程按 ~30Hz 采样鼠标位置/按键/按钮，
记录为带时间戳的事件会话 (JSON)，支持停止、回放、列会话。
"""
from __future__ import annotations

import ctypes
import json
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

# Linux/macOS 下 ctypes 没有 windll, 直接取属性会让整个 tools 包导入失败。
# 三方合并: 采用上游更严谨的 getattr 写法 (本地 os.name 判定同样正确)。
_windll = getattr(ctypes, "windll", None)
IS_WINDOWS = bool(_windll and getattr(_windll.kernel32, "GetModuleHandleW", None) is not None)
_user32 = _windll.user32 if IS_WINDOWS else None

# 记录模式 (对齐 record-replay captureMode)
MODE_EVENTS = "events"            # 鼠标/键盘事件
MODE_SNAPSHOTS = "snapshots"      # 事件 + 周期截图元数据
MODE_VISUAL = "visual"            # 事件 + 视觉捕获 (元数据)

DEFAULT_SAMPLE_HZ = 30
DEFAULT_MAX_SECONDS = 1800

_KEY_NAMES = {0x01: "LMB", 0x02: "RMB", 0x04: "MMB"}


@dataclass
class Session:
    """一次记录会话。"""
    session_id: str
    started_at: float
    events: List[Dict[str, Any]] = field(default_factory=list)
    mode: str = MODE_EVENTS
    ended_at: Optional[float] = None
    end_reason: str = ""
    path: str = ""


class RecordReplay:
    """记录/回放引擎 (Windows, 真实实现)。"""

    def __init__(self, session_dir: Optional[str] = None) -> None:
        import tempfile
        self.session_dir = session_dir or os.path.join(tempfile.gettempdir(), "tuan_rr")
        os.makedirs(self.session_dir, exist_ok=True)
        self._thread: Optional[threading.Thread] = None
        self._stop_ev = threading.Event()
        self._lock = threading.Lock()
        self._session: Optional[Session] = None
        self._last_sample: Dict[str, Any] = {}

    # ---------- 记录 ----------

    def start(self, mode: str = MODE_EVENTS, max_duration: int = DEFAULT_MAX_SECONDS,
              include_ax: bool = False, include_keyboard_text: bool = False,
              source: str = "agent_tool") -> Dict[str, Any]:
        with self._lock:
            if self._session is not None and self._thread and self._thread.is_alive():
                return {"ok": False, "status": "already_recording",
                        "session_id": self._session.session_id}
            sid = f"rr_{int(time.time() * 1000)}"
            self._session = Session(session_id=sid, started_at=time.time(), mode=mode)
            self._session.path = os.path.join(self.session_dir, f"{sid}.json")
            self._stop_ev.clear()
            self._last_sample = {}
            self._thread = threading.Thread(
                target=self._record_loop, args=(max_duration,), daemon=True)
            self._thread.start()
            return {"ok": True, "status": "recording", "isRecording": True,
                    "session_id": sid, "mode": mode,
                    "metadataPath": self._session.path,
                    "eventsPath": self._session.path,
                    "includeAX": include_ax,
                    "includeKeyboardText": include_keyboard_text}

    def _record_loop(self, max_duration: int) -> None:
        interval = 1.0 / DEFAULT_SAMPLE_HZ
        while not self._stop_ev.is_set():
            if self._session is None:
                return
            self._sample()
            if time.time() - self._session.started_at > max_duration:
                break
            self._stop_ev.wait(interval)

    def _sample(self) -> None:
        if not IS_WINDOWS or not _user32 or self._session is None:
            return
        pt = ctypes.wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        x, y = int(pt.x), int(pt.y)
        sample: Dict[str, Any] = {
            "t": round(time.time() - self._session.started_at, 3),
            "x": x, "y": y,
        }
        # 鼠标按键
        buttons = []
        for vk, name in _KEY_NAMES.items():
            if _user32.GetAsyncKeyState(vk) & 0x8000:
                buttons.append(name)
        sample["buttons"] = buttons
        # 键盘 (简单: 常见按键)
        keys = []
        for vk in list(range(0x08, 0x10)) + list(range(0x30, 0x3A)) + \
                 [0x20, 0x0D, 0x1B, 0x11, 0x10, 0x12]:
            if _user32.GetAsyncKeyState(vk) & 0x8000:
                keys.append(vk)
        if keys:
            sample["keys"] = keys
        with self._lock:
            self._session.events.append(sample)

    def stop(self, reason: str = "user_request") -> Dict[str, Any]:
        self._stop_ev.set()
        with self._lock:
            s = self._session
            if s is None:
                return {"ok": False, "status": "not_recording"}
            s.ended_at = time.time()
            s.end_reason = reason
            self._save(s)
            count = len(s.events)
            self._session = None
        return {"ok": True, "status": "success", "finalized": True,
                "sessionId": s.session_id, "endReason": reason,
                "eventCount": count, "metadataPath": s.path,
                "eventsPath": s.path}

    def status(self) -> Dict[str, Any]:
        with self._lock:
            s = self._session
            if s is None:
                return {"ok": True, "isRecording": False, "status": "idle"}
            return {"ok": True, "isRecording": True, "status": "recording",
                    "sessionId": s.session_id, "eventCount": len(s.events),
                    "elapsedSeconds": round(time.time() - s.started_at, 2),
                    "mode": s.mode}

    def _save(self, s: Session) -> None:
        try:
            with open(s.path, "w", encoding="utf-8") as f:
                json.dump({
                    "session_id": s.session_id, "mode": s.mode,
                    "started_at": s.started_at, "ended_at": s.ended_at,
                    "end_reason": s.end_reason, "events": s.events,
                }, f, ensure_ascii=False)
        except OSError as e:
            log.warning("record-replay save failed: %s", e)

    # ---------- 回放 ----------

    def replay(self, session_id: str, speed: float = 1.0,
               repeat: int = 1) -> Dict[str, Any]:
        path = os.path.join(self.session_dir, f"{session_id}.json")
        if not os.path.exists(path):
            return {"ok": False, "error": f"会话不存在: {session_id}"}
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        events = data.get("events", [])
        if not IS_WINDOWS or not _user32:
            return {"ok": False, "error": "replay 仅支持 Windows"}
        from .computer_use import move_mouse, click, scroll
        played = 0
        t0 = time.time()
        base = events[0]["t"] if events else 0
        for _ in range(max(1, repeat)):
            prev_btn: set[str] = set()
            for ev in events:
                # 时间对齐
                target = t0 + (ev["t"] - base) / speed
                delay = target - time.time()
                if delay > 0:
                    time.sleep(delay)
                x, y = int(ev.get("x", 0)), int(ev.get("y", 0))
                move_mouse(x, y)
                cur_btn = set(ev.get("buttons", []))
                # 边沿检测: 按下/释放
                for b in cur_btn - prev_btn:
                    click(x, y, button={"LMB": "left", "RMB": "right",
                                        "MMB": "middle"}.get(b, "left"))
                prev_btn = cur_btn
                played += 1
            # 重置时间基准以便循环
            t0 = time.time()
        return {"ok": True, "status": "success", "sessionId": session_id,
                "eventsPlayed": played, "repeat": repeat, "speed": speed}

    def list_sessions(self) -> List[Dict[str, Any]]:
        out = []
        for fn in sorted(os.listdir(self.session_dir)):
            if fn.endswith(".json"):
                try:
                    with open(os.path.join(self.session_dir, fn), "r",
                              encoding="utf-8") as f:
                        d = json.load(f)
                    out.append({"session_id": d.get("session_id"),
                                "events": len(d.get("events", [])),
                                "mode": d.get("mode"),
                                "started_at": d.get("started_at")})
                except (OSError, json.JSONDecodeError):
                    continue
        return out


class RecordReplayPlugin(Plugin):
    """Record & Replay 插件 (Trae record-replay 能力)。"""

    name = "deep_integration.record_replay"
    requires = ["tool_registry"]
    provides = []  # 无对外服务; 修复 __init__ 覆盖基类后 provides 缺失导致拓扑排序失败

    def __init__(self) -> None:
        self._rr: Optional[RecordReplay] = None

    def _get(self) -> RecordReplay:
        if self._rr is None:
            self._rr = RecordReplay()
        return self._rr

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="rr_start", description="开始记录桌面动作 (鼠标/键盘)。",
            parameters={
                "type": "object",
                "properties": {
                    "mode": string_prop("记录模式 events/snapshots/visual (默认 events)"),
                    "max_duration": string_prop("最大时长秒 (默认 1800)"),
                    "include_ax": string_prop("是否包含辅助功能 (true/false)"),
                },
            },
            handler=self._start, group="record_replay", long_running=True,
        ))
        registry.register(Tool(
            name="rr_stop", description="停止记录并保存会话。",
            parameters={
                "type": "object",
                "properties": {"reason": string_prop("停止原因 (默认 user_request)")},
            },
            handler=self._stop, group="record_replay",
        ))
        registry.register(Tool(
            name="rr_status", description="查询记录状态。",
            parameters={"type": "object", "properties": {}},
            handler=self._status, group="record_replay", read_only=True,
        ))
        registry.register(Tool(
            name="rr_replay", description="回放一个已记录会话 (可按倍速/次数)。",
            parameters={
                "type": "object",
                "properties": {
                    "session_id": string_prop("会话 ID (rr_xxx)"),
                    "speed": string_prop("倍速 (默认 1.0)"),
                    "repeat": string_prop("重复次数 (默认 1)"),
                },
                "required": ["session_id"],
            },
            handler=self._replay, group="record_replay",
        ))
        registry.register(Tool(
            name="rr_list", description="列出已记录会话。",
            parameters={"type": "object", "properties": {}},
            handler=self._list, group="record_replay", read_only=True,
        ))

    def _start(self, ctx: ToolContext, mode: str = "events",
               max_duration: str = "1800", include_ax: str = "false", **kw) -> str:
        try:
            r = self._get().start(mode=mode, max_duration=int(max_duration),
                                  include_ax=include_ax.lower() == "true")
            return json.dumps(r, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)

    def _stop(self, ctx: ToolContext, reason: str = "user_request", **kw) -> str:
        try:
            return json.dumps(self._get().stop(reason=reason), ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)

    def _status(self, ctx: ToolContext, **kw) -> str:
        return json.dumps(self._get().status(), ensure_ascii=False)

    def _replay(self, ctx: ToolContext, session_id: str = "",
                speed: str = "1.0", repeat: str = "1", **kw) -> str:
        try:
            return json.dumps(self._get().replay(session_id, speed=float(speed),
                                                 repeat=int(repeat)), ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)

    def _list(self, ctx: ToolContext, **kw) -> str:
        try:
            return json.dumps({"sessions": self._get().list_sessions()},
                              ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)


__all__ = ["RecordReplay", "RecordReplayPlugin", "Session",
           "MODE_EVENTS", "MODE_SNAPSHOTS", "MODE_VISUAL"]
