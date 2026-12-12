"""服务管理 CLI 命令: MCP / Cron / Hooks / Memory / Skill / Plugin / Session / Usercmd。

拆分自 commands.py。本文件保留 plugin / skill / memory 与所有旧导入路径,
MCP / Cron / Hooks / Session / Usercmd 已拆至 cmd_mcp_cli / cmd_cron /
cmd_hooks / cmd_session / cmd_usercmd。
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any, Dict, Optional

from ..config import Config
from ..memory import MemoryStore
from ..skills import SkillManager
from ._ui_singleton import console


def build_kernel(*a: Any, **k: Any) -> Any:
    """惰性构建内核: 仅 plugin 命令等真正需要完整内核时才加载 app 链。"""
    from ..app import build_kernel as _f

    return _f(*a, **k)


# ---- 拆分出去的子命令: 惰性 re-export (PEP 562)。
# 避免访问任一子命令时连带加载 cron/mcp/hooks/session/usercmd 全家桶
# (cron 包会拖入 core/tools 全链, ~400ms)。 ----
_SUBMODULES = {
    "cmd_cron": (".cmd_cron", "cmd_cron"),
    "_cron_pid_file": (".cmd_cron", "_cron_pid_file"),
    "_cron_daemon_alive": (".cmd_cron", "_cron_daemon_alive"),
    "_cron_spawn_daemon": (".cmd_cron", "_cron_spawn_daemon"),
    "cmd_hooks": (".cmd_hooks", "cmd_hooks"),
    "_hooks_list": (".cmd_hooks", "_hooks_list"),
    "_hooks_test": (".cmd_hooks", "_hooks_test"),
    "_cmd_hooks": (".cmd_hooks", "_cmd_hooks"),
    "cmd_mcp": (".cmd_mcp_cli", "cmd_mcp"),
    "_mcp_build_kernel": (".cmd_mcp_cli", "_mcp_build_kernel"),
    "_mcp_list": (".cmd_mcp_cli", "_mcp_list"),
    "_mcp_tools": (".cmd_mcp_cli", "_mcp_tools"),
    "_mcp_call": (".cmd_mcp_cli", "_mcp_call"),
    "_mcp_add": (".cmd_mcp_cli", "_mcp_add"),
    "_mcp_test": (".cmd_mcp_cli", "_mcp_test"),
    "_mcp_audit": (".cmd_mcp_cli", "_mcp_audit"),
    "_mcp_security": (".cmd_mcp_cli", "_mcp_security"),
    "_mcp_task": (".cmd_mcp_cli", "_mcp_task"),
    "_mcp_tasks": (".cmd_mcp_cli", "_mcp_tasks"),
    "cmd_session": (".cmd_session", "cmd_session"),
    "_format_session_time": (".cmd_session", "_format_session_time"),
    "_count_session_messages": (".cmd_session", "_count_session_messages"),
    "_resolve_session_target": (".cmd_session", "_resolve_session_target"),
    "cmd_usercmd": (".cmd_usercmd", "cmd_usercmd"),
}


def __getattr__(name: str) -> Any:
    mapping = _SUBMODULES.get(name)
    if mapping is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = importlib.import_module(mapping[0], __package__)
    return getattr(mod, mapping[1])


# ===================================================================== cmd_plugin


def _get_plugin_manager(config: Any = None) -> Any:
    """惰性构建 PluginManager (基于 ~/.tuan/plugins)。"""
    from ..skills.plugin_sdk import PluginManager

    home = None
    if config is not None:
        try:
            home = config.home
        except Exception:  # noqa: BLE001
            home = None
    if home is None:
        from ..config import home_dir  # 保守尝试

        home = Path(home_dir())
    return PluginManager(Path(home) / "plugins")


def cmd_plugin(args: Any) -> int:
    """插件管理 (兼容 DSH 0.2+)。

    子命令:
      tuan plugin list                  列出已安装插件
      tuan plugin install <path>        从本地目录安装
      tuan plugin uninstall <name>      卸载
      tuan plugin enable <name>         启用
      tuan plugin disable <name>        禁用
      tuan plugin info <name>           查看详情
    """
    plugin_cmd = getattr(args, "plugin_cmd", None) or "list"
    config = Config(
        profile=getattr(args, "profile", "default"),
        patch_file=getattr(args, "patch", None),
    )

    try:
        manager = _get_plugin_manager(config)
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]插件管理器初始化失败:[/red] {exc}")
        return 1

    if plugin_cmd == "list":
        return _plugin_cmd_list(manager)

    if plugin_cmd == "install":
        source = getattr(args, "source", None) or getattr(args, "path", "")
        install_name = getattr(args, "name", None)
        if not source:
            console.print("[red]缺少插件源目录路径[/red]")
            return 1
        # --config JSON 字符串 → 校验并持久化 (DSH 原生插件)
        plugin_config: Optional[dict[str, Any]] = None
        config_raw = getattr(args, "config", None)
        if config_raw:
            try:
                plugin_config = json.loads(config_raw)
                if not isinstance(plugin_config, dict):
                    raise ValueError("config 必须是 JSON 对象")
            except (json.JSONDecodeError, ValueError) as exc:
                console.print(f"[red]config 解析失败:[/red] {exc}")
                return 1
        try:
            info = manager.install_from_directory(
                Path(source).expanduser(), name=install_name, config=plugin_config
            )
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]安装失败:[/red] {exc}")
            return 1
        console.print(
            f"[green]已安装[/green] {info.manifest.name} v{info.manifest.version} "
            f"({info.path})"
        )
        return 0

    if plugin_cmd == "uninstall":
        name = getattr(args, "name", "")
        if manager.uninstall(name):
            console.print(f"[green]已卸载[/green] {name}")
            return 0
        console.print(f"[yellow]未找到插件[/yellow] {name}")
        return 1

    if plugin_cmd == "enable":
        name = getattr(args, "name", "")
        if manager.enable(name):
            console.print(f"[green]已启用[/green] {name}")
            return 0
        console.print(f"[yellow]未找到插件[/yellow] {name}")
        return 1

    if plugin_cmd == "disable":
        name = getattr(args, "name", "")
        if manager.disable(name):
            console.print(f"[yellow]已禁用[/yellow] {name}")
            return 0
        console.print(f"[red]未找到插件[/red] {name}")
        return 1

    if plugin_cmd == "info":
        name = getattr(args, "name", "")
        return _plugin_cmd_info(manager, name)

    if plugin_cmd == "run":
        return _plugin_cmd_run(manager, args)

    if plugin_cmd == "patch":
        return _plugin_cmd_patch(manager, args)

    if plugin_cmd == "marketplace":
        return _plugin_cmd_marketplace(manager, args, config)

    console.print(f"[red]未知子命令[/red] plugin {plugin_cmd}")
    return 1


def _plugin_cmd_list(manager: Any) -> int:
    """列出已安装插件 (含版本、状态、兼容性)。"""
    plugins = manager.list_plugins()
    if not plugins:
        console.print(
            f"没有插件 (目录: {manager.plugins_dir})\n"
            "用 `tuan plugin install <path>` 安装"
        )
        return 0

    dsh_version = manager.check_dsh_version()
    if dsh_version:
        console.print(f"[dim]DSH 版本: {dsh_version}[/dim]")
    else:
        console.print(
            "[dim]DSH 未检测到 — 跳过 min_dsh_version 检查 "
            "(可写入 ~/.tuan/dsh_version 或安装 dsh 命令)[/dim]"
        )
    console.print(f"{'名称':<28} {'版本':<10} {'状态':<8} {'格式':<8} 描述")
    for info in plugins:
        status = "[green]启用[/green]" if info.enabled else "[dim]禁用[/dim]"
        fmt = info.manifest.format
        desc = (info.manifest.description or "")[:40]
        console.print(
            f"{info.manifest.name:<28} {info.manifest.version:<10} "
            f"{status:<8} {fmt:<8} {desc}"
        )
    return 0


def _plugin_cmd_info(manager: Any, name: str) -> int:
    """显示插件完整信息。"""
    info = manager.get_plugin(name)
    if info is None:
        console.print(f"[red]未找到插件[/red] {name}")
        return 1

    m = info.manifest
    console.print(f"[bold]{m.name}[/bold] v{m.version}   "
                  f"{'[green]启用[/green]' if info.enabled else '[dim]禁用[/dim]'}")
    if m.description:
        console.print(f"  描述: {m.description}")
    if m.author:
        console.print(f"  作者: {m.author}")
    if m.license:
        console.print(f"  许可: {m.license}")
    if m.repository:
        console.print(f"  仓库: {m.repository}")
    console.print(f"  路径: {info.path}")
    console.print(f"  格式: {m.format}")

    # install --config 持久化的生效配置: 对任何格式插件都应可见
    # (install_from_directory 对非 DSH 原生插件同样写 cordis.config.json)。
    cfg_file = info.path / "cordis.config.json"
    if cfg_file.is_file():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                console.print(f"  [dim]生效配置:[/dim] "
                              f"{json.dumps(cfg, ensure_ascii=False)[:200]}")
        except (json.JSONDecodeError, OSError):
            pass

    # DSH 原生 ESM 插件: 经 DshPluginLoader 展示注册 provider 能力 + patch 清单
    try:
        from ..skills.plugin_sdk import DshPluginLoader

        loader = DshPluginLoader()
        is_native = loader.is_dsh_native(info.path)
        patch = loader.read_patch(info.path)
        has_patch = bool(patch.get("file"))
        if is_native or has_patch or m.format == "dsh_native" or m.metadata.get("dsh_native"):
            if is_native:
                meta = loader.describe(info.path)
                if meta.get("name"):
                    console.print(f"  [dim]DSH 原生: {meta['name']}[/dim]"
                                  + (f"  inject={meta.get('inject')}" if meta.get("inject") else ""))
                    # 注入依赖解析结果: 已知宿主服务 resolved=true, 其余 unknown
                    inject_res = meta.get("injectResolved") or []
                    if inject_res:
                        parts = []
                        for it in inject_res:
                            mark = "[green]✓[/green]" if it.get("resolved") else "[red]?[/red]"
                            parts.append(f"{it.get('service')} {mark}")
                        console.print("  [dim]inject 依赖:[/dim] " + ", ".join(parts))
                    # Config schema 字段类型映射
                    fields = meta.get("configFields") or {}
                    if fields:
                        fstr = ", ".join(f"{k}:{v}" for k, v in fields.items())
                        console.print(f"  [dim]Config 字段:[/dim] {fstr}")
                    if meta.get("entry"):
                        console.print(f"  [dim]入口:[/dim] {meta['entry']}")
                skills = loader.list_skills(info.path)
                if skills:
                    console.print(f"\n[bold]DSH Provider 技能 ({len(skills)})[/bold]")
                    for s in skills[:50]:
                        console.print(f"  - {s.get('name', '?')}  "
                                      f"{s.get('description', '')[:50]}")
                    if len(skills) > 50:
                        console.print(f"  ... 另 {len(skills) - 50} 个")
                # observeHostMutation 接线自检: 派发 fs/observed 事件, 观察 host 是否转调
                try:
                    mut = loader.emit_mutation(info.path, actor="edit")
                    mut_n = mut.get("mutationCount", 0)
                    if mut_n >= 1:
                        console.print("  [green]host mutation 观测: ✓[/green] "
                                      "(fs/observed → observeHostMutation 链路可用)")
                    else:
                        console.print("  [dim]host mutation 观测: 未接线[/dim]")
                except Exception:  # noqa: BLE001
                    console.print("  [dim]host mutation 观测: 未接线[/dim]")
            if has_patch:
                console.print("\n[bold]cordis.patch.yml[/bold]")
                console.print(f"  [dim]文件: {patch['file']}[/dim]")
                for row in patch.get("insert", []):
                    cfg = row.get("config")
                    cfg_s = json.dumps(cfg, ensure_ascii=False) if isinstance(cfg, (dict, list)) else str(cfg)
                    console.print(f"  insert {row.get('id', row.get('name', '?'))}  "
                                  f"[dim]{cfg_s[:60]}[/dim]")
                for row in patch.get("remove", []):
                    console.print(f"  remove {row.get('id', row.get('name', '?'))}")
    except Exception as exc:  # noqa: BLE001
        console.print(f"  [dim]DSH 原生加载失败: {exc}[/dim]")

    if m.skills:
        console.print(f"\n[bold]技能 ({len(m.skills)})[/bold]")
        for s in m.skills:
            auto = " (auto)" if s.get("auto_invoke") else ""
            console.print(f"  - {m.name}:{s.get('name', '?')}{auto}  "
                          f"{s.get('description', '')}")

    if m.hooks:
        console.print("\n[bold]Hooks[/bold]")
        for hook_name, hook_cmd in m.hooks.items():
            console.print(f"  {hook_name:<10} {hook_cmd}")

    if m.dependencies:
        console.print("\n[bold]依赖[/bold]")
        for dep_name, dep_ver in m.dependencies.items():
            console.print(f"  {dep_name}: {dep_ver}")

    if m.compatibility:
        console.print("\n[bold]兼容性[/bold]")
        for k, v in m.compatibility.items():
            console.print(f"  {k}: {v}")
        dsh_version = manager.check_dsh_version()
        ok, reason = m.validate_dsh_compat(dsh_version)
        if not ok:
            console.print(f"  [red]DSH 兼容性: 不满足[/red] ({reason})")
        elif reason:
            console.print(f"  [yellow]DSH 兼容性:[/yellow] {reason}")
        else:
            console.print("  [green]DSH 兼容性: 满足[/green]")
    return 0


def _plugin_cmd_run(manager: Any, args: Any) -> int:
    """运行时执行 DSH 原生插件 apply() 并展示注册结果。"""
    name = getattr(args, "name", "")
    info = manager.get_plugin(name)
    if info is None:
        console.print(f"[red]未找到插件[/red] {name}")
        return 1
    try:
        from ..skills.plugin_sdk import DshPluginLoader

        config_raw = getattr(args, "config", None)
        config = None
        if config_raw:
            try:
                config = json.loads(config_raw)
                if not isinstance(config, dict):
                    raise ValueError("config 必须是 JSON 对象")
            except (json.JSONDecodeError, ValueError) as exc:
                console.print(f"[red]config 解析失败:[/red] {exc}")
                return 1
        loader = DshPluginLoader()
        if not loader.is_dsh_native(info.path):
            console.print(f"[yellow]{name} 不是 DSH 原生插件, 无可执行 apply[/yellow]")
            return 0
        r = loader.apply_plugin(info.path, config)
        if not r.get("applied"):
            console.print(f"[red]apply 失败:[/red] {r.get('error')}")
            return 1
        console.print(f"[bold]插件 {name} apply 完成[/bold]")
        console.print(f"  Provider 注册: [green]{r.get('providerCount', 0)}[/green]")
        console.print(f"  事件订阅: [green]{r.get('eventCount', 0)}[/green]")
        skills = r.get("skills", [])
        console.print(f"  技能: [green]{len(skills)}[/green]")
        for s in skills[:50]:
            console.print(f"  - {s.get('name', '?')}  "
                          f"{s.get('description', '')[:50]}")
        if len(skills) > 50:
            console.print(f"  ... 另 {len(skills) - 50} 个")
        return 0
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]run 失败:[/red] {exc}")
        return 1


def _plugin_cmd_patch(manager: Any, args: Any) -> int:
    """读取插件 cordis.patch.yml 并应用到目标 YAML 的 services 段 (DSH 原生)。"""
    name = getattr(args, "name", "")
    target = getattr(args, "target", "")
    info = manager.get_plugin(name)
    if info is None:
        console.print(f"[red]未找到插件[/red] {name}")
        return 1
    try:
        from pathlib import Path

        from ..skills.plugin_sdk import DshPluginLoader

        config_raw = getattr(args, "config", None)
        config = None
        if config_raw:
            try:
                config = json.loads(config_raw)
                if not isinstance(config, dict):
                    raise ValueError("config 必须是 JSON 对象")
            except (json.JSONDecodeError, ValueError) as exc:
                console.print(f"[red]config 解析失败:[/red] {exc}")
                return 1
        loader = DshPluginLoader()
        patch = loader.read_patch(info.path)
        if patch.get("error"):
            console.print(f"[red]patch 解析失败:[/red] {patch['error']}")
            return 1
        if not patch.get("insert") and not patch.get("remove"):
            console.print(f"[yellow]{name} 无 cordis.patch.yml 条目[/yellow]")
            return 0
        # --config 覆盖: 替换 insert 行的 config
        if config is not None:
            for row in patch.get("insert", []):
                if isinstance(row, dict):
                    row["config"] = config
        r = loader.apply_patch(patch, Path(target).expanduser())
        if not r.get("ok"):
            console.print(f"[red]patch 应用失败:[/red] {r.get('error')}")
            return 1
        console.print(f"[bold]插件 {name} patch 已应用[/bold]")
        console.print(f"  目标: {r.get('target')}")
        console.print(f"  Insert: [green]{', '.join(r.get('inserted', [])) or '(无)'}[/green]")
        console.print(f"  Remove: [yellow]{', '.join(r.get('removed', [])) or '(无)'}[/yellow]")
        return 0
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]patch 失败:[/red] {exc}")
        return 1


# ================================================================= cmd_plugin_marketplace


def _plugin_cmd_marketplace(manager: Any, args: Any,
                            config: Any = None) -> int:
    """插件 marketplace: add / validate。

    - ``validate <path>``: 本地校验清单 (保留名/重名/未知字段/relative 越界)。
    - ``add <path|url>``: 发现并安装条目; ``--list-only`` 仅发现不安装;
      ``--plugin <name>`` 限定条目。
    """
    mkt_cmd = getattr(args, "marketplace_cmd", None)
    if mkt_cmd not in ("add", "validate"):
        console.print(f"[red]未知 marketplace 子命令[/red] {mkt_cmd}")
        return 1

    from ..ecosystem.marketplace import (
        describe_source,
        discover_plugins,
        fetch_entry_source,
        load_marketplace,
        load_marketplace_from_url,
        MarketplaceError,
        normalize_pin,
        validate_marketplace,
    )

    source = getattr(args, "source", "") or ""
    if not source:
        console.print("[red]缺少 marketplace 源 (路径/目录/URL)[/red]")
        return 1

    # 本地路径 / URL 统一解析到 Manifest
    try:
        from pathlib import Path as _P

        p = _P(source).expanduser()
        if p.is_dir():
            # 目录 → 找 .claude-plugin/marketplace.json
            candidate = p / ".claude-plugin" / "marketplace.json"
            if not candidate.is_file():
                console.print(f"[red]目录下未找到 {candidate}[/red]")
                return 1
            p = candidate
        is_url = source.lower().startswith(("http://", "https://"))
        if p.is_file():
            manifest = load_marketplace(p)
        elif is_url:
            manifest = load_marketplace_from_url(source)
        else:
            console.print(f"[red]marketplace 源不存在 (路径或 URL): {source}[/red]")
            return 1
    except MarketplaceError as exc:
        console.print(f"[red]marketplace 加载失败:[/red] {exc}")
        if exc.warnings:
            for w in exc.warnings:
                console.print(f"  [yellow]warn: {w}[/yellow]")
        return 1
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]marketplace 加载失败:[/red] {exc}")
        return 1

    # 校验 (always 跑, 结果展示)
    ok, messages = validate_marketplace(manifest)
    console.print(f"[bold]{manifest.name}[/bold]"
                  + (f"  (owner: {manifest.owner})" if manifest.owner else "")
                  + f"  — {len(manifest.plugins)} 插件条目")
    for msg in messages:
        if msg.startswith(("marketplace 名", "插件条目重名",
                           "sha256 pin 格式非法")):
            console.print(f"[red]{msg}[/red]")
        else:
            console.print(f"[yellow]warn: {msg}[/yellow]")
    if not ok:
        console.print("[red]marketplace 校验未通过 (保留名/重名), 中止[/red]")
        return 1

    # 来源策略 (B7 plugin_owner_wildcard): strictKnownMarketplaces 白名单 /
    # blockedMarketplaces 黑名单, 支持 owner/* 通配。只约束安装; validate 子命令
    # 仍可用于诊断清单本身。策略读取失败 fail-closed (拒绝安装)。
    policy = None
    if mkt_cmd == "add":
        try:
            from ..ecosystem.marketplace_policy import MarketplacePolicy

            policy = MarketplacePolicy.from_config(config)
            gh_source = source if "github.com" in source.lower() else ""
            allowed, why = policy.check_marketplace(manifest.owner, gh_source)
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]marketplace 来源策略读取失败 (fail-closed):[/red] {exc}")
            return 2
        if not allowed:
            console.print(f"[red]marketplace 被来源策略拒绝:[/red] {why}")
            return 1

    # validate 子命令: 展示并返回
    if mkt_cmd == "validate":
        return 0

    # 安装需 manager
    if manager is None:
        console.print("[red]插件管理器不可用 (manager=None)[/red]")
        return 1

    # 发现 (relative 越界会在 discover 内抛 MarketplaceError 并被捕获)
    try:
        discovered = discover_plugins(manifest)
    except MarketplaceError as exc:
        console.print(f"[red]发现失败:[/red] {exc}")
        return 1

    only = set(getattr(args, "plugin", None) or [])
    if only:
        discovered = [(e, lp) for (e, lp) in discovered if e.name in only]
        missing = only - {e.name for (e, _lp) in discovered}
        for m in missing:
            console.print(f"[yellow]清单中无插件:[/yellow] {m}")

    for (entry, local_path) in discovered:
        src_desc = describe_source(entry.source)
        pin_mark = ""
        if entry.pin:
            try:
                normalize_pin(entry.pin)
                pin_mark = "  [cyan]sha256:已固定[/cyan]"
            except MarketplaceError:
                pin_mark = "  [red]sha256:格式非法[/red]"
        if local_path is not None:
            console.print(f"  [green]{entry.name}[/green]  {src_desc}"
                          f"{pin_mark}  [dim](本地 {local_path})[/dim]")
        else:
            console.print(f"  [green]{entry.name}[/green]  {src_desc}{pin_mark}")

    if getattr(args, "list_only", False):
        console.print("[dim]--list-only: 仅发现, 未安装[/dim]")
        return 0

    # 安装
    failures: list[str] = []
    installed: list[str] = []
    for (entry, _lp) in discovered:
        # github 直取条目: 同一份来源策略也约束插件仓库 owner (owner/* 通配)。
        if policy is not None and getattr(entry.source, "kind", "") == "github":
            allowed, why = policy.check_plugin_repo(entry.source.repo)
            if not allowed:
                failures.append(f"{entry.name}: {why}")
                continue
        try:
            plugin_dir = fetch_entry_source(
                entry, Path(manager.plugins_dir),
                root=manifest.root,
            )
            info = manager.install_from_directory(
                plugin_dir, name=entry.name, config=None
            )
            installed.append(
                f"{info.manifest.name} v{info.manifest.version}"
            )
        except MarketplaceError as exc:
            failures.append(f"{entry.name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{entry.name}: {exc}")

    for name in installed:
        console.print(f"[green]已安装[/green] {name}")
    for fail in failures:
        console.print(f"[red]安装失败[/red] {fail}")

    if failures:
        return 1
    console.print(f"[green]marketplace {manifest.name} 安装完成 "
                  f"({len(installed)} 插件)[/green]")
    return 0


# ===================================================================== cmd_skill


def cmd_skill(args: Any) -> int:
    """技能管理: list/show/import/audit/consolidate/lint。"""
    skill_cmd = getattr(args, "skill_cmd", None)
    config = Config(
        profile=getattr(args, "profile", "default"),
        patch_file=getattr(args, "patch", None),
    )
    workspace = getattr(args, "cwd", None) or getattr(args, "workspace", None)
    manager = SkillManager(
        config.home, workspace=Path(workspace) if workspace else None, config=config
    )

    if skill_cmd == "list":
        skills = manager.list_all()
        if not skills:
            console.print("没有技能")
        else:
            console.print(f"{'名称':<28} {'来源':<8} {'次数':<5} 描述")
            for s in skills:
                console.print(
                    f"{s.ui_name:<28} {s.origin:<8} {s.use_count:<5} "
                    f"{(s.short_description or s.description)[:40]}"
                )
        return 0

    if skill_cmd == "show":
        name = getattr(args, "name", "")
        skill = manager.load(name)
        if skill:
            console.print(f"  名称: {skill.ui_name}")
            console.print(f"  slug: {skill.slug}  来源: {skill.origin}")
            console.print(f"  描述: {skill.description}")
            if skill.default_prompt:
                console.print(f"  默认提示: {skill.default_prompt}")
            console.print(f"\n{skill.body}")
        else:
            console.print(f"技能不存在: {name}")
        return 0

    if skill_cmd == "import":
        from pathlib import Path as _P

        src = _P(getattr(args, "path", "")).expanduser()
        skill = manager.import_skill(src)
        if skill:
            console.print(f"已导入技能: {skill.ui_name} → {skill.path}")
        else:
            console.print(f"导入失败 (未找到 SKILL.md): {src}")
            return 1
        return 0

    if skill_cmd == "audit":
        from ..skills.governance import audit

        rows = audit(manager)
        zombies = [r for r in rows if r.is_zombie]
        incomplete = [r for r in rows if r.incomplete]
        console.print(f"技能审计: 共 {len(rows)} 个技能")
        for r in rows:
            flags = []
            if r.is_zombie:
                flags.append("僵尸")
            if r.incomplete:
                flags.append("元数据不全")
            if not r.valid:
                flags.append("frontmatter非法")
            tag = f"  [{','.join(flags)}]" if flags else ""
            console.print(
                f"  {r.slug:<24} {r.origin:<8} use={r.use_count:<3} "
                f"闲置{r.days_idle:.0f}天{tag}"
            )
        console.print(f"\n僵尸技能 {len(zombies)} 个, 元数据不全 {len(incomplete)} 个")
        return 0

    if skill_cmd == "consolidate":
        from ..skills.governance import consolidate

        dry = not getattr(args, "apply", False)
        thr = float(getattr(args, "threshold", 0.7) or 0.7)
        proposals = consolidate(manager, dry_run=dry, threshold=thr)
        if not proposals:
            console.print("未发现相似技能对 (无需合并)")
            return 0
        mode = "dry-run (未改盘)" if dry else "已执行合并"
        console.print(f"相似技能合并提议 [{mode}]:")
        for pr in proposals:
            writable = "可写" if pr.writable else "只读(跳过删除)"
            console.print(
                f"  相似度 {pr.score}: 保留 `{pr.keeper.slug}` "
                f"← 并入 `{pr.loser.slug}` ({writable})"
            )
        return 0

    if skill_cmd == "lint":
        from ..skills.governance import lint

        name = getattr(args, "name", "")
        issues = lint(manager, name)
        if not issues:
            console.print(f"✓ 技能 `{name}` 通过检查")
        else:
            console.print(f"技能 `{name}` 发现 {len(issues)} 个问题:")
            for it in issues:
                console.print(f"  - {it}")
        return 0

    console.print(f"未知 skill 子命令: {skill_cmd}")
    return 1


# ===================================================================== cmd_memory


def cmd_memory(args: Any) -> int:
    """记忆管理。"""
    memory_cmd = getattr(args, "memory_cmd", None)
    config = Config(
        profile=getattr(args, "profile", "default"),
        patch_file=getattr(args, "patch", None),
    )
    store = MemoryStore(config.home)
    if memory_cmd == "list":
        stats = store.get_stats() if hasattr(store, "get_stats") else {}
        console.print(f"  MEMORY.md 条目: {stats.get('memory_lines', 0)}")
        console.print(f"  USER.md 条目: {stats.get('user_lines', 0)}")
        console.print(f"  全文索引条目: {stats.get('fts_entries', 0)}")
        console.print(f"  标签条目: {stats.get('tag_entries', 0)}")
    elif memory_cmd == "search":
        query = getattr(args, "query", "")
        results = store.search(query) if hasattr(store, "search") else []
        for r in results[:10]:
            console.print(f"  {r}")
    return 0
