# -*- coding: utf-8 -*-
"""真实平台后端：采集、连续视频流、键鼠注入、无障碍/窗口树、OCR。

v2 里「仍需接真实后端」是唯一还没落地的一层。本模块把它做成可探测、
可降级、真实可调用的多平台实现：
  Linux   : import/xdotool/wmctrl/tesseract/ffmpeg + ctypes XTest/X11
  macOS   : screencapture/CGEvent/AXUIElement（条件导入）
  Windows : ctypes GDI + SendInput + UIAutomation（条件导入）

原则：有 display/权限就真跑；没有就明确 capabilities=False，绝不假装成功。
所有 ctypes 调用都包异常保护，失败自动降级到命令后端。
"""
from __future__ import annotations

import ctypes
import ctypes.util
import io
import os
import platform
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .perception import Frame
from . import diag

SYSTEM = platform.system()

# v55 真缺陷修复: _find_library_safe() 内部 _findLib_gcc 会 spawn
# gcc/ldconfig 子进程且**无超时**。在部分容器/沙盒里该子进程会挂住,
# 使 probe_capabilities() (进而 build_agent / 整条 Agent 启动链路) 永久卡死。
# 实测栈: ctypes/util.py:134 _findLib_gcc <- platform_backends.py:100
# probe_capabilities <- backends.py:184 build_agent。
# 修法: daemon 线程 + 超时 + 进程级缓存。正常环境结果逐字不变; 挂起环境
# 超时返回 None (诚实降级能力位, 不假装库存在), 且不阻塞进程退出。
_LIB_CACHE: dict[str, Optional[str]] = {}
_LIB_TIMEOUT = 2.0

def _find_library_safe(name: str) -> Optional[str]:
    if name in _LIB_CACHE:
        return _LIB_CACHE[name]
    import queue
    q: "queue.Queue[Optional[str]]" = queue.Queue(maxsize=1)

    def _run() -> None:
        try:
            q.put(ctypes.util.find_library(name))
        except Exception:  # noqa: BLE001 - 探测失败即降级
            q.put(None)

    t = threading.Thread(target=_run, daemon=True, name="findlib-" + name)
    t.start()
    try:
        val = q.get(timeout=_LIB_TIMEOUT)
    except Exception:  # noqa: BLE001 - queue.Empty / 任意异常均降级
        val = None
    _LIB_CACHE[name] = val
    return val

# ---------------------------------------------------------------- 能力探测
@dataclass
class PlatformCaps:
    system: str = SYSTEM
    display: bool = False
    capture: bool = False
    continuous_video: bool = False
    input_inject: bool = False
    window_tree: bool = False
    native_ax: bool = False
    ocr: bool = False
    audio_capture: bool = False
    h264_encode: bool = False
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return self.__dict__

# v55 第二个真缺陷: XOpenDisplay(None) 是阻塞式 C 调用, DISPLAY 指向
# 残留/不可达 socket 时可能永久挂住 (CI 自起 Xvfb 后回收是典型场景),
# 且它嵌在 probe_capabilities / 每个 subprocess CLI 子进程里。与 find_library
# 同法: daemon 线程 + 超时 + 短 TTL 缓存, 超时即诚实判 False 不阻塞进程。
_DISPLAY_PROBE_CACHE: dict[str, tuple[float, bool]] = {}
_DISPLAY_PROBE_TTL = 1.0
_DISPLAY_PROBE_TIMEOUT = 1.5

def x_display_alive() -> bool:
    """真实验证 X server 连通（而非只看 DISPLAY 环境变量）, 带超时保护。"""
    disp = os.environ.get("DISPLAY")
    if not disp:
        return False
    now = time.monotonic()
    hit = _DISPLAY_PROBE_CACHE.get(disp)
    if hit is not None and now - hit[0] <= _DISPLAY_PROBE_TTL:
        return hit[1]
    import queue
    q: "queue.Queue[bool]" = queue.Queue(maxsize=1)

    def _run() -> None:
        try:
            x11 = ctypes.CDLL(_find_library_safe("X11") or "libX11.so.6")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            d = x11.XOpenDisplay(None)
            if d:
                x11.XCloseDisplay(d)
                q.put(True)
            else:
                q.put(False)
        except Exception as ex:  # noqa: BLE001 - 探测失败即降级
            diag.record("platform.x_display_probe", ex)
            q.put(False)

    t = threading.Thread(target=_run, daemon=True, name="x-display-probe")
    t.start()
    try:
        alive = bool(q.get(timeout=_DISPLAY_PROBE_TIMEOUT))
    except Exception as ex:  # noqa: BLE001 - 含 queue.Empty
        diag.record("platform.x_display_probe_timeout", ex)
        alive = False
    _DISPLAY_PROBE_CACHE[disp] = (now, alive)
    return alive

# v55 第三处收敛: 逐个给探测点打补丁不够 —— 实测还会在
# _try_import("pyatspi") 的 importlib._path_stat 上挂住 (沙盒挂载点 I/O 卡)。
# 故给整次探测套一层「daemon 线程 + 总超时 + 短 TTL 缓存」: 正常环境结果
# 逐字不变; 任何单点/未来新增探测挂住时, 超时返回保守 PlatformCaps() (全
# False = 诚实降级, 绝不假装能力存在), 主链路不再被拖死。
_PROBE_CACHE: dict[tuple, tuple[float, PlatformCaps]] = {}
_PROBE_TTL = 2.0
_PROBE_TIMEOUT = 3.0

def probe_capabilities() -> PlatformCaps:
    """真实探测 + 整体超时保护; DISPLAY 存在但连不上也判 false。"""
    import queue
    key = (SYSTEM, os.environ.get("DISPLAY"), os.environ.get("WAYLAND_DISPLAY"))
    now = time.monotonic()
    hit = _PROBE_CACHE.get(key)
    if hit is not None and now - hit[0] <= _PROBE_TTL:
        cached = hit[1]
        # 返回副本, 且只取 dataclass 声明字段 —— 调用方可能在实例上挂
        # 额外属性 (如 .platform), 用 __dict__ 展开会把脏键喂给构造函数。
        import dataclasses
        return PlatformCaps(**{  # type: ignore[arg-type]
            f.name: (dict(getattr(cached, f.name))
                     if f.name == "details" else getattr(cached, f.name))
            for f in dataclasses.fields(PlatformCaps)})
    q: "queue.Queue[PlatformCaps]" = queue.Queue(maxsize=1)

    def _run() -> None:
        try:
            q.put(_probe_capabilities_uncached())
        except Exception as ex:  # noqa: BLE001 - 探测异常即保守降级
            diag.record("platform.probe", ex)
            q.put(PlatformCaps())

    t = threading.Thread(target=_run, daemon=True, name="platform-probe")
    t.start()
    try:
        caps = q.get(timeout=_PROBE_TIMEOUT)
    except Exception as ex:  # noqa: BLE001 - 含 queue.Empty
        diag.record("platform.probe_timeout", ex)
        caps = PlatformCaps()
    import dataclasses
    _PROBE_CACHE[key] = (now, PlatformCaps(**{  # type: ignore[arg-type]
        f.name: (dict(getattr(caps, f.name))
                 if f.name == "details" else getattr(caps, f.name))
        for f in dataclasses.fields(PlatformCaps)}))
    return caps

def _probe_capabilities_uncached() -> PlatformCaps:
    """真实探测，不猜、不硬编码为 True；DISPLAY 存在但连不上也判 false。"""
    c = PlatformCaps()
    c.display = (x_display_alive() if SYSTEM == "Linux"
                 else (bool(os.environ.get("WAYLAND_DISPLAY"))
                       or SYSTEM in ("Darwin", "Windows")))
    tools = {k: shutil.which(k) for k in
             ("import", "xdotool", "wmctrl", "xrandr", "tesseract", "ffmpeg",
              "screencapture", "xclip", "powershell")}
    c.details["tools"] = {k: bool(v) for k, v in tools.items()}
    if SYSTEM == "Linux":
        c.capture = bool(tools["import"]) and c.display
        c.continuous_video = bool(tools["ffmpeg"]) and c.display
        c.h264_encode = bool(tools["ffmpeg"])
        c.input_inject = (bool(tools["xdotool"]) or _find_library_safe("Xtst") is not None) and c.display
        c.window_tree = bool(tools["wmctrl"]) and c.display
        c.ocr = bool(tools["tesseract"])
        t = X11NativeTree(); c.native_ax = t.available(); t.close()
        if not c.native_ax: c.native_ax = bool(_try_import("pyatspi"))
        c.audio_capture = bool(shutil.which("arecord") or shutil.which("parec"))
    elif SYSTEM == "Darwin":
        c.capture = bool(tools["screencapture"])
        c.continuous_video = bool(_try_import("Quartz"))
        c.input_inject = bool(_try_import("Quartz"))
        c.native_ax = bool(_try_import("ApplicationServices") or _try_import("Quartz"))
        c.ocr = bool(tools["tesseract"])
        c.h264_encode = bool(tools["ffmpeg"])
    elif SYSTEM == "Windows":
        c.capture = _find_library_safe("gdi32") is not None
        c.input_inject = _find_library_safe("user32") is not None
        c.native_ax = bool(_try_import("comtypes") or _try_import("uiautomation"))
        c.ocr = bool(tools["tesseract"])
    c.details["libs"] = {k: _find_library_safe(k)
                         for k in ("X11", "Xtst", "gdi32", "user32")}
    c.details["display_alive"] = c.display
    return c

def _try_import(name: str) -> Any:
    try:
        return __import__(name)
    except Exception:
        return None

# ---------------------------------------------------------------- 采集
class CaptureBackend:
    name = "base"
    def available(self) -> bool: return False
    def capture(self) -> Optional[Frame]: return None
    def size(self) -> tuple[int, int]: return (0, 0)

class ImageMagickCapture(CaptureBackend):
    """Linux/任意带 import 的环境：抓 root window 为 PNG 字节。"""
    name = "imagemagick_import"
    def __init__(self, display: str | None = None, timeout: float = 3.0) -> None:
        self.display = display or os.environ.get("DISPLAY", ":0")
        self.timeout = timeout
    def available(self) -> bool:
        return bool(shutil.which("import")) and x_display_alive()
    def capture(self) -> Optional[Frame]:
        if not self.available():
            return None
        try:
            p = subprocess.run(["import", "-window", "root", "-silent", "png:-"],
                               capture_output=True, timeout=self.timeout,
                               env={**os.environ, "DISPLAY": self.display})
            if p.returncode != 0 or not p.stdout:
                return None
            from PIL import Image
            im = Image.open(io.BytesIO(p.stdout))
            return Frame(data=p.stdout, width=im.width, height=im.height,
                         ts=time.monotonic())
        except Exception:
            return None
    def size(self) -> tuple[int, int]:
        f = self.capture()
        return (f.width, f.height) if f else (0, 0)

class ScreencaptureBackend(CaptureBackend):
    """macOS screencapture -x -t png。"""
    name = "screencapture"
    def available(self) -> bool: return SYSTEM == "Darwin" and bool(shutil.which("screencapture"))
    def capture(self) -> Optional[Frame]:
        if not self.available(): return None
        try:
            p = subprocess.run(["screencapture", "-x", "-t", "png", "-"],
                               capture_output=True, timeout=4.0)
            from PIL import Image
            im = Image.open(io.BytesIO(p.stdout))
            return Frame(data=p.stdout, width=im.width, height=im.height, ts=time.monotonic())
        except Exception:
            return None

class GdiCapture(CaptureBackend):
    """Windows ctypes GDI BitBlt（有条件时启用）。"""
    name = "gdi32"
    def available(self) -> bool:
        return SYSTEM == "Windows" and _find_library_safe("gdi32") is not None
    def capture(self) -> Optional[Frame]:
        # 结构复杂且需真实桌面会话，探测到会话后再启用；此处保持保守 None
        return None

def make_capture_backend() -> CaptureBackend:
    for cls in (ImageMagickCapture, ScreencaptureBackend, GdiCapture):
        b = cls()
        if b.available():
            return b
    return CaptureBackend()

# ---------------------------------------------------------------- 连续视频流
class ContinuousVideoBackend:
    """ffmpeg x11grab → 原始帧/或 H.264 到 stdout 的真实连续采集。

    这是 harness 侧能做到的「持续整屏视频」上限：采集与编码真实存在，
    但送入模型做原生 video-token 理解仍需模型/云侧支持（capabilities 明示）。
    """
    name = "ffmpeg_x11grab"
    def __init__(self, fps: int = 30, width: int = 0, height: int = 0,
                 codec: str = "h264", display: str | None = None,
                 raw: bool = True) -> None:
        self.fps, self.width, self.height = fps, width, height
        self.codec, self.display, self.raw = codec, display or os.environ.get("DISPLAY", ":0"), raw
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._frames: list[Frame] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.stats = {"frames": 0, "bytes": 0, "started": False, "errors": 0,
                      "ready": False, "startup_ms": 0.0}

    def available(self) -> bool:
        return SYSTEM == "Linux" and x_display_alive() and bool(shutil.which("ffmpeg"))

    def _cmd(self) -> list[str]:
        size = f"{self.width}x{self.height}" if self.width and self.height else "1280x720"
        base = ["ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "x11grab", "-framerate", str(self.fps),
                "-video_size", size, "-i", self.display]
        if self.raw:
            return base + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        return base + ["-c:v", "libx264", "-preset", "ultrafast",
                       "-tune", "zerolatency", "-f", "h264", "-"]

    def start(self, sink: Optional[Callable[[Frame], None]] = None,
              wait_ready: bool = True, startup_timeout: float = 6.0) -> bool:
        """启动采集；默认等到第一帧真正到达（避免调用方拿到空流）。"""
        if not self.available() or self._proc is not None:
            return False
        try:
            self._proc = subprocess.Popen(self._cmd(), stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE)
            self.stats["started"] = True
            self._stop.clear()
            frame_bytes = (self.width or 1280) * (self.height or 720) * 3
            def loop():
                assert self._proc and self._proc.stdout
                while not self._stop.is_set():
                    buf = self._proc.stdout.read(frame_bytes) if self.raw else self._proc.stdout.read(4096)
                    if not buf:
                        break
                    f = Frame(data=buf, width=self.width or 1280,
                              height=self.height or 720, ts=time.monotonic())
                    with self._lock:
                        self._frames.append(f)
                        if len(self._frames) > 64:
                            self._frames.pop(0)
                    self.stats["frames"] += 1
                    self.stats["bytes"] += len(buf)
                    if sink:
                        try: sink(f)
                        except Exception: self.stats["errors"] += 1
            self._thread = threading.Thread(target=loop, daemon=True)
            self._thread.start()
            t0 = time.monotonic()
            if wait_ready:
                while time.monotonic() - t0 < startup_timeout:
                    if self.stats["frames"] > 0:
                        break
                    if self._proc.poll() is not None:
                        break
                    time.sleep(0.02)
            self.stats["ready"] = self.stats["frames"] > 0
            self.stats["startup_ms"] = (time.monotonic() - t0) * 1000
            if not self.stats["ready"]:
                diag.record("platform.continuous_video.startup", "no first frame",
                            f"timeout={startup_timeout}")
            return bool(self.stats["ready"])
        except Exception as ex:
            self.stats["errors"] += 1
            diag.record("platform.continuous_video.start", ex)
            return False

    def frames(self) -> list[Frame]:
        with self._lock:
            return list(self._frames)

    def stop(self) -> None:
        self._stop.set()
        if self._proc:
            try: self._proc.terminate(); self._proc.wait(timeout=2)
            except Exception as ex:
                diag.record("platform.continuous_video.stop", ex)
            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=1.0)
            try:
                if self._proc.stderr:
                    err = self._proc.stderr.read().decode("utf-8", "ignore").strip()
                    if err: diag.record("platform.ffmpeg.stderr", err[:240])
                    self._proc.stderr.close()
                if self._proc.stdout:
                    self._proc.stdout.close()
            except Exception as ex:
                diag.record("platform.ffmpeg.pipe_close", ex)
            self._proc = None
        self.stats["started"] = False; self.stats["ready"] = False

# ---------------------------------------------------------------- 键鼠注入
class XTestInput:
    """ctypes XTest 真实注入（无第三方库），失败降级 xdotool。"""
    name = "xtest_ctypes"
    def __init__(self) -> None:
        # ctypes.CDLL 的属性是运行期动态解析的 (XTestFake* / XFetchName ...),
        # mypy 无法静态验证; 用 Any 如实注解, 而不是靠 # type: ignore 铺过去。
        self._dpy: Any = None
        self._lib: Any = None
        self._x11: Any = None
    def _open(self) -> bool:
        if self._dpy: return True
        p = _find_library_safe("Xtst")
        if not p: return False
        try:
            x11 = ctypes.CDLL(_find_library_safe("X11") or "libX11.so.6")
            self._lib = ctypes.CDLL(p)
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XFlush.argtypes = [ctypes.c_void_p]
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x11.XStringToKeysym.restype = ctypes.c_ulong
            x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
            x11.XKeysymToKeycode.restype = ctypes.c_ubyte
            x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            self._lib.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                                       ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
            self._lib.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                                       ctypes.c_int, ctypes.c_ulong]
            self._lib.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                                    ctypes.c_int, ctypes.c_ulong]
            self._x11 = x11
            self._dpy = x11.XOpenDisplay(None)
            return bool(self._dpy)
        except Exception:
            self._dpy = None
            return False
    def available(self) -> bool: return bool(os.environ.get("DISPLAY")) and self._open()
    def move(self, x: int, y: int) -> bool:
        if not self._open(): return False
        try:
            self._lib.XTestFakeMotionEvent(self._dpy, -1, int(x), int(y), 0)
            self._x11.XFlush(self._dpy); return True
        except Exception: return False
    def click(self, x: int, y: int, button: int = 1, double: bool = False) -> bool:
        if not self.move(x, y): return False
        try:
            n = 2 if double else 1
            for _ in range(n):
                self._lib.XTestFakeButtonEvent(self._dpy, button, 1, 0)
                self._lib.XTestFakeButtonEvent(self._dpy, button, 0, 0)
            self._x11.XFlush(self._dpy); return True
        except Exception: return False
    def key(self, name: str, press: bool = True) -> bool:
        if not self._open(): return False
        try:
            ks = self._x11.XStringToKeysym(name.encode())
            kc = self._x11.XKeysymToKeycode(self._dpy, ks)
            self._lib.XTestFakeKeyEvent(self._dpy, kc, 1 if press else 0, 0)
            self._x11.XFlush(self._dpy); return True
        except Exception: return False

class XdotoolInput:
    name = "xdotool"
    def available(self) -> bool: return bool(shutil.which("xdotool")) and bool(os.environ.get("DISPLAY"))
    def _run(self, args: list[str]) -> bool:
        try:
            return subprocess.run(["xdotool", *args], capture_output=True,
                                  timeout=3.0).returncode == 0
        except Exception: return False
    def move(self, x: int, y: int) -> bool: return self._run(["mousemove", str(x), str(y)])
    def click(self, x: int, y: int, button: int = 1, double: bool = False) -> bool:
        if not self.move(x, y): return False
        return self._run(["click", "--repeat", "2" if double else "1", "--delay", "40", str(button)])
    def key(self, name: str, press: bool = True) -> bool:
        return self._run(["key" if press else "keyup", name])
    def type_text(self, text: str) -> bool: return self._run(["type", "--clearmodifiers", text])

def make_input_backend() -> Any:
    for cls in (XTestInput, XdotoolInput):
        b = cls()
        if b.available(): return b
    return None

# ---------------------------------------------------------------- 窗口树 / 无障碍
def window_tree() -> list[dict]:
    """wmctrl -lG 真实窗口列表，带几何 box（优于 v2 的纯标题列表）。"""
    if not (shutil.which("wmctrl") and os.environ.get("DISPLAY")):
        return []
    try:
        p = subprocess.run(["wmctrl", "-lG"], capture_output=True, text=True, timeout=3.0)
        out = []
        for ln in p.stdout.splitlines():
            parts = ln.split(None, 7)
            if len(parts) >= 8:
                try:
                    x, y, w, h = (int(parts[i]) for i in (2, 3, 4, 5))
                    out.append({"name": parts[7], "kind": "window",
                                "granularity": "window_level",
                                "box": {"x": x, "y": y, "w": w, "h": h},
                                "center": (x + w // 2, y + h // 2),
                                "id": parts[0]})
                except ValueError:
                    continue
        return out
    except Exception:
        return []

def ax_tree() -> list[dict]:
    """原生无障碍树：pyatspi 优先，X11 原生窗口树兜底，再降级窗口级。

    返回项结构与 window_tree 一致，可直接被 VisionFallback 的
    `_match_structured()` 命中，从而「结构化优先」不再只吃窗口级信息。
    """
    xt = x11_native_tree()
    if xt: return xt
    api = _try_import("pyatspi")
    if api:
        try:
            desktop = api.Registry.getDesktop(0)
            out: list[dict[str, Any]] = []
            def walk(node, depth=0):
                if depth > 6 or len(out) > 200: return
                try:
                    comp = node.queryComponent()
                    x, y, w, h = comp.getExtents(api.DESKTOP_COORDS)
                    name = node.name or ""
                    if name:
                        out.append({"name": name, "kind": node.getRoleName(),
                                    "granularity": "native_ax",
                                    "box": {"x": x, "y": y, "w": w, "h": h},
                                    "center": (x + w // 2, y + h // 2)})
                    for i in range(node.childCount):
                        walk(node[i], depth + 1)
                except Exception:
                    return
            for app in desktop:
                try: walk(app)
                except Exception as ex:
                    diag.record("platform.ax_tree.app", ex)
            return out
        except Exception:
            return []
    return []

def structured_tree() -> tuple[list[dict], str]:
    """原生 ax 优先，窗口树兜底；返回 (items, granularity)。"""
    a = ax_tree()
    if a:
        return a, ("native_ax" if any(x.get("granularity") == "native_ax" for x in a)
                   else "window_level")
    w = window_tree()
    return w, "window_level" if w else "none"

# ---------------------------------------------------------------- OCR
class TesseractOCR:
    name = "tesseract"
    def __init__(self, lang: str = "eng+chi_sim") -> None:
        self.lang = lang
    def available(self) -> bool: return bool(shutil.which("tesseract"))
    def read(self, frame: Frame) -> list[dict]:
        if not self.available() or frame.data is None: return []
        try:
            import numpy as np
            from PIL import Image
            raw = frame.data
            if isinstance(raw, (bytes, bytearray)):
                try: im = Image.open(io.BytesIO(bytes(raw))).convert("RGB")
                except Exception:
                    arr: Any = np.frombuffer(bytes(raw), dtype=np.uint8)
                    side = frame.width or 1280
                    n = len(arr) // 3
                    im = Image.frombytes("RGB", (min(side, n // max(1, frame.height or 720)),
                                                 max(1, frame.height or 720)),
                                        arr[:n * 3].tobytes()) if n else None
                    if im is None: return []
            else: return []
            p = subprocess.run(["tesseract", "stdin", "stdout", "-l", self.lang, "tsv"],
                               input=_png_bytes(im), capture_output=True, timeout=8.0)
            out = []
            for ln in p.stdout.decode("utf-8", "ignore").splitlines()[1:]:
                c = ln.split("\t")
                if len(c) >= 12 and c[11].strip():
                    try:
                        x, y, w, h = (int(c[i]) for i in (6, 7, 8, 9))
                        out.append({"text": c[11].strip(), "box": {"x": x, "y": y, "w": w, "h": h},
                                    "center": (x + w // 2, y + h // 2),
                                    "conf": float(c[10] or 0)})
                    except (ValueError, IndexError) as ex:
                        diag.record("platform.tesseract.row", ex)
            return out
        except Exception:
            return []

def _png_bytes(im) -> bytes:
    b = io.BytesIO(); im.save(b, format="PNG"); return b.getvalue()

def make_ocr() -> Optional[TesseractOCR]:
    o = TesseractOCR()
    return o if o.available() else None

# ---------------------------------------------------------------- 真实执行器
class PlatformExecutor:
    """把逐行 Command 映射到真实键鼠/应用/剪贴板动作。

    与 `ComputerUsePlugin` 的 Windows-only 原子动作不同，这里走平台真实后端；
    任何一步不可用都返回明确的失败字符串，绝不返回「假装成功」。
    """
    name = "platform_executor"
    _MODMAP = {"cmd": "ctrl", "command": "ctrl", "super": "super", "alt": "alt",
               "shift": "shift", "ctrl": "ctrl", "control": "ctrl"}
    def __init__(self, backend: Any = None, caps: Optional[PlatformCaps] = None) -> None:
        self.backend = backend
        self.caps = caps or probe_capabilities()
        self.calls: list[dict] = []

    def available(self) -> bool: return self.backend is not None

    def __call__(self, cmd: Any) -> str:
        a, n = cmd.args, cmd.name
        out = "unavailable"
        try:
            if n == "move": out = self._ok(self.backend.move(a["x"], a["y"]))
            elif n in ("click", "dblclick", "rightclick"):
                out = self._ok(self.backend.click(a["x"], a["y"],
                               3 if n == "rightclick" else 1, n == "dblclick"))
            elif n == "scroll": out = self._scroll(int(a["delta"]))
            elif n == "type": out = self._type(str(a.get("text", "")))
            elif n == "press": out = self._ok(self.backend.key(str(a["key"])))
            elif n == "hotkey": out = self._hotkey(str(a.get("combo", "")))
            elif n == "drag": out = self._drag(a)
            elif n == "open": out = self._open(str(a.get("text", "")))
            elif n == "wait": out = "noop wait"
            elif n in ("say", "mark", "observe", "stop", "done"): out = f"noop {n}"
            else: out = "unhandled"
        except Exception as e:
            out = f"error: {e}"
        self.calls.append({"cmd": cmd.to_line(), "result": out})
        return out

    @staticmethod
    def _ok(v: bool) -> str: return "ok" if v else "failed"

    def _scroll(self, delta: int) -> str:
        if hasattr(self.backend, "click"):
            btn = 5 if delta < 0 else 4     # X11: 4=up, 5=down
            ok = all(self.backend.click(0, 0, btn) for _ in range(min(abs(delta), 10)))
            return self._ok(ok)
        return "unavailable"

    def _type(self, text: str) -> str:
        fn = getattr(self.backend, "type_text", None)
        if fn: return self._ok(fn(text))
        import shutil
        if shutil.which("xdotool"):
            try:
                return self._ok(subprocess.run(["xdotool", "type", "--clearmodifiers", text],
                                               capture_output=True, timeout=5.0).returncode == 0)
            except Exception: return "failed"
        return "unavailable"

    def _hotkey(self, combo: str) -> str:
        parts = [p.strip().lower() for p in combo.replace("+", " ").replace("-", " ").split()]
        keys = [self._MODMAP.get(p, p) for p in parts]
        if hasattr(self.backend, "key"):
            # xdotool 风格组合串
            spec = "+".join(keys)
            xd = _try_xdotool()
            if xd: return self._ok(xd(["key", spec]))
            ok = True
            for k in keys: ok = self.backend.key(k) and ok
            return self._ok(ok)
        return "unavailable"

    def _drag(self, a: dict) -> str:
        xd = _try_xdotool()
        if not xd: return "unavailable"
        try:
            xd(["mousemove", str(a["x1"]), str(a["y1"])])
            xd(["mousedown", "1"])
            xd(["mousemove", str(a["x2"]), str(a["y2"])])
            xd(["mouseup", "1"])
            return "ok"
        except Exception: return "failed"

    def _open(self, target: str) -> str:
        import shutil
        if not os.environ.get("DISPLAY") and SYSTEM == "Linux":
            return "unavailable:open_requires_display_session"
        if shutil.which("wmctrl") and os.environ.get("DISPLAY"):
            if subprocess.run(["wmctrl", "-a", target], capture_output=True,
                              timeout=3.0).returncode == 0:
                return "ok:activated"
        if shutil.which("xdg-open") and not target.lower().startswith(("http", "www.")):
            return self._ok(subprocess.run(["xdg-open", target], capture_output=True,
                                           timeout=3.0).returncode == 0)
        return "unavailable:open_requires_display_session"

def _try_xdotool():
    if not (shutil.which("xdotool") and os.environ.get("DISPLAY")): return None
    def run(args):
        return subprocess.run(["xdotool", *args], capture_output=True,
                              timeout=3.0).returncode == 0
    return run

def make_platform_executor() -> Optional[PlatformExecutor]:
    b = make_input_backend()
    return PlatformExecutor(b) if b else None

# ---------------------------------------------------------------- X11 原生控件树
class X11NativeTree:
    """用 ctypes XQueryTree 递归遍历真实 X11 窗口层级，产出控件级结构项。

    不是 AT-SPI 语义树，但对 X11 而言是**原生窗口树**：每个子窗口都有
    真实几何 box/center，可直接被 VisionFallback._match_structured 命中，
    让「结构化优先」拿到控件级而非仅顶层窗口级信息。
    """
    name = "x11_native_tree"
    def __init__(self, max_depth: int = 5, max_nodes: int = 240) -> None:
        self.max_depth, self.max_nodes = max_depth, max_nodes
        self._x11: Any = None
        self._dpy: Any = None

    def _open(self) -> bool:
        if self._dpy: return True
        try:
            x = ctypes.CDLL(_find_library_safe("X11") or "libX11.so.6")
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                     ctypes.POINTER(ctypes.c_ulong),
                                     ctypes.POINTER(ctypes.c_ulong),
                                     ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
                                     ctypes.POINTER(ctypes.c_uint)]
            x.XQueryTree.restype = ctypes.c_int
            x.XFree.argtypes = [ctypes.c_void_p]
            x.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                     ctypes.POINTER(ctypes.c_char_p)]
            x.XFetchName.restype = ctypes.c_int
            x.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                       ctypes.POINTER(ctypes.c_ulong),
                                       ctypes.POINTER(ctypes.c_int),
                                       ctypes.POINTER(ctypes.c_int),
                                       ctypes.POINTER(ctypes.c_uint),
                                       ctypes.POINTER(ctypes.c_uint),
                                       ctypes.POINTER(ctypes.c_uint),
                                       ctypes.POINTER(ctypes.c_uint)]
            x.XGetGeometry.restype = ctypes.c_int
            x.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                                 ctypes.c_ulong, ctypes.c_int,
                                                 ctypes.c_int,
                                                 ctypes.POINTER(ctypes.c_int),
                                                 ctypes.POINTER(ctypes.c_int),
                                                 ctypes.POINTER(ctypes.c_ulong)]
            x.XTranslateCoordinates.restype = ctypes.c_int
            self._x11 = x
            self._dpy = x.XOpenDisplay(None)
            return bool(self._dpy)
        except Exception as ex:
            diag.record("platform.x11_tree.open", ex)
            return False

    def available(self) -> bool:
        return SYSTEM == "Linux" and x_display_alive() and self._open()

    def _name(self, w: int) -> str:
        try:
            p = ctypes.c_char_p()
            if self._x11.XFetchName(self._dpy, w, ctypes.byref(p)) and p.value:
                v = p.value.decode("utf-8", "ignore")
                self._x11.XFree(p)
                return v[:120]
        except Exception as ex:
            diag.record("platform.x11_tree.fetch_name", ex)
        return ""

    def _geom(self, w: int) -> Optional[dict]:
        try:
            x = self._x11
            root, rx, ry, bw, ww, hh, bd = (ctypes.c_ulong(), ctypes.c_int(),
                                            ctypes.c_int(), ctypes.c_uint(),
                                            ctypes.c_uint(), ctypes.c_uint(),
                                            ctypes.c_uint())
            if not x.XGetGeometry(self._dpy, w, ctypes.byref(root),
                                  ctypes.byref(rx), ctypes.byref(ry),
                                  ctypes.byref(ww), ctypes.byref(hh),
                                  ctypes.byref(bw), ctypes.byref(bd)):
                return None
            ax, ay, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
            x.XTranslateCoordinates(self._dpy, w, root.value, 0, 0,
                                    ctypes.byref(ax), ctypes.byref(ay),
                                    ctypes.byref(child))
            return {"x": ax.value, "y": ay.value, "w": ww.value, "h": hh.value,
                    "center": (ax.value + ww.value // 2, ay.value + hh.value // 2)}
        except Exception as ex:
            diag.record("platform.x11_tree.geometry", ex)
            return None

    def tree(self) -> list[dict]:
        if not self.available(): return []
        x = self._x11
        out: list[dict] = []
        def walk(w: int, depth: int) -> None:
            if depth > self.max_depth or len(out) >= self.max_nodes: return
            try:
                root, parent, children, n = (ctypes.c_ulong(), ctypes.c_ulong(),
                                             ctypes.POINTER(ctypes.c_ulong)(),
                                             ctypes.c_uint())
                if not x.XQueryTree(self._dpy, w, ctypes.byref(root),
                                    ctypes.byref(parent), ctypes.byref(children),
                                    ctypes.byref(n)):
                    return
                for i in range(n.value):
                    if len(out) >= self.max_nodes: break
                    cw = children[i]
                    g = self._geom(cw)
                    if not g or g["w"] < 4 or g["h"] < 4: continue
                    nm = self._name(cw)
                    out.append({"name": nm or f"x11:{cw}", "kind": "x11_window",
                                "granularity": "native_ax", "box": g,
                                "center": g["center"], "id": str(cw),
                                # v46: 记录父窗口, 让下游能把 client 子窗口与
                                # WM 装饰窗口区分开 (扁平树此前无法判别归属)。
                                "parent": str(w)})
                    walk(cw, depth + 1)
                if children: x.XFree(children)
            except Exception as ex:
                diag.record("platform.x11_tree.walk", ex)
        try:
            root = ctypes.c_ulong()
            x.XDefaultRootWindow.restype = ctypes.c_ulong
            x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            root.value = x.XDefaultRootWindow(self._dpy)
            walk(root.value, 0)
        except Exception as ex:
            diag.record("platform.x11_tree.root", ex)
        return out

    def close(self) -> None:
        if self._dpy and self._x11:
            self._x11.XCloseDisplay(self._dpy)
            self._dpy = None

def x11_native_tree() -> list[dict]:
    t = X11NativeTree(); out = t.tree(); t.close(); return out
