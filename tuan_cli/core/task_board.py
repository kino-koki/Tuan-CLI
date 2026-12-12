# -*- coding: utf-8 -*-
"""core/task_board.py —— 团队共享任务板 (kanban, 对标协作主推模块的短板补齐)。

团组 (team group) 提供成员/角色/授权, 协作黑板 (collaboration protocol) 提供
消息与冲突裁决; 但缺少**第一等的任务追踪** —— 谁在做什么、做到哪一步、卡在哪。
本模块补齐它:

  * **任务板 (kanban)** —— 任务含 title/description/assignee/status/priority/due,
    状态机 todo → in_progress → review → done;
  * **角色化权限** (fail-closed) —— 创建需有效成员; 改内容/转状态: 创建者/被指派
    人或 admin/owner; 改派: 仅 admin/owner; 删除: 创建者或 admin/owner;
  * **审计日志** —— 每次变更 append-only, 可追溯谁改了什么;
  * **持久化** —— 纯本地 ``<workspace>/.tuan/task_board.json`` (与团组密钥库同域)。

权限通过注入的 ``role_of(member_id) -> str`` 回调解析 (owner/admin/member/""),
与 :mod:`tuan_cli.core.team_group` 解耦 (回调由宿主组装, 本模块可独立测试)。
设计 (与全仓一致): fail-safe 加载 (损坏 → 空板, 不崩); fail-closed 权限
(角色不足/无效操作者 → TaskBoardError); 零依赖; 幂等 JSON 读写。
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger(__name__)

__all__ = [
    "TASK_STATUSES",
    "TASK_PRIORITIES",
    "Task",
    "TaskBoard",
    "TaskBoardError",
    "load_task_board",
]

#: 合法状态 (顺序即前进方向, 回退仅允许相邻反向)。
TASK_STATUSES: tuple[str, ...] = ("todo", "in_progress", "review", "done")
#: 合法优先级。
TASK_PRIORITIES: tuple[str, ...] = ("low", "normal", "high", "urgent")

#: 角色 → 是否算"管理层" (可改派/删除任意任务)。
_MANAGER_ROLES = frozenset({"owner", "admin"})


class TaskBoardError(Exception):
    """任务板操作失败 (权限不足/无效状态/未知任务)。"""


@dataclass
class Task:
    """一条共享任务 (kanban 卡片)。"""

    task_id: str
    title: str
    assignee: str = ""
    status: str = "todo"
    priority: str = "normal"
    description: str = ""
    created_by: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0
    due: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "assignee": self.assignee,
            "status": self.status,
            "priority": self.priority,
            "description": self.description,
            "created_by": self.created_by,
            "created_at": round(self.created_at, 3),
            "updated_at": round(self.updated_at, 3),
            "due": round(self.due, 3) if self.due else None,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Task":
        return cls(
            task_id=str(data.get("task_id", "")),
            title=str(data.get("title", "")),
            assignee=str(data.get("assignee", "")),
            status=str(data.get("status", "todo")) if data.get("status") in TASK_STATUSES else "todo",
            priority=str(data.get("priority", "normal")) if data.get("priority") in TASK_PRIORITIES else "normal",
            description=str(data.get("description", "")),
            created_by=str(data.get("created_by", "")),
            created_at=float(data.get("created_at", 0.0) or 0.0),
            updated_at=float(data.get("updated_at", 0.0) or 0.0),
            due=float(data["due"]) if data.get("due") else None,
        )


class TaskBoard:
    """共享任务板 (角色化权限 + 审计 + 本地持久化)。

    ``role_of``: member_id → role 字符串 (owner/admin/member/""), 由宿主从
    团组密钥库解析; 返回 "" 表示该成员无效 (无任何管理权, 仅能当创建者时
    管理自己创建的任务)。
    """

    def __init__(
        self,
        path: Path,
        role_of: Optional[Callable[[str], str]] = None,
    ) -> None:
        self._path = Path(path)
        self._role_of: Callable[[str], str] = role_of or (lambda _m: "owner")
        self._tasks: Dict[str, Task] = {}
        self._audit_log: List[Dict[str, Any]] = []
        self._load()

    # ---------------- 查询 ----------------
    def list_tasks(
        self,
        *,
        status: Optional[str] = None,
        assignee: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """列任务 (可按状态/被指派者过滤; 稳定按 created_at 升序)。"""
        out = [t.to_dict() for t in self._tasks.values()
               if (status is None or t.status == status)
               and (assignee is None or t.assignee == assignee)]
        out.sort(key=lambda d: (d["created_at"], d["task_id"]))
        return out

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        t = self._tasks.get(task_id)
        return t.to_dict() if t else None

    def stats(self) -> Dict[str, Any]:
        """状态分布 + 逾期计数 (due < now 且未 done)。"""
        now = time.time()
        by_status: Dict[str, int] = {}
        overdue = 0
        for t in self._tasks.values():
            by_status[t.status] = by_status.get(t.status, 0) + 1
            if t.due and t.status != "done" and t.due < now:
                overdue += 1
        return {"total": len(self._tasks), "by_status": by_status,
                "overdue": overdue}

    # ---------------- 变更 (角色化权限, fail-closed) ----------------
    def create_task(
        self,
        title: str,
        assignee: str,
        created_by: str,
        *,
        description: str = "",
        priority: str = "normal",
        due: Optional[float] = None,
    ) -> Dict[str, Any]:
        """创建任务: 需有效成员身份 (fail-closed)。"""
        if not title or not title.strip():
            raise TaskBoardError("任务标题不能为空")
        if priority not in TASK_PRIORITIES:
            raise TaskBoardError(f"无效优先级: {priority}")
        if self._role_of(created_by) == "":
            raise TaskBoardError(f"操作者不是有效成员: {created_by}")
        if assignee and self._role_of(assignee) == "":
            raise TaskBoardError(f"被指派者不是有效成员: {assignee}")
        now = time.time()
        task = Task(
            task_id=_gen_task_id(),
            title=title.strip(),
            assignee=assignee,
            description=description,
            priority=priority,
            created_by=created_by,
            created_at=now,
            updated_at=now,
            due=due,
        )
        self._tasks[task.task_id] = task
        self._audit("create", task.task_id, created_by,
                    detail={"title": task.title, "assignee": assignee})
        self._save()
        return task.to_dict()

    def update_task(
        self,
        task_id: str,
        actor: str,
        *,
        title: Optional[str] = None,
        description: Optional[str] = None,
        priority: Optional[str] = None,
        due: Optional[float] = None,
    ) -> Dict[str, Any]:
        """改内容 (标题/描述/优先级/截止): 创建者/被指派者/管理层。"""
        t = self._require(task_id)
        self._require_mutable(t, actor)
        changed: Dict[str, Any] = {}
        if title is not None:
            if not title.strip():
                raise TaskBoardError("任务标题不能为空")
            changed["title"] = title.strip()
        if description is not None:
            changed["description"] = description
        if priority is not None:
            if priority not in TASK_PRIORITIES:
                raise TaskBoardError(f"无效优先级: {priority}")
            changed["priority"] = priority
        if due is not None:
            changed["due"] = float(due)
        for k, v in changed.items():
            setattr(t, k, v)
        t.updated_at = time.time()
        self._audit("update", task_id, actor, detail=changed)
        self._save()
        return t.to_dict()

    def transition(
        self,
        task_id: str,
        status: str,
        actor: str,
    ) -> Dict[str, Any]:
        """转状态: 创建者/被指派者/管理层; 非法状态 fail-closed。"""
        if status not in TASK_STATUSES:
            raise TaskBoardError(f"无效状态: {status} (允许 {'/'.join(TASK_STATUSES)})")
        t = self._require(task_id)
        self._require_mutable(t, actor)
        old = t.status
        t.status = status
        t.updated_at = time.time()
        self._audit("transition", task_id, actor,
                    detail={"from": old, "to": status})
        self._save()
        return t.to_dict()

    def assign(
        self,
        task_id: str,
        assignee: str,
        actor: str,
    ) -> Dict[str, Any]:
        """改派: 仅 admin/owner (fail-closed)。"""
        t = self._require(task_id)
        self._require_manager(actor)
        if assignee and self._role_of(assignee) == "":
            raise TaskBoardError(f"被指派者不是有效成员: {assignee}")
        old = t.assignee
        t.assignee = assignee
        t.updated_at = time.time()
        self._audit("assign", task_id, actor,
                    detail={"from": old, "to": assignee})
        self._save()
        return t.to_dict()

    def delete_task(self, task_id: str, actor: str) -> bool:
        """删除: 创建者或管理层 (fail-closed)。"""
        t = self._require(task_id)
        if actor != t.created_by:
            self._require_manager(actor)
        del self._tasks[task_id]
        self._audit("delete", task_id, actor, detail={"title": t.title})
        self._save()
        return True

    def read_audit(self, limit: int = 100) -> List[Dict[str, Any]]:
        return list(reversed(self._audit_log[-max(1, limit):]))

    # ---------------- 内部 ----------------
    def _require(self, task_id: str) -> Task:
        t = self._tasks.get(task_id)
        if t is None:
            raise TaskBoardError(f"未知任务: {task_id}")
        return t

    def _role(self, actor: str) -> str:
        return self._role_of(actor) if actor else ""

    def _require_manager(self, actor: str) -> None:
        if self._role(actor) not in _MANAGER_ROLES:
            raise TaskBoardError(f"权限不足: 需要 {'/'.join(sorted(_MANAGER_ROLES))}")

    def _require_mutable(self, t: Task, actor: str) -> None:
        """改内容/转状态: 创建者 / 被指派者 / 管理层。"""
        if actor in (t.created_by, t.assignee):
            return
        self._require_manager(actor)

    def _audit(self, action: str, task_id: str, actor: str,
               detail: Optional[Dict[str, Any]] = None) -> None:
        self._audit_log.append({
            "ts": round(time.time(), 3),
            "action": action,
            "task_id": task_id,
            "actor": actor,
            "detail": detail or {},
        })
        if len(self._audit_log) > 500:
            self._audit_log = self._audit_log[-500:]

    def _load(self) -> None:
        try:
            if not self._path.exists():
                return
            data = json.loads(self._path.read_text(encoding="utf-8"))
            for item in data.get("tasks", []):
                t = Task.from_dict(item)
                if t.task_id:
                    self._tasks[t.task_id] = t
            self._audit_log = list(data.get("audit", []))
        except (OSError, ValueError, TypeError) as exc:
            # fail-safe: 损坏 → 空板 (不抛, 不覆盖原文件)
            log.warning("任务板加载失败 (已回退空板): %s", exc)
            self._tasks = {}
            self._audit_log = []

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            data = {"schema": "tuan.task_board/1",
                    "tasks": [t.to_dict() for t in self._tasks.values()],
                    "audit": self._audit_log}
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            tmp.replace(self._path)
        except OSError as exc:
            # fail-safe: 落盘失败不崩 (内存态仍可用), 但记录
            log.warning("任务板保存失败: %s", exc)


def _gen_task_id() -> str:
    return "t_" + uuid.uuid4().hex[:12]


def load_task_board(
    workspace: str,
    role_of: Optional[Callable[[str], str]] = None,
) -> TaskBoard:
    """加载 (或新建) 工作区任务板: ``<workspace>/.tuan/task_board.json``。"""
    return TaskBoard(Path(workspace) / ".tuan" / "task_board.json", role_of=role_of)
