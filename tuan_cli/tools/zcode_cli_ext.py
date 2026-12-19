"""深度融入 - ZCode CLI 非 run/serve 子命令面 (参考 zcode.cjs)。

能力参考: ``G:\\ZCODE\\resources\\glm\\zcode.cjs`` (分发 switch, plugins help 在文件尾)。

能力面:
1. **子命令**: ``doctor`` / ``login [zai|bigmodel]`` / ``logout`` /
   ``commands [list|inspect <name>]`` / ``plugins(=plugin) [list|install|uninstall|
   enable|disable|update|validate]`` + ``marketplace [add|list|remove|update]`` /
   ``skills [list|inspect <name>]`` / ``storage-migrate`` / ``hooks`` / ``tui``。
2. **全局选项**: ``--mode(--build|edit|plan|yolo|guarded)`` / ``--workflow-mode`` /
   ``--browser-use=headless`` / ``--surface=terminal|desktop`` /
   ``--output-format=text|json|stream-json`` / ``--toolsearch-mode`` / ``--force-mcs`` /
   ``--target/--target-replace`` / ``--locale`` / ``--prepare-storage``。
3. tuan ``ecosystem/invoke.py`` 仅 ``node zcode.cjs -p "<task>"`` (行 225);
   本模块补齐插件/市场生命周期、命令/技能发现、登录/登出/doctor 委派。

工具: ``zcode_cli_catalog`` / ``zcode_cli_subcommands`` / ``zcode_cli_invoke``。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_MAX_OUTPUT = 6000
_DEFAULT_ZCODE = Path(r"G:\ZCODE\resources\glm\zcode.cjs")

# 参考 zcode.cjs 分发 switch
_ZCODE_SUBCOMMANDS = {
    "doctor": "运行时/打包诊断",
    "login": "登录 [zai|bigmodel]",
    "logout": "登出",
    "commands": "项目自定义斜杠命令发现 [list|inspect <name>]",
    "plugins": "插件生命周期 [list|install|uninstall|enable|disable|update|validate]",
    "plugin": "plugins 别名",
    "marketplace": "插件市场 [add|list|remove|update] (作用域 user|project)",
    "skills": "技能发现 [list|inspect <name>]",
    "storage-migrate": "SQLite 会话存储迁移",
    "hooks": "钩子",
    "tui": "TUI",
}

# 参考 plugins help (文件尾)
_PLUGIN_ACTIONS = ["list", "install", "uninstall", "enable", "disable", "update",
                   "validate"]
_MARKETPLACE_ACTIONS = ["add", "list", "remove", "update"]

# 参考全局选项
_GLOBAL_OPTIONS = {
    "--mode": "--build|--edit|--plan|--yolo|--guarded",
    "--workflow-mode": "工作流模式",
    "--browser-use": "headless",
    "--surface": "terminal|desktop",
    "--output-format": "text|json|stream-json",
    "--toolsearch-mode": "auto|native|local|off",
    "--force-mcs": "强制 MCS",
    "--target/--target-replace": "目标/目标替换",
    "--locale": "区域",
    "--prepare-storage": "准备存储",
}


def _zcode() -> Optional[Path]:
    env = os.environ.get("TUAN_ZCODE_CJS")
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    return _DEFAULT_ZCODE if _DEFAULT_ZCODE.exists() else None


def zcode_cli_catalog(ctx: ToolContext) -> str:
    """ZCode CLI 非 run/serve 子命令面目录 (参考 zcode.cjs)。"""
    return json.dumps({
        "subcommands": _ZCODE_SUBCOMMANDS,
        "plugin_actions": _PLUGIN_ACTIONS,
        "marketplace_actions": _MARKETPLACE_ACTIONS,
        "global_options": _GLOBAL_OPTIONS,
    }, ensure_ascii=False, indent=2)


def zcode_cli_subcommands(ctx: ToolContext, subcommand: str = "") -> str:
    """查询 ZCode CLI 子命令说明 (参考 zcode.cjs 分发 switch)。"""
    subcommand = (subcommand or "").lower()
    if not subcommand:
        return json.dumps(_ZCODE_SUBCOMMANDS, ensure_ascii=False, indent=2)
    if subcommand in _ZCODE_SUBCOMMANDS:
        return json.dumps({"subcommand": subcommand,
                           "usage": _ZCODE_SUBCOMMANDS[subcommand]}, ensure_ascii=False)
    return f"[错误] 未知子命令 '{subcommand}'。"


def zcode_cli_invoke(ctx: ToolContext, subcommand: str = "", args: str = "",
                     node_path: str = "", timeout: float = 60.0) -> str:
    """委派 ZCode CLI 子命令 (真实进程: node zcode.cjs <subcommand> [args])。

    subcommand: 要执行的子命令 (doctor/login/logout/commands/plugins/marketplace/skills/
    storage-migrate/hooks/tui); args: 附加参数 (如 ``list --scope project``);
    node_path: 覆盖 node 可执行路径。
    """
    # 子命令校验优先于二进制探测: 先反馈未知子命令, 而非用「zcode.cjs 未找到」掩盖。
    subcommand = (subcommand or "").lower()
    if subcommand not in _ZCODE_SUBCOMMANDS:
        return (f"[错误] 未知子命令 '{subcommand}'. "
                f"可用: {', '.join(_ZCODE_SUBCOMMANDS)}。")
    zcode = _zcode()
    if not zcode:
        return "[不可用] 未找到 zcode.cjs (设置 TUAN_ZCODE_CJS)。"
    node = node_path or shutil.which("node") or ""
    if not node or not Path(node).exists():
        return "[错误] 未找到 node 可执行 (设置 node_path 或 PATH)。"
    argv = [node, str(zcode), subcommand] + ([a for a in args.split() if a] if args else [])
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True,
            timeout=max(5, min(timeout, 600)), encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return f"[超时] zcode {subcommand} 执行超过 {timeout}s"
    except OSError as exc:
        return f"[错误] 无法启动 zcode.cjs: {exc}"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return out[:_MAX_OUTPUT] or f"(无输出, 退出码 {proc.returncode})"


_TOOL_SPECS = [
    ("zcode_cli_catalog", zcode_cli_catalog,
     "ZCode CLI 非 run/serve 子命令面目录 (参考 zcode.cjs): doctor/login/logout/commands/"
     "plugins/marketplace/skills/storage-migrate/hooks/tui + 全局选项。", {}),
    ("zcode_cli_subcommands", zcode_cli_subcommands,
     "查询 ZCode CLI 子命令说明 (参考 zcode.cjs 分发 switch)。",
     {"subcommand": "子命令名 (可选)"}),
    ("zcode_cli_invoke", zcode_cli_invoke,
     "委派 ZCode CLI 子命令 (真实进程: node zcode.cjs <subcommand> [args])。",
     {"subcommand": "要执行的子命令", "args": "附加参数 (如 'list --scope project')",
      "node_path": "覆盖 node 可执行路径", "timeout": "超时秒数 (默认 60)"}),
]


class ZCodeCliExtPlugin(Plugin):
    """参考 ZCode CLI 非 run/serve 子命令面 (plugins/marketplace/commands/skills 委派)。"""

    name = "deep_integration.zcode_cli_ext"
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
                handler=handler, group="zcode_cli_ext",
                dangerous=(tool_name == "zcode_cli_invoke"),
            ))


__all__ = [
    "ZCodeCliExtPlugin",
    "zcode_cli_catalog", "zcode_cli_subcommands", "zcode_cli_invoke",
]
