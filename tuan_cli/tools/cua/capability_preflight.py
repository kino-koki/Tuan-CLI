# -*- coding: utf-8 -*-
"""开工前可行性契约：这条任务在当前后端上，到底有没有可能被证实？

这是 CUA 里几乎没人做成闭环的一层。已有 ``effort_ledger`` 是**事后**
归因（跑了 10 步才发现白点），``evidence_fusion`` 管的是单轮观测里
"几个通道互相印证"，但都没回答开工前那个最省钱的问题：

> 目标契约里写了一条 ``ocr_contains``，而当前 perception 压根没有
> OCR 后端 —— 那这条判据**永远不可能**被证实，跑再多动作都是徒劳。

本模块把"任务需要的能力"与"后端实际具备的能力"做**只读对账**，
不猜语义、不改配置、不重放：

- ``REQUIRED_BY_KIND`` 把每条 ``Criterion`` 映射到所需原子能力；
- 能力集合从 ``Perception`` / ``Runtime`` 的**真实可调用后端**探测
  （capture / ax_provider / ocr_provider / backend），不是读配置口号；
- 输出 ``ready / degraded / impossible`` 与逐条 ``Criterion`` 的
  ``verifiable`` 判定、具体缺项与**可执行的补法**；
- ``impossible`` 时建议不产生任何动作（fail-closed 预检），避免把
  注定失败的轨迹写进证据链。

诚实边界：能力齐备**不保证**任务能做成，只保证"完成条件在物理上
可被观测证实"；这是必要条件而非充分条件，advisory 明说。

用法::

    p = CapabilityPreflight()
    rep = p.check(agent, criteria)
    rep["status"], rep["missing"], rep["advice"]
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .task_contract import Criterion

#: 判据 → 证实它所需的原子能力（单一真源，不猜任务语义）
REQUIRED_BY_KIND: dict[str, tuple[str, ...]] = {
    "ocr_contains": ("ocr",),
    "ax_contains": ("ax_tree",),
    "ax_count_min": ("ax_tree",),
    "frame_changed": ("frame",),
    "command_executed": ("executor",),
}

#: 能力 → 探测方法说明 + 可执行补法（人/上层据此决策）
REMEDIES: dict[str, str] = {
    "ocr": "接入 OCR 后端 (perception.ocr_provider)，或把完成条件改用"
           " ax_contains / command_executed 并显式说明口径",
    "ax_tree": "接入无障碍树/DOM 后端 (perception.ax_provider)，或改用"
               " ocr_contains / frame_changed",
    "frame": "接入帧采集 (perception.capture)，否则无法证明任何画面变化",
    "executor": "提供可执行后端 (agent.executor.backend / ax_click)，"
                "否则命令回执类判据不会成立",
}

_STATUSES = ("ready", "degraded", "impossible")


@dataclass(frozen=True)
class CapabilityReport:
    status: str = "ready"
    available: tuple[str, ...] = ()
    required: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    criteria: tuple[dict[str, Any], ...] = ()
    advice: str = ""
    note: str = ""
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "available": list(self.available),
                "required": list(self.required), "missing": list(self.missing),
                "criteria": [dict(x) for x in self.criteria],
                "advice": self.advice, "note": self.note,
                "digest": self.digest,
                "abort_recommended": self.status == "impossible"}


def probe_available(agent: Any) -> tuple[str, ...]:
    """只读探测真实后端；配置口号与 hasattr 都不算数。"""
    avail: list[str] = []
    perception = getattr(agent, "perception", None)
    if perception is not None:
        if getattr(perception, "capture", None) is not None:
            avail.append("frame")
        if getattr(perception, "ocr_provider", None) is not None:
            avail.append("ocr")
        if getattr(perception, "ax_provider", None) is not None:
            avail.append("ax_tree")
    executor = getattr(agent, "executor", None)
    if executor is not None and (
            getattr(executor, "backend", None) is not None
            or getattr(executor, "ax_click", None) is not None
            or str(getattr(executor, "mode", "")) not in ("", "dry-run")):
        # 注: dry-run 仍可产生命令回执，但按设计跳过真实副作用。
        # 只要有 executor 对象就允许 command_executed 判据，
        # skipped_modes 由其它层如实标注。
        avail.append("executor")
    return tuple(avail)


class CapabilityPreflight:
    """开工前能力对账；无状态、确定性、无网络、不改运行时。"""
    name = "capability_preflight"

    def __init__(self, bus: Any = None) -> None:
        self.bus = bus
        self.stats = {"checks": 0, "ready": 0, "degraded": 0,
                      "impossible": 0, "aborts": 0}

    def check(self, agent: Any, criteria: list[Criterion]) -> CapabilityReport:
        """把契约判据与真实后端能力对账。"""
        import hashlib
        available = probe_available(agent)
        req: list[str] = []
        rows: list[dict[str, Any]] = []
        for c in criteria:
            needs = tuple(REQUIRED_BY_KIND.get(c.kind, ()))
            for n in needs:
                if n not in req:
                    req.append(n)
            missing = tuple(n for n in needs if n not in available)
            rows.append({"key": c.key or "%s:%s" % (c.kind, c.value),
                         "kind": c.kind, "needs": list(needs),
                         "missing": list(missing),
                         "verifiable": not missing})
        required = tuple(req)
        missing = tuple(n for n in required if n not in available)
        # 未知判据类型：无法证明可证实，但不能假装"有能力"；如实 degraded
        unknown = [r["kind"] for r in rows if not r["needs"]]
        if missing:
            status = "impossible"
        elif unknown:
            status = "degraded"
        else:
            status = "ready"
        advice_bits = ["缺 %s：%s" % (n, REMEDIES.get(n, "请显式提供该后端"))
                       for n in missing]
        advice = ("；".join(advice_bits) if advice_bits else
                  "完成条件所需能力齐备，可以开工")
        if status == "impossible":
            advice += "。建议不产生任何动作：这些判据在物理上永不可能被证实"
        note = ("能力齐备只保证完成条件可被观测证实，不保证任务一定做成；"
                "这是必要条件非充分条件")
        body = {"status": status, "available": list(available),
                "required": list(required), "missing": list(missing),
                "criteria": rows}
        digest = hashlib.sha256(json.dumps(
            body, ensure_ascii=False, sort_keys=True,
            separators=(",", ":")).encode("utf-8")).hexdigest()[:16]
        rep = CapabilityReport(status, available, required, missing,
                               tuple(rows), advice, note, digest)
        self.stats["checks"] += 1
        self.stats[status] = self.stats.get(status, 0) + 1
        if status == "impossible":
            self.stats["aborts"] += 1
        return rep

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "required_by_kind": {k: list(v)
                                     for k, v in REQUIRED_BY_KIND.items()},
                "remedies": dict(REMEDIES)}
