"""深度融入 - Coze 能力目录工具 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> main/main.js (IPC 面)
  与 renderer (功能面)。Coze 主进程暴露 ~70 个 ipcMain.handle 通道, 按能力域分组:
    runtime:* / device:*  -> coze-daemon 守护进程控制
    download:*            -> 浏览器下载管理
    localSkills:*         -> 本地技能/插件目录
    eval:*                -> 性能采样
    updater:*             -> 自动更新
    auth:* / imc:*        -> 登录会话 / 设备推送
    shell:* / system:*    -> 云盘/外部打开/设置
    app:* / window:* / theme:* / shortcut:* / tray:* / clipboard:* / dialog:* -> 系统集成
    devtools:run-bash     -> 沙箱 Bash 运行器

本模块把该能力面暴露为 tuan 工具 (纯常量目录, 无 Coze 运行时依赖):
  - coze_capability_catalog -> 完整能力目录 (分组 JSON)
  - coze_capability_group   -> 查询某个能力域的子项
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# Coze 主进程 IPC 通道 (对齐 main.js ipcMain.handle)。
_COZE_IPC: dict[str, list[str]] = {
    "runtime": ["runtime:diagnostics", "runtime:doctor", "runtime:ensure",
                "runtime:getStatus", "runtime:reset"],
    "device": ["device:connect-agent", "device:run-bridge-install-update",
               "device:set-bridge-install-update-enabled", "device:set-bridge-keep-alive-enabled"],
    "download": ["download:startDownload", "download:pauseDownload", "download:resumeDownload",
                 "download:cancelDownload", "download:saveProcessedFile",
                 "download:showSaveDialog", "download:showItemInFolder"],
    "localSkills": ["localSkills:getDirectories", "localSkills:addDirectory",
                    "localSkills:removeDirectory", "localSkills:resetDirectories"],
    "eval": ["eval:get-runner-name", "eval:run-phase", "eval:upload-lark"],
    "updater": ["updater:checkForUpdates", "updater:startDownload",
                "updater:quitAndInstall", "updater:rendererReady"],
    "auth": ["auth:verify-login-session", "auth:openLoginPopup",
             "auth:openOAuthPopup", "auth:report-flow-result"],
    "imc": ["imc:registerDevice", "imc:showNotification"],
    "shell": ["shell:openExternal", "shell:openPath", "shell:getCloudDriveEntry",
              "shell:getPendingCloudDriveNotice", "shell:clearCloudDriveNotice",
              "shell:openCloudDrive", "shell:invalidateWhitelistCache"],
    "system": ["system:openSettings", "system:openEnvConfigDirectory"],
    "app": ["app:getVersion", "app:getName", "app:getArch", "app:getPlatform",
            "app:getBuildEnv", "app:getChannel", "app:isPackaged", "app:getHostname",
            "app:getDeviceId", "app:getDiskSpace", "app:getEnvConfig", "app:setEnvConfig",
            "app:setEnvHeaders", "app:getLaunchInfo", "app:getAutoRestart",
            "app:setAutoRestart", "app:relaunch", "app:claimFirstLaunch",
            "app:getDownloadId", "app:selectDirectory", "app:setEmbeddedBrowserOpenLinks",
            "app:clearBuiltInBrowserUserSettings", "app:syncBuiltInBrowserUserSettings"],
    "window": ["window:close", "window:isMaximized"],
    "theme": ["theme:get", "theme:set"],
    "shortcut": ["shortcut:get", "shortcut:set", "shortcut:reset"],
    "clipboard": ["clipboard:readText", "clipboard:writeText"],
    "dialog": ["dialog:openDirectory", "dialog:selectAndReadDirectory", "dialog:readFileForUpload"],
    "devtools": ["devtools:run-bash", "devtools:debug-check-for-updates"],
    "tray": ["tray:updateState"],
}

# Coze 渲染层功能面 (对齐 renderer/index.144ecf357f.js 功能路由)。
_COZE_RENDERER: dict[str, str] = {
    "agent_chat": "AI 办公助手对话 (Agent/chat, 模型选择, 多模态)",
    "plugin_catalog": "插件目录与发布 (plugin-creator.publish_plugin, 本地服务)",
    "mcp_config": "三方 MCP Server 配置 (Save/GetCustomMCPConfig, agent/user 范围)",
    "space": "Coze Space 文件 (space_file_action, html-preview)",
    "office_suite": "办公/内容创作 (PPT/Excel/Word/PDF/图表/Mermaid/视频/会议转写/FIGMA)",
    "paywall": "订阅/积分墙 (subscription-paywall, 增购积分)",
    "computer_use": "计算机使用 (CUA 权限/工具)",
    "browser_runtime": "嵌入式浏览器引擎 (Playwright 语义 observe/act, 录制)",
}


def coze_capability_catalog(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze 能力目录 (参考 main.js IPC + renderer 功能面): 返回全部分组目录。"""
    ipc_groups = {g: sorted(set(ch)) for g, ch in _COZE_IPC.items()}
    ipc_total = sum(len(v) for v in ipc_groups.values())
    catalog = {
        "source": "H:\\Coze\\versions\\1.1.46\\resources\\app.asar (参考 main.js + renderer)",
        "ipc_total": ipc_total,
        "ipc_groups": ipc_groups,
        "renderer_features": _COZE_RENDERER,
    }
    return json.dumps(catalog, ensure_ascii=False, indent=2 if verbose else None)


def coze_capability_group(ctx: ToolContext, group: str = "") -> str:
    """查询 Coze 某个能力域的子项 (参考 main.js IPC 分组)。"""
    if not group:
        return json.dumps({"groups": sorted(_COZE_IPC.keys())}, ensure_ascii=False)
    if group in _COZE_IPC:
        return json.dumps({"group": group, "channels": sorted(set(_COZE_IPC[group]))},
                          ensure_ascii=False, indent=2)
    if group in _COZE_RENDERER:
        return json.dumps({"group": group, "feature": _COZE_RENDERER[group]},
                          ensure_ascii=False, indent=2)
    return json.dumps({"found": False, "group": group,
                       "known_groups": sorted(_COZE_IPC.keys())}, ensure_ascii=False)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("coze_capability_catalog", coze_capability_catalog,
     "Coze 能力目录 (参考 main.js IPC + renderer 功能面): 返回全部分组能力目录 JSON。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("coze_capability_group", coze_capability_group,
     "Coze 能力域查询 (参考 IPC 分组): 查询某能力域 (runtime/download/auth/...) 的子项。",
     {"group": "能力域名称 (如 runtime / mcp_config / download)"}),
]


class CozeCapabilityPlugin(Plugin):
    """参考 Coze 能力目录 (Python 重写)。"""

    name = "deep_integration.coze_capability"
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
                handler=handler, group="coze_capability",
            ))


__all__ = [
    "CozeCapabilityPlugin",
    "coze_capability_catalog", "coze_capability_group",
]
