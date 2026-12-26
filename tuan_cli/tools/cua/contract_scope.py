# -*- coding: utf-8 -*-
"""契约作用域：别拿上一个目标的完成条件，判这一轮目标达成。

一个隐蔽但真实的失败：`set_contract()` 之后 `ProgressLedger` 会一直
挂在 `ExperienceLoop` 上，直到被显式替换。同一个 agent 连着处理**不同
目标**时，旧契约的 `ocr_contains` 判据仍会被新目标的屏幕证据"证实"
—— 于是第二个任务刚开跑就被判 achieved，用的是第一个任务的尺子。
v81 的 `resume_integrity` 看的是**检查点落点 ↔ 当前运行时**，看的是
契约指纹有没有变，不看"这份契约本来是为哪个目标立的"。

本模块把契约与其**落点目标/epoch**绑定，做只读对账：

- `ContractScope.bind(goal, epoch, criteria_digest)` 落点记录；
- `assess(goal, epoch, criteria_digest)` 逐项比对，输出
  `bound / unbound / mismatch` 与可复核 `reason`；
  目标文本变了或契约判据被换掉都属**不同作用域**；
  epoch 提升属插话后的预期变化，只记不判红。
- `mismatch` 时由 `ProgressLedger.note(scope_mismatch=...)` 阻断屏幕类
  判据（命令回执类不受影响），链上独立留 `scope_mismatch` /
  `scope_blocks`，结果卡给"重新编译/绑定契约"的具体动作。
- 不启用绑定时（直接 `set_contract`）行为逐字不变；
  `auto_contract=True` 每轮重编译会自然刷新作用域。

诚实边界：按**字面目标指纹**比对，不做语义相似度判断 —— 表述不同但
同一件事会判 mismatch 并请你重新编译，这是保守而非误判的伪装；
只观测/判定/建议，不改命令轨迹与闸门。

用法::

    scope = ContractScope()
    scope.bind("导出报表", 0, "a1b2c3")
    v = scope.assess("改成点取消", 0, "a1b2c3")
    v.status, v.reason
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

_STATES = ("unbound", "bound", "mismatch")


def _fp(goal: str, epoch: int, criteria_digest: str) -> str:
    raw = json.dumps({"goal": str(goal or ""), "epoch": int(epoch),
                      "criteria_digest": str(criteria_digest or "")},
                     ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def criteria_digest(criteria: Any) -> str:
    """判据清单的稳定摘要 (只读, 与顺序无关的 key 集合)。"""
    keys = sorted(str(getattr(c, "key", "")) for c in (criteria or []))
    raw = json.dumps(keys, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


@dataclass(frozen=True)
class ScopeVerdict:
    status: str = "unbound"
    bound_goal: str = ""
    current_goal: str = ""
    bound_epoch: int = 0
    current_epoch: int = 0
    criteria_changed: bool = False
    reason: str = ""
    digest: str = ""
    remedy: str = ""
    epoch_advanced: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "bound_goal": self.bound_goal,
                "current_goal": self.current_goal,
                "bound_epoch": self.bound_epoch,
                "current_epoch": self.current_epoch,
                "criteria_changed": self.criteria_changed,
                "reason": self.reason, "digest": self.digest,
                "remedy": self.remedy,
                "epoch_advanced": self.epoch_advanced,
                "blocks_confirmation": self.status == "mismatch",
                "note": "按字面目标指纹比对, 不做语义相似度判断"}


class ContractScope:
    """契约落点作用域；只读对账, 不自动清除契约。"""
    name = "contract_scope"

    def __init__(self, bus: Any = None) -> None:
        self.bus = bus
        self.bound_goal: str | None = None
        self.bound_epoch: int | None = None
        self.criteria_digest: str = ""
        self.verdicts: list[ScopeVerdict] = []
        self.stats = {"binds": 0, "assessments": 0, "bound": 0,
                      "unbound": 0, "mismatch": 0}

    def bind(self, goal: str, epoch: int, criteria_digest: str) -> ScopeVerdict:
        """显式绑定（auto_contract / compile_and_set 走这里）。"""
        self.bound_goal = str(goal or "")
        self.bound_epoch = int(epoch)
        self.criteria_digest = str(criteria_digest or "")
        self.stats["binds"] += 1
        v = ScopeVerdict("bound", self.bound_goal, self.bound_goal,
                         self.bound_epoch, self.bound_epoch, False,
                         "契约已绑定到落点目标与 epoch",
                         _fp(self.bound_goal, self.bound_epoch,
                             self.criteria_digest), "")
        self._push(v)
        return v

    def _push(self, v: ScopeVerdict) -> None:
        self.verdicts.append(v)
        self.verdicts = self.verdicts[-64:]

    def assess(self, goal: str, epoch: int,
               criteria_digest: str) -> ScopeVerdict:
        """当前目标 ↔ 落点对账（纯只读, 不改绑定）。"""
        self.stats["assessments"] += 1
        cur = str(goal or "")
        ep = int(epoch)
        digest = str(criteria_digest or "")
        if self.bound_goal is None:
            v = ScopeVerdict("unbound", "", cur, 0, ep, False,
                             "契约未绑定落点目标 (直接 set_contract), "
                             "不做作用域判定", _fp("", ep, digest), "")
            self._push(v)
            self.stats["unbound"] += 1
            return v
        changed = digest != self.criteria_digest
        goal_changed = cur != self.bound_goal
        advanced = ep > (self.bound_epoch or 0)
        reasons: list[str] = []
        if goal_changed:
            reasons.append("当前目标 %r 与契约落点目标 %r 不同"
                           % (cur, self.bound_goal))
        if changed:
            reasons.append("契约判据指纹已变化 (落点 %s → 当前 %s)"
                           % (self.criteria_digest, digest))
        if advanced:
            reasons.append("epoch %d → %d (插话/override 后属预期, 不单独判红)"
                           % (self.bound_epoch or 0, ep))
        if goal_changed or changed:
            status = "mismatch"
            remedy = ("重新编译或显式绑定当前目标的完成契约 "
                      "(handle(auto_contract=True) 或 set_contract 新判据), "
                      "旧目标的尺子不得判本轮达成")
        else:
            status = "bound"
            remedy = ""
        reason = "；".join(reasons) if reasons else "落点目标与判据一致"
        v = ScopeVerdict(status, self.bound_goal, cur,
                         self.bound_epoch or 0, ep, changed, reason,
                         _fp(cur, ep, digest), remedy, advanced)
        self._push(v)
        self.stats[status] = self.stats.get(status, 0) + 1
        return v

    @property
    def status(self) -> str:
        return self.verdicts[-1].status if self.verdicts else "unbound"

    @property
    def mismatch(self) -> bool:
        return self.status == "mismatch"

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status,
                "mismatch": self.mismatch,
                "bound_goal": self.bound_goal,
                "bound_epoch": self.bound_epoch,
                "criteria_digest": self.criteria_digest,
                "stats": dict(self.stats),
                "last": self.verdicts[-1].to_dict()
                if self.verdicts else None}
