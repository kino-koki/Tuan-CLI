# -*- coding: utf-8 -*-
"""团队模式运行时 (Team Mode) —— 把 swarm 的内存黑板/波次迁进 SpaceDB,
并给每个成员一套独立的 ECS 会话 + 能力令牌 + 预算账本。

上一轮 `space.doctor()` 的 honest_boundary 明写:
  「Orchestrator 的 DAG/恢复语义未重写; TeamGroup(共享凭证)与 Space(协作)
    语义未合并」。本模块针对前半句落地, 且不改 core/swarm.py 一行:

* `core/swarm.py` 的 `Blackboard(dict+Lock)` / `_build_waves()` 是**进程内**的:
  崩溃即丢失、CLI 与 Web 各自一份、无法按成员隔离。这里用 SpaceDB 的
  `kb` / `task` / `message` / `artifact` + 两张附加表把波次与结果持久化,
  `next_wave()` 用 `BEGIN IMMEDIATE` 做 CAS, 重启后 `resume()` 可续跑。
* 成员级沙箱: 每个成员一个 `ECS(session="<sid>:<member>")`, broker 密钥独立,
  令牌会话绑定 → A 的令牌在 B 的会话里验不过; 预算按成员记 `budget_usage`,
  同时受团队共享天花板约束, 模型不能靠开小号绕开总量。
* 授权联动: `grant` 表决定成员能拿到哪些工具; 无有效 grant 直接拒绝,
  不落到「谁都能提交效应合同」。

纯标准库, opt-in, 不改既有裁决路径 / API 契约快照 / README 数字 / 十语种 key。
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from .protocol import Message
from .schema import SCHEMA_VERSION

POLICY_VERSION = "team-p1"
TEAM_DDL = """
CREATE TABLE IF NOT EXISTS team_run (
  space_id TEXT NOT NULL, id TEXT NOT NULL, goal TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'open', created REAL NOT NULL,
  updated REAL NOT NULL, PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS team_wave (
  space_id TEXT NOT NULL, run_id TEXT NOT NULL, wave INTEGER NOT NULL,
  task_id TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
  trace_id TEXT NOT NULL, created REAL NOT NULL,
  PRIMARY KEY(space_id,run_id,wave,task_id));
"""

# 团队共享天花板: 所有成员 used 之和不得越过这些值
TEAM_BUDGET = {"write_files": 512, "write_bytes": 96 * 1024 * 1024,
               "delete_bytes": 24 * 1024 * 1024, "net_targets": 12,
               "net_bytes": 48 * 1024 * 1024, "exec_seconds": 7200,
               "cost_usd": 30, "scope_outside": 0}
TASK_DONE = ("done", "accepted")


@dataclass
class WaveStep:
    """一次波次推进的结果。"""
    run_id: str
    wave: int
    tasks: list[dict[str, Any]] = field(default_factory=list)
    state: str = "ready"          # ready / blocked / closed
    reason: str = ""
    trace_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"run_id": self.run_id, "wave": self.wave, "tasks": list(self.tasks),
                "state": self.state, "reason": self.reason,
                "trace_ids": list(self.trace_ids)}


class TeamRuntime:
    """团队模式统一入口: 波次 DAG + 成员沙箱 + 共享预算 + 授权。"""

    def __init__(self, space: Any) -> None:
        self.space = space
        self.db = space.db
        self.sid = space.sid
        self.db.c.executescript(TEAM_DDL)
        self._ecs: dict[str, Any] = {}
        # v72: 可选导入失败时置 None; 显式声明, 否则被推成 type[ECS]。
        self._ECS: Any = None
        try:
            from tuan_cli.ecs import ECS as _ECS, DEFAULT_BUDGET  # noqa: WPS433
            self._ECS = _ECS
            self._dims = tuple(DEFAULT_BUDGET)
        except Exception:  # pragma: no cover
            self._ECS = None
            self._dims = tuple(TEAM_BUDGET)

    # ------------------------------------------------------------ 运行与波次
    def open_run(self, goal: str, tasks: Iterable[dict[str, Any]],
                 run_id: str = "") -> dict[str, Any]:
        """把 SwarmPlan 形状的任务表落库, 按依赖切波 (Kahn, 环检测)。"""
        rid = run_id or self.db.uid("run-")
        rows = list(tasks)
        ids = {str(t["id"]) for t in rows}
        for t in rows:
            for d in t.get("depends") or []:
                if str(d) not in ids:
                    return {"ok": False, "reason": "未知依赖 %s" % d, "run_id": rid}
        waves = self._waves(rows)
        if waves is None:
            return {"ok": False, "reason": "依赖成环", "run_id": rid}
        now = time.time()
        with self.db.tx():
            self.db.c.execute("INSERT OR REPLACE INTO team_run"
                              "(space_id,id,goal,state,created,updated) VALUES(?,?,?,'open',?,?)",
                              (self.sid, rid, goal, now, now))
            self.db.c.execute("DELETE FROM team_wave WHERE space_id=? AND run_id=?", (self.sid, rid))
            for wi, wave in enumerate(waves):
                for tid in wave:
                    self.db.c.execute(
                        "INSERT INTO team_wave(space_id,run_id,wave,task_id,state,trace_id,created)"
                        " VALUES(?,?,?,?,'pending',?,?)",
                        (self.sid, rid, wi, tid, self.db.uid("tr-"), now))
            # 直接写 task 表: 与 Space.assign 同形状, 但避免嵌套 BEGIN IMMEDIATE
            for t in rows:
                self.db.c.execute(
                    "INSERT OR REPLACE INTO task(space_id,id,title,assignee,state,depends,"
                    "trace_id,acceptance,created,updated) VALUES(?,?,?,?,'assigned',?,?,?,?,?)",
                    (self.sid, str(t["id"]), str(t.get("title") or t["id"]),
                     str(t.get("assignee") or "coordinator"),
                     json.dumps([str(x) for x in (t.get("depends") or [])]),
                     self.db.uid("tr-"), str(t.get("acceptance") or ""), now, now))
            self.db.emit(self.sid, "team.run_open",
                         {"run_id": rid, "waves": len(waves), "tasks": len(rows)})
        # 协议消息在事务外发, 避免 send() 内部再开事务
        for t in rows:
            self.space.proto.send(Message(
                msg_type="request", sender="coordinator",
                recipient=str(t.get("assignee") or "coordinator"),
                key=str(t["id"]), value=str(t.get("title") or t["id"]),
                trace_id=self.db.uid("tr-"), policy_version=POLICY_VERSION))
        return {"ok": True, "run_id": rid, "waves": len(waves), "tasks": len(rows),
                "wave_sizes": [len(w) for w in waves]}

    @staticmethod
    def _waves(rows: list[dict[str, Any]]) -> list[list[str]] | None:
        """按依赖分层 (与 core/swarm.py::_build_waves 同语义, 但纯函数可测)。"""
        todo = {str(t["id"]): [str(d) for d in (t.get("depends") or [])] for t in rows}
        done: set[str] = set()
        waves: list[list[str]] = []
        while todo:
            w = sorted(k for k, deps in todo.items() if all(d in done for d in deps))
            if not w:
                return None
            waves.append(w)
            for k in w:
                todo.pop(k)
                done.add(k)
        return waves

    def next_wave(self, run_id: str) -> WaveStep:
        """取下一可运行波: 依赖全部完成 + 事务内 CAS 改 running。"""
        r = self.db.one("SELECT * FROM team_run WHERE space_id=? AND id=?", (self.sid, run_id))
        if not r:
            return WaveStep(run_id, -1, state="closed", reason="run not found")
        if r["state"] == "closed":
            return WaveStep(run_id, -1, state="closed", reason="run already closed")
        w = self.db.one("SELECT MIN(wave) w FROM team_wave WHERE space_id=? AND run_id=? "
                        "AND state='pending'", (self.sid, run_id))
        if not w or w["w"] is None:
            self._close(run_id)
            return WaveStep(run_id, -1, state="closed", reason="all waves done")
        wi = int(w["w"])
        entries = self.db.all("SELECT * FROM team_wave WHERE space_id=? AND run_id=? AND wave=?",
                              (self.sid, run_id, wi))
        ready: list[dict[str, Any]] = []
        with self.db.tx():
            for e in entries:
                t = self.db.one("SELECT * FROM task WHERE space_id=? AND id=?",
                                (self.sid, e["task_id"]))
                deps = json.loads(t["depends"]) if t else []
                states = [self.db.one("SELECT state FROM task WHERE space_id=? AND id=?",
                                     (self.sid, d)) for d in deps]
                if any(s is None or s["state"] not in TASK_DONE for s in states):
                    return WaveStep(run_id, wi, state="blocked",
                                    reason="依赖未满足 (DAG 阻塞, 不跳过)")
                self.db.c.execute("UPDATE team_wave SET state='running' "
                                  "WHERE space_id=? AND run_id=? AND wave=? AND task_id=?",
                                  (self.sid, run_id, wi, e["task_id"]))
                self.db.c.execute("UPDATE task SET state='running',updated=? "
                                  "WHERE space_id=? AND id=?",
                                  (time.time(), self.sid, e["task_id"]))
                ready.append({"id": e["task_id"], "trace_id": e["trace_id"],
                              "assignee": t["assignee"] if t else ""})
            self.db.c.execute("UPDATE team_run SET updated=? WHERE space_id=? AND id=?",
                              (time.time(), self.sid, run_id))
            self.db.emit(self.sid, "team.wave_start",
                         {"run_id": run_id, "wave": wi, "tasks": [x["id"] for x in ready]})
        return WaveStep(run_id, wi, tasks=ready, state="ready",
                        trace_ids=[x["trace_id"] for x in ready])

    def complete_wave(self, run_id: str, wave: int,
                      results: dict[str, str] | None = None) -> dict[str, Any]:
        """波内任务结果落 artifact + task state, 与 trace_id 串起来。"""
        results = results or {}
        entries = self.db.all("SELECT * FROM team_wave WHERE space_id=? AND run_id=? AND wave=?",
                              (self.sid, run_id, wave))
        if not entries:
            return {"ok": False, "reason": "wave not found"}
        now = time.time()
        with self.db.tx():
            for e in entries:
                t = self.db.one("SELECT * FROM task WHERE space_id=? AND id=?",
                                (self.sid, e["task_id"]))
                body = results.get(e["task_id"], "")
                h = __import__("hashlib").sha256(body.encode("utf-8")).hexdigest()
                self.db.c.execute(
                    "INSERT OR REPLACE INTO artifact"
                    "(space_id,id,path,kind,version,content_hash,content,parent_id,created)"
                    " VALUES(?,?,?,'team_result',1,?,?,NULL,?)",
                    (self.sid, self.db.uid("ar-"), e["task_id"], h, body, now))
                self.db.c.execute("UPDATE task SET state='done',updated=? WHERE space_id=? AND id=?",
                                  (now, self.sid, e["task_id"]))
                self.db.c.execute("UPDATE team_wave SET state='done' "
                                  "WHERE space_id=? AND run_id=? AND wave=? AND task_id=?",
                                  (self.sid, run_id, wave, e["task_id"]))
                self.db.emit(self.sid, "team.task_done",
                             {"run_id": run_id, "wave": wave, "task": e["task_id"],
                              "trace_id": e["trace_id"]})
        return {"ok": True, "run_id": run_id, "wave": wave, "completed": len(entries)}

    def resume(self, run_id: str) -> dict[str, Any]:
        """重启后恢复: 未完成的 running 波退回 pending, 再取下一波。"""
        with self.db.tx():
            self.db.c.execute("UPDATE team_wave SET state='pending' WHERE space_id=? "
                              "AND run_id=? AND state='running'", (self.sid, run_id))
            self.db.emit(self.sid, "team.resume", {"run_id": run_id})
        step = self.next_wave(run_id)
        return {"ok": True, "recoverable": True, "next": step.to_dict()}

    def _close(self, run_id: str) -> None:
        with self.db.tx():
            self.db.c.execute("UPDATE team_run SET state='closed',updated=? "
                              "WHERE space_id=? AND id=?", (time.time(), self.sid, run_id))
            self.db.emit(self.sid, "team.run_closed", {"run_id": run_id})

    # ------------------------------------------------------------ 黑板(持久化)
    def board(self, key: str, value: str, by: str = "coordinator") -> dict[str, Any]:
        """替代 Swarm.Blackboard.write: 落到 SpaceDB.kb, 跨进程可见。"""
        return self.space.proto.kb_set(key, value, by) if hasattr(self.space.proto, "kb_set") \
            else self._kb_upsert(key, value, by)

    def _kb_upsert(self, key: str, value: str, by: str) -> dict[str, Any]:
        with self.db.tx():
            self.db.c.execute("INSERT INTO kb(space_id,key,value,version,updated_by,updated_at)"
                              " VALUES(?,?,?,1,?,?) ON CONFLICT(space_id,key) DO UPDATE SET "
                              "value=excluded.value,version=kb.version+1,updated_by=excluded.updated_by,"
                              "updated_at=excluded.updated_at",
                              (self.sid, key, value, by, time.time()))
        return {"ok": True, "key": key, "persisted": True}

    def context_block(self, limit: int = 40) -> str:
        """替代 Blackboard.context_block: 从 kb 表读, 而非内存 dict。"""
        rows = self.db.all("SELECT key,value,version,updated_by FROM kb WHERE space_id=? "
                           "ORDER BY key LIMIT ?", (self.sid, limit))
        return "\n".join("%s (v%s by %s): %s" %
                         (r["key"], r["version"], r["updated_by"], r["value"]) for r in rows)

    # ------------------------------------------------------------ 成员级沙箱
    def _grant_ok(self, member: str, tool: str) -> tuple[bool, str]:
        now = time.time()
        rows = self.db.all("SELECT * FROM grant WHERE space_id=? AND member_id=?",
                           (self.sid, member))
        for g in rows:
            if float(g["expires"]) < now:
                continue
            tools = json.loads(g["tools"]) if isinstance(g["tools"], str) else g["tools"]
            if tool in tools or "*" in tools:
                return True, g["provider"]
        return False, "无有效 grant 授权该工具 (fail-closed)"

    def member_ecs(self, member: str) -> Any:
        """每个成员独立 ECS 会话 + broker 密钥 + 预算账本。"""
        if self._ECS is None:
            return None
        if member not in self._ecs:
            e = self._ECS(session="%s:%s" % (self.sid, member))
            e.register_tool("shell", ["command"],
                            ["exec", "read", "write", "delete", "net", "persist"])
            self._ecs[member] = e
        return self._ecs[member]

    def foreign_token_rejected(self, issuer: str, holder: str, token: str) -> bool:
        """A 签发的令牌在 B 的会话里必须验不过(会话绑定 + 独立密钥)。"""
        a, b = self.member_ecs(issuer), self.member_ecs(holder)
        if a is None or b is None:
            return False
        return (not b.broker.verify(token)) and a.broker.verify(token)

    def team_used(self, dim: str) -> int:
        r = self.db.one("SELECT COALESCE(SUM(used),0) n FROM budget_usage "
                        "WHERE space_id=? AND dim=?", (self.sid, dim))
        return int(r["n"]) if r else 0

    def _charge(self, member: str, delta: dict[str, int]) -> None:
        with self.db.tx():
            for d, v in delta.items():
                if int(v) <= 0:
                    continue
                self.db.c.execute("INSERT INTO budget_usage(space_id,agent_id,dim,used)"
                                  " VALUES(?,?,?,?) ON CONFLICT(space_id,agent_id,dim) "
                                  "DO UPDATE SET used=used+excluded.used",
                                  (self.sid, member, d, int(v)))

    def submit(self, member: str, command: str, tool: str = "shell") -> dict[str, Any]:
        """成员提交效应合同: 花名册 → grant → 团队天花板 → 成员 ECS → 记账。"""
        if not self.db.one("SELECT id FROM member WHERE space_id=? AND id=? AND status='active'",
                           (self.sid, member)):
            return {"ok": False, "stage": "roster", "reason": "成员不在花名册或已停用"}
        ok, why = self._grant_ok(member, tool)
        if not ok:
            return {"ok": False, "stage": "grant", "reason": why}
        e = self.member_ecs(member)
        if e is None:
            return {"ok": False, "stage": "ecs", "reason": "ECS 不可用"}
        v = e.submit(tool, {"command": command}, actor=member)
        # 团队共享天花板: 按本单 delta 精确判定, 不让模型靠切成员绕开总量
        over = [d for d, cap in TEAM_BUDGET.items()
                if cap > 0 and int(v.delta.get(d, 0)) > 0
                and self.team_used(d) + int(v.delta[d]) > cap]
        blocked = bool(over)
        if blocked:
            self.db.emit(self.sid, "team.budget_ceiling",
                         {"member": member, "dims": over})
            return {"ok": False, "stage": "team_budget", "action": v.action.value,
                    "reason": "团队共享天花板将超限: %s" % ", ".join(over),
                    "tier": v.tier, "reasons": list(v.reasons)}
        if v.action.value in ("allow", "rewrite"):
            e.commit(v)
            self._charge(member, v.delta)
        self.db.emit(self.sid, "team.submit",
                     {"member": member, "action": v.action.value,
                      "tier": v.tier, "certificate": bool(v.certificate)})
        return {"ok": True, "member": member, "action": v.action.value,
                "tier": v.tier, "certificate": bool(v.certificate),
                "reasons": list(v.reasons), "delta": dict(v.delta),
                "grant_provider": why, "team_used": {d: self.team_used(d) for d in self._dims}}

    # ------------------------------------------------------------ 体检
    def doctor(self) -> dict[str, Any]:
        runs = self.db.all("SELECT * FROM team_run WHERE space_id=?", (self.sid,))
        waves = self.db.all("SELECT * FROM team_wave WHERE space_id=?", (self.sid,))
        return {"policy_version": POLICY_VERSION, "schema": SCHEMA_VERSION,
                "space_id": self.sid,
                "storage": "SQLite WAL + BEGIN IMMEDIATE (波次/黑板/结果可重启恢复)",
                "runs": len(runs), "waves": len(waves),
                "member_sandboxes": sorted(self._ecs),
                "team_budget": dict(TEAM_BUDGET),
                "team_used": {d: self.team_used(d) for d in self._dims},
                "grant_required": True, "ecs_linked": self._ECS is not None,
                "unchanged": ["core/swarm.py", "core/orchestrator.py",
                              "API 契约快照", "README 数字", "十语种 key"]}


__all__ = ["TeamRuntime", "WaveStep", "TEAM_BUDGET", "POLICY_VERSION"]
