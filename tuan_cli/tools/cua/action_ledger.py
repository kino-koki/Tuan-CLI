# -*- coding: utf-8 -*-
"""动作账本与影响半径回顾：把「实际执行过的命令」变成可审计的风险账本。

上游 Tuan-CLI 的 blast-radius preview 是**事前**预览；本模块不冒充它——
`scope` 明确为 ``post_hoc_action_ledger``，做的是事后回顾：从
`agent.history` 的 `HandleResult.commands`（v22 起全路径完整）导出命令，
用**与实际安全闸门同源**的 `PolicyEngine.assess` 做风险分类，并与
`RuntimeReport.trace` 逐项交叉校验，防止账本与真实执行链脱节。

用途：CI 断言、人工复核、动作回放输入、MCP/ACP 导出。不产生任何动作，
不改变任何判定，只读 agent 已有事实。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from .protocol import Command

SCOPE = "post_hoc_action_ledger"

@dataclass
class ActionEntry:
    seq: int = 0
    handle_index: int = 0
    path: str = ""
    line: str = ""
    risk: str = "none"
    reasons: tuple = ()
    reversible: bool = True
    requires_confirm: bool = False
    injection: bool = False
    trace_ok: Optional[bool] = None
    trace_skipped: Optional[bool] = None
    consistent: bool = True

    def to_dict(self) -> dict:
        return {"seq": self.seq, "handle_index": self.handle_index,
                "path": self.path, "line": self.line, "risk": self.risk,
                "reasons": list(self.reasons), "reversible": self.reversible,
                "requires_confirm": self.requires_confirm,
                "injection": self.injection, "trace_ok": self.trace_ok,
                "trace_skipped": self.trace_skipped,
                "consistent": self.consistent}

@dataclass
class LedgerReport:
    scope: str = SCOPE
    handles: int = 0
    actions: int = 0
    by_risk: dict = field(default_factory=dict)
    by_path: dict = field(default_factory=dict)
    injections: int = 0
    confirmations: int = 0
    irreversible: int = 0
    consistency_violations: list = field(default_factory=list)
    entries: list[dict] = field(default_factory=list)
    note: str = ("事后回顾（非事前 blast-radius preview）；风险判定与运行时"
                 "安全闸门共用 PolicyEngine，命令来源为 HandleResult.commands，"
                 "并与 RuntimeReport.trace 交叉校验")

    def to_dict(self) -> dict:
        return {"scope": self.scope, "handles": self.handles,
                "actions": self.actions, "by_risk": self.by_risk,
                "by_path": self.by_path, "injections": self.injections,
                "confirmations": self.confirmations,
                "irreversible": self.irreversible,
                "consistency_violations": self.consistency_violations,
                "entries": self.entries, "note": self.note}

class ActionLedger:
    """只读 agent 事实的动作账本。"""
    def __init__(self, agent: Any, policy: Any = None) -> None:
        self.agent = agent
        # v70: policy 经 fallback 保证非 None, 显式 Any 承接第三方策略对象。
        self.policy: Any = policy or getattr(getattr(agent, "gate", None), "policy", None)
        if self.policy is None:
            from .policy import PolicyEngine
            self.policy = PolicyEngine()

    @staticmethod
    def _trace_map(rep: Any) -> dict[str, list[dict[str, Any]]]:
        """cmd -> trace 项；同名命令出现多次时保留列表做多重集比对。

        v70: 旧注解写成 dict[str, dict] 与真实形状 (值是 trace 项列表)
        不符, 导致返回处 return-value 与消费处 assignment 连锁误报。
        """
        out: dict[str, list[dict[str, Any]]] = {}
        for t in (getattr(rep, "trace", None) or []):
            line = str(t.get("cmd", ""))
            out.setdefault(line, []).append(t)
        return out

    def collect(self) -> LedgerReport:
        rep_out = LedgerReport()
        history = list(getattr(self.agent, "history", []) or [])
        rep_out.handles = len(history)
        seq = 0
        for hi, hr in enumerate(history):
            r = getattr(hr, "report", None)
            cmds = list(getattr(hr, "commands", []) or [])
            lines = [c.to_line() if isinstance(c, Command) else str(c) for c in cmds]
            tmap = self._trace_map(r)
            trace_lines = [str(t.get("cmd", "")) for t in (getattr(r, "trace", None) or [])]
            if sorted(lines) != sorted(trace_lines):
                rep_out.consistency_violations.append({
                    "handle_index": hi, "path": getattr(hr, "path", ""),
                    "commands": lines, "trace": trace_lines})
            path = getattr(hr, "path", "")
            rep_out.by_path[path] = rep_out.by_path.get(path, 0) + 1
            for c in cmds:
                seq += 1
                cmd = c if isinstance(c, Command) else None
                a = self.policy.assess(cmd)
                line = cmd.to_line() if cmd is not None else str(c)
                # v70: tmap 值形状显式化 (元素为 trace dict)。
                trace_items: list[dict[str, Any]] = tmap.get(line) or []
                t0 = trace_items[0] if trace_items else {}
                if trace_items: trace_items.pop(0)
                risk = a.risk.value if hasattr(a.risk, "value") else str(a.risk)
                e = ActionEntry(
                    seq=seq, handle_index=hi, path=path, line=line,
                    risk=risk, reasons=tuple(a.reasons),
                    reversible=bool(a.reversible),
                    requires_confirm=bool(a.requires_confirm),
                    injection=bool(a.injection),
                    trace_ok=t0.get("ok") if t0 else None,
                    trace_skipped=t0.get("skipped") if t0 else None,
                    consistent=bool(t0) or line in trace_lines)
                rep_out.by_risk[risk] = rep_out.by_risk.get(risk, 0) + 1
                if e.injection: rep_out.injections += 1
                if e.requires_confirm: rep_out.confirmations += 1
                if not e.reversible: rep_out.irreversible += 1
                rep_out.entries.append(e.to_dict())
        rep_out.actions = seq
        return rep_out

    def report(self) -> dict: return self.collect().to_dict()

    def to_json(self) -> str:
        return json.dumps(self.collect().to_dict(), ensure_ascii=False, indent=2)

    def by_risk(self, risk: str) -> list[dict]:
        return [e for e in self.collect().entries if e["risk"] == risk]
