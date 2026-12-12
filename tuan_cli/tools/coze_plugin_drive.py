"""深度融入第五轮 - Coze Desktop Plugin Drive (参考 src/main/plugin-drive)。

能力参考: ``.decompiler/src/coze/main/main.js``
- L46573: ``DESKTOP_PLUGIN_DRIVE_CHANNELS`` (15 通道)
- L97775: service 限制 (MAX_LIST_DEPTH=32, DEFAULT_SEARCH_LIMIT=50, MAX_SEARCH_LIMIT=200)
- L66606: ``toCanonicalAbsolutePath`` / ``toCanonicalRelativePath`` path-guard
- L2211073: DTO (file node / dir node)
- L2213633: preview-protocol (HTTP Range 解析)

能力面:
1. **15 通道目录**: pluginDrive:ensureWorkspace / getCapabilities /
   resolveAgentFilePath / listEntries / openLocalPath / listLocalApplications /
   openLocalPathWithApp / createDirectory / writeFile / readFile / getUrl /
   downloadFile / copyFile / searchFiles / renameEntry / deleteEntry。
2. **path-guard 复刻**: 拒绝 NUL/``\\``/``//``/结尾斜杠/``.``/``..`` 段; 隐藏
   ``.coze-drive`` 元数据目录; 跳过符号链接。
3. **真实文件操作** (工作区根内): list / read / write / mkdir / rename / delete /
   search (带限制), 全部经 path-guard 与根目录约束。

工具: ``coze_plugin_drive_catalog`` / ``plugin_drive_list`` / ``plugin_drive_read`` /
``plugin_drive_write`` / ``plugin_drive_mkdir`` / ``plugin_drive_rename`` /
``plugin_drive_delete`` / ``plugin_drive_search`` / ``plugin_drive_resolve``。
"""

from __future__ import annotations

import base64
import fnmatch
import json
import os
import shutil
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

# 参考 DESKTOP_PLUGIN_DRIVE_CHANNELS (15)
_DRIVE_CHANNELS = [
    "pluginDrive:ensureWorkspace", "pluginDrive:getCapabilities",
    "pluginDrive:resolveAgentFilePath", "pluginDrive:listEntries",
    "pluginDrive:openLocalPath", "pluginDrive:listLocalApplications",
    "pluginDrive:openLocalPathWithApp", "pluginDrive:createDirectory",
    "pluginDrive:writeFile", "pluginDrive:readFile", "pluginDrive:getUrl",
    "pluginDrive:downloadFile", "pluginDrive:copyFile", "pluginDrive:searchFiles",
    "pluginDrive:renameEntry", "pluginDrive:deleteEntry",
]

# 参考 service 限制
_LIMITS = {
    "MAX_LIST_DEPTH": 32,
    "DEFAULT_SEARCH_LIMIT": 50,
    "MAX_SEARCH_LIMIT": 200,
    "BASE64_BLOCK_LENGTH": 4,
    "METADATA_DIRECTORY": ".coze-drive",
}

# 参考错误码
_ERRORS = {
    "DRIVE_OPERATION_FAILED": "操作失败 ({operation}, upstreamCode)",
    "DRIVE_INVALID_PATH": "非法路径 (path-guard 拒绝)",
}

# 参考 preview-protocol Range 解析
_RANGE_PATTERN = "bytes=(\\d*)-(\\d*)"


def _canonical_relative(rel: str) -> Optional[str]:
    """复刻 toCanonicalRelativePath: 拒绝 ``./`` / ``.`` / 结尾斜杠 / ``..``。"""
    if not rel:
        return None
    if rel.startswith("./") or rel == ".":
        return None
    if rel.endswith("/") or "//" in rel or "\\" in rel or "\0" in rel:
        return None
    if rel.startswith("/"):
        return None
    segments = rel.split("/")
    if any(s in ("", ".", "..") for s in segments):
        return None
    return rel


def _resolve_root(ctx: ToolContext) -> Path:
    """workspace 根 (默认 ``<workspace>/.tuan/plugin-drive``, 不存在则创建)。"""
    root = Path(ctx.workspace) / ".tuan" / "plugin-drive"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _guard(root: Path, rel: str) -> Path:
    """经 path-guard 解析并约束到 root 内 (越界抛 ValueError)。"""
    canonical = _canonical_relative(rel)
    if canonical is None:
        raise ValueError("DRIVE_INVALID_PATH")
    target = (root / canonical).resolve()
    real_root = root.resolve()
    if target != real_root and real_root not in target.parents:
        raise ValueError("DRIVE_INVALID_PATH")
    return target


def _entry(root: Path, p: Path) -> dict[str, Any]:
    """构造 DTO file/dir node (参考 L2211073)。"""
    rel = str(p.relative_to(root)).replace("\\", "/")
    if p.is_dir() and not p.is_symlink():
        return {"name": p.name, "path": rel, "file_path": rel, "is_dir": True}
    return {"file_name": p.name, "file_path": rel, "file_uri": f"file://{p}",
            "size": p.stat().st_size, "mime_type": "text/plain"}


def coze_plugin_drive_catalog(ctx: ToolContext) -> str:
    """Coze Desktop Plugin Drive 能力面目录 (参考 15 通道 + 限制 + 错误码)。"""
    return json.dumps({
        "channels": _DRIVE_CHANNELS,
        "channel_count": len(_DRIVE_CHANNELS),
        "limits": _LIMITS,
        "errors": _ERRORS,
        "preview_range_pattern": _RANGE_PATTERN,
        "metadata_directory": _LIMITS["METADATA_DIRECTORY"],
        "source": "main.js (src/main/plugin-drive/*)",
    }, ensure_ascii=False, indent=2)


def plugin_drive_resolve(ctx: ToolContext, path: str = "") -> str:
    """经 path-guard 解析相对路径 (参考 toCanonicalRelativePath)。"""
    if not path:
        return "[错误] 请提供 path。"
    root = _resolve_root(ctx)
    try:
        target = _guard(root, path)
    except ValueError:
        return json.dumps({"path": path, "valid": False,
                           "error": "DRIVE_INVALID_PATH"}, ensure_ascii=False, indent=2)
    return json.dumps({
        "path": path, "valid": True,
        "canonical": str(target),
        "exists": target.exists(), "is_dir": target.is_dir(),
    }, ensure_ascii=False, indent=2)


def plugin_drive_list(ctx: ToolContext, rel: str = "", depth: int = 1) -> str:
    """列出工作区条目 (参考 listEntries, 隐藏 .coze-drive, 跳过符号链接)。"""
    root = _resolve_root(ctx)
    depth = max(1, min(int(depth or 1), _LIMITS["MAX_LIST_DEPTH"]))
    base = root if not rel else _guard(root, rel)
    entries: list[dict[str, Any]] = []
    for p in sorted(base.iterdir()):
        if p.name == _LIMITS["METADATA_DIRECTORY"] or p.is_symlink():
            continue
        entries.append(_entry(root, p))
        if p.is_dir() and depth > 1:
            for sub in sorted(p.iterdir()):
                if sub.is_symlink() or sub.name == _LIMITS["METADATA_DIRECTORY"]:
                    continue
                entries.append(_entry(root, sub))
    return json.dumps({"base": str(base), "count": len(entries),
                       "entries": entries}, ensure_ascii=False, indent=2)


def plugin_drive_read(ctx: ToolContext, path: str = "") -> str:
    """读取工作区文件 (参考 readFile, ArrayBuffer 语义 → base64)。"""
    if not path:
        return "[错误] 请提供 path。"
    root = _resolve_root(ctx)
    try:
        target = _guard(root, path)
    except ValueError:
        return json.dumps({"path": path, "error": "DRIVE_INVALID_PATH"},
                          ensure_ascii=False)
    if not target.exists() or target.is_dir():
        return json.dumps({"path": path, "error": "DRIVE_OPERATION_FAILED",
                           "detail": "文件不存在"}, ensure_ascii=False)
    data = target.read_bytes()
    # 参考 BASE64_BLOCK_LENGTH=4: 线上按 4 字符分块传输, 这里整体 base64 编码
    b64 = base64.b64encode(data).decode("ascii")
    return json.dumps({"path": path, "size": len(data), "content_base64": b64},
                      ensure_ascii=False, indent=2)


def plugin_drive_write(ctx: ToolContext, path: str = "", content: str = "") -> str:
    """写入工作区文件 (参考 writeFile, 自动建父目录)。"""
    if not path:
        return "[错误] 请提供 path。"
    root = _resolve_root(ctx)
    try:
        target = _guard(root, path)
    except ValueError:
        return json.dumps({"path": path, "error": "DRIVE_INVALID_PATH"},
                          ensure_ascii=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content or "", encoding="utf-8")
    return json.dumps({"path": path, "written_bytes": len((content or "").encode()),
                       "canonical": str(target)}, ensure_ascii=False, indent=2)


def plugin_drive_mkdir(ctx: ToolContext, path: str = "") -> str:
    """创建目录 (参考 createDirectory)。"""
    if not path:
        return "[错误] 请提供 path。"
    root = _resolve_root(ctx)
    try:
        target = _guard(root, path)
    except ValueError:
        return json.dumps({"path": path, "error": "DRIVE_INVALID_PATH"},
                          ensure_ascii=False)
    target.mkdir(parents=True, exist_ok=True)
    return json.dumps({"path": path, "canonical": str(target), "is_dir": True},
                      ensure_ascii=False, indent=2)


def plugin_drive_rename(ctx: ToolContext, src: str = "", dst: str = "") -> str:
    """重命名/移动 (参考 renameEntry)。"""
    if not src or not dst:
        return "[错误] 请提供 src 与 dst。"
    root = _resolve_root(ctx)
    try:
        s = _guard(root, src)
        d = _guard(root, dst)
    except ValueError:
        return json.dumps({"error": "DRIVE_INVALID_PATH"}, ensure_ascii=False)
    if not s.exists():
        return json.dumps({"error": "DRIVE_OPERATION_FAILED",
                           "detail": "源不存在"}, ensure_ascii=False)
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(s), str(d))
    return json.dumps({"from": src, "to": dst, "ok": True}, ensure_ascii=False, indent=2)


def plugin_drive_delete(ctx: ToolContext, path: str = "") -> str:
    """删除 (参考 deleteEntry)。"""
    if not path:
        return "[错误] 请提供 path。"
    root = _resolve_root(ctx)
    try:
        target = _guard(root, path)
    except ValueError:
        return json.dumps({"path": path, "error": "DRIVE_INVALID_PATH"},
                          ensure_ascii=False)
    if not target.exists():
        return json.dumps({"path": path, "error": "DRIVE_OPERATION_FAILED",
                           "detail": "不存在"}, ensure_ascii=False)
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)
    else:
        target.unlink()
    return json.dumps({"path": path, "deleted": True}, ensure_ascii=False, indent=2)


def plugin_drive_search(ctx: ToolContext, pattern: str = "*", limit: int = 0) -> str:
    """按 glob 搜索文件 (参考 searchFiles, DEFAULT 50 / MAX 200)。"""
    root = _resolve_root(ctx)
    if limit <= 0:
        limit = _LIMITS["DEFAULT_SEARCH_LIMIT"]
    limit = max(1, min(int(limit), _LIMITS["MAX_SEARCH_LIMIT"]))
    hits: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d != _LIMITS["METADATA_DIRECTORY"]
                       and not (root / d).is_symlink()]
        for fn in filenames:
            if fnmatch.fnmatch(fn, pattern or "*"):
                p = Path(dirpath) / fn
                if p.is_symlink():
                    continue
                hits.append(_entry(root, p))
                if len(hits) >= limit:
                    break
        if len(hits) >= limit:
            break
    return json.dumps({"pattern": pattern, "limit": limit,
                       "matched": len(hits), "hits": hits},
                      ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("coze_plugin_drive_catalog", coze_plugin_drive_catalog,
     "Coze Desktop Plugin Drive 能力面目录 (参考 15 通道 + 限制 + 错误码)。", {}),
    ("plugin_drive_resolve", plugin_drive_resolve,
     "经 path-guard 解析工作区相对路径 (参考 toCanonicalRelativePath)。",
     {"path": "相对路径"}),
    ("plugin_drive_list", plugin_drive_list,
     "列出工作区条目 (参考 listEntries, 隐藏 .coze-drive, 跳过符号链接)。",
     {"rel": "子目录相对路径", "depth": "列出深度 (默认 1)"}),
    ("plugin_drive_read", plugin_drive_read,
     "读取工作区文件 (参考 readFile, 返回 base64)。", {"path": "相对路径"}),
    ("plugin_drive_write", plugin_drive_write,
     "写入工作区文件 (参考 writeFile, 自动建父目录)。",
     {"path": "相对路径", "content": "文件内容"}),
    ("plugin_drive_mkdir", plugin_drive_mkdir,
     "创建目录 (参考 createDirectory)。", {"path": "目录相对路径"}),
    ("plugin_drive_rename", plugin_drive_rename,
     "重命名/移动 (参考 renameEntry)。", {"src": "源相对路径", "dst": "目标相对路径"}),
    ("plugin_drive_delete", plugin_drive_delete,
     "删除文件或目录 (参考 deleteEntry)。", {"path": "相对路径"}),
    ("plugin_drive_search", plugin_drive_search,
     "按 glob 搜索文件 (参考 searchFiles, 默认 50 上限 200)。",
     {"pattern": "glob 模式 (默认 *)", "limit": "返回上限 (默认 50)"}),
]


class CozePluginDrivePlugin(Plugin):
    """参考 Coze Desktop Plugin Drive (插件工作区可信 CRUD + path-guard)。"""

    name = "deep_integration.coze_plugin_drive"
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
                handler=handler, group="coze_plugin_drive",
                dangerous=(tool_name in ("plugin_drive_write", "plugin_drive_rename",
                                         "plugin_drive_delete")),
            ))


__all__ = [
    "CozePluginDrivePlugin",
    "coze_plugin_drive_catalog", "plugin_drive_resolve", "plugin_drive_list",
    "plugin_drive_read", "plugin_drive_write", "plugin_drive_mkdir",
    "plugin_drive_rename", "plugin_drive_delete", "plugin_drive_search",
]
