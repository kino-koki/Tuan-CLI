"""合并: 多条判据之间「只升不降」。

* 红线层 (堵) 与效应层 (策) 是并列判据, 最终取二者较严者;
* 旁听者 (advisor) 只能把 allow 抬到 ask, 不能把 deny 抬成 allow;
* 硬红线的 deny 是地板, 任何来源都不能穿过它。
"""

from __future__ import annotations

import logging

from .advisor import Advisor
from .model import Decision, EffectSet, Severity

log = logging.getLogger(__name__)


def fuse_legacy(legacy: Severity, decision: Decision, rule: str = "E-LEGACY") -> Decision:
    """把旧判据 (红线/白名单/确认级别) 的严格度并进效应裁决。"""
    if legacy > decision.severity:
        decision.severity = legacy
        decision.reasons.append((rule, f"传统判据要求 {legacy.label}"))
    return decision


def with_advisor(
    decision: Decision,
    command: str,
    effects: EffectSet,
    advisor: Advisor | None,
    intent: str = "",
) -> Decision:
    """旁听者只有收紧权。异常一律忽略 (不放松、不打断)。"""
    if advisor is None:
        return decision
    try:
        verdict = advisor.review(command, effects, decision, intent)
    except Exception as exc:  # noqa: BLE001 - 旁听者绝不能掀翻主链路
        log.warning("效应层旁听者异常, 已忽略 (不放松判定): %s", exc)
        return decision
    if verdict is None:
        return decision
    severity, note = verdict
    decision.advisor_note = f"{advisor.name}: {note}"
    # 关键: 只接受「更严」的结论。返回 ALLOW 的旁听者等于没说话。
    if severity > decision.severity:
        decision.severity = severity
        decision.reasons.append((f"E-ADVISOR[{advisor.name}]", note))
    elif severity < decision.severity:
        log.debug("旁听者试图放松判定 (%s -> %s), 已拒绝",
                  decision.severity.label, severity.label)
    return decision


def strictest(*severities: Severity) -> Severity:
    return max(severities) if severities else Severity.ALLOW
