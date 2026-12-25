"""深度融入 - 文件同步工具 (Python 重写 Coze 的 coze-drive TOS 文件同步能力)。

从 Coze (H:\\Coze) 的 coze-drive (TOS 对象存储同步) 参考提取, 用 Python 原生重写:
- 本地目录同步 (增量/全量)
- 文件哈希校验 (增量同步)
- 目录对比与差异报告
- 文件监控 (watchdog 可选)
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)


def _file_hash(path: Path) -> str:
    """计算文件 SHA256 哈希 (增量同步用)。"""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def sync_directory(source: str, target: str,
                   mode: str = "mirror", dry_run: bool = False) -> str:
    """同步目录 (镜像/增量)。

    Args:
        source: 源目录
        target: 目标目录
        mode: mirror(镜像) / copy(复制, 不删除)
        dry_run: 是否预览 (不实际执行)
    """
    src = Path(source).expanduser()
    dst = Path(target).expanduser()

    if not src.exists():
        return f"[错误] 源目录不存在: {src}"
    if not src.is_dir():
        return f"[错误] 源不是目录: {src}"

    src_files = {p: _file_hash(p) for p in src.rglob("*") if p.is_file()}
    dst_files = {p: _file_hash(p) for p in dst.rglob("*") if p.is_file()} if dst.exists() else {}

    # 计算差异
    to_copy = []
    to_delete = []
    for src_path, src_hash in src_files.items():
        rel = src_path.relative_to(src)
        dst_path = dst / rel
        if not dst_path.exists() or dst_files.get(dst_path, "") != src_hash:
            to_copy.append(rel)
    if mode == "mirror":
        for dst_path in dst_files:
            rel = dst_path.relative_to(dst)
            if not (src / rel).exists():
                to_delete.append(rel)

    if dry_run:
        report = {
            "source": str(src),
            "target": str(dst),
            "mode": mode,
            "to_copy": [str(x) for x in to_copy],
            "to_delete": [str(x) for x in to_delete],
            "total_copy": len(to_copy),
            "total_delete": len(to_delete),
        }
        return json.dumps(report, ensure_ascii=False, indent=2)

    # 执行
    copied = 0
    for rel in to_copy:
        s = src / rel
        d = dst / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
        copied += 1

    deleted = 0
    for rel in to_delete:
        d = dst / rel
        try:
            d.unlink()
            deleted += 1
        except OSError:
            pass

    return (f"同步完成: 复制 {copied} 个文件, 删除 {deleted} 个文件 "
            f"({src} → {dst})")


def compare_directories(dir_a: str, dir_b: str) -> str:
    """对比两个目录, 返回差异报告。"""
    a = Path(dir_a).expanduser()
    b = Path(dir_b).expanduser()
    if not a.exists() or not b.exists():
        return "[错误] 目录不存在"

    a_files = {p.relative_to(a): _file_hash(p) for p in a.rglob("*") if p.is_file()}
    b_files = {p.relative_to(b): _file_hash(p) for p in b.rglob("*") if p.is_file()}

    only_a = sorted(set(a_files) - set(b_files))
    only_b = sorted(set(b_files) - set(a_files))
    changed = sorted(set(a_files) & set(b_files))

    # v72: result 的值混合 str/int/list, 旧推断 dict[str, object] 让
    # result["changed"].append / len(...) 全部误报; 显式写真实契约。
    result: dict[str, Any] = {
        "dir_a": str(a),
        "dir_b": str(b),
        "only_in_a": [str(x) for x in only_a],
        "only_in_b": [str(x) for x in only_b],
        "changed": [],
        "identical": len(set(a_files) & set(b_files)) - len(changed),
    }
    for f in changed:
        if a_files[f] != b_files[f]:
            result["changed"].append(str(f))

    result["summary"] = {
        "only_in_a": len(only_a),
        "only_in_b": len(only_b),
        "changed": len(result["changed"]),
        "identical": result["identical"],
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


def find_duplicate_files(directory: str, min_size: int = 1024) -> str:
    """查找重复文件 (按内容哈希)。"""
    base = Path(directory).expanduser()
    if not base.exists():
        return f"[错误] 目录不存在: {base}"

    hash_map: Dict[str, List[str]] = {}
    for p in base.rglob("*"):
        if p.is_file() and p.stat().st_size >= min_size:
            h = _file_hash(p)
            if h:
                hash_map.setdefault(h, []).append(str(p))

    duplicates = {h: paths for h, paths in hash_map.items() if len(paths) > 1}
    if not duplicates:
        return "未发现重复文件"
    return json.dumps(duplicates, ensure_ascii=False, indent=2)


def watch_directory(directory: str, event: str = "modify",
                    duration: int = 10) -> str:
    """监控目录变化 (简单轮询实现, watchdog 可选)。

    Args:
        directory: 监控目录
        event: 事件类型 (create/modify/delete)
        duration: 监控时长 (秒)
    """
    base = Path(directory).expanduser()
    if not base.exists():
        return f"[错误] 目录不存在: {base}"

    # 记录初始快照
    def snapshot():
        return {p: p.stat().st_mtime for p in base.rglob("*") if p.is_file()}

    initial = snapshot()
    changes = []
    start = time.time()
    while time.time() - start < duration:
        time.sleep(0.5)
        current = snapshot()
        for p in current:
            if p not in initial:
                changes.append(f"create: {p.relative_to(base)}")
            elif current[p] != initial[p]:
                changes.append(f"modify: {p.relative_to(base)}")
        for p in initial:
            if p not in current:
                changes.append(f"delete: {p.relative_to(base)}")
        if changes:
            break
        initial = current

    if not changes:
        return f"监控 {duration}s, 无变化"
    return "\n".join(changes[:50])


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("file_sync", sync_directory,
     "同步目录 (镜像/复制, 支持预览)。",
     {"source": "源目录", "target": "目标目录",
      "mode": "模式 (mirror/copy)", "dry_run": "预览 (true/false)"}),
    ("file_compare", compare_directories,
     "对比两个目录 (差异报告)。",
     {"dir_a": "目录 A", "dir_b": "目录 B"}),
    ("file_duplicates", find_duplicate_files,
     "查找重复文件 (内容哈希)。",
     {"directory": "搜索目录", "min_size": "最小文件大小 (默认 1024)"}),
    ("file_watch", watch_directory,
     "监控目录变化 (定时轮询)。",
     {"directory": "监控目录", "event": "事件类型", "duration": "时长 (秒)"}),
]


class FileSyncPlugin(Plugin):
    """文件同步插件: 从 Coze coze-drive TOS 同步能力, Python 原生重写。"""

    name = "deep_integration.file_sync"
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
                handler=handler, group="file_sync",
            ))


__all__ = [
    "FileSyncPlugin",
    "sync_directory", "compare_directories",
    "find_duplicate_files", "watch_directory",
]
