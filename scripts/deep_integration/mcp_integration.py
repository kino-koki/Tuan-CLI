"""深度融入 - MCP 服务器集成 (ZCode 插件 MCP + Coze Go daemon)。

从 ZCode (G:\\ZCODE) 的 plugin.json 和 Coze (H:\\Coze) 的 coze-daemon 提取 MCP 服务器声明,
集成到 Tuan-CLI 的 MCP 配置。

ZCode MCP 服务器:
- node_repl: JS 执行 (browser-use + computer-use 共享)
- documents: DOCX 文档制作
- pdf: PDF 制作
- presentations: PPTX 制作
- spreadsheets: XLSX 制作
- image-search: 图片搜索 (HTTP + JWT)
- sites: 站点发布
- android-emulator: Android 模拟器

Coze MCP 服务器:
- coze-daemon: Go 二进制 MCP 服务器
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

# Tuan-CLI 主目录 (用户级配置)
TUAN_HOME = Path.home() / ".tuan"
TUAN_CONFIG = TUAN_HOME / "config.json"

# ZCode 插件目录
ZCODE_PACKAGES = Path("G:/ZCODE/resources/glm/packages")
ZCODE_NODE = Path("G:/ZCODE/resources/glm/node-runtime")

# Coze 二进制
COZE_DAEMON = Path("H:/Coze/versions/1.1.46/resources/coze-daemon/coze-daemon.exe")


def find_node() -> Optional[str]:
    """查找 Node.js 可执行文件。"""
    # DSH bundled
    for candidate in (
        r"C:\Users\seewo\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe",
    ):
        if Path(candidate).exists():
            return candidate
    return shutil_which("node")


def shutil_which(cmd: str) -> Optional[str]:
    import shutil
    try:
        return shutil.which(cmd)
    except Exception:
        return None


def extract_zcode_mcp_servers() -> list[dict[str, Any]]:
    """从 ZCode 插件 plugin.json 提取 MCP 服务器声明。"""
    servers: list[dict[str, Any]] = []
    if not ZCODE_PACKAGES.is_dir():
        return servers

    node = find_node()
    if node is None:
        return servers

    for plugin_json in ZCODE_PACKAGES.rglob("plugin.json"):
        try:
            data = json.loads(plugin_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        mcp = data.get("mcpServers", {})
        if not isinstance(mcp, dict):
            continue
        plugin_name = plugin_json.parent.parent.name  # plugin dir
        for server_name, server_conf in mcp.items():
            if not isinstance(server_conf, dict):
                continue
            # 提取命令和参数
            command = server_conf.get("command", "")
            args = server_conf.get("args", [])
            if isinstance(args, str):
                args = [args]

            # 替换 ${ZCODE_PLUGIN_ROOT} 占位符
            plugin_root = str(ZCODE_PACKAGES / plugin_name)
            resolved_args = []
            for arg in args:
                if isinstance(arg, str):
                    arg = arg.replace("${ZCODE_PLUGIN_ROOT}", plugin_root)
                    arg = arg.replace("${ZCODE_PROJECT_DIR}", os.getcwd())
                resolved_args.append(arg)

            servers.append({
                "name": f"zcode_{server_name}",
                "command": node,
                "args": resolved_args,
                "env": {},
                "source": f"ZCode plugin: {plugin_name}",
            })
    return servers


def extract_coze_mcp_server() -> list[dict[str, Any]]:
    """从 Coze 提取 MCP 服务器 (coze-daemon Go 二进制)。"""
    if not COZE_DAEMON.exists():
        return []
    return [{
        "name": "coze_daemon",
        "command": str(COZE_DAEMON),
        "args": [],
        "env": {},
        "source": "Coze (ByteDance)",
    }]


def merge_mcp_servers(existing: list[dict[str, Any]],
                      new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """合并 MCP 服务器配置, 按名称去重 (新配置优先)。"""
    merged: Dict[str, dict[str, Any]] = {}
    for server in existing:
        name = server.get("name", "")
        if name:
            merged[name] = server
    for server in new:
        name = server.get("name", "")
        if name:
            merged[name] = server
    return list(merged.values())


def load_tuan_config() -> dict[str, Any]:
    """加载 Tuan-CLI 配置。"""
    if TUAN_CONFIG.exists():
        try:
            return json.loads(TUAN_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return {}


def save_tuan_config(config: dict[str, Any]) -> None:
    """保存 Tuan-CLI 配置。"""
    TUAN_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    TUAN_CONFIG.write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    """主入口: 集成 ZCode/Coze MCP 服务器到 Tuan-CLI 配置。"""
    print("=" * 60)
    print("深度融入: MCP 服务器集成 (ZCode / Coze)")
    print("=" * 60)

    # 1. 提取 ZCode MCP
    zcode_servers = extract_zcode_mcp_servers()
    print(f"\n[ZCode] 发现 {len(zcode_servers)} 个 MCP 服务器:")
    for s in zcode_servers:
        print(f"  - {s['name']} ({s.get('source', '')})")

    # 2. 提取 Coze MCP
    coze_servers = extract_coze_mcp_server()
    print(f"\n[Coze] 发现 {len(coze_servers)} 个 MCP 服务器:")
    for s in coze_servers:
        print(f"  - {s['name']} ({s.get('source', '')})")

    # 3. 合并到 Tuan-CLI 配置
    all_new = zcode_servers + coze_servers
    config = load_tuan_config()

    existing = config.get("mcp", {}).get("servers", [])
    if isinstance(existing, dict):
        existing = list(existing.values())
    elif not isinstance(existing, list):
        existing = []

    merged = merge_mcp_servers(existing, all_new)
    print(f"\n[Tuan] 原有 MCP 服务器: {len(existing)}, 合并后: {len(merged)}")

    # 保存 (保持 mcp.servers 为 dict 格式)
    if "mcp" not in config:
        config["mcp"] = {}
    config["mcp"]["servers"] = {s["name"]: s for s in merged}

    save_tuan_config(config)
    print(f"已保存配置: {TUAN_CONFIG}")
    print(f"总计 MCP 服务器: {len(merged)}")

    # 4. 汇总
    print(f"\n{'=' * 60}")
    print("MCP 服务器集成完成!")
    print(f"  新增: {len(all_new)}")
    print(f"  总计: {len(merged)}")
    print("=" * 60)


if __name__ == "__main__":
    main()
