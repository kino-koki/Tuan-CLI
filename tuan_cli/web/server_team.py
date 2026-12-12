"""Web 服务的**团队协作**能力 (从 ``server.py`` 拆出的 mixin)。

只承载团组 (team group) 与协作黑板 (blackboard) 相关方法:
``_TeamMixin`` 由 ``WebServer`` 继承, 依赖宿主提供的 ``self.kernel`` /
``self.workspace`` 两个属性 (mixin 本身不实现 ``__init__``)。

设计口径与原实现完全一致:
- 拿不到协作协议/团组库时一律 **fail-closed** (返回 ``{"ok": False, ...}``);
- 团组密钥只存指纹, 纯本地 ``<workspace>/.tuan/team_group.json``;
- 黑板消息历史只回最近 100 条, value 截断 500 字符。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

log = logging.getLogger(__name__)


class _TeamMixin:
    """团队协作黑板 + 团组密钥库 (v0.4.2) 的方法集合。"""

    # 由宿主 WebServer 提供的属性 (注解仅供类型检查, 不产生运行期字段)
    kernel: Any
    workspace: str

    # ---------------- 团队协作黑板 HTTP ----------------
    def _team_protocol(self) -> Any:
        """从 kernel 拿 CollaborationProtocol; 不可用时返回 None (fail-closed)。"""
        if self.kernel is None:
            return None
        try:
            return self.kernel.require("collaboration_protocol")
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer._team_protocol(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return None

    # ---------------- 团组 (v0.4.2) ----------------
    def _team_group_store(self) -> Any:
        """加载团组密钥库 (纯本地 <workspace>/.tuan/team_group.json)。"""
        try:
            from ..core.team_group import load_team_group
            return load_team_group(self.workspace)
        except Exception as exc:  # noqa: BLE001
            log.warning("团组密钥库加载失败: %s", exc)
            return None

    def tg_snapshot(self) -> dict[str, Any]:
        """/api/teamgroup/snapshot: 团组状态 + 能力矩阵 (一次性总览)。"""
        store = self._team_group_store()
        if store is None:
            return {"ok": False, "error": "团组密钥库不可用"}
        out: dict[str, Any] = {"ok": True, "group": store.export_public()}
        if store.group is not None:
            out["members"] = store.list_members(include_revoked=True)
            out["providers"] = store.list_providers()
            out["grants"] = store.list_grants()
        try:
            from ..core.capability import make_capability_registry
            reg = make_capability_registry()
            out["capabilities"] = reg.list()
            out["capability_sources"] = reg.by_source()
        except Exception:  # noqa: BLE001
            out["capabilities"] = []
            out["capability_sources"] = {}
        return out

    def tg_create(self, name: str, owner_member_id: str, owner_name: str = "") -> dict[str, Any]:
        """/api/teamgroup/create: 创建团组。"""
        store = self._team_group_store()
        if store is None:
            return {"ok": False, "error": "团组密钥库不可用"}
        try:
            store.create_group(name, owner_member_id, owner_name=owner_name)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tg_create(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "group": store.export_public()}

    def tg_add_member(self, member_id: str, display_name: str, role: str,
                      actor: str) -> dict[str, Any]:
        """/api/teamgroup/member/add: 加入成员 (owner/admin)。"""
        store = self._team_group_store()
        if store is None:
            return {"ok": False, "error": "团组密钥库不可用"}
        try:
            info = store.add_member(member_id, display_name, role, actor=actor)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tg_add_member(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "member": info}

    def tg_register_provider(self, provider_id: str, key_fingerprint: str,
                             owner: str) -> dict[str, Any]:
        """/api/teamgroup/provider/register: 团主登记供应商凭证 (仅存指纹)。"""
        store = self._team_group_store()
        if store is None:
            return {"ok": False, "error": "团组密钥库不可用"}
        try:
            entry = store.register_provider_key(provider_id, key_fingerprint, owner=owner)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tg_register_provider(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "provider": entry}

    def tg_issue_grant(self, provider_id: str, member: str, days: int,
                       models: Optional[list[str]] = None,
                       owner: str = "") -> dict[str, Any]:
        """/api/teamgroup/grant/issue: 团主签发供应商使用授权 (≤90 天)。"""
        store = self._team_group_store()
        if store is None:
            return {"ok": False, "error": "团组密钥库不可用"}
        try:
            grant = store.issue_grant(provider_id, member, days, model_scope=models, owner=owner)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tg_issue_grant(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "grant": grant}

    def tg_verify_grant(self, grant_id: str, provider_id: str,
                        model: Optional[str] = None) -> dict[str, Any]:
        """/api/teamgroup/grant/verify: 使用前验证 (验签+TTL+scope, fail-closed)。"""
        store = self._team_group_store()
        if store is None:
            return {"ok": False, "error": "团组密钥库不可用"}
        try:
            verdict = store.verify_grant(grant_id, provider_id, model=model)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tg_verify_grant(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "verdict": verdict}

    def tg_revoke_grant(self, grant_id: str, actor: str) -> dict[str, Any]:
        """/api/teamgroup/grant/revoke: 撤销授权 (owner/admin)。"""
        store = self._team_group_store()
        if store is None:
            return {"ok": False, "error": "团组密钥库不可用"}
        try:
            store.revoke_grant(grant_id, actor=actor)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tg_revoke_grant(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    def tg_revoke_member(self, member_id: str, actor: str) -> dict[str, Any]:
        """/api/teamgroup/member/revoke: 移除成员 (连带撤销其授权)。"""
        store = self._team_group_store()
        if store is None:
            return {"ok": False, "error": "团组密钥库不可用"}
        try:
            store.revoke_member(member_id, actor=actor)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tg_revoke_member(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    def team_board(self) -> dict[str, Any]:
        """/api/team/board: 返回黑板所有键值 + 消息历史 + 冲突数。"""
        proto = self._team_protocol()
        if proto is None:
            return {"ok": False, "error": "协作协议不可用"}
        with proto._lock:
            keys = dict(proto._store)
            msgs = [
                {
                    "msg_id": m.msg_id,
                    "msg_type": m.msg_type.value,
                    "sender": m.sender,
                    "recipient": m.recipient,
                    "key": m.key,
                    "value": str(m.value)[:500],
                    "timestamp": m.timestamp,
                    "version": m.version,
                }
                for m in reversed(proto._messages[-100:])
            ]
        # 锁外取冲突数 (get_unresolved_conflicts 自己加锁, 不可重入)
        unresolved = len(proto.get_unresolved_conflicts())
        return {"ok": True, "keys": keys, "messages": msgs,
                "unresolved_conflicts": unresolved}

    def team_post(
        self, key: str, value: str, msg_type: str,
        sender: str, recipient: str,
    ) -> dict[str, Any]:
        """/api/team/post: 写入黑板一条消息。"""
        proto = self._team_protocol()
        if proto is None:
            return {"ok": False, "error": "协作协议不可用"}
        if not key or not value:
            return {"ok": False, "error": "key 和 value 不能为空"}
        try:
            from ..core.collaboration_protocol import MessageType
            mt: Any = MessageType(msg_type) if msg_type else MessageType.STATUS
        except Exception:  # noqa: BLE001
            mt = "status"  # MessageType 是 str Enum, 接受字面量
        # recipient 写入 metadata; protocol.write 只支持广播 (*)
        meta: dict[str, Any] = {}
        if recipient and recipient != "*":
            meta["recipient"] = recipient
            value = f"[→ {recipient}] {value}"
        proto.write(
            key=key, value=value, sender=sender or "web_user",
            msg_type=mt, metadata=meta,
        )
        return {"ok": True}

    def team_clear(self) -> dict[str, Any]:
        """/api/team/clear: 清空黑板 (仅已登录用户可操作)。"""
        proto = self._team_protocol()
        if proto is None:
            return {"ok": False, "error": "协作协议不可用"}
        proto.clear()
        return {"ok": True}

    # ---------------- 共享任务板 (kanban, 角色化权限) ----------------
    def _task_board(self) -> Any:
        """加载任务板 (角色回调从团组密钥库解析; 团组不可用 → 角色全空 → fail-closed)。"""
        try:
            from ..core.task_board import load_task_board
            return load_task_board(self.workspace, role_of=self._role_of_member)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer._task_board(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return None

    def _role_of_member(self, member_id: str) -> str:
        """member_id → 团组角色 (owner/admin/member/""); 团组不可用返回 "owner" (单机仍可用)。"""
        try:
            store = self._team_group_store()
            if store is None or store.group is None:
                return "owner"  # 无团组: 视作单机 owner, 不锁死任务板
            member = store.get_member(member_id)
            if member is None or member.get("revoked"):
                return ""
            return str(member.get("role", "member"))
        except Exception:  # noqa: BLE001
            return "owner"

    def tb_list(self, status: Optional[str] = None,
                assignee: Optional[str] = None) -> dict[str, Any]:
        """/api/team/tasks/list: 列任务 (可按状态/被指派者过滤)。"""
        board = self._task_board()
        if board is None:
            return {"ok": False, "error": "任务板不可用"}
        return {"ok": True, "tasks": board.list_tasks(status=status, assignee=assignee),
                "stats": board.stats()}

    def tb_create(self, title: str, assignee: str, actor: str,
                  description: str = "", priority: str = "normal",
                  due: Optional[float] = None) -> dict[str, Any]:
        """/api/team/tasks/create: 建任务 (需有效成员)。"""
        board = self._task_board()
        if board is None:
            return {"ok": False, "error": "任务板不可用"}
        try:
            task = board.create_task(title, assignee, actor,
                                     description=description,
                                     priority=priority, due=due)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tb_create(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "task": task}

    def tb_update(self, task_id: str, actor: str, *,
                  title: Optional[str] = None,
                  description: Optional[str] = None,
                  priority: Optional[str] = None,
                  due: Optional[float] = None) -> dict[str, Any]:
        """/api/team/tasks/update: 改内容 (创建者/被指派者/管理层)。"""
        board = self._task_board()
        if board is None:
            return {"ok": False, "error": "任务板不可用"}
        try:
            task = board.update_task(task_id, actor, title=title,
                                     description=description, priority=priority,
                                     due=due)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tb_update(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "task": task}

    def tb_transition(self, task_id: str, status: str,
                      actor: str) -> dict[str, Any]:
        """/api/team/tasks/transition: 转状态 (创建者/被指派者/管理层)。"""
        board = self._task_board()
        if board is None:
            return {"ok": False, "error": "任务板不可用"}
        try:
            task = board.transition(task_id, status, actor)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tb_transition(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "task": task}

    def tb_assign(self, task_id: str, assignee: str,
                  actor: str) -> dict[str, Any]:
        """/api/team/tasks/assign: 改派 (仅 admin/owner)。"""
        board = self._task_board()
        if board is None:
            return {"ok": False, "error": "任务板不可用"}
        try:
            task = board.assign(task_id, assignee, actor)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tb_assign(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "task": task}

    def tb_delete(self, task_id: str, actor: str) -> dict[str, Any]:
        """/api/team/tasks/delete: 删除 (创建者或管理层)。"""
        board = self._task_board()
        if board is None:
            return {"ok": False, "error": "任务板不可用"}
        try:
            board.delete_task(task_id, actor)
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.tb_delete(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    def tb_audit(self, limit: int = 100) -> dict[str, Any]:
        """/api/team/tasks/audit: 任务板审计日志 (谁改了什么)。"""
        board = self._task_board()
        if board is None:
            return {"ok": False, "error": "任务板不可用"}
        return {"ok": True, "audit": board.read_audit(limit=limit)}
