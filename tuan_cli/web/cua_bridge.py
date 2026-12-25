# -*- coding: utf-8 -*-
"""Web 工作台 ↔ 后台 CUA 桥接层。

目标：把 ``tuan_cli/tools/cua`` 的 Computer Use 能力接进 Web 工作台，
并且**默认以「后台静默」方式运行，不打扰用户同时使用电脑**。

不打扰的四条硬约束
------------------
1. 默认 ``mode="background"``：点击走无障碍/结构化控件树，不注入全局鼠标键盘。
   ``drive`` / ``guide`` 属前台模式，必须显式 ``allow_foreground=True`` 才能切。
2. 用户活动监视：独立 daemon 线程采样指针位置，人一动鼠标就触发
   ``InterruptController.pointer_moved``（作废旧 epoch、暂停在途动作）；
   用户静止 ``quiet_seconds`` 后才自动恢复，恢复同样推进 epoch。
3. 任务在独立 daemon 线程跑，不阻塞 Web 聊天线程；同一时刻只允许一个任务。
4. 感知优先走**结构化文本观测**（编号列表），不把整屏图像喂给模型；
   画面缩略图只给 Web 前端看，``image_to_model`` 恒为 False（text_only 路径）。

诚实边界：cua 工具集缺失 / X11 不可用时 ``available=False`` 并给原因，
所有 API 返回降级信息，**不假装成功**。
"""
from __future__ import annotations

import base64
import ctypes
import io
import logging
import os
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

QUIET_SECONDS = 2.0        # 用户静止多久后自动恢复后台
POLL_SECONDS = 0.35        # 指针采样间隔
MAX_OBS_ITEMS = 60         # 前端编号观测最多展示条数
THUMB_WIDTH = 720          # 画面缩略宽度

SAFE_MODES = ("background", "dry-run")
FOREGROUND_MODES = ("drive", "guide")


def _mask_b64(png: bytes, width: int = THUMB_WIDTH) -> str:
    """把 PNG 缩到指定宽度并转 data URL；无 Pillow 时原样返回（仍可显示）。"""
    try:
        from PIL import Image  # type: ignore
        im = Image.open(io.BytesIO(png)).convert("RGB")
        if im.width > width:
            h = max(1, round(im.height * width / im.width))
            im = im.resize((width, h))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=68)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return "data:image/png;base64," + base64.b64encode(png).decode()


# ---------------------------------------------------------------------------
# v47: X11 指针/焦点原语 (ctypes, 无第三方依赖)
#
# 背景: v45 的 window_click 用 ``xdotool mousemove --window`` + ``click --window``
# 宣称「不移动全局指针」, 但真机实测指针被从 (800,500) 移到 (15,15) ——
# ``mousemove --window`` 是真实的指针移动, 与「不打扰」硬约束冲突, 且
# ``click --window`` 的 XSendEvent 合成事件不带局部坐标。v47 改为:
#   * window_click: 自己构造 XButtonEvent 用 XSendEvent 发**带局部坐标**的合成
#     按钮事件, 指针/焦点完全不动; 如实标注多数 toolkit 会忽略合成事件。
#   * restorative: 真 XTest 注入(能产生真副作用) + 动作后立即还原指针/焦点,
#     让用户现场回到动作前状态, 并给出还原是否成功的证据。
# ---------------------------------------------------------------------------
class _XButtonEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("x_root", ctypes.c_int), ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint), ("button", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]

_XLIB: Any = None
_XTST: Any = None
_XERR_CB: Any = None

def _xlibs() -> tuple[Any, Any]:
    """惰性加载 libX11 / libXtst 并装 no-op X error handler。

    XSetInputFocus 还原到已销毁窗口会产生 BadWindow, 默认 handler 会直接
    abort 整个进程 —— Web 工作台不能因为一次还原就崩, 故必须接管。
    """
    global _XLIB, _XTST, _XERR_CB
    if _XLIB is not None:
        return _XLIB, _XTST
    import ctypes
    X = ctypes.CDLL("libX11.so.6")
    XT = ctypes.CDLL("libXtst.so.6")
    X.XOpenDisplay.restype = ctypes.c_void_p
    X.XOpenDisplay.argtypes = [ctypes.c_char_p]
    X.XDefaultRootWindow.restype = ctypes.c_ulong
    X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    X.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_uint)]
    X.XGetInputFocus.argtypes = [ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
    X.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
        ctypes.c_int, ctypes.c_ulong]
    X.XWarpPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
        ctypes.c_int, ctypes.c_int]
    X.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
        ctypes.c_void_p]
    X.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int,
        ctypes.c_long, ctypes.c_void_p]
    X.XFlush.argtypes = [ctypes.c_void_p]
    X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    X.XCloseDisplay.argtypes = [ctypes.c_void_p]
    CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    @CB
    def _ignore(dpy, err):  # noqa: ANN001 - ctypes 回调签名固定
        return 0
    X.XSetErrorHandler.argtypes = [ctypes.c_void_p]
    X.XSetErrorHandler(ctypes.cast(_ignore, ctypes.c_void_p))
    _XERR_CB = _ignore  # 防 GC: handler 被回收会让回调地址失效
    XT.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
    XT.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint,
        ctypes.c_int, ctypes.c_ulong]
    _XLIB, _XTST = X, XT
    return X, XT

def _x11_open():
    import ctypes
    X, XT = _xlibs()
    dpy = X.XOpenDisplay(None)
    if not dpy:
        raise RuntimeError("XOpenDisplay 失败")
    return X, XT, dpy, X.XDefaultRootWindow(dpy)

def _pointer_state(X, dpy, root):
    import ctypes
    r, c, x, y, wx, wy, mask = (ctypes.c_ulong(), ctypes.c_ulong(),
        ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(),
        ctypes.c_uint())
    X.XQueryPointer(dpy, root, ctypes.byref(r), ctypes.byref(c),
        ctypes.byref(x), ctypes.byref(y), ctypes.byref(wx), ctypes.byref(wy),
        ctypes.byref(mask))
    f, rev = ctypes.c_ulong(), ctypes.c_int()
    X.XGetInputFocus(dpy, ctypes.byref(f), ctypes.byref(rev))
    return {"x": x.value, "y": y.value, "focus": f.value}

def _window_alive(X, dpy, wid: int) -> bool:
    import ctypes
    buf = ctypes.create_string_buffer(256)
    X.XSync(dpy, 0)
    ok = X.XGetWindowAttributes(dpy, ctypes.c_ulong(wid), buf)
    X.XSync(dpy, 0)
    return bool(ok)

def _xsend_button(wid: int, lx: int, ly: int, *, button: int = 1,
                  repeat: int = 1) -> str:
    """XSendEvent 发带局部坐标的 ButtonPress/ButtonRelease, 指针/焦点不动。"""
    import ctypes
    X, _, dpy, root = _x11_open()
    try:
        for _ in range(max(1, min(repeat, 2))):
            for typ in (4, 5):  # ButtonPress, ButtonRelease
                ev = _XButtonEvent()
                ev.type = typ
                ev.send_event = 1
                ev.display = dpy
                ev.window = ctypes.c_ulong(wid).value
                ev.root = root
                ev.subwindow = 0
                ev.time = 0
                ev.x, ev.y = int(lx), int(ly)
                ev.x_root, ev.y_root = 0, 0
                ev.state, ev.button, ev.same_screen = 0, int(button), 1
                # XEvent union 192 字节; 传足尺寸 buffer 避免 XSendEvent 越界读
                buf = ctypes.create_string_buffer(192)
                ctypes.memmove(buf, ctypes.byref(ev), ctypes.sizeof(ev))
                X.XSendEvent(dpy, ctypes.c_ulong(wid).value, 0,
                             ctypes.c_long(4 | 8), buf)  # ButtonPress/ReleaseMask
        X.XFlush(dpy)
        return (f"XSendEvent ButtonPress/Release x11:{wid}@({lx},{ly}) "
                "button=" + str(button) + " (指针/焦点未动; 合成事件 "
                "send_event=True, 多数应用会忽略, 不保证副作用)")
    finally:
        X.XCloseDisplay(dpy)

def _restore_inject(x: int, y: int, *, button: int = 1,
                    repeat: int = 1) -> dict:
    """真实 XTest 注入 + 立即还原指针/焦点; 返回可审计证据。"""
    import ctypes
    X, XT, dpy, root = _x11_open()
    before = _pointer_state(X, dpy, root)
    try:
        XT.XTestFakeMotionEvent(dpy, -1, int(x), int(y), 0)
        for _ in range(max(1, min(repeat, 2))):
            XT.XTestFakeButtonEvent(dpy, ctypes.c_uint(button).value, 1, 0)
            XT.XTestFakeButtonEvent(dpy, ctypes.c_uint(button).value, 0, 0)
        X.XFlush(dpy)
        time.sleep(0.35)  # 让目标应用处理真事件后再还原现场
        X.XWarpPointer(dpy, 0, root, 0, 0, 0, 0,
                       int(before["x"]), int(before["y"]))
        focus_ok = False
        if before["focus"] and _window_alive(X, dpy, before["focus"]):
            X.XSetInputFocus(dpy, ctypes.c_ulong(before["focus"]).value, 1, 0)
            focus_ok = True
        X.XFlush(dpy)
        after = _pointer_state(X, dpy, root)
        return {"injected": True, "at": [int(x), int(y)],
                "pointer_before": [before["x"], before["y"]],
                "pointer_after": [after["x"], after["y"]],
                "pointer_restored": (after["x"], after["y"])
                                    == (before["x"], before["y"]),
                "focus_restored": focus_ok,
                "focus_target_gone": not focus_ok}
    finally:
        X.XCloseDisplay(dpy)


class _ExecLike:
    """窗口级后台动作的结果载体 (与 ExecResult 同字段, 不引入 cua 模块依赖)。"""
    def __init__(self, ok: bool, detail: str, mode: str) -> None:
        self.ok, self.detail, self.mode = ok, detail, mode


def _cmd_str(c: Any) -> str:
    """Command 对象 / 字符串统一成可 JSON 序列化的行文本。"""
    if isinstance(c, str):
        return c
    fn = getattr(c, "to_line", None)
    if callable(fn):
        try:
            return str(fn())
        except Exception:  # noqa: BLE001
            pass
    return str(c)


class BackgroundCuaService:
    """Web 工作台持有的单例后台 CUA 服务（惰性构建，线程安全）。"""

    def __init__(self, workspace: str = "", *, quiet_seconds: float = QUIET_SECONDS,
                 auto_resume: bool = True, wait_timeout: float = 8.0) -> None:
        self.workspace = workspace
        self.quiet_seconds = float(quiet_seconds)
        self.wait_timeout = float(wait_timeout)
        self.auto_resume = bool(auto_resume)
        self._lock = threading.RLock()
        self._agent: Any = None
        self._controller: Any = None
        self._mods: Dict[str, Any] = {}
        self.available = False
        self.unavailable_reason = ""
        self._busy = False
        self._job: Dict[str, Any] = {}
        self._last_user_active = 0.0
        self._auto_paused = False
        self._watcher: Optional[threading.Thread] = None
        self._stop_watcher = threading.Event()
        self._events: List[dict] = []
        # v44: 任务队列 / 编号快照 / 能力标注 / 审计落盘
        self._queue: List[tuple[str, str]] = []
        self._worker: Optional[threading.Thread] = None
        self._last_tree: List[dict] = []
        self._last_view_sig: str = ""
        self._monitor: Optional[bool] = None      # 三态: None未探测 / True可用 / False降级
        self._audit_path = os.path.join(workspace or ".", ".tuan", "cua_events.jsonl")
        # v44: 后台点击策略。strict=无元素级后端时拒绝(绝不静默降级为全局坐标
        # 点击抢鼠标); window_scoped=显式开启后用 XSendEvent 窗口级按键, 不移动全局指针。
        # v45 默认 window_click; v47 修掉 mousemove --window 实为移动全局指针
        # 的虚假宣称, 改自构 XSendEvent; 新增 restorative(真注入+还原现场)。
        self.background_click_policy = "window_click"
        self._job_seq = 0
        self._pending_action: Dict[str, Any] = {}   # 编号直达 → _ax_click 的动作上下文   # 单调递增, 杜绝同毫秒 job_id 碰撞

    # ------------------------------------------------------------ 生命周期
    def _ensure(self) -> bool:
        if self.available or self.unavailable_reason:
            return self.available
        with self._lock:
            try:
                from ..tools.cua import backends as _backends
                from ..tools.cua import interrupt as _interrupt
                from ..tools.cua import platform_backends as _pb
                from ..tools.cua import text_observation as _to
                self._mods = {"backends": _backends, "interrupt": _interrupt,
                              "platform": _pb, "text_observation": _to}
                # 默认 background：Executor 只对 click 类走 ax_click，不碰全局输入
                self._agent, _caps = _backends.build_agent(mode="background")
                self._controller = getattr(self._agent, "controller", None)
                # 关键: 给 Executor 挂真 ax_click, 否则 background 模式会
                # 静默降级成全局坐标点击 (抢鼠标), 与「不打扰」硬约束冲突。
                self._agent.executor.ax_click = self._ax_click
                # v48: 常规任务(非编号直达)经过 agent.handle -> Executor 时,
                # scroll/type/press/hotkey 等也会走这个窗口级钩子, 不再落到
                # PlatformExecutor 的全局 XTest 注入 (后台不打扰的真接线)。
                self._agent.executor.background_action = self._background_action
                self.available = True
                self._monitor = bool(shutil.which("xdotool") and os.environ.get("DISPLAY"))
            except Exception as exc:  # noqa: BLE001
                self.unavailable_reason = f"{type(exc).__name__}: {exc}"
                log.debug("BackgroundCuaService._ensure(): CUA 不可用: %s", exc)
                return False
        self._start_watcher()
        return True

    def _start_watcher(self) -> None:
        if self._watcher and self._watcher.is_alive():
            return
        self._stop_watcher.clear()
        self._watcher = threading.Thread(target=self._watch_user,
                                         name="tuan-cua-userwatch", daemon=True)
        self._watcher.start()

    def close(self) -> None:
        self._stop_watcher.set()

    # ------------------------------------------------------------ 用户活动
    def _pointer(self) -> Optional[tuple[int, int]]:
        if os.environ.get("DISPLAY") and shutil.which("xdotool"):
            try:
                r = subprocess.run(["xdotool", "getmouselocation", "--shell"],
                                   capture_output=True, text=True, timeout=1.5)
                kv = dict(line.split("=", 1) for line in r.stdout.splitlines()
                          if "=" in line)
                return int(kv.get("X", 0)), int(kv.get("Y", 0))
            except Exception:  # noqa: BLE001
                return None
        return None

    def _watch_user(self) -> None:
        """人动鼠标 → 立刻暂停后台 CUA；静止足够久 → 自动恢复。"""
        last: Optional[tuple[int, int]] = None
        while not self._stop_watcher.wait(POLL_SECONDS):
            try:
                cur = self._pointer()
                if cur is None:
                    continue
                if last is not None and cur != last:
                    self._last_user_active = time.monotonic()
                    if self._controller is not None:
                        self._controller.pointer_moved(*cur)
                    self._auto_paused = True
                    self._record("user_active", {"pointer": cur})
                last = cur
                if (self.auto_resume and self._auto_paused
                        and time.monotonic() - self._last_user_active > self.quiet_seconds
                        and self._controller is not None):
                    self._controller.resume()
                    self._auto_paused = False
                    self._record("auto_resume", {})
            except Exception as exc:  # noqa: BLE001 - 守护线程绝不因异常退出
                log.debug("cua watcher: %s", exc)

    def _record(self, kind: str, data: dict) -> None:
        with self._lock:
            self._events.append({"t": round(time.monotonic(), 3), "kind": kind, **data})
            if len(self._events) > 200:
                self._events = self._events[-200:]
        # 轻量落盘: 追加单行 jsonl, 失败不影响主流程 (不假装持久化成功)
        try:
            import json as _j
            os.makedirs(os.path.dirname(self._audit_path), exist_ok=True)
            with open(self._audit_path, "a", encoding="utf-8") as f:
                f.write(_j.dumps({"t": time.time(), "kind": kind, **data},
                                 ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ 查询
    def status(self) -> dict:
        self._ensure()
        with self._lock:
            st = self._controller.state if self._controller is not None else None
            return {
                "ok": True,
                "available": self.available,
                "unavailable_reason": self.unavailable_reason,
                "mode": getattr(getattr(self._agent, "executor", None), "mode", ""),
                "busy": self._busy,
                "user_active": bool(time.monotonic() - self._last_user_active
                                    < self.quiet_seconds),
                "auto_paused": self._auto_paused,
                "paused": bool(getattr(st, "paused", False)),
                "stopped": bool(getattr(st, "stopped", False)),
                "epoch": int(getattr(st, "epoch", 0)),
                "quiet_seconds": self.quiet_seconds,
                "wait_timeout": self.wait_timeout,
                "user_activity_monitor": bool(self._monitor),
                "monitor_degraded": self.available and self._monitor is False,
                "queue_len": len(self._queue),
                "numbered_view_signature": self._last_view_sig,
                "text_observation_numbering": bool(self._last_tree),
                "background_click_policy": self.background_click_policy,
                "image_to_model": False,
                "job": dict(self._job),
                "events": list(self._events[-12:]),
            }

    @staticmethod
    def _filter_decorations(tree: List[dict]) -> tuple[List[dict], int]:
        """排除窗口管理器装饰窗口, 只留 client 窗口及其子孙。

        v46 给 X11 原生树加了 ``parent``; 带 xfwm4 时一棵 25 节点树里 19 个
        是 WM frame 的装饰边框/角窗口, 它们既不是控件也没有语义名, 却会被
        编号进面板、被 ``_button_center`` 类似的几何规则误选。这里用 parent
        链把候选收窄到「具名 client 窗口 + 其子孙」; 无具名窗口的环境
        (纯 Xvfb 无 WM) 原样保留, 不造成功能退化。
        """
        by_id = {str(n.get("id")): n for n in tree if n.get("id") is not None}
        clients = {str(n.get("id")) for n in tree
                   if n.get("id") is not None
                   and str(n.get("name") or "").strip()
                   and not str(n.get("name") or "").startswith("x11:")
                   and str(n.get("name") or "").lower() != "xfwm4"}
        if not clients or not any(n.get("parent") for n in tree):
            return list(tree), 0

        def desc(n: dict) -> bool:
            seen: set[str] = set()
            pid = str(n.get("parent") or "")
            while pid and pid not in seen:
                if pid in clients:
                    return True
                seen.add(pid)
                p = by_id.get(pid)
                pid = str(p.get("parent") or "") if p else ""
            return False

        keep = [n for n in tree
                if str(n.get("id")) in clients or desc(n)]
        # 只在确有明显装饰层时启用, 避免误删正常窗口
        if len(keep) < len(tree) * 0.8:
            return keep, len(tree) - len(keep)
        return list(tree), 0

    def observe(self) -> dict:
        """结构化编号观测 + 画面缩略（缩略图只给前端，不进模型）。"""
        base = self.status()
        if not self.available:
            return {**base, "ok": False, "items": [], "frame": "",
                    "error": self.unavailable_reason}
        pb = self._mods["platform"]
        items: List[dict] = []
        try:
            tree, source = pb.structured_tree()
            # v44: 与编号直达路由共用同一份结构化快照 (signature 可机器比对),
            # 避免「面板看到 [2] 与点击时解析的 [2] 不是同一控件」。
            # v47: 同时排除 WM 装饰窗口, 面板编号与 _ax_click 的窗口命中
            # 都基于这份过滤后的同一快照。
            tree, excluded = self._filter_decorations(list(tree))
            base["decorations_excluded"] = excluded
            self._last_tree = list(tree)
            try:
                from ..tools.cua.perception import Observation
                from ..tools.cua.text_observation import TextualObservation
                self._last_view_sig = TextualObservation.from_observation(
                    Observation(None, ax_tree=self._last_tree)).signature()
            except Exception as ex:  # noqa: BLE001
                self._last_view_sig = ""
                base["view_signature_error"] = repr(ex)
            for i, node in enumerate(self._last_tree[:MAX_OBS_ITEMS], 1):
                center = node.get("center")
                box = node.get("box") or {}
                x, y = node.get("x"), node.get("y")
                if (x is None or y is None) and isinstance(center, (tuple, list)) and len(center) == 2:
                    x, y = center
                if (x is None or y is None) and box:
                    x = box.get("x", 0) + box.get("w", 0) // 2
                    y = box.get("y", 0) + box.get("h", 0) // 2
                items.append({
                    "n": i,
                    "label": str(node.get("name") or node.get("label") or node.get("role") or "element"),
                    "role": str(node.get("kind") or node.get("role") or ""),
                    "x": x, "y": y,
                })
            base["tree_source"] = source
            base["view_signature"] = self._last_view_sig
        except Exception as exc:  # noqa: BLE001
            base["tree_error"] = repr(exc)
        frame = ""
        try:
            cap = pb.make_capture_backend()
            if cap is not None:
                raw = cap.capture()
                # 平台后端返回 Frame(data=PNG字节), 也可能直接给 bytes
                png = raw.data if hasattr(raw, "data") else raw
                if isinstance(png, (bytes, bytearray)) and png:
                    frame = _mask_b64(bytes(png))
        except Exception as exc:  # noqa: BLE001
            base["frame_error"] = repr(exc)
        base["items"] = items
        base["frame"] = frame
        self._record("observe", {"items": len(items), "has_frame": bool(frame)})
        return base

    # ------------------------------------------------------------ 动作
    def _wait_quiet(self, timeout: Optional[float] = None) -> bool:
        """等用户手离开再动手；超时返回 False（不强行打扰）。"""
        deadline = time.monotonic() + (self.wait_timeout if timeout is None else float(timeout))
        while time.monotonic() < deadline:
            if time.monotonic() - self._last_user_active >= self.quiet_seconds:
                return True
            time.sleep(POLL_SECONDS)
        return False

    # ------------------------------------------------------------ 常规任务后台动作
    def _background_action(self, cmd: Any) -> str:
        """Executor.background_action: 常规任务在 background 模式的窗口级动作。

        v48 真接线: 此前 ``_run`` 对非编号任务直接 ``agent.handle(task)``,
        Executor 只把 click 类交给 ax_click, 其余副作用命令全部落到全局
        键鼠后端 —— 用户在 Web 面板输入「向下滚动」就会抢走鼠标。这里把
        scroll/type/press/hotkey 统一改成 ``xdotool --window`` 的 XSendEvent
        (指针/焦点不动), 需要绝对坐标或全局输入的动作明确拒绝。
        """
        name = str(getattr(cmd, "name", "") or "")
        args = dict(getattr(cmd, "args", {}) or {})
        wid = ""
        for node in self._last_tree:
            ident = str(node.get("id") or "")
            if ident.isdigit() and str(node.get("name") or "").strip() \
                    and not str(node.get("name") or "").startswith("x11:"):
                wid = ident
                break
        if not wid:
            # 没有具名 client 窗口时仍可用 x11: 顶层窗口, 但绝不猜全局坐标
            for node in self._last_tree:
                mm = __import__("re").search(
                    r"x11:(\d+)", str(node.get("name") or ""))
                if mm:
                    wid = mm.group(1)
                    break
        if not wid:
            raise RuntimeError("background: 无目标 X11 窗口, 拒绝全局注入")
        if not shutil.which("xdotool"):
            raise RuntimeError("background: xdotool 不可用")
        if name == "scroll":
            d = int(args.get("delta") or -3)
            btn = "5" if d < 0 else "4"
            a = ["click", "--window", wid, "--repeat",
                 str(min(abs(d), 10)), "--delay", "60", btn]
        elif name == "type":
            a = ["type", "--window", wid, "--clearmodifiers",
                 "--delay", "12", str(args.get("text") or "")]
        elif name == "press":
            a = ["key", "--window", wid, str(args.get("key") or "Return")]
        elif name == "hotkey":
            a = ["key", "--window", wid, str(args.get("combo") or "Return")]
        elif name in ("click", "dblclick", "rightclick"):
            # ax_click 缺失时的兜底, 仍只发窗口级合成事件
            a = ["click", "--window", wid, "--repeat",
                 "2" if name == "dblclick" else "1", "--delay", "120",
                 "3" if name == "rightclick" else "1"]
        else:
            raise RuntimeError(
                f"background: {name} 需要绝对坐标/全局输入, 已拒绝 (fail-closed)")
        try:
            r = subprocess.run(["xdotool"] + a, capture_output=True,
                               timeout=5.0)
        except Exception as ex:  # noqa: BLE001
            raise RuntimeError("background: xdotool 调用失败 " + repr(ex))
        if r.returncode != 0:
            raise RuntimeError("background: XSendEvent 失败 " +
                               r.stderr.decode("utf-8", "ignore")[:120])
        return (f"window_scoped:{name}:x11:{wid} "
                "(xdotool --window XSendEvent, 指针/焦点未动; "
                "应用是否接受由目标窗口决定)")

    # ------------------------------------------------------------ 后台点击策略
    def _ax_click(self, label: str) -> str:
        """Executor 的后台点击入口。

        四态策略 (v47):
          * ``strict``: 无元素级无障碍后端时抛错, 绝不降级为全局坐标点击;
          * ``window_scoped``: 向目标 X11 窗口发 Return (XSendEvent 按键);
          * ``window_click`` (默认): 自构 XButtonEvent 经 XSendEvent 发**带局部
            坐标**的合成按钮事件, 指针/焦点完全不动 (v45 的 mousemove --window
            实测会移动全局指针, 已移除); 滚轮/文本/热键走 xdotool --window;
          * ``restorative``: 真 XTest 注入产生真副作用, 动作后立即还原指针/
            焦点, 给出还原证据; 仅 click/dblclick/rightclick 走此路径。

        诚实标注: XSendEvent 合成事件 send_event=True, 多数 toolkit 会忽略,
        因此 window_click 只保证「事件已发出」, 不保证应用接受; restorative
        才验证真实副作用 (由调用方的状态检查器/审计复核)。

        动作上下文由 ``_numbered_click`` 在执行器调用前写入 ``_pending_action``
        (单 worker 串行, 无并发覆盖), 用完即清。
        """
        import re as _re
        m = _re.search(r"\(?\s*(-?\d+)\s*,\s*(-?\d+)\s*\)?", str(label))
        x = y = None
        if m:
            x, y = int(m.group(1)), int(m.group(2))
        wid: str = ""
        box: dict[str, Any] = {}
        for node in self._last_tree:
            b = node.get("box") or {}
            if not b: continue
            if (x is not None and y is not None
                    and b.get("x", 0) <= x <= b.get("x", 0) + b.get("w", 0)
                    and b.get("y", 0) <= y <= b.get("y", 0) + b.get("h", 0)):
                wid = str(node.get("id") or "")
                if not wid or not wid.isdigit():
                    mm = _re.search(r"x11:(\d+)", str(node.get("name") or ""))
                    wid = mm.group(1) if mm else ""
                box = b
                break
        policy = self.background_click_policy
        if policy == "strict":
            raise RuntimeError(
                "strict_background: 无元素级无障碍后端, 拒绝静默降级为全局坐标点击 "
                "(可用 /api/cua/policy 切 window_click / window_scoped / restorative)")
        if not wid:
            raise RuntimeError(policy + ": 未找到目标 X11 窗口, 拒绝猜测")
        if not shutil.which("xdotool"):
            raise RuntimeError(policy + ": xdotool 不可用")
        if policy == "window_scoped":
            p = subprocess.run(["xdotool", "key", "--window", wid, "Return"],
                               capture_output=True, timeout=3.0)
            if p.returncode != 0:
                raise RuntimeError("window_scoped: XSendEvent 失败")
            return f"window_scoped:key_to_x11:{wid} (XSendEvent, 未移动全局指针)"
        act = dict(self._pending_action or {})
        self._pending_action = {}
        kind = str(act.get("kind") or "click")
        lx = max(0, (x if x is not None else 0) - int(box.get("x", 0)))
        ly = max(0, (y if y is not None else 0) - int(box.get("y", 0)))
        click_kinds = ("click", "dblclick", "rightclick")
        button = 3 if kind == "rightclick" else 1
        repeat = 2 if kind == "dblclick" else 1

        # v47: 真副作用路径 —— XTest 注入 + 指针/焦点还原
        if policy == "restorative" and kind in click_kinds:
            # v71: 旧写法 int(x)/int(y) 在坐标缺失时抛 TypeError, 而上方
            # lx/ly 早已用 `x if x is not None else 0` 兜底 —— 同一函数的
            # 恢复性注入路径却漏了。用同一口径补齐, 不猜坐标。
            gx = x if x is not None else 0
            gy = y if y is not None else 0
            ev = _restore_inject(int(gx), int(gy), button=button, repeat=repeat)
            return (f"restorative:{kind}:XTest@{ev['at']} "
                    f"pointer_restored={ev['pointer_restored']} "
                    f"focus_restored={ev['focus_restored']} "
                    f"(真实注入后立即还原现场; 副作用由状态检查器复核)")

        # v47: 默认指针安全路径 —— 自构 XSendEvent, 不再 mousemove
        if policy == "window_click" and kind in click_kinds:
            detail = _xsend_button(int(wid), lx, ly, button=button,
                                   repeat=repeat)
            return (f"window_click:{kind}:x11:{wid}@({lx},{ly}) " + detail)

        args: List[str] = []
        if kind == "scroll":
            d = int(act.get("delta") or -3)
            btn = "5" if d < 0 else "4"
            args = ["click", "--window", wid, "--repeat",
                    str(min(abs(d), 10)), "--delay", "60", btn]
        elif kind == "type":
            args = ["type", "--window", wid, "--clearmodifiers",
                    "--delay", "12", str(act.get("text") or "")]
        elif kind == "hotkey":
            args = ["key", "--window", wid, str(act.get("combo") or "Return")]
        elif kind in click_kinds:
            # fallback (不应到达): 仍只用 --window, 绝不 mousemove
            args = ["click", "--window", wid, "--repeat", str(repeat),
                    "--delay", "120", str(button)]
        else:
            raise RuntimeError(policy + ": 未知动作 " + kind)
        try:
            p = subprocess.run(["xdotool"] + args, capture_output=True, timeout=5.0)
        except Exception as ex:  # noqa: BLE001
            raise RuntimeError(policy + ": xdotool 调用失败 " + repr(ex))
        if p.returncode != 0:
            raise RuntimeError(policy + ": XSendEvent 失败 " +
                               p.stderr.decode("utf-8", "ignore")[:120])
        return (f"{policy}:{kind}:x11:{wid}@({lx},{ly}) "
                "(xdotool --window XSendEvent, 指针/焦点未动; "
                "应用是否接受由目标窗口决定)")

    def set_policy(self, policy: str, *, allow_injection: bool = False) -> dict:
        if policy not in ("strict", "window_scoped", "window_click",
                          "restorative"):
            return {"ok": False, "error":
                    "policy 必须是 strict / window_scoped / window_click / restorative"}
        # v51: restorative 会真 XTest 注入 (短暂抢鼠标), 此前只有浏览器端
        # confirm() 挡着 —— 脚本/第三方直接 POST /api/cua/policy 就能绕过,
        # 与「后台不打扰用户」硬约束冲突。服务端强制显式确认, 与
        # set_mode 的 allow_foreground 同构; 拒绝也记审计。
        if policy == "restorative" and not allow_injection:
            self._record("set_policy_refused_injection", {"policy": policy})
            return {"ok": False, "error":
                    "restorative 需显式 allow_injection=true (真 XTest 注入)",
                    "hint": "仅在你确认后台静默且允许短暂真注入时开启"}
        self.background_click_policy = policy
        self._record("set_policy", {"policy": policy,
                                    "allow_injection": bool(allow_injection)})
        return {"ok": True, "policy": policy}

    # ------------------------------------------------------------ 编号直达
    @staticmethod
    def _parse_action(task: str) -> Optional[dict]:
        """从编号任务里解析动作 (缺省 click)。全部动作都必须最终走安全闸门。

        支持: "#N", "#N 双击/右键/滚动/输入/热键", 及英文 dblclick/rightclick/
        scroll/type/hotkey；参数用引号或裸词。
        """
        import re
        m = re.search(r"#\s*(\d+)", task) or re.search(r"第\s*(\d+)\s*项", task)
        if not m:
            return None
        n = int(m.group(1))
        rest = task[m.end():].strip()
        kinds = (("双击", "dblclick"), ("右键", "rightclick"),
                 ("滚动", "scroll"), ("输入", "type"), ("热键", "hotkey"),
                 ("dblclick", "dblclick"), ("rightclick", "rightclick"),
                 ("scroll", "scroll"), ("type", "type"), ("hotkey", "hotkey"),
                 ("点击", "click"), ("click", "click"))
        kind = "click"
        for token, k in kinds:
            if rest.startswith(token):
                kind = k
                rest = rest[len(token):].strip()
                break
        out: Dict[str, Any] = {"n": n, "kind": kind}
        val = rest.strip().strip('"').strip()
        if kind == "scroll":
            try:
                out["delta"] = max(-10, min(10, int(val or -3)))
            except ValueError:
                out["delta"] = -3
        elif kind == "type":
            out["text"] = val[:160]
        elif kind == "hotkey":
            out["combo"] = (val or "Return")[:60]
        return out

    def _numbered_click(self, task: str, action: Optional[dict] = None) -> Optional[dict]:
        """面板点编号 → 真坐标 → 既有安全闸门 → background 执行器。

        这是「可视操作」从「能看」到「能点」的真接线：不经过模型、
        不送任何图像，且拒绝在观测不足时猜坐标 (与 CUA 文本路线同口径)。
        返回 None 表示这不是编号任务, 交给常规 handle() 处理。
        """
        act = action or self._parse_action(task)
        if act is None:
            return None
        n, kind = int(act.get("n") or 1), str(act.get("kind") or "click")
        tree = self._last_tree
        if not tree:
            try:
                tree, _ = self._mods["platform"].structured_tree()
            except Exception as ex:  # noqa: BLE001
                return {"ok": False, "reason": "observation_failed:" + repr(ex)}
        try:
            from ..tools.cua.perception import Observation
            from ..tools.cua.text_observation import TextualObservation, TextLocator
            from ..tools.cua.protocol import Command
            view = TextualObservation.from_observation(Observation(None, ax_tree=tree))
            cmd0 = TextLocator(view).click_command(f"#{n}")
        except Exception as ex:  # noqa: BLE001
            return {"ok": False, "reason": "locator_failed:" + repr(ex)}
        if cmd0 is None:
            return {"ok": False, "reason": "insufficient_observation:ref_unresolvable",
                    "detail": f"#{n} 无法在当前编号视图中解析, 拒绝猜坐标",
                    "nodes": len(self._last_tree)}
        x, y = cmd0.args.get("x"), cmd0.args.get("y")
        args: Dict[str, Any] = {"x": x, "y": y}
        if kind == "scroll":
            args = {"delta": act.get("delta", -3)}
        elif kind == "type":
            args = {"text": act.get("text", "")}
        elif kind == "hotkey":
            args = {"combo": act.get("combo", "Return")}
        cmd = Command(kind, args)
        ep = self._controller.epoch() if self._controller is not None else 0
        dec = self._agent.gate.check(cmd, ep, self._agent.executor.mode)
        if not dec.allowed:
            return {"ok": False, "reason": "gate_denied:" + dec.reason,
                    "alternative": dec.alternative, "risk": dec.risk}
        try:
            # 关键: 只有 click/dblclick/rightclick 会被 Executor 路由到 ax_click;
            # scroll/type/hotkey 若交给它就会落到 PlatformExecutor 注入**全局键鼠**,
            # 违反不打扰约束。background 模式统一由 _ax_click 发窗口级 XSendEvent,
            # 安全闸门/epoch 守卫/executor.history 仍逐一复现, 不绕过审计。
            if self._agent.executor.mode == "background":
                self._pending_action = dict(act)
                detail = self._ax_click(f"({x},{y})")
                self._agent.executor.history.append({
                    "epoch": ep, "cmd": cmd.to_line(), "ok": True,
                    "skipped": False, "mode": "background"})
                r = _ExecLike(True, "[后台无障碍] " + detail, "background")
            else:
                r = self._agent.executor.execute(cmd, ep, self._controller)
        except Exception as ex:  # noqa: BLE001
            self._pending_action = {}
            # 拒绝/失败也是动作: 如实记入执行器历史, 审计时间线不丢负例
            try:
                self._agent.executor.history.append({
                    "epoch": ep, "cmd": cmd.to_line(), "ok": False,
                    "skipped": False, "mode": self._agent.executor.mode,
                    "error": repr(ex)})
            except Exception:  # noqa: BLE001
                pass
            return {"ok": False, "reason": "exec_failed:" + repr(ex)}
        finally:
            self._pending_action = {}
        return {"ok": bool(r.ok), "reason": r.detail, "kind": kind,
                "path": "numbered_route", "commands": [_cmd_str(cmd)],
                "mode": r.mode, "view_signature": self._last_view_sig,
                "image_to_model": False, "risk": dec.risk}

    def timeline(self, limit: int = 80) -> dict:
        """审计时间线: 内存事件 + 落盘 jsonl + 安全闸门审计 + 执行器历史。

        四个来源都如实给出, 不合并成一个"看起来全"的假流; 每项带 source。
        """
        import json as _j
        n = max(1, min(500, int(limit)))
        rows: List[dict] = []
        with self._lock:
            for e in self._events[-n:]:
                rows.append({"source": "memory", **e})
        disk = 0
        try:
            if os.path.isfile(self._audit_path):
                with open(self._audit_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()[-n:]
                for line in lines:
                    try:
                        rows.append({"source": "disk", **_j.loads(line)})
                    except Exception:  # noqa: BLE001
                        continue
                disk = len(lines)
        except Exception as ex:  # noqa: BLE001
            rows.append({"source": "disk", "error": repr(ex)})
        gate_rows: List[dict] = []
        exec_rows: List[dict] = []
        if self.available:
            try:
                gate_rows = [dict(x) for x in self._agent.gate.export()][-n:]
            except Exception:  # noqa: BLE001
                pass
            try:
                exec_rows = [dict(x) for x in self._agent.executor.history][-n:]
            except Exception:  # noqa: BLE001
                pass
        for x in gate_rows:
            rows.append({"source": "gate", **x})
        for x in exec_rows:
            rows.append({"source": "executor", **x})
        return {"ok": True, "limit": n, "counts": {
                    "memory": len(self._events), "disk_lines": disk,
                    "gate": len(gate_rows), "executor": len(exec_rows),
                    "rows": len(rows)},
                "rows": rows, "image_to_model": False,
                "audit_path": self._audit_path}

    def caps(self) -> dict:
        """能力/契约摘要, 供面板显示真实状态, 不谎称具备模型侧能力。"""
        self._ensure()
        out = {"ok": True, "available": self.available,
               "user_activity_monitor": bool(self._monitor),
               "monitor_degraded": self.available and self._monitor is False,
               "numbered_click_route": True, "task_queue": True,
               "background_click_policy": self.background_click_policy,
               "background_click_strict": self.background_click_policy == "strict",
               "pointer_safe_background": self.background_click_policy
                                          in ("window_click", "window_scoped", "strict"),
               "restorative_restores_pointer": True,
               "wm_decoration_filter": True,
               "image_to_model": False,
               "model_side": {"native_video": False, "native_audio": False,
                              "internal_activation_access": False}}
        try:
            from ..tools.cua.api_contract import CONTRACT_VERSION
            out["contract"] = CONTRACT_VERSION
        except Exception:  # noqa: BLE001
            try:
                from ..tools.cua import api_contract as _ac
                out["contract"] = str(getattr(
                    _ac, "CONTRACT_SNAPSHOT_VERSION",
                    getattr(_ac, "CONTRACT_VERSION", "unknown")))
            except Exception:
                out["contract"] = "unknown"
        if self.available:
            try:
                from ..tools.cua import backends as _b
                out["vision_pipeline"] = bool(getattr(self._agent, "video_pipeline", None))
                out["audio_stream"] = bool(getattr(self._agent, "audio_stream", None))
            except Exception:  # noqa: BLE001
                pass
            out["mode"] = self._agent.executor.mode
            out["gate_stats"] = dict(self._agent.gate.stats)
        return out

    # ------------------------------------------------------------ 任务队列
    def act(self, task: str) -> dict:
        """入队一个后台任务, 由单 worker 顺序消费; 立即返回 job_id。"""
        self._ensure()
        with self._lock:
            if not self.available:
                return {"ok": False, "error": self.unavailable_reason}
            if self._controller is not None and self._controller.state.stopped:
                self._controller.resume()
            self._job_seq += 1
            jid = f"cua-{int(time.monotonic() * 1000)}-{self._job_seq}"
            self._queue.append((jid, task))
            depth = len(self._queue)
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._worker_loop,
                                                name="tuan-cua-worker", daemon=True)
                self._worker.start()
        self._record("act_queued", {"id": jid, "task": task[:120], "depth": depth})
        return {"ok": True, "job_id": jid, "background": True, "queued": depth}

    def _worker_loop(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    return
                jid, task = self._queue.pop(0)
                if self._controller is not None and self._controller.state.stopped:
                    self._queue.clear()
                    self._record("queue_cleared_by_stop", {"id": jid})
                    return
                self._busy = True
                self._job = {"id": jid, "task": task, "state": "queued",
                             "started": time.monotonic(), "queue_depth": len(self._queue)}
            self._run(jid, task)

    def _run(self, jid: str, task: str) -> None:
        quiet = self._wait_quiet()
        with self._lock:
            self._job["state"] = "running" if quiet else "deferred_user_active"
        if not quiet:
            with self._lock:
                self._job["state"] = "deferred_user_active"
                self._job["detail"] = "用户正在操作, 已让出控制权 (未执行任何动作)"
                self._busy = False
            self._record("act_deferred", {"id": jid})
            return
        try:
            # 编号直达优先: 面板点编号不经过模型, 直接走结构化定位 + 安全闸门
            direct = self._numbered_click(task)
            if direct is not None:
                with self._lock:
                    self._job.update({"state": "done" if direct.get("ok") else "refused",
                                      "detail": str(direct.get("detail")
                                                    or direct.get("reason") or "")[:400],
                                      "commands": direct.get("commands", []),
                                      "path": direct.get("path", ""),
                                      "route": "numbered",
                                      "view_signature": direct.get("view_signature", "")})
                self._record("act_numbered", {"id": jid, "ok": bool(direct.get("ok")),
                                              "reason": str(direct.get("reason", ""))[:120]})
                return
            hist = getattr(self._agent.executor, "history", None)
            h0 = len(hist) if hist is not None else 0
            rep = self._agent.handle(task)
            detail = getattr(rep, "detail", "") or ""
            # HandleResult.commands 可能是 Command 对象; 统一转字符串,
            # 否则 status() 的 JSON 序列化会 500 (真实线上实测到的缺陷)。
            cmds = [_cmd_str(c) for c in (getattr(rep, "commands", []) or [])]
            # v48: 后台动作被 fail-closed 拒绝时不能报 "done" 骗用户。
            # 取本轮新增的 executor 历史, 把拒绝原因写进 job/审计。
            # history 有界(可能被裁剪): 长度回退时取整段, 不静默丢证据。
            recent = (list(hist)[h0:] if hist is not None
                      and len(hist) >= h0 else list(hist or []))
            refusals = [h for h in recent if not h.get("ok")]
            state = "refused" if refusals else "done"
            if refusals:
                detail = (str(detail) + " | 后台动作失败/拒绝(fail-closed 或钩子异常): "
                          + "; ".join(str(h.get("cmd") or h) for h in refusals))
            with self._lock:
                self._job.update({"state": state, "detail": str(detail)[:400],
                                  "commands": cmds[:40], "route": "handle",
                                  "path": getattr(rep, "path", ""),
                                  "background_refusals": len(refusals)})
            self._record("act_done", {"id": jid, "commands": len(cmds),
                                     "background_refusals": len(refusals)})
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._job.update({"state": "error", "detail": repr(exc)})
            self._record("act_error", {"id": jid, "error": repr(exc)})
        finally:
            with self._lock:
                self._busy = False

    def set_mode(self, mode: str, *, allow_foreground: bool = False) -> dict:
        self._ensure()
        if mode not in SAFE_MODES + FOREGROUND_MODES:
            return {"ok": False, "error": "unknown mode"}
        if mode in FOREGROUND_MODES and not allow_foreground:
            return {"ok": False, "error": "前台模式需显式 allow_foreground=true",
                    "hint": "前台模式会抢鼠标/画浮层, 与「不打扰」目标冲突"}
        if not self.available:
            return {"ok": False, "error": self.unavailable_reason}
        try:
            self._agent.set_mode(mode)
            self._record("set_mode", {"mode": mode})
            return {"ok": True, "mode": mode}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": repr(exc)}

    def stop(self) -> dict:
        with self._lock:
            n = len(self._queue)
            self._queue.clear()
            if self._job.get("state") in ("queued", "running"):
                self._job["state"] = "stopped"
        if self._controller is not None:
            self._controller.stop("web_stop")
        self._record("stop", {"cleared_queued": n})
        return {"ok": True, "stopped": True}

    def resume(self) -> dict:
        if self._controller is None:
            return {"ok": False, "error": "unavailable"}
        self._controller.resume()
        self._auto_paused = False
        self._record("resume", {})
        return {"ok": True, "paused": False}


__all__ = ["BackgroundCuaService", "SAFE_MODES", "FOREGROUND_MODES"]
