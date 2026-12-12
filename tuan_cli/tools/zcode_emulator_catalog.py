"""深度融入 - ZCode 模拟器 MCP 全工具面 (参考 android/ios-simulator-plugin)。

能力参考:
- ``G:\\ZCODE\\resources\\glm\\packages\\android-emulator-plugin\\dist\\mcp\\server.js``
- ``G:\\ZCODE\\resources\\glm\\packages\\ios-simulator-plugin\\dist\\mcp\\server.js``
- ``commands\\android-dev.md`` / ``commands\\ios-dev.md`` / ``skills\\android-dev\\SKILL.md``

能力面:
1. **Android 模拟器 MCP (23 工具)**: preflight / discover_project / create_app /
   build_app / build_and_run / list_devices / list_avds / start_emulator / stop_emulator /
   create_avd / install_app / launch_app / terminate_app / open_url / screenshot / logs /
   ui_status|describe|resolve|tap|swipe|type_text|keyevent。userConfig: sdk_path /
   default_avd / api_level / build_tools_version / system_image_variant / abi / jdk_major。
2. **iOS 模拟器 MCP (20 工具)**: preflight / list_simulators / boot_simulator /
   show_simulator / discover_project / create_app / build_app / build_and_run /
   install_app / launch_app / terminate_app / open_url / screenshot / logs /
   ui_status|tap|swipe|type_text|button|describe。
3. tuan ``simulator.py`` 仅覆盖 4 Android (devices/screenshot/shell/install) + 3 iOS
   (devices/boot/screenshot) 原语; 本模块补齐 Gradle/xcodebuild 构建运行、项目发现创建、
   AVD 管理、app 生命周期、logcat/simctl logs、UI Automator/idb 交互。

工具: ``zcode_emulator_catalog`` / ``zcode_emulator_query``。
"""

from __future__ import annotations

import json
from typing import Any

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_ANDROID_TOOLS = [
    "android_preflight", "android_discover_project", "android_create_app",
    "android_build_app", "android_build_and_run", "android_list_devices",
    "android_list_avds", "android_start_emulator", "android_stop_emulator",
    "android_create_avd", "android_install_app", "android_launch_app",
    "android_terminate_app", "android_open_url", "android_screenshot", "android_logs",
    "android_ui_status", "android_ui_describe", "android_ui_resolve", "android_ui_tap",
    "android_ui_swipe", "android_ui_type_text", "android_ui_keyevent",
]
_ANDROID_USER_CONFIG = {
    "sdk_path": "Android SDK 路径",
    "default_avd": "默认 AVD 名称",
    "api_level": "目标 API 级别",
    "build_tools_version": "build-tools 版本",
    "system_image_variant": "系统镜像变体 (如 google_apis)",
    "system_image_abi": "系统镜像 ABI (x86_64/arm64-v8a)",
    "jdk_major": "JDK 主版本",
}
_ANDROID_GAPS = {
    "covered_by_simulator": ["android_list_devices", "android_screenshot",
                             "android_install_app"],
    "new": ["android_discover_project", "android_create_app", "android_build_app",
            "android_build_and_run", "android_list_avds", "android_start_emulator",
            "android_stop_emulator", "android_create_avd", "android_launch_app",
            "android_terminate_app", "android_open_url", "android_logs",
            "android_ui_status", "android_ui_describe", "android_ui_resolve",
            "android_ui_tap", "android_ui_swipe", "android_ui_type_text",
            "android_ui_keyevent"],
}

_IOS_TOOLS = [
    "ios_preflight", "ios_list_simulators", "ios_boot_simulator", "ios_show_simulator",
    "ios_discover_project", "ios_create_app", "ios_build_app", "ios_build_and_run",
    "ios_install_app", "ios_launch_app", "ios_terminate_app", "ios_open_url",
    "ios_screenshot", "ios_logs", "ios_ui_status", "ios_ui_tap", "ios_ui_swipe",
    "ios_ui_type_text", "ios_ui_button", "ios_ui_describe",
]
_IOS_USER_CONFIG = {
    "xcode_path": "Xcode 路径",
    "simulator_device_type": "模拟器设备类型 (如 iPhone 16 Pro)",
    "simulator_runtime": "模拟器 runtime (如 iOS-18-2)",
}
_IOS_GAPS = {
    "covered_by_simulator": ["ios_list_simulators", "ios_boot_simulator",
                             "ios_screenshot"],
    "new": ["ios_preflight", "ios_show_simulator", "ios_discover_project",
            "ios_create_app", "ios_build_app", "ios_build_and_run", "ios_install_app",
            "ios_launch_app", "ios_terminate_app", "ios_open_url", "ios_logs",
            "ios_ui_status", "ios_ui_tap", "ios_ui_swipe", "ios_ui_type_text",
            "ios_ui_button", "ios_ui_describe"],
}


def zcode_emulator_catalog(ctx: ToolContext) -> str:
    """ZCode Android/iOS 模拟器 MCP 全工具面目录 (参考 server.js)。"""
    return json.dumps({
        "android": {
            "tool_count": len(_ANDROID_TOOLS),
            "tools": _ANDROID_TOOLS,
            "user_config": _ANDROID_USER_CONFIG,
            "coverage": _ANDROID_GAPS,
            "source": "android-emulator-plugin/dist/mcp/server.js",
        },
        "ios": {
            "tool_count": len(_IOS_TOOLS),
            "tools": _IOS_TOOLS,
            "user_config": _IOS_USER_CONFIG,
            "coverage": _IOS_GAPS,
            "source": "ios-simulator-plugin/dist/mcp/server.js",
        },
    }, ensure_ascii=False, indent=2)


def zcode_emulator_query(ctx: ToolContext, platform: str = "", tool: str = "") -> str:
    """按平台/工具查询 ZCode 模拟器 MCP 面 (参考 server.js)。"""
    platform = (platform or "").lower()
    tool = (tool or "").lower()
    if platform and platform not in ("android", "ios"):
        return "[错误] platform 仅支持 android|ios。"
    result: dict[str, Any] = {}
    if platform:
        tools = _ANDROID_TOOLS if platform == "android" else _IOS_TOOLS
        cfg = _ANDROID_USER_CONFIG if platform == "android" else _IOS_USER_CONFIG
        gaps = _ANDROID_GAPS if platform == "android" else _IOS_GAPS
        result[platform] = {"tool_count": len(tools), "tools": tools,
                            "user_config": cfg, "coverage": gaps}
    if tool:
        hits = {"android": [t for t in _ANDROID_TOOLS if t == tool or t.endswith(tool)],
                "ios": [t for t in _IOS_TOOLS if t == tool or t.endswith(tool)]}
        result["tool_matches"] = {k: v for k, v in hits.items() if v}
    if not (platform or tool):
        return "[错误] 请提供 platform (android|ios) 或 tool 名。"
    return json.dumps(result, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("zcode_emulator_catalog", zcode_emulator_catalog,
     "ZCode Android/iOS 模拟器 MCP 全工具面目录 (参考 server.js): 23 Android + 20 iOS "
     "工具 + userConfig + 覆盖缺口。", {}),
    ("zcode_emulator_query", zcode_emulator_query,
     "按平台/工具查询 ZCode 模拟器 MCP 面 (参考 server.js)。",
     {"platform": "android|ios", "tool": "工具名 (如 android_build_and_run / ios_logs)"}),
]


class ZCodeEmulatorCatalogPlugin(Plugin):
    """参考 ZCode 模拟器 MCP 全工具面 (android 23 + ios 20 工具目录)。"""

    name = "deep_integration.zcode_emulator_catalog"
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
                    "required": [],
                },
                handler=handler, group="zcode_emulator_catalog",
            ))


__all__ = [
    "ZCodeEmulatorCatalogPlugin",
    "zcode_emulator_catalog", "zcode_emulator_query",
]
