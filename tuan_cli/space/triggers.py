# -*- coding: utf-8 -*-
"""事件驱动自动任务(方案 C): 订阅事件 + 配置规则, 触发 ≠ 决定。

* trigger registry: cron / webhook / file_watch / mention / approval
* 规则用极简 YAML/JSON DSL: when / then / with / limits(不引第三方依赖)
* 幂等键: kind + event_id, 重复投递只执行一次(UNIQUE 约束 + 状态机)
* 触发后先产出「计划 + 待确认项」, 高风险走人工 gate
* 后果判定**复用现有效应层**(effects.parse / ECS), 不另开一套审批

文档警告: 这是「主动干活」最容易被滥用成「自动闯祸」的地方, 所以 gate
不是可选项, 且每次执行记录含触发原因与规则版本。
"""
from __future__ import annotations

import json
import time
from typing import Any, Iterable

from .schema import SpaceDB

try:                                     # 复用现有效应层做后果判定
    from tuan_cli.effects.parse import analyze as _analyze
    _HAS_EFFECTS = True
except Exception:                        # pragma: no cover
    _HAS_EFFECTS = False

KINDS = ("cron", "webhook", "file_watch", "mention", "approval")
RULE_VERSION = "trigger-p0-1"


def _effect_risk(command: str) -> tuple[str, list[str]]:
    """返回 (risk, effects)。拿不准一律 high。"""
    if not command:
        return "low", []
    if _HAS_EFFECTS:
        try:
            es = _analyze(command)
            kinds = sorted({getattr(e.kind, "value", str(e.kind)) for e in es.effects})
            if getattr(es, "opaque", False) or getattr(es, "unparsed", False):
                return "high", kinds
            if any(k in kinds for k in ("delete", "persist")) or "net" in kinds:
                return "high", kinds
            if "write" in kinds:
                return "medium", kinds
            return "low", kinds
        except Exception:
            return "high", []
    low = command.lower()
    return ("high", ["fallback"]) if any(
        x in low for x in ("rm ", "curl", "wget", "push", "install", "| sh")) else ("low", [])


class TriggerRegistry:
    def __init__(self, db: SpaceDB, space_id: str) -> None:
        self.db, self.sid = db, space_id

    def register(self, trigger_id: str, kind: str, rule: dict[str, Any]) -> bool:
        if kind not in KINDS:
            return False
        if not all(k in rule for k in ("when", "then")):
            return False
        with self.db.tx():
            self.db.c.execute(
                "INSERT OR REPLACE INTO trigger(id,space_id,kind,rule,enabled,version,created) "
                "VALUES(?,?,?,?,1,?,?)",
                (trigger_id, self.sid, kind, json.dumps(rule, ensure_ascii=False),
                 RULE_VERSION, time.time()))
            self.db.emit(self.sid, "trigger.registered",
                         {"id": trigger_id, "kind": kind, "version": RULE_VERSION})
        return True

    def fire(self, trigger_id: str, kind: str, event_id: str,
             reason: str = "") -> dict[str, Any]:
        """投递一次事件。同名事件重复投递只跑一次; 先产计划+待确认项。"""
        t = self.db.one("SELECT * FROM trigger WHERE id=? AND space_id=?", (trigger_id, self.sid))
        if not t or not t["enabled"] or t["kind"] != kind:
            return {"ok": False, "reason": "trigger missing/disabled/kind mismatch"}
        idem = "%s:%s" % (kind, event_id)
        existing = self.db.one("SELECT * FROM trigger_fire WHERE idem_key=?", (idem,))
        if existing:
            return {"ok": True, "duplicate": True, "state": existing["state"],
                    "reason": "幂等键命中, 重复投递只执行一次"}
        rule = json.loads(t["rule"])
        when_ok = self._matches(rule.get("when", {}), reason)
        cmd = str(rule.get("then", {}).get("command", ""))
        risk, effects = _effect_risk(cmd)
        limits = rule.get("limits", {}) or {}
        gate = (risk == "high" or bool(rule.get("with", {}).get("require_approval"))
                or bool(limits.get("require_approval")))
        plan = {"command": cmd, "effects": effects, "risk": risk,
                "limits": limits, "pending_confirm": gate,
                "rule_version": RULE_VERSION,
                "effect_layer": "tuan_cli.effects.parse" if _HAS_EFFECTS else "fallback"}
        state = "waiting_human" if gate else ("planned" if when_ok else "skipped")
        fid = self.db.uid("fire-")
        with self.db.tx():
            self.db.c.execute(
                "INSERT INTO trigger_fire(id,space_id,trigger_id,idem_key,state,"
                "rule_version,reason,plan,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (fid, self.sid, trigger_id, idem, state, RULE_VERSION,
                 reason or kind, json.dumps(plan, ensure_ascii=False), time.time()))
            self.db.emit(self.sid, "trigger.fired",
                         {"id": fid, "trigger": trigger_id, "reason": reason or kind,
                          "risk": risk, "state": state, "rule_version": RULE_VERSION})
        return {"ok": True, "duplicate": False, "fire_id": fid, "state": state,
                "plan": plan, "rule_version": RULE_VERSION,
                "trigger_reason": reason or kind}

    def _matches(self, when: dict[str, Any], reason: str) -> bool:
        """极简 when 语义: contains / equals / any。"""
        if not when:
            return True
        if "contains" in when and when["contains"] not in reason:
            return False
        if "equals" in when and when["equals"] != reason:
            return False
        if "any" in when:
            return any(x in reason for x in when["any"])
        return True

    def confirm(self, fire_id: str, by: str = "human") -> dict[str, Any]:
        """人点头后才允许执行(触发 ≠ 决定)。"""
        r = self.db.one("SELECT * FROM trigger_fire WHERE id=?", (fire_id,))
        if not r or r["state"] != "waiting_human":
            return {"ok": False, "reason": "no pending confirmation"}
        with self.db.tx():
            self.db.c.execute("UPDATE trigger_fire SET state='approved' WHERE id=?", (fire_id,))
            self.db.emit(self.sid, "trigger.approved", {"id": fire_id, "by": by})
        plan = json.loads(r["plan"])
        return {"ok": True, "state": "approved", "command": plan["command"],
                "note": "执行动作由编排层消费; 注册表只负责 gate 与可审计记录"}

    def records(self) -> list[dict[str, Any]]:
        return [{**r, "plan": json.loads(r["plan"])} for r in self.db.all(
            "SELECT * FROM trigger_fire WHERE space_id=? ORDER BY created", (self.sid,))]
