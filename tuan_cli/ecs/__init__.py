# -*- coding: utf-8 -*-
"""效应契约沙箱 (Effect Contract Sandbox, ECS)。

把沙箱从「执行边界」升级为「契约系统」: 模型提交效应合同,
预算约束累计伤害, 内核按合同派生最紧规则, 执行后按合同验收,
破坏性操作被改写成可逆形式, 污点数据永远无权授权。

六平面: 能力 / 效应 / 预算 / 执行 / 证明 / 恢复, 污点控制横切所有平面。
定位: 控制平面, 隔离仍由 OS 沙箱/微虚机执行 —— 两者叠加, 不是替代。

默认「观察模式」一个版本再切强制; 本包为 opt-in, 不改变任何既有裁决路径。
"""
from __future__ import annotations

from .contracts import (BUDGET_DIMS, DEFAULT_BUDGET, POLICY_VERSION, Budget,
                        Certificate, ECSVerdict, Effect, EffectManifest,
                        ProofVerdict, Rewrite, Verdict)
from .engine import ECS
from .planes import (BudgetPlane, CapabilityBroker, EffectPlane, ExecutionPlane,
                     ProofPlane, RecoveryPlane, TaintPlane)

__all__ = ["ECS", "ECSVerdict", "Verdict", "Effect", "EffectManifest", "Budget",
           "Certificate", "ProofVerdict", "Rewrite", "POLICY_VERSION",
           "BUDGET_DIMS", "DEFAULT_BUDGET", "CapabilityBroker", "EffectPlane",
           "BudgetPlane", "ExecutionPlane", "ProofPlane", "RecoveryPlane",
           "TaintPlane"]
