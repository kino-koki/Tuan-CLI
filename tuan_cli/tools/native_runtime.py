"""深度融入 - 四个 Electron Agent 应用的「原生运行时委派」层 (Python 桥接)。

能力参考（本轮重新盘点后确认的可委派原生界面）:

1. **CodeArts Agent 内核** ``agentkernelServer-win32-x64.exe`` —— 实为 **opencode 分支**,
   提供完整 headless CLI::

     codearts [project]          启动 TUI (默认)
     codearts run [message..]    以消息 headless 跑一轮     [--command, --continue, --session,
                                                           --fork, --share, --model, --pure]
     codearts serve              启动 headless server
     codearts acp                启动 ACP (Agent Client Protocol) server
     codearts mcp add|list|auth|logout|debug   管理 MCP server
     codearts agent create|list               管理 Agent
     codearts providers list|login|logout     管理 AI Provider/凭据
     codearts attach <url> | web | debug | upgrade | uninstall | completion

   → 委派工具: ``codearts_kernel_run`` / ``codearts_kernel_mcp`` / ``codearts_kernel_agents`` /
   ``codearts_kernel_providers`` / ``codearts_kernel_serve``。

2. **Trae CN ai-agent / ctx-cli** ``modules/ai-agent/bin/ctx-cli.exe`` —— "ContextFS CLI -
   AI Agent Context Management", 提供沙箱上下文文件系统::

     ctx-cli ls|cat|write|grep|glob|mkdir|rm [args...]

   需要 ``CFS_TOKEN`` 环境变量 (由 ai-agent harness 签发); ``agent-tool-host.exe`` 为
   socket 40005 长驻服务 (Thrift/VOLO, 无独立 CLI)。

   → 委派工具: ``trae_ctxfs_exec`` / ``trae_runtime_status``。

3. **Coze 浏览器语义运行时** ``app.asar.unpacked/main/browser-runtime/coze-browser-cli.js``
   (commander CLI, 文档齐全)::

     coze-browser status|capabilities|doc|dev-session
     coze-browser tab list|selected|get|new|activate|attach|detach|close
     coze-browser goto|back|forward|reload|screenshot
     coze-browser inspect aria|dom
     coze-browser act click|double-click|hover|fill|check|select|upload|type|press|scroll|drag|move
     coze-browser wait url|title|text|ref-state|query-count|navigation|new-tab|dialog|download

   需要已授权的会话 (BuaBash 命令或显式 ``dev-session``)。

   → 委派工具: ``coze_browser_cli`` / ``coze_browser_runtime_status``。

4. **ZCode CUA 原生助手** ``resources/tools/cua-helper/dist/windows-helper.js``
   (@zcode/zcode-cua v0.6.5, Windows 命名管道 permission broker + express 静态面)。
   无独立 CLI; 经命名管道 ``zcode-cua-windows-dev/v1`` 与宿主对话。

   → 状态工具: ``zcode_cua_runtime_status`` / ``zcode_cua_runtime_catalog``。

设计口径: 与 ``ecosystem/invoke.py`` 一致 —— 真实进程委派 (非 Python 重写), 子进程带
超时/输出上限, 委派/写类工具标记 ``dangerous`` 触发确认流程; 任务文本经参数数组传递
(不经过 shell, 防注入)。每个运行时均可被环境变量覆盖路径, 便于测试。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- 默认路径
_DEFAULT_CODEARTS = Path(
    r"F:\CodeArts Agent\resources\app\extensions\vscode-codebot\agentkernelServer-win32-x64.exe"
)
_DEFAULT_TRAE_AI_AGENT = Path(r"F:\Trae CN\resources\app\modules\ai-agent")
_DEFAULT_TRAE_CTX = Path(r"F:\Trae CN\resources\app\modules\ai-agent\bin\ctx-cli.exe")
_DEFAULT_COZE_BROWSER = Path(
    r"H:\Coze\versions\1.1.46\resources\app.asar.unpacked\main\browser-runtime\coze-browser-cli.js"
)
_DEFAULT_COZE_BROWSER_RT = Path(
    r"H:\Coze\versions\1.1.46\resources\app.asar.unpacked\main\browser-runtime"
)
_DEFAULT_ZCODE_CUA = Path(r"G:\ZCODE\resources\tools\cua-helper")
_DEFAULT_ZCODE_CUA_HELPER = Path(
    r"G:\ZCODE\resources\tools\cua-helper\dist\windows-helper.js"
)

MAX_OUTPUT = 6000          # 输出上限 (与 ecosystem/invoke.py 对齐)
DEFAULT_TIMEOUT = 120.0    # 委派默认超时


# ---------------------------------------------------------------- 定位器
def _resolve(env_key: str, default: Path) -> Optional[Path]:
    env = os.environ.get(env_key)
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    if default.exists():
        return default
    return None


def _codearts_exe() -> Optional[Path]:
    return _resolve("TUAN_CODEARTS_AGENTKERNEL", _DEFAULT_CODEARTS)


def _trae_ctx() -> Optional[Path]:
    return _resolve("TUAN_TRAE_CTX_CLI", _DEFAULT_TRAE_CTX)


def _trae_ai_agent_dir() -> Optional[Path]:
    d = _resolve("TUAN_TRAE_AI_AGENT", _DEFAULT_TRAE_AI_AGENT)
    return d if d and d.is_dir() else None


def _coze_browser_cli() -> Optional[Path]:
    return _resolve("TUAN_COZE_BROWSER_CLI", _DEFAULT_COZE_BROWSER)


def _coze_browser_rt() -> Optional[Path]:
    return _resolve("TUAN_COZE_BROWSER_RUNTIME", _DEFAULT_COZE_BROWSER_RT)


def _zcode_cua_dir() -> Optional[Path]:
    return _resolve("TUAN_ZCODE_CUA_HELPER", _DEFAULT_ZCODE_CUA)


def _zcode_cua_helper_js() -> Optional[Path]:
    return _resolve("TUAN_ZCODE_CUA_HELPER_JS", _DEFAULT_ZCODE_CUA_HELPER)


def _node() -> Optional[str]:
    """定位 node (环境变量优先, 再 PATH, 再常见安装位置)。"""
    env = os.environ.get("TUAN_NODE")
    if env and Path(env).exists():
        return env
    n = shutil.which("node")
    if n:
        return n
    for cand in (r"C:\Program Files\nodejs\node.exe",
                 r"C:\Program Files (x86)\nodejs\node.exe",
                 os.path.expandvars(r"%LOCALAPPDATA%\Programs\nodejs\node.exe")):
        if Path(cand).exists():
            return cand
    return None


# ---------------------------------------------------------------- 进程执行
def _run_proc(args: list[str], timeout: float = DEFAULT_TIMEOUT,
              env_extra: Optional[dict[str, str]] = None) -> tuple[int, str]:
    """以参数数组执行外部进程 (不经 shell), 返回 (exit_code, 合并输出)。"""
    env = None
    if env_extra:
        env = dict(os.environ)
        env.update(env_extra)
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=max(5, min(timeout, 600)),
            encoding="utf-8", errors="replace", env=env,
        )
    except subprocess.TimeoutExpired:
        return 124, f"[超时] 执行超过 {timeout}s: {args[0]}"
    except OSError as exc:
        return 1, f"[错误] 无法启动 {args[0]}: {exc}"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode, out[:MAX_OUTPUT]


def _clean(text: str) -> str:
    """剥离控制字符与 ANSI 转义, 防注入终端。"""
    import re
    text = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", text)
    return "".join(ch for ch in text if ch >= " " or ch in "\n\t")


# ---------------------------------------------------------------- CodeArts
_CODARTS_CLI_SURFACE = {
    "binary": "agentkernelServer-win32-x64.exe (opencode fork)",
    "headless": ["run [message..] [--command <c>] [--continue] [--session <id>] [--fork] "
                 "[--share] [--model <provider/model>] [--pure]",
                 "serve  (headless server)", "acp  (ACP server)",
                 "attach <url>", "web"],
    "mcp": ["add", "list", "auth [name]", "logout [name]", "debug <name>"],
    "agents": ["create", "list"],
    "providers": ["list", "login [url]", "logout"],
    "other": ["completion", "upgrade [target]", "uninstall", "debug"],
}


def codearts_kernel_status(ctx: ToolContext, verbose: bool = True) -> str:
    """CodeArts Agent 内核状态 (参考 agentkernelServer CLI): 探测二进制 + 版本。"""
    exe = _codearts_exe()
    if not exe:
        return "[不可用] 未检测到 agentkernelServer-win32-x64.exe (设置 TUAN_CODEARTS_AGENTKERNEL)。"
    code, ver = _run_proc([str(exe), "--version"], timeout=20)
    report: dict[str, Any] = {
        "available": True, "executable": str(exe), "exists": exe.exists(),
        "version": _clean(ver) or None, "exit_code": code,
    }
    return json.dumps(report, ensure_ascii=False, indent=2 if verbose else None)


def codearts_kernel_run(ctx: ToolContext, message: str = "", command: str = "",
                        model: str = "", session: str = "", continue_session: bool = False,
                        fork: bool = False, pure: bool = False, timeout: float = 240.0) -> str:
    """委派一轮 headless 任务给 CodeArts Agent 内核 (真实进程, 不经 shell)。"""
    # 参数校验优先于二进制探测: 先给用户明确的输入反馈, 而非用
    # 「二进制未检测到」掩盖「参数缺失」这一真实问题。
    if not command and not message:
        return "[错误] 请提供 message 或 --command。"
    exe = _codearts_exe()
    if not exe:
        return "[不可用] 未检测到 agentkernelServer-win32-x64.exe。"
    args = [str(exe), "run", "--print-logs"]
    if command:
        args += ["--command", command]
    if model:
        args += ["--model", model]
    if continue_session:
        args += ["--continue"]
    if session:
        args += ["--session", session]
    if fork:
        args += ["--fork"]
    if pure:
        args += ["--pure"]
    if not command and message:
        args.append(message)
    code, out = _run_proc(args, timeout=timeout)
    out = _clean(out)
    status = f"\n[退出码 {code}]" if code else ""
    return (out[:MAX_OUTPUT] + status) if out else f"(无输出, 退出码 {code})"


def codearts_kernel_mcp(ctx: ToolContext, action: str = "list", name: str = "") -> str:
    """CodeArts Agent 内核 MCP 管理 (codearts mcp add|list|auth|logout|debug)。"""
    exe = _codearts_exe()
    if not exe:
        return "[不可用] 未检测到 agentkernelServer-win32-x64.exe。"
    action = action.lower()
    if action not in ("add", "list", "ls", "auth", "logout", "debug"):
        return f"[错误] 不支持的 action '{action}' (add|list|auth|logout|debug)。"
    args = [str(exe), "mcp", "ls" if action in ("list", "ls") else action]
    if name and action in ("auth", "logout", "debug"):
        args.append(name)
    code, out = _run_proc(args, timeout=60)
    return _clean(out) or (f"[退出码 {code}]" if code else "")


def codearts_kernel_agents(ctx: ToolContext, action: str = "list") -> str:
    """CodeArts Agent 内核 Agent 管理 (codearts agent create|list)。"""
    exe = _codearts_exe()
    if not exe:
        return "[不可用] 未检测到 agentkernelServer-win32-x64.exe。"
    action = action.lower()
    if action not in ("create", "list", "ls"):
        return f"[错误] 不支持的 action '{action}' (create|list)。"
    code, out = _run_proc([str(exe), "agent", "ls" if action in ("list", "ls") else action], timeout=60)
    return _clean(out) or (f"[退出码 {code}]" if code else "")


def codearts_kernel_providers(ctx: ToolContext, action: str = "list") -> str:
    """CodeArts Agent 内核 Provider/凭据管理 (codearts providers list|login|logout)。"""
    exe = _codearts_exe()
    if not exe:
        return "[不可用] 未检测到 agentkernelServer-win32-x64.exe。"
    action = action.lower()
    if action not in ("list", "ls", "login", "logout"):
        return f"[错误] 不支持的 action '{action}' (list|login|logout)。"
    code, out = _run_proc([str(exe), "providers", "ls" if action in ("list", "ls") else action], timeout=60)
    return _clean(out) or (f"[退出码 {code}]" if code else "")


def codearts_kernel_cli(ctx: ToolContext) -> str:
    """CodeArts Agent 内核 CLI 面目录 (参考 --help)。"""
    return json.dumps(_CODARTS_CLI_SURFACE, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- Trae
_TRAE_CLI_SURFACE = {
    "ctx_cli": "ctx-cli.exe — ContextFS CLI (AI Agent Context Management)",
    "commands": ["ls <path>", "cat <path>", "write <path> <content>", "grep <regex> <path>",
                 "glob <pattern> <path>", "mkdir <path>", "rm <path>"],
    "auth": "需要 CFS_TOKEN 环境变量 (由 ai-agent harness 签发)",
    "tool_host": "agent-tool-host.exe — socket 40005 长驻服务 (Thrift/VOLO, 无独立 CLI)",
    "binaries": ["ai_agent.dll", "harness.dll", "toolhost.dll", "sscronet.dll"],
}


def trae_runtime_status(ctx: ToolContext, verbose: bool = True) -> str:
    """Trae CN ai-agent 原生运行时状态 (探测 modules/ai-agent + ctx-cli)。"""
    d = _trae_ai_agent_dir()
    ctx_exe = _trae_ctx()
    report: dict[str, Any] = {
        "available": bool(d),
        "ai_agent_dir": str(d) if d else None,
        "ctx_cli": str(ctx_exe) if ctx_exe else None,
        "ctx_cli_available": bool(ctx_exe),
        "token_required": True,
        "binaries": {n: (d / n).exists() if d else False
                     for n in ("ai_agent.dll", "harness.dll", "toolhost.dll", "sscronet.dll")},
    }
    return json.dumps(report, ensure_ascii=False, indent=2 if verbose else None)


def trae_ctxfs_exec(ctx: ToolContext, action: str, path: str = "", content: str = "",
                    pattern: str = "", timeout: float = 60.0) -> str:
    """委派 Trae ContextFS CLI 操作 (ctx-cli.exe, 需 CFS_TOKEN)。

    action: ls|cat|write|grep|glob|mkdir|rm。真实进程委派, 不经 shell。
    """
    exe = _trae_ctx()
    if not exe:
        return "[不可用] 未检测到 ctx-cli.exe (设置 TUAN_TRAE_CTX_CLI)。"
    token = os.environ.get("CFS_TOKEN") or os.environ.get("TUAN_CFS_TOKEN")
    if not token:
        return ("[未授权] ctx-cli 需要 CFS_TOKEN (由 Trae ai-agent harness 签发); "
                "请先经 ai-agent 会话获取, 或用 TUAN_CFS_TOKEN 提供。")
    action = action.lower()
    if action not in ("ls", "cat", "write", "grep", "glob", "mkdir", "rm"):
        return f"[错误] 不支持的 action '{action}' (ls|cat|write|grep|glob|mkdir|rm)。"
    args = [str(exe), action]
    if action in ("ls", "cat", "mkdir", "rm"):
        args.append(path)
    elif action == "write":
        args += [path, content]
    elif action == "grep":
        args += [pattern, path]
    elif action == "glob":
        args += [pattern, path]
    code, out = _run_proc(args, timeout=timeout, env_extra={"CFS_TOKEN": token})
    return _clean(out) or (f"[退出码 {code}]" if code else "")


def trae_runtime_catalog(ctx: ToolContext) -> str:
    """Trae ai-agent 原生运行时面目录 (参考 ctx-cli --help + meta.json)。"""
    return json.dumps(_TRAE_CLI_SURFACE, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- Coze browser
_COZE_BROWSER_SURFACE = {
    "cli": "coze-browser-cli.js (commander, v0.5.0)",
    "core": ["status", "capabilities", "doc [api|list|get <name>]", "dev-session list|start|stop|trace"],
    "tab": ["list", "selected", "get <tab-id>", "new [url]", "activate <tab-id>",
            "attach [tab-id]", "detach [tab-id]", "close <tab-id>"],
    "nav": ["goto <url>", "back", "forward", "reload", "screenshot"],
    "inspect": ["inspect aria|dom [--text] [--tab <id>] [--timeout <ms>]"],
    "act": ["click|double-click (--ref <ref>|--at <x,y>)", "hover (--ref|--at)",
            "fill <text> --ref <ref>", "check|select --ref <ref>", "upload --ref <ref>",
            "type|press [--ref]", "scroll --delta <x,y>", "drag --path <n>", "move --at"],
    "wait": ["url|title <value>", "text <value>", "ref-state <state>", "query-count",
             "navigation", "new-tab", "dialog", "download"],
    "auth": "需要已授权会话 (BuaBash 命令或显式 dev-session)",
}


def coze_browser_runtime_status(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze 浏览器语义运行时状态 (探测 browser-runtime + node + CLI)。"""
    cli = _coze_browser_cli()
    rt = _coze_browser_rt()
    node = _node()
    report: dict[str, Any] = {
        "available": bool(cli and node),
        "browser_runtime_dir": str(rt) if rt else None,
        "cli": str(cli) if cli else None,
        "node": node,
        "engine_manifest": (rt / "engine-manifest.json").exists() if rt else False,
        "worker": (rt / "browser-runtime-worker.js").exists() if rt else False,
        "recorder": (rt / "coze-browser-recorder-injected.js").exists() if rt else False,
    }
    return json.dumps(report, ensure_ascii=False, indent=2 if verbose else None)


def coze_browser_cli(ctx: ToolContext, command: str = "status", json_output: bool = True,
                     session: str = "", timeout: float = 60.0) -> str:
    """委派 Coze 浏览器语义 CLI (真实进程, 需已授权会话)。

    command 传原样子命令串, 如 "status" / "tab list" / "inspect aria" /
    "act click --ref <r>" / "goto https://example.com"。
    """
    cli = _coze_browser_cli()
    node = _node()
    if not (cli and node):
        return "[不可用] 未检测到 coze-browser-cli.js + node (设置 TUAN_COZE_BROWSER_CLI)。"
    args = [node, str(cli)]
    if json_output:
        args.append("--json")
    if session:
        args += ["--session", session]
    args += command.split()
    code, out = _run_proc(args, timeout=timeout)
    return _clean(out) or (f"[退出码 {code}]" if code else "")


def coze_browser_runtime_doc(ctx: ToolContext, topic: str = "") -> str:
    """读取 Coze 浏览器语义运行时打包文档 (coze-browser doc / doc get <name>)。"""
    cli = _coze_browser_cli()
    node = _node()
    if not (cli and node):
        return "[不可用] 未检测到 coze-browser-cli.js + node。"
    args = [node, str(cli), "doc"]
    if topic:
        args += topic.split()
    code, out = _run_proc(args, timeout=30)
    return _clean(out) or (f"[退出码 {code}]" if code else "")


def coze_browser_runtime_catalog(ctx: ToolContext) -> str:
    """Coze 浏览器语义运行时 CLI 面目录 (参考 doc + --help)。"""
    return json.dumps(_COZE_BROWSER_SURFACE, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- ZCode CUA
_ZCODE_CUA_SURFACE = {
    "package": "@zcode/zcode-cua",
    "version": "0.6.5",
    "platform": "win32", "arch": "x64",
    "entry": "dist/windows-helper.js",
    "addon": "build/Release/ax_native.node",
    # transport 用稳定 token (便于程序化消费); 描述性信息放 transport_detail
    "transport": "windows_named_pipe_broker",
    "transport_detail": "Windows named pipe permission broker (zcode-cua-windows-dev/v1)",
    "surface": "原生 CUA 操作面 (click/double-click/hover/move/drag/scroll/press_key_to_app/"
               "type_text_to_app/foreground_event/window_event/ax_press/cg_event/capture); "
               "无独立 CLI, 需宿主 (ZCode) 经命名管道接入",
}


def zcode_cua_runtime_status(ctx: ToolContext, verbose: bool = True) -> str:
    """ZCode 原生 CUA 助手运行时状态 (探测 windows-helper.js + ax_native.node)。"""
    d = _zcode_cua_dir()
    js = _zcode_cua_helper_js()
    addon = (d / "build" / "Release" / "ax_native.node") if d else None
    manifest = (d / "runtime-manifest.json") if d else None
    report: dict[str, Any] = {
        "available": bool(js),
        "helper_dir": str(d) if d else None,
        "helper_js": str(js) if js else None,
        "addon": str(addon) if addon else None,
        "addon_available": bool(addon and addon.exists()),
        "manifest_available": bool(manifest and manifest.exists()),
        "transport": "windows_named_pipe_broker",
    }
    if manifest and manifest.exists():
        try:
            report["manifest"] = json.loads(manifest.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return json.dumps(report, ensure_ascii=False, indent=2 if verbose else None)


def zcode_cua_runtime_catalog(ctx: ToolContext) -> str:
    """ZCode 原生 CUA 助手运行时面目录 (参考 runtime-manifest + broker 协议)。"""
    return json.dumps(_ZCODE_CUA_SURFACE, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 工具注册
_TOOL_SPECS: list[tuple[str, Any, str, dict[str, str], bool]] = [
    ("codearts_kernel_status", codearts_kernel_status,
     "CodeArts Agent 内核状态 (参考 agentkernelServer CLI): 探测二进制 + 版本, 是否可委派。",
     {"verbose": "是否缩进美化输出 (默认 true)"}, False),
    ("codearts_kernel_run", codearts_kernel_run,
     "委派一轮 headless 任务给 CodeArts Agent 内核 (真实进程委派, 不经 shell): "
     "codearts run [message] [--command] [--model] [--continue] [--session] [--fork] [--pure]。",
     {"message": "headless 任务文本 (无 --command 时使用)",
      "command": "可选 --command 子命令 (替代 message)",
      "model": "可选模型 provider/model (如 codearts/xxx)",
      "session": "可选续会话 session id",
      "continue_session": "是否 --continue 续上一会话 (bool)",
      "fork": "是否 --fork 派生会话 (bool)",
      "pure": "是否 --pure 不加载外部插件 (bool)",
      "timeout": "超时秒数 (默认 240)"}, True),
    ("codearts_kernel_mcp", codearts_kernel_mcp,
     "CodeArts Agent 内核 MCP 管理 (codearts mcp add|list|auth|logout|debug): 列出/管理 MCP server。",
     {"action": "add|list|auth|logout|debug", "name": "可选 MCP server 名"}, False),
    ("codearts_kernel_agents", codearts_kernel_agents,
     "CodeArts Agent 内核 Agent 管理 (codearts agent create|list)。",
     {"action": "create|list"}, False),
    ("codearts_kernel_providers", codearts_kernel_providers,
     "CodeArts Agent 内核 Provider/凭据管理 (codearts providers list|login|logout)。",
     {"action": "list|login|logout"}, False),
    ("codearts_kernel_cli", codearts_kernel_cli,
     "CodeArts Agent 内核 CLI 面目录 (参考 --help): run/serve/acp/mcp/agent/providers。",
     {}, False),
    ("trae_runtime_status", trae_runtime_status,
     "Trae CN ai-agent 原生运行时状态 (探测 modules/ai-agent + ctx-cli + DLL)。",
     {"verbose": "是否缩进美化输出 (默认 true)"}, False),
    ("trae_ctxfs_exec", trae_ctxfs_exec,
     "委派 Trae ContextFS CLI 操作 (ctx-cli.exe, 需 CFS_TOKEN): "
     "ls|cat|write|grep|glob|mkdir|rm 沙箱上下文文件系统。",
     {"action": "ls|cat|write|grep|glob|mkdir|rm", "path": "目标路径",
      "content": "write 内容", "pattern": "grep 正则 / glob 模式", "timeout": "超时秒数 (默认 60)"}, True),
    ("trae_runtime_catalog", trae_runtime_catalog,
     "Trae ai-agent 原生运行时面目录 (参考 ctx-cli --help + meta.json)。",
     {}, False),
    ("coze_browser_runtime_status", coze_browser_runtime_status,
     "Coze 浏览器语义运行时状态 (探测 browser-runtime + node + CLI)。",
     {"verbose": "是否缩进美化输出 (默认 true)"}, False),
    ("coze_browser_cli", coze_browser_cli,
     "委派 Coze 浏览器语义 CLI (真实进程, 需已授权会话): "
     "status|capabilities|tab|goto|back|forward|reload|screenshot|inspect|act|wait。",
     {"command": "子命令串, 如 'tab list' / 'inspect aria' / 'act click --ref <r>'",
      "json_output": "是否 --json 输出 (默认 true)", "session": "可选显式 dev-session 文件",
      "timeout": "超时秒数 (默认 60)"}, True),
    ("coze_browser_runtime_doc", coze_browser_runtime_doc,
     "读取 Coze 浏览器语义运行时打包文档 (coze-browser doc / doc get <name>)。",
     {"topic": "可选 topic, 如 'api' / 'list' / 'get browser-troubleshooting'"}, False),
    ("coze_browser_runtime_catalog", coze_browser_runtime_catalog,
     "Coze 浏览器语义运行时 CLI 面目录 (参考 doc + --help)。",
     {}, False),
    ("zcode_cua_runtime_status", zcode_cua_runtime_status,
     "ZCode 原生 CUA 助手运行时状态 (探测 windows-helper.js + ax_native.node + manifest)。",
     {"verbose": "是否缩进美化输出 (默认 true)"}, False),
    ("zcode_cua_runtime_catalog", zcode_cua_runtime_catalog,
     "ZCode 原生 CUA 助手运行时面目录 (参考 runtime-manifest + broker 协议)。",
     {}, False),
]


class NativeRuntimePlugin(Plugin):
    """参考四个 Agent 应用的原生运行时委派层 (Python 桥接)。"""

    name = "deep_integration.native_runtime"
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
                handler=handler, group="native_runtime", dangerous=dangerous,
            ))


__all__ = [
    "NativeRuntimePlugin",
    "codearts_kernel_status", "codearts_kernel_run", "codearts_kernel_mcp",
    "codearts_kernel_agents", "codearts_kernel_providers", "codearts_kernel_cli",
    "trae_runtime_status", "trae_ctxfs_exec", "trae_runtime_catalog",
    "coze_browser_runtime_status", "coze_browser_cli", "coze_browser_runtime_doc",
    "coze_browser_runtime_catalog",
    "zcode_cua_runtime_status", "zcode_cua_runtime_catalog",
]
