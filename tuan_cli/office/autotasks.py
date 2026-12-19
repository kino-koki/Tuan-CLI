# -*- coding: utf-8 -*-
"""自动任务 —— 从「等人交办」到「业务事件命中即干活」的完整本地闭环。

补上上轮 `space.triggers.TriggerRegistry.confirm()` 那句
「执行动作由编排层消费; 注册表只负责 gate 与可审计记录」留下的空档:

    订阅事件 → 规则命中 → 幂等 → 后果判定(ECS) → 人工 gate → 本地执行
    → 结果落资料空间 → 失败/未执行原因可查 → 停用规则

安全口径(不是裸跑 shell):
  * 命令先过 ECS 效应合同裁决; deny/ask/isolate 一律不执行并留原因
  * 仅 risk=low 且 shlex 分词后无 shell 元字符、可执行名在最小白名单内,
    才用 subprocess.run(shell=False, timeout, cwd=workspace, 受限 env) 执行
  * 不联网(命令里的 net 效应会被 ECS 判 high 而进 gate)、不写用户原文件
  * 每次结果/失败都落 of_run + audit; 同一 fire_id 重复执行返回 duplicate

不含云端常驻任务/关机续跑/APP 远控, 见 CLOUD_EXCLUDED。
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
from typing import Any

from tuan_cli.space.triggers import TriggerRegistry

POLICY = "office-autotask-p1"
EXEC_WHITELIST = frozenset({"cat", "echo", "ls", "wc", "head", "grep", "true", "date"})
SHELL_META = frozenset("|;&><$()`{}\n\r\\!*?[]\"'")
DEFAULT_TIMEOUT = 8.0


class AutoTasks:
    def __init__(self, db: Any, space_id: str, vault: Any,
                 workspace: str = ".", ecs: Any = None) -> None:
        self.db, self.sid, self.vault = db, space_id, vault
        self.workspace = os.path.abspath(workspace)
        self.triggers = TriggerRegistry(db, space_id)
        self.ecs = ecs
        if self.ecs is None:
            try:
                from tuan_cli.ecs import ECS
                self.ecs = ECS(session="office-autotask")
                self.ecs.register_tool("shell", ["command"],
                                       ["exec", "read", "write", "delete", "net", "persist"])
            except Exception:  # pragma: no cover
                self.ecs = None

    # ---- 规则 ------------------------------------------------------------
    def subscribe(self, trigger_id: str, kind: str, rule: dict[str, Any]) -> dict[str, Any]:
        ok = self.triggers.register(trigger_id, kind, rule)
        return {"ok": ok, "trigger_id": trigger_id, "kind": kind,
                "reason": "" if ok else "未知 kind 或缺少 when/then"}

    def disable(self, trigger_id: str) -> dict[str, Any]:
        with self.db.tx():
            r = self.db.c.execute("UPDATE trigger SET enabled=0 WHERE space_id=? AND id=?",
                                  (self.sid, trigger_id))
            self.db.emit(self.sid, "office.autotask_disabled", {"id": trigger_id})
        return {"ok": r.rowcount > 0, "trigger_id": trigger_id}

    def enable(self, trigger_id: str) -> dict[str, Any]:
        with self.db.tx():
            r = self.db.c.execute("UPDATE trigger SET enabled=1 WHERE space_id=? AND id=?",
                                  (self.sid, trigger_id))
        return {"ok": r.rowcount > 0, "trigger_id": trigger_id}

    def rules(self) -> list[dict[str, Any]]:
        return [{**r, "rule": json.loads(r["rule"])} for r in self.db.all(
            "SELECT * FROM trigger WHERE space_id=? ORDER BY created", (self.sid,))]

    # ---- 事件投递 --------------------------------------------------------
    def deliver(self, trigger_id: str, kind: str, event_id: str,
                reason: str = "") -> dict[str, Any]:
        """事件命中 → fire(幂等) → 低风险且规则匹配时自动执行。"""
        f = self.triggers.fire(trigger_id, kind, event_id, reason)
        if not f.get("ok") or f.get("duplicate"):
            return {**f, "executed": False}
        plan = f.get("plan", {})
        auto = (f["state"] == "planned" and plan.get("risk") == "low"
                and not plan.get("pending_confirm"))
        if auto:
            ex = self.execute(f["fire_id"], origin="event:" + event_id)
            return {**f, "executed": ex.get("ok", False), "execution": ex}
        return {**f, "executed": False,
                "waiting": f["state"] == "waiting_human",
                "reason_note": "高风险/规则未命中 -> 等人确认或跳过, 不自动执行"}

    def confirm(self, fire_id: str, by: str = "human") -> dict[str, Any]:
        """人点头 → 注册表 approved → 本地执行。"""
        c = self.triggers.confirm(fire_id, by)
        if not c.get("ok"):
            return c
        return {**c, "execution": self.execute(fire_id, origin="human:" + by)}

    # ---- 本地执行 --------------------------------------------------------
    def _guard(self, command: str) -> tuple[bool, str, list[str]]:
        if any(ch in command for ch in SHELL_META):
            return False, "AUT-001 shell 元字符, 禁止执行", []
        try:
            args = shlex.split(command)
        except ValueError as exc:
            return False, "AUT-002 分词失败: %s" % exc, []
        if not args or args[0] not in EXEC_WHITELIST:
            return False, "AUT-003 可执行名不在最小白名单", args
        for a in args[1:]:
            if os.path.isabs(a) and not a.startswith(self.workspace):
                return False, "AUT-004 工作区外绝对路径", args
            if a.startswith(".."):
                return False, "AUT-005 越出工作区", args
        return True, "", args

    def execute(self, fire_id: str, origin: str = "manual") -> dict[str, Any]:
        """ECS 裁决 → 受限执行 → 结果/失败原因落 of_run + 资料空间 + audit。"""
        f = self.db.one("SELECT * FROM trigger_fire WHERE id=?", (fire_id,))
        if not f:
            return {"ok": False, "reason": "fire not found"}
        if f["state"] not in ("planned", "approved", "skipped"):
            return {"ok": False, "reason": "state 不允许执行: %s" % f["state"]}
        if self.db.one("SELECT id FROM of_run WHERE space_id=? AND fire_id=?", (self.sid, fire_id)):
            return {"ok": True, "duplicate": True, "reason": "同一 fire 已执行(幂等)"}
        plan = json.loads(f["plan"])
        cmd = str(plan.get("command", ""))
        rid = self.db.uid("run-")
        verdict = None
        if self.ecs is not None:
            verdict = self.ecs.submit("shell", {"command": cmd}, actor="autotask")
            if verdict.action.value not in ("allow", "rewrite"):
                return self._record(rid, fire_id, cmd, "blocked", "", origin,
                                    "ECS 裁决 %s: %s" % (verdict.action.value,
                                                        "; ".join(verdict.reasons[:2])),
                                    plan, verdict.action.value)
        ok, why, args = self._guard(cmd)
        if not ok:
            return self._record(rid, fire_id, cmd, "refused", "", origin, why, plan, verdict)
        try:
            env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
            cp = subprocess.run(args, shell=False, cwd=self.workspace, env=env,
                                capture_output=True, timeout=DEFAULT_TIMEOUT,
                                text=True, errors="replace")
            stdout, stderr, rc = cp.stdout, cp.stderr, cp.returncode
        except subprocess.TimeoutExpired:
            return self._record(rid, fire_id, cmd, "failed", "", origin,
                                "AUT-006 执行超时 %.0fs" % DEFAULT_TIMEOUT, plan, verdict)
        except OSError as exc:
            return self._record(rid, fire_id, cmd, "failed", "", origin,
                                "AUT-007 启动失败 %s" % type(exc).__name__, plan, verdict)
        state = "done" if rc == 0 else "failed"
        detail = "" if rc == 0 else (stderr.strip()[:300] or "exit %s" % rc)
        out = self._record(rid, fire_id, cmd, state, (stdout or "")[:20000], origin,
                           detail, plan, verdict)
        # 结果作为 AI 产物收进资料空间, 可被多选发起对话
        if stdout.strip():
            self.vault.add(title="自动任务结果 " + fire_id[:12], content=stdout[:200000],
                           origin="generated", tags=("autotask", f["trigger_id"]))
        return out

    def _record(self, rid: str, fire_id: str, cmd: str, state: str,
                result: str, origin: str, reason: str, plan: dict[str, Any],
                verdict: Any) -> dict[str, Any]:
        act = verdict.action.value if verdict is not None else (verdict or "no_ecs")
        with self.db.tx():
            self.db.c.execute(
                "INSERT OR IGNORE INTO of_run(id,space_id,fire_id,state,command,result,"
                "reason,origin,ecs_action,started,finished) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (rid, self.sid, fire_id, state, cmd, result[:20000], reason, origin,
                 act, time.time(), time.time()))
            self.db.c.execute("UPDATE trigger_fire SET state=? WHERE id=?", (state, fire_id))
            self.db.emit(self.sid, "office.autotask_run",
                         {"id": rid, "fire": fire_id, "state": state,
                          "reason": reason[:200], "ecs_action": act,
                          "rule_version": f_rule_version(plan), "origin": origin})
        return {"ok": state in ("done", "refused", "blocked"),
                "run_id": rid, "fire_id": fire_id, "state": state,
                "ecs_action": act, "reason": reason,
                "result_bytes": len(result.encode("utf-8")),
                "note": "本地前台执行, 非云端常驻; 无 shell=True、无网络、有超时"}

    def runs(self, state: str = "") -> list[dict[str, Any]]:
        rows = self.db.all("SELECT * FROM of_run WHERE space_id=? ORDER BY started", (self.sid,))
        return [r for r in rows if not state or r["state"] == state]

    def failures(self) -> list[dict[str, Any]]:
        return self.runs("failed") + self.runs("blocked") + self.runs("refused")

    def doctor(self) -> dict[str, Any]:
        rs = self.runs()
        return {"policy": POLICY, "rules": len(self.rules()),
                "enabled": sum(1 for r in self.rules() if r["enabled"]),
                "fires": len(self.triggers.records()), "runs": len(rs),
                "by_state": {s: sum(1 for r in rs if r["state"] == s)
                             for s in sorted({r["state"] for r in rs})},
                "exec_whitelist": sorted(EXEC_WHITELIST),
                "timeout": DEFAULT_TIMEOUT, "shell": False,
                "ecs_gate": self.ecs is not None,
                "idempotent": "of_run UNIQUE(space_id,fire_id) + trigger_fire idem_key",
                "cloud_resident": "excluded (see CLOUD_EXCLUDED)"}


def f_rule_version(plan: dict[str, Any]) -> str:
    return str(plan.get("rule_version", "trigger-p0-1"))


__all__ = ["AutoTasks", "POLICY", "EXEC_WHITELIST"]
