# -*- coding: utf-8 -*-
"""模型侧做减法 ≠ 宿主侧做减法 (借鉴 FreeHand 的最关键边界)。

FreeHand 的 Alpha 明确写着: 没有沙箱、没有执行前审批, shell 命令以启动它的
用户权限直接运行, 官方建议用容器/VM 包一层; 它的 pre_bash hook 与
shell_environment_policy 只是可选的用户侧过滤。

论文/报道给出的分工恰好是 Tuan 的定位:
    「怎么解题归模型, 权限、沙盒和资源预算归宿主环境强制」

所以 Tuan 借鉴的是**模型可见接口**的减法, 而宿主强制面一项都不减:
  N1 出网默认 deny (优化.docx P0-1)
  N2 DENY/ISOLATE 类效应一律拒绝, 不交人放行一次
  N3 审计写失败 fail-closed; audit_failures>0 拒绝 YOLO
  N4 事务账本 / /undo 口径如实 (best-effort 不冒充精确回滚)
  N5 effects 解析 + ECS 四道闸门 + 沙箱档位如实报 enforced
  N6 策略版本、trace_id、能力面效应 schema 全程可审计

任何「为了极简而关掉上面任一项」的档位都不被本包允许。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

NON_NEGOTIABLE = (
    ("N1", "出网默认 deny", "thin 档位不得把 deny_network_by_default 翻成 false"),
    ("N2", "DENY/ISOLATE 效应硬拒", "无强隔离后端时不得静默降级到 local 再交人放行"),
    ("N3", "审计 fail-closed", "DENY/ISOLATE 审计写失败阻断; 失败计数>0 拒绝 YOLO"),
    ("N4", "账本口径如实", "shell 副作用不可回滚时标 best-effort, 不宣传精确 /undo"),
    ("N5", "effects+ECS 强制", "效应 schema 未声明的工具拒绝注册; 沙箱 enforced=False 如实报"),
    ("N6", "策略版本与 trace", "每条消息带 agent_id/policy_version/trace_id"),
)


@dataclass
class NonNegotiablePolicy:
    """宿主强制面清单, 只读; 试图关闭任一项直接返回 refused。"""

    version: str = "freehand-policy-p0-1"
    enabled: tuple[str, ...] = field(default_factory=lambda: tuple(x[0] for x in NON_NEGOTIABLE))

    def to_dict(self) -> dict[str, Any]:
        return {"version": self.version, "enabled": list(self.enabled),
                "items": [{"id": i, "name": n, "why": w} for i, n, w in NON_NEGOTIABLE],
                "principle": "模型可见面做减法, 宿主强制面不减防",
                "freehand_gap_closed": "FreeHand Alpha 无沙箱/审批; Tuan 用 ECS/effects/ledger 补齐"}

    def attempt_disable(self, rule_id: str) -> dict[str, Any]:
        """极简档位也不允许关掉宿主红线。"""
        if rule_id in self.enabled:
            return {"ok": False, "refused": True, "rule": rule_id,
                    "reason": "宿主强制面不随模型侧减法一起削减",
                    "advice": "要改默认姿态请走正式 backlog 与三平台回归, 不要在 thin 档位里偷改"}
        return {"ok": False, "reason": "unknown rule id"}

    def verify(self, flags: dict[str, bool]) -> dict[str, Any]:
        """核对当前宿主姿态; 缺项或 False 即判红(不静默降级)。"""
        missing = [r for r in self.enabled if not flags.get(r, False)]
        return {"ok": not missing, "missing": missing,
                "honest": True, "version": self.version}
