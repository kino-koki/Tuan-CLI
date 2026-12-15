# -*- coding: utf-8 -*-
"""交付收口层 (opt-in): 把每轮反复列为「下一步按价值排序」的 P0 三件事
推进到**可执行装置 + 可判红门禁**, 但不冒充已修默认姿态。

三块:
  undo_scope.py    /undo 口径对齐: shell 副作用快照/差分/真实回滚 + U1-U7 边界
  tool_catalog.py  真实工具清单 tiering: AST 读源码工具名 -> 显式 effect schema
                   -> org.ToolTiering 四级矩阵 + effects.parse 交叉核对
  release_gate.py  交付就绪门禁: 三项状态代码生成, 证据不足却宣称 resolved -> refused

不改 config.schema.json 默认值、README 首页网络口径、core/ledger.py、
modes/*、core/*、workflow/*; main 与上轮分支都不动默认姿态。
三条最值钱资产(API 契约快照 / README 数字机器生成+CI 校验 / 十语种 key 零漂移)未触碰。
"""
from __future__ import annotations

import os
from typing import Any

from .undo_scope import (ShellUndoLedger, UndoScopeGate, UndoEntry, Snapshot,
                         take_snapshot, BOUNDARY_RULES, MAX_SNAPSHOT_BYTES, doctor as undo_doctor)
from .tool_catalog import RealToolCatalog, scan_real_tools, RISK_TO_EFFECTS, doctor as catalog_doctor
from .release_gate import DeliveryGate, P0_ITEMS

POLICY_VERSION = "completion-p0-1"


class Completion:
    def __init__(self, workspace: str | None = None) -> None:
        import tempfile
        self.workspace = workspace or tempfile.mkdtemp(prefix="completion-ws-")
        os.makedirs(self.workspace, exist_ok=True)
        self.undo = ShellUndoLedger(self.workspace)
        self.catalog = RealToolCatalog()
        self.gate = DeliveryGate()

    def doctor(self) -> dict[str, Any]:
        return {
            "policy_version": POLICY_VERSION,
            "scope": "P0 三件事 -> 可执行装置与门禁; 不改默认姿态",
            "undo": undo_doctor(self.workspace),
            "catalog": self.catalog.doctor(),
            "gate": self.gate.doctor(),
            "unchanged_assets": ["API 契约快照", "README 数字机器生成+CI 校验",
                                 "十语种 key 零漂移门禁"],
            "honest_boundary": (
                "/undo 只推进到 shell 副作用可观测/可回滚与 best-effort 判红, "
                "未接生产执行链、未改 core/ledger.py; "
                "工具清单扫描的是有真实基线风险声明的工具名(数量现场读出), 不是全量 375 工具面; "
                "三平台仍只有装置自检, darwin/win32 真实测量与外部语料未做; "
                "默认出网姿态保持 open, 发版门禁按预期拒绝; "
                "Office 全格式覆盖、原生适配器接运行时、375 工具逐一打标仍属后续"),
        }


def build_completion(**kwargs: Any) -> Completion:
    return Completion(**kwargs)


__all__ = ["Completion", "build_completion", "ShellUndoLedger", "UndoScopeGate",
           "UndoEntry", "Snapshot", "RealToolCatalog", "DeliveryGate",
           "scan_real_tools", "take_snapshot", "RISK_TO_EFFECTS",
           "BOUNDARY_RULES", "MAX_SNAPSHOT_BYTES", "P0_ITEMS", "POLICY_VERSION"]
