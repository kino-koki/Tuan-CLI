"""深度融入 - CodeArts Agent MCP 市场目录 + MCP 服务器管理 (参考 codebot 扩展)。

能力参考: ``extensions/vscode-codebot/out/extension.js`` (McpController + 市场查询服务) 与
``product.json`` (``mcpMarketplaceServiceUrl``)。市场基址:
``https://snapengine-apig.cn-north-4.myhuaweicloud.com/v1/mcps``, 端点 (相对基址):

  /categories          GET  Query mcp categories     (mcpCategory)
  /query               GET  Query mcp list           (mcpQuery)
  /:manifestId/detail  GET  Query mcp detail         (mcpDetail)
  /rankList/index      GET  Query mcp index rank list(mcpIndexRankList, params count/tagId)
  /rankList/more       GET  Query mcp more rank lists(mcpRankListMore)
  /tags                GET  Query mcp tags           (mcpTag)
  /publisher           GET  Query mcp publisher      (mcpPublisher)

工作区 MCP 配置: ``{workspace}/.codeartsdoer/mcp/mcp_settings.json`` (``mcpServers`` +
``autoApprove``); McpController 操作面: installMcp / deleteMcpServer / restartMcpServer /
toggleMcpServer / fetchToolsList / fetchResourcesList / fetchResourceTemplatesList /
clearOAuthForConnection; MCP 协议: tools/list / resources/list / resources/templates/list。

工具: ``codearts_mcp_market_catalog`` / ``codearts_mcp_market_query`` /
``codearts_mcp_settings_read`` / ``codearts_mcp_settings_write`` / ``codearts_mcp_settings_status``。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

# 参考 product.json 的市场基址; 可用 TUAN_CODEARTS_MCP_MARKET_BASE 覆盖。
_DEFAULT_MARKET_BASE = "https://snapengine-apig.cn-north-4.myhuaweicloud.com/v1/mcps"

# 参考 extension.js 的市场端点目录 (urlPath + logMessage)。
_MARKET_ENDPOINTS = {
    "categories": {"method": "GET", "path": "/categories", "log": "Query mcp categories"},
    "query": {"method": "GET", "path": "/query", "log": "Query mcp list"},
    "detail": {"method": "GET", "path": "/:manifestId/detail", "log": "Query mcp detail"},
    "rankList_index": {"method": "GET", "path": "/rankList/index", "log": "Query mcp index rank list"},
    "rankList_more": {"method": "GET", "path": "/rankList/more", "log": "Query mcp more rank lists"},
    "tags": {"method": "GET", "path": "/tags", "log": "Query mcp tags"},
    "publisher": {"method": "GET", "path": "/publisher", "log": "Query mcp publisher"},
}

_MCP_PROTOCOL_SURFACE = {
    "server_ops": ["installMcp", "deleteMcpServer", "restartMcpServer", "toggleMcpServer",
                   "clearOAuthForConnection"],
    "protocol_ops": ["tools/list", "resources/list", "resources/templates/list"],
    "settings_keys": ["mcpServers", "autoApprove"],
}


def _mcp_base() -> str:
    return os.environ.get("TUAN_CODEARTS_MCP_MARKET_BASE", _DEFAULT_MARKET_BASE)


def _settings_path(workspace: str) -> Path:
    return Path(workspace).expanduser() / ".codeartsdoer" / "mcp" / "mcp_settings.json"


def _http_get(url: str, timeout: float = 30.0) -> tuple[int, str]:
    """执行 GET 请求, 返回 (status, body)。"""
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "tuan"})
    try:
        with urllib.request.urlopen(req, timeout=max(5, min(timeout, 120))) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, (exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc))
    except urllib.error.URLError as exc:
        return 0, f"[网络错误] {exc.reason}"
    except OSError as exc:
        return 0, f"[网络错误] {exc}"


# ---------------------------------------------------------------- 市场目录
def codearts_mcp_market_catalog(ctx: ToolContext) -> str:
    """CodeArts MCP 市场目录 (参考 extension.js 端点 + McpController 操作面)。"""
    return json.dumps({
        "market_base": _mcp_base(),
        "endpoints": _MARKET_ENDPOINTS,
        "controller": _MCP_PROTOCOL_SURFACE,
    }, ensure_ascii=False, indent=2)


def codearts_mcp_market_query(ctx: ToolContext, endpoint: str = "categories",
                              manifest_id: str = "", count: int = 3, tag_id: str = "",
                              keyword: str = "", page_size: int = 20, page_num: int = 1,
                              timeout: float = 30.0) -> str:
    """查询 CodeArts MCP 市场 (真实 REST 调用, 参考端点)。

    endpoint: categories|query|detail|rankList_index|rankList_more|tags|publisher。
    """
    endpoint = (endpoint or "").strip()
    # 大小写不敏感查表: 端点键为驼峰 (rankList_index), 用户可能传 ranklist_index。
    _lower_map = {k.lower(): k for k in _MARKET_ENDPOINTS}
    if endpoint.lower() not in _lower_map:
        return f"[错误] 不支持的 endpoint '{endpoint}' ({', '.join(_MARKET_ENDPOINTS)})。"
    spec = _MARKET_ENDPOINTS[_lower_map[endpoint.lower()]]
    path = spec["path"]
    if path == "/:manifestId/detail":
        if not manifest_id:
            return "[错误] detail 需提供 manifest_id。"
        path = f"/{manifest_id}/detail"
    elif path == "/rankList/index":
        path = f"/rankList/index?count={int(count)}" + (f"&tagId={urllib.parse.quote(tag_id)}" if tag_id else "")
    elif path == "/rankList/more":
        path = f"/rankList/more?count={int(count)}" + (f"&tagId={urllib.parse.quote(tag_id)}" if tag_id else "")
    elif path == "/query":
        qs = []
        if keyword:
            qs.append(f"keyWord={urllib.parse.quote(keyword)}")
        qs.append(f"pageSize={int(page_size)}")
        qs.append(f"pageNum={int(page_num)}")
        path = "/query?" + "&".join(qs)
    url = _mcp_base().rstrip("/") + path
    status, body = _http_get(url, timeout=timeout)
    if status == 0:
        return body  # 网络错误文本
    try:
        data = json.loads(body)
        pretty = json.dumps(data, ensure_ascii=False, indent=2)
    except json.JSONDecodeError:
        pretty = body
    return f"[HTTP {status}] {pretty[:6000]}"


# ---------------------------------------------------------------- 工作区设置
def codearts_mcp_settings_read(ctx: ToolContext, workspace: str = "") -> str:
    """读取工作区 .codeartsdoer/mcp/mcp_settings.json (mcpServers + autoApprove)。"""
    ws = workspace or getattr(ctx, "workspace", "") or os.getcwd()
    p = _settings_path(ws)
    if not p.exists():
        return json.dumps({"path": str(p), "exists": False, "servers": []}, ensure_ascii=False)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return f"[错误] mcp_settings.json 不是合法 JSON: {exc}"
    servers = data.get("mcpServers", {}) if isinstance(data, dict) else {}
    return json.dumps({"path": str(p), "exists": True, "servers": servers,
                       "count": len(servers)}, ensure_ascii=False, indent=2)


def codearts_mcp_settings_write(ctx: ToolContext, servers_json: str, workspace: str = "",
                                auto_approve: bool = False) -> str:
    """写入工作区 .codeartsdoer/mcp/mcp_settings.json (mcpServers 合并)。

    servers_json: JSON 对象 {serverName: {command|url, args?, env?, autoApprove?}}。
    仅合并/新增, 不删除已有服务器 (最小侵入); 需真实 workspace 才落盘。
    """
    ws = workspace or getattr(ctx, "workspace", "") or ""
    if not ws:
        return "[错误] 未提供 workspace, 无法定位 .codeartsdoer/mcp/mcp_settings.json。"
    try:
        servers = json.loads(servers_json)
        if not isinstance(servers, dict):
            return "[错误] servers_json 必须是 JSON 对象 {name: config}。"
    except json.JSONDecodeError as exc:
        return f"[错误] servers_json 不是合法 JSON: {exc}"
    p = _settings_path(ws)
    existing: dict[str, Any] = {}
    if p.exists():
        try:
            existing = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(existing, dict):
                existing = {}
        except json.JSONDecodeError:
            existing = {}
    merged_servers = {**existing.get("mcpServers", {}), **servers}
    existing["mcpServers"] = merged_servers
    if auto_approve:
        existing["autoApprove"] = True
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    return json.dumps({"path": str(p), "written": True, "servers": len(merged_servers)},
                      ensure_ascii=False)


def codearts_mcp_settings_status(ctx: ToolContext, workspace: str = "") -> str:
    """CodeArts MCP 服务器管理状态 (配置存在性 + 协议面目录)。"""
    ws = workspace or getattr(ctx, "workspace", "") or os.getcwd()
    p = _settings_path(ws)
    read = json.loads(codearts_mcp_settings_read(ctx, ws))
    return json.dumps({
        "config_path": str(p),
        "config_exists": read.get("exists", False),
        "configured_servers": read.get("count", 0),
        "protocol_surface": _MCP_PROTOCOL_SURFACE,
        "market_base": _mcp_base(),
    }, ensure_ascii=False, indent=2)


# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("codearts_mcp_market_catalog", codearts_mcp_market_catalog,
     "CodeArts MCP 市场目录 (参考 codebot extension.js 端点 + McpController 操作面)。",
     {}),
    ("codearts_mcp_market_query", codearts_mcp_market_query,
     "查询 CodeArts MCP 市场 (真实 REST 调用): categories|query|detail|rankList_index|"
     "rankList_more|tags|publisher。",
     {"endpoint": "categories|query|detail|rankList_index|rankList_more|tags|publisher",
      "manifest_id": "detail 用 manifest id", "count": "rankList 条数 (默认 3)",
      "tag_id": "可选 tag id", "keyword": "query 关键字", "page_size": "query 页大小 (默认 20)",
      "page_num": "query 页码 (默认 1)", "timeout": "超时秒数 (默认 30)"}),
    ("codearts_mcp_settings_read", codearts_mcp_settings_read,
     "读取工作区 .codeartsdoer/mcp/mcp_settings.json (mcpServers + autoApprove)。",
     {"workspace": "可选工作区路径 (默认取 ctx.workspace)"}),
    ("codearts_mcp_settings_write", codearts_mcp_settings_write,
     "写入工作区 .codeartsdoer/mcp/mcp_settings.json (mcpServers 合并新增, 需真实 workspace)。",
     {"servers_json": "JSON 对象 {serverName: {command|url, args?, env?, autoApprove?}}",
      "workspace": "工作区路径", "auto_approve": "是否启用 autoApprove (bool)"}),
    ("codearts_mcp_settings_status", codearts_mcp_settings_status,
     "CodeArts MCP 服务器管理状态 (配置存在性 + 协议面目录)。",
     {"workspace": "可选工作区路径 (默认取 ctx.workspace)"}),
]


class CodeArtsMcpMarketPlugin(Plugin):
    """参考 CodeArts Agent MCP 市场目录 + MCP 服务器管理 (REST/JSON 桥接)。"""

    name = "deep_integration.codearts_mcp_market"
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
                handler=handler, group="codearts_mcp_market",
            ))


__all__ = [
    "CodeArtsMcpMarketPlugin",
    "codearts_mcp_market_catalog", "codearts_mcp_market_query",
    "codearts_mcp_settings_read", "codearts_mcp_settings_write",
    "codearts_mcp_settings_status",
]
