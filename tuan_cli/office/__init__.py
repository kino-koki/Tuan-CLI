# -*- coding: utf-8 -*-
"""Team Agent 本地实现 (千问办公 2.0 四项能力的本地等价物)。

用户口径: 「开始真正做，除了需要云端服务器的」。本包把 `qwen_office`
从 `--mode` choices 里的纸面模式接成真模式, 并把此前分散在各 opt-in 包里
的装置串成一条能跑通的链:

    关联信息源 → 资料空间 → 协作空间/工作群 → 人机共创 → 自动任务
                 ↑________________ 全部落同一个 SpaceDB ______________↑

四项能力:
  协作      office.Room  (人+数字员工花名册 / 多会话并行 / @真路由 / 任务指派 / 进展共识待办)
  人机共创  office.CoCreateHub (多人多 Agent 同改一份成果 / 指哪改哪 / 预览 / 人确认 / 回滚)
  资料空间  office.Vault (收录 / 搜索 / 分享清单 / 多选发起对话 / 版本历史)
  自动任务  office.AutoTasks (事件订阅 / 幂等 / ECS 裁决 / 本地受限执行 / 停用 / 失败原因)

明确排除(需云端服务器/账号体系, 本轮**不做也不假装**):
  云端常驻任务与关机续跑、手机 APP 远程控制电脑、三端实时同步、
  钉钉/飞书/企业微信在线订阅与审批回调、个人与企业账号数据隔离、
  公网分享链接。见 CLOUD_EXCLUDED 与 doctor()。

不改 core/swarm.py、core/collaboration_protocol.py、core/orchestrator.py、
API 契约快照、README 机器生成数字、十语种 key; 默认裁决路径零变化。
"""
from __future__ import annotations

import os
import time
from typing import Any

from tuan_cli.space import Space

from .autotasks import AutoTasks
from .cocreate import CoCreateHub
from .room import Room
from .sources import SourceHub
from .vault import Vault

POLICY_VERSION = "office-p1"

CLOUD_EXCLUDED = {
    "cloud_resident_tasks": "任务在云端执行 / 电脑关机后照常运行",
    "mobile_remote_control": "手机 APP 远程操作本地电脑",
    "three_endpoint_sync": "手机/电脑/网页三端实时同步任务、对话与产物",
    "im_realtime": "钉钉/飞书/企业微信在线群聊、审批回调、@事件实时订阅",
    "account_tenant_isolation": "个人与企业账号体系、组织级数据归属隔离",
    "public_share_link": "公网分享链接 / 云端网盘",
}

OFFICE_DDL = """
CREATE TABLE IF NOT EXISTS of_source (
  id TEXT NOT NULL, space_id TEXT NOT NULL, kind TEXT NOT NULL, uri TEXT NOT NULL,
  label TEXT NOT NULL, fingerprint TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'active',
  synced REAL NOT NULL DEFAULT 0, created REAL NOT NULL, PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS of_doc (
  id TEXT NOT NULL, space_id TEXT NOT NULL, source_id TEXT NOT NULL, path TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'text', title TEXT NOT NULL, content TEXT NOT NULL,
  content_hash TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  tags TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL, updated REAL NOT NULL,
  PRIMARY KEY(space_id,id));
CREATE INDEX IF NOT EXISTS of_doc_path ON of_doc(space_id,path);
CREATE TABLE IF NOT EXISTS of_share (
  id TEXT NOT NULL, space_id TEXT NOT NULL, doc_ids TEXT NOT NULL, by TEXT NOT NULL,
  created REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS of_thread (
  id TEXT NOT NULL, space_id TEXT NOT NULL, topic TEXT NOT NULL, doc_ids TEXT NOT NULL,
  created REAL NOT NULL, state TEXT NOT NULL DEFAULT 'open', PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS of_session (
  id TEXT NOT NULL, space_id TEXT NOT NULL, thread_id TEXT NOT NULL, owner TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'open', created REAL NOT NULL, PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS of_member (
  space_id TEXT NOT NULL, member_id TEXT NOT NULL, digital INTEGER NOT NULL DEFAULT 0,
  joined REAL NOT NULL, PRIMARY KEY(space_id,member_id));
CREATE TABLE IF NOT EXISTS of_note (
  id TEXT NOT NULL, space_id TEXT NOT NULL, artifact_id TEXT NOT NULL, region TEXT NOT NULL,
  region_type TEXT NOT NULL, note TEXT NOT NULL, author TEXT NOT NULL,
  resolved_text TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'open',
  created REAL NOT NULL, PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS of_patch (
  id TEXT NOT NULL, space_id TEXT NOT NULL, artifact_id TEXT NOT NULL, kind TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'preview', preview TEXT NOT NULL DEFAULT '',
  payload TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL,
  confirmed_by TEXT NOT NULL DEFAULT '', PRIMARY KEY(space_id,id));
CREATE TABLE IF NOT EXISTS of_run (
  id TEXT NOT NULL, space_id TEXT NOT NULL, fire_id TEXT NOT NULL UNIQUE,
  state TEXT NOT NULL, command TEXT NOT NULL, result TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '',
  ecs_action TEXT NOT NULL DEFAULT '', started REAL NOT NULL, finished REAL NOT NULL,
  PRIMARY KEY(space_id,id));
"""


class Office:
    """四项能力的统一入口。同一个 SpaceDB 保证资料/消息/任务/结果互通。"""

    def __init__(self, name: str = "office", db_path: str | os.PathLike = ":memory:",
                 workspace: str = ".", ecs: Any = None) -> None:
        self.space = Space(name, db_path=db_path)
        self.db, self.sid = self.space.db, self.space.sid
        self.db.c.executescript(OFFICE_DDL)
        self.workspace = os.path.abspath(workspace)
        self.sources = SourceHub(self.db, self.sid)
        self.vault = Vault(self.db, self.sid)
        self.room = Room(self.space, self.sources, self.vault, name=name)
        self.cocreate = CoCreateHub(self.db, self.sid, self.vault,
                                    os.path.join(self.workspace, ".tuan", "office", "out"))
        self.autotasks = AutoTasks(self.db, self.sid, self.vault,
                                   workspace=self.workspace, ecs=ecs)
        self.db.emit(self.sid, "office.opened",
                     {"policy": POLICY_VERSION, "workspace": self.workspace})

    def grant(self, member: str, tools: tuple[str, ...] = ("shell",),
              provider: str = "local", days: int = 7) -> None:
        """给协作空间成员签发工具授权(团队运行时的 fail-closed 前置)。"""
        with self.db.tx():
            self.db.c.execute("INSERT OR REPLACE INTO grant"
                              "(space_id,member_id,agent_id,provider,tools,data_scope,issued_at,expires)"
                              " VALUES(?,?,?,?,?,?,?,?)",
                              (self.sid, member, member, provider,
                               __import__("json").dumps(list(tools)),
                               __import__("json").dumps(["workspace"]),
                               time.time(), time.time() + days * 86400))

    def doctor(self) -> dict[str, Any]:
        return {"policy": POLICY_VERSION, "space_id": self.sid,
                "storage": self.db.doctor(self.sid),
                "capabilities": {
                    "collaboration": self.room.doctor(),
                    "cocreate": self.cocreate.doctor(),
                    "vault": self.vault.doctor(),
                    "autotasks": self.autotasks.doctor(),
                    "sources": self.sources.doctor()},
                "qwen_office_mode": "wireable via office.mode.activate_qwen_office",
                "excluded_requires_cloud": CLOUD_EXCLUDED,
                "unchanged": ["core/swarm.py", "core/collaboration_protocol.py",
                              "core/orchestrator.py", "API 契约快照",
                              "README 数字", "十语种 key"],
                "honest_boundary": "IM 实时连接与云端常驻需服务端, 本包只做本地可挂载/可导出的等价链路; "
                                   "ECS 强制面仍为 derived-only, 自动任务以 ECS 裁决 + 最小白名单本地执行"}


__all__ = ["Office", "Room", "Vault", "SourceHub", "CoCreateHub", "AutoTasks",
           "CLOUD_EXCLUDED", "POLICY_VERSION", "OFFICE_DDL"]
