"""`tuan mcp` —— MCP 协议管理 (拆分自 cmd_services.py)。"""

from __future__ import annotations

import datetime
import json
from typing import Any

from ..config import Config
from ._ui_singleton import console
from ..ui.format import Table

import logging
log = logging.getLogger(__name__)


def build_kernel(*a: Any, **k: Any) -> Any:
    """惰性构建内核: 仅实际执行 mcp 命令时才加载 app 链。"""
    from ..app import build_kernel as _f
    return _f(*a, **k)


def _mcp_build_kernel() -> Any:
    """构建内核并取出已连接的 MCP 客户端列表。"""
    try:
        kernel = build_kernel()
    except Exception as exc:  # noqa: BLE001
        console.print(f"内核启动失败: {exc}")
        return None, []
    try:
        clients = kernel.require("mcp_clients")
    except Exception:
        clients = []
    return kernel, clients


def _mcp_list(args: Any) -> int:
    # 轻量路径: 未配置任何 server 时无需构建内核 (常见情况)
    cfg = Config(profile=getattr(args, "profile", "default"),
                 patch_file=getattr(args, "patch", None))
    if not (cfg.get("mcp.servers", []) or []):
        console.print("未配置任何 MCP server。用 `tuan mcp add <name> <command>` 接入外部工具。")
        return 0
    kernel, clients = _mcp_build_kernel()
    if kernel is None:
        return 1
    cfg = kernel.require("config")
    servers = cfg.get("mcp.servers", []) or []
    table = Table(title="MCP Servers")
    table.add_column("Server")
    table.add_column("Endpoint")
    table.add_column("Status")
    table.add_column("Tools")
    client_by_name = {c.name: c for c in clients}
    # 远程 http/sse server 的实时状态 (来自融合层连接管理器)
    remote_status = {}
    _get = getattr(kernel, "get", None)
    mt = _get("mcp_remote") if callable(_get) else None
    if mt is not None:
        try:
            for entry in mt.status():
                remote_status[entry.name] = entry
        except Exception as exc:  # noqa: BLE001
            log.warning("_mcp_list(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    def _is_remote(s: dict) -> bool:
        transport = s.get("transport")
        if transport in ("http", "sse"):
            return True
        return "url" in s and transport != "stdio"

    for s in servers:
        name = s.get("name", s.get("command", "?"))
        if _is_remote(s):
            # 远程 server: endpoint 显示 url, 状态从融合层连接管理器取
            endpoint = s.get("url", f"transport={s.get('transport')}")
            entry = remote_status.get(name)
            if entry is None:
                table.add_row(name, str(endpoint), "未连接", "-")
            else:
                status = f"{entry.status} ({getattr(entry, 'transport', 'http')})"
                table.add_row(name, str(endpoint), status,
                              str(getattr(entry, "tool_count", 0)))
        else:
            command = " ".join([s.get("command", "")] + list(s.get("args", []) or []))
            client = client_by_name.get(name)
            if client is None:
                table.add_row(name, command, "未连接", "-")
            else:
                try:
                    n = len(client.list_tools())
                    table.add_row(name, command, "已连接", str(n))
                except Exception as exc:  # noqa: BLE001
                    table.add_row(name, command, f"错误: {exc}", "-")
    console.print(table)
    return 0


def _mcp_tools(args: Any) -> int:
    kernel, clients = _mcp_build_kernel()
    if kernel is None:
        return 1
    target = getattr(args, "server", None)
    if not clients:
        console.print("没有已连接的 MCP server。")
        return 0
    shown = 0
    for client in clients:
        if target and client.name != target:
            continue
        try:
            specs = client.list_tools()
        except Exception as exc:  # noqa: BLE001
            console.print(f"{client.name} 列举工具失败: {exc}")
            continue
        console.print(f"{client.name} — {len(specs)} 个工具")
        for spec in specs:
            desc = (spec.get("description") or "")[:90]
            console.print(f"  • {spec.get('name')}: {desc}")
        shown += 1
    if target and shown == 0:
        console.print(f"未找到已连接的 MCP server: {target}")
        return 1
    return 0


def _mcp_call(args: Any) -> int:
    kernel, clients = _mcp_build_kernel()
    if kernel is None:
        return 1
    server = getattr(args, "server")
    tool = getattr(args, "tool")
    raw = getattr(args, "json", None) or "{}"
    try:
        arguments = json.loads(raw)
    except json.JSONDecodeError as exc:
        console.print(f"参数不是合法 JSON: {exc}")
        return 1
    client = next((c for c in clients if c.name == server), None)
    if client is None:
        console.print(f"未找到已连接的 MCP server: {server}")
        return 1
    try:
        result = client.call_tool(tool, arguments)
    except Exception as exc:  # noqa: BLE001
        console.print(f"调用失败: {exc}")
        return 1
    console.print(result)
    return 0


def _mcp_add(args: Any) -> int:
    name = getattr(args, "name")
    command = getattr(args, "command")
    extra_args = list(getattr(args, "args", None) or [])
    env_list = list(getattr(args, "env", None) or [])
    timeout = getattr(args, "timeout", None)
    env = {}
    for kv in env_list:
        if "=" in kv:
            k, v = kv.split("=", 1)
            env[k] = v
        else:
            console.print(f"忽略无效的环境变量 (应为 KEY=VALUE): {kv}")
    server = {"name": name, "command": command, "args": extra_args, "env": env}
    if timeout:
        server["timeout"] = timeout
    try:
        config = Config()
    except Exception as exc:  # noqa: BLE001
        console.print(f"读取配置失败: {exc}")
        return 1
    servers = list(config.get("mcp.servers", []) or [])
    if any(s.get("name") == name for s in servers):
        console.print(f"已存在同名 server '{name}', 覆盖其配置。")
        servers = [s for s in servers if s.get("name") != name]
    servers.append(server)
    config.set_user("mcp.servers", servers)
    console.print(f"已添加 MCP server {name} -> {command} {' '.join(extra_args)}")
    console.print("下次启动会话 (或运行 `tuan mcp list`) 时即会加载该 server。")
    return 0


def _mcp_remove(args: Any) -> int:
    """删除一个已配置的 MCP server (从用户配置 mcp.servers 中移除)。"""
    name = getattr(args, "name")
    try:
        config = Config()
    except Exception as exc:  # noqa: BLE001
        console.print(f"读取配置失败: {exc}")
        return 1
    servers = list(config.get("mcp.servers", []) or [])
    remaining = [s for s in servers if s.get("name") != name]
    if len(remaining) == len(servers):
        console.print(f"未找到名为 '{name}' 的 MCP server。用 `tuan mcp list` 查看现有配置。")
        return 1
    config.set_user("mcp.servers", remaining)
    console.print(f"已移除 MCP server '{name}'。下次启动会话时不再连接它。")
    return 0


def _mcp_test(args: Any) -> int:
    kernel, clients = _mcp_build_kernel()
    if kernel is None:
        return 1
    name = getattr(args, "name")
    client = next((c for c in clients if c.name == name), None)
    if client is None:
        console.print(f"未找到已连接的 MCP server: {name}")
        return 1
    try:
        specs = client.list_tools()
    except Exception as exc:  # noqa: BLE001
        console.print(f"{name} 连通性测试失败: {exc}")
        return 1
    console.print(f"{name} 连接正常, 共 {len(specs)} 个工具可用:")
    for spec in specs:
        console.print(f"  • {spec.get('name')}")
    return 0


def _mcp_audit(args: Any) -> int:
    """查看 MCP 调用审计日志 (持久化 JSONL)。"""
    from ..tools.mcp.audit import MCPAuditStore
    from ..tools.mcp.client import _get_global_audit_store

    if getattr(args, "clear", False):
        store = MCPAuditStore()
        store.clear()
        console.print(f"已清空审计日志: {store.path}")
        return 0

    limit = getattr(args, "limit", 20) or 20
    store = _get_global_audit_store()
    entries = store.read(limit)
    if not entries:
        console.print(f"审计日志为空 (路径: {store.path})。启用 mcp.security.audit_enabled 后每次工具调用都会记录。")
        return 0

    table = Table(title=f"MCP 调用审计 (最近 {len(entries)} 条)")
    table.add_column("时间")
    table.add_column("Server")
    table.add_column("工具")
    table.add_column("结果")
    table.add_column("参数")
    for e in entries:
        ts = e.get("timestamp", 0)
        try:
            tstr = datetime.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M:%S")
        except (TypeError, ValueError, OSError):
            tstr = "-"
        args_summary = json.dumps(e.get("arguments", {}), ensure_ascii=False)
        if len(args_summary) > 60:
            args_summary = args_summary[:60] + "…"
        status = "✓" if e.get("success") else "✗"
        table.add_row(
            tstr,
            str(e.get("server", "-")),
            str(e.get("tool", "-")),
            status,
            args_summary,
        )
    console.print(table)
    console.print(f"\n审计日志路径: {store.path}")
    return 0


def _mcp_security(args: Any) -> int:
    """显示各 MCP server 的安全策略。"""
    from ..tools.mcp.plugin import _build_security_policy

    kernel, clients = _mcp_build_kernel()
    if kernel is None:
        return 1
    cfg = kernel.require("config")
    servers = cfg.get("mcp.servers", []) or []
    if not servers:
        console.print("未配置任何 MCP server。用 `tuan mcp add <name> <command>` 接入外部工具。")
        return 0
    target = getattr(args, "server", None)
    table = Table(title="MCP 安全策略")
    table.add_column("Server")
    table.add_column("白名单")
    table.add_column("黑名单")
    table.add_column("需确认")
    table.add_column("频率/分钟")
    table.add_column("审计")
    table.add_column("沙箱")
    for s in servers:
        name = s.get("name", s.get("command", "?"))
        if target and name != target:
            continue
        policy = _build_security_policy(s, cfg)
        allowed = ",".join(sorted(policy.allowed_tools)) if policy.allowed_tools is not None else "*"
        denied = ",".join(sorted(policy.denied_tools)) if policy.denied_tools else "-"
        confirm = ",".join(sorted(policy.require_confirm_tools)) if policy.require_confirm_tools else "-"
        table.add_row(
            name,
            allowed[:40],
            denied[:40],
            confirm[:40],
            str(policy.max_calls_per_minute),
            "开" if policy.audit_enabled else "关",
            "开" if policy.sandbox_enabled else "关",
        )
    console.print(table)
    console.print("\n配置位置: 各 server 的 security: 段 (allowed_tools / denied_tools / require_confirm_tools / max_calls_per_minute / audit_enabled / sandbox)。")
    return 0


def _mcp_task(args: Any) -> int:
    """查询单个后台 MCP task (B6 mcp_tasks_background)。"""
    kernel, _clients = _mcp_build_kernel()
    if kernel is None:
        return 1
    get = getattr(kernel, "get", None)
    tasks = get("mcp_tasks") if callable(get) else None
    if tasks is None:
        console.print("MCP 后台任务执行器未启用 (mcp.tasks.enabled=false)。")
        return 1
    task_id = getattr(args, "task_id", None)
    task = tasks.get(task_id)
    if task is None:
        console.print(f"未找到 MCP task: {task_id}")
        return 1
    console.print(f"task_id : {task.task_id}")
    console.print(f"server  : {task.server}")
    console.print(f"tool    : {task.tool}")
    console.print(f"status  : {task.status}")
    console.print(f"elapsed : {task.elapsed}s")
    if task.error:
        console.print(f"error   : {task.error}")
    if task.result:
        console.print(f"result  : {task.result[:1000]}")
    return 0


def _mcp_tasks(args: Any) -> int:
    """列出后台 MCP task (B6 mcp_tasks_background)。"""
    kernel, _clients = _mcp_build_kernel()
    if kernel is None:
        return 1
    get = getattr(kernel, "get", None)
    tasks = get("mcp_tasks") if callable(get) else None
    if tasks is None:
        console.print("MCP 后台任务执行器未启用 (mcp.tasks.enabled=false)。")
        return 1
    all_tasks = tasks.list_tasks()
    limit = getattr(args, "limit", 20) or 20
    if not all_tasks:
        console.print("没有后台 MCP task。长时 MCP 工具调用会自动转后台。")
        return 0
    table = Table(title=f"后台 MCP task (最近 {min(len(all_tasks), limit)} 条)")
    table.add_column("task_id")
    table.add_column("server")
    table.add_column("tool")
    table.add_column("status")
    table.add_column("elapsed")
    table.add_column("error")
    for t in all_tasks[:limit]:
        table.add_row(
            t.task_id,
            t.server,
            t.tool,
            t.status,
            f"{t.elapsed}s",
            (t.error or "-")[:40],
        )
    console.print(table)
    return 0


def cmd_mcp(args: Any) -> int:
    """MCP 协议管理。"""
    sub = getattr(args, "mcp_cmd", None)
    if sub == "list":
        return _mcp_list(args)
    if sub == "tools":
        return _mcp_tools(args)
    if sub == "call":
        return _mcp_call(args)
    if sub == "add":
        return _mcp_add(args)
    if sub == "remove":
        return _mcp_remove(args)
    if sub == "test":
        return _mcp_test(args)
    if sub == "audit":
        return _mcp_audit(args)
    if sub == "security":
        return _mcp_security(args)
    if sub == "task":
        return _mcp_task(args)
    if sub == "tasks":
        return _mcp_tasks(args)
    if sub == "oauth":
        return _mcp_oauth(args)
    console.print("未知子命令。可用: list / tools / call / add / remove / test / audit / security / task / tasks / oauth")
    return 1


def _mcp_oauth(args: Any) -> int:
    """MCP OAuth 生命周期: register / url / token / refresh / status / logout。

    真实接入 DCR + 授权码 + 刷新 (ports/oauth/mcp_oauth.py)。
    """
    from ..ports.oauth.mcp_oauth import (
        McpOAuthConfig,
        McpOAuthManager,
        load_token,
        mcp_oauth_token_path,
    )

    action = getattr(args, "oauth_action", "status")
    name = getattr(args, "name", None)
    url = getattr(args, "url", "") or ""
    if not url and name:
        cfg = Config(profile=getattr(args, "profile", "default"),
                     patch_file=getattr(args, "patch", None))
        servers = cfg.get("mcp.servers", []) or []
        for s in servers:
            if isinstance(s, dict) and s.get("name") == name:
                url = str(s.get("url") or "")
                break
        if not url:
            console.print(f"[red]找不到 server '{name}' 的 URL[/red]")
            return 1
    if not url:
        console.print("[red]需要 --url <server_url> 或 --name <server>[/red]")
        return 1

    token_path = str(mcp_oauth_token_path(url))
    meta: dict[str, Any] = {}
    cfg_obj = McpOAuthConfig(server_root=url, oauth_metadata=meta,
                             token_store_path=token_path)
    mgr = McpOAuthManager(cfg_obj)

    if action == "register":
        try:
            cid = mgr.ensure_client()
        except Exception as exc:  # noqa: BLE001 - 失败输出原因
            console.print(f"[red]DCR 注册失败: {exc}[/red]")
            return 1
        console.print(f"[green]✓ 客户端注册成功[/green] client_id={cid}")
        console.print(f"  [dim]token store: {token_path}[/dim]")
        return 0

    if action == "url":
        try:
            cid = mgr.ensure_client()
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]DCR 注册失败: {exc}[/red]")
            return 1
        state = "tuan_mcp_oauth"
        auth_url, verifier = mgr.build_authorize_url(state)
        console.print(f"[green]授权 URL[/green] (浏览器打开, 授权后取 code):")
        console.print(f"  {auth_url}")
        console.print(f"  [dim]PKCE verifier: {verifier}[/dim]")
        console.print("  [dim]code 参数回传: `tuan mcp oauth --action token --code <code> --verifier <verifier>`[/dim]")
        return 0

    if action == "token":
        code = getattr(args, "code", "") or ""
        verifier = getattr(args, "verifier", "") or ""
        if not code:
            console.print("[red]需要 --code <授权码>[/red]")
            return 1
        try:
            tok = mgr.exchange(code, verifier)
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]换 token 失败: {exc}[/red]")
            return 1
        console.print(f"[green]✓ token 已获取并持久化[/green] "
                      f"access_token={tok.access_token[:10]}… 过期={tok.expires_at}")
        return 0

    if action == "refresh":
        try:
            tok = mgr.get_valid_token()
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]刷新/读取失败: {exc}[/red]")
            return 1
        console.print(f"[green]✓ 有效 token[/green] access_token={tok.access_token[:10]}…")
        return 0

    if action == "status":
        tok = load_token(token_path)  # type: ignore[assignment]
        if tok is None:
            console.print("[yellow]未登录[/yellow] (无 token store)")
            console.print(f"  [dim]{token_path}[/dim]")
            return 1
        console.print(f"[green]已登录[/green] access_token={tok.access_token[:10]}… "
                      f"refresh={'有' if tok.refresh_token else '无'} 过期={tok.expires_at}")
        return 0

    if action == "logout":
        mgr.logout()
        console.print("[green]✓ 已登出 (token 与 client 注册已清除)[/green]")
        return 0

    console.print("未知 oauth action。可用: register / url / token / refresh / status / logout")
    return 1
