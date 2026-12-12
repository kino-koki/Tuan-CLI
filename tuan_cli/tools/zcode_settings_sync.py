"""深度融入 - ZCode 跨 Agent 生态同步引擎 (参考 host/index.js settings-sync)。

能力参考: ``F:\\Tuan-CLI\\.decompiler\\src\\zcode\\out\\host\\index.js``
(settings-sync 模块, 表变量 ``jU``/``zU`` + plugins/mcp 表)。

能力面 (均只读目录/探测, 可离线使用):
1. **16 个 Agent 生态** × {skills, commands, plugins} × {项目级 projectPath, 用户级
   globalPath}: claudeCode、codexCli、openCode、openClaw、augment、continue、goose、
   qwenCode、qode、qodeCn、windsurf、trae、traeCn、kiroCli、roo、codeBuddy。
2. **MCP 配置源** (12 生态, 含 ``agents``): projectFiles/globalFiles 文件路径 +
   format (mcpServersJson | codexToml | mcpJson)。
3. tuan ``ecosystem/`` 仅支持 **claude+hermes** 且只有 skills/agents/mcp;
   本模块补齐 commands/plugins 与其余 14 生态, 并提供真实磁盘探测。

工具: ``settings_sync_catalog`` / ``settings_sync_agent`` / ``settings_sync_detect``。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

# 参考 host/index.js jU 表 (skills, 16 生态)
_SKILLS = [
    ("claudeCode", [".claude", "skills"], [".claude", "skills"]),
    ("codexCli", [".codex", "skills"], [".codex", "skills"]),
    ("openCode", [".opencode", "skills"], [".config", "opencode", "skills"]),
    ("openClaw", ["skills"], [".openclaw", "skills"]),
    ("augment", [".augment", "skills"], [".augment", "skills"]),
    ("continue", [".continue", "skills"], [".continue", "skills"]),
    ("goose", [".goose", "skills"], [".config", "goose", "skills"]),
    ("qwenCode", [".qwen", "skills"], [".qwen", "skills"]),
    ("qode", [".qoder", "skills"], [".qoder", "skills"]),
    ("qodeCn", [".qoder", "skills"], [".qoder-cn", "skills"]),
    ("windsurf", [".windsurf", "skills"], [".codeium", "windsurf", "skills"]),
    ("trae", [".trae", "skills"], [".trae", "skills"]),
    ("traeCn", [".trae", "skills"], [".trae-cn", "skills"]),
    ("kiroCli", [".kiro", "skills"], [".kiro", "skills"]),
    ("roo", [".roo", "skills"], [".roo", "skills"]),
    ("codeBuddy", [".codebuddy", "skills"], [".codebuddy", "skills"]),
]

# 参考 zU 表 (commands, 15 生态: 无 traeCn 单独条目)
_COMMANDS = [
    ("claudeCode", [".claude", "commands"], [".claude", "commands"]),
    ("codexCli", [".codex", "commands"], [".codex", "commands"]),
    ("openCode", [".opencode", "commands"], [".config", "opencode", "commands"]),
    ("openClaw", ["commands"], [".openclaw", "commands"]),
    ("augment", [".augment", "commands"], [".augment", "commands"]),
    ("continue", [".continue", "commands"], [".continue", "commands"]),
    ("goose", [".goose", "commands"], [".config", "goose", "commands"]),
    ("qwenCode", [".qwen", "commands"], [".qwen", "commands"]),
    ("qode", [".qoder", "commands"], [".qoder", "commands"]),
    ("qodeCn", [".qoder", "commands"], [".qoder-cn", "commands"]),
    ("windsurf", [".windsurf", "commands"], [".codeium", "windsurf", "commands"]),
    ("trae", [".trae", "commands"], [".trae", "commands"]),
    ("kiroCli", [".kiro", "commands"], [".kiro", "commands"]),
    ("roo", [".roo", "commands"], [".roo", "commands"]),
    ("codeBuddy", [".codebuddy", "commands"], [".codebuddy", "commands"]),
]

# 参考 plugins 表 (15 生态, 与 commands 同结构)
_PLUGINS = [
    ("claudeCode", [".claude", "plugins"], [".claude", "plugins"]),
    ("codexCli", [".codex", "plugins"], [".codex", "plugins"]),
    ("openCode", [".opencode", "plugins"], [".config", "opencode", "plugins"]),
    ("openClaw", ["plugins"], [".openclaw", "plugins"]),
    ("augment", [".augment", "plugins"], [".augment", "plugins"]),
    ("continue", [".continue", "plugins"], [".continue", "plugins"]),
    ("goose", [".goose", "plugins"], [".config", "goose", "plugins"]),
    ("qwenCode", [".qwen", "plugins"], [".qwen", "plugins"]),
    ("qode", [".qoder", "plugins"], [".qoder", "plugins"]),
    ("qodeCn", [".qoder", "plugins"], [".qoder-cn", "plugins"]),
    ("windsurf", [".windsurf", "plugins"], [".codeium", "windsurf", "plugins"]),
    ("trae", [".trae", "plugins"], [".trae", "plugins"]),
    ("kiroCli", [".kiro", "plugins"], [".kiro", "plugins"]),
    ("roo", [".roo", "plugins"], [".roo", "plugins"]),
    ("codeBuddy", [".codebuddy", "plugins"], [".codebuddy", "plugins"]),
]

# 参考 mcp 表 (12 生态, projectFiles/globalFiles + format)
_MCP = [
    ("claudeCode", [[ ".claude", "settings.json"], [".mcp.json"]],
     [[".claude", "settings.json"]], "mcpServersJson"),
    ("codexCli", [[".codex", "config.toml"]], [[".codex", "config.toml"]], "codexToml"),
    ("openCode", [[".opencode", "opencode.json"]], [[".config", "opencode", "opencode.json"]],
     "mcpJson"),
    ("openClaw", [["settings.json"]], [[".openclaw", "settings.json"]], "mcpServersJson"),
    ("qwenCode", [[".qwen", "settings.json"]], [[".qwen", "settings.json"]], "mcpServersJson"),
    ("qode", [[".qoder", "settings.json"]], [[".qoder", "settings.json"]], "mcpServersJson"),
    ("qodeCn", [[".qoder", "settings.json"]], [[".qoder-cn", "settings.json"]], "mcpServersJson"),
    ("trae", [[".trae", "settings.json"]], [[".trae", "settings.json"]], "mcpServersJson"),
    ("kiroCli", [[".kiro", "settings.json"]], [[".kiro", "settings.json"]], "mcpServersJson"),
    ("roo", [[".roo", "settings.json"]], [[".roo", "settings.json"]], "mcpServersJson"),
    ("codeBuddy", [[".codebuddy", "settings.json"]], [[".codebuddy", "settings.json"]],
     "mcpServersJson"),
    ("agents", [[".agents", "mcp.json"]], [[".agents", "mcp.json"]], "mcpServersJson"),
]

_AGENTS = [a for a, _, _ in _SKILLS]
_KINDS = ["skills", "commands", "plugins", "mcp"]

# 参考入口函数 (createSettingsSyncService 等)
_SYNC_ENTRYPOINTS = {
    "service": "createSettingsSyncService",
    "discovery": ["buildSkillsDiscovery", "buildCommandsDiscovery",
                  "buildPluginsDiscovery", "buildMcpDiscovery"],
    "candidate": ["collectSkillsImportCandidates", "collectCommandsImportCandidates",
                  "collectPluginsImportCandidates", "collectMcpImportCandidates",
                  "isSkillsImportCandidateImportable",
                  "getSkillsImportCandidateSkipReason"],
    "import": ["importSkillsForAgent", "importCommandsForAgent",
               "importPluginsForAgent", "importMcpServersForAgent",
               "importSkillDirectory", "importCommandFile", "importPluginDirectory"],
    "metadata": ["readSkillMetadataFromMarkdown", "readCommandMetadata",
                 "readPluginMetadata", "readZcodeMcpServers",
                 "readWrappedMcpServers", "readOpenCodeMcpServers",
                 "readTomlMcpServers"],
    "roots": ["getWorkspaceZcodeSkillRoot", "getWorkspaceZcodeCommandRoot",
              "getWorkspaceZcodePluginRoot"],
}


def _skills_by_agent() -> dict[str, list[str]]:
    return {a: proj for a, proj, _ in _SKILLS}


def settings_sync_catalog(ctx: ToolContext) -> str:
    """跨 Agent 生态同步目录 (参考 16 生态 × skills/commands/plugins/mcp 路径)。"""
    def _tbl(rows, kind: str) -> dict[str, dict[str, list[str]]]:
        out = {}
        for agent, proj, glob in rows:
            out[agent] = {"project": proj, "global": glob}
        return out

    mcp_tbl = {}
    for agent, pf, gf, fmt in _MCP:
        mcp_tbl[agent] = {"projectFiles": pf, "globalFiles": gf, "format": fmt}
    return json.dumps({
        "agents": _AGENTS,
        "agent_count": len(_AGENTS),
        "kinds": _KINDS,
        "skills": _tbl(_SKILLS, "skills"),
        "commands": _tbl(_COMMANDS, "commands"),
        "plugins": _tbl(_PLUGINS, "plugins"),
        "mcp": mcp_tbl,
        "entrypoints": _SYNC_ENTRYPOINTS,
        "note": "项目级路径相对 workspace, 用户级相对 HOME。",
    }, ensure_ascii=False, indent=2)


def settings_sync_agent(ctx: ToolContext, agent: str = "") -> str:
    """查询单个 Agent 生态的同步路径 (参考 settings-sync 路径表)。"""
    agent = (agent or "").strip().lower()
    aliases = {a.lower(): a for a in _AGENTS}
    if not agent:
        return "[错误] 请提供 agent 名 (如 claudeCode/codexCli/traeCn/qwenCode)。"
    if agent not in aliases:
        return (f"[错误] 未知生态 '{agent}'。可用: {', '.join(_AGENTS)}。")
    canonical = aliases[agent]
    skills = next((p for a, p, _ in _SKILLS if a == canonical), None)
    cmds = next((p for a, p, _ in _COMMANDS if a == canonical), None)
    plugins = next((p for a, p, _ in _PLUGINS if a == canonical), None)
    mcp = next(((pf, gf, fmt) for a, pf, gf, fmt in _MCP if a == canonical), None)
    return json.dumps({
        "agent": canonical,
        "skills": skills, "commands": cmds, "plugins": plugins,
        "mcp": {"projectFiles": mcp[0], "globalFiles": mcp[1], "format": mcp[2]}
               if mcp else None,
    }, ensure_ascii=False, indent=2)


def settings_sync_detect(ctx: ToolContext, home_dir: str = "", workspace: str = "") -> str:
    """探测本机存在哪些 Agent 生态目录 (真实磁盘扫描 skills/commands/plugins/mcp)。"""
    home = Path(home_dir).expanduser() if home_dir else Path.home()
    ws = Path(workspace).expanduser() if workspace else None
    report: dict[str, Any] = {}
    hits = 0
    for a, proj, glob in _SKILLS:
        found: list[str] = []
        g = home.joinpath(*glob)
        if g.is_dir():
            found.append(str(g))
            if ws:
                p = ws.joinpath(*proj)
                if p.is_dir():
                    found.append(str(p))
        if found:
            hits += 1
        report[a] = {"global": str(g), "exists": bool(found), "paths": found}
    # MCP 配置文件探测
    mcp_found: dict[str, list[str]] = {}
    for agent, pf, gf, _fmt in _MCP:
        cands = [home.joinpath(*x) for x in gf]
        if ws:
            cands += [ws.joinpath(*x) for x in pf]
        ex = [str(c) for c in cands if c.exists()]
        if ex:
            mcp_found[agent] = ex
    return json.dumps({
        "home": str(home),
        "workspace": str(ws) if ws else None,
        "ecosystems_present": hits,
        "ecosystem_count": len(_AGENTS),
        "skills_detect": report,
        "mcp_files_found": mcp_found,
    }, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("settings_sync_catalog", settings_sync_catalog,
     "跨 Agent 生态同步目录 (参考 ZCode settings-sync): 16 生态 × skills/commands/plugins "
     "× 项目级/用户级 + MCP 配置源格式。", {}),
    ("settings_sync_agent", settings_sync_agent,
     "查询单个 Agent 生态的同步路径 (参考 settings-sync 路径表)。",
     {"agent": "生态名 (如 claudeCode/codexCli/traeCn/qwenCode/openCode/goose/windsurf)"}),
    ("settings_sync_detect", settings_sync_detect,
     "探测本机存在哪些 Agent 生态目录 (真实磁盘扫描 skills/commands/plugins/mcp)。",
     {"home_dir": "覆盖 HOME 目录 (默认 Path.home())",
      "workspace": "项目 workspace (扫描项目级路径)"}),
]


class ZCodeSettingsSyncPlugin(Plugin):
    """参考 ZCode 跨 Agent 生态同步引擎 (16 生态 skills/commands/plugins/mcp 同步)。"""

    name = "deep_integration.zcode_settings_sync"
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
                handler=handler, group="zcode_settings_sync",
            ))


__all__ = [
    "ZCodeSettingsSyncPlugin",
    "settings_sync_catalog", "settings_sync_agent", "settings_sync_detect",
]
