"""CLI 命令静态注册表 —— 由 ``scripts/gen_command_registry.py`` 从源码 AST 生成。

为什么不靠"导入 48 个 cmd 模块来触发 _register_command":
  ``tuan --version`` / ``tuan --help`` / 任意轻量命令在旧实现里都要先导入
  48 个自注册模块 (连带 100+ 个 tuan_cli 子模块), 实测冷启动 ~2.7s, 其中
  90% 花在这批 eager import 上, 而 argparse 构建只占 ~100ms。注册表本质是
  ``name -> module_path`` 的静态映射, 用 AST 抽出来即可零导入命中。

单一真源仍是各模块里的 ``_register_command(name, path)`` 调用;
``scripts/gen_command_registry.py --check`` 会把本表与源码逐项比对,
漏生成/改名/多注册都会让门禁变红, 不是手工维护的第二份清单。
"""

from __future__ import annotations

_STATIC_COMMAND_REGISTRY: dict[str, str] = {
    'cmd_acp': '.cmd_acp',
    'cmd_aggregate': '.cmd_aggregate',
    'cmd_alerts': '.cmd_alerts',
    'cmd_artifact': '.cmd_artifact',
    'cmd_auditstore': '.cmd_auditstore',
    'cmd_chat_handoff': '.cmd_chat_handoff',
    'cmd_checkpoint': '.cmd_checkpoint',
    'cmd_claude_parity': '.cmd_claude_parity',
    'cmd_collab': '.cmd_collab',
    'cmd_dag': '.cmd_dag',
    'cmd_diff': '.cmd_diff',
    'cmd_drive': '.cmd_drive',
    'cmd_evolve': '.cmd_evolve',
    'cmd_experts': '.cmd_experts',
    'cmd_ext': '.ext_cli',
    'cmd_fastindex': '.cmd_fastindex',
    'cmd_gh': '.cmd_gh',
    'cmd_goal': '.cmd_goal',
    'cmd_handoff': '.cmd_handoff',
    'cmd_help': '.cmd_help',
    'cmd_hexagon': '.cmd_hexagon',
    'cmd_image': '.cmd_image',
    'cmd_improve': '.improve_cli',
    'cmd_integrity': '.cmd_integrity',
    'cmd_internet': '.cmd_internet',
    'cmd_kernel': '.cmd_kernel',
    'cmd_ledger': '.cmd_ledger',
    'cmd_loop': '.cmd_loop',
    'cmd_migrate': '.cmd_migrate',
    'cmd_msg': '.cmd_msg',
    'cmd_obs': '.cmd_obs',
    'cmd_plan': '.cmd_plan',
    'cmd_posture': '.cmd_posture',
    'cmd_project': '.cmd_project',
    'cmd_remote': '.cmd_remote',
    'cmd_rewind': '.cmd_rewind',
    'cmd_roles': '.cmd_roles',
    'cmd_safe': '.cmd_safe',
    'cmd_safety': '.cmd_safety',
    'cmd_security_setup': '.cmd_security_setup',
    'cmd_skills': '.cmd_skills',
    'cmd_storage': '.cmd_storage',
    'cmd_subagent': '.cmd_subagent',
    'cmd_superagent': '.cmd_superagent',
    'cmd_team': '.cmd_team',
    'cmd_teamlead': '.cmd_teamlead',
    'cmd_telemetry': '.cmd_telemetry',
    'cmd_todo': '.cmd_todo',
    'cmd_tui_parity': '.cmd_tui_parity',
    'cmd_verify': '.cmd_verify',
    'cmd_video': '.cmd_video',
    'cmd_web_audit': '.cmd_web_audit',
    'cmd_webcache': '.cmd_webcache',
    'cmd_workflow': '.cmd_workflow',
    'cmd_worktree': '.cmd_worktree',
}

__all__ = ["_STATIC_COMMAND_REGISTRY"]
