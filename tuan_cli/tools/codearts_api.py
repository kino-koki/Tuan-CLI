"""深度融入 - CodeArts Agent 云端 API 工具 (Python 重写)。

能力参考: F:\\CodeArts Agent\\resources\\app\\extensions\\vscode-codebot\\out\\extension.js
  (codearts-snap 云端 Agent)。通过 tuan Agent 工具面调用 CodeArts Agent 云服务
  (chat / code_complete / code_review / 工具面 / 技能面 / Agent / 代码库)。
  端点目录见 ..integrations.codearts_api.ENDPOINTS (参考确认)。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from ..integrations.codearts_api import CodeArtsClient, ENDPOINTS
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)


def _client(ctx: ToolContext) -> CodeArtsClient:
    base = ""
    token = ""
    if hasattr(ctx, "config"):
        base = ctx.config("codearts.base_url", "")
        token = ctx.config("codearts.token", "")
    return CodeArtsClient(base_url=base or None, token=token or None)


def codearts_agent_capability(ctx: ToolContext, verbose: bool = True) -> str:
    """CodeArts Agent 云 API 端点目录 (参考 codebot extension.js): 不依赖认证。"""
    groups = {g: sorted(v.values()) for g, v in ENDPOINTS.items()}
    total = sum(len(v) for v in groups.values())
    catalog = {
        "source": ("F:\\CodeArts Agent\\resources\\app\\extensions\\vscode-codebot"
                   "\\out\\extension.js (参考)"),
        "endpoint_total": total,
        "groups": groups,
    }
    return json.dumps(catalog, ensure_ascii=False, indent=2 if verbose else None)


def codearts_agent_list_tools(ctx: ToolContext, kind: str = "all") -> str:
    """列出 CodeArts Agent 工具面 (内置/三方 MCP 工具)。需配置 CODEARTS_BASE_URL/TOKEN。"""
    try:
        c = _client(ctx)
    except Exception as exc:
        return f"[错误] 客户端初始化失败: {exc}"
    if not c.configured:
        return ("[未配置] CodeArts Agent 需设置 base_url 与 token "
                "(环境变量 CODEARTS_BASE_URL / CODEARTS_TOKEN 或 "
                "config codearts.base_url / codearts.token)。工具面端点目录见 "
                "codearts_agent_capability。")
    try:
        if kind in ("all", "builtin"):
            builtin = c.list_builtin_tools()
        else:
            builtin = None
        if kind in ("all", "mcp"):
            mcp = c.list_mcp_tools()
        else:
            mcp = None
    except Exception as exc:
        return f"[错误] 工具面查询失败: {exc}"
    out: dict[str, Any] = {}
    if builtin is not None:
        out["builtin"] = builtin
    if mcp is not None:
        out["mcp"] = mcp
    return json.dumps(out, ensure_ascii=False, indent=2)


def codearts_agent_chat(ctx: ToolContext, message: str, agent_id: str = "") -> str:
    """调用 CodeArts Agent 对话 (参考 POST /v1/chat/chat)。需配置 base_url/token。"""
    try:
        c = _client(ctx)
    except Exception as exc:
        return f"[错误] 客户端初始化失败: {exc}"
    if not c.configured:
        return ("[未配置] CodeArts Agent 需设置 base_url 与 token "
                "(环境变量 CODEARTS_BASE_URL / CODEARTS_TOKEN)。")
    try:
        result = c.chat(message, agent_id=agent_id)
    except Exception as exc:
        return f"[错误] CodeArts Agent 对话失败: {exc}"
    if isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False)
    return str(result)


def codearts_agent_code_review(ctx: ToolContext, file_path: str, language: str = "") -> str:
    """调用 CodeArts Agent 代码文件审查 (参考 POST /v1/code_file_review)。"""
    try:
        c = _client(ctx)
    except Exception as exc:
        return f"[错误] 客户端初始化失败: {exc}"
    if not c.configured:
        return ("[未配置] CodeArts Agent 需设置 base_url 与 token "
                "(环境变量 CODEARTS_BASE_URL / CODEARTS_TOKEN)。")
    try:
        result = c.code_review(file_path=file_path, language=language)
    except Exception as exc:
        return f"[错误] CodeArts Agent 代码审查失败: {exc}"
    if isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False)
    return str(result)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("codearts_agent_capability", codearts_agent_capability,
     "CodeArts Agent 云 API 端点目录 (参考 codebot extension.js): 列出 chat/code/codebases/"
     "codemate/skills/tools/auth 全部端点, 不依赖认证。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("codearts_agent_list_tools", codearts_agent_list_tools,
     "CodeArts Agent 工具面 (参考 /v1/builtin-tools + /v1/mcp-tools): 列出内置与三方 MCP 工具。",
     {"kind": "all | builtin | mcp"}),
    ("codearts_agent_chat", codearts_agent_chat,
     "CodeArts Agent 对话 (参考 POST /v1/chat/chat): 调用华为云 CodeArts Agent 云服务。",
     {"message": "用户消息文本", "agent_id": "可选 Agent ID"}),
    ("codearts_agent_code_review", codearts_agent_code_review,
     "CodeArts Agent 代码文件审查 (参考 POST /v1/code_file_review): 审查指定代码文件。",
     {"file_path": "目标代码文件路径", "language": "可选语言名"}),
]


class CodeArtsApiPlugin(Plugin):
    """参考 CodeArts Agent 云端 API (Python 重写)。"""

    name = "deep_integration.codearts_api"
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
                    "required": ["message"] if tool_name == "codearts_agent_chat"
                    else (["file_path"] if tool_name == "codearts_agent_code_review" else []),
                },
                handler=handler, group="codearts_api",
            ))


__all__ = [
    "CodeArtsApiPlugin",
    "codearts_agent_capability", "codearts_agent_list_tools",
    "codearts_agent_chat", "codearts_agent_code_review",
]
