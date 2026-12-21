"""tuan 子命令中枢 —— 惰性 re-export (PEP 562)。

所有子命令已拆分到独立模块。本文件在导入时不加载任何子模块,
而是通过模块级 __getattr__ 在首次访问某命令时才导入对应模块,
使 `tuan skill list` / `tuan config get` 等轻量命令无需付出 app 链 (~1s) 的导入成本。

向后兼容: `from tuan_cli.cli.commands import cmd_cron` 与
`tuan_cli.cli.commands.cmd_cron(...)` 均照常工作。
"""

from __future__ import annotations

import importlib
from typing import Any

_CMD_SOURCES = {
    # ---- cmd_chat (交互 / 模型 / 模式) ----
    "cmd_chat": ".cmd_chat",
    "cmd_model": ".cmd_model",
    "_apply_mode_override": ".cmd_chat",
    "_load_session_into_agent": ".cmd_chat",
    "_resume_session": ".cmd_chat",
    "_list_sessions": ".cmd_chat",
    "_auto_first_run": ".cmd_chat",
    "_run_chat_repl": ".cmd_chat",
    "_run_turn": ".cmd_chat",
    "_show_provider_models": ".cmd_model",
    "_strip_model_label": ".cmd_model",
    "_pick_api_key_interactive": ".cmd_model",
    "_pick_model_interactive": ".cmd_model",
    "_offer_keep_original_config": ".cmd_model",
    "_model_update": ".cmd_model",
    "_parse_args": ".cmd_chat",
    "_model_test": ".cmd_model",
    "_run_session_hooks": ".cmd_chat",
    "_ConfigOverride": ".cmd_model",
    # ---- cmd_doctor (结构化诊断: 配置/技能/项目指令/环境/缓存/网络) ----
    "cmd_doctor": ".cmd_doctor",
    "run_checks": ".cmd_doctor",
    # ---- cmd_onboarding (首次运行引导) ----
    "cmd_onboarding": ".cmd_onboarding",
    "onboarding_done_marker": ".cmd_onboarding",
    "is_first_run": ".cmd_onboarding",
    # ---- cmd_help (分类帮助 / tuan commands JSON) ----
    "cmd_commands": ".cmd_help",
    "CATEGORIZED_HELP": ".cmd_help",
    "help_for_command": ".cmd_help",
    # ---- cmd_config (轻量配置管理) ----
    "cmd_config": ".cmd_config",
    "_validate_config": ".cmd_config",
    # ---- cmd_personality (人设管理) ----
    "cmd_personality": ".cmd_personality",
    # ---- cmd_network (联网/搜索配置基础设施) ----
    "cmd_network": ".cmd_network",
    # ---- cmd_setup (初始化 / 基准 / 精确引用跳转) ----
    "cmd_setup": ".cmd_setup",
    "cmd_bench": ".cmd_setup",
    "cmd_open": ".cmd_setup",
    "_setup_quick": ".cmd_setup",
    "_setup_full": ".cmd_setup",
    "_setup_blank": ".cmd_setup",
    "_save_api_key": ".cmd_setup",
    "_ask_choice": ".cmd_setup",
    "_bench_cache": ".cmd_setup",
    "_bench_latency": ".cmd_setup",
    # ---- cmd_services (Plugin / Skill / Memory, 不含已拆分子命令) ----
    "cmd_plugin": ".cmd_services",
    "cmd_skill": ".cmd_services",
    "cmd_memory": ".cmd_services",
    # ---- cmd_cron (拆分自 cmd_services) ----
    "cmd_cron": ".cmd_cron",
    "_cron_pid_file": ".cmd_cron",
    "_cron_daemon_alive": ".cmd_cron",
    "_cron_spawn_daemon": ".cmd_cron",
    # ---- cmd_mcp_cli (拆分自 cmd_services) ----
    "cmd_mcp": ".cmd_mcp_cli",
    "_mcp_build_kernel": ".cmd_mcp_cli",
    "_mcp_list": ".cmd_mcp_cli",
    "_mcp_tools": ".cmd_mcp_cli",
    "_mcp_call": ".cmd_mcp_cli",
    "_mcp_add": ".cmd_mcp_cli",
    "_mcp_test": ".cmd_mcp_cli",
    "_mcp_audit": ".cmd_mcp_cli",
    "_mcp_security": ".cmd_mcp_cli",
    # ---- cmd_hooks (拆分自 cmd_services) ----
    "cmd_hooks": ".cmd_hooks",
    "_hooks_list": ".cmd_hooks",
    "_hooks_test": ".cmd_hooks",
    "_cmd_hooks": ".cmd_hooks",
    # ---- cmd_session (拆分自 cmd_services) ----
    "cmd_session": ".cmd_session",
    "_format_session_time": ".cmd_session",
    "_count_session_messages": ".cmd_session",
    "_resolve_session_target": ".cmd_session",
    # ---- cmd_sessions (复数: 精简列表 / 删除, C-4.4/C-4.5) ----
    "cmd_sessions": ".cmd_sessions",
    # ---- cmd_usercmd (拆分自 cmd_services) ----
    "cmd_usercmd": ".cmd_usercmd",
    # ---- cmd_web (本地 Web 工作台: tuan web / tuan webphone) ----
    "cmd_web": ".cmd_web",
    "cmd_webphone": ".cmd_web",
    # ---- cmd_slash (REPL 斜杠命令) ----
    "_handle_slash": ".cmd_slash",
    "_cmd_image": ".cmd_slash",
    "_cmd_permissions": ".cmd_slash",
    "_cmd_status": ".cmd_slash",
    "_cmd_stats": ".cmd_slash",
    "_cmd_budget": ".cmd_slash",
    "_cmd_checkpoint": ".cmd_slash",
    "_cmd_web": ".cmd_slash",
    "_cmd_subagent": ".cmd_slash",
    "_cmd_verify": ".cmd_slash",
    "_cmd_log": ".cmd_slash",
    "_detect_project_type": ".cmd_slash",
    "_HELP": ".cmd_slash",
    # ---- cmd_agents (Dev / Run / Agent / Bg / Undo / Impact) ----
    "cmd_dev": ".cmd_agents",
    "cmd_run": ".cmd_agents",
    "cmd_agent": ".cmd_agents",
    "cmd_bg": ".cmd_agents",
    "cmd_undo": ".cmd_agents",
    "_cmd_diff": ".cmd_agents",
    "_cmd_undo": ".cmd_agents",
    "_cmd_impact": ".cmd_agents",
    "_get_ledger": ".cmd_agents",
    "_git_run": ".cmd_agents",
    # ---- cmd_agents_view ----
    "cmd_agents": ".cmd_agents_view",
    "cmd_agents_view": ".cmd_agents_view",
    # ---- cmd_safe (安全总入口: 白名单 / 本地黑名单减负 / 状态 / 更新) ----
    "cmd_safe": ".cmd_safe",
    "cmd_harden": ".cmd_harden",
    "cmd_tui_parity": ".cmd_tui_parity",
    "cmd_claude_parity": ".cmd_claude_parity",
    # /drive 由 cmd_slash 直接 import, 但模块底部也 self-register;
    # 补进门面让注册表可达 (test_parser 的 no-orphan 门禁)。
    "cmd_drive": ".cmd_drive",
    "cmd_codedev": ".cmd_codedev",  # dev codedev 子命令组 (原顶级 tuan codedev)
    # ---- cmd_tutorial (任务驱动内置教程) ----
    "cmd_tutorial": ".cmd_tutorial",
    # ---- cmd_permissions (权限规则查看 / 命中测试) ----
    "cmd_permissions": ".cmd_permissions",
    # ---- cmd_mode (五模式切换: list/current/show/switch) ----
    "cmd_mode": ".cmd_mode",
    "cmd_upgrade": ".cmd_upgrade",
    # ---- cmd_ecosystem (生态互操作: Claude Code / Hermes 资产双向搬运) ----
    "cmd_ecosystem": ".cmd_ecosystem",
    # ---- cmd_dispatch (Agent-of-Agents 调度层独立命令) ----
    "cmd_dispatch": ".cmd_dispatch",
    # ---- cmd_review_cli (Claude Code 对齐 CLI 命令面: review/security-review/simplify/debug/batch) ----
    "cmd_review": ".cmd_review_cli",
    "cmd_security_review": ".cmd_review_cli",
    "cmd_ultrareview": ".cmd_review_cli",
    "cmd_simplify": ".cmd_review_cli",
    "cmd_debug": ".cmd_review_cli",
    "cmd_batch": ".cmd_review_cli",
    "cmd_auto_mode": ".cmd_review_cli",
    # ---- cmd_evolve (阶段 A: 反思性自我进化闭环命令面) ----
    "cmd_evolve": ".cmd_evolve",
    # ---- 分片命令 (subcommands/ 注册, 惰性路由到独立模块) ----
    # 这些模块 docstring 声明经 _CMD_SOURCES 路由, 但映射曾缺失导致
    # _resolve_func 解析失败 (分片注册 func 但 commands 门面找不到)。
    "cmd_offline": ".cmd_offline",
    "cmd_prompt": ".cmd_prompt",
    "cmd_resilience": ".cmd_resilience",
    "cmd_sandbox": ".cmd_sandbox",
    "cmd_trust": ".cmd_trust",
    "cmd_cost": ".cmd_cost",
    "cmd_boundary": ".cmd_boundary",
    # cmd_handoff: 分片声明但 handler 曾缺失, 现于 cmd_handoff.py 实现;
    # 既注册进 _COMMAND_REGISTRY 也保留 commands 门面路由 (双轨可用)。
    "cmd_handoff": ".cmd_handoff",
    # cmd_chat_handoff: 独立薄封装 (cmd_chat_handoff.py), 供分片
    # `chat handoff` 子命令路由; 经 _CMD_SOURCES 惰性加载避免启动 import。
    "cmd_chat_handoff": ".cmd_chat_handoff",
}

__all__ = sorted(_CMD_SOURCES) + ["ui"]


def __getattr__(name: str) -> Any:
    if name == "ui":
        from ._ui_singleton import ui as _ui
        return _ui
    mod_name = _CMD_SOURCES.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = importlib.import_module(mod_name, __package__)
    return getattr(mod, name)
