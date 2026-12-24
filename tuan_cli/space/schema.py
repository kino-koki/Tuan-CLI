# -*- coding: utf-8 -*-
"""协作空间持久层 (方案 A)。

把 core/swarm.py 的 Blackboard(dict+Lock) 与 core/collaboration_protocol.py 的
_messages(dict+Lock) 换成 **同一份 SQLite WAL 状态**:

* 六张主表 space/member/agent/artifact/task/thread(文档点名) +
  kb/message/dead_letter/conflict/arbitration/grant/subscription/trigger/
  trigger_fire/annotation/patch/audit/budget_usage。
* 黑板与协议读写同一张 kb 表, 天然获得持久化、跨进程可见、重启可恢复。
* 每个写事务用 BEGIN IMMEDIATE + busy_timeout, CLI 与 Web 同时写不丢更新;
  kb.version 提供 CAS 语义。
* message **全量保留**, 不再「超 1 万截到 5 千」——审计不再有损。

纯标准库。复用 core/orchestrator.py 的 DAG/恢复语义(不改它), 复用
core/team_security.py 的授权思想管凭证(方案 B 在 identity.py 里扩维度)。
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Any, Iterable

SCHEMA_VERSION = "space-p0-1"

DDL = """
CREATE TABLE IF NOT EXISTS space (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL,
  policy_version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS member (
  space_id TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL,
  role TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
  joined REAL NOT NULL, PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS agent (
  space_id TEXT NOT NULL, id TEXT NOT NULL, identity TEXT NOT NULL,
  role TEXT NOT NULL, capabilities TEXT NOT NULL, data_scope TEXT NOT NULL,
  budget TEXT NOT NULL, approval_policy TEXT NOT NULL,
  provider TEXT, model TEXT, policy_version TEXT NOT NULL,
  PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS artifact (
  space_id TEXT NOT NULL, id TEXT NOT NULL, path TEXT NOT NULL,
  kind TEXT NOT NULL, version INTEGER NOT NULL, content_hash TEXT NOT NULL,
  content TEXT, parent_id TEXT, created REAL NOT NULL,
  PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS task (
  space_id TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
  assignee TEXT, state TEXT NOT NULL DEFAULT 'assigned',
  depends TEXT NOT NULL DEFAULT '[]', trace_id TEXT NOT NULL,
  acceptance TEXT NOT NULL DEFAULT '', created REAL NOT NULL,
  updated REAL NOT NULL, PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS thread (
  space_id TEXT NOT NULL, id TEXT NOT NULL, topic TEXT NOT NULL,
  trace_id TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS kb (
  space_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1, updated_by TEXT NOT NULL,
  updated_at REAL NOT NULL, PRIMARY KEY(space_id,key));
CREATE TABLE IF NOT EXISTS message (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, space_id TEXT NOT NULL,
  msg_id TEXT NOT NULL, msg_type TEXT NOT NULL, sender TEXT NOT NULL,
  recipient TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
  priority TEXT NOT NULL, depends_on TEXT NOT NULL DEFAULT '[]',
  version INTEGER NOT NULL DEFAULT 0, timestamp REAL NOT NULL,
  trace_id TEXT NOT NULL, agent_id TEXT, policy_version TEXT NOT NULL,
  metadata TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS msg_route ON message(space_id,recipient,seq);
CREATE INDEX IF NOT EXISTS msg_trace ON message(trace_id);
CREATE TABLE IF NOT EXISTS dead_letter (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL, msg_id TEXT NOT NULL,
  sender TEXT NOT NULL, recipient TEXT NOT NULL, reason TEXT NOT NULL,
  value TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS conflict (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL, key TEXT NOT NULL,
  base_value TEXT, value_a TEXT NOT NULL, value_b TEXT NOT NULL,
  sender_a TEXT NOT NULL, sender_b TEXT NOT NULL, state TEXT NOT NULL,
  merge_result TEXT, resolver TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS arbitration (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL, conflict_id TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending', candidates TEXT NOT NULL,
  winner TEXT, decided_by TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS grant (
  space_id TEXT NOT NULL, member_id TEXT NOT NULL, agent_id TEXT NOT NULL,
  provider TEXT NOT NULL, tools TEXT NOT NULL, data_scope TEXT NOT NULL,
  issued_at REAL NOT NULL, expires REAL NOT NULL,
  PRIMARY KEY(space_id,member_id,agent_id,provider));
CREATE TABLE IF NOT EXISTS subscription (
  space_id TEXT NOT NULL, member_id TEXT NOT NULL, key TEXT NOT NULL,
  created REAL NOT NULL, PRIMARY KEY(space_id,member_id,key));
CREATE TABLE IF NOT EXISTS trigger (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL, kind TEXT NOT NULL,
  rule TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
  version TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS trigger_fire (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL, trigger_id TEXT NOT NULL,
  idem_key TEXT NOT NULL UNIQUE, state TEXT NOT NULL,
  rule_version TEXT NOT NULL, reason TEXT NOT NULL,
  plan TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS annotation (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL, artifact_id TEXT NOT NULL,
  region TEXT NOT NULL, region_type TEXT NOT NULL, note TEXT NOT NULL,
  author TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open',
  created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS patch (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL, artifact_id TEXT NOT NULL,
  base_hash TEXT NOT NULL, diff TEXT NOT NULL, merged TEXT NOT NULL,
  state TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, space_id TEXT NOT NULL,
  kind TEXT NOT NULL, ts REAL NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS budget_usage (
  space_id TEXT NOT NULL, agent_id TEXT NOT NULL, dim TEXT NOT NULL,
  used INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(space_id,agent_id,dim));
"""


def _j(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)


class SpaceDB:
    """WAL + BEGIN IMMEDIATE 的空间状态库。所有复合写都在一个事务里。"""

    def __init__(self, path: str | os.PathLike = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self._local = threading.local()
        c = self._conn()
        c.executescript(DDL)
        c.commit()

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, check_same_thread=False,
                                isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA busy_timeout=30000")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA foreign_keys=ON")
            self._local.c = c
        return c

    @property
    def c(self) -> sqlite3.Connection:
        return self._conn()

    def tx(self):
        """显式事务上下文: BEGIN IMMEDIATE 拿写锁, 跨进程互斥。"""
        return _Tx(self.c)

    def one(self, sql: str, args: Iterable[Any] = ()) -> dict[str, Any] | None:
        r = self.c.execute(sql, tuple(args)).fetchone()
        return dict(r) if r else None

    def all(self, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.c.execute(sql, tuple(args)).fetchall()]

    def emit(self, space_id: str, kind: str, payload: dict[str, Any] | None = None) -> None:
        """append-only 审计事件。"""
        self.c.execute("INSERT INTO audit(space_id,kind,ts,payload) VALUES(?,?,?,?)",
                       (space_id, kind, time.time(), _j(payload or {})))

    @staticmethod
    def uid(prefix: str = "") -> str:
        return prefix + uuid.uuid4().hex[:12]

    def create_space(self, name: str, space_id: str | None = None) -> str:
        sid = space_id or self.uid("sp-")
        with self.tx():
            self.c.execute("INSERT OR IGNORE INTO space(id,name,created,policy_version) VALUES(?,?,?,?)",
                           (sid, name, time.time(), SCHEMA_VERSION))
            self.emit(sid, "space.created", {"name": name})
        return sid

    def doctor(self, space_id: str) -> dict[str, Any]:
        def _count(name: str) -> int:
            r = self.one("SELECT COUNT(*) n FROM " + name + " WHERE space_id=?",
                        (space_id,))
            return int(r["n"]) if r else 0
        t = {n: _count(n) for n in ("member", "agent", "artifact", "task",
                                   "thread", "kb", "message", "dead_letter",
                                   "conflict", "arbitration", "annotation",
                                   "patch")}
        wal = self.one("PRAGMA journal_mode")
        return {"schema": SCHEMA_VERSION, "space_id": space_id,
                "wal": wal["journal_mode"] if wal else "unknown",
                "tables": t, "message_full_history": True,
                "cross_process_lock": "BEGIN IMMEDIATE + busy_timeout=30000"}


class _Tx:
    def __init__(self, c: sqlite3.Connection) -> None:
        self.c = c

    def __enter__(self):
        self.c.execute("BEGIN IMMEDIATE")
        return self.c

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.c.execute("COMMIT")
        else:
            self.c.execute("ROLLBACK")
        return False
