"""深度融入 - Trae integrations-extended 外部服务面 (参考 byted-icube.integrations-extended)。

能力参考: ``F:\\Trae CN\\resources\\app\\extensions\\byted-icube.integrations-extended\\
{dist/extension.js, package.json}`` (version 0.0.4)。

能力面 (均只读目录/端点目录, 离线可用):
1. **Supabase Management API**: openapi-fetch 到 ``https://api.supabase.com``;
   executeSql / listTables / listMigrations / applyMigration / listOrganizations /
   getOrganization / listProjects / getProject / pauseProject / restoreProject /
   getAnonKey / getAPIKeys (``GET /v1/organizations``, ``GET /v1/projects`` 已确认)。
2. **Stripe SDK**: 全量 REST 客户端 + webhook 签名校验。
3. **LLM 配置**: getConfig / setConfig / checkConfig / deleteConfig。
4. **Figma 转代码**: ``icube.figma.transform`` (@ies/semi-d2c-figma +
   @ies/semi-d2c-preset-figma, Semi 设计 → CSS/Tailwind, skia 原生渲染)。
5. **Lark CLI 管理器**: install / checkUpdate / getCliStatus / linkCli (npm 安装 lark-cli,
   捆绑 Node 24 / bundled tarball 安装)。

工具: ``trae_integrations_catalog`` / ``trae_integrations_endpoints``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_PACKAGE_DIR = Path(
    r"F:\Trae CN\resources\app\extensions\byted-icube.integrations-extended"
)

# 参考 extension.js: Supabase Management API 方法 + 端点
_SUPABASE = {
    "base_url": "https://api.supabase.com",
    "client": "openapi-fetch (@supabase/mcp-utils)",
    "methods": [
        "executeSql", "listTables", "listMigrations", "applyMigration",
        "listOrganizations", "getOrganization", "listProjects", "getProject",
        "pauseProject", "restoreProject", "getAnonKey", "getAPIKeys",
    ],
    "confirmed_endpoints": ["GET /v1/organizations", "GET /v1/projects"],
    "project_query": "POST /v1/projects/{ref}/database/query",
}

_STRIPE = {
    "client": "stripe (SDK REST 客户端)",
    "features": ["webhook 签名校验 (webhook/signatures)", "REST 客户端全量"],
}

_LLM_CONFIG = {
    "commands": ["getConfig", "setConfig", "checkConfig", "deleteConfig"],
}

_FIGMA = {
    "transform_command": "icube.figma.transform",
    "engines": ["@ies/semi-d2c-figma", "@ies/semi-d2c-preset-figma"],
    "output": "CSS / Tailwind (Semi 设计 → 代码)",
    "native_render": "skia (@napi-rs/canvas)",
}

_LARK = {
    "commands": ["install", "checkUpdate", "getCliStatus", "linkCli"],
    "package": "lark-cli",
    "npm": "npm 安装 (useBundledInstall: 捆绑 tarball, 捆绑 Node 24)",
    "path": "动态 PATH 包装器",
}


def _package_meta() -> dict[str, Optional[str]]:
    pj = _PACKAGE_DIR / "package.json"
    if not pj.exists():
        return {}
    try:
        import json as _j
        d = _j.loads(pj.read_text(encoding="utf-8"))
        return {"name": d.get("name"), "version": d.get("version"),
                "dependencies": sorted(d.get("dependencies", {}).keys())}
    except Exception:
        return {}


def trae_integrations_catalog(ctx: ToolContext) -> str:
    """Trae integrations-extended 外部服务面目录 (参考 extension.js + package.json)。"""
    return json.dumps({
        "supabase": _SUPABASE,
        "stripe": _STRIPE,
        "llm_config": _LLM_CONFIG,
        "figma_d2c": _FIGMA,
        "lark_cli": _LARK,
        "package": _package_meta(),
    }, ensure_ascii=False, indent=2)


def trae_integrations_endpoints(ctx: ToolContext, service: str = "") -> str:
    """查询 Trae integrations-extended 某服务的端点/方法面 (参考 extension.js)。"""
    service = (service or "").lower()
    catalog = {"supabase": _SUPABASE, "stripe": _STRIPE, "llm_config": _LLM_CONFIG,
               "figma_d2c": _FIGMA, "lark_cli": _LARK}
    if service:
        if service not in catalog:
            return f"[错误] 未知服务 '{service}' (supabase|stripe|llm_config|figma_d2c|lark_cli)。"
        return json.dumps(catalog[service], ensure_ascii=False, indent=2)
    return json.dumps({k: v for k, v in catalog.items()}, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("trae_integrations_catalog", trae_integrations_catalog,
     "Trae integrations-extended 外部服务面目录 (参考 Supabase/Stripe/LLM 配置/"
     "Figma d2c/Lark CLI)。", {}),
    ("trae_integrations_endpoints", trae_integrations_endpoints,
     "查询 Trae integrations-extended 某服务的端点/方法面 (参考 extension.js)。",
     {"service": "supabase|stripe|llm_config|figma_d2c|lark_cli"}),
]


class TraeIntegrationsPlugin(Plugin):
    """参考 Trae integrations-extended 外部服务面 (Supabase/Stripe/Figma d2c/Lark CLI)。"""

    name = "deep_integration.trae_integrations"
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
                handler=handler, group="trae_integrations",
            ))


__all__ = [
    "TraeIntegrationsPlugin",
    "trae_integrations_catalog", "trae_integrations_endpoints",
]
