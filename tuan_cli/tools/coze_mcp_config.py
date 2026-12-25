"""深度融入 - Coze MCP Server 配置适配工具 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> renderer bundle
  (index.144ecf357f.js): Coze 渲染层通过 SaveCustomMCPConfig({config}) /
  GetCustomMCPConfig() 管理三方 MCP Server, 其 config 为含顶层
  "mcpServers" 键的 JSON 字符串, 形如:
      { "mcpServers": { "<name>": { "command": "...", "args": [...],
                                    "env": {...}, ... } } }

tuan 侧 (config/defaults.py) 的 MCP 配置为:
      mcp.servers: [ {name, command, args, env, security}, ... ]

本模块在两种格式间做无损互转 (纯 Python, 不依赖 Coze 运行时):
  - coze_mcp_import  -> 读取 Coze 风格 mcpServers 对象, 输出 tuan mcp.servers 列表
  - coze_mcp_export  -> 读取 tuan mcp.servers 列表, 输出 Coze 风格 mcpServers 对象
  - coze_mcp_validate-> 校验 Coze 风格 MCP 配置的结构完整性
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# Coze 默认模板 (对齐 renderer 中 SaveCustomMCPConfig 的初始值)。
COZE_DEFAULT_TEMPLATE = '{\n  "mcpServers": {\n  }\n}'

# 每个 server 条目中会被原样带入 tuan 的字段 (除 name 外)。
_KEEP_KEYS = ("command", "args", "env", "cwd", "timeout", "transport")


def _coze_to_tuan(mcp_servers: dict[str, Any]) -> list[dict[str, Any]]:
    """Coze 风格 mcpServers 对象 -> tuan mcp.servers 列表。"""
    out: list[dict[str, Any]] = []
    if not isinstance(mcp_servers, dict):
        return out
    for name, cfg in mcp_servers.items():
        if not isinstance(cfg, dict):
            continue
        entry: dict[str, Any] = {"name": str(name)}
        for key in _KEEP_KEYS:
            if key in cfg:
                entry[key] = cfg[key]
        if "security" in cfg and isinstance(cfg["security"], dict):
            entry["security"] = cfg["security"]
        out.append(entry)
    return out


def _tuan_to_coze(servers: list[Any]) -> dict[str, dict[str, Any]]:
    """tuan mcp.servers 列表 -> Coze 风格 mcpServers 对象。"""
    out: dict[str, dict[str, Any]] = {}
    for item in servers:
        if isinstance(item, dict) and "name" in item:
            name = str(item["name"])
            cfg: dict[str, Any] = {}
            for key in _KEEP_KEYS:
                if key in item:
                    cfg[key] = item[key]
            if "security" in item:
                cfg["security"] = item["security"]
            out[name] = cfg
    return out


def coze_mcp_import(ctx: ToolContext, config: str = "") -> str:
    """读取 Coze 风格 MCP 配置 (mcpServers), 输出 tuan mcp.servers JSON 列表。"""
    if not config.strip():
        config = COZE_DEFAULT_TEMPLATE
    try:
        data = json.loads(config)
    except json.JSONDecodeError as exc:
        return f"[错误] 无法解析 Coze MCP 配置 JSON: {exc}"
    servers = data.get("mcpServers", data) if isinstance(data, dict) else {}
    tuan_servers = _coze_to_tuan(servers)
    return json.dumps(tuan_servers, ensure_ascii=False, indent=2)


def coze_mcp_export(ctx: ToolContext, servers: str = "[]") -> str:
    """读取 tuan mcp.servers JSON 列表, 输出 Coze 风格 mcpServers 对象。"""
    try:
        data = json.loads(servers)
    except json.JSONDecodeError as exc:
        return f"[错误] 无法解析 tuan mcp.servers JSON: {exc}"
    if isinstance(data, dict) and "servers" in data:
        data = data["servers"]
    if not isinstance(data, list):
        return "[错误] 期望 mcp.servers 为 JSON 数组"
    return json.dumps({"mcpServers": _tuan_to_coze(data)}, ensure_ascii=False, indent=2)


def coze_mcp_validate(ctx: ToolContext, config: str = "") -> str:
    """校验 Coze 风格 MCP 配置结构, 返回 PASS/FAIL 与错误列表。"""
    if not config.strip():
        config = COZE_DEFAULT_TEMPLATE
    try:
        data = json.loads(config)
    except json.JSONDecodeError as exc:
        return json.dumps({"valid": False, "errors": [f"JSON 解析失败: {exc}"]},
                          ensure_ascii=False)
    if not isinstance(data, dict):
        return json.dumps({"valid": False, "errors": ["根节点应为对象"]}, ensure_ascii=False)
    if "mcpServers" not in data:
        return json.dumps({"valid": False, "errors": ["缺少顶层 mcpServers 键"]},
                          ensure_ascii=False)
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        return json.dumps({"valid": False, "errors": ["mcpServers 应为对象"]},
                          ensure_ascii=False)
    errors: list[str] = []
    for name, cfg in servers.items():
        if not isinstance(cfg, dict):
            errors.append(f"{name}: 条目应为对象")
            continue
        if "command" not in cfg:
            errors.append(f"{name}: 缺少 command")
        if "args" in cfg and not isinstance(cfg["args"], list):
            errors.append(f"{name}: args 应为数组")
    # v72: 值混合 bool/int/list[str], 旧推断 dict[str, int] 让 errors 赋值误报。
    result: dict[str, Any] = {"valid": not errors, "count": len(servers)}
    if errors:
        result["errors"] = errors
    return json.dumps(result, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 工具注册

_TOOL_SPECS = [
    ("coze_mcp_import", coze_mcp_import,
     "导入 Coze MCP 配置 (参考 SaveCustomMCPConfig): 把 Coze 风格 mcpServers 对象转成 tuan mcp.servers 列表 JSON。",
     {"config": "Coze 风格 MCP 配置 JSON 字符串 (含 mcpServers 键)"}),
    ("coze_mcp_export", coze_mcp_export,
     "导出 Coze MCP 配置 (参考 GetCustomMCPConfig): 把 tuan mcp.servers 列表转成 Coze 风格 mcpServers 对象 JSON。",
     {"servers": "tuan mcp.servers JSON 数组 (或 {\"servers\": [...]})"}),
    ("coze_mcp_validate", coze_mcp_validate,
     "校验 Coze MCP 配置 (参考三方 MCP Server JSON 编辑器): 检查结构完整性, 输出 PASS/FAIL 与错误列表。",
     {"config": "Coze 风格 MCP 配置 JSON 字符串"}),
]


class CozeMcpConfigPlugin(Plugin):
    """参考 Coze MCP Server 配置适配 (Python 重写)。"""

    name = "deep_integration.coze_mcp_config"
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
                handler=handler, group="coze_mcp_config",
            ))


__all__ = [
    "CozeMcpConfigPlugin",
    "coze_mcp_import", "coze_mcp_export", "coze_mcp_validate",
    "COZE_DEFAULT_TEMPLATE",
]
