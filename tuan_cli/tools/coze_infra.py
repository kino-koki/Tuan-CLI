"""深度融入 - Coze 基础设施适配 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> main/main.js
  (./src/main/file-download.ts + processed-file-save.ts + channel-reader.ts)
  与 IPC 面 download:* / localSkills:* / updater:* / app:*。

Coze 主进程的「基础设施」类 IPC 通道 (非 Agent 工具面) 包括:
  - download:* —— 下载管理 (startDownload/saveProcessedFile/cancel/pause/resume/
    showSaveDialog/showItemInFolder)
  - localSkills:* —— 本地技能/插件目录 (getDirectories/add/remove/reset)
  - updater:* —— 自动更新 (checkForUpdates/startDownload/quitAndInstall)
  - app:* —— 应用信息/环境 (getVersion/getPlatform/getEnvConfig/...)

本模块把下载任务模型、唯一路径解析、本地技能目录模型纯 Python 重写, 并把
基础设施通道目录化——供 Agent 做「下载请求校验 / 唯一路径规划 / 能力查询」,
不依赖 Coze 运行时。
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ---- 常量 (对齐 file-download.ts / processed-file-save.ts) ----
PROGRESS_THROTTLE_MS = 200
DOWNLOAD_START_TIMEOUT_MS = 10000
MAX_PROCESSED_FILE_BYTES = 50 * 1024 * 1024
# 下载物统一落到数据盘专用目录 (D:\tuan downloads), 不再用 C 盘用户 Downloads。
# storage_paths 是包外零依赖轻模块, 导入不拖慢启动。
from .. import storage_paths  # noqa: E402


def __getattr__(name: str) -> Any:
    """``DOWNLOADS_DIR`` 惰性求值 (PEP 562)。

    刻意不做成模块级常量: 首次导入时的 TUAN_HOME / TUAN_DATA_DRIVE 可能在
    配置热重载或测试里变化, 常量会把路径冻结在旧 home 上 (实测回归抓到
    ``ci.DOWNLOADS_DIR != storage_paths.downloads_dir()``)。每次访问重算,
    与下载校验里的 ``download_target()`` 始终同一真值。
    """
    if name == "DOWNLOADS_DIR":
        return storage_paths.downloads_dir()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

# ---- 基础设施通道目录 (对齐 main.js ipcMain.handle) ----
_INFRA_CHANNELS: dict[str, list[str]] = {
    "download": ["download:startDownload", "download:pauseDownload",
                 "download:resumeDownload", "download:cancelDownload",
                 "download:saveProcessedFile", "download:showSaveDialog",
                 "download:showItemInFolder", "download:progress"],
    "localSkills": ["localSkills:getDirectories", "localSkills:addDirectory",
                    "localSkills:removeDirectory", "localSkills:resetDirectories"],
    "updater": ["updater:checkForUpdates", "updater:startDownload",
                "updater:quitAndInstall", "updater:rendererReady"],
    "app": ["app:getVersion", "app:getName", "app:getArch", "app:getPlatform",
            "app:isPackaged", "app:getEnvConfig", "app:setEnvConfig",
            "app:getHostname", "app:getDiskSpace", "app:getChannel"],
    "shell": ["shell:openExternal", "shell:openPath"],
}


# ---------------------------------------------------------------- 下载模型

def validate_download_request(request: Any) -> tuple[bool, list[str], dict[str, Any]]:
    """校验 download:startDownload 请求 (参考 file-download.ts)。

    返回 (ok, errors, normalized)。normalized 含解析出的 savePath (若可推导)。
    """
    errors: list[str] = []
    if not isinstance(request, dict):
        return False, ["request 必须是对象"], {}
    task_id = request.get("taskId")
    url = request.get("url")
    file_name = request.get("fileName")
    if not isinstance(task_id, str) or not task_id:
        errors.append("taskId 必须是非空字符串")
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        errors.append("url 必须是 http(s) URL")
    if not isinstance(file_name, str) or not file_name:
        errors.append("fileName 必须是非空字符串")
    # 外部未给 savePath 时落到专用下载目录; 显式给了也要过隐私边界
    # (防止模型把文件写回 C 盘用户目录)。
    save_path = request.get("savePath")
    if save_path in (None, ""):
        target = storage_paths.download_target(file_name)
        if target is None:
            errors.append("fileName 非法或下载目录不可用")
        save_path = str(target) if target is not None else None
    else:
        ok, why = storage_paths.guard_system_drive(save_path, write=True)
        if not ok:
            errors.append(why)
    normalized = {
        "taskId": task_id,
        "url": url,
        "fileName": file_name,
        "savePath": save_path,
        "skipSaveDialog": bool(request.get("skipSaveDialog", False)),
    }
    return len(errors) == 0, errors, normalized


def resolve_unique_file_path(file_path: str) -> str:
    """参考 resolveUniqueFilePath: 冲突时追加 " (N)" 到扩展名前。"""
    p = Path(file_path)
    if not p.exists():
        return str(p)
    counter = 1
    while True:
        candidate = p.with_name(f"{p.stem} ({counter}){p.suffix}")
        if not candidate.exists():
            return str(candidate)
        counter += 1


def validate_processed_file(request: Any) -> tuple[bool, list[str]]:
    """校验 download:saveProcessedFile 请求 (参考 processed-file-save.ts)。

    data 须为 ≤50MB 的字节, savePath 非空。
    """
    errors: list[str] = []
    if not isinstance(request, dict):
        return False, ["request 必须是对象"]
    if not isinstance(request.get("taskId"), str) or not request.get("taskId"):
        errors.append("taskId 必须是非空字符串")
    if not isinstance(request.get("savePath"), str) or not request.get("savePath"):
        errors.append("savePath 必须是非空字符串")
    data = request.get("data")
    if data is None:
        errors.append("data 必须提供 (字节)")
    else:
        size = len(data) if hasattr(data, "__len__") else -1
        if size == 0:
            errors.append("data 不能为空")
        elif size > MAX_PROCESSED_FILE_BYTES:
            errors.append(f"data 超过 {MAX_PROCESSED_FILE_BYTES} 字节上限")
    return len(errors) == 0, errors


# ---------------------------------------------------------------- 工具面

def coze_infra_catalog(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze 基础设施适配目录 (参考 file-download/processed-file-save/channel-reader)。"""
    return json.dumps({
        "source": "H:\\Coze\\versions\\1.1.46\\resources\\app.asar (参考 file-download.ts 等)",
        "channel_groups": _INFRA_CHANNELS,
        "download_constants": {
            "progress_throttle_ms": PROGRESS_THROTTLE_MS,
            "start_timeout_ms": DOWNLOAD_START_TIMEOUT_MS,
            "max_processed_file_bytes": MAX_PROCESSED_FILE_BYTES,
            "downloads_dir": str(storage_paths.downloads_dir()),  # 同 __getattr__ 真值
        },
        "request_shapes": {
            "download:startDownload": {
                "taskId": "str", "url": "http(s) str", "fileName": "str",
                "savePath": "str?", "skipSaveDialog": "bool?",
            },
            "download:saveProcessedFile": {"taskId": "str", "savePath": "str",
                                           "data": "bytes (≤50MB)"},
            "localSkills:addDirectory": {"dirPath": "str"},
        },
    }, ensure_ascii=False, indent=2 if verbose else None)


def coze_download_validate(ctx: ToolContext, request: str = "{}") -> str:
    """校验 Coze download:startDownload 请求 (参考 file-download.ts): {valid, errors}。"""
    try:
        data = json.loads(request)
    except (TypeError, json.JSONDecodeError) as exc:
        return json.dumps({"valid": False, "errors": [f"JSON 解析失败: {exc}"]},
                          ensure_ascii=False, indent=2)
    ok, errors, normalized = validate_download_request(data)
    return json.dumps({"valid": ok, "errors": errors, "normalized": normalized},
                      ensure_ascii=False, indent=2)


def coze_download_unique_path(ctx: ToolContext, file_path: str = "") -> str:
    """Coze 下载唯一路径规划 (参考 resolveUniqueFilePath): 冲突时追加 " (N)"。"""
    if not file_path:
        return json.dumps({"error": "file_path 不能为空"}, ensure_ascii=False)
    return json.dumps({"file_path": file_path, "unique_path": resolve_unique_file_path(file_path)},
                      ensure_ascii=False, indent=2)


def coze_local_skills_validate(ctx: ToolContext, directories: str = "[]") -> str:
    """Coze localSkills 目录模型校验 (参考 localSkills:*): 返回目录清单。"""
    try:
        dirs = json.loads(directories)
    except (TypeError, json.JSONDecodeError) as exc:
        return json.dumps({"error": f"JSON 解析失败: {exc}"}, ensure_ascii=False)
    if not isinstance(dirs, list):
        return json.dumps({"error": "directories 必须是字符串数组"}, ensure_ascii=False)
    clean = [d for d in dirs if isinstance(d, str) and d]
    return json.dumps({"count": len(clean), "directories": clean,
                       "channels": _INFRA_CHANNELS["localSkills"]},
                      ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("coze_infra_catalog", coze_infra_catalog,
     "Coze 基础设施适配目录 (参考 file-download/localSkills/updater/app): 通道 + 请求形状。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("coze_download_validate", coze_download_validate,
     "Coze download:startDownload 请求校验 (参考 file-download.ts): taskId/url/fileName。",
     {"request": "下载请求 JSON {taskId,url,fileName,savePath?,skipSaveDialog?}"}),
    ("coze_download_unique_path", coze_download_unique_path,
     "Coze 下载唯一路径规划 (参考 resolveUniqueFilePath): 冲突时追加 \" (N)\"。",
     {"file_path": "目标文件路径"}),
    ("coze_local_skills_validate", coze_local_skills_validate,
     "Coze localSkills 目录模型校验 (参考 localSkills:*): 目录清单 + 通道面。",
     {"directories": "技能目录数组 JSON (默认 [])"}),
]


class CozeInfraPlugin(Plugin):
    """参考 Coze 基础设施适配 (Python 重写)。"""

    name = "deep_integration.coze_infra"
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
                handler=handler, group="coze_infra",
            ))


__all__ = [
    "CozeInfraPlugin",
    "validate_download_request", "resolve_unique_file_path",
    "validate_processed_file",
    "coze_infra_catalog", "coze_download_validate",
    "coze_download_unique_path", "coze_local_skills_validate",
]
