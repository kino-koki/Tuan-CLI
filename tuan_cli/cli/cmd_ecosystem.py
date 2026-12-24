"""`tuan ecosystem` —— 生态互操作总入口。

把青小团变成 Agent 生态的互操作枢纽: 一条命令完成
Claude Code / Hermes Agent 资产的双向搬运、MCP 暴露与委派。

    tuan ecosystem scan                    探测本机 Claude Code / Hermes 及其资产
    tuan ecosystem status                  连接状态 + 资产计数 + 开关
    tuan ecosystem import skills|memory|agents|context|mcp|all [--from claude|hermes|all] [--force]
    tuan ecosystem export skills|agents|memory [--to claude|hermes|all]
    tuan ecosystem link [--apply]          把 tuan 注册为 Claude Code 的 MCP server (写 .mcp.json)
                                           并给出 Hermes 的接入命令 (--apply 同时写入 hermes config)
    tuan ecosystem serve [--allow-dangerous]  以 MCP stdio server 运行, 供外部 Agent 挂载
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, List, Optional

from ..config import Config
from ._ui_singleton import console
from ..ui.format import Table
from ..ecosystem.detect import CLAUDE_MCP_CONFIG

if TYPE_CHECKING:
    from ..ecosystem.detect import EcosystemProbe

_IMPORT_KINDS = ("skills", "memory", "agents", "context", "mcp", "all")
_EXPORT_KINDS = ("skills", "agents", "memory")
_SOURCES = ("claude", "hermes", "all")


def _cfg(args: Any) -> Config:
    return Config(profile=getattr(args, "profile", "default"),
                  patch_file=getattr(args, "patch", None))


def _probe(args: Any, config: Optional[Config] = None) -> EcosystemProbe:
    from ..ecosystem.detect import EcosystemProbe

    cfg = config or _cfg(args)
    workspace = getattr(args, "workspace", None)
    return EcosystemProbe.probe(workspace)


def _hint(ok: bool) -> str:
    return "✓" if ok else "✗"


# ---------------------------------------------------------------- scan / status

def _cmd_scan(args: Any) -> int:
    from ..ecosystem.detect import render_probe

    probe = _probe(args)
    console.print(render_probe(probe))
    console.print("")
    console.print("资产盘点 (未安装或未配置的项目显示 0):")
    table = Table(title="Ecosystem Assets")
    table.add_column("生态")
    table.add_column("技能")
    table.add_column("Agents")
    table.add_column("命令")
    table.add_column("记忆")
    table.add_column("SOUL")
    table.add_column("MCP servers")
    for name, summary in probe.summarize().items():
        d = summary.to_dict()
        table.add_row(name, str(d["skills"]), str(d["agents"]), str(d["commands"]),
                      str(d["memories"]), "有" if d["soul"] else "-", str(d["mcp_servers"]))
    console.print(table)
    console.print("提示: `tuan ecosystem import all` 把双方资产并入青小团; `tuan ecosystem link` 反向挂载。")
    return 0


def _cmd_status(args: Any) -> int:
    from ..ecosystem.detect import EcosystemProbe

    config = _cfg(args)
    probe = EcosystemProbe.probe(
        getattr(args, "workspace", None),
        hermes_home=config.get("ecosystem.hermes.home") or None,
    )
    table = Table(title="Ecosystem Status")
    table.add_column("项")
    table.add_column("状态")
    table.add_column("说明")
    table.add_row("Claude Code CLI", _hint(bool(probe.claude_cli)),
                  probe.claude_cli or "未安装 (claude 不在 PATH)")
    table.add_row("Claude Code 目录", _hint(probe.claude_home is not None),
                  str(probe.claude_home) if probe.claude_home else "未找到 ~/.claude")
    table.add_row("Hermes CLI", _hint(bool(probe.hermes_cli)),
                  probe.hermes_cli or "未安装 (hermes 不在 PATH)")
    table.add_row("Hermes 主目录", _hint(probe.hermes_home is not None),
                  str(probe.hermes_home) if probe.hermes_home else "未找到 ~/.hermes")
    table.add_row("导入 Claude 技能", "开" if config.get("ecosystem.claude_code.enabled", True) else "关",
                  "会话自动发现 .claude/skills")
    table.add_row("导入 Hermes 技能", "开" if config.get("ecosystem.hermes.enabled", True) else "关",
                  "会话自动发现 ~/.hermes/skills")
    table.add_row("MCP 危险工具", "开" if config.get("ecosystem.mcp.allow_dangerous_tools", False) else "关",
                  "run_shell 是否对外部 MCP 暴露 (默认关, fail-closed)")
    console.print(table)
    return 0


# ---------------------------------------------------------------- import

def _cmd_import(args: Any) -> int:
    from ..ecosystem.detect import EcosystemProbe

    kind = args.kind
    src = getattr(args, "ecosystem_from", "all")
    config = _cfg(args)
    probe = EcosystemProbe.probe(
        getattr(args, "workspace", None),
        hermes_home=config.get("ecosystem.hermes.home") or None,
    )
    workspace = getattr(args, "workspace", None)
    sources = _sources_tuple(src)

    total = 0
    if kind in ("skills", "all"):
        n = _import_skills(config, probe, sources)
        console.print(f"技能导入: {n} 个")
        total += n
    if kind in ("memory", "all"):
        n = _import_memory(args, config, probe, sources)
        console.print(f"记忆导入: {n} 条")
        total += n
    if kind in ("agents", "all"):
        n = _import_agents(args, config, probe, sources)
        console.print(f"Agent 导入: {n} 个")
        total += n
    if kind in ("context", "all"):
        n = _import_context(args, config, probe, sources)
        console.print(f"上下文/人格导入: {n} 项")
        total += n
    if kind in ("mcp", "all"):
        n = _import_mcp(args, config, probe, sources)
        console.print(f"MCP server 导入: {n} 个")
        total += n
    console.print(f"合计导入 {total} 项。反向挂载: `tuan ecosystem link`。")
    return 0


def _sources_tuple(src: str) -> tuple:
    if src == "claude":
        return ("claude_code",)
    if src == "hermes":
        return ("hermes",)
    return ("claude_code", "hermes")


def _import_skills(config: Any, probe: Any, sources: tuple) -> int:
    from ..ecosystem.skills_bridge import import_skills
    from ..skills.manager import SkillManager

    manager = SkillManager(config.home, config=config)
    result = import_skills(manager, probe, sources=sources)
    for e in result.errors:
        console.print(f"  [技能] 失败: {e}")
    for s in result.skipped:
        console.print(f"  [技能] 跳过: {s}")
    return len(result.imported)


def _import_memory(args: Any, config: Any, probe: Any, sources: tuple) -> int:
    from ..ecosystem.memory_bridge import import_hermes_memory
    from ..memory.store import MemoryStore

    if "hermes" not in sources:
        return 0
    store = MemoryStore(config.home)
    hermes_dirs = probe.hermes_memories_dirs
    result = import_hermes_memory(
        store, hermes_dirs,
        force_soul=getattr(args, "force", False),
        hermes_home=probe.hermes_home,
        tuan_home=config.home,
    )
    for e in result.errors:
        console.print(f"  [记忆] 失败: {e}")
    return len(result.memory_added) + len(result.user_added)


def _import_agents(args: Any, config: Any, probe: Any, sources: tuple) -> int:
    from ..ecosystem.agents_bridge import import_claude_agents

    if "claude_code" not in sources:
        return 0
    result = import_claude_agents(
        probe.claude_agents_dirs, config.home / "agents",
        overwrite=getattr(args, "force", False),
    )
    for e in result.errors:
        console.print(f"  [Agent] 失败: {e}")
    return len(result.imported)


def _import_context(args: Any, config: Any, probe: Any, sources: tuple) -> int:
    """导入上下文/人格: Hermes SOUL.md → tuan SOUL.md (存在且未 force 时跳过)。"""
    from ..ecosystem.memory_bridge import import_hermes_memory
    from ..memory.store import MemoryStore

    if "hermes" not in sources:
        return 0
    store = MemoryStore(config.home)
    result = import_hermes_memory(
        store, [], force_soul=getattr(args, "force", False),
        hermes_home=probe.hermes_home, tuan_home=config.home,
    )
    if result.soul_copied:
        console.print("  [SOUL] 已导入 Hermes SOUL.md → tuan SOUL.md")
    elif result.soul_error:
        console.print(f"  [SOUL] {result.soul_error}")
    return 1 if result.soul_copied else 0


def _import_mcp(args: Any, config: Any, probe: Any, sources: tuple) -> int:
    from ..ecosystem.mcp_import import (
        import_mcp_servers, parse_claude_mcp_json, parse_hermes_config,
    )

    servers = []
    if "claude_code" in sources and probe.workspace is not None:
        servers += parse_claude_mcp_json(probe.workspace / CLAUDE_MCP_CONFIG)
    if "hermes" in sources and probe.hermes_home is not None:
        servers += parse_hermes_config(probe.hermes_home / "config.yaml")
    result = import_mcp_servers(
        config, servers, overwrite=getattr(args, "force", False),
    )
    for e in result.errors:
        console.print(f"  [MCP] 失败: {e}")
    for s in result.skipped:
        console.print(f"  [MCP] 跳过: {s}")
    return len(result.imported)


# ---------------------------------------------------------------- export

def _cmd_export(args: Any) -> int:
    from ..ecosystem.detect import EcosystemProbe

    kind = args.kind
    dest = getattr(args, "ecosystem_to", "all")
    config = _cfg(args)
    probe = EcosystemProbe.probe(
        getattr(args, "workspace", None),
        hermes_home=config.get("ecosystem.hermes.home") or None,
    )
    total = 0
    if kind == "skills":
        targets = _export_skill_targets(probe, dest)
        for name, d in targets:
            from ..ecosystem.skills_bridge import export_skills
            from ..skills.manager import SkillManager

            manager = SkillManager(config.home, config=config)
            result = export_skills(manager, d)
            console.print(f"技能导出 → {name}: {len(result.imported)} 个 ({d})")
            for e in result.errors:
                console.print(f"  [技能] 失败: {e}")
            total += len(result.imported)
    elif kind == "agents":
        total = _export_agents(config, probe, dest)
        console.print(f"Agent 导出: {total} 个")
    elif kind == "memory":
        total = _export_memory(config, probe, dest)
        console.print(f"记忆导出: {total} 个文件")
    console.print(f"合计导出 {total} 项。导入: `tuan ecosystem import all`。")
    return 0


def _export_skill_targets(probe: Any, dest: str) -> list[tuple]:
    targets: list[tuple] = []
    if dest in ("claude", "all") and probe.workspace is not None:
        targets.append(("claude", probe.workspace / ".claude" / "skills"))
    if dest in ("hermes", "all") and probe.hermes_home is not None:
        targets.append(("hermes", probe.hermes_home / "skills"))
    return targets


def _export_agents(config: Any, probe: Any, dest: str) -> int:
    from ..ecosystem.agents_bridge import export_to_claude

    if dest not in ("claude", "all") or probe.workspace is None:
        return 0
    result = export_to_claude(config.home / "agents", probe.workspace / ".claude" / "agents")
    for e in result.errors:
        console.print(f"  [Agent] 失败: {e}")
    return len(result.exported)


def _export_memory(config: Any, probe: Any, dest: str) -> int:
    from ..ecosystem.memory_bridge import export_to_hermes
    from ..memory.store import MemoryStore

    if dest not in ("hermes", "all") or probe.hermes_home is None:
        return 0
    store = MemoryStore(config.home)
    result = export_to_hermes(store, probe.hermes_home)
    for e in result.errors:
        console.print(f"  [记忆] 失败: {e}")
    if result.memory_over:
        console.print(f"  [记忆] 警告: MEMORY.md 超出 Hermes 上限 {result.memory_chars} chars")
    if result.user_over:
        console.print(f"  [记忆] 警告: USER.md 超出 Hermes 上限 {result.user_chars} chars")
    return 2 if result.target else 0


# ---------------------------------------------------------------- link / serve

def _tuan_command() -> list[str]:
    """定位 tuan 可执行命令: 恒用当前解释器 `-m` 根包形式。

    不能优先 `shutil.which("tuan")`: PATH 里的入口可能是**别的解释器/旧版本**
    装的全局入口, 与当前进程不一致, 会让 MCP server 挂到错误的代码库。MCP
    命令必须可复现且与当前解释器同源, 故恒用 ``sys.executable -m tuan_cli``。
    """
    return [sys.executable, "-m", "tuan_cli"]


def _cmd_link(args: Any) -> int:
    from ..ecosystem.mcp_import import export_to_hermes_config

    config = _cfg(args)
    workspace = getattr(args, "workspace", None)
    cmd = _tuan_command()
    server_entry = {"name": "tuan", "command": cmd[0], "args": [*cmd[1:], "ecosystem", "serve"]}

    # ---- Claude Code: 写项目 .mcp.json ----
    if workspace:
        from ..ecosystem.mcp_import import export_to_claude_mcp_json

        dest = Path(workspace) / CLAUDE_MCP_CONFIG
        result = export_to_claude_mcp_json(
            [server_entry], dest, include_env=False,
        )
        if result.errors:
            console.print(f"[Claude] 写入 {dest} 失败: {result.errors[0]}")
        else:
            console.print(f"[Claude] 已写入 {dest} —— Claude Code 会话将自动挂载 tuan 工具:")
            console.print(f"         命令: {server_entry['command']} {' '.join(server_entry['args'])}")
    else:
        console.print("[Claude] 未指定工作区 (--workspace), 跳过 .mcp.json。可手动运行:")
        console.print(f"         claude mcp add tuan -- {cmd[0]} {' '.join(cmd[1:])} ecosystem serve")

    # ---- Hermes: 打印接入命令 / --apply 时写入 config.yaml ----
    # 与 EcosystemProbe 一致的解析链: 配置 → $HERMES_HOME → ~/.hermes。
    hermes_home = config.get("ecosystem.hermes.home") or None
    if hermes_home is None and os.environ.get("HERMES_HOME"):
        hermes_home = os.environ["HERMES_HOME"]
    if hermes_home is None:
        default_home = Path.home() / ".hermes"
        if default_home.exists():
            hermes_home = str(default_home)
    if hermes_home:
        hermes_config = Path(hermes_home) / "config.yaml"
        if getattr(args, "apply", False):
            result = export_to_hermes_config([server_entry], hermes_config)
            if result.errors:
                console.print(f"[Hermes] 写入失败: {result.errors[0]}")
            else:
                console.print(f"[Hermes] 已写入 {hermes_config}")
        else:
            console.print("[Hermes] 接入命令 (加 --apply 可自动写入):")
            console.print(f"         hermes config set mcp.servers.tuan.command {server_entry['command']}")
            console.print("         hermes config set mcp.servers.tuan.args '[\"ecosystem\",\"serve\"]'")
    else:
        console.print("[Hermes] 未检测到 ~/.hermes (可设 ecosystem.hermes.home)。")
    return 0


def _cmd_serve(args: Any) -> int:
    from ..ecosystem.mcp_server import serve_stdio

    config = _cfg(args)
    workspace = getattr(args, "workspace", None)
    return serve_stdio(
        config.home,
        workspace=workspace,
        config=config,
    )


# ---------------------------------------------------------------- B7 市场 / 脚手架

def _json_out(obj: Any) -> None:
    import json
    console.print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _marketplace_client(args: Any) -> Any:
    from ..ecosystem.marketplace import MarketplaceClient, MarketplacePolicy
    from ..config import home_dir
    policy = MarketplacePolicy.from_config(Config())
    return MarketplaceClient(Path(home_dir()) / "plugins", policy=policy)


def _cmd_marketplace(args: Any) -> int:
    """`tuan ecosystem marketplace` —— 发现 / sha256 固定安装 / 更新。"""
    from ..ecosystem.marketplace import MarketplaceEntry
    client = _marketplace_client(args)
    registry = getattr(args, "registry", "") or ""
    source = getattr(args, "source", "") or ""
    name = getattr(args, "name", "") or ""
    action = ("update" if getattr(args, "update", False)
              else "install" if getattr(args, "install", False) else "list")
    as_json = bool(getattr(args, "json", False))

    disc = client.discover(registry, source=source) if registry else {
        "ok": True, "status": "no_registry", "entries": [],
        "policy": client.policy.check(source), "degraded": False}
    if action == "list" or not name:
        if as_json:
            _json_out({"discovery": disc, "status": client.status()})
        else:
            console.print(f"市场发现: status={disc['status']} 条目={len(disc['entries'])}")
            for e in disc["entries"]:
                console.print(f"  {e['name']:<24} {e['version']:<10} {e['source']} "
                              f"sha256={e['sha256'][:12] or '未固定'}")
            console.print("用法: tuan ecosystem marketplace --registry <URL> "
                          "--source owner/repo --install/--update <name>")
        return 0 if disc["ok"] else 1

    row = next((e for e in disc["entries"] if e["name"] == name), None)
    sha = (getattr(args, "sha256", "") or (row or {}).get("sha256") or "")
    entry = MarketplaceEntry(
        name=name, source=(row or {}).get("source") or source,
        version=(row or {}).get("version") or "",
        path=(row or {}).get("path") or "", sha256=sha,
        url=(row or {}).get("url") or "")
    res = client.update(entry) if action == "update" else client.install(entry)
    if as_json:
        _json_out(res)
    else:
        console.print(f"{action}: status={res['status']} name={name}")
        if res.get("reason"):
            console.print("  " + str(res["reason"]))
        if res.get("digest"):
            console.print("  sha256=" + res["digest"])
    return 0 if res["ok"] else 1


def _cmd_plugin_init(args: Any) -> int:
    from ..ecosystem.scaffold import init_plugin
    from ..config import home_dir
    dest = Path(getattr(args, "dest", "") or Path(home_dir()) / "plugins")
    res = init_plugin(dest, getattr(args, "name", "") or "",
                      description=getattr(args, "description", "") or "")
    _json_out(res) if getattr(args, "json", False) else console.print(
        f"init: status={res.get('status', res.get('reason'))} path={res.get('path', '')}")
    return 0 if res["ok"] else 1


def _cmd_plugin_validate(args: Any) -> int:
    from ..ecosystem.scaffold import validate_plugin
    res = validate_plugin(Path(getattr(args, "path", "") or "."))
    if getattr(args, "json", False):
        _json_out(res)
    else:
        console.print(f"validate: {'OK' if res['ok'] else 'INVALID'} "
                      f"({len(res['issues'])} 问题)")
        for i in res["issues"]:
            console.print("  - " + i)
    return 0 if res["ok"] else 1


def _cmd_plugin_eval(args: Any) -> int:
    from ..ecosystem.scaffold import eval_plugin
    res = eval_plugin(Path(getattr(args, "path", "") or "."))
    if getattr(args, "json", False):
        _json_out(res)
    else:
        console.print(f"eval: score={res['score']} ({res['honest']})")
        for a in res["advice"]:
            console.print("  - " + a)
    return 0 if res["ok"] else 1


def _cmd_dropins(args: Any) -> int:
    """`tuan ecosystem dropins` —— 组织级下发状态 / 显式装载。"""
    from ..config.managed_dropins import ManagedDropins
    from ..config.loader import home_dir
    client = ManagedDropins(Path(home_dir()))
    if getattr(args, "apply", False):
        res = client.apply()
        _json_out(res) if getattr(args, "json", False) else console.print(
            f"dropins: applied={res['applied']} revoked={res['revoked']} "
            f"rejected={res['rejected']}")
        return 0 if res["ok"] else 1
    st = client.status()
    if getattr(args, "json", False):
        _json_out(st)
    else:
        console.print(f"managed dropins: sources={len(st['sources'])} "
                      f"discovered={st['dropins']} rejected={st['rejected']} "
                      f"locked={len(st['locked'])}")
        for r in st["records"]:
            console.print(f"  {r['org']}/{r['name']} {r['status']} "
                          f"{r['reason']}")
    return 0


def cmd_ecosystem(args: Any) -> int:
    """tuan ecosystem 分发器。"""
    action = getattr(args, "ecosystem_cmd", None) or "scan"
    if action == "dropins":
        return _cmd_dropins(args)
    if action == "marketplace":
        return _cmd_marketplace(args)
    if action == "plugin-init":
        return _cmd_plugin_init(args)
    if action == "plugin-validate":
        return _cmd_plugin_validate(args)
    if action == "plugin-eval":
        return _cmd_plugin_eval(args)
    if action == "scan":
        return _cmd_scan(args)
    if action == "status":
        return _cmd_status(args)
    if action == "import":
        return _cmd_import(args)
    if action == "export":
        return _cmd_export(args)
    if action == "link":
        return _cmd_link(args)
    if action == "serve":
        return _cmd_serve(args)
    console.print(f"未知子命令: {action} (可用: scan/status/import/export/link/serve/"
                 "marketplace/plugin-init/plugin-validate/plugin-eval)")
    return 1
