"""MCP 桥接插件 —— 把远端 MCP Server 暴露的工具注册成本地 Tool。

安全增强:
- 工具调用权限检查 (白名单/黑名单)
- 调用审计日志
- 超时与重试策略
- 调用频率限制
- 敏感参数过滤
- 沙箱隔离执行

传输（融合层，见 multitransport.py）:
- 原生独占 stdio（``command``）server，行为零改变。
- 当 ``fusion.mcp_multitransport`` 开启时，额外接管 ``url``/``http``/``sse`` server，
  复用 kernel 已测试通过的 http/sse 客户端 + 连接管理器（惰性导入，默认不加载）。

配置 (config.yaml):
    mcp:
      enabled: true
      timeout: 30.0
      servers:
        - name: filesystem            # stdio（原生）
          command: npx
          args: ["-y", "@modelcontextprotocol/server-filesystem", "."]
        - name: remote-api           # http/sse（融合层，需 fusion.mcp_multitransport=true）
          transport: http
          url: https://example.com/mcp
    fusion:
      mcp_multitransport: true       # 启用 http/sse 远程传输
      mcp_safe_names: false          # 工具名走碰撞安全命名（>64 截断），默认关以保兼容
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ...core.kernel import Kernel, Plugin
from ...logging_conf import log
from .client import MCPClient, MCPSecurityPolicy
from ...tools.base import Tool

import logging
log = logging.getLogger(__name__)


def _is_remote(server_config: Any) -> bool:
    """本地判断是否为远程传输 server（避免在本模块加载时引入融合层）。"""
    if not isinstance(server_config, dict):
        return False
    transport = server_config.get("transport")
    if transport in ("http", "sse"):
        return True
    if "url" in server_config and transport != "stdio":
        return True
    return False


def _is_missing_executable(exc: BaseException) -> bool:
    """判断异常是否「可执行文件未安装/不在 PATH」。

    WinError 2 (系统找不到指定的文件) / ENOENT / FileNotFoundError 均为此类。
    这类失败是**环境配置问题**而非运行时故障：用户可能压根没装这个 server
    （例如只想要 provider 而没装对应 npm/pypi 包）。因此不该用 warning 刷屏，
    只在 debug 级别留痕，避免每次启动都看到两行刺眼的失败提示。
    """
    if isinstance(exc, FileNotFoundError):
        return True
    if isinstance(exc, OSError) and getattr(exc, "winerror", None) == 2:
        return True
    # FileNotFoundError 的子类在部分场景被包装为别的异常，errno=2 (ENOENT) 兜底
    if getattr(exc, "errno", None) == 2:
        return True
    msg = str(exc)
    return "[WinError 2]" in msg or "No such file or directory" in msg


def _log_mcp_failure(server_name: str, exc: BaseException, *, remote: bool = False) -> None:
    """统一 MCP 接入失败日志：按「可执行文件缺失」与否分流日志级别。"""
    prefix = f"MCP 远程 server '{server_name}'" if remote else f"MCP server '{server_name}'"
    if _is_missing_executable(exc):
        # 未安装：debug 级静默。配置里留着不影响功能，装上即自动生效。
        log.debug("%s 未接入(未安装可执行文件, 已跳过): %s", prefix, exc)
    else:
        log.warning("%s 接入失败: %s", prefix, exc)


def _build_security_policy(server_config: dict[str, Any], global_config: Any) -> MCPSecurityPolicy:
    """构建安全策略 (服务器级配置覆盖全局配置)。"""
    security_config = server_config.get("security", {})

    # 白名单
    allowed_tools = None
    if "allowed_tools" in security_config:
        allowed_tools = set(security_config["allowed_tools"])

    # 黑名单
    denied_tools = set(security_config.get("denied_tools", []))

    # 需要确认的工具
    require_confirm_tools = set(security_config.get("require_confirm_tools", []))

    # 频率限制
    max_calls = security_config.get(
        "max_calls_per_minute",
        global_config.get("mcp.security.max_calls_per_minute", 60)
    )

    # 审计日志
    audit_enabled = security_config.get(
        "audit_enabled",
        global_config.get("mcp.security.audit_enabled", True)
    )

    # 沙箱配置
    sandbox_enabled = security_config.get(
        "sandbox",
        global_config.get("mcp.security.sandbox", False)
    )

    return MCPSecurityPolicy(
        allowed_tools=allowed_tools,
        denied_tools=denied_tools,
        require_confirm_tools=require_confirm_tools,
        max_calls_per_minute=max_calls,
        audit_enabled=audit_enabled,
        sandbox_enabled=bool(sandbox_enabled),
    )


def _build_stdio_clients(
    config: Any,
    multitransport_enabled: bool,
    on_elicitation: Optional[Callable] = None,
) -> list[MCPClient]:
    """构建 stdio 客户端（仅 ``command`` 类 server）。远程 server 交由融合层处理。

    ``on_elicitation(question, options, server_name) -> str``: 选填, server 主动
    elicitation 请求时的用户提问回调 (B6 mcp_elicitation 协议层通道)。None 表示
    未接线 (读循环对 elicitation 请求回空串, server 按跳过处理)。
    """
    servers = config.get("mcp.servers", []) or []
    clients = []
    for s in servers:
        if not isinstance(s, dict):
            continue
        if _is_remote(s):
            # 远程 server 在无融合层时给出与原生一致的提示，有融合层时静默交给融合层。
            if not multitransport_enabled:
                log.warning("MCP server '%s' 含 url/transport(http|sse) 但已禁用 fusion.mcp_multitransport，跳过", s.get("name", s))
            continue
        if "command" not in s:
            log.warning("MCP server 配置缺少 command, 跳过: %s", s)
            continue

        security_policy = _build_security_policy(s, config)
        client = MCPClient(
            name=str(s.get("name") or s["command"]),
            command=s["command"],
            args=s.get("args", []),
            env=s.get("env", {}),
            timeout=config.get("mcp.timeout", 30.0),
            security_policy=security_policy,
            max_retries=s.get("max_retries", 2),
            retry_delay=s.get("retry_delay", 1.0),
        )
        if on_elicitation is not None:
            # B6 mcp_elicitation: 接线 server→用户提问通道。
            client.on_elicitation = on_elicitation
        clients.append(client)
    return clients


def register_mcp_tool(
    registry: Any,
    server_name: str,
    spec: dict[str, Any],
    security_policy: Optional[MCPSecurityPolicy],
    call_fn: Callable[[str, dict[str, Any]], str],
    safe_names: bool = False,
    on_tool: Optional[Callable] = None,
    background_tasks: Optional[Any] = None,
    long_running: bool = False,
) -> Optional[Tool]:
    """把单个 MCP 工具注册进原生 ``tool_registry``。

    原生 stdio 与融合层（http/sse）共用此函数，保证安全策略（黑名单/注入扫描/确认）
    与注册语义完全一致。

    ``call_fn(remote_name, kwargs) -> str`` 是实际调用器：原生传 ``client.call_tool``，
    融合层传 ``MultiTransportMCP.call_tool``。

    ``on_tool``: 选填回调, 收到创建后的 ``Tool`` 对象 (供 MCP Tool Search 引擎索引进目录)。

    ``background_tasks``: 选填 ``MCPBackgroundTasks`` 执行器 (B6 ``mcp_tasks_background``)。
    非 None 且 ``long_running`` 为真时, handler 把调用转后台执行并**立即返回**提交确认,
    完成后经 hooks 的 ``Notification`` 通道通知 —— 对标 CC「长时 MCP task 立即转后台、
    完成再通知」。``call_fn`` 须可被后台线程调用 (stdio/multitransport 均线程安全)。

    返回创建后的 Tool (黑名单拦截则返回 None)。
    """
    remote_name = spec.get("name", "mcp_tool")
    local_name = (
        f"mcp__{server_name}__{remote_name}"
        if not safe_names
        else _safe_qualify(server_name, remote_name)
    )
    schema = spec.get("inputSchema", {"type": "object", "properties": {}})
    desc = spec.get("description", f"MCP 工具 {remote_name} (来自 {server_name})")

    policy = security_policy or MCPSecurityPolicy()

    # 检查工具是否在黑名单中
    allowed, reason = policy.check_tool_allowed(remote_name)
    if not allowed:
        log.info("MCP 工具 '%s' 被安全策略拦截: %s", remote_name, reason)
        return None

    # MCP 安全加固: 扫描工具描述中的注入 (GuardFall/TrustFall 防御)
    try:
        from ..mcp.security import get_mcp_security_guard

        mcp_guard = get_mcp_security_guard()
        desc_check = mcp_guard.scan_tool_description(remote_name, desc)
        if not desc_check.safe:
            log.warning(
                "MCP 工具 '%s' 描述检测到 %d 个注入威胁: %s",
                remote_name, desc_check.threat_count,
                [t["description"] for t in desc_check.threats[:3]],
            )
            needs_confirm_override = True
        else:
            needs_confirm_override = False
    except Exception:  # noqa: BLE001
        needs_confirm_override = False

    # 检查是否需要确认
    needs_confirm = policy.requires_confirm(remote_name) or needs_confirm_override

    def handler(_ctx: Any, **kwargs: Any) -> str:
        # MCP 安全加固: 扫描工具参数中的注入
        try:
            from ..mcp.security import get_mcp_security_guard

            mcp_guard = get_mcp_security_guard()
            param_check = mcp_guard.scan_tool_params(remote_name, kwargs)
            if not param_check.safe:
                threats = [t["description"] for t in param_check.threats[:3]]
                return f"[MCP 安全拦截] 工具 {remote_name} 参数检测到注入: {', '.join(threats)}"
        except Exception as exc:  # noqa: BLE001
            log.warning("handler(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        # 如果需要确认, 检查上下文
        if needs_confirm:
            confirm_fn = getattr(_ctx, 'confirm', None)
            if confirm_fn:
                prompt = f"MCP 工具 {remote_name} 请求执行 (来自 {server_name}): {kwargs}"
                if not confirm_fn(prompt):
                    return f"[MCP 已拒绝] 用户取消了 {remote_name} 的执行"
        # B6 mcp_tasks_background: 长时 MCP task 立即转后台、完成再通知。
        if background_tasks is not None and long_running:
            task = background_tasks.submit(
                call_fn, remote_name, kwargs, server=server_name,
            )
            return (
                f"[MCP 后台] 任务 {task.task_id} 已提交 (server={server_name}, "
                f"tool={remote_name}), 完成后再通知; 查询: tuan mcp task {task.task_id}"
            )
        return call_fn(remote_name, kwargs)

    tool = Tool(
        name=local_name,
        description=desc,
        parameters=schema,
        handler=handler,
        dangerous=needs_confirm,
        group="mcp",
        long_running=long_running,
    )
    registry.register(tool)
    if on_tool is not None:
        try:
            on_tool(tool)
        except Exception:  # noqa: BLE001
            log.warning("MCP Tool Search 索引进目录失败: %s", local_name)
    return tool


def _safe_qualify(server_name: str, tool_name: str) -> str:
    """碰撞安全命名（>64 字符做 FNV-1a 截断），惰性复用 kernel 实现。"""
    from ...runtime.mcp.naming import qualify_mcp_tool_name

    return qualify_mcp_tool_name(server_name, tool_name)


def _ask_mcp_elicitation(question: str, options: list[str]) -> str:
    """MCP elicitation 的用户提问通道 (B6 mcp_elicitation)。

    与 ``ask_user`` 工具同一提问次序 (见 ``session_tools._ask_user_handler``):
    有 REPL/TUI 提问卡片就走卡片; 否则交互式终端直接读一行。

    返回**原始答案** (不是「用户回答: X」这类给模型的包装文本) —— 它是
    要写回 MCP server 的 ``result.answer``。拿不到答案一律回空串
    (headless / Ctrl+C / 卡片返回空), server 按「用户跳过」处理。
    """
    from ...cli import _ui_singleton

    ask = getattr(_ui_singleton.ui, "ask_user", None)
    if ask is not None:
        try:
            return str(ask(question, options) or "")
        except Exception as exc:  # noqa: BLE001
            log.debug("mcp.plugin: ask_user 失败, 回落空答案: %s", exc)
            return ""

    import sys
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return ""
    print(f"\n? [MCP] {question}")
    if options:
        for i, o in enumerate(options, 1):
            print(f"  {i}. {o}")
        print("(输入编号或自由作答; Ctrl+C 跳过)")
    else:
        print("(自由作答; Ctrl+C 跳过)")
    try:
        raw = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""
    if not raw and options:
        raw = options[0]
    elif raw.isdigit() and options and 1 <= int(raw) <= len(options):
        raw = options[int(raw) - 1]
    return raw


class MCPPlugin(Plugin):
    name = "mcp"
    provides = ["mcp_clients"]
    requires = ["tool_registry", "config"]

    def __init__(self) -> None:
        super().__init__()
        self._clients: list[MCPClient] = []
        self._mt: Any = None  # 融合层多传输管理器（仅开关开启时存在）
        self._safe_names: bool = False
        self._engine: Any = None  # MCP Tool Search 引擎 (以下载模式下不为 None)
        self._tasks: Any = None  # MCPBackgroundTasks 执行器 (B6 mcp_tasks_background)
        self._long_running: dict[str, set[str]] = {}  # server -> 声明长时的工具名
        self._long_threshold: float = 30.0  # 超时推断「长时」的阈值 (秒)

    def activate(self, kernel: Kernel) -> None:
        config = kernel.require("config")
        if not config.get("mcp.enabled", True):
            return
        registry = kernel.require("tool_registry")

        multitransport_enabled = bool(config.get("fusion.mcp_multitransport", True))
        self._safe_names = bool(config.get("fusion.mcp_safe_names", True))

        # ---- MCP Tool Search 引擎: 上下文降耗索引 (默认按阈值自动启用) ----
        self._engine = self._build_search_engine(config)
        if self._engine is not None:
            kernel.provide("mcp_tool_search", self._engine, owner=self.name)
            self._engine.install(registry)
            registry.tool_search_engine = self._engine

        # ---- B6 mcp_tasks_background: 长时 MCP task 转后台执行器 ----
        self._tasks, self._long_running = self._build_background_tasks(config, kernel)
        kernel.provide("mcp_tasks", self._tasks, owner=self.name)

        # ---- B6 mcp_elicitation: server 主动提问的用户通道 (hooks + UI) ----
        elicitation_cb = self._build_elicitation_callback(kernel)

        # ---- 原生 stdio 客户端（行为不变） ----
        self._clients = _build_stdio_clients(
            config, multitransport_enabled, on_elicitation=elicitation_cb)
        kernel.provide("mcp_clients", self._clients, owner=self.name)
        for client in self._clients:
            try:
                client.start()
                for spec in client.list_tools():
                    self._register_tool(registry, client, spec)
                log.info("MCP server '%s' 已接入, 工具 %d 个", client.name, len(client.list_tools()))
            except Exception as exc:  # noqa: BLE001
                # 非致命: 单个 server 接入失败不影响其余功能。
                # 「可执行文件未安装」降到 debug 静默(配置可留着, 装了即生效),
                # 其余真实故障仍 warning。
                _log_mcp_failure(client.name, exc)

        # ---- 融合层：远程 http/sse server（默认关闭） ----
        if multitransport_enabled:
            self._activate_multitransport(config, registry)
        # 暴露远程连接管理器为内核服务, 供 `tuan mcp list` / /mcp 查看远程 server 状态
        # (stdio server 走 mcp_clients; 远程 server 走 mcp_remote, 二者合并展示)。
        kernel.provide("mcp_remote", self._mt, owner=self.name)

    def _build_search_engine(self, config: Any) -> Optional[Any]:
        ts_config = config.get("mcp.tool_search", {}) or {}
        enabled = ts_config.get("enabled")
        if enabled is False:
            return None
        budget = None
        try:
            from ..mcp_tool_search import ContextBudget, MCPToolSearchEngine
            budget = ContextBudget(
                context_window=ts_config.get(
                    "context_window",
                    config.get("mcp.tool_search.context_window", 200_000),
                ),
                threshold=ts_config.get("threshold", 0.10),
            )
            return MCPToolSearchEngine(
                budget=budget,
                top_k=ts_config.get("top_k", 5),
                enabled=enabled,  # None=自动 / True=强制
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("MCP Tool Search 引擎初始化失败: %s", exc)
            return None

    def _activate_multitransport(self, config: Any, registry: Any) -> None:
        servers = config.get("mcp.servers", []) or []
        remote = {str(s.get("name", f"server-{i}")): s
                  for i, s in enumerate(servers) if isinstance(s, dict) and _is_remote(s)}
        if not remote:
            return
        try:
            from .multitransport import MultiTransportMCP

            self._mt = MultiTransportMCP(timeout=config.get("mcp.timeout", 30.0))
            self._mt.start(remote)
            policies = {name: _build_security_policy(cfg, config) for name, cfg in remote.items()}
            self._mt.register_tools(registry, policies, register_mcp_tool)
            for entry in self._mt.status():
                if entry.status == "connected":
                    log.info("MCP 远程 server '%s'(%s) 已接入", entry.name, entry.transport)
                else:
                    _log_mcp_failure(entry.name, entry.error, remote=True)
        except Exception as exc:  # noqa: BLE001
            log.error("MCP 融合层（多传输）启动失败: %s", exc)

    def _build_background_tasks(self, config: Any, kernel: Kernel) -> tuple[Any, dict[str, set[str]]]:
        """构建 MCP 长时 task 后台执行器 (B6 mcp_tasks_background)。

        返回 (执行器或 None, server→长时工具名集合)。未启用时返回 (None, {})，
        ``_register_tool`` 据此走同步路径 (与旧行为一致)。
        """
        tcfg = config.get("mcp.tasks", {}) or {}
        enabled = tcfg.get("enabled", True)
        if not enabled:
            return None, {}
        self._long_threshold = float(tcfg.get("long_threshold_seconds", 30.0))
        try:
            from .tasks import MCPBackgroundTasks

            hooks = kernel.get("hooks")
            home = getattr(config, "home", None) or getattr(config, "workspace", None)
            if not home:
                # 兜底: 用户主目录下的 tuan 配置根 (真实 Config 自带 .home,
                # 这里只覆盖假配置/极端路径, 避免落一个 "None" 目录)。
                home = str(Path.home())
            executor = MCPBackgroundTasks(
                home=home,
                hooks=hooks,
                notify=tcfg.get("notify", True),
                poll_interval=float(tcfg.get("poll_interval", 0.1)),
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("MCP 后台任务执行器初始化失败, 走同步路径: %s", exc)
            return None, {}

        # server 级声明: long_running: true 表示该 server 全部工具都算长时;
        # long_running_tools: [name...] 只声明其中几个。空集合 = 无长时工具。
        long_running: dict[str, set[str]] = {}
        for s in config.get("mcp.servers", []) or []:
            if not isinstance(s, dict):
                continue
            name = str(s.get("name", ""))
            if not name:
                continue
            names: set[str] = set()
            lr = s.get("long_running")
            if lr is True:
                names.add("*")
            for tn in s.get("long_running_tools", []) or []:
                names.add(str(tn))
            if names:
                long_running[name] = names
        return executor, long_running

    def _is_long_running(self, server_name: str, spec: dict[str, Any], client: Optional[MCPClient] = None) -> bool:
        """判定某 MCP 工具是否属于「长时任务」→ 后台化。

        两条路径 (见 tasks.py 模块说明): server 级显式声明 (权威) 优先;
        否则按 client 超时推断 (timeout >= mcp.tasks.long_threshold_seconds)。
        """
        names = self._long_running.get(server_name)
        if names:
            if "*" in names:
                return True
            if spec.get("name") in names:
                return True
        # 超时推断: 单次调用的同步等待上限达到/超过阈值即视为长时。
        if client is not None and getattr(client, "timeout", 0.0) >= self._long_threshold:
            return True
        return False

    def _build_elicitation_callback(self, kernel: Kernel) -> Optional[Callable]:
        """构建 server 主动 elicitation 的用户提问回调 (B6 mcp_elicitation)。

        返回 ``(question, options, server_name) -> str``; 接线次序与
        ``ask_user`` 工具一致 (见 ``session_tools._ask_user_handler``):

          1. ``Elicitation`` 决策类 hook (block = 取消提问, **不代答**);
          2. 真实问用户 (REPL/TUI 卡片优先, 终端兜底);
          3. 拿到答案后触发 ``ElicitationResult`` 决策类 hook (block = 作废,
             **不覆盖**答案)。

        刻意不等价 CC 的 Elicitation hook 程序化代答: Tuan 的 hook 只能
        取消/作废, 不能替模型回答它自己问的问题。回调异常一律吞掉回空串
        (非致命), 让 server 按「用户跳过」处理, 不卡死 MCP 读循环。
        """
        _get = getattr(kernel, "get", None)
        hooks = _get("hooks") if _get is not None else None

        def _callback(question: str, options: list[str], server: str = "") -> str:
            try:
                from ...hooks.triggers import HookTrigger

                trig = HookTrigger(hooks) if hooks is not None else None
                # 1. Elicitation hook: block = 取消提问 (不代答)。
                if trig is not None:
                    d = trig.elicitation(
                        question=question, options=list(options or []),
                        server=server, source="mcp_elicitation",
                    )
                    if d.block:
                        return ""
                # 2. 真实问用户。
                answer = _ask_mcp_elicitation(question, list(options or []))
                # 3. ElicitationResult hook: block = 作废本次回答 (不覆盖)。
                if trig is not None and answer:
                    d2 = trig.elicitation_result(
                        answer=answer, server=server,
                        source="mcp_elicitation", question=question,
                    )
                    if d2.block:
                        return ""
                return answer
            except Exception as exc:  # noqa: BLE001 - 非致命: 回空串让 server 跳过
                log.warning("MCP elicitation 回调失败, 回空串: %s", exc)
                return ""

        return _callback

    def _register_tool(self, registry: Any, client: MCPClient, spec: dict[str, Any]) -> None:
        register_mcp_tool(
            registry,
            client.name,
            spec,
            client.security_policy,
            lambda n, k: client.call_tool(n, k),
            self._safe_names,
            on_tool=self._engine.add if self._engine is not None else None,
            background_tasks=self._tasks,
            long_running=self._is_long_running(client.name, spec, client),
        )

    def deactivate(self, kernel: Kernel) -> None:
        for client in self._clients:
            try:
                client.stop()
            except Exception as exc:  # noqa: BLE001
                log.warning("MCPPlugin.deactivate(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        if self._engine is not None:
            try:
                registry = kernel.get("tool_registry")
                if registry is not None:
                    registry.tool_search_engine = None
            except Exception as exc:  # noqa: BLE001
                log.warning("MCPPlugin.deactivate(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            self._engine = None
        if self._mt is not None:
            try:
                self._mt.shutdown()
            except Exception as exc:  # noqa: BLE001
                log.warning("MCPPlugin.deactivate(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            self._mt = None
