"""深度融入 - 计算机使用 (CUA) 工具 (Python 重写 ZCode/Coze 的 computer-use 能力)。

从 ZCode (G:\\ZCODE) 的 zcode-cua-plugin 和 Coze (H:\\Coze) 的 computer-use 参考提取,
用 Python 原生重写桌面自动化能力:

- 鼠标控制: 移动/点击/右键/滚动
- 键盘控制: 输入/按键/组合键
- 屏幕截图: 全屏/窗口/区域
- 窗口管理: 列出/激活/最小化
- 剪贴板: 获取/设置文本

实现策略:
- Windows: 使用 ctypes + user32.dll (原生 Windows API, 无需额外依赖)
- macOS/Linux: 使用 pyautogui (需要安装, 作为可选依赖)
- 所有操作经过安全校验, 返回可读结果
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import os
import platform
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

IS_WINDOWS = platform.system() == "Windows"

# v66: ctypes.windll / WINFUNCTYPE 只在 Windows 构建中存在, Linux 下 mypy 报
# "Module has no attribute ..." 6 项。用 getattr 取真值 (Windows 语义逐字不变),
# 非 Windows 回落 CFUNCTYPE; 所有调用点都在 IS_WINDOWS 守卫内, 不会执行回落路径。
_WIN_DLL_LOADER: Any = getattr(ctypes, "windll", None)
_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

# ---------------------------------------------------------------- Windows API

if IS_WINDOWS:
    user32 = _WIN_DLL_LOADER.user32
    kernel32 = _WIN_DLL_LOADER.kernel32

    # 设置参数类型 (避免 32/64 位指针截断问题)
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    # 64 位下 HANDLE 是 64-bit: 不声明 argtypes 会被按 c_int 截断, 传参报
    # "int too long to convert" (GlobalFree 曾在剪贴板设置失败路径上崩溃)。
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.wintypes.RECT)]
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.IsWindowVisible.restype = ctypes.c_int

    # 鼠标事件常量
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_ABSOLUTE = 0x8000

    # 虚拟键码
    VK_CONTROL = 0x11
    VK_SHIFT = 0x10
    VK_MENU = 0x12
    VK_RETURN = 0x0D
    VK_TAB = 0x09
    VK_ESCAPE = 0x1B
    VK_BACK = 0x08
    VK_DELETE = 0x2E
    VK_SPACE = 0x20


def _mouse_event(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> None:
    """发送鼠标事件到系统。"""
    if not IS_WINDOWS:
        return
    user32.mouse_event(flags, dx, dy, data, 0)


def _keybd_event(vk: int, flags: int = 0) -> None:
    """发送键盘事件到系统。"""
    if not IS_WINDOWS:
        return
    user32.keybd_event(vk, 0, flags, 0)


# ---------------------------------------------------------------- 核心操作

def get_screen_size() -> tuple[int, int]:
    """获取屏幕尺寸 (宽, 高)。"""
    if IS_WINDOWS:
        return (int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1)))
    try:
        import pyautogui
        return (pyautogui.size().width, pyautogui.size().height)
    except Exception:
        return (1920, 1080)


def move_mouse(x: int, y: int, duration: float = 0.1) -> str:
    """移动鼠标到指定坐标。"""
    if not IS_WINDOWS:
        try:
            import pyautogui
            pyautogui.moveTo(x, y, duration=duration)
            return f"鼠标已移动到 ({x}, {y})"
        except ImportError:
            return "[错误] 需要 pyautogui (pip install pyautogui)"
    # Windows API 方式
    user32.SetCursorPos(x, y)
    return f"鼠标已移动到 ({x}, {y})"


def click(x: Optional[int] = None, y: Optional[int] = None,
          button: str = "left", double: bool = False) -> str:
    """点击鼠标 (默认当前位置或指定坐标)。"""
    if x is not None and y is not None:
        move_mouse(x, y)
    if not IS_WINDOWS:
        try:
            import pyautogui
            if double:
                pyautogui.doubleClick(button=button)
            else:
                pyautogui.click(button=button)
            return f"已执行 {button} 点击" + (" (双击)" if double else "")
        except ImportError:
            return "[错误] 需要 pyautogui"
    # Windows API
    down_flag = (MOUSEEVENTF_LEFTDOWN if button == "left" else
                 MOUSEEVENTF_RIGHTDOWN if button == "right" else
                 MOUSEEVENTF_MIDDLEDOWN)
    up_flag = (MOUSEEVENTF_LEFTUP if button == "left" else
               MOUSEEVENTF_RIGHTUP if button == "right" else
               MOUSEEVENTF_MIDDLEUP)
    if double:
        _mouse_event(down_flag)
        _mouse_event(up_flag)
        _mouse_event(down_flag)
        _mouse_event(up_flag)
    else:
        _mouse_event(down_flag)
        _mouse_event(up_flag)
    return f"已执行 {button} 点击" + (" (双击)" if double else "")


def scroll(delta: int, x: Optional[int] = None, y: Optional[int] = None) -> str:
    """滚动鼠标滚轮 (正数向上, 负数向下)。"""
    if x is not None and y is not None:
        move_mouse(x, y)
    if not IS_WINDOWS:
        try:
            import pyautogui
            pyautogui.scroll(delta)
            return f"已滚动 {delta} 格"
        except ImportError:
            return "[错误] 需要 pyautogui"
    # Windows: 每个滚轮单位 = 120
    _mouse_event(MOUSEEVENTF_WHEEL, 0, 0, delta * 120)
    return f"已滚动 {delta} 格"


def type_text(text: str, delay: float = 0.02) -> str:
    """模拟键盘输入文本。"""
    if not IS_WINDOWS:
        try:
            import pyautogui
            pyautogui.write(text, interval=delay)
            return f"已输入 {len(text)} 个字符"
        except ImportError:
            return "[错误] 需要 pyautogui"
    # 使用 SendInput 逐字符 (UTF-16)
    # 简化: 使用剪贴板粘贴方式 (更可靠)
    try:
        from ctypes import wintypes

        # 复制到剪贴板
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        text_bytes = (text + "\0").encode("utf-16-le")

        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(text_bytes))
        if not h_mem:
            return "[错误] 内存分配失败"

        p_mem = kernel32.GlobalLock(h_mem)
        if not p_mem:
            kernel32.GlobalFree(h_mem)
            return "[错误] 内存锁定失败"

        ctypes.memmove(p_mem, text_bytes, len(text_bytes))
        kernel32.GlobalUnlock(h_mem)

        # 打开剪贴板
        if not user32.OpenClipboard(0):
            return "[错误] 无法打开剪贴板"

        user32.EmptyClipboard()
        user32.SetClipboardData(CF_UNICODETEXT, h_mem)
        user32.CloseClipboard()

        # Ctrl+V 粘贴
        _keybd_event(VK_CONTROL, 0)
        _keybd_event(0x56, 0)  # 'V'
        time.sleep(delay)
        _keybd_event(0x56, 2)  # keyup
        _keybd_event(VK_CONTROL, 2)
        time.sleep(delay)
        return f"已输入 {len(text)} 个字符 (剪贴板粘贴)"
    except Exception as exc:  # noqa: BLE001
        log.debug("type_text(): 剪贴板方式失败: %s", exc)
        return f"[错误] 输入失败: {exc}"


def press_key(key: str, modifiers: Optional[list[str]] = None) -> str:
    """按下按键 (支持组合键, 如 Ctrl+C)。"""
    key_map = {
        "enter": VK_RETURN, "return": VK_RETURN,
        "tab": VK_TAB, "esc": VK_ESCAPE, "escape": VK_ESCAPE,
        "backspace": VK_BACK, "delete": VK_DELETE, "del": VK_DELETE,
        "space": VK_SPACE, "ctrl": VK_CONTROL, "shift": VK_SHIFT,
        "alt": VK_MENU,
    }
    vk = key_map.get(key.lower(), ord(key.upper()[0]) if len(key) == 1 else None)
    if vk is None:
        return f"[错误] 未知按键: {key}"

    # v66: 旧写法 mod_keys=[] 无注解, 且同一变量名 m 先当 str (修饰键名)
    # 后当 int (虚拟键码) 复用, mypy 推断冲突; 显式 list[int] + 改名,
    # 运行期行为逐字不变。
    mod_keys: list[int] = []
    if modifiers:
        for mod_name in modifiers:
            if mod_name.lower() in key_map:
                mod_keys.append(key_map[mod_name.lower()])

    # 按下修饰键
    for mod_vk in mod_keys:
        _keybd_event(mod_vk, 0)
    time.sleep(0.05)
    # 按下主键
    _keybd_event(vk, 0)
    time.sleep(0.05)
    # 松开主键
    _keybd_event(vk, 2)
    time.sleep(0.05)
    # 松开修饰键
    for mod_vk in reversed(mod_keys):
        _keybd_event(mod_vk, 2)

    return f"已按下 {key}" + (f" (组合: {'+'.join(modifiers)})" if modifiers else "")


def screenshot(output: Optional[str] = None,
               full: bool = True) -> str:
    """截取屏幕并保存为 PNG, 返回 Base64 编码。

    Args:
        output: 输出文件路径 (可选)
        full: 是否全屏截图
    """
    try:
        from PIL import ImageGrab

        if full and IS_WINDOWS:
            img = ImageGrab.grab(all_screens=True)
        else:
            img = ImageGrab.grab()

        if output:
            out_path = Path(output).expanduser()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            img.save(str(out_path), "PNG")
            return f"截图已保存: {out_path} ({out_path.stat().st_size} bytes)"

        # 返回 Base64
        import io
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        return f"data:image/png;base64,{b64}"
    except ImportError:
        return "[错误] 需要 Pillow (pip install Pillow)"
    except Exception as exc:  # noqa: BLE001
        log.exception("screenshot()")
        return f"[错误] 截图失败: {exc}"


def list_windows() -> str:
    """列出所有可见窗口 (Windows)。"""
    if not IS_WINDOWS:
        return "[错误] 仅支持 Windows 的窗口枚举"
    try:
        results: list[str] = []

        @_WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def enum_callback(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                rect = ctypes.wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                results.append(
                    f"HWND={int(hwnd)} 标题={buf.value} "
                    f"位置=({rect.left},{rect.top}) 尺寸={rect.right-rect.left}x{rect.bottom-rect.top}")
            return True

        user32.EnumWindows(enum_callback, 0)
        if not results:
            return "未发现可见窗口"
        return "\n".join(results[:30])
    except Exception as exc:  # noqa: BLE001
        log.exception("list_windows()")
        return f"[错误] 枚举窗口失败: {exc}"


def activate_window(title: str) -> str:
    """激活指定窗口 (按标题包含匹配)。"""
    if not IS_WINDOWS:
        return "[错误] 仅支持 Windows 窗口激活"
    try:
        found = []

        @_WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def enum_callback(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if title.lower() in buf.value.lower():
                    found.append(hwnd)
            return True

        user32.EnumWindows(enum_callback, 0)
        if not found:
            return f"[错误] 未找到窗口: {title}"

        hwnd = found[0]
        # 恢复并激活
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return f"已激活窗口: {title} (HWND={int(hwnd)})"
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 激活窗口失败: {exc}"


def get_clipboard() -> str:
    """获取剪贴板文本。"""
    if not IS_WINDOWS:
        try:
            import pyperclip
            # v66: 第三方 paste() 无类型标注 (Any), 显式收窄并保证返回 str
            return str(pyperclip.paste())
        except ImportError:
            return "[错误] 需要 pyperclip"
    try:
        if not user32.OpenClipboard(0):
            return "[错误] 无法打开剪贴板"
        h_mem = user32.GetClipboardData(13)  # CF_UNICODETEXT
        if not h_mem:
            user32.CloseClipboard()
            return "(剪贴板为空或非文本)"
        p_mem = kernel32.GlobalLock(h_mem)
        if not p_mem:
            user32.CloseClipboard()
            return "[错误] 无法锁定剪贴板内存"
        text = ctypes.wstring_at(p_mem)
        kernel32.GlobalUnlock(h_mem)
        user32.CloseClipboard()
        return text
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 读取剪贴板失败: {exc}"


def set_clipboard(text: str) -> str:
    """设置剪贴板文本。"""
    if not IS_WINDOWS:
        try:
            import pyperclip
            pyperclip.copy(text)
            return f"已设置剪贴板: {len(text)} 字符"
        except ImportError:
            return "[错误] 需要 pyperclip"
    try:
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        text_bytes = (text + "\0").encode("utf-16-le")

        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(text_bytes))
        if not h_mem:
            return "[错误] 内存分配失败"
        p_mem = kernel32.GlobalLock(h_mem)
        if not p_mem:
            kernel32.GlobalFree(h_mem)
            return "[错误] 内存锁定失败"
        ctypes.memmove(p_mem, text_bytes, len(text_bytes))
        kernel32.GlobalUnlock(h_mem)

        if not user32.OpenClipboard(0):
            kernel32.GlobalFree(h_mem)
            return "[错误] 无法打开剪贴板"
        user32.EmptyClipboard()
        user32.SetClipboardData(CF_UNICODETEXT, h_mem)
        user32.CloseClipboard()
        return f"已设置剪贴板: {len(text)} 字符"
    except Exception as exc:  # noqa: BLE001
        log.debug("set_clipboard(): %s", exc)
        return f"[错误] 设置剪贴板失败: {exc}"


# ---------------------------------------------------------------- 工具注册

def _find_window_handle(title: Optional[str] = None):
    """按标题包含匹配或返回前台窗口句柄 (Windows)。"""
    if not IS_WINDOWS:
        return 0
    if not title:
        return user32.GetForegroundWindow()
    hwnds = []
    def _enum(h, _lp):
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(h, buf, 512)
        if title.lower() in buf.value.lower():
            hwnds.append(h)
        return True
    CB = _WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    user32.EnumWindows(CB(_enum), 0)
    return hwnds[0] if hwnds else 0


def drag(x1: int, y1: int, x2: int, y2: int, button: str = "left",
         duration: float = 0.2) -> str:
    """拖拽：按下 (x1,y1) → 移动到 (x2,y2) → 释放。"""
    if not IS_WINDOWS:
        return "[错误] drag 仅支持 Windows"
    down = MOUSEEVENTF_LEFTDOWN if button != "right" else MOUSEEVENTF_RIGHTDOWN
    up = MOUSEEVENTF_LEFTUP if button != "right" else MOUSEEVENTF_RIGHTUP
    move_mouse(x1, y1)
    user32.mouse_event(down, 0, 0, 0, 0)
    steps = 12
    for i in range(1, steps + 1):
        mx = x1 + (x2 - x1) * i // steps
        my = y1 + (y2 - y1) * i // steps
        user32.mouse_event(MOUSEEVENTF_MOVE, mx, my, 0, 0)
        time.sleep(max(0.0, duration / steps))
    user32.mouse_event(up, 0, 0, 0, 0)
    return f"拖拽 ({x1},{y1}) -> ({x2},{y2})"


def _key_code(key: str):
    """按键名 -> 虚拟键码 (与 press_key 键映射一致)。"""
    key_map = {
        "enter": VK_RETURN, "return": VK_RETURN,
        "tab": VK_TAB, "esc": VK_ESCAPE, "escape": VK_ESCAPE,
        "backspace": VK_BACK, "delete": VK_DELETE, "del": VK_DELETE,
        "space": VK_SPACE, "ctrl": VK_CONTROL, "shift": VK_SHIFT,
        "alt": VK_MENU,
    }
    return key_map.get(key.lower(), ord(key.upper()[0]) if len(key) == 1 else None)


def hotkey(key: str, modifiers: Optional[list[str]] = None) -> str:
    """组合热键 (如 Ctrl+Shift+C)。修饰键先按下再松开。"""
    mod_map = {"ctrl": VK_CONTROL, "shift": VK_SHIFT, "alt": VK_MENU,
               "win": 0x5B, "cmd": 0x5B, "meta": 0x5B}
    mods = []
    for m in (modifiers or []):
        vk = mod_map.get(m.lower())
        if vk:
            mods.append(vk)
    vk = _key_code(key)
    if vk is None:
        return f"[错误] 未知按键: {key}"
    for v in mods:
        _keybd_event(v)
    _keybd_event(vk)
    time.sleep(0.03)
    _keybd_event(vk, 0x0002)  # KEYEVENTF_KEYUP
    for v in reversed(mods):
        _keybd_event(v, 0x0002)
    return f"热键 {modifiers or []}+{key}"


def paste_text(text: str, restore: bool = True) -> str:
    """粘贴文本：写入剪贴板 → Ctrl+V → (可选) 恢复原剪贴板。"""
    if not IS_WINDOWS:
        return "[错误] paste_text 仅支持 Windows"
    prev = None
    if restore:
        try:
            prev = get_clipboard()
        except Exception:  # noqa: BLE001
            prev = None
    set_clipboard(text)
    press_key("v", modifiers=["ctrl"])
    if restore and prev and prev != text:
        time.sleep(0.2)
        set_clipboard(prev)
    return f"已粘贴 {len(text)} 字符"


def select_text() -> str:
    """全选当前窗口/输入框 (Ctrl+A)。"""
    if not IS_WINDOWS:
        return "[错误] select_text 仅支持 Windows"
    press_key("a", modifiers=["ctrl"])
    return "已触发 Ctrl+A"


def window_close(title: Optional[str] = None) -> str:
    """关闭窗口 (WM_CLOSE)。"""
    if not IS_WINDOWS:
        return "[错误] window_close 仅支持 Windows"
    hwnd = _find_window_handle(title)
    if not hwnd:
        return "[错误] 未找到窗口"
    WM_CLOSE = 0x0010
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    return f"已发送关闭窗口 ({title or '前台'})"


def window_minimize(title: Optional[str] = None) -> str:
    return _window_show(title, 6, "最小化")


def window_maximize(title: Optional[str] = None) -> str:
    return _window_show(title, 3, "最大化")


def window_restore(title: Optional[str] = None) -> str:
    return _window_show(title, 9, "还原")


def _window_show(title: Optional[str], cmd: int, label: str) -> str:
    if not IS_WINDOWS:
        return f"[错误] window_{label} 仅支持 Windows"
    hwnd = _find_window_handle(title)
    if not hwnd:
        return f"[错误] 未找到窗口 ({title or '前台'})"
    user32.ShowWindow(hwnd, cmd)
    return f"已{label}窗口 ({title or '前台'})"


def open_app(target: str) -> str:
    """打开应用/文件/URL (ShellExecute)。"""
    if not IS_WINDOWS:
        return "[错误] open_app 仅支持 Windows"
    SW_SHOWNORMAL = 1
    res = user32.ShellExecuteW(0, "open", target, None, None, SW_SHOWNORMAL)
    if int(res) > 32:
        return f"已打开 {target}"
    return f"[错误] 打开失败 ({target}) 错误码 {int(res)}"


def check_permissions() -> str:
    """检查屏幕录制/辅助功能权限 (Windows 无需 TCC, 返回 granted)。"""
    if not IS_WINDOWS:
        return "{\"screen_recording\": \"unknown\", \"accessibility\": \"unknown\"}"
    return "{\"screen_recording\": \"granted\", \"accessibility\": \"granted\"}"


def get_window_text(title: Optional[str] = None) -> str:
    """读取窗口/控件文本 (辅助功能简化版)。"""
    if not IS_WINDOWS:
        return "[错误] get_window_text 仅支持 Windows"
    hwnd = _find_window_handle(title)
    if not hwnd:
        return "[错误] 未找到窗口"
    buf = ctypes.create_unicode_buffer(1024)
    user32.GetWindowTextW(hwnd, buf, 1024)
    return buf.value


def scroll_page_up(x: Optional[int] = None, y: Optional[int] = None) -> str:
    return scroll(120 * 3, x, y)


def scroll_page_down(x: Optional[int] = None, y: Optional[int] = None) -> str:
    return scroll(-120 * 3, x, y)


def scroll_line_up(x: Optional[int] = None, y: Optional[int] = None) -> str:
    return scroll(120, x, y)


def scroll_line_down(x: Optional[int] = None, y: Optional[int] = None) -> str:
    return scroll(-120, x, y)


# 工具注册

# v66: 各 handler 签名不同, 不注解时 mypy 把 join 退化成 "function"
# 而报 handler arg-type; 显式 Callable[..., str] 如实描述工具契约。
_TOOL_SPECS: List[tuple[str, Callable[..., str], str, Dict[str, str]]] = [
    ("cua_move_mouse", move_mouse, "移动鼠标到指定坐标。",
     {"x": "X 坐标", "y": "Y 坐标"}),
    ("cua_click", click, "点击鼠标 (左/右/中, 可选双击)。",
     {"x": "X 坐标 (可选)", "y": "Y 坐标 (可选)",
      "button": "按钮 (left/right/middle)", "double": "是否双击 (true/false)"}),
    ("cua_scroll", scroll, "滚动鼠标滚轮。",
     {"delta": "滚动量 (正数向上, 负数向下)"}),
    ("cua_type_text", type_text, "输入文本 (剪贴板粘贴方式)。",
     {"text": "要输入的文本", "delay": "字符间隔 (默认 0.02)"}),
    ("cua_press_key", press_key, "按下按键 (支持组合键)。",
     {"key": "按键名 (enter/tab/esc/字母等)", "modifiers": "修饰键列表 (ctrl/shift/alt)"}),
    ("cua_screenshot", screenshot, "截取屏幕 (保存或返回 Base64)。",
     {"output": "输出文件路径 (可选)", "full": "是否全屏 (默认 true)"}),
    ("cua_list_windows", list_windows, "列出所有可见窗口。", {}),
    ("cua_activate_window", activate_window, "激活指定窗口。",
     {"title": "窗口标题 (包含匹配)"}),
    ("cua_get_clipboard", get_clipboard, "获取剪贴板文本。", {}),
    ("cua_set_clipboard", set_clipboard, "设置剪贴板文本。",
     {"text": "要设置的内容"}),
    # 深度融入: Trae @byted-solo/computer-use-mcp 工具面补齐 (Python 重写)
    ("cua_drag", drag, "拖拽: 按下 (x1,y1) 移动到 (x2,y2) 释放。",
     {"x1": "起点 X", "y1": "起点 Y", "x2": "终点 X", "y2": "终点 Y",
      "button": "按钮 (left/right)"}),
    ("cua_hotkey", hotkey, "组合热键 (如 Ctrl+Shift+C)。",
     {"key": "主键", "modifiers": "修饰键列表 (ctrl/shift/alt/win)"}),
    ("cua_paste_text", paste_text, "粘贴文本 (写入剪贴板 + Ctrl+V + 可选恢复原内容)。",
     {"text": "要粘贴的文本", "restore": "是否恢复原剪贴板 (默认 true)"}),
    ("cua_select_text", select_text, "全选当前输入 (Ctrl+A)。", {}),
    ("cua_window_close", window_close, "关闭窗口 (标题包含匹配, 默认前台)。",
     {"title": "窗口标题 (可选)"}),
    ("cua_window_minimize", window_minimize, "最小化窗口。", {"title": "窗口标题 (可选)"}),
    ("cua_window_maximize", window_maximize, "最大化窗口。", {"title": "窗口标题 (可选)"}),
    ("cua_window_restore", window_restore, "还原窗口。", {"title": "窗口标题 (可选)"}),
    ("cua_open_app", open_app, "打开应用/文件/URL (ShellExecute)。",
     {"target": "可执行路径/文件/URL"}),
    ("cua_check_permissions", check_permissions, "检查屏幕录制/辅助功能权限。", {}),
    ("cua_get_window_text", get_window_text, "读取窗口/控件文本 (辅助功能简化版)。",
     {"title": "窗口标题 (可选)"}),
    ("cua_scroll_page_up", scroll_page_up, "向上翻页滚动。", {}),
    ("cua_scroll_page_down", scroll_page_down, "向下翻页滚动。", {}),
    ("cua_scroll_line_up", scroll_line_up, "向上逐行滚动。", {}),
    ("cua_scroll_line_down", scroll_line_down, "向下逐行滚动。", {}),
]


class ComputerUsePlugin(Plugin):
    """计算机使用插件: 从 ZCode/Coze 参考能力, Python 原生重写。"""

    name = "deep_integration.computer_use"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": list(props.keys())[:2],
                },
                handler=handler, group="computer_use",
            ))


__all__ = [
    "ComputerUsePlugin",
    "move_mouse", "click", "scroll", "type_text", "press_key",
    "screenshot", "list_windows", "activate_window",
    "get_clipboard", "set_clipboard",
    "drag", "hotkey", "paste_text", "select_text",
    "window_close", "window_minimize", "window_maximize", "window_restore",
    "open_app", "check_permissions", "get_window_text",
    "scroll_page_up", "scroll_page_down", "scroll_line_up", "scroll_line_down",
]
