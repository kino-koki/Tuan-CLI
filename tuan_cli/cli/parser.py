"""tuan CLI argument parser and entry point.

Quick start: tuan | tuan --yolo | tuan --plan | tuan --isolation
Subcommands: dev | run | agent | setup | doctor | models | config |
  plugin | skill | memory | cron | improve | tutorial | session |
  undo | migrate | network | worktree | safe | ext | gh | sandbox
"""

from __future__ import annotations

import argparse
import importlib
import logging
import os
import sys
from pathlib import Path
from typing import Any

from .. import __version__
from .parser_commands import register_subcommands

import logging
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 命令注册表 (Command Registry)
#
# 每个命令模块在导入时通过 _register_command() 注册自己。
# _resolve_func 从注册表查找，避免 if-elif 链随子命令增长。
#
# 规范:
# - 命令名 (如 "cmd_ext") 必须与模块内导出的函数名一致。
# - 隐藏命令 (如 "__dev_codedev") 通过 "hidden:" 前缀标记。
# - 注册失败会抛出 AssertionError，确保"漏注册=错误"。
# ---------------------------------------------------------------------------

_COMMAND_REGISTRY: dict[str, str] = {}  # name -> module_path


def _register_command(name: str, module_path: str) -> None:
    """注册一个命令到全局注册表 (幂等)。

    Args:
        name: 命令函数名 (如 "cmd_ext")。
        module_path: 模块相对路径 (如 ".ext_cli")。

    Raises:
        AssertionError: 仅当同名的命令已注册到**不同的**模块路径时抛出,
            确保「重复注册到不同源=错误」; 同一路径重复注册视为幂等 (无副作用),
            支持模块 reload 后重新注册 (如测试中 importlib.reload(parser))。
    """
    existing = _COMMAND_REGISTRY.get(name)
    if existing is not None:
        if existing == module_path:
            return  # 幂等: 同一源重复注册 (reload 场景) 直接忽略
        raise AssertionError(
            f"命令 '{name}' 已被注册到 {existing}, "
            "重复注册会导致歧义。请检查模块是否多次注册。"
        )
    _COMMAND_REGISTRY[name] = module_path


def _resolve_func(name: str) -> Any:
    """从注册表延迟导入命令函数: 轻量命令 (--version/--help) 不加载 app 链。

    使用注册表后，新增子命令只需在对应模块顶部调用 _register_command，
    无需修改本函数，避免 UnboundLocalError 风险。

    对于 commands.py 的惰性路由命令，先检查全局注册表，未找到时从
    commands.py 惰性加载（保持向后兼容）。

    注册表分裂修复: ``python -m tuan_cli.cli.parser`` 下本模块以 ``__main__``
    身份加载, 但 ``cmd_*`` 模块里的 ``from .parser import _register_command``
    导入的是**真** ``tuan_cli.cli.parser`` (非 __main__), 注册被写进真模块的
    ``_COMMAND_REGISTRY``, 而 ``__main__._COMMAND_REGISTRY`` 始终为空 →
    ``tuan web audit`` / ``tuan claude parity`` 解析时误报
    ``module '__main__' has no attribute ...``。此处统一查真模块注册表。
    """
    # 0. 注册表分裂修复: __main__ 与真 parser 共享同一注册表对象。
    #    直接查 __main__ 的模块级 _COMMAND_REGISTRY 可能为空, 故回退到
    #    import_module(__package__ + ".parser") 取真模块注册表。
    registry = _COMMAND_REGISTRY
    if __name__ == "__main__":
        try:
            import importlib as _il
            _real = _il.import_module(f"{__package__}.parser")
            if _real is not sys.modules[__name__]:
                registry = _real._COMMAND_REGISTRY
        except Exception:  # noqa: BLE001 - 回退到本地注册表, 不阻断
            registry = _COMMAND_REGISTRY
    # 1. 先检查全局注册表
    module_path = registry.get(name)
    if module_path is None:
        # 2. 对于 commands.py 的惰性路由命令，尝试从 commands.py 加载
        # commands.py 使用 PEP 562 惰性路由，未导入时不会注册
        # 这里我们手动触发导入，让它通过 __getattr__ 返回函数
        if name.startswith("cmd_") or name.startswith("_cmd_"):
            try:
                from . import commands
                func = getattr(commands, name)
                # 成功获取，返回
                return func
            except (ImportError, AttributeError):
                pass

        # 3. 都没找到，抛出友好错误
        available = sorted(set(registry.keys()))
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}\n"
            f"可能的命令名: {available}"
        )

    # 4. 从注册表加载
    mod = importlib.import_module(module_path, __package__)
    return getattr(mod, name)


# ---------------------------------------------------------------------------
# 自动注册钩子: 模块导入时自动注册自己
# ---------------------------------------------------------------------------

# 独立注册的命令模块 (不在 commands._CMD_SOURCES 内, 模块顶部直接
# _register_command)。reload 后这些模块已缓存, 需强制 reload 重触发注册。
_INDEPENDENT_CMD_MODULES = (
    ".ext_cli", ".improve_cli", ".cmd_gh", ".cmd_acp", ".cmd_safe",
    ".cmd_harden", ".cmd_tui_parity", ".cmd_migrate", ".cmd_network", ".cmd_rewind",
    ".cmd_project", ".cmd_worktree", ".cmd_handoff", ".cmd_help",
    ".cmd_skills",
)


def _ensure_registered_after_reload() -> None:
    """parser 被 importlib.reload 后, 各命令模块已在 sys.modules 缓存,
    import_module 不会重跑其顶部 _register_command → 注册表可能为空。
    此时对独立命令模块强制 reload, 让模块级注册代码重新执行。
    """
    import sys as _sys

    if not _COMMAND_REGISTRY:
        for mod in _INDEPENDENT_CMD_MODULES:
            full = f"{__package__}{mod}"
            if full in _sys.modules:
                importlib.reload(_sys.modules[full])


def _auto_register() -> None:
    """在模块加载时自动注册所有命令函数。

    通过导入所有 CLI 模块，触发每个模块内的 _register_command 调用。
    新增子命令只需在对应模块顶部添加 _register_command 调用，
    无需修改本函数，避免 UnboundLocalError 风险。
    """
    # 按功能分组导入 CLI 模块。若模块已在 sys.modules (如 parser 被
    # importlib.reload 后再次加载), import_module 不会重跑模块顶部代码,
    # 也就不会重调 _register_command —— 此时强制 reload 以重触发注册。
    _ensure_registered_after_reload()

    # 按功能分组导入 CLI 模块
    importlib.import_module(".ext_cli", __package__)
    importlib.import_module(".improve_cli", __package__)
    importlib.import_module(".cmd_gh", __package__)
    importlib.import_module(".cmd_acp", __package__)
    importlib.import_module(".cmd_safe", __package__)
    importlib.import_module(".cmd_harden", __package__)
    importlib.import_module(".cmd_tui_parity", __package__)
    importlib.import_module(".cmd_migrate", __package__)
    importlib.import_module(".cmd_network", __package__)
    importlib.import_module(".cmd_rewind", __package__)
    importlib.import_module(".cmd_project", __package__)
    importlib.import_module(".cmd_worktree", __package__)
    importlib.import_module(".cmd_handoff", __package__)
    importlib.import_module(".cmd_help", __package__)
    importlib.import_module(".cmd_skills", __package__)
    importlib.import_module(".cmd_team", __package__)  # 团组 (v0.4.2)
    importlib.import_module(".cmd_teamlead", __package__)  # 专家团 (v0.4.2)
    # ---- 分片命令模块 (subcommands/ 注册的独立 handler, 自动 _register_command) ----
    # 这些模块此前从未被 import, 顶部 _register_command 未触发 → _resolve_func
    # 解析失败 (test_every_subcommand_func_is_resolvable 暴露 38 个 AttributeError)。
    for _cmd_mod in (
        ".cmd_fastindex", ".cmd_kernel", ".cmd_superagent", ".cmd_safety",
        ".cmd_auditstore", ".cmd_webcache", ".cmd_artifact", ".cmd_todo",
        ".cmd_image", ".cmd_goal", ".cmd_loop", ".cmd_workflow", ".cmd_dag",
        ".cmd_aggregate", ".cmd_verify", ".cmd_obs", ".cmd_collab",
        ".cmd_subagent", ".cmd_remote", ".cmd_msg", ".cmd_checkpoint",
        ".cmd_handoff", ".cmd_ledger", ".cmd_integrity", ".cmd_alerts",
        ".cmd_storage", ".cmd_posture", ".cmd_telemetry", ".cmd_roles",
        ".cmd_diff", ".cmd_plan", ".cmd_web_audit", ".cmd_claude_parity",
        ".cmd_experts",
    ):
        importlib.import_module(_cmd_mod, __package__)
    # 导入 commands.py，它会通过 PEP 562 惰性路由注册所有命令
    importlib.import_module(".commands", __package__)
    # 注意: commands.py 内的 _CMD_SOURCES 已经覆盖所有已注册 func。
    # 无论首次加载还是 reload 后, 都不把 _CMD_SOURCES 的命令回填进注册表:
    # 这些命令 (cmd_run/cmd_dev/cmd_chat 等) 依赖 commands.__getattr__ 门面
    # 惰性路由, 若注册进注册表, _resolve_func 会走 import_module(.cmd_agents)
    # 拿到真实函数, 绕过 commands 门面 → 外部 mock.patch.object(commands, ...)
    # 失效 (见 test_parser::test_main_routes_run_to_cmd_run)。reload 后注册表
    # 已由 _ensure_registered_after_reload 重建 (14 个独立模块), 剩余 cmd_*
    # 命令继续经 _resolve_func 的 commands 门面 fallback 解析, 双轨保持可用。
    # 无需手动导入 cmd_run / cmd_chat / cmd_dev / cmd_config 等。


# 模块加载时自动注册
_auto_register()


# ---------------------------------------------------------------------------
# 后备注册表 (用于调试/测试，避免"未注册=错误"在生产环境崩溃)
# ---------------------------------------------------------------------------

def _get_all_registered_commands() -> list[str]:
    """获取所有已注册的命令名（调试用）。"""
    return sorted(_COMMAND_REGISTRY.keys())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tuan", description="青小团 CLI - 会成长的插件化 Agent"
    )
    parser.add_argument("--version", action="version", version=f"tuan {__version__}")
    parser.add_argument(
        "--profile",
        default="default",
        help="使用指定 profile (~/.tuan/profiles/<name>)",
    )
    parser.add_argument("--patch", help="一次性配置覆盖文件 (dsh 风格, 整值替换)")
    parser.add_argument("--workspace", help="工作区目录 (默认当前目录; agent.workspace 配置或 TUAN_WORKSPACE 环境变量可改; TUAN_AUTO_WORKSPACE=1 恢复旧式独立工作区)")
    parser.add_argument("--model", help="临时覆盖模型名 (如 deepseek-v4-free)")
    parser.add_argument(
        "--effort",
        choices=["low", "medium", "high", "xhigh", "max"],
        help="推理投入级别 (low/medium/high/xhigh/max)",
    )
    parser.add_argument(
        "--allowed-tools",
        dest="allowed_tools",
        help="免确认工具/作用域: 如 'Bash(npm test),Read,Write' (命中者不提示)",
    )
    parser.add_argument(
        "--disallowed-tools",
        dest="disallowed_tools",
        help="禁用工具/作用域 (对标 Claude Code --disallowedTools): 命中者硬拒, 如 'WebFetch,Bash(git push:*)'",
    )
    parser.add_argument(
        "--add-dir",
        dest="add_dir",
        action="append",
        default=None,
        metavar="DIR",
        help="追加可访问目录 (对标 Claude Code --add-dir, 可重复): 允许在这些目录下读写而无需每次批准",
    )
    parser.add_argument(
        "--settings",
        help="加载 Claude Code 风格 settings.json 并翻译成会话配置 "
             "(model/env/permissions/allowedTools/disallowedTools/permissions.additionalDirectories)",
    )
    parser.add_argument(
        "--tools",
        dest="tools",
        choices=["minimal", "standard", "full", "auto"],
        help="工具暴露档位 (控制发给模型的工具数量): "
             "minimal=仅核心闭环 / standard=核心+常用(默认) / full=全量 87 个 / "
             "auto=按模型能力自动。长尾工具仍可经 tool_search 检索调用。",
    )
    parser.add_argument(
        "--mode",
        choices=[
            "standard", "yolo", "plan",
            "chat", "sync", "auto", "yolo",
        ],
        help="运行模式: 旧三档 standard(默认,需确认) / yolo(自动批准,硬红线仍阻止) / plan(只读规划) "
             "或四模式 chat / sync / auto / yolo; "
             "切换请用 tuan mode switch <id>",
    )
    parser.add_argument(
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
        help="权限模式 (映射: dontAsk/bypassPermissions→yolo, plan→plan, 其余→standard)",
    )
    parser.add_argument(
        "--fallback-model",
        help="主模型不可用时的备用模型",
    )
    parser.add_argument(
        "--yolo",
        action="store_true",
        help="YOLO 模式: 自动批准通常需确认的操作,但硬红线仍会阻止 (等同于 --mode yolo)",
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Plan 模式: 窗口 Agent 只读, 不修改任何文件 (等同于 --mode plan)",
    )
    parser.add_argument(
        "--bare",
        action="store_true",
        help="CI/纯净模式: 仅用内置默认配置+内置工具, 跳过用户配置/skills自动加载/hooks/MCP/memory自动注入, 保证评测可复现",
    )
    parser.add_argument(
        "--safe-mode",
        action="store_true",
        help="安全模式 (对标 Claude Code --safe-mode): 禁用用户级 hooks / skills 自动注入 / personality, "
             "只保留核心工具与内置默认配置; 与 --bare 不同, 不跳过用户配置与 MCP。",
    )
    parser.add_argument(
        "--isolation",
        action="store_true",
        help="引擎进程级隔离: 开启后非判定类引擎(diff/crypto/index/ansi/json/search/notify/rules)以真实 JSONL 子进程运行, 子进程崩溃/超时安全回落进程内; safety 引擎恒进程内(fail-closed)。默认关(进程内直调)。持久开启用 `tuan config set engine.isolation true`",
    )
    parser.add_argument(
        "--print",
        action="store_true",
        dest="print_mode",
        help="非交互输出模式: 跑完任务直接输出结果到 stdout, 不进 REPL (可管道化)",
    )
    parser.add_argument(
        "--json-schema",
        dest="json_schema",
        default=None,
        metavar="SPEC",
        help="结构化输出: 要求最终回答符合给定 JSON Schema (内联 JSON 或 @file.json), "
        "输出通过校验的 JSON; 并提供 --json-schema-strict/--json-schema-retries",
    )
    parser.add_argument(
        "--json-schema-strict",
        dest="json_schema_strict",
        action="store_true",
        help="--json-schema 严格模式: 回答必须仅含合法 JSON, 不含多余文字",
    )
    parser.add_argument(
        "--json-schema-retries",
        dest="json_schema_retries",
        type=int,
        default=3,
        help="--json-schema 校验失败时的自动修复重试次数 (默认 3)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="详细输出级别: -v=工具调用与计时, -vv=系统提示与完整请求, -vvv=原始 API 与完整 token",
    )
    parser.add_argument(
        "--max-cost",
        type=float,
        default=0.0,
        help="单次会话最大花费上限 (USD), 超过自动停止; 0=不限制",
    )
    # ---- C-4.2/C-4.3: 顶层会话续接旗标 ----
    parser.add_argument(
        "--resume",
        dest="top_resume",
        nargs="?",
        const="latest",
        default=None,
        metavar="会话ID",
        help="恢复指定会话后进入对话; 省略=最近一次 (tuan --resume <id> / tuan --resume)",
    )
    parser.add_argument(
        "--continue",
        dest="top_resume",
        action="store_const",
        const="latest",
        help="恢复最近一次会话后进入对话 (等价 tuan --resume latest)",
    )
    # ---- C-2.6: 调试旗标 (默认隐藏 traceback, --debug 才显示完整堆栈) ----
    parser.add_argument(
        "--debug",
        action="store_true",
        help="显示完整 traceback (默认错误只显示友好中文提示 + 可执行建议)",
    )
    sub = parser.add_subparsers(dest="cmd")
    register_subcommands(sub)

    return parser


# ---------------------------------------------------------------------------
# 青小团 TUI —— 纯 Python 实现 (开箱即用, 不依赖 Node)
# ---------------------------------------------------------------------------
# tuan / tuan --plan / tuan --yolo 等交互式启动形态直接走内置 Python TUI:
#   tuan_cli/tui/tui.py::QxtTUI  (cmd_chat.fast_chat -> QxtTUI)
#   - 渲染/皮肤: 青小团自己的 Mascot (▐█▛█▛█▌ block art logo) + prompt_toolkit 主题;
#   - 底层:      build_kernel() + create_agent() + Agent.run() (青小团自己的 agent);
#   - 依赖:      仅 rich + prompt_toolkit (已随 tuan 安装), 无需 Node / 无需构建步骤。
# 历史上曾尝试复用 kimi 的 TS TUI (kimi-code-main/apps/tuan_cli-tui), 但那会
# 强依赖 Node 工具链 (tsdown + Node>=24.15 + 构建), 违背「开箱即用」, 故已移除该
# 启动路径, 仅保留下方纯 Python TUI。不再有任何 Node 进程被 tuan 拉起。


def _rewrite_dev_codedev(argv: Any) -> Any:
    """把 `dev codedev <rest>` 透明改写为 `__dev_codedev <rest>`。

    ``dev`` 的 task 是自由文本位置参数, 无法在其 ArgumentParser 上直接挂
    subparsers (否则任意任务首词会被 argparse 当作未知子命令而报 invalid choice)。
    codedev 子命令组因此由隐藏顶层解析器 ``__dev_codedev`` 承载; 仅在 main() 入口
    对 argv 做这一次无感知改写, 用户侧仍是 `tuan dev codedev demo|doctor|...`。
    """
    if len(argv) >= 2 and argv[0] == "dev" and argv[1] == "codedev":
        return ["__dev_codedev", *argv[2:]]
    return argv


def _ensure_utf8_safe_stdio() -> None:
    """把 stdout/stderr 的编码错误处理改为非致命 (best-effort, 绝不抛错)。

    背景: CLI 输出大量 Unicode (✗ ✅ · 中文 / emoji / 框线)。在 Windows 上若
    stdout 是**管道/重定向** (非 TTY), 解释器默认用 locale 编码 (中文 Windows 为
    GBK/cp936) 且 ``errors="strict"`` —— 打印一个不在 GBK 里的字符 (如 ✗ U+2717)
    就抛 UnicodeEncodeError, 整条子命令直接失败。TUI 路径有 win_compat 兜底, 但
    普通 CLI 子命令 (如 ``tuan claude parity``) 不经 TUI, 管道场景无人守护。

    这里只把 ``errors`` 改为 ``"replace"`` (不可编码字符退化为 ``?``), **保留**
    stream 原有编码: 既消除崩溃, 又不改变输出编码 (避免与按 locale 解码的调用方/
    管道下游产生编码错配)。已是宽容错误处理 / 非 TTY / 不支持 reconfigure 时静默
    跳过; UTF-8 控制台下本就不受影响。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is None:
                continue
            if getattr(stream, "errors", None) in ("replace", "backslashreplace",
                                                   "xmlcharrefreplace"):
                continue
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except Exception as exc:  # noqa: BLE001 - 非 TTY / 不支持 reconfigure 时忽略
            log.debug("_ensure_utf8_safe_stdio(): 非致命异常已忽略: %s", exc)


def main() -> int:
    _ensure_utf8_safe_stdio()
    # 先把 ~/.tuan/.env 里的密钥加载进环境 (所有子命令共用)
    from ..config import load_dotenv

    load_dotenv()
    # C-2.6: 安装全局兜底钩子 (未捕获异常转友好提示; --debug 时由下方 try/except 透传 traceback)
    try:
        from ..core.error_handler import install_top_level_handler

        install_top_level_handler()
    except Exception as exc:  # noqa: BLE001 - 钩子安装失败不阻断启动
        log.warning("main(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    sys._tuan_friendly_errors = True  # type: ignore[attr-defined]

    parser = build_parser()
    sys.argv[1:] = _rewrite_dev_codedev(sys.argv[1:])
    args = parser.parse_args()
    # C-2.6: --debug 时记录到 sys 全局, 供 excepthook / 兜底分支判断是否输出完整 traceback
    sys._tuan_verbose = 1 if getattr(args, "debug", False) else 0  # type: ignore[attr-defined]

    try:
        return _dispatch(parser, args)
    except KeyboardInterrupt:
        sys.stderr.write("\n已取消\n")
        return 130
    except Exception as exc:  # noqa: BLE001 - 顶层兜底: 默认只显示友好提示
        if getattr(args, "debug", False):
            raise
        from ..core.error_handler import handle_exception

        return handle_exception(exc, verbose=False)


def _dispatch(parser: argparse.ArgumentParser, args: Any) -> int:
    """解析完成后的实际分发 (被 main() 的 try/except 包裹)。"""
    # 交互式/计划/免确认启动形态 (无子命令且非 --print) 直接走内置 Python TUI
    # (tuan_cli/tui/tui.py::QxtTUI, 仅依赖 rich + prompt_toolkit, 开箱即用,
    # 不依赖 Node / 任何 kimi 代码)。下方 fast_chat() 会接管终端。

    # -v 详细输出: 配置对应级别的日志 (concise 模式下 REPL 不显示但调试可用)
    verbose = getattr(args, "verbose", 0)
    if verbose >= 3:
        logging.getLogger().setLevel(logging.DEBUG)
    elif verbose >= 2:
        logging.getLogger().setLevel(logging.INFO)
    elif verbose >= 1:
        logging.getLogger("tuan_cli").setLevel(logging.DEBUG)
    # --print 模式: 非交互输出, stdin 不是 TTY 时不再报错退出
    is_print = getattr(args, "print_mode", False)
    # 引擎进程级隔离: --isolation 强制开启当前进程 (默认跟随配置, 配置默认关)。
    # 路由由 core/engine_isolation.EngineIsolation 负责, safety 引擎恒进程内。
    if getattr(args, "isolation", False):
        from ..core.engine_isolation import set_isolation, EngineIsolation

        set_isolation(EngineIsolation(isolation_enabled=True))
    # `tuan -v` / `tuan --verbose` (无子命令): 本意多为查版本/详细模式用法,
    # 直接启动全屏 TUI 是意外行为 (曾把 -v 当成普通交互启动)。改为打印
    # 版本 + 详细模式用法提示并退出, 不进入交互。此判断必须先于 TTY 检查,
    # 否则 tuan -v 在非 TTY 下会先命中"交互模式需要终端"而报错。
    if (
        verbose
        and not getattr(args, "cmd", None)
        and not is_print
        and not getattr(args, "yolo", False)
        and not getattr(args, "plan", False)
        and not getattr(args, "mode", None)
    ):
        from .. import __version__

        print(f"tuan {__version__}")
        print("-v/--verbose 是详细日志开关, 需搭配子命令使用, 例如:")
        print('    tuan run -v "你的任务"   跑任务并显示详细日志')
        print("    tuan dev -v <任务>    开发循环并显示详细日志")
        print("    tuan setup -v         配置向导并显示配置向导")
        print("查版本号请用: tuan --version")
        return 0
    _interactive_cmds = {None, "dev"}
    if (
        not is_print
        and getattr(args, "cmd", None) in _interactive_cmds
        and not sys.stdin.isatty()
    ):
        sys.stderr.write(
            "\n[青小团] 交互模式需要真实终端 (TTY)。\n"
            "  当前 stdin 不是终端, 无法显示输入框。\n"
            "  请在系统自带的终端里运行 (不要在本软件/IDE 的内嵌命令行里跑):\n"
            "    - Windows: 打开『命令提示符』或『Windows Terminal』, 输入 tuan\n"
            "    - 或在该终端里先 cd 到项目目录, 再 .venv\\Scripts\\Activate.ps1 后 tuan\n"
            '  非交互任务可用: tuan run "你的任务" (headless, 跑完退出)\n'
            '  管道输出可用: tuan --print chat "你的任务" (直接输出到 stdout)\n\n'
        )
        return 2
    # tuan help [<子命令>]: 只读打印帮助, 不进入交互、不写配置
    # (与 `tuan --help` / `tuan <子命令> --help` 等效)
    # 直接通过 cmd_help 处理 (包含 quickstart 特殊话题、子命令帮助等逻辑)
    if getattr(args, "cmd", None) == "help":
        func = args.func
        if callable(func):
            return int(func(args))
        return int(_resolve_func(func)(args))
    # ---- C-1.1/C-1.6: 首次运行向导自动触发 (无子命令的交互启动) ----
    # TUAN_SKIP_SETUP=1 或已写完成标记时不触发; 续会话/print 模式也不打扰。
    if (
        not getattr(args, "cmd", None)
        and not is_print
        and not getattr(args, "top_resume", None)
        and os.environ.get("TUAN_SKIP_SETUP") != "1"
    ):
        try:
            from .cmd_onboarding import is_first_run, run_onboarding

            if is_first_run():
                rc = run_onboarding(Path.cwd())
                if rc != 0:
                    return rc
        except Exception as exc:  # noqa: BLE001 - 引导失败绝不阻断启动
            log.warning("_dispatch(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    # ---- C-4.2/C-4.3: 顶层 --continue / --resume <id> 续会话 ----
    # 把续接目标交给 _prepare_agent 里既有的 args.resume 恢复逻辑 (零新增路径)。
    top_resume = getattr(args, "top_resume", None)
    if top_resume and not getattr(args, "cmd", None):
        args.resume = top_resume
    # 无子命令: 默认进入交互式对话 (tuan 直接开界面)。
    # fast_chat 内部把加载屏内嵌进 QxtTUI (单 Application), 内核后台构建, 杜绝双屏切换崩溃。
    if not getattr(args, "cmd", None):
        if getattr(args, "yolo", False) and not getattr(args, "mode", None):
            args.mode = "yolo"
        # 默认进入全屏 TUI (青小团对话界面); 终端异常时 cmd_chat 会回退 REPL。
        args.tui = True
        from .fast_start import fast_chat

        return int(fast_chat(args))
    func = args.func
    # 交互式对话: 同样走内嵌加载屏的 QxtTUI
    if func == "cmd_chat":
        from .fast_start import fast_chat

        return int(fast_chat(args))
    if callable(func):
        return int(func(args))
    return int(_resolve_func(func)(args))


if __name__ == "__main__":
    sys.exit(main())
