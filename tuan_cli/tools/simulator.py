"""深度融入 - 模拟器/设备管理工具 (Python 重写 ZCode 的 android-emulator / ios-simulator)。

从 ZCode (G:\\ZCODE) 的 android-emulator-plugin 和 ios-simulator-plugin 参考提取,
用 Python 原生重写:
- Android 模拟器管理 (ADB 封装)
- iOS 模拟器管理 (xcrun simctl 封装)
- 设备状态检查
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)


def _run(cmd: list[str], timeout: int = 30) -> tuple[int, str]:
    """执行命令并返回 (返回码, 输出)。"""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, shell=False)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except FileNotFoundError:
        return 127, f"[错误] 未找到命令: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, f"[超时] {cmd[0]} 超过 {timeout}s"
    except Exception as exc:  # noqa: BLE001
        return 1, f"[错误] {exc}"


def _find_adb() -> Optional[str]:
    """查找 adb 可执行文件。"""
    for candidate in (
        shutil.which("adb"),
        r"C:\Users\seewo\AppData\Local\Android\Sdk\platform-tools\adb.exe",
        "/usr/bin/adb", "/opt/android-sdk/platform-tools/adb",
    ):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def android_devices() -> str:
    """列出 Android 设备/模拟器。"""
    adb = _find_adb()
    if adb is None:
        return "[错误] 未找到 adb。请安装 Android SDK platform-tools。"
    code, out = _run([adb, "devices", "-l"])
    if code != 0:
        return f"[错误] adb 失败: {out.strip()}"
    return out.strip()


def android_screenshot(output: str = "android_screenshot.png") -> str:
    """截取 Android 设备屏幕。"""
    adb = _find_adb()
    if adb is None:
        return "[错误] 未找到 adb。"
    # 临时文件
    tmp = Path(output).expanduser()
    tmp.parent.mkdir(parents=True, exist_ok=True)
    code, out = _run([adb, "exec-out", "screencap", "-p"])
    if code != 0:
        return f"[错误] 截图失败: {out.strip()}"
    tmp.write_bytes(out.encode("latin-1", errors="ignore") if isinstance(out, str) else out)
    return f"截图已保存: {tmp} ({tmp.stat().st_size} bytes)"


def android_shell(command: str) -> str:
    """在 Android 设备上执行 shell 命令。"""
    adb = _find_adb()
    if adb is None:
        return "[错误] 未找到 adb。"
    code, out = _run([adb, "shell", command])
    if code != 0:
        return f"[错误] adb shell 失败: {out.strip()}"
    return out.strip()


def android_install(apk_path: str) -> str:
    """安装 APK 到 Android 设备。"""
    adb = _find_adb()
    if adb is None:
        return "[错误] 未找到 adb。"
    path = Path(apk_path).expanduser()
    if not path.exists():
        return f"[错误] APK 不存在: {path}"
    code, out = _run([adb, "install", "-r", str(path)], timeout=120)
    if code != 0:
        return f"[错误] 安装失败: {out.strip()}"
    return "安装成功"


def ios_devices() -> str:
    """列出 iOS 模拟器 (macOS only)。"""
    if os.name != "posix":
        return "[错误] 仅支持 macOS 的 iOS 模拟器"
    simctl = shutil.which("xcrun")
    if simctl is None:
        return "[错误] 未找到 xcrun (需要 macOS + Xcode)"
    code, out = _run([simctl, "simctl", "list", "devices"])
    if code != 0:
        return f"[错误] simctl 失败: {out.strip()}"
    return out.strip()


def ios_boot(device_name: str) -> str:
    """启动 iOS 模拟器 (macOS only)。"""
    if os.name != "posix":
        return "[错误] 仅支持 macOS 的 iOS 模拟器"
    simctl = shutil.which("xcrun")
    if simctl is None:
        return "[错误] 未找到 xcrun"
    code, out = _run([simctl, "simctl", "boot", device_name], timeout=60)
    if code != 0 and "already booted" not in out.lower():
        return f"[错误] 启动失败: {out.strip()}"
    return f"iOS 模拟器已启动: {device_name}"


def ios_screenshot(output: str = "ios_screenshot.png") -> str:
    """截取 iOS 模拟器屏幕 (macOS only)。"""
    if os.name != "posix":
        return "[错误] 仅支持 macOS 的 iOS 模拟器"
    simctl = shutil.which("xcrun")
    if simctl is None:
        return "[错误] 未找到 xcrun"
    tmp = Path(output).expanduser()
    tmp.parent.mkdir(parents=True, exist_ok=True)
    code, out = _run([simctl, "simctl", "io", "booted", "screenshot", str(tmp)], timeout=30)
    if code != 0:
        return f"[错误] 截图失败: {out.strip()}"
    return f"截图已保存: {tmp} ({tmp.stat().st_size} bytes)"


def device_status() -> str:
    """检查所有设备状态。"""
    report: dict[str, dict[str, Any]] = {"android": {}, "ios": {}}

    adb = _find_adb()
    if adb:
        code, out = _run([adb, "devices"])
        report["android"]["available"] = code == 0
        report["android"]["output"] = out.strip()[:500]
    else:
        report["android"]["available"] = False
        report["android"]["output"] = "adb 未找到"

    if os.name == "posix":
        simctl = shutil.which("xcrun")
        if simctl:
            code, out = _run([simctl, "simctl", "list", "devices", "booted"])
            report["ios"]["available"] = code == 0
            report["ios"]["output"] = out.strip()[:500]
        else:
            report["ios"]["available"] = False
            report["ios"]["output"] = "xcrun 未找到"
    else:
        report["ios"]["available"] = False
        report["ios"]["output"] = "Windows 不支持 iOS 模拟器"

    return json.dumps(report, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("android_devices", android_devices,
     "列出 Android 设备/模拟器 (ADB)。", {}),
    ("android_screenshot", android_screenshot,
     "截取 Android 设备屏幕。", {"output": "输出路径"}),
    ("android_shell", android_shell,
     "在 Android 设备上执行 shell 命令。", {"command": "shell 命令"}),
    ("android_install", android_install,
     "安装 APK 到 Android 设备。", {"apk_path": "APK 文件路径"}),
    ("ios_devices", ios_devices,
     "列出 iOS 模拟器 (macOS only)。", {}),
    ("ios_boot", ios_boot,
     "启动 iOS 模拟器 (macOS only)。", {"device_name": "模拟器名称"}),
    ("ios_screenshot", ios_screenshot,
     "截取 iOS 模拟器屏幕 (macOS only)。", {"output": "输出路径"}),
    ("device_status", device_status,
     "检查所有设备状态。", {}),
]


class SimulatorPlugin(Plugin):
    """模拟器/设备管理插件: 从 ZCode android-emulator / ios-simulator 参考能力。"""

    name = "deep_integration.simulator"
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
                    "required": list(props.keys())[:1],
                },
                handler=handler, group="simulator",
            ))


__all__ = [
    "SimulatorPlugin",
    "android_devices", "android_screenshot", "android_shell", "android_install",
    "ios_devices", "ios_boot", "ios_screenshot", "device_status",
]
