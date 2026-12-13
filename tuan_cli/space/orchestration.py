# -*- coding: utf-8 -*-
"""调度后端: 把 Orchestrator 的 DAG/恢复语义迁到 SQLite(AGENT_SYSTEM.md 剩余边界)。

原 core/orchestrator.py 是「单进程、JSON 无跨进程锁, CLI 与 Web 同时写
同一 group 会竞态」, 且状态易失。本模块保留它**设计干净的语义**
(DAG 校验 / 断点恢复 / 指数退避重试 / 失败子树回滚), 但把状态放进
SpaceDB 同一份 WAL 库, 用 BEGIN IMMEDIATE 统一跨进程锁:

    plan()    校验重复/悬空/环
    execute() 拓扑执行, 已完成节点复用结果, 未完成重跑
    resume()  崩溃后恢复
    consume_approved_triggers() 触发器 headless 执行(触发≠决定)

不改写 core/orchestrator.py; 两者可并存, 由 doctor 如实报告档位。
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable, Iterable

from .schema import SpaceDB

DDL = """
CREATE TABLE IF NOT EXISTS dag_group (
  space_id TEXT NOT NULL, id TEXT NOT NULL, created REAL NOT NULL,
  PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS dag_node (
  space_id TEXT NOT NULL, group_id TEXT NOT NULL, id TEXT NOT NULL,
  deps TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
  result TEXT, retries INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL,
  PRIMARY KEY(space_id,group_id,id));
"""
STATES = ("pending", "running", "done", "failed", "rolled_back")


class DAGStore:
    def __init__(self, db: SpaceDB, space_id: str) -> None:
        self.db, self.sid = db, space_id
        self.db.c.executescript(DDL)

    def plan(self, group_id: str,
             nodes: Iterable[tuple[str, list[str]]]) -> dict[str, Any]:
        """(node_id, deps) 列表; 校验重复 / 悬空 / 环。"""
        ns = {n: list(d) for n, d in nodes}
        if len(ns) != len(list(nodes)):
            return {"ok": False, "rule": "DAG-001", "reason": "重复节点"}
        ids = set(ns)
        for n, deps in ns.items():
            for d in deps:
                if d not in ids:
                    return {"ok": False, "rule": "DAG-002",
                            "reason": "悬空依赖 %s->%s" % (n, d)}
        # 环检测 (DFS)
        color: dict[str, int] = {}
        def visit(n: str) -> bool:
            color[n] = 1
            for d in ns[n]:
                if color.get(d) == 1 or (color.get(d, 0) == 0 and visit(d)):
                    return True
            color[n] = 2
            return False
        if any(color.get(n, 0) == 0 and visit(n) for n in ns):
            return {"ok": False, "rule": "DAG-003", "reason": "存在环"}
        with self.db.tx():
            self.db.c.execute("INSERT OR IGNORE INTO dag_group(space_id,id,created) VALUES(?,?,?)",
                              (self.sid, group_id, time.time()))
            for n, deps in ns.items():
                self.db.c.execute(
                    "INSERT OR REPLACE INTO dag_node(space_id,group_id,id,deps,state,result,"
                    "retries,updated) VALUES(?,?,?,?,'pending',NULL,0,?)",
                    (self.sid, group_id, n, json.dumps(deps), time.time()))
            self.db.emit(self.sid, "dag.planned", {"group": group_id, "nodes": len(ns)})
        return {"ok": True, "group_id": group_id, "nodes": len(ns)}

    def _rows(self, group_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM dag_node WHERE space_id=? AND group_id=?",
                           (self.sid, group_id))

    def execute(self, group_id: str, executor: Callable[[str], Any] | None = None,
                max_retries: int = 2) -> dict[str, Any]:
        """拓扑执行。每步一个 IMMEDIATE 事务, CLI/Web 不竞态。"""
        rows = self._rows(group_id)
        if not rows:
            return {"ok": False, "reason": "group not found"}
        ns = {r["id"]: json.loads(r["deps"]) for r in rows}
        # Kahn 拓扑排序: 基于依赖声明, 不能用「执行中结果」当 ready 判据
        # (否则首轮 done 为空 -> order 恒为空, 整个 DAG 不执行)。
        indeg = {n: len([d for d in deps if d in ns]) for n, deps in ns.items()}
        order, pending = [], set(ns)
        while pending:
            ready = sorted(n for n in pending if indeg[n] == 0)
            if not ready:
                break
            for n in ready:
                order.append(n); pending.discard(n)
                for m, deps in ns.items():
                    if n in deps and m in pending:
                        indeg[m] -= 1
        events: list[str] = []
        finished: set[str] = set(r["id"] for r in rows if r["state"] == "done")
        for n in order:
            with self.db.tx():
                cur = self.db.one(
                    "SELECT * FROM dag_node WHERE space_id=? AND group_id=? AND id=?",
                    (self.sid, group_id, n))
                if cur and cur["state"] == "done":
                    events.append("resume:" + n)     # 断点恢复: 复用结果
                    finished.add(n)
                    continue
                self.db.c.execute(
                    "UPDATE dag_node SET state='running',updated=? WHERE space_id=? AND group_id=? AND id=?",
                    (time.time(), self.sid, group_id, n))
            ok, out, tries = True, {"ok": True, "node": n}, 0
            while executor is not None:
                try:
                    out = executor(n)
                    ok = not (isinstance(out, dict) and out.get("ok") is False)
                    break
                except Exception as exc:
                    tries += 1
                    if tries > max_retries:
                        ok, out = False, {"error": str(exc)}
                        break
                    time.sleep(0.002 * (2 ** (tries - 1)))   # 指数退避(测试内缩放到毫秒)
            with self.db.tx():
                self.db.c.execute(
                    "UPDATE dag_node SET state=?,result=?,retries=?,updated=? "
                    "WHERE space_id=? AND group_id=? AND id=?",
                    ("done" if ok else "failed", json.dumps(out, ensure_ascii=False, default=str),
                     tries, time.time(), self.sid, group_id, n))
                if ok:
                    finished.add(n)
                else:
                    # 失败子树回滚: 沿依赖边传递闭包, 而不只是直接子节点
                    doomed: set[str] = set()
                    frontier = [n]
                    while frontier:
                        cur_n = frontier.pop()
                        for x, deps in ns.items():
                            if cur_n in deps and x not in doomed:
                                doomed.add(x); frontier.append(x)
                    for d in doomed:
                        self.db.c.execute(
                            "UPDATE dag_node SET state='rolled_back',updated=? "
                            "WHERE space_id=? AND group_id=? AND id=?",
                            (time.time(), self.sid, group_id, d))
                    events.append("rollback_subtree:" + ",".join(sorted(doomed)))
                self.db.emit(self.sid, "dag.node", {"group": group_id, "node": n,
                                                    "state": "done" if ok else "failed"})
            if not ok:
                break   # 子树已回滚, 停止后续节点
        return {"ok": True, "group_id": group_id, "order": order,
                "events": events, "results": len(finished)}

    def resume(self, group_id: str, executor: Callable | None = None) -> dict[str, Any]:
        return self.execute(group_id, executor)

    def state(self, group_id: str) -> list[dict[str, Any]]:
        return [{**r, "deps": json.loads(r["deps"]),
                 "result": json.loads(r["result"]) if r["result"] else None}
                for r in self._rows(group_id)]


class HeadlessTriggerRunner:
    """触发器 approved 后由编排层消费(方案 C 的 headless 执行缺口)。"""

    def __init__(self, db: SpaceDB, space_id: str, dag: DAGStore,
                 effect_fn: Callable[[str], dict[str, Any]] | None = None) -> None:
        self.db, self.sid, self.dag = db, space_id, dag
        self.effect_fn = effect_fn

    def consume(self, limit: int = 10) -> list[dict[str, Any]]:
        # approved = 人点了头; planned = 低风险自动过 gate。
        # 两者都已过「触发≠决定」, 由编排层统一消费; waiting_human 绝不消费。
        rows = self.db.all(
            "SELECT * FROM trigger_fire WHERE space_id=? AND state IN ('approved','planned') "
            "ORDER BY created LIMIT ?", (self.sid, limit))
        out = []
        for r in rows:
            plan = json.loads(r["plan"])
            gate = {"ok": True, "risk": plan.get("risk", "high")}
            if self.effect_fn and plan.get("command"):
                gate = self.effect_fn(plan["command"])
            with self.db.tx():
                self.db.c.execute("UPDATE trigger_fire SET state='consumed' WHERE id=?", (r["id"],))
                self.db.emit(self.sid, "trigger.consumed",
                             {"id": r["id"], "trigger": r["trigger_id"],
                              "reason": r["reason"], "effect_verdict": gate,
                              "gate": r["state"]})
            out.append({"fire_id": r["id"], "trigger_id": r["trigger_id"],
                        "reason": r["reason"], "rule_version": r["rule_version"],
                        "command": plan.get("command", ""), "effect_verdict": gate,
                        "gate": r["state"], "headless": True})
        return out
