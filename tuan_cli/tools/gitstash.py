"""深度融入第五轮 - CodeArts Agent 单文件 stash 操作 (参考 arturock.gitstash)。

能力参考: ``F:\\CodeArts Agent\\resources\\app\\extensions\\arturock.gitstash\\
dist\\extension.js`` (v1.x, git stash 单文件恢复)。

能力面 (真实 git 子进程委派, 参数数组不经 shell):
1. **单文件 stash 恢复**: ``git checkout stash@{N} <file>`` (apply 单个被 stash 文件)
   与 ``git checkout stash@{N}^3 <file>`` (restore 单个 stash 文件; ``^3`` 为第三父提交)。
2. **stash 目录**: ``git stash list`` (解析 ``stash@{N}`` 条目) + ``git show --stat``。
3. **通用操作**: ``git stash push`` / ``stash pop`` / ``stash apply`` / ``stash drop`` /
   ``stash branch`` / ``stash clear``。
4. **命令面目录**: 21 个 gitstash.* 命令 (explorer/diff/clipboard)。

工具: ``gitstash_catalog`` / ``gitstash_list`` / ``gitstash_apply_file`` /
``gitstash_restore_file`` / ``gitstash_op``。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_MAX_OUTPUT = 6000

# 参考 extension.js: 21 个命令 + stash 命令集
_GITSTASH_COMMANDS = [
    "gitstash.explorer.toggle", "gitstash.explorer.refresh",
    "gitstash.stash", "gitstash.clear", "gitstash.openDir",
    "gitstash.pop", "gitstash.apply", "gitstash.drop", "gitstash.branch",
    "gitstash.diffChangesCurrent", "gitstash.diffCurrentChanges",
    "gitstash.diffSourceCurrent", "gitstash.diffCurrentSource",
    "gitstash.applySingle", "gitstash.createSingle", "gitstash.openCurrent",
    "gitstash.stashSelected", "gitstash.clipboardRepositoryPath",
    "gitstash.clipboardStashMessage", "gitstash.clipboardFilePath",
    "gitstash.clipboardInfo",
]
_STASH_COMMANDS = ["push", "pop", "apply", "drop", "branch", "clear", "list", "show"]

# 参考 stash@{N} 条目正则 (git stash list 输出)
_STASH_ENTRY_RE = re.compile(r"^stash@\{(\d+)\}:\s*(?:On\s+[^:]+:\s*)?(.*)$")


def _git() -> Optional[str]:
    return shutil.which("git")


def _run(cwd: str, args: list[str], timeout: float = 60.0) -> tuple[int, str]:
    git = _git()
    if not git:
        return 1, "[错误] 未找到 git 可执行 (PATH)。"
    try:
        proc = subprocess.run(
            [git] + args, cwd=cwd, capture_output=True, text=True,
            timeout=max(5, min(timeout, 300)), encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return 124, f"[超时] git {args[0]} 执行超过 {timeout}s"
    except OSError as exc:
        return 1, f"[错误] 无法启动 git: {exc}"
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def gitstash_catalog(ctx: ToolContext) -> str:
    """gitstash 命令面目录 (参考 extension.js: 21 命令 + stash 操作集)。"""
    return json.dumps({
        "commands": _GITSTASH_COMMANDS,
        "stash_ops": _STASH_COMMANDS,
        "single_file": {
            "apply": "git checkout stash@{N} <file> (apply 单个被 stash 文件)",
            "restore": "git checkout stash@{N}^3 <file> (restore 单个 stash 文件, ^3=第三父)",
        },
        "source": "arturock.gitstash (dist/extension.js)",
    }, ensure_ascii=False, indent=2)


def gitstash_list(ctx: ToolContext, repo: str = "", timeout: float = 60.0) -> str:
    """列出 git stash 目录 (git stash list + show --stat)。"""
    if not repo:
        return "[错误] 请提供 repo 仓库路径。"
    code, out = _run(repo, ["stash", "list"], timeout=timeout)
    if code != 0:
        return out[:_MAX_OUTPUT] or f"[退出码 {code}]"
    entries: list[dict[str, object]] = []
    for line in out.splitlines():
        m = _STASH_ENTRY_RE.match(line)
        if m:
            entries.append({"index": int(m.group(1)), "message": m.group(2).strip()})
    return json.dumps({
        "repo": repo,
        "stash_count": len(entries),
        "entries": entries,
        "stash_ops": _STASH_COMMANDS,
    }, ensure_ascii=False, indent=2)


def gitstash_apply_file(ctx: ToolContext, repo: str = "", index: str = "0",
                        file_path: str = "", timeout: float = 60.0) -> str:
    """恢复单个被 stash 的文件 (git checkout stash@{N} <file>)。"""
    if not repo or not file_path:
        return "[错误] 请提供 repo 仓库路径与 file_path。"
    code, out = _run(repo, ["checkout", f"stash@{{{index}}}", file_path], timeout=timeout)
    return out[:_MAX_OUTPUT] or (f"[完成] 已应用 stash@{index} 的 {file_path}" if code == 0
                                 else f"[退出码 {code}]")


def gitstash_restore_file(ctx: ToolContext, repo: str = "", index: str = "0",
                          file_path: str = "", timeout: float = 60.0) -> str:
    """从 stash 恢复单个文件 (git checkout stash@{N}^3 <file>, 第三父提交)。"""
    if not repo or not file_path:
        return "[错误] 请提供 repo 仓库路径与 file_path。"
    code, out = _run(repo, ["checkout", f"stash@{{{index}}}^3", file_path], timeout=timeout)
    return out[:_MAX_OUTPUT] or (f"[完成] 已从 stash@{index}^3 恢复 {file_path}" if code == 0
                                 else f"[退出码 {code}]")


def gitstash_op(ctx: ToolContext, repo: str = "", op: str = "list", args: str = "",
                timeout: float = 60.0) -> str:
    """执行通用 stash 操作 (push/pop/apply/drop/branch/clear/list/show)。"""
    if not repo:
        return "[错误] 请提供 repo 仓库路径。"
    op = (op or "").lower()
    if op not in _STASH_COMMANDS:
        return f"[错误] 不支持的 op '{op}' ({', '.join(_STASH_COMMANDS)})。"
    extra = [a for a in (args or "").split() if a]
    code, out = _run(repo, ["stash", op] + extra, timeout=timeout)
    return out[:_MAX_OUTPUT] or (f"[完成] git stash {op}" if code == 0 else f"[退出码 {code}]")


_TOOL_SPECS = [
    ("gitstash_catalog", gitstash_catalog,
     "gitstash 命令面目录 (参考 arturock.gitstash): 21 命令 + 单文件 stash 恢复语义。", {}),
    ("gitstash_list", gitstash_list,
     "列出 git stash 目录 (git stash list + 条目解析)。",
     {"repo": "仓库路径", "timeout": "超时秒数 (默认 60)"}),
    ("gitstash_apply_file", gitstash_apply_file,
     "恢复单个被 stash 的文件 (git checkout stash@{N} <file>)。",
     {"repo": "仓库路径", "index": "stash 索引 (默认 0)", "file_path": "要恢复的文件路径",
      "timeout": "超时秒数 (默认 60)"}),
    ("gitstash_restore_file", gitstash_restore_file,
     "从 stash 恢复单个文件 (git checkout stash@{N}^3 <file>, 第三父提交)。",
     {"repo": "仓库路径", "index": "stash 索引 (默认 0)", "file_path": "要恢复的文件路径",
      "timeout": "超时秒数 (默认 60)"}),
    ("gitstash_op", gitstash_op,
     "执行通用 stash 操作 (push/pop/apply/drop/branch/clear/list/show)。",
     {"repo": "仓库路径", "op": "push|pop|apply|drop|branch|clear|list|show",
      "args": "附加参数", "timeout": "超时秒数 (默认 60)"}),
]


class GitstashPlugin(Plugin):
    """参考 CodeArts arturock.gitstash (单文件 stash 恢复 + stash 目录)。"""

    name = "deep_integration.gitstash"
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
                handler=handler, group="gitstash",
                dangerous=(tool_name in ("gitstash_apply_file", "gitstash_restore_file",
                                         "gitstash_op")),
            ))


__all__ = [
    "GitstashPlugin",
    "gitstash_catalog", "gitstash_list", "gitstash_apply_file",
    "gitstash_restore_file", "gitstash_op",
]
