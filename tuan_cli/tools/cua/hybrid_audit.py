# -*- coding: utf-8 -*-
"""混合链路审计：把「为什么走哪条路」变成可导出、可查询的时间线证据。

对齐上游 Tuan-CLI 的「中断不等于安全」口径：审计不只记动作，也记
**能力判定、降级、拒绝与图像出口状态**。每条记录自带 mode / 时间 /
原因，可导出 JSON 或 JSONL 行，便于 CI 与人工复核。

本层只读 harness 自身状态，不读取也不复现任何模型内部机制。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

@dataclass
class AuditEvent:
    ts: float
    kind: str
    mode: str
    reason: str = ""
    detail: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"ts": self.ts, "time": time.strftime("%Y-%m-%dT%H:%M:%S",
                time.localtime(self.ts)), "kind": self.kind, "mode": self.mode,
                "reason": self.reason, "detail": self.detail}

class HybridAudit:
    """聚合 hybrid 控制器、策略、定位器、总线审计与门禁导出。"""
    def __init__(self, agent: Any) -> None:
        self.agent = agent
        self.events: list[AuditEvent] = []
        self.stats = {"exports": 0, "records": 0}

    def _hybrid(self):
        return getattr(self.agent, "hybrid", None)

    def collect(self) -> list[AuditEvent]:
        h = self._hybrid()
        out: list[AuditEvent] = []
        if h is not None:
            for e in h.events:
                out.append(AuditEvent(
                    float(e.get("ts", time.time())), str(e.get("kind", "hybrid_event")),
                    str(e.get("mode", h.mode)), str(e.get("reason", "")),
                    {k: v for k, v in e.items()
                     if k not in ("kind", "mode", "reason", "ts", "seq")}))
            leaks = h.image_exits()
            out.append(AuditEvent(time.time(), "image_exit_scan", h.mode,
                                  "clean" if leaks.clean else "violation",
                                  leaks.to_dict()))
            pol = h.policy
            out.append(AuditEvent(time.time(), "runtime_budget", h.mode,
                                  "exhausted" if pol.budget.exhausted else "ok",
                                  pol.report()["budget"]))
            vb = getattr(h, "vision_bridge", None)
            if vb is not None and vb.stats.get("tasks"):
                out.append(AuditEvent(time.time(), "vision_bridge_state", h.mode,
                                      "frames_sent", vb.report()))
        # 安全闸门既有导出并入（动作级证据）
        try:
            for e in self.agent.audit():
                out.append(AuditEvent(time.time(), "gate_action", "harness",
                                      str(e.get("reason", "")), e))
        except Exception as ex:
            from . import diag
            diag.record("hybrid_audit.gate_export", ex)
        out.sort(key=lambda x: x.ts)
        self.events = out
        self.stats["records"] = len(out)
        return out

    def query(self, kind: str = "", mode: str = "") -> list[dict]:
        # 审计查询默认取最新快照，不返回挂接时的陈旧时间线
        rows = [e.to_dict() for e in self.collect()]
        if kind: rows = [r for r in rows if r["kind"] == kind]
        if mode: rows = [r for r in rows if r["mode"] == mode]
        return rows

    def summary(self) -> dict:
        rows = [e.to_dict() for e in self.collect()]
        by_kind: dict[str, int] = {}
        for r in rows: by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
        h = self._hybrid()
        return {"records": len(rows), "by_kind": by_kind,
                "mode": h.mode if h else None,
                "image_exits_clean": bool(h and h.image_exits().clean),
                "hybrid_stats": h.stats if h else {},
                "degrade_reasons": sorted({r["reason"] for r in rows
                                           if r["reason"]}),
                "vision_tasks": int((h.stats.get("vision_tasks", 0)
                                     if h else 0)),
                "budget_downgrades": int((h.stats.get("budget_downgrades", 0)
                                          if h else 0))}

    def to_json(self, indent: int = 2) -> str:
        self.stats["exports"] += 1
        return json.dumps({"summary": self.summary(),
                           "events": [e.to_dict() for e in self.events]},
                          ensure_ascii=False, indent=indent)

    def to_jsonl(self) -> str:
        self.stats["exports"] += 1
        self.collect()
        return "\n".join(json.dumps(e.to_dict(), ensure_ascii=False)
                         for e in self.events)

def audit_agent(agent: Any) -> HybridAudit:
    """取（或创建）挂在 agent 上的审计器并刷新一次采集。"""
    a = getattr(agent, "hybrid_audit", None)
    if a is None:
        a = HybridAudit(agent)
        agent.hybrid_audit = a
    a.collect()
    return a
