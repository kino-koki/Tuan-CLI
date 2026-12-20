"""CodeX-CLI 原生工具融入 —— 把 OpenAI Codex CLI (开源, github.com/openai/codex) 的
能力作为 tuan 的一等原生工具暴露给 agent 直接调用 (非仅委派桥)。

权威依据: 本机安装的 ``codex`` CLI 的 ``--help`` (v0.166.0)。每个 flag 都来自
真实 CLI 输出, 非推测。能力面 (参考 --help):

- ``codex exec``   非交互执行: -m/--model, -s/--sandbox (read-only|workspace-write|
  danger-full-access), -C/--cd, --worktree, --ephemeral, -i/--image, -c/--config,
  --json, --profile, --oss, --enable/--disable, --skip-git-repo-check,
  --output-last-message, --output-schema; 子命令 resume/fork。
- ``codex review`` 代码审查: --uncommitted, --base <branch>, --commit <sha>, --title。
- ``codex apply``   把 agent 产出的 diff 作为 git apply 应用到工作树: <TASK_ID>。
- ``codex mcp``     外部 MCP server 管理: list/get/add/remove/login/logout。
- ``codex plugin``  插件管理: add/list/marketplace/remove。
- ``codex doctor``  诊断安装/配置/认证/运行时健康。

设计: 与 native_runtime 同款 —— 真实子进程委派 (不经 shell, 参数数组防注入),
env-var 覆盖 + PATH 探测 + 找不到优雅降级。工具默认 deferred 分层 (不进默认 schema),
经 tool_search 按需发现。
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_MAX_OUTPUT = 20000
_DEFAULT_TIMEOUT = 240.0
_SANDBOX_MODES = ("read-only", "workspace-write", "danger-full-access")


def _codex_exe() -> Optional[str]:
    """定位 codex 可执行文件 (env-var 优先, 再 PATH; 找不到 None)。"""
    env = os.environ.get("TUAN_CODEX", "").strip()
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return str(p)
    found = shutil.which("codex")
    return found or None


def _run(args: list[str], timeout: float = _DEFAULT_TIMEOUT,
         cwd: str = "") -> tuple[int, str]:
    """以参数数组执行 codex 子进程 (不经 shell), 返回 (exit_code, 合并输出)。"""
    import subprocess
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=max(5, min(timeout, 900)),
            encoding="utf-8", errors="replace",
            cwd=cwd or None,
        )
    except subprocess.TimeoutExpired:
        return 124, f"[超时] codex 执行超过 {timeout}s: {args[:2]}"
    except OSError as exc:
        return 1, f"[错误] 无法启动 codex: {exc}"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode, out[:_MAX_OUTPUT]


def _clean(text: str) -> str:
    """剥离 ANSI 转义与控制字符, 防注入终端。"""
    import re
    text = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", text)
    return "".join(ch for ch in text if ch >= " " or ch in "\n\t")


# ---------------------------------------------------------------- 能力面目录

def codex_capability(ctx: ToolContext) -> str:
    """CodeX-CLI 能力面目录 (参考 --help): 子命令 + 关键 flag, 供 agent 规划调用。"""
    exe = _codex_exe()
    surface = {
        "cli": "OpenAI Codex CLI (开源 github.com/openai/codex)",
        "available": exe is not None,
        "executable": exe,
        "commands": {
            "exec": {
                "usage": "codex exec [OPTIONS] [PROMPT]",
                "desc": "非交互执行 agent 任务",
                "flags": {
                    "-m/--model": "指定模型 (如 o3 / gpt-5-codex)",
                    "-s/--sandbox": "沙箱策略: read-only | workspace-write | danger-full-access",
                    "-C/--cd": "工作目录",
                    "--worktree": "在隔离 git worktree 中运行",
                    "--ephemeral": "临时会话 (不持久化)",
                    "-i/--image": "附加图片到初始 prompt (可重复)",
                    "-c/--config": "覆盖配置项 key=value (可重复, 支持点路径)",
                    "--profile": "使用具名配置 profile",
                    "--oss": "使用本地 OSS 提供方",
                    "--json": "JSON 事件流输出",
                    "--output-last-message": "把最后一条 agent 消息写入文件",
                    "--output-schema": "按 JSON schema 约束结构化输出",
                    "--enable/--disable": "开关特性 (可重复)",
                    "--skip-git-repo-check": "跳过 git 仓库检查",
                },
                "subcommands": ["resume (恢复会话, --last 取最近)", "fork (派生会话)"],
            },
            "review": {
                "usage": "codex review [OPTIONS] [PROMPT]",
                "desc": "对当前仓库做代码审查",
                "flags": {
                    "--uncommitted": "审查未提交改动",
                    "--base <branch>": "相对基准分支审查",
                    "--commit <sha>": "审查指定提交",
                    "--title": "审查标题",
                },
            },
            "apply": {
                "usage": "codex apply <TASK_ID>",
                "desc": "把 agent 产出的 diff 作为 git apply 应用到工作树",
            },
            "mcp": {"desc": "外部 MCP server 管理", "actions": ["list", "get", "add", "remove", "login", "logout"]},
            "plugin": {"desc": "插件管理", "actions": ["add", "list", "marketplace", "remove"]},
            "doctor": {"desc": "诊断安装/配置/认证/运行时健康"},
        },
    }
    return json.dumps(surface, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- exec

def codex_exec(ctx: ToolContext, prompt: str = "", model: str = "",
               sandbox: str = "", cd: str = "", worktree: bool = False,
               ephemeral: bool = False, image: str = "", config: str = "",
               profile: str = "", oss: bool = False, json_output: bool = False,
               skip_git_repo_check: bool = False, full_access: bool = False,
               timeout: float = _DEFAULT_TIMEOUT) -> str:
    """非交互执行 Codex agent 任务 (真实子进程委派, 不经 shell)。

    prompt: 任务指令; model: 模型 (如 o3); sandbox: read-only|workspace-write|
    danger-full-access; cd: 工作目录; worktree: 隔离 git worktree; ephemeral: 临时会话;
    image: 附加图片路径; config: key=value 配置覆盖; full_access: 危险全权 (绕过审批)。
    """
    # v53: 参数校验前置于可执行文件探测 —— 无效输入在任何环境都给确定性
    # 错误, 而不是先甩「没装 codex」 (校验分支不该依赖本机是否装了 CLI)。
    if not prompt.strip():
        return "[错误] 请提供 prompt (任务指令)。"
    if sandbox and sandbox not in _SANDBOX_MODES:
        return f"[错误] sandbox 仅支持: {', '.join(_SANDBOX_MODES)}。"
    exe = _codex_exe()
    if not exe:
        return "[不可用] 未检测到 codex CLI (设置 TUAN_CODEX 或加入 PATH)。"
    args = [exe, "exec"]
    if model:
        args += ["--model", model]
    if sandbox:
        args += ["--sandbox", sandbox]
    if full_access:
        args += ["--dangerously-bypass-approvals-and-sandbox"]
    if cd:
        args += ["--cd", cd]
    if worktree:
        args.append("--worktree")
    if ephemeral:
        args.append("--ephemeral")
    if image:
        args += ["--image", image]
    if config:
        for kv in config.split(";"):
            if kv.strip():
                args += ["--config", kv.strip()]
    if profile:
        args += ["--profile", profile]
    if oss:
        args.append("--oss")
    if json_output:
        args.append("--json")
    if skip_git_repo_check:
        args.append("--skip-git-repo-check")
    args.append(prompt)
    code, out = _run(args, timeout=timeout, cwd=cd)
    out = _clean(out)
    status = f"\n[退出码 {code}]" if code else ""
    return (out or f"(无输出, 退出码 {code})") + status


def codex_resume(ctx: ToolContext, session_id: str = "", prompt: str = "",
                 last: bool = False, model: str = "",
                 timeout: float = _DEFAULT_TIMEOUT) -> str:
    """恢复之前的 Codex 会话 (codex exec resume) 继续执行。

    session_id: 会话 id; last: 取最近一次会话; prompt: 本轮追加指令。
    """
    if not session_id and not last:
        return "[错误] 请提供 session_id, 或置 last=true 取最近会话。"
    exe = _codex_exe()
    if not exe:
        return "[不可用] 未检测到 codex CLI。"
    args = [exe, "exec", "resume"]
    if last:
        args.append("--last")
    if model:
        args += ["--model", model]
    if session_id:
        args.append(session_id)
    if prompt.strip():
        args.append(prompt)
    code, out = _run(args, timeout=timeout)
    out = _clean(out)
    return (out or f"(无输出, 退出码 {code})") + (f"\n[退出码 {code}]" if code else "")


# ---------------------------------------------------------------- review

def codex_review(ctx: ToolContext, prompt: str = "", uncommitted: bool = False,
                 base: str = "", commit: str = "", title: str = "",
                 timeout: float = _DEFAULT_TIMEOUT) -> str:
    """对当前仓库做代码审查 (codex review)。

    uncommitted: 审查未提交改动; base: 相对基准分支; commit: 审查指定提交; title: 标题。
    """
    if not (uncommitted or base or commit or title or prompt.strip()):
        return "[错误] 请提供审查范围 (uncommitted/base/commit) 或 prompt。"
    exe = _codex_exe()
    if not exe:
        return "[不可用] 未检测到 codex CLI。"
    args = [exe, "review"]
    if uncommitted:
        args.append("--uncommitted")
    if base:
        args += ["--base", base]
    if commit:
        args += ["--commit", commit]
    if title:
        args += ["--title", title]
    if prompt.strip():
        args.append(prompt)
    code, out = _run(args, timeout=timeout)
    out = _clean(out)
    return (out or f"(无输出, 退出码 {code})") + (f"\n[退出码 {code}]" if code else "")


# ---------------------------------------------------------------- apply

def codex_apply(ctx: ToolContext, task_id: str,
                timeout: float = _DEFAULT_TIMEOUT) -> str:
    """把 Codex agent 产出的 diff 作为 git apply 应用到本地工作树 (codex apply)。

    task_id: Codex agent 任务的 id (来自 exec/review 的产出)。
    """
    task_id = (task_id or "").strip()
    if not task_id:
        return "[错误] 请提供 task_id (agent 任务的 id)。"
    exe = _codex_exe()
    if not exe:
        return "[不可用] 未检测到 codex CLI。"
    code, out = _run([exe, "apply", task_id], timeout=timeout)
    out = _clean(out)
    return (out or f"(已应用 {task_id}, 退出码 {code})") + (f"\n[退出码 {code}]" if code else "")


# ---------------------------------------------------------------- mcp / plugin / doctor

def codex_mcp(ctx: ToolContext, action: str = "list", name: str = "",
              command: str = "", timeout: float = 60.0) -> str:
    """管理 Codex 的外部 MCP server (codex mcp list|get|add|remove|login|logout)。"""
    action = (action or "list").strip().lower()
    if action not in ("list", "get", "add", "remove", "login", "logout"):
        return f"[错误] 不支持的 action '{action}' (list/get/add/remove/login/logout)。"
    if action in ("get", "add", "remove") and not name:
        return f"[错误] mcp {action} 需提供 name。"
    exe = _codex_exe()
    if not exe:
        return "[不可用] 未检测到 codex CLI。"
    args = [exe, "mcp", action]
    if name:
        args.append(name)
    if action == "add" and command:
        args += command.split()
    code, out = _run(args, timeout=timeout)
    out = _clean(out)
    return (out or f"(mcp {action} 完成, 退出码 {code})") + (f"\n[退出码 {code}]" if code else "")


def codex_plugin(ctx: ToolContext, action: str = "list", name: str = "",
                 timeout: float = 60.0) -> str:
    """管理 Codex 插件 (codex plugin add|list|marketplace|remove)。"""
    action = (action or "list").strip().lower()
    if action not in ("add", "list", "marketplace", "remove"):
        return f"[错误] 不支持的 action '{action}' (add/list/marketplace/remove)。"
    if action in ("add", "remove") and not name:
        return f"[错误] plugin {action} 需提供 name。"
    exe = _codex_exe()
    if not exe:
        return "[不可用] 未检测到 codex CLI。"
    args = [exe, "plugin", action]
    if name:
        args.append(name)
    code, out = _run(args, timeout=timeout)
    out = _clean(out)
    return (out or f"(plugin {action} 完成, 退出码 {code})") + (f"\n[退出码 {code}]" if code else "")


def codex_doctor(ctx: ToolContext, timeout: float = 60.0) -> str:
    """诊断本机 Codex 安装/配置/认证/运行时健康 (codex doctor)。"""
    exe = _codex_exe()
    if not exe:
        return "[不可用] 未检测到 codex CLI。"
    code, out = _run([exe, "doctor"], timeout=timeout)
    out = _clean(out)
    return (out or f"(doctor 完成, 退出码 {code})") + (f"\n[退出码 {code}]" if code else "")


# ---------------------------------------------------------------- 注册

_TOOL_SPECS: list[tuple[str, Any, str, dict[str, str], bool]] = [
    ("codex_capability", codex_capability,
     "CodeX-CLI 能力面目录 (参考 --help): exec/review/apply/mcp/plugin/doctor 子命令 + 关键 flag。",
     {}, False),
    ("codex_exec", codex_exec,
     "非交互执行 Codex agent 任务 (真实进程委派, 不经 shell): 代码生成/执行/多步任务。",
     {"prompt": "任务指令",
      "model": "模型 (如 o3 / gpt-5-codex)",
      "sandbox": "read-only | workspace-write | danger-full-access",
      "cd": "工作目录",
      "worktree": "是否在隔离 git worktree 运行 (bool)",
      "ephemeral": "是否临时会话不持久化 (bool)",
      "image": "附加图片路径",
      "config": "key=value 配置覆盖 (多个用 ; 分隔)",
      "profile": "具名配置 profile",
      "oss": "是否用本地 OSS 提供方 (bool)",
      "json_output": "是否 JSON 事件流输出 (bool)",
      "skip_git_repo_check": "跳过 git 仓库检查 (bool)",
      "full_access": "危险: 绕过审批与沙箱全权执行 (bool)",
      "timeout": "超时秒数 (默认 240)"}, True),
    ("codex_resume", codex_resume,
     "恢复之前的 Codex 会话继续执行 (codex exec resume)。",
     {"session_id": "会话 id", "prompt": "本轮追加指令",
      "last": "是否取最近一次会话 (bool)", "model": "模型",
      "timeout": "超时秒数"}, True),
    ("codex_review", codex_review,
     "对当前仓库做代码审查 (codex review): 未提交/基准分支/指定提交。",
     {"prompt": "审查重点指令", "uncommitted": "审查未提交改动 (bool)",
      "base": "相对基准分支", "commit": "审查指定提交 sha",
      "title": "审查标题", "timeout": "超时秒数"}, False),
    ("codex_apply", codex_apply,
     "把 Codex agent 产出的 diff 作为 git apply 应用到工作树 (codex apply)。",
     {"task_id": "Codex agent 任务的 id", "timeout": "超时秒数"}, True),
    ("codex_mcp", codex_mcp,
     "管理 Codex 的外部 MCP server (codex mcp list|get|add|remove|login|logout)。",
     {"action": "list|get|add|remove|login|logout", "name": "MCP server 名",
      "command": "add 时的启动命令", "timeout": "超时秒数"}, False),
    ("codex_plugin", codex_plugin,
     "管理 Codex 插件 (codex plugin add|list|marketplace|remove)。",
     {"action": "add|list|marketplace|remove", "name": "插件名",
      "timeout": "超时秒数"}, False),
    ("codex_doctor", codex_doctor,
     "诊断本机 Codex 安装/配置/认证/运行时健康 (codex doctor)。",
     {"timeout": "超时秒数"}, False),
]


class CodexNativePlugin(Plugin):
    """CodeX-CLI 原生工具融入 (能力直接暴露给 agent, 非仅委派桥)。"""

    name = "deep_integration.codex_native"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props, dangerous in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [],
                },
                handler=handler, group="codex_native", dangerous=dangerous,
            ))


__all__ = [
    "CodexNativePlugin",
    "codex_capability", "codex_exec", "codex_resume", "codex_review",
    "codex_apply", "codex_mcp", "codex_plugin", "codex_doctor",
]