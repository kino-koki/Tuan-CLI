"""效应层对外 API: 一行调用拿到「后果 + 裁决 + 为什么」。"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from .advisor import Advisor, get_advisor
from .fusion import with_advisor
from .model import Decision, EffectSet, Severity
from .parse import analyze as parse_command
from .policy import CapabilityPolicy

log = logging.getLogger(__name__)


def analyze(
    command: str,
    workspace: str,
    *,
    writable_roots: Iterable[str] = (),
    allow_hosts: Iterable[str] = (),
    advisor: Advisor | None = None,
    advisor_mode: str | None = None,
    intent: str = "",
) -> Decision:
    """解析 → 策略 → 旁听。永不抛异常 (安全路径不能因自身故障变成拒绝服务)。"""
    es: EffectSet = EffectSet(command=command)
    try:
        es = parse_command(command, workspace)
        policy = CapabilityPolicy(
            workspace, writable_roots=writable_roots, allow_hosts=allow_hosts
        )
        decision = policy.evaluate(es)
    except Exception as exc:  # noqa: BLE001
        # 解析/策略自身故障 → 不能当良性放行, 也不能让整条工具链崩掉
        log.error("效应层分析异常, 交回传统判据并标记不可判定: %s", exc)
        decision = Decision(
            severity=Severity.ASK,
            effects=es,
            reasons=[("E-ENGINE-FAIL", f"效应层故障, 无法判定: {exc}")],
        )
        return decision
    if advisor is None and advisor_mode != "off":
        advisor = get_advisor(advisor_mode)
    return with_advisor(decision, command, es, advisor, intent)
