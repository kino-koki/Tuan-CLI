"""深度融入 - Trae git-ai 运行时 CLI (参考 git-ai.git-ai-vscode)。

能力参考: ``F:\\Trae CN\\resources\\app\\extensions\\git-ai.git-ai-vscode\\out\\``
(``daemon-supervisor.js`` / ``git-ai-runtime-service.js`` / ``repo-health.js`` /
``utils/runtime-download-config.js``) 与 ``byted-icube.trae-tob-git-ai-vscode\\out\\``
(``runtime/git-ai-cli.js`` / ``daemon/control-client.js`` / ``vcs/svn-ai-cli.js`` /
``runtime/datafinder-runtime-config.js`` / ``reporting/reporting-service.js``)。

能力面:
1. **git-ai 托管二进制** (git-ai.exe, 6 platform target 动态下载, MIN 1.5.2)::
     git-ai --version
     git-ai checkpoint <trae|known_human|ai_tab> --hook-input stdin   (AI 逐行归属)
     git-ai daemon status|start|stop|restart --repo <path>
     git-ai bg bootstrap-sync --ingestion=file-watch --client-id --client-type --repo
2. **控制套接字 JSON-RPC** (daemon/control-client.js): ping / daemon.status /
   client.heartbeat / client.unregister / datafinder.config_sync /
   contribution_reporting.snapshot|list|detail|retry。
3. **trae-tob 变体**: VCS 扩展到 SVN (daemon bootstrap-sync --working-copy
   --commit-settlement=post-tool) + datafinder 配置/上报 + contribution reporting。
4. Repo 健康 markdown 报告 (repo-health.js) + blame 归属 (gitai.blameMode)。

工具: ``git_ai_status`` / ``git_ai_checkpoint`` / ``git_ai_daemon`` /
``git_ai_control_socket_catalog`` / ``git_ai_cli``。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_MAX_OUTPUT = 6000
_MIN_VERSION = "1.5.2"

# 参考 runtime-download-config.js RUNTIME_TARGETS (6)
_RUNTIME_TARGETS = ["linux-arm64", "linux-x64", "macos-arm64", "macos-x64",
                    "windows-arm64", "windows-x64"]

# 参考 control-client.js JSON-RPC method (9)
_CONTROL_SOCKET_METHODS = [
    "ping", "daemon.status", "client.heartbeat", "client.unregister",
    "datafinder.config_sync",
    "contribution_reporting.snapshot", "contribution_reporting.list",
    "contribution_reporting.detail", "contribution_reporting.retry",
]

# 参考 CLI 面 (daemon-supervisor.js / git-ai-cli.js)
_GIT_AI_CLI = {
    "binary": "git-ai.exe",
    "min_version": _MIN_VERSION,
    "runtime_targets": _RUNTIME_TARGETS,
    "checkpoint_sources": ["trae", "known_human", "ai_tab"],
    "checkpoint": "git-ai checkpoint <source> --hook-input stdin",
    "daemon": "git-ai daemon status|start|stop|restart --repo <path>",
    "bg": "git-ai bg bootstrap-sync --ingestion=file-watch --client-id --client-type --repo",
    "control_socket": _CONTROL_SOCKET_METHODS,
    "variants": {
        "git-ai": {"vcs": ["git"], "home": "~/.git-ai"},
        "trae-tob": {"vcs": ["git", "svn"], "home": "~/.git-ai-tob",
                     "extra": ["datafinder", "contribution_reporting"],
                     "socket": "tob-git-ai-d-<digest>/control.sock"},
    },
}


def _git_ai_exe() -> Optional[Path]:
    env = os.environ.get("GIT_AI_DEV_BINARY_PATH") or os.environ.get("TUAN_GIT_AI")
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    found = shutil.which("git-ai")
    return Path(found) if found else None


def _run(args: list[str], timeout: float = 60.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=max(5, min(timeout, 300)),
            encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return 124, f"[超时] git-ai 执行超过 {timeout}s"
    except OSError as exc:
        return 1, f"[错误] 无法启动 git-ai: {exc}"
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def git_ai_status(ctx: ToolContext) -> str:
    """git-ai 运行时状态 (探测 git-ai.exe + 版本)。"""
    exe = _git_ai_exe()
    if not exe:
        return json.dumps({"available": False, "hint": "git-ai.exe 未安装 (运行时下载; 设置 "
                            "TUAN_GIT_AI 或 GIT_AI_DEV_BINARY_PATH)"}, ensure_ascii=False)
    code, ver = _run([str(exe), "--version"], timeout=20)
    return json.dumps({"available": True, "executable": str(exe),
                       "version": ver[:100], "min_version": _MIN_VERSION,
                       "exit_code": code}, ensure_ascii=False)


def git_ai_checkpoint(ctx: ToolContext, source: str = "ai_tab", input_text: str = "",
                      timeout: float = 60.0) -> str:
    """AI 生成代码逐行归属 (git-ai checkpoint <source> --hook-input stdin)。"""
    exe = _git_ai_exe()
    if not exe:
        return "[不可用] git-ai.exe 未安装 (设置 TUAN_GIT_AI / GIT_AI_DEV_BINARY_PATH)。"
    if source not in _GIT_AI_CLI["checkpoint_sources"]:
        return (f"[错误] 不支持的 source '{source}' "
                f"({', '.join(_GIT_AI_CLI['checkpoint_sources'])})。")
    try:
        proc = subprocess.run(
            [str(exe), "checkpoint", source, "--hook-input", "stdin"],
            input=input_text, capture_output=True, text=True,
            timeout=max(5, min(timeout, 300)), encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return f"[超时] git-ai checkpoint 执行超过 {timeout}s"
    except OSError as exc:
        return f"[错误] 无法启动 git-ai: {exc}"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return out[:_MAX_OUTPUT] or f"(无输出, 退出码 {proc.returncode})"


def git_ai_daemon(ctx: ToolContext, action: str = "status", repo: str = "",
                  timeout: float = 60.0) -> str:
    """git-ai 守护进程控制 (daemon status|start|stop|restart --repo)。"""
    exe = _git_ai_exe()
    if not exe:
        return "[不可用] git-ai.exe 未安装 (设置 TUAN_GIT_AI / GIT_AI_DEV_BINARY_PATH)。"
    action = action.lower()
    if action not in ("status", "start", "stop", "restart"):
        return f"[错误] 不支持的 action '{action}' (status|start|stop|restart)。"
    args = [str(exe), "daemon", action]
    if repo:
        args += ["--repo", repo]
    code, out = _run(args, timeout=timeout)
    return out[:_MAX_OUTPUT] or (f"[退出码 {code}]" if code else "")


def git_ai_control_socket_catalog(ctx: ToolContext) -> str:
    """git-ai 控制套接字 JSON-RPC 协议目录 (参考 control-client.js)。"""
    return json.dumps(_GIT_AI_CLI["control_socket"], ensure_ascii=False, indent=2)


def git_ai_cli(ctx: ToolContext) -> str:
    """git-ai CLI + 变体面目录 (参考 runtime-download-config / control-client / svn-ai-cli)。"""
    return json.dumps(_GIT_AI_CLI, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("git_ai_status", git_ai_status,
     "git-ai 运行时状态 (参考 git-ai.git-ai-vscode): 探测二进制 + 版本。", {}),
    ("git_ai_checkpoint", git_ai_checkpoint,
     "AI 生成代码逐行归属 (git-ai checkpoint <trae|known_human|ai_tab> --hook-input stdin)。",
     {"source": "trae|known_human|ai_tab", "input_text": "要归属的代码文本",
      "timeout": "超时秒数 (默认 60)"}),
    ("git_ai_daemon", git_ai_daemon,
     "git-ai 守护进程控制 (daemon status|start|stop|restart --repo)。",
     {"action": "status|start|stop|restart", "repo": "可选仓库路径",
      "timeout": "超时秒数 (默认 60)"}),
    ("git_ai_control_socket_catalog", git_ai_control_socket_catalog,
     "git-ai 控制套接字 JSON-RPC 协议目录 (参考 control-client.js): 9 方法。", {}),
    ("git_ai_cli", git_ai_cli,
     "git-ai CLI + trae-tob 变体面目录 (参考 runtime-download-config + svn-ai-cli)。", {}),
]


class TraeGitAiPlugin(Plugin):
    """参考 Trae git-ai 运行时 CLI + 控制套接字协议 (AI 归属/checkpoint/daemon)。"""

    name = "deep_integration.trae_git_ai"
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
                handler=handler, group="trae_git_ai",
            ))


__all__ = [
    "TraeGitAiPlugin",
    "git_ai_status", "git_ai_checkpoint", "git_ai_daemon",
    "git_ai_control_socket_catalog", "git_ai_cli",
]
