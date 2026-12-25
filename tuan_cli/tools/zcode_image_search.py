"""深度融入第五轮 - ZCode 远程 image-search MCP 端点 (参考 .mcp.json)。

能力参考: ``G:\\ZCODE\\resources\\glm\\packages\\image-search-plugin\\.mcp.json``。

能力面 (纯端点目录, 可离线):
- HTTP MCP server: ``${ZCODE_BASE_URL}/api/v1/mcp/server/image_search``
- auth: type ``zcode_official`` / provider ``jwt_token``; timeoutMs 90000。

工具: ``zcode_image_search_profile`` / ``zcode_image_search_endpoint``。
"""

from __future__ import annotations

import json
from typing import Any, TypedDict

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

class ImageSearchProfile(TypedDict):
    """远程 MCP 端点目录的固定字段 (url 必须是 str 才能 .replace)。"""
    type: str
    url: str
    auth: dict[str, str]
    timeoutMs: int


_PROFILE: ImageSearchProfile = {
    "type": "http",
    "url": "${ZCODE_BASE_URL}/api/v1/mcp/server/image_search",
    "auth": {"type": "zcode_official", "provider": "jwt_token"},
    "timeoutMs": 90000,
}


def zcode_image_search_profile(ctx: ToolContext) -> str:
    """ZCode 远程 image-search MCP 配置 (参考 .mcp.json)。"""
    return json.dumps({
        "mcp_server": {"image_search": _PROFILE},
        "source": "packages/image-search-plugin/.mcp.json",
    }, ensure_ascii=False, indent=2)


def zcode_image_search_endpoint(ctx: ToolContext, base_url: str = "") -> str:
    """解析 image-search MCP 端点 (替换 ${ZCODE_BASE_URL} 占位符)。"""
    base = (base_url or "").strip().rstrip("/")
    url = _PROFILE["url"]
    if base:
        url = url.replace("${ZCODE_BASE_URL}", base)
    return json.dumps({
        "endpoint": url,
        "resolved": "${ZCODE_BASE_URL}" not in url,
        "auth": _PROFILE["auth"],
        "timeout_ms": _PROFILE["timeoutMs"],
    }, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("zcode_image_search_profile", zcode_image_search_profile,
     "ZCode 远程 image-search MCP 配置 (参考 .mcp.json: http + zcode_official/jwt_token "
     "+ timeoutMs 90000)。", {}),
    ("zcode_image_search_endpoint", zcode_image_search_endpoint,
     "解析 image-search MCP 端点 (替换 ${ZCODE_BASE_URL} 占位符)。",
     {"base_url": "ZCODE_BASE_URL 值 (可选)"}),
]


class ZCodeImageSearchPlugin(Plugin):
    """参考 ZCode image-search-plugin 远程 MCP 端点。"""

    name = "deep_integration.zcode_image_search"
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
                handler=handler, group="zcode_image_search",
            ))


__all__ = [
    "ZCodeImageSearchPlugin",
    "zcode_image_search_profile", "zcode_image_search_endpoint",
]
