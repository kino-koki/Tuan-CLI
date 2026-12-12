"""会话级运行上限 (``--max-cost`` / ``--max-turns``)。

这些开关是「本次调用有效」的覆盖, 绝不能落盘: 旧实现在 cmd_chat/cmd_agents
里调用 ``Config.set_user``, 一次 ``tuan run --max-cost 0.5`` 就把用户的全局
预算永久改成 $0.50, 之后所有会话被静默限流 (要再手动改回配置才能恢复)。

统一入口放在这里, 两个命令共用同一语义, 也便于单测锁定「不写盘」。
"""
from __future__ import annotations

from typing import Any, Dict


def _positive_float(value: Any) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return 0.0
    return out if out > 0 else 0.0


def _positive_int(value: Any) -> int:
    try:
        out = int(value)
    except (TypeError, ValueError):
        return 0
    return out if out > 0 else 0


def apply_run_limits(config: Any, args: Any) -> Dict[str, Any]:
    """把 ``--max-cost`` / ``--max-turns`` 应用到进程内配置视图。

    返回实际生效的 ``{dotted_key: value}`` (未提供/非法值不出现)。
    只调用 ``config.set_runtime`` (内存), 不调用 ``set_user`` (落盘)。
    """
    applied: Dict[str, Any] = {}
    max_cost = _positive_float(getattr(args, "max_cost", 0.0))
    if max_cost > 0:
        config.set_runtime("router.budget_limit", max_cost)
        applied["router.budget_limit"] = max_cost
    max_turns = _positive_int(getattr(args, "max_turns", 0))
    if max_turns > 0:
        config.set_runtime("agent.max_iterations", max_turns)
        applied["agent.max_iterations"] = max_turns
    return applied
