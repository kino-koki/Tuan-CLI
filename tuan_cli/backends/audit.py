# -*- coding: utf-8 -*-
"""审计后端: 修「审计失败被吞」(优化.docx P1 第 9 条)。

原行为: 审计是「补充保障」, 异常一律吞掉、只累加计数, 不反噬主流程。
本后端按裁决分级:
    DENY / ISOLATE 类裁决 -> 审计写入失败应**阻断该次执行**
    ALLOW 类           -> 才允许「记账失败也放行」
    audit_failures > 0 -> 拒绝进入 YOLO
    doctor             -> 显示失败计数并给出修复命令
"""
from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

from .base import Backend, Health

SEVERITY_ORDER = {"allow": 0, "ask": 1, "isolate": 2, "deny": 3}


class AuditBackend(Backend):
    name = "audit-failclosed"
    capability = "audit"
    tier = "critical"

    def __init__(self, path: str | os.PathLike = ":memory:") -> None:
        self.path = str(path)
        self.failures = 0
        self.records: list[dict[str, Any]] = []
        self.last_error = ""
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)

    def healthcheck(self) -> Health:
        if self.path == ":memory:":
            ok = True
        else:
            ok = os.access(os.path.dirname(os.path.abspath(self.path)) or ".", os.W_OK)
        return Health(ok, "可写" if ok else "审计目录只读",
                      {"path": self.path, "failures": self.failures,
                       "fix": "chmod u+w <审计目录> 或 tuan doctor --fix-audit"})

    def _write(self, rec: dict[str, Any]) -> None:
        if self.path != ":memory:":
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        self.records.append(rec)

    def record(self, action: str, verdict: str, payload: dict[str, Any] | None = None,
               yolo: bool = False) -> dict[str, Any]:
        """返回是否允许继续执行。fail-closed 只对高风险裁决生效。"""
        sev = SEVERITY_ORDER.get(verdict.lower(), 3)   # 未知裁决按最严
        rec = {"id": uuid.uuid4().hex[:12], "ts": time.time(), "action": action,
               "verdict": verdict, "severity": sev, "yolo": yolo,
               "payload": payload or {}, "backend": self.name}
        if self.failures > 0 and yolo:
            return {"allowed": False, "rule": "AUD-003",
                    "reason": "audit_failures>0 时拒绝进入 YOLO",
                    "fix": self.healthcheck().detail["fix"]}
        try:
            self._write(rec)
        except Exception as exc:
            self.failures += 1
            self.last_error = str(exc)
            self.records.append({**rec, "write_failed": True})
            if sev >= 2:      # isolate / deny
                return {"allowed": False, "rule": "AUD-001",
                        "reason": "DENY/ISOLATE 类裁决的审计写入失败 -> 阻断该次执行",
                        "error": str(exc), "fix": self.healthcheck().detail["fix"]}
            return {"allowed": True, "rule": "AUD-002",
                    "reason": "ALLOW 类允许记账失败也放行(已计数)",
                    "error": str(exc), "degraded": True}
        return {"allowed": True, "rule": "", "audit_id": rec["id"],
                "audit_failures": self.failures}

    def call(self, action: str = "", verdict: str = "allow",
             payload: dict[str, Any] | None = None, yolo: bool = False, **_: Any) -> Any:
        return self.record(action, verdict, payload, yolo)

    def doctor(self) -> dict[str, Any]:
        h = self.healthcheck()
        return {"backend": self.name, "health": h.to_dict(),
                "audit_failures": self.failures, "records": len(self.records),
                "last_error": self.last_error, "fix": h.detail["fix"],
                "policy": "DENY/ISOLATE fail-closed; ALLOW 允许记账失败放行; "
                          "audit_failures>0 拒绝 YOLO"}
