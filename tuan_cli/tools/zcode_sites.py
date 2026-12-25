"""深度融入 - ZCode Sites 静态站点托管 (参考 zcode-site-plugin)。

能力参考:
- ``G:\\ZCODE\\resources\\glm\\packages\\zcode-site-plugin\\scripts\\zcode-site.mjs``
- ``G:\\ZCODE\\resources\\glm\\packages\\zcode-site-plugin\\dist\\server.mjs``
- ``commands\\site-*.md`` (8 命令) / ``skills\\site-deploy\\SKILL.md``

能力面 (均只读目录, 离线可用):
1. **CLI 子命令 (13)**: deploy / status / logs / offline / online / usage / list /
   rename / badge / instance / analytics / prefix / delete。
2. **云端 API (参考 zcode-site.mjs)**: ``GET|POST /api/v1/sites``、
   ``GET|PATCH|DELETE /api/v1/sites/:id``、``POST /api/v1/sites/:siteId/deployments``、
   ``GET .../deployments/:id``、``PUT .../deployments/:id/package`` (gzip)、
   ``GET .../deployments/:id/logs``、``GET /api/v1/sites/usage``、
   ``GET .../analytics?range=24h|7d|30d``。
3. **MCP 工具 (3)**: rename_site / set_site_badge / delete_site。
4. **鉴权**: ``ZCODE_OFFICIAL_ENDPOINT`` (UDS/命名管道) + ``ZCODE_OFFICIAL_ENDPOINT_TOKEN``。

工具: ``zcode_sites_cli_catalog`` / ``zcode_sites_api_catalog`` / ``zcode_sites_status``。
"""

from __future__ import annotations

from typing import Callable

import json
import os
from pathlib import Path

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_SITE_PLUGIN = Path(r"G:\ZCODE\resources\glm\packages\zcode-site-plugin")

# 参考 zcode-site.mjs: CLI 子命令 (13)
_SITE_CLI = ["deploy", "status", "logs", "offline", "online", "usage", "list",
             "rename", "badge", "instance", "analytics", "prefix", "delete"]

# 参考 zcode-site.mjs: 云端 API (模板)
_SITE_API = {
    "sites": {
        "list_create": "GET|POST /api/v1/sites",
        "get_patch_delete": "GET|PATCH|DELETE /api/v1/sites/:id",
        "usage": "GET /api/v1/sites/usage",
        "analytics": "GET /api/v1/sites/:siteId/analytics?range=24h|7d|30d",
    },
    "deployments": {
        "create": "POST /api/v1/sites/:siteId/deployments",
        "get": "GET /api/v1/sites/:siteId/deployments/:id",
        "package": "PUT /api/v1/sites/:siteId/deployments/:id/package (gzip)",
        "logs": "GET /api/v1/sites/:siteId/deployments/:id/logs",
    },
}

# 参考 server.mjs TOOLS (3)
_SITE_MCP_TOOLS = ["rename_site", "set_site_badge", "delete_site"]

# 鉴权 (参考 zcode-site.mjs)
_SITE_AUTH = {
    "endpoint_env": "ZCODE_OFFICIAL_ENDPOINT (UDS/命名管道)",
    "token_env": "ZCODE_OFFICIAL_ENDPOINT_TOKEN",
}


def zcode_sites_cli_catalog(ctx: ToolContext) -> str:
    """ZCode Sites 静态站点托管 CLI 面 (参考 zcode-site.mjs 13 子命令)。"""
    return json.dumps({
        "cli_subcommands": _SITE_CLI,
        "mcp_tools": _SITE_MCP_TOOLS,
        "auth": _SITE_AUTH,
        "commands": ["site-deploy", "site-status", "site-logs", "site-offline",
                     "site-online", "site-usage", "site-list", "site-rename",
                     "site-badge", "site-instance", "site-analytics", "site-prefix",
                     "site-delete"],
    }, ensure_ascii=False, indent=2)


def zcode_sites_api_catalog(ctx: ToolContext) -> str:
    """ZCode Sites 云端 API 端点目录 (参考 zcode-site.mjs)。"""
    return json.dumps(_SITE_API, ensure_ascii=False, indent=2)


def zcode_sites_status(ctx: ToolContext) -> str:
    """ZCode Sites 托管插件状态 (探测 zcode-site.mjs + server.mjs + 鉴权 env)。"""
    script = _SITE_PLUGIN / "scripts" / "zcode-site.mjs"
    server = _SITE_PLUGIN / "dist" / "server.mjs"
    return json.dumps({
        "plugin_dir": str(_SITE_PLUGIN),
        "cli_script": script.exists(),
        "mcp_server": server.exists(),
        "auth_configured": bool(os.environ.get("ZCODE_OFFICIAL_ENDPOINT")),
        "api": _SITE_API,
        "cli_subcommands": _SITE_CLI,
    }, ensure_ascii=False, indent=2)


# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str] 契约。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("zcode_sites_cli_catalog", zcode_sites_cli_catalog,
     "ZCode Sites 静态站点托管 CLI 面 (参考 zcode-site.mjs 13 子命令 + 3 MCP 工具 + 鉴权)。",
     {}),
    ("zcode_sites_api_catalog", zcode_sites_api_catalog,
     "ZCode Sites 云端 API 端点目录 (参考 zcode-site.mjs: sites/deployments/analytics)。",
     {}),
    ("zcode_sites_status", zcode_sites_status,
     "ZCode Sites 托管插件状态 (探测 zcode-site.mjs + server.mjs + 鉴权 env)。", {}),
]


class ZCodeSitesPlugin(Plugin):
    """参考 ZCode Sites 静态站点托管 (zcode-site-plugin CLI + 云端 API + MCP 工具)。"""

    name = "deep_integration.zcode_sites"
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
                handler=handler, group="zcode_sites",
            ))


__all__ = [
    "ZCodeSitesPlugin",
    "zcode_sites_cli_catalog", "zcode_sites_api_catalog", "zcode_sites_status",
]
