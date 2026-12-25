"""深度融入第五轮 - ZCode node-repl-host 域桥契约 (参考 packages/node-repl-host)。

能力参考: ``G:\\ZCODE\\resources\\glm\\packages\\node-repl-host\\
{README.md, .zcode-plugin/plugin.json, dist/build-identity.json, dist/mcp/server.js (4.8MB)}``。

能力面 (纯目录/契约, 可离线):
1. **宿主契约**: ``node_repl`` 共享运行时, 只有一个 ``js`` 工具 + 两个域桥
   (Browser Use / Computer Use); 注册由 CLI 核心 ``bootstrap/src/app/built-in-node-repl.ts``
   判定 (``cua`` 或 ``cua`` 任一启用即加载); SEA 发布清单
   ``OFFICIAL_BROWSER_USE_REQUIRED_SEED_PATHS`` 含 ``dist/mcp/server.js`` +
   ``scripts/computer-use-client.mjs``。
2. **域桥**: browser-bridge / cua-bridge / cua-broker / tool-contract / result。
3. **产物身份**: cuaHelperBuildId ``pipeline-337296-2681f4af`` (build-identity.json);
   plugin.json version 0.7.0, 非用户可见。

工具: ``zcode_node_repl_host_catalog`` / ``zcode_node_repl_bridge`` /
``zcode_node_repl_seed_paths``。
"""

from __future__ import annotations

from typing import Any
import json
from pathlib import Path

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_PACKAGE = Path(r"G:\ZCODE\resources\glm\packages\node-repl-host")

# 参考 README: 宿主契约 + 域桥
_BRIDGES = {
    "browser_bridge": "Browser Use 域桥 (js 执行面 + 浏览器语义)",
    "cua_bridge": "Computer Use 域桥 (js 执行面 + AX/元素语义)",
    "cua_broker": "CUA 代理 (host 端协商)",
    "tool_contract": "工具契约 (node_repl 工具签名)",
    "result": "结果封套 (js 执行结果 → 域桥回传)",
}

# 参考 README: 注册判定 (bootstrap/src/app/built-in-node-repl.ts)
_REGISTRATION = {
    "host_package": "@zcode/node-repl-host",
    "tools": ["js"],
    "gate": "cua 或 browser-use 任一启用 (built-in-node-repl.ts)",
    "plugin_manifest": "not user-facing, 不进 marketplace",
}

# 参考 README: SEA 发布清单
_SEED_PATHS = [
    "dist/mcp/server.js",
    "scripts/computer-use-client.mjs",
]

# 参考 build-identity.json
_BUILD_IDENTITY = {
    "cuaHelperBuildId": "pipeline-337296-2681f4af",
}


def _plugin_json() -> dict:
    p = _PACKAGE / ".zcode-plugin" / "plugin.json"
    try:
        data: dict[Any, Any] = json.loads(p.read_text(encoding="utf-8"))
        return data
    except (OSError, json.JSONDecodeError):
        return {}


def zcode_node_repl_host_catalog(ctx: ToolContext) -> str:
    """ZCode node-repl-host 宿主契约目录 (参考 README + plugin.json + build-identity)。"""
    meta = _plugin_json()
    return json.dumps({
        "host": _REGISTRATION,
        "bridges": _BRIDGES,
        "seed_paths": _SEED_PATHS,
        "build_identity": _BUILD_IDENTITY,
        "plugin_manifest": {
            "name": meta.get("name"), "version": meta.get("version"),
            "description": meta.get("description"),
        },
        "package_dir_exists": _PACKAGE.is_dir(),
    }, ensure_ascii=False, indent=2)


def zcode_node_repl_bridge(ctx: ToolContext, name: str = "") -> str:
    """查询单个 node-repl 域桥契约 (参考 README bridge 面)。"""
    name = (name or "").strip()
    if not name:
        return json.dumps(_BRIDGES, ensure_ascii=False, indent=2)
    if name not in _BRIDGES:
        return f"[错误] 未知域桥 '{name}' ({', '.join(_BRIDGES)})。"
    return json.dumps({"name": name, "contract": _BRIDGES[name]},
                      ensure_ascii=False, indent=2)


def zcode_node_repl_seed_paths(ctx: ToolContext) -> str:
    """SEA 发布清单种子路径 (参考 OFFICIAL_BROWSER_USE_REQUIRED_SEED_PATHS)。"""
    server = _PACKAGE / "dist" / "mcp" / "server.js"
    return json.dumps({
        "seed_paths": _SEED_PATHS,
        "exists": {
            "server_js": server.exists(),
            "server_size": server.stat().st_size if server.exists() else 0,
        },
    }, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("zcode_node_repl_host_catalog", zcode_node_repl_host_catalog,
     "ZCode node-repl-host 宿主契约目录 (参考 README: node_repl 共享运行时 + "
     "Browser/CUA 域桥 + 注册判定 + 产物身份)。", {}),
    ("zcode_node_repl_bridge", zcode_node_repl_bridge,
     "查询单个 node-repl 域桥契约 (参考 README bridge 面)。",
     {"name": "browser_bridge|cua_bridge|cua_broker|tool_contract|result"}),
    ("zcode_node_repl_seed_paths", zcode_node_repl_seed_paths,
     "SEA 发布清单种子路径 (参考 OFFICIAL_BROWSER_USE_REQUIRED_SEED_PATHS)。", {}),
]


class ZCodeNodeReplHostPlugin(Plugin):
    """参考 ZCode node-repl-host (node_repl 共享宿主 + 域桥契约)。"""

    name = "deep_integration.zcode_node_repl_host"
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
                handler=handler, group="zcode_node_repl_host",
            ))


__all__ = [
    "ZCodeNodeReplHostPlugin",
    "zcode_node_repl_host_catalog", "zcode_node_repl_bridge",
    "zcode_node_repl_seed_paths",
]
