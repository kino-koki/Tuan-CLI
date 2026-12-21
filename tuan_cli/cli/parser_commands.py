"""tuan 子命令注册 —— 从 parser.py 拆出的命令域声明。

`build_parser()` 只负责全局 flag 与 `subparsers` 入口, 各子命令的
ArgumentParser 声明集中在本模块的 `register_subcommands(sub)` 里,
避免入口文件被近千行 argparse 样板淹没。

拆分自 parser.py (2026-10-06), 行为不变。
"""

from __future__ import annotations

import argparse
from typing import Any

# dispatch 子命令共用的五模式 (与 tuan_cli/agents/base.py TaskRequest.mode 对齐)
_DISPATCH_MODES = ("chat", "sync", "qwen_office", "auto", "yolo")


class _DedupSub:
    """拦截 add_parser, 已注册的同名命令则跳过 (返回独立 dummy, 不冲突)。

    register_subcommands 先调用 subcommands/ 的 9 个分片 (完整命令面, 含
    session compare/trend/replay 等增强子命令), 旧的内联注册代码随后以本
    包装器执行: 与分片重叠的命令被跳过, 仅分片未覆盖的
    evolve/team/teamlead 正常注册。避免 argparse 重复子解析器冲突。
    """

    def __init__(self, real: Any) -> None:
        self._real = real

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def add_parser(self, name: str, **kwargs: Any) -> argparse.ArgumentParser:
        if name in self._real.choices:
            return argparse.ArgumentParser(prog=name, add_help=False)
        parser: argparse.ArgumentParser = self._real.add_parser(name, **kwargs)
        return parser


def _register_subcommand_slices(sub: Any) -> None:
    """调用 subcommands/ 的 9 个分片, 注册完整命令面。

    分片覆盖旧内联注册的全部命令 (超集), 并新增 goal/loop/workflow/dag/
    diff/image/fastindex/verify 等 39 个此前仅 slash 可达的顶层子命令,
    以及 session compare/trend/replay 等增强子命令。
    """
    from .subcommands import (
        agent_features,
        core_runtime,
        kernel_models,
        ledger_ops,
        misc_compat,
        observe_verify,
        safety_cli,
        session_workspace,
        trust_policy,
    )

    for _fn in (
        core_runtime.register_core_runtime,
        kernel_models.register_kernel_models,
        agent_features.register_agent_features,
        observe_verify.register_observe_verify,
        safety_cli.register_safety_cli,
        misc_compat.register_misc_compat,
        ledger_ops.register_ledger_ops,
        trust_policy.register_trust_policy,
        session_workspace.register_session_workspace,
    ):
        _fn(sub)


def _add_network_parser(sub: Any, name: str, help_text: str) -> argparse.ArgumentParser:
    """注册 `tuan <name> <configuration|con|config> [action key? value?]`。

    网络/搜索配置基础设施入口。``network`` 与 ``net`` 等价, command 层又提供
    ``configuration`` / ``con`` / ``config`` 三个等价别名, 满足「长写 tuan network
    configuration、短写 tuan net con」两种肌肉记忆。
    """
    p: argparse.ArgumentParser = sub.add_parser(name, help=help_text)
    p.set_defaults(func="cmd_network")
    nsub = p.add_subparsers(dest="network_cmd", required=True)
    for _n, _h in (
        ("configuration", "查看/设定联网/搜索配置 (别名 con/config)"),
        ("con", "configuration 的简化别名"),
        ("config", "configuration 的另一别名"),
    ):
        cp = nsub.add_parser(_n, help=_h)
        cp.add_argument(
            "action", nargs="?", default="list", help="list|dump|get|set (省略=list)"
        )
        cp.add_argument("key", nargs="?", default=None, help="配置项 (get/set 用)")
        cp.add_argument("value", nargs="?", default=None, help="配置值 (set 用)")
        cp.set_defaults(func="cmd_network")
    return p


def register_subcommands(sub: Any) -> None:
    """注册全部 tuan 子命令到 subparsers。"""

    # 先注册完整命令面 (subcommands/ 分片, 超集); 旧内联代码随后以 _DedupSub
    # 包装执行, 重叠命令被跳过, 仅分片未覆盖的 evolve/team/teamlead 补注册。
    _register_subcommand_slices(sub)
    sub = _DedupSub(sub)

    p = sub.add_parser(
        "acp",
        help="以 Agent Client Protocol server 运行, 供 IDE (VS Code/Zed/JetBrains) 驱动",
    )
    p.add_argument(
        "--login",
        action="store_true",
        help="执行终端鉴权后退出 (ACP 客户端触发的 AuthMethodTerminal 入口)",
    )
    p.add_argument("--workspace", help="工作区目录 (默认当前目录)")
    p.set_defaults(func="cmd_acp")

    pw = sub.add_parser(
        "web", help="启动本地 Web 工作台 (DeepSeek-harness 风格, 断网可用)"
    )
    pw.add_argument("--host", default=None, help="监听地址 (默认 127.0.0.1)")
    pw.add_argument("--port", type=int, default=8090,
                    help="监听端口 (默认 8090; 占用自动顺延, 0 = 系统随机分配)")
    pw.add_argument("--workspace", default=None, help="工作区路径 (默认当前目录)")
    pw.add_argument("--no-open", dest="no_open", action="store_true",
                    help="只启动服务, 不自动打开浏览器")
    pw.add_argument("--no-reuse", dest="no_reuse", action="store_true",
                    help="已有工作台在运行也强制另起一个")
    pw.set_defaults(func="cmd_web")

    pwp = sub.add_parser(
        "webphone", help="启动竖屏手机 Web 工作台 (断网可用)"
    )
    pwp.add_argument("--host", default=None, help="监听地址 (默认 127.0.0.1)")
    pwp.add_argument("--port", type=int, default=8091,
                     help="监听端口 (默认 8091; 占用自动顺延, 0 = 系统随机分配)")
    pwp.add_argument("--workspace", default=None, help="工作区路径 (默认当前目录)")
    pwp.add_argument("--no-open", dest="no_open", action="store_true",
                     help="只启动服务, 不自动打开浏览器")
    pwp.add_argument("--no-reuse", dest="no_reuse", action="store_true",
                     help="已有工作台在运行也强制另起一个")
    pwp.set_defaults(func="cmd_webphone")

    p = sub.add_parser(
        "dev", help="自主开发循环 (分析→实现→自测→核实→汇报, 直到你满意)"
    )
    p.add_argument("task", help="开发任务描述")
    p.add_argument("--model", help="临时覆盖模型名")
    p.add_argument(
        "--mode",
        choices=[
            "standard", "yolo", "plan",
            "chat", "sync", "auto", "yolo", "qwen_office",
        ],
        help="临时切换运行模式 (旧三档 standard/yolo/plan 或六模式 "
             "chat/sync/auto/yolo/qwen_office)",
    )
    p.add_argument(
        "--permission-mode",
        choices=[
            "default",
            "acceptEdits",
            "plan",
            "auto",
            "dontAsk",
            "bypassPermissions",
        ],
        dest="permission_mode",
        default=argparse.SUPPRESS,
        help="Claude Code 风格权限模式",
    )

    p.add_argument(
        "--effort",
        choices=["low", "medium", "high", "xhigh", "max"],
        help="推理投入级别 (low/medium/high/xhigh/max)",
    )
    p.set_defaults(func="cmd_dev")

    p = sub.add_parser("run", help="headless 一次性任务")
    p.add_argument(
        "task",
        nargs="?",
        default="",
        help="任务描述 (可省略: stdin 为管道时读取 stdin 作为任务)",
    )
    p.add_argument(
        "-p",
        "--print",
        action="store_true",
        dest="print_mode",
        help="简洁 headless 模式: 不进 TUI/不打印横幅装饰, 纯文本流式输出到 stdout (stderr 仅错误), 退出码 0=成功 1=失败",
    )
    p.add_argument(
        "--output-format",
        dest="output_format",
        choices=["text", "json", "stream-json"],
        default="text",
        help="输出格式: text(默认纯文本) / json(每行一个 NDJSON 事件: "
             "text/tool_call/tool_result/thinking/finish) / "
             "stream-json(Claude Code 消息级事件流: system/init, assistant, user, result)",
    )
    p.add_argument(
        "--bare",
        action="store_true",
        help="CI/纯净模式: 仅用内置默认配置+内置工具, 跳过用户配置/skills/hooks/MCP/memory自动注入",
    )
    p.add_argument(
        "--yes", "-y", action="store_true",
        help="自动批准通常需确认的操作;硬红线仍阻止 (等同于 --mode yolo)",
    )
    p.add_argument("--no-stream", action="store_true", help="关闭流式输出")
    p.add_argument(
        "--bg", action="store_true", help="后台运行, 不阻塞终端 (用 tuan bg 查看进度)"
    )
    p.add_argument("--model", help="临时覆盖模型名")
    p.add_argument(
        "--mode",
        choices=[
            "standard", "yolo", "plan",
            "chat", "sync", "auto", "yolo", "qwen_office",
        ],
        help="临时切换运行模式 (旧三档 standard/yolo/plan 或六模式 "
             "chat/sync/auto/yolo/qwen_office)",
    )
    p.add_argument(
        "--permission-mode",
        choices=[
            "default",
            "acceptEdits",
            "plan",
            "auto",
            "dontAsk",
            "bypassPermissions",
        ],
        dest="permission_mode",
        default=argparse.SUPPRESS,
        help="Claude Code 风格权限模式",
    )
    p.add_argument(
        "--effort",
        choices=["low", "medium", "high", "xhigh", "max"],
        help="推理投入级别 (low/medium/high/xhigh/max)",
    )
    p.add_argument(
        "--max-turns",
        type=int,
        default=0,
        dest="max_turns",
        help="限制代理交互轮数上限 (对应 Claude Code --max-turns; 0=不限)",
    )
    p.add_argument(
        "--allowed-tools",
        dest="allowed_tools",
        help="Claude Code 风格免确认工具/作用域: 如 'Bash(npm test),Read,Write'",
    )
    p.add_argument(
        "--max-cost",
        "--max-budget-usd",
        type=float,
        default=0.0,
        help="最大花费上限 (USD), 超过自动停止; 0=不限制 "
             "(--max-budget-usd 为 Claude Code 同名参数别名)",
    )
    p.add_argument(
        "--json-schema",
        dest="json_schema",
        default=None,
        metavar="SPEC",
        help="结构化输出: 要求最终回答符合给定 JSON Schema (内联 JSON 或 @file.json)",
    )
    p.add_argument(
        "--json-schema-strict",
        dest="json_schema_strict",
        action="store_true",
        help="--json-schema 严格模式: 回答必须仅含合法 JSON",
    )
    p.add_argument(
        "--json-schema-retries",
        dest="json_schema_retries",
        type=int,
        default=3,
        help="--json-schema 校验失败时的自动修复重试次数 (默认 3)",
    )
    p.add_argument(
        "--resume",
        "--continue",
        dest="resume",
        nargs="?",
        const="latest",
        default=None,
        metavar="会话ID|编号|latest",
        help="headless 续会话: 恢复指定历史会话上下文后再跑一轮 "
             "省略值=最近一个). 找不到会话时以非 0 退出码失败",
    )
    p.add_argument(
        "--append-system-prompt",
        dest="append_system_prompt",
        default=None,
        metavar="TEXT",
        help="在系统提示末尾追加一段文本 (CI 场景注入"
             " 额外约束/角色说明, 不改写原系统提示)",
    )
    p.add_argument(
        "--append-user-prompt",
        dest="append_user_prompt",
        default=None,
        metavar="TEXT",
        help="在用户任务末尾追加一段文本 (例如固定补上"
             "  '请用 JSON 输出')",
    )
    p.add_argument(
        "--session-id",
        dest="session_id",
        default=None,
        metavar="ID",
        help="指定本次 headless 会话 ID (CI 多步流水线里手工"
             " 命名会话, 便于后续 tuan session resume / replay 定位)",
    )
    p.set_defaults(func="cmd_run")

    p = sub.add_parser(
        "dispatch",
        help="Agent-of-Agents 调度层: 探测本机代理 / dry-run 路由 / 派活 / 启动调度服务器",
    )
    dsub = p.add_subparsers(dest="dispatch_cmd")
    dst = dsub.add_parser("status", help="探测本机 5 家本地代理 (默认子命令)")
    dst.add_argument("agent_id", nargs="?", help="只探测指定代理 id (省略=全部 5 家)")
    dst.add_argument("--format", choices=("text", "json"), default="text", help="输出格式: text|json (默认 text)")
    dst.set_defaults(func="cmd_dispatch")
    dls = dsub.add_parser("list", help="status 的别名")
    dls.add_argument("agent_id", nargs="?", help="只探测指定代理 id (省略=全部 5 家)")
    dls.add_argument("--format", choices=("text", "json"), default="text", help="输出格式: text|json (默认 text)")
    dls.set_defaults(func="cmd_dispatch")
    dr = dsub.add_parser("route", help="dry-run: 打分明细, 不执行")
    dr.add_argument("prompt", help="任务提示词 (仅用于路由判定)")
    dr.add_argument("--agent", help="显式指定代理 id (默认 auto)")
    dr.add_argument("--mode", choices=_DISPATCH_MODES, help="运行模式 (默认 chat)")
    dr.add_argument("--format", choices=("text", "json"), default="text", help="输出格式: text|json (默认 text)")
    dr.set_defaults(func="cmd_dispatch")
    dn = dsub.add_parser("run", help="实际派活: 路由 → 流式执行 → 汇总")
    dn.add_argument("prompt", help="任务提示词")
    dn.add_argument("--agent", help="显式指定代理 id (默认 auto)")
    dn.add_argument("--mode", choices=_DISPATCH_MODES, help="运行模式 (默认 chat)")
    dn.add_argument("--cwd", help="工作目录 (默认当前目录)")
    dn.add_argument("--timeout", type=int, default=600, help="超时秒数 (默认 600)")
    dn.add_argument("--format", choices=("text", "json"), default="text", help="输出格式: text|json (默认 text)")
    dn.set_defaults(func="cmd_dispatch")
    ds = dsub.add_parser("serve", help="启动 WebSocket 调度服务器 (手机/浏览器遥控)")
    ds.add_argument("--host", default="127.0.0.1", help="监听地址 (默认 127.0.0.1)")
    ds.add_argument("--port", type=int, default=8788, help="监听端口 (默认 8788)")
    ds.add_argument("--format", choices=("text", "json"), default="text", help="输出格式: text|json (默认 text)")
    ds.set_defaults(func="cmd_dispatch")
    # 父级也挂一份: `tuan dispatch --format json status` 亦可 (子命令位优先)。
    p.add_argument("--format", choices=("text", "json"), default="text", help="输出格式: text|json (默认 text)")
    p.set_defaults(func="cmd_dispatch")

    p = sub.add_parser("agent", help="后台自主任务 (终端不阻塞, 青小团自己在后台干活)")
    p.add_argument("task", help="任务描述")
    p.add_argument(
        "--yes", "-y", action="store_true",
        help="自动批准通常需确认的操作;硬红线仍阻止 (等同于 --mode yolo)",
    )
    p.add_argument(
        "--wait",
        action="store_true",
        help="提交后阻塞等待任务结束 (等价于 run --bg + 等待)",
    )
    p.add_argument("--model", help="临时覆盖模型名")
    p.add_argument(
        "--mode",
        choices=[
            "standard", "yolo", "plan",
            "chat", "sync", "auto", "yolo", "qwen_office",
        ],
        help="临时切换运行模式 (旧三档 standard/yolo/plan 或六模式 "
             "chat/sync/auto/yolo/qwen_office)",
    )
    p.set_defaults(func="cmd_agent")

    p = sub.add_parser("bg", help="后台任务管理 (list / logs / cancel / wait)")
    bgsub = p.add_subparsers(dest="bg_cmd", required=True)
    bgsub.add_parser("list", help="列出后台任务")
    lg = bgsub.add_parser("logs", help="查看某后台任务的进展")
    lg.add_argument("job_id", help="后台任务 ID")
    lg.add_argument("--tail", type=int, default=15, help="显示最近 N 条")
    c = bgsub.add_parser("cancel", help="取消正在运行的后台任务")
    c.add_argument("job_id")
    w = bgsub.add_parser("wait", help="阻塞等待某后台任务结束")
    w.add_argument("job_id")
    w.add_argument("--timeout", type=float, default=0, help="最长等待秒数 (0=不限)")
    sh = bgsub.add_parser("shell", help="管理用 `! 命令` 启动的后台 shell 任务")
    sh.add_argument(
        "action",
        choices=["list", "status", "logs", "wait", "cancel", "prune"],
        help="操作",
    )
    sh.add_argument("job_id", nargs="?", default="", help="后台 shell 任务 ID")
    sh.add_argument("--tail", type=int, default=20, help="logs/wait 取输出的行数")
    sh.add_argument("--offset", type=int, default=0, help="logs 增量跟随游标")
    sh.add_argument(
        "--timeout", type=float, default=0, help="wait 最长等待秒数 (0=不限)"
    )
    p.set_defaults(func="cmd_bg")

    p = sub.add_parser("setup", help="初始化向导 (Hermes 风格: 快速/完整/空白)")
    p.add_argument(
        "--quick", action="store_true", help="跳过模式选择, 直接进入快速设置"
    )
    p.add_argument(
        "--skip", action="store_true",
        help="跳过向导并写入完成标记 (脚本/CI 友好; 等价环境变量 TUAN_SKIP_SETUP=1)",
    )
    p.set_defaults(func="cmd_setup")
    pd = sub.add_parser(
        "doctor", help="环境健康检查 (配置/技能/项目指令/环境/缓存/网络/压缩存活)"
    )
    pd.add_argument(
        "--fix",
        action="store_true",
        help="自动修复可修复问题 (建目录/补 frontmatter 占位)",
    )
    pd.add_argument(
        "--json", dest="json", action="store_true", help="输出 JSON 供脚本消费"
    )
    pd.add_argument(
        "--network", action="store_true", help="额外探测 API endpoint 可达性"
    )
    pd.add_argument(
        "--compact",
        action="store_true",
        help="额外跑上下文压缩存活自检 (SOUL/项目指令/MEMORY.md/Git/技能/todo/goal 能否从磁盘重建)",
    )
    pdcw = pd.add_argument(
        "--workspace", default=None, help="指定工作区 (默认当前目录, --compact 时用)"
    )
    pd.set_defaults(func="cmd_doctor")

    p = sub.add_parser(
        "onboarding", help="首次运行引导 (欢迎/可选模型配置/快速上手)"
    )
    p.add_argument("--skip", action="store_true", help="跳过引导并写入完成标记")
    p.set_defaults(func="cmd_onboarding")

    p = sub.add_parser(
        "commands", help="以 JSON 输出所有可用斜杠命令及其元数据 (供 IDE/外部工具消费)"
    )
    p.set_defaults(func="cmd_commands")

    p = sub.add_parser(
        "personality", help="人设管理 (列出/查看/设置行为风格, 大上下文模型专属)"
    )
    p.set_defaults(func="cmd_personality", personality_cmd="list")
    psub = p.add_subparsers(dest="personality_cmd", required=False)
    psub.add_parser("list", help="列出所有可用人设").set_defaults(
        personality_cmd="list"
    )
    psub.add_parser("show", help="显示当前人设详情").set_defaults(
        personality_cmd="show"
    )
    pset = psub.add_parser("set", help="设置人设 (写入 USER.md)")
    # 帮助文本只读包外静态常量, 不为列名字导入整个 core 人设系统 (冷启动 ~54ms)
    from .._personality_names import PERSONALITY_NAMES as _pnames
    pset.add_argument("name", help=f"人设名: {'/'.join(_pnames)}")
    pset.set_defaults(personality_cmd="set")
    psub.add_parser("auto", help="恢复自动分配").set_defaults(
        personality_cmd="auto"
    )

    mode_p = sub.add_parser(
        "mode", help="五模式切换 (chat/sync/auto/yolo; 旧名 standard/yolo/plan 可用)"
    )
    mode_sub = mode_p.add_subparsers(dest="mode_cmd", required=True)
    mode_sub.add_parser("list", help="列出所有模式").set_defaults(func="cmd_mode")
    mode_sub.add_parser("current", help="显示当前模式").set_defaults(func="cmd_mode")
    mode_show = mode_sub.add_parser("show", help="显示模式详情与能力矩阵")
    mode_show.add_argument("mode_id", nargs="?", default=None, help="模式 ID (默认当前)")
    mode_show.set_defaults(func="cmd_mode")
    mode_switch = mode_sub.add_parser("switch", help="切换模式")
    mode_switch.add_argument("mode_id", help="目标模式 ID")
    mode_switch.add_argument("--force", action="store_true", help="跳过二次确认")
    mode_switch.set_defaults(func="cmd_mode")
    mode_p.set_defaults(func="cmd_mode")

    p = sub.add_parser(
        "models", help="配置/热切换模型供应商 (开箱支持57家, 含 Ollama/llama.cpp 本地)"
    )
    p.set_defaults(func="cmd_model")
    msub = p.add_subparsers(dest="model_cmd", required=False)
    msub.add_parser("current", help="显示当前生效的模型配置").set_defaults(
        model_cmd="current"
    )
    info = msub.add_parser("info", help="查看某供应商详细信息 (文档/模型/定价)")
    info.add_argument("provider_name", help="供应商名称 (如 deepseek / ollama)")
    info.set_defaults(model_cmd="info")
    ml = msub.add_parser("list", help="列出某供应商当前可选模型清单")
    ml.add_argument("provider_name", help="供应商名称 (如 openrouter / deepseek)")
    ml.set_defaults(model_cmd="list")
    mlocal = msub.add_parser(
        "local", help="列出本机已安装的本地模型 (Ollama + llama.cpp)"
    )
    mlocal.set_defaults(model_cmd="local")
    mt = msub.add_parser(
        "test", help="连通性测试: 向当前端点发一条最小请求验证 base_url/Key/模型名"
    )
    mt.add_argument("--provider", help="临时覆盖供应商 (不写盘)")
    mt.add_argument("--model", help="临时覆盖模型名 (不写盘)")
    mt.add_argument("--base-url", dest="base_url", help="临时覆盖 base_url (不写盘)")
    mt.add_argument(
        "--api-key-env", dest="api_key_env", help="临时覆盖密钥环境变量名 (不写盘)"
    )
    mt.set_defaults(model_cmd="test")
    ms = msub.add_parser("set", help="切换模型供应商并写入用户配置 (下次启动生效)")
    ms.add_argument(
        "provider",
        help="供应商名: deepseek / openai / openai-compatible / 自定义网关名",
    )
    ms.add_argument("model", help="模型名, 如 deepseek-chat / claude-3-5-sonnet")
    ms.add_argument(
        "base_url",
        nargs="?",
        default=None,
        help="可选: 网关 base_url (自定义/兼容网关必填)",
    )
    ms.add_argument(
        "api_key_env",
        nargs="?",
        default=None,
        help="可选: 密钥环境变量名 (默认沿用当前)",
    )
    ms.set_defaults(model_cmd="set")
    msub.add_parser(
        "list-providers", help="列出内置已知供应商与自定义网关提示"
    ).set_defaults(model_cmd="list-providers")
    up = msub.add_parser("update", help="本地更新模型/供应商目录 (内置清单合并写入本地 JSON, 离线)")
    up.add_argument("--check", action="store_true", help="只报告内置与本地差异, 不写盘")
    up.add_argument("--background", "--bg", dest="background", action="store_true",
                    help="后台线程执行, 立即返回")
    up.set_defaults(model_cmd="update")
    up.add_argument("--online", action="store_true", help=("联网同步后再对账"))
    up.add_argument("--force", action="store_true", help="忽略 7 天 TTL 强制重拉")
    rp = msub.add_parser("reconcile", help="模型清单对账: 新增/下架/退役三态报告 (离线可跑)")
    rp.add_argument("--live", action="store_true", help="先联网拉官方 /models 再对账")
    rp.add_argument("--json", action="store_true", help="JSON 输出")
    rp.add_argument("--write-report", default="", help="Markdown 报告写入路径")
    rp.set_defaults(model_cmd="reconcile")
    hs = msub.add_parser(
        "hermes-sync",
        help="Hermes 最新模型表对账: 精选覆盖率/退役名/重复 (快照离线可跑)",
    )
    hs.add_argument("--live", action="store_true",
                    help="先联网刷新 Hermes 快照再对账 (失败保留旧快照)")
    hs.add_argument("--json", action="store_true", help="JSON 输出")
    hs.set_defaults(model_cmd="hermes-sync")
    sw = msub.add_parser("switch", help="运行时热切换 (当前会话立即换脑子, 不写盘)")
    sw.add_argument(
        "provider",
        help="供应商名: deepseek / openai / openai-compatible / 自定义网关名",
    )
    sw.add_argument("model", help="模型名, 如 deepseek-chat / claude-3-5-sonnet")
    sw.add_argument(
        "base_url",
        nargs="?",
        default=None,
        help="可选: 网关 base_url (自定义/兼容网关必填)",
    )
    sw.add_argument(
        "api_key_env",
        nargs="?",
        default=None,
        help="可选: 密钥环境变量名 (默认沿用当前)",
    )
    sw.set_defaults(model_cmd="switch")

    p = sub.add_parser("config", help="配置管理")
    csub = p.add_subparsers(dest="config_cmd", required=True)
    csub.add_parser("dump", help="打印叠加后的最终配置")
    csub.add_parser("dump-default", help="打印内置默认配置")
    csub.add_parser("profiles", help="列出可用预设 profile")
    csub.add_parser("validate", help="校验当前配置 (类型/范围/枚举/密钥)")
    g = csub.add_parser("get", help="读取配置项")
    g.add_argument("key")
    s = csub.add_parser("set", help="写入用户层配置")
    s.add_argument("key")
    s.add_argument("value")
    p.set_defaults(func="cmd_config")

    p = sub.add_parser("plugin", help="插件管理")
    psub = p.add_subparsers(dest="plugin_cmd", required=True)
    psub.add_parser("list", help="列出全部插件与服务")
    pi = psub.add_parser("install", help="从目录安装插件")
    pi.add_argument("source", help="插件目录或 plugin.json 所在目录")
    pi.add_argument("--name", default=None, help="重命名安装")
    pi.add_argument("--config", default=None,
                    help='DSH 原生插件配置 JSON (如 \'{"rank":42}\'), 经 Config 校验并持久化')
    pu = psub.add_parser("uninstall", help="卸载插件")
    pu.add_argument("name")
    pe = psub.add_parser("enable", help="启用插件")
    pe.add_argument("name")
    pd = psub.add_parser("disable", help="禁用插件")
    pd.add_argument("name")
    pinfo = psub.add_parser("info", help="查看插件详情")
    pinfo.add_argument("name")
    prun = psub.add_parser("run", help="运行时执行插件 apply() 并展示注册结果 (DSH 原生)")
    prun.add_argument("name")
    prun.add_argument("--config", default=None,
                      help='插件配置 JSON (如 \'{"rank":42}\')')
    ppatch = psub.add_parser("patch", help="读取插件 cordis.patch.yml 并应用到目标 YAML 的 services 段 (DSH 原生)")
    ppatch.add_argument("name")
    ppatch.add_argument("target", help="目标配置文件路径 (如 cordis.yml)")
    ppatch.add_argument("--config", default=None,
                        help='覆盖插件配置 JSON (如 \'{"rank":42}\')')
    p.set_defaults(func="cmd_plugin")

    p = sub.add_parser("skill", help="技能管理")
    ssub = p.add_subparsers(dest="skill_cmd", required=True)
    ssub.add_parser("list", help="列出全部技能 (标注来源 project/user/builtin)")
    sh = ssub.add_parser("show", help="查看技能详情")
    sh.add_argument("name")
    imp = ssub.add_parser(
        "import", help="从 Claude Code/Codex 技能目录导入到用户级 skills/"
    )
    imp.add_argument("path", help="SKILL.md 文件或技能包目录路径")
    ssub.add_parser("audit", help="审计全部技能: 僵尸/元数据不全/frontmatter 合法性")
    con = ssub.add_parser("consolidate", help="检测相似技能并提议合并 (默认 dry-run)")
    con.add_argument("--apply", action="store_true", help="实际执行合并 (默认只演练)")
    con.add_argument(
        "--threshold", type=float, default=0.7, help="相似度阈值 (默认 0.7)"
    )
    lnt = ssub.add_parser("lint", help="检查单个技能的 frontmatter 与正文结构")
    lnt.add_argument("name")
    p.set_defaults(func="cmd_skill")

    p = sub.add_parser("memory", help="记忆管理")
    msub = p.add_subparsers(dest="memory_cmd", required=True)
    msub.add_parser("list", help="查看长期记忆")
    se = msub.add_parser("search", help="全文检索记忆")
    se.add_argument("query")
    p.set_defaults(func="cmd_memory")

    p = sub.add_parser("cron", help="定时任务")
    crsub = p.add_subparsers(dest="cron_cmd", required=True)
    a = crsub.add_parser("add", help="添加定时任务")
    a.add_argument("name")
    a.add_argument("prompt")
    a.add_argument("--interval", type=int, default=60, help="间隔分钟数")
    a.add_argument("--cron", help="标准 5 字段 cron 表达式 (如 '0 9 * * 1-5'); 传入后按 cron 排期, 忽略 --interval")
    a.add_argument("--output", help="每次执行把结果写入该文件 (供监控/CI 消费)")
    crsub.add_parser("list", help="列出任务")
    r = crsub.add_parser("remove", help="删除任务")
    r.add_argument("id")
    en = crsub.add_parser("enable", help="启用任务")
    en.add_argument("id")
    dis = crsub.add_parser("disable", help="暂停任务")
    dis.add_argument("id")
    ed = crsub.add_parser("edit", help="修改任务 (间隔/提示词/名称/输出文件)")
    ed.add_argument("id")
    ed.add_argument("--interval", type=int, help="新的间隔分钟数")
    ed.add_argument("--cron", help="新的 cron 表达式 (传入后从间隔模式切换为 cron 排期)")
    ed.add_argument("--prompt", help="新的任务提示词")
    ed.add_argument("--name", help="新的任务名称")
    ed.add_argument("--output", help="新的结果输出文件路径 (留空字符串则清除)")
    run = crsub.add_parser("run", help="立即执行指定任务 (一次)")
    run.add_argument("id")
    logs = crsub.add_parser("logs", help="查看任务执行历史")
    logs.add_argument("id")
    crsub.add_parser("tick", help="执行所有到期任务 (一次) — 也供系统计划任务/守护调用")
    st = crsub.add_parser(
        "start", help="启动常驻调度守护 (自动执行到期任务, 无需系统计划任务)"
    )
    st.add_argument(
        "--detach", action="store_true", help="后台分离运行 (写 PID 文件, 返回终端)"
    )
    st.add_argument("--check", type=int, default=60, help="守护检查间隔秒数 (默认 60)")
    crsub.add_parser("stop", help="停止常驻调度守护")
    crsub.add_parser("status", help="查看守护与任务状态")
    pn = crsub.add_parser(
        "panel", help="统一后台面板: 定时任务 + 后台 agent 作业 (只读)")
    pn.add_argument("--json", action="store_true", help="输出 JSON (供脚本/监控消费)")
    p.set_defaults(func="cmd_cron")

    p = sub.add_parser("mcp", help="MCP 协议: 接入外部 MCP Server 工具")
    psub = p.add_subparsers(dest="mcp_cmd", required=True)
    psub.add_parser("list", help="列出已配置的 MCP server 与桥接工具")

    pmt = psub.add_parser("tools", help="列出 MCP 工具 (可指定 server)")
    pmt.add_argument("server", nargs="?", default=None, help="只显示该 server 的工具")

    pmc = psub.add_parser("call", help="调用一个 MCP 工具")
    pmc.add_argument("server", help="MCP server 名")
    pmc.add_argument("tool", help="工具名")
    pmc.add_argument(
        "--json",
        dest="json",
        default=None,
        help='工具参数 (JSON 字符串, 如 \'{"text":"hi"}\')',
    )

    pma = psub.add_parser("add", help="添加一个 MCP server 到用户配置")
    pma.add_argument("name", help="server 名 (本地引用)")
    pma.add_argument("command", help="启动命令 (如 npx / python)")
    pma.add_argument("--args", nargs="*", default=[], help="命令参数")
    pma.add_argument("--env", nargs="*", default=[], help="环境变量 KEY=VALUE")
    pma.add_argument("--timeout", type=float, default=None, help="单次调用超时(秒)")

    pmrm = psub.add_parser("remove", help="从用户配置删除一个 MCP server")
    pmrm.add_argument("name", help="要删除的 server 名")

    pmst = psub.add_parser("test", help="连通性测试: 启动 server 并列举工具")
    pmst.add_argument("name", help="已配置的 MCP server 名")

    pmaud = psub.add_parser(
        "audit", help="查看 MCP 调用审计日志 (持久化到 ~/.tuan/mcp-audit.jsonl)"
    )
    pmaud.add_argument(
        "limit", nargs="?", type=int, default=20, help="显示条数 (默认 20)"
    )
    pmaud.add_argument("--clear", action="store_true", help="清空审计日志")

    pms = psub.add_parser(
        "security", help="显示各 MCP server 的安全策略 (权限/频率/审计/沙箱)"
    )
    pms.add_argument("server", nargs="?", default=None, help="只显示该 server 的策略")
    pct = psub.add_parser(
        "task", help="查询单个后台 MCP task (B6 mcp_tasks_background)"
    )
    pct.add_argument("task_id", help="task_id (mctp-xxxx)")
    pcts = psub.add_parser(
        "tasks", help="列出后台 MCP task (B6 mcp_tasks_background)"
    )
    pcts.add_argument("--limit", type=int, default=20, help="显示条数 (默认 20)")
    p.set_defaults(func="cmd_mcp")

    # ---- tuan ecosystem: 生态互操作 (Claude Code / Hermes Agent) ----
    p = sub.add_parser(
        "ecosystem",
        help="生态互操作: Claude Code / Hermes Agent 资产双向搬运 + MCP 暴露",
    )
    esub = p.add_subparsers(dest="ecosystem_cmd", required=True)
    esub.add_parser("scan", help="探测本机 Claude Code / Hermes 及其资产").set_defaults(
        ecosystem_cmd="scan"
    )
    esub.add_parser("status", help="连接状态 + 资产计数 + 开关").set_defaults(
        ecosystem_cmd="status"
    )
    ei = esub.add_parser("import", help="导入对方生态资产到青小团")
    ei.add_argument(
        "kind", choices=["skills", "memory", "agents", "context", "mcp", "all"],
        help="skills|memory|agents|context|mcp|all",
    )
    ei.add_argument(
        "--from", dest="ecosystem_from", choices=["claude", "hermes", "all"],
        default="all", help="来源生态 (默认 all)",
    )
    ei.add_argument("--force", action="store_true", help="覆盖同名资产 (默认跳过)")
    ee = esub.add_parser("export", help="导出青小团资产到对方生态")
    ee.add_argument("kind", choices=["skills", "agents", "memory"],
                    help="skills|agents|memory")
    ee.add_argument(
        "--to", dest="ecosystem_to", choices=["claude", "hermes", "all"],
        default="all", help="目标生态 (默认 all)",
    )
    el = esub.add_parser("link", help="把 tuan 注册为外部 Agent 的 MCP server")
    el.add_argument(
        "--apply", action="store_true",
        help="同时写入 Hermes config.yaml (默认只打印接入命令)",
    )
    esub.add_parser(
        "serve", help="以 MCP stdio server 运行, 供 Claude Code / Hermes 挂载"
    ).set_defaults(ecosystem_cmd="serve")
    em = esub.add_parser("marketplace", help="插件市场: 发现 / sha256 固定安装 / 更新")
    em.add_argument("--registry", default="", help="marketplace registry.json 的 HTTPS 地址")
    em.add_argument("--source", default="", help="owner/repo (策略通配与固定用)")
    em.add_argument("--name", default="", help="安装/更新的插件名")
    em.add_argument("--sha256", default="", help="显式 sha256 固定 (覆盖清单)")
    em.add_argument("--install", action="store_true", help="安装指定 --name")
    em.add_argument("--update", action="store_true", help="更新指定 --name")
    em.add_argument("--json", action="store_true", help="结构化输出")
    em.set_defaults(ecosystem_cmd="marketplace")
    pi = esub.add_parser("plugin-init", help="生成最小合规插件骨架")
    pi.add_argument("name", help="插件名")
    pi.add_argument("--dest", default="", help="目标根 (默认 ~/.tuan/plugins)")
    pi.add_argument("--description", default="", help="描述")
    pi.add_argument("--json", action="store_true")
    pi.set_defaults(ecosystem_cmd="plugin-init")
    pv = esub.add_parser("plugin-validate", help="校验插件清单 / 权限域 / 路径")
    pv.add_argument("path", nargs="?", default=".", help="插件目录")
    pv.add_argument("--json", action="store_true")
    pv.set_defaults(ecosystem_cmd="plugin-validate")
    pe = esub.add_parser("plugin-eval", help="静态评估插件 (不执行 hook)")
    pe.add_argument("path", nargs="?", default=".", help="插件目录")
    pe.add_argument("--json", action="store_true")
    pe.set_defaults(ecosystem_cmd="plugin-eval")
    ed = esub.add_parser("dropins", help="组织级下发: 状态 / 显式装载 (sha256 固定)")
    ed.add_argument("--apply", action="store_true", help="校验并装载到 ~/.tuan/dropins")
    ed.add_argument("--json", action="store_true", help="结构化输出")
    ed.set_defaults(ecosystem_cmd="dropins")
    p.set_defaults(func="cmd_ecosystem")

    p = sub.add_parser("hooks", help="用户级 Hooks: 在工具执行前/后挂载自己的脚本")
    hsub = p.add_subparsers(dest="hook_cmd", required=True)
    hsub.add_parser("list", help="列出已配置的 Hooks")
    hst = hsub.add_parser("test", help="触发一次 Hook 事件 (连通性测试)")
    hst.add_argument(
        "event", help="事件名: PreToolUse / PostToolUse / SessionStart / SessionEnd"
    )
    hst.add_argument(
        "--tool", default="echo_text", help="工具名 (PreToolUse / PostToolUse 使用)"
    )
    hst.add_argument(
        "--json",
        dest="tool_input",
        default="{}",
        help='工具参数 (JSON 字符串, 如 \'{"text":"hi"}\')',
    )
    hsub.add_parser("enable", help="全局启用 Hooks (写入 hooks.enabled=true)")
    hsub.add_parser("disable", help="全局禁用 Hooks (写入 hooks.enabled=false)")
    p.set_defaults(func="cmd_hooks")

    # ---- dev codedev 子命令组 (原顶级 `tuan codedev`, 已并入 dev) ----
    # dev 的 task 是自由文本位置参数, 无法在其 parser 上直接挂 argparse subparsers
    # (否则任意任务首词会被当成子命令而报 invalid choice)。这里注册一个隐藏顶层
    # 解析器承载 codedev 的子命令与参数; main() 会把 `dev codedev ...` 透明改写过来,
    # 对用户而言仍是 `tuan dev codedev demo|doctor|retrieve|verify`。
    pcd = sub.add_parser("__dev_codedev", help=argparse.SUPPRESS)
    cdsub = pcd.add_subparsers(dest="codedev_cmd", required=True)
    cdsub.add_parser("demo", help="造一个临时项目, 端到端演示检索/验证/分解/编排")
    cdsub.add_parser("doctor", help="检查子系统健康度 (索引/检测器/编排可用性)")
    cp = cdsub.add_parser("retrieve", help="对给定任务在项目里检索相关代码上下文")
    cp.add_argument("task", help="自然语言任务 (支持中文)")
    cp.add_argument("--root", default=".", help="待检索的项目根目录")
    cp.add_argument("--top-k", type=int, default=8, help="返回的相关符号数")
    cv = cdsub.add_parser("verify", help="在给定目录运行验证闸门 (build/test/lint)")
    cv.add_argument("--cwd", default=".", help="运行目录")
    pcd.set_defaults(func="cmd_codedev")

    p = sub.add_parser(
        "undo", help="事务化精确回滚 (账本持久化于 .tuan/ledger, 可跨进程)"
    )
    p.add_argument(
        "target", nargs="?", default="", help="可选: N(步数) / <file> / all / --safe"
    )
    p.add_argument(
        "--impact",
        action="store_true",
        help="只展示操作账本与影响半径 (原 `tuan impact`), 不执行回滚",
    )
    p.set_defaults(func="cmd_undo")

    # ---- team (团组, v0.4.2: 100人/key所有者验证/TTL≤90天/纯本地) ----
    p = sub.add_parser(
        "team",
        help="团组管理: 本地团队 + 供应商/模型授权互通 (100人/key所有者验证/TTL≤90天)",
    )
    p.set_defaults(func="cmd_team", team_cmd="show")
    tsub = p.add_subparsers(dest="team_cmd", required=False)
    for _t in ("create", "show", "add-member", "register", "issue",
               "verify", "revoke-grant", "revoke-member", "audit",
               "invite", "import-invite", "rotate", "challenge", "dispatch"):
        tp = tsub.add_parser(_t)
        tp.add_argument("--workspace", default=None, help="工作区目录")
        tp.add_argument("--json", action="store_true", help="输出 JSON")
        tp.set_defaults(team_cmd=_t)
    _ = tsub.choices  # 直接访问子命令 parser
    _["create"].add_argument("name")
    _["create"].add_argument("owner")
    _["add-member"].add_argument("member_id")
    _["add-member"].add_argument("--display-name", default="")
    _["add-member"].add_argument("--role", default="member", choices=["admin", "member"])
    _["add-member"].add_argument("--actor", required=True)
    _["register"].add_argument("provider_id")
    _["register"].add_argument("fingerprint")
    _["register"].add_argument("--owner", default="")
    _["issue"].add_argument("provider_id")
    _["issue"].add_argument("member")
    _["issue"].add_argument("--days", type=int, required=True)
    _["issue"].add_argument("--models", default="")
    _["issue"].add_argument("--owner", default="")
    _["verify"].add_argument("grant_id")
    _["verify"].add_argument("provider_id")
    _["verify"].add_argument("--model", default=None)
    _["revoke-grant"].add_argument("grant_id")
    _["revoke-grant"].add_argument("--actor", required=True)
    _["revoke-member"].add_argument("member_id")
    _["revoke-member"].add_argument("--actor", required=True)
    _["audit"].add_argument("--limit", type=int, default=100)
    _["invite"].add_argument("--days", type=int, default=7)
    _["import-invite"].add_argument("token")
    _["rotate"].add_argument("--actor", required=True)
    _["rotate"].add_argument("--grace-days", type=int, default=7)
    _["challenge"].add_argument("--ttl", type=int, default=120)
    _["dispatch"].add_argument("--actor", required=True)
    _["dispatch"].add_argument("--plan", required=True,
                                help="worker 计划 JSON 文件路径")

    # ---- teamlead (专家团, v0.4.2: 调度本机外部 CLI agent 组成开发团) ----
    p = sub.add_parser(
        "teamlead",
        help="专家团编排: 调度本机外部 CLI agent (claude/codex/kimi…) 组成开发团",
    )
    p.set_defaults(func="cmd_teamlead", teamlead_cmd="status")
    tlsub = p.add_subparsers(dest="teamlead_cmd", required=False)
    for _t in ("status", "plan", "run"):
        tlp = tlsub.add_parser(_t)
        tlp.add_argument("--json", action="store_true", help="输出 JSON")
        tlp.set_defaults(teamlead_cmd=_t)
    tlsub.choices["run"].add_argument("goal", help="开发目标 (一句话)")
    tlsub.choices["run"].add_argument("--roles", default=None,
                                       help="只跑指定角色, 逗号分隔 (如 architect,reviewer)")
    tlsub.choices["run"].add_argument("--context", default="",
                                       help="附加上下文 (可选)")
    tlsub.choices["run"].add_argument("--workspace", default=None,
                                       help="工作目录 (默认当前)")
    tlsub.choices["run"].add_argument("--timeout", type=int, default=600,
                                       help="单角色超时秒数 (默认 600)")

    p = sub.add_parser("improve", help="自我改进闭环: 从执行历史提炼规则与技能草稿")
    impsub = p.add_subparsers(dest="improve_cmd", required=True)
    impsub.add_parser(
        "summarize", help="复盘执行历史, 预览将生成的经验与规则 (dry-run)"
    ).set_defaults(func="cmd_improve")
    impsub.add_parser(
        "apply", help="把经验固化为 rules .jsonl + 技能草稿并落盘"
    ).set_defaults(func="cmd_improve")

    # ---- evolve (阶段 A: 反思性自我进化闭环命令面) ----
    # 与 improve (蒸馏技能) 不同, evolve 对**系统自身行为**做
    # "执行→自评→改进→回归验证" 的真闭环, 账本 append-only 可审计。
    p = sub.add_parser(
        "evolve", help="反思性自我进化闭环: 执行→自评→改进→回归验证→落账"
    )
    evsub = p.add_subparsers(dest="evolve_cmd", required=True)
    ev_run = evsub.add_parser("run", help="运行一轮进化迭代 (候选+回归验证+落账)")
    ev_run.add_argument("--tasks", required=True, help="任务集, 分号分隔 (如 'T1;T2')")
    ev_run.add_argument("--ledger", default=None, help="账本路径 (默认 ~/.tuan/evolution.jsonl)")
    ev_run.add_argument("--json", action="store_true", help="输出 JSON")
    ev_run.set_defaults(func="cmd_evolve")
    ev_rep = evsub.add_parser("report", help="渲染进化账本摘要")
    ev_rep.add_argument("--ledger", default=None, help="账本路径 (默认 ~/.tuan/evolution.jsonl)")
    ev_rep.add_argument("--json", action="store_true", help="输出 JSON")
    ev_rep.set_defaults(func="cmd_evolve")

    p = sub.add_parser("session", help="会话管理 (列出/恢复/删除/导出/清理/统计)")
    sesub = p.add_subparsers(dest="session_cmd", required=True)
    sl = sesub.add_parser("list", help="列出最近的会话")
    sl.add_argument("--all", action="store_true", help="列出全部会话")
    sl.add_argument("--limit", type=int, default=10, help="显示数量 (默认 10)")
    r = sesub.add_parser("resume", help="恢复会话 (默认最近一个)")
    r.add_argument("target", nargs="?", help="会话序号或文件名 (省略则恢复最近)")
    d = sesub.add_parser("delete", help="删除会话 (按编号/会话ID/all)")
    d.add_argument("target", nargs="?", help="会话序号或会话ID (all 清空全部)")
    d.add_argument("--yes", "-y", action="store_true", help="跳过确认")
    ex = sesub.add_parser("export", help="导出会话到文件或 stdout")
    ex.add_argument("target", nargs="?", help="会话序号或会话ID")
    ex.add_argument("-o", "--output", help="导出路径 (省略则输出到 stdout)")
    cl = sesub.add_parser("clean", help="清理过期会话 (默认 >30 天)")
    cl.add_argument(
        "--older-than", type=int, default=30, help="清理超过 N 天的会话 (默认 30)"
    )
    cl.add_argument("--yes", "-y", action="store_true", help="跳过确认")
    sesub.add_parser("stats", help="显示会话统计信息")
    # --- 跨会话 / 分叉 (迭代 3) ---
    fr = sesub.add_parser("fork", help="分叉一个会话为新分支, 复用其历史")
    fr.add_argument("target", nargs="?", help="源会话序号或会话ID (省略取最近)")
    fr.add_argument(
        "--at",
        type=int,
        default=None,
        dest="at_message",
        help="分叉到第 N 条 user/assistant 消息 (默认整份)",
    )
    fr.add_argument("--note", default="", help="为分支添加备注")
    tr = sesub.add_parser("tree", help="显示会话的分叉树 (谱系)")
    tr.add_argument("root", nargs="?", help="根会话序号或会话ID (省略取最近根)")
    rf = sesub.add_parser("ref", help="把 @session / @# 引用展开为内容")
    rf.add_argument("text", nargs="+", help="含引用的文本 (如 '参考 @session:<id>')")
    # --- 回放 / 轨迹 (原顶级 tuan replay / tuan trajectory, 已并入 session) ---
    rp = sesub.add_parser("replay", help="回放历史会话 (事件溯源重建时间线)")
    rp.add_argument(
        "session", nargs="?", default=None, help="会话 ID 或前缀 (默认列出最近会话)"
    )
    rp.add_argument("--json", action="store_true", help="以 JSON 输出 Trajectory")
    rp.add_argument(
        "--export", metavar="PATH", default=None, help="把回放导出为 Markdown 文件"
    )
    rp.add_argument("--list", action="store_true", help="列出最近会话")
    tj = sesub.add_parser("trajectory", help="Trajectory 轨迹: 结构化导出/查看会话")
    tjsub = tj.add_subparsers(dest="traj_cmd")
    tjs = tjsub.add_parser("show", help="查看会话的 Trajectory 摘要")
    tjs.add_argument("session", help="会话 ID 或前缀")
    tje = tjsub.add_parser("export", help="导出 Trajectory 为 JSON / Markdown")
    tje.add_argument("session", help="会话 ID 或前缀")
    tje.add_argument(
        "--format", choices=["json", "md"], default="md", help="导出格式 (默认 md)"
    )
    tje.add_argument(
        "--out", metavar="PATH", default=None, help="输出文件路径 (默认 stdout)"
    )
    p.set_defaults(func="cmd_session")

    # NOTE: `sessions` (复数) 已于 v0.4.0 合并入 `session`:
    #   sessions list → session list
    #   sessions rm   → session delete
    # 顶层不再注册 `sessions`，cmd_sessions 函数保留供 session_workspace 内部使用。

    p = sub.add_parser("usercmd", help="用户自定义斜杠命令 (列出)")
    ussub = p.add_subparsers(dest="usercmd_cmd")
    ussub.add_parser("list", help="列出全部自定义命令")
    p.set_defaults(func="cmd_usercmd")

    p = sub.add_parser("agents", help="Agent View: 多会话管理面板")
    asub = p.add_subparsers(dest="agents_cmd")
    av = asub.add_parser("view", help="打开 Agent View 面板 (默认)")
    av.add_argument(
        "--watch", action="store_true", help="实时刷新模式 (每 2 秒, 类 top)"
    )
    asub.add_parser("list", help="列出所有会话")
    ak = asub.add_parser("kill", help="终止后台会话")
    ak.add_argument("session_id", help="会话 ID (可前缀)")
    at = asub.add_parser("attach", help="附着到某会话 (转 tuan session resume)")
    at.add_argument("session_id", help="会话 ID (可前缀)")
    p.set_defaults(func="cmd_agents")

    # ---- rewind (会话时间线回溯) ----
    p = sub.add_parser("rewind", help="会话 Rewind: 回退到之前的快照")
    p.add_argument("session_id", nargs="?", default="", help="会话 ID (可前缀)")
    p.add_argument(
        "--to", dest="to", type=int, default=None, help="回退到第 N 个快照 (默认最新)"
    )
    p.add_argument("--list", action="store_true", help="列出当前工作区快照")
    p.add_argument("--pill-status", action="store_true",
                   help="后悔药: 显示命令级文件前像流水与诚实边界")
    p.add_argument("--pill-undo", type=int, default=None, metavar="N",
                   help="后悔药: 原子还原最近 N 条命令的文件面副作用 (默认 1)")
    p.add_argument("--pill-why", default="", metavar="PATH",
                   help="后悔药: 查某文件为何变成现在这样 (谁动的)")
    p.add_argument("--pill-turn", default="", metavar="ID",
                   help="后悔药: 只撤指定 turn_id 的记录")
    p.add_argument("--pill-force", action="store_true",
                   help="后悔药: 漂移检测不通过时仍覆盖 (默认 fail-closed 拒绝)")
    p.set_defaults(func="cmd_rewind")

    # ---- project (Project 层: 项目级记忆/配置/工作区隔离) ----
    p = sub.add_parser("project", help="Project 层: 项目级记忆/配置/工作区隔离")
    prsub = p.add_subparsers(dest="project_cmd")
    pi = prsub.add_parser("init", help="在当前目录初始化 .tuan 项目结构 (幂等)")
    pi.add_argument("--force", action="store_true", help="重建骨架")
    prsub.add_parser("info", help="显示当前项目信息")
    prsub.add_parser("list", help="列出已知项目")
    p.set_defaults(func="cmd_project")

    # ---- chat handoff (Chat 层: 会话交接) ----
    p = sub.add_parser("chat", help="Chat 层: 会话交接 handoff")
    chsub = p.add_subparsers(dest="chat_cmd")
    ch = chsub.add_parser("handoff", help="交接指定会话: 生成摘要 -> 开新会话")
    ch.add_argument("session_id", help="旧会话 ID (可前缀)")
    p.set_defaults(func="cmd_chat_handoff")

    # ---- worktree (Worktree 层: git worktree 并行实验) ----
    p = sub.add_parser("worktree", help="Worktree 层: git worktree 并行实验")
    wsub = p.add_subparsers(dest="worktree_cmd")
    wc = wsub.add_parser("create", help="创建 worktree (.tuan/worktrees/<name>)")
    wc.add_argument("name", help="worktree 名 (= 新分支名)")
    wsub.add_parser("list", help="列出所有 worktree")
    wr = wsub.add_parser("remove", help="删除 worktree")
    wr.add_argument("name", help="worktree 名")
    ws = wsub.add_parser("switch", help="显示 worktree 路径")
    ws.add_argument("name", help="worktree 名")
    p.set_defaults(func="cmd_worktree")

    p = sub.add_parser("safe", help="安全总入口: 白名单 / 本地黑名单减负 / 状态 / 更新")
    ssub = p.add_subparsers(dest="safe_cmd", required=False)
    ssub.add_parser("status", help="安全系统状态 + 审计概览").set_defaults(
        safe_cmd="status"
    )
    ssub.add_parser("list", help="列出白名单").set_defaults(safe_cmd="list")
    sa = ssub.add_parser("allow", help="把命令加入白名单 (用户在本地自主添加)")
    sa.add_argument("command", help="要加入白名单的命令")
    sa.add_argument("--description", help="描述 (可选)")
    sa.set_defaults(safe_cmd="allow")
    sd = ssub.add_parser("deny", help="从白名单移除命令")
    sd.add_argument("command", help="要移除的命令")
    sd.set_defaults(safe_cmd="deny")
    ssub.add_parser("blacklist", help="列出内置黑名单模式 (标注已减负)").set_defaults(
        safe_cmd="blacklist"
    )
    sr = ssub.add_parser("reduce", help="抑制匹配关键字的黑名单模式 (本地减负)")
    sr.add_argument(
        "keyword", help="黑名单模式 label 关键字 (如 dd / format / shutdown)"
    )
    sr.set_defaults(safe_cmd="reduce")
    sre = ssub.add_parser("restore", help="恢复被抑制的黑名单模式")
    sre.add_argument("keyword", help="之前 reduce 的关键字")
    sre.set_defaults(safe_cmd="restore")
    ssub.add_parser("update", help="更新安全策略 (月度检查)").set_defaults(
        safe_cmd="update"
    )
    ss = ssub.add_parser("suggest", help="对一条命令给出安全替代建议 (命令感知)")
    ss.add_argument("command", help="要评估的命令")
    ss.set_defaults(safe_cmd="suggest")
    sb = ssub.add_parser(
        "bench", help="一键复现安全基准 (对抗样本 / PowerShell / 绕过矩阵)"
    )
    sb.add_argument(
        "--quick", action="store_true", help="快速模式 (2000 条对抗样本, ~30s)"
    )
    sb.add_argument(
        "--check",
        action="store_true",
        help="跑完后与存档对比: 安全指标变差即退出码 1 (回归门禁)",
    )
    sb.add_argument(
        "--full",
        action="store_true",
        help="全量跑完后输出数字漂移报告 (本跑 vs 存档, 每个指标旧值→新值→Δ)",
    )
    sb.add_argument(
        "--out",
        metavar="PATH",
        default=None,
        help="汇总 JSON 输出路径 (默认 bench/security-bench.json)",
    )
    sb.add_argument(
        "--json",
        action="store_true",
        help="机器可读模式 (CI): 人类可读日志改走 stderr, stdout 只输出汇总 JSON;"
        " 全量模式同时把结果追加到 bench/results/ 时间序列存档",
    )
    sb.set_defaults(safe_cmd="bench")
    srp = ssub.add_parser(
        "report", help="生成安全状态 HTML 报告 (宣传 / 审计 / 交接用)"
    )
    srp.add_argument(
        "--out",
        metavar="PATH",
        default=None,
        help="HTML 输出路径 (默认 security-report.html)",
    )
    srp.add_argument(
        "--release",
        action="store_true",
        help="RELEASE 版: 数字与对应 git 提交三方绑定 (防数字过期)",
    )
    srp.set_defaults(safe_cmd="report")
    p.set_defaults(func="cmd_safe")

    p = sub.add_parser(
        "gh",
        help="GitHub 原生绑定: 调用本机 gh CLI (原生体验), 带不可绕过的安全沙箱",
    )
    p.add_argument(
        "--rest", action="store_true", help="只读命令走内置 REST 回退 (无需本机 gh CLI)"
    )
    p.add_argument(
        "gh_args",
        nargs=argparse.REMAINDER,
        help="随 gh 的命令与参数, 原样透传本机 gh (可含 repo view/rclone/search/api 等)",
    )
    p.set_defaults(func="cmd_gh")

    # ---- tutorial (任务驱动内置教程, onboarding 核心能力) ----
    p = sub.add_parser(
        "tutorial", help="任务驱动内置教程 (安全/撤销/协作/成本 等, 用真实命令引导)"
    )
    tsub = p.add_subparsers(dest="tutorial_cmd", required=False)
    tsub.add_parser("list", help="列出可用教程")
    tr = tsub.add_parser("run", help="逐步运行某个教程 (默认只展示, 不自动执行)")
    tr.add_argument("name", help="教程名称 (如 safety / undo / swarm / cost)")
    tr.add_argument(
        "--exec",
        dest="exec_demo",
        action="store_true",
        help="同时执行标注为安全的演示命令",
    )
    tr.add_argument("--step", type=int, default=1, help="从第 N 步开始 (默认 1)")
    tr.add_argument(
        "--no-pause",
        dest="no_pause",
        action="store_true",
        help="步骤间不暂停, 一口气跑完",
    )
    p.set_defaults(func="cmd_tutorial")

    # ---- harden (安全加固工具集) ----
    p = sub.add_parser(
        "harden", help="安全加固工具: 审计导出/SBOM/加密后端/网络策略/可复现锁"
    )
    hsub = p.add_subparsers(dest="harden_cmd", required=True)
    ae = hsub.add_parser(
        "audit-export", help="把安全事件导出为 CEF/JSONL/Syslog, 可选推送"
    )
    ae.add_argument(
        "--format",
        default="jsonl",
        help="导出格式, 可逗号分隔: cef,jsonl,syslog (默认 jsonl)",
    )
    ae.add_argument(
        "--from",
        dest="from_",
        default=None,
        help="bus JSONL 源 (默认 ~/.tuan/security-audit.jsonl)",
    )
    ae.add_argument("--out", default=None, help="输出目录 (缺省打印到 stdout)")
    ae.add_argument("--push", default=None, help="可选: 把每条事件 POST 到该 URL")
    hsub.add_parser("sbom", help="生成 SPDX 2.3 软件物料清单").add_argument(
        "--out", default=None, help="输出路径 (默认 sbom.spdx.json)"
    )
    hsub.add_parser("crypto-provider", help="列出可用的可插拔密码学后端")
    nc = hsub.add_parser("network-check", help="评估一条命令的网络出口策略")
    nc.add_argument("--command", required=True, help="待评估的命令")
    nc.add_argument(
        "--egress-cidr",
        action="append",
        dest="egress_cidr",
        default=[],
        help="出口 CIDR 白名单 (可多次, 如 10.0.0.0/8)",
    )
    nc.add_argument(
        "--one-way", action="store_true", help="单向模式 (禁止入站监听类命令)"
    )
    rl = hsub.add_parser("repro-lock", help="生成/校验可复现构建锁")
    rl.add_argument("--out", default=None, help="锁文件路径 (默认 requirements.lock)")
    rl.add_argument(
        "--verify", action="store_true", help="改为校验当前环境是否与锁一致"
    )
    hsub.add_parser("status", help="展示当前加固态势: 加密后端/审计落盘/SBOM/网络策略")
    p.set_defaults(func="cmd_harden")

    # ---- tui (TUI 对齐态势) ----
    p = sub.add_parser("tui", help="TUI 与上游的对齐态势")
    tsub = p.add_subparsers(dest="tui_cmd", required=True)
    tp = tsub.add_parser("parity", help="展示与 OpenAI Codex TUI 的对齐矩阵")
    tp.add_argument("--report-json", dest="report_json", action="store_true",
                    help="输出结构化 JSON 报告 (规避 --json-schema 前缀歧义)")
    tp.add_argument("--gaps", action="store_true", help="列出待对齐模块队列")
    p.set_defaults(func="cmd_tui_parity")

    # ---- claude parity (与 Claude Code 全模块对照态势, B 线) ----
    # 与 tui parity 同构: tui parity 对 Codex TUI, claude parity 对 Claude Code。
    p = sub.add_parser("claude", help="与 Claude Code 的对齐态势")
    csub = p.add_subparsers(dest="claude_cmd", required=True)
    cp = csub.add_parser(
        "parity", help="展示与 Claude Code 的全模块对照矩阵"
    )
    cp.add_argument("--report-json", dest="report_json", action="store_true",
                    help="输出结构化 JSON 报告")
    cp.add_argument("--gaps", action="store_true", help="列出待补齐模块队列")
    cp.add_argument("--probes", action="store_true", help="展开六维运行时探针明细")
    p.set_defaults(func="cmd_claude_parity")

    # ---- skills / craft (registry 远程技能与组件) ----
    sk = sub.add_parser(
        "skills",
        help="从 Tuan-Skills / Tuan-Craft 远程 registry 管理技能与组件",
    )
    sksub = sk.add_subparsers(dest="skills_action")
    sksub.add_parser("list", help="列出远程 registry 可用的 skill")
    sksub.add_parser("installed", help="列出本地已安装的 skill (builtin/用户级/项目级)")
    sin = sksub.add_parser("install", help="安装一个 skill 到 ~/.tuan/skills/<name>/")
    sin.add_argument("name", help="skill 名称 (Tuan-Skills registry 里的 name)")
    sup = sksub.add_parser("update", help="更新已安装 skill (重新拉远程)")
    sup.add_argument("name", help="skill 名称")
    srm = sksub.add_parser("remove", help="删除已安装 skill (只删用户级副本)")
    srm.add_argument("name", help="skill 名称")
    spull = sksub.add_parser("pull", help="一次性 pull registry 全部 skill 到本地")
    spull.add_argument("--force", "-f", action="store_true", help="覆盖已存在的 skill")
    sksub.add_parser("cache", help="清除 registry 本地缓存 (1h TTL)")
    sksub.add_parser("seed", help="把 builtin/ 内置 skill 播种到 ~/.tuan/skills/ (去预制化第一步)")
    # Tuan-Craft 组件工坊 (挂在 skills 下方便发现, 也提供独立 craft 子命令)
    sksub.add_parser("craft-list", help="列出 Tuan-Craft 组件工坊")
    sci = sksub.add_parser("craft-install", help="安装 craft 组件到 ~/.tuan/craft/<name>/")
    sci.add_argument("name", help="组件名")
    sk.set_defaults(func="cmd_skills")

    # 同时注册独立 craft 命令 (两种入口等价)
    cr = sub.add_parser("craft", help="Tuan-Craft 组件工坊 (auto模式组件)")
    crsub = cr.add_subparsers(dest="skills_action")  # 复用 skills_action 分流
    crsub.add_parser("list", help="列出远程可用的 craft 组件")
    crsub.add_parser("installed", help="列出本地已安装的 craft 组件")
    ci = crsub.add_parser("install", help="安装 craft 组件到 ~/.tuan/craft/<name>/")
    ci.add_argument("name", help="组件名")
    cr.set_defaults(func="cmd_skills", craft_mode=True)


    # ---- migrate (旧版 ~/.kimi 配置/会话 → 新版 ~/.tuan 迁移) ----
    p = sub.add_parser(
        "migrate", help="旧版 ~/.kimi 配置/会话 → 新版 一键迁移 (检测/执行/状态)"
    )
    mgsub = p.add_subparsers(dest="migrate_cmd", required=True)
    st = mgsub.add_parser("status", help="查看是否已迁移 (只读)")
    st.add_argument("--source", default=None, help="旧版源目录 (默认 ~/.kimi)")
    de = mgsub.add_parser("detect", help="只读扫描旧版状态并汇报 (不写任何东西)")
    de.add_argument("--source", default=None, help="旧版源目录 (默认 ~/.kimi)")
    de.add_argument(
        "--target",
        dest="target",
        default=None,
        help="目标主目录 (仅状态展示, 默认 ~/.tuan)",
    )
    ru = mgsub.add_parser("run", help="执行迁移 (幂等/可逆/绝不覆盖用户改过的目标文件)")
    ru.add_argument("--source", default=None, help="旧版源目录 (默认 ~/.kimi)")
    ru.add_argument("--target", default=None, help="目标主目录 (默认 ~/.tuan)")
    p.set_defaults(func="cmd_migrate")

    # ---- network (联网/搜索配置基础设施, tuan net con = tuan network configuration) ----
    _add_network_parser(
        sub,
        "network",
        "联网/搜索配置管理 (查看/设定搜索上限、默认条数、截断、top_k、超时)",
    )
    _add_network_parser(
        sub, "net", "network 的简化别名 (tuan net con = tuan network configuration)"
    )

    # ---- help (只读打印帮助, 不进交互/不写配置) ----
    # 与 `tuan --help` 等效, 但符合 tuan help / tuan help <子命令> 的肌肉记忆。
    p = sub.add_parser("help", help="显示帮助 (tuan help [子命令])")
    p.add_argument("topic", nargs="?", help="子命令名 (省略则显示总览)")
    p.set_defaults(func="cmd_help")

    # ---- upgrade (自动更新 tuan 自身) ----
    p = sub.add_parser("upgrade", help="检查并升级 tuan 到最新版 (pip)")
    p.add_argument("--check", action="store_true", help="仅检查是否有新版本, 不安装")
    p.add_argument("--yes", "-y", action="store_true", help="跳过确认直接更新")
    p.add_argument("--version", help="安装指定版本 (如 0.3.1)")
    p.set_defaults(func="cmd_upgrade")

    # ---- permissions (权限规则查看 / 命中测试) ----
    p = sub.add_parser(
        "permissions", help="权限规则查看与命中测试"
    )
    psub = p.add_subparsers(dest="permissions_cmd")
    psub.add_parser("list", help="列出 permissions.rules 全部规则")
    t = psub.add_parser("test", help="测试某次工具调用会命中哪条规则 (只读, 不执行)")
    t.add_argument("tool", help="工具名, 如 run_shell")
    t.add_argument(
        "args_json",
        nargs="?",
        default="{}",
        help='工具参数 JSON, 如 \'{"command":"rm -rf /"}\'',
    )
    p.set_defaults(func="cmd_permissions")

    # ---- Claude Code 对齐 CLI 命令面 (docs/GAP-ANALYSIS-vs-ClaudeCode.md A2) ----
    p = sub.add_parser(
        "review",
        help="自动代码评审 (静态分析 + 逻辑审查 + 安全扫描, 输出评分报告)",
    )
    p.add_argument("path", nargs="?", default="", help="评审路径 (目录或文件, 默认工作区)")
    p.add_argument("--files", default="", help="逗号分隔的文件列表")
    p.add_argument(
        "--categories",
        default=None,
        help="评审类别 (security/logic/style/complexity, 逗号分隔; 默认全部)",
    )
    p.add_argument("--json", action="store_true", help="以 JSON 输出结构化结果")
    p.add_argument("--workspace", default=None, help="工作区目录 (默认当前目录)")
    p.add_argument("--ultrareview", action="store_true",
                   help="带工作区信任门控的深度审查 (B7)")
    p.add_argument("--trust-workspace", action="store_true",
                   help="显式同意信任该工作区 (仅 --ultrareview 生效)")
    p.set_defaults(func="cmd_review")

    p = sub.add_parser(
        "security-review",
        help="安全扫描评审 (仅 security 类别: 密钥/注入/XSS/pickle 等)",
    )
    p.add_argument("path", nargs="?", default="", help="扫描路径 (默认工作区)")
    p.add_argument("--files", default="", help="逗号分隔的文件列表")
    p.add_argument("--json", action="store_true", help="以 JSON 输出结构化结果")
    p.add_argument("--workspace", default=None, help="工作区目录 (默认当前目录)")
    p.set_defaults(func="cmd_security_review", security=True)

    p = sub.add_parser(
        "simplify",
        help="简化冗余技能 (检测相似技能对, 提议合并; --apply 实际执行)",
    )
    p.add_argument("--dry-run", action="store_true", help="只报告不合并 (默认)")
    p.add_argument("--apply", action="store_true", help="实际执行合并")
    p.add_argument("--threshold", type=float, default=0.7, help="相似度阈值 (默认 0.7)")
    p.add_argument("--workspace", default=None, help="工作区目录 (默认当前目录)")
    p.set_defaults(func="cmd_simplify")

    p = sub.add_parser(
        "debug",
        help="环境/配置/运行时诊断摘要 (python/cwd/home/config/环境变量)",
    )
    p.set_defaults(func="cmd_debug")

    # ---- auto-mode: Auto 模式分类器展示与测试 (对标 Claude Code auto-mode) ----
    p = sub.add_parser(
        "auto-mode",
        help="Auto 模式分类器: 展示工具风险基线; test 评估单次调用的自动批准决策",
    )
    p.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "test"],
        help="list=展示风险基线 (默认); test=评估单次调用",
    )
    p.add_argument(
        "tool",
        nargs="?",
        default="",
        help="test 时: 要评估的工具名 (如 Bash / Edit)",
    )
    p.add_argument(
        "args",
        nargs="?",
        default="{}",
        help="test 时: 调用参数 JSON 对象 (如 '{\"command\":\"git status\"}')",
    )
    p.set_defaults(func="cmd_auto_mode")

    p = sub.add_parser(
        "batch",
        help="批量执行一组只读 slash 命令 (--file <命令文件> 或直接给命令)",
    )
    p.add_argument("commands", nargs="*", help="要批量执行的 slash 命令")
    p.add_argument("--file", dest="file", default=None, help="命令文件 (每行一条)")
    p.add_argument("--workspace", default=None, help="工作区目录 (默认当前目录)")
    p.set_defaults(func="cmd_batch")

    # ---- Internet: 供应商以外地址的进程级出网总闸 (出厂 OFF) ----
    pi = sub.add_parser(
        "Internet",
        help="供应商以外地址的出网总闸 (出厂 OFF; on/off/status)",
    )
    pi.add_argument("internet_cmd", nargs="?", default="on",
                    choices=["on", "off", "status"],
                    help="on=开启(默认) / off=关闭 / status=查看姿态")
    pi.add_argument("--session", action="store_true",
                    help="只影响当前进程, 不落盘 (新进程仍为 OFF)")
    pi.add_argument("--for", dest="for_seconds", type=float, default=0.0,
                    metavar="SECONDS", help="临时开启, 到期自动关闭")
    pi.add_argument("--json", action="store_true", help="输出 JSON")
    pi.set_defaults(func="cmd_internet")

    # ---- security-setup: 首次启动/升级的安全姿态选择 ----
    pss = sub.add_parser(
        "security-setup",
        help="首次启动/升级安全姿态: 选档或逐项自定义 (不装额外运行时)",
    )
    pss.add_argument("--show", action="store_true", help="只显示当前姿态")
    pss.add_argument("--preset", default=None,
                     choices=["strict", "balanced", "legacy"],
                     help="非交互直接应用档位 (CI/脚本友好)")
    pss.add_argument("--json", action="store_true", help="输出 JSON")
    pss.set_defaults(func="cmd_security_setup")
