"""深度融入 - ZCode 内置插件注册表工具 (Python 重写)。

能力参考: G:\\ZCODE\\resources\\glm\\packages (ZCode headless 内置插件目录)
  每个插件一个子目录, 含 .zcode-plugin/plugin.json 或 package.json:
    android-emulator-plugin  -> android-emulator 0.1.1
    browser-use-plugin       -> browser-use 0.5.1
    design-plugin            -> @zcode/design-plugin 0.7.2
    documents-plugin         -> @zcode/documents-plugin 0.2.2
    image-search-plugin      -> @zcode/image-search-plugin 0.1.1
    ios-simulator-plugin     -> ios-simulator 0.1.0
    node-repl-host           -> node-repl-host 0.7.0
    pdf-plugin               -> @zcode/pdf-plugin 0.2.3
    plugin-creator-plugin    -> plugin-creator 0.1.1
    presentations-plugin     -> @zcode/presentations-plugin 0.2.2
    restore-legacy-sessions-plugin -> restore-legacy-sessions 0.1.0
    skill-creator-plugin     -> skill-creator 0.1.0
    spreadsheets-plugin      -> @zcode/spreadsheets-plugin 0.2.2
    visualize-plugin         -> visualize 0.1.2
    zcode-cua-plugin         -> computer-use 0.6.5
    zcode-guide-plugin       -> zcode-guide 0.3.0
    zcode-site-plugin        -> @zcode/zcode-site-plugin 0.5.1

本模块把该插件注册表暴露为 tuan Agent 工具 (纯文件解析, 无 ZCode 运行时依赖):
  - zcode_plugin_list  -> 枚举全部内置插件 (name/version/description/目录)
  - zcode_plugin_info  -> 单个插件详情 (读取 plugin.json/package.json + README 摘要)
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ZCode headless 内置插件根目录 (含各 plugin 子目录); 可用环境变量覆盖。
_DEFAULT_PACKAGES = Path(r"G:\ZCODE\resources\glm\packages")


def _packages_root() -> Optional[Path]:
    """定位 ZCode 内置插件根目录 (环境变量优先, 再探测默认路径)。"""
    env = os.environ.get("TUAN_ZCODE_PACKAGES")
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    if _DEFAULT_PACKAGES.exists():
        return _DEFAULT_PACKAGES
    return None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data
    except (OSError, json.JSONDecodeError):
        return {}


def _plugin_meta(plugin_dir: Path) -> dict[str, Any]:
    """读取单个插件的元数据 (plugin.json 优先, 回退 package.json)。

    同时暴露该插件解编译模块的完整能力面: mcp_servers / agents / commands / hooks / skills。
    """
    meta: dict[str, Any] = {"dir": plugin_dir.name}
    pj = plugin_dir / ".zcode-plugin" / "plugin.json"
    if pj.exists():
        data = _read_json(pj)
        meta["name"] = data.get("name", plugin_dir.name)
        meta["version"] = data.get("version", "")
        meta["description"] = data.get("description", "")
        meta["skills"] = data.get("skills", "")
        mcp = data.get("mcpServers") or {}
        if mcp:
            meta["mcp_servers"] = {
                k: {"type": v.get("type", ""), "command": v.get("command", ""),
                    "url": v.get("url", "")} for k, v in mcp.items()
                if isinstance(v, dict)
            }
        meta["agents"] = bool((plugin_dir / "agents").is_dir())
        meta["commands"] = bool((plugin_dir / "commands").is_dir())
        meta["hooks"] = bool((plugin_dir / "hooks").is_dir())
        ucfg = data.get("userConfig") or {}
        if ucfg:
            meta["user_config"] = sorted(ucfg.keys())
    else:
        pkg = plugin_dir / "package.json"
        if pkg.exists():
            data = _read_json(pkg)
            name = data.get("name", plugin_dir.name)
            meta["name"] = name.split("/")[-1] if isinstance(name, str) else plugin_dir.name
            meta["version"] = data.get("version", "")
            meta["description"] = data.get("description", "")
            meta["package_name"] = name
        else:
            meta["name"] = plugin_dir.name
    return meta


def zcode_plugin_list(ctx: ToolContext, verbose: bool = True) -> str:
    """枚举 ZCode 全部内置插件 (参考 glm/packages 插件注册表)。"""
    root = _packages_root()
    if root is None:
        return json.dumps({"available": False, "reason": "ZCode packages 目录未找到"},
                          ensure_ascii=False, indent=2 if verbose else None)
    plugins: list[dict[str, Any]] = []
    for sub in sorted(root.iterdir()):
        if not sub.is_dir() or sub.name == "node_modules":
            continue
        meta = _plugin_meta(sub)
        if "description" not in meta and not meta.get("name"):
            continue
        plugins.append(meta)
    result = {"available": True, "root": str(root), "count": len(plugins), "plugins": plugins}
    return json.dumps(result, ensure_ascii=False, indent=2 if verbose else None)


def zcode_plugin_info(ctx: ToolContext, name: str = "") -> str:
    """单个 ZCode 内置插件详情 (参考插件清单 + README 摘要)。"""
    root = _packages_root()
    if root is None:
        return "[不可用] 未检测到 ZCode packages 目录 (设置 TUAN_ZCODE_PACKAGES)。"
    if not name:
        return "[错误] 请提供插件名 (如 browser-use)"
    # 名字可匹配插件目录名或 plugin 名。
    target: Optional[Path] = None
    for sub in sorted(root.iterdir()):
        if not sub.is_dir() or sub.name == "node_modules":
            continue
        meta = _plugin_meta(sub)
        if name in (sub.name, meta.get("name"), meta.get("package_name", "")):
            target = sub
            break
    if target is None:
        return json.dumps({"found": False, "name": name}, ensure_ascii=False)
    meta = _plugin_meta(target)
    # README 摘要 (前 60 行)
    readme = target / "README.md"
    summary = ""
    if readme.exists():
        try:
            summary = "\n".join(readme.read_text(encoding="utf-8").splitlines()[:60])
        except OSError:
            summary = ""
    result = {"found": True, **meta, "readme_excerpt": summary}
    return json.dumps(result, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("zcode_plugin_list", zcode_plugin_list,
     "ZCode 内置插件注册表 (参考 glm/packages): 枚举全部 18 个官方插件的 name/version/description。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("zcode_plugin_info", zcode_plugin_info,
     "ZCode 单个内置插件详情 (参考 plugin.json/package.json + README): 按插件名查询元数据与摘要。",
     {"name": "插件名 (如 browser-use / documents / computer-use)"}),
]


class ZCodePluginsPlugin(Plugin):
    """参考 ZCode 内置插件注册表 (Python 重写)。"""

    name = "deep_integration.zcode_plugins"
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
                    "required": ["name"] if "name" in props else [],
                },
                handler=handler, group="zcode_plugins",
            ))


__all__ = [
    "ZCodePluginsPlugin",
    "zcode_plugin_list", "zcode_plugin_info",
]
