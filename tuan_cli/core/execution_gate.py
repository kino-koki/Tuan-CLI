# -*- coding: utf-8 -*-
"""执行决策闸门 (Execution Gate) —— 把独特能力层真正接进工具执行主链路。

## 这一步解决什么

v60/v61 的租约 / 委托链 / 彩排 / 姿态预算 / IEC / 决策证明包此前都是
**可运行、可复核、但只在门禁里自证**的闭环: 主执行链 ``ToolExecutor`` 并不知道
它们存在。安全能力停在「旁路绿」是最典型的纸面接线。本模块提供统一前置闸门,
由 ``ToolExecutor._execute_single`` 在既有 ``_security_gate_check`` 之后、
``_dispatch`` 之前调用; 执行后由 ``after_tool`` 落效果回执。

## 裁决顺序 (姿态优先于命令级, 全部 fail-closed)

1. ``PostureBudget.gate()`` —— 安全子系统失血时, 姿态级预算先收紧执行边界;
2. ``DelegationLedger.chain_to()`` —— 若 ctx 带 ``delegation_digest``, 复核祖先链;
3. ``LeaseAuthority.check()`` —— **仅当该 capability 显式颁发过租约**时核验;
   过期 / 耗尽 / 作用域放大 / 跨会话给 ``renewal_required`` 并拒绝 (续租而非静默);
4. ``RehearsalEngine`` —— 仅当 ctx 显式要求 ``rehearsal_requested`` 时跑副本彩排,
   把字节级后果报告写进证明包, 不自动对每条命令跑 (性能与诚实边界);
5. 每一步决策 (含允许) 都写成 ``DecisionDossier`` 的一条 ``decision`` 记录,
   执行后补 ``effect`` 回执, 整条会话可离线复核时序与因果。

## 兼容既有行为 (很重要)

- 未显式颁发租约的能力 **不拦**: 老路径没有租约体系, 默认拒绝会让 CLI 全瘫;
- 未登记失血信号时姿态为 ``normal``, 一律放行;
- 无 ``delegation_digest`` 时不做委托校验;
- 彩排默认关闭;
- 闸门构造 / 裁决过程**任何异常都 fail-closed 拒绝**, 并把
  ``guard_unwired`` 失血信号喂回姿态预算 —— 制动器坏了不许静默放行。

诚实边界: 闸门是裁决与证据层, 不替代 L0–L3 滤网 / 硬红线 / OS 隔离;
证明包证明链没被改写, 不证明运行时没绕开写入口; 纯内存、不联网、不落盘用户状态。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from .capability_lease import LeaseAuthority, LeaseScope
from .decision_dossier import DecisionDossier, verify_dossier
from .delegation_chain import DelegationLedger, verify_chain
from .posture_budget import PostureBudget

log = logging.getLogger(__name__)

__all__ = ["GateDecision", "ExecutionGate"]

# 工具名 → 受租约约束的 capability 名 (显式映射, 不猜测)
_CAPABILITY_OF: dict[str, str] = {
    "run_shell": "Bash", "bash": "Bash", "shell": "Bash",
    "write_file": "Write", "edit_file": "Edit", "str_replace": "Edit",
    "read_file": "Read",
    "web_fetch": "Web", "web_search": "Web",
}


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    reason: str
    posture: str = "normal"
    renewal_required: bool = False
    evidence: dict[str, Any] = field(default_factory=dict)

    def body(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "reason": self.reason,
                "posture": self.posture, "renewal_required": self.renewal_required,
                "evidence": self.evidence}


class ExecutionGate:
    """会话级执行决策闸门: 唯一前置出口 + 效果回执 + 决策证明包。"""

    def __init__(self, session_id: str, *, clock: Any = None,
                 workspace: str = "") -> None:
        self.session_id = str(session_id)
        self.workspace = str(workspace)
        self.posture = PostureBudget(clock=clock)
        self.leases = LeaseAuthority(clock=clock)
        self.delegation = DelegationLedger()
        self.dossier = DecisionDossier(self.session_id, clock=clock)
        self._clock = clock or time.time
        self._issued: set[str] = set()
        self._decisions: dict[str, int] = {}

    def _now(self) -> float:
        return float(self._clock())

    # ------------------------------------------------------------ 状态登记
    def issue_lease(self, capability: str, scope: LeaseScope, *,
                    ttl_s: float = 300.0, idle_s: float = 90.0,
                    max_uses: int = 10) -> str:
        lease = self.leases.issue(capability, scope, session_id=self.session_id,
                                  ttl_s=ttl_s, idle_s=idle_s, max_uses=max_uses)
        self._issued.add(capability)
        self.dossier.append("lease_issued", tool=capability,
                            payload={"lease_id": lease.lease_id,
                                     "scope": scope.body(), "ttl_s": ttl_s})
        return lease.lease_id

    def observe_bleed(self, kind: str, *, detail: str = "") -> str:
        """外部安全子系统把失血信号喂进来: 这是姿态制动器的真实触发口。"""
        p = self.posture.observe(kind, detail=detail)
        self.dossier.append("posture_change", payload={"posture": p, "kind": kind})
        return p

    def recover(self, *, reason: str, reviewer: str = "") -> str:
        p = self.posture.recover(reason=reason, reviewer=reviewer)
        self.dossier.append("recovery", payload={"reviewer": reviewer})
        return p

    def delegation_root(self, capabilities: tuple[str, ...]) -> str:
        g = self.delegation.root(capabilities, agent_id=self.session_id)
        self.dossier.append("delegation", payload={"agent_id": self.session_id,
                                                   "grant": g.digest})
        return g.digest

    # ------------------------------------------------------------ 前置裁决
    def before_tool(self, fn_name: str, fn_args: Any, ctx: Any) -> GateDecision:
        """唯一前置出口。任何异常 → fail-closed 拒绝 + 登记失血。"""
        try:
            return self._before(fn_name, fn_args, ctx)
        except Exception as exc:  # noqa: BLE001 - 闸门异常一律拒绝
            log.error("ExecutionGate.before_tool(): 闸门异常, fail-closed: %s", exc)
            try:
                self.observe_bleed("guard_unwired", detail=type(exc).__name__)
            except Exception:  # noqa: BLE001
                pass
            self._record("decision", fn_name, {
                "allowed": False, "reason": "gate failure (fail-closed)",
                "posture": self.posture.posture, "renewal_required": False})
            return GateDecision(False, "执行闸门异常, fail-closed 拒绝",
                                self.posture.posture)

    def _record(self, kind: str, tool: str, payload: dict[str, Any]) -> None:
        self.dossier.append(kind, tool=tool, payload=payload)
        if kind == "decision":
            self._decisions[tool] = len(self.dossier.records())

    def _before(self, fn_name: str, fn_args: Any, ctx: Any) -> GateDecision:
        diag = bool(getattr(ctx, "diagnostic", False))
        benign = bool(getattr(ctx, "benign", False))
        pv = self.posture.gate(is_benign=benign or self._is_benign(fn_name),
                               is_diagnostic=diag)
        evidence: dict[str, Any] = {"posture_score": round(pv.score, 3)}
        if not pv.allowed:
            self._record("decision", fn_name, {
                "allowed": False, "reason": pv.reason, "posture": pv.posture})
            return GateDecision(False, pv.reason, pv.posture, True, evidence)

        # 委托链: 仅在 ctx 显式带 grant digest 时校验
        dg = getattr(ctx, "delegation_digest", "")
        if dg:
            chain = self.delegation.chain_to(str(dg))
            checked = verify_chain(chain) if chain else {"ok": False}
            evidence["delegation_chain"] = len(chain)
            if not checked.get("ok") or not chain:
                self._record("decision", fn_name, {
                    "allowed": False, "reason": "delegation grant unknown or invalid",
                    "posture": pv.posture})
                return GateDecision(False, "委托授权不可复核, 拒绝执行",
                                    pv.posture, True, evidence)

        # 能力租约: 只对显式颁发过的 capability 生效
        cap = _CAPABILITY_OF.get(fn_name, "")
        if cap and cap in self._issued:
            scope = self._lease_scope(fn_args, ctx)
            lv = self.leases.check(cap, scope, session_id=self.session_id)
            evidence["lease_id"] = lv.lease_id
            if not lv.allowed:
                self._record("decision", fn_name, {
                    "allowed": False, "reason": lv.reason, "posture": pv.posture,
                    "renewal_required": True})
                return GateDecision(False, lv.reason, pv.posture, True, evidence)
            # 消耗一次使用 (状态迁移进租约链)
            self.leases.use(cap, scope, session_id=self.session_id)

        # 反事实彩排: 仅显式请求, 且必须在 decision 之前写入证明包
        if getattr(ctx, "rehearsal_requested", False) and self.workspace:
            self._rehearse(fn_name, ctx, evidence)

        self._record("decision", fn_name, {
            "allowed": True, "reason": "gate allow", "posture": pv.posture,
            "lease_checked": bool(cap and cap in self._issued)})
        return GateDecision(True, "gate allow", pv.posture, False, evidence)

    @staticmethod
    def _is_benign(fn_name: str) -> bool:
        # 与既有 safety_engine.is_benign_dev_command 同口径的最小子集:
        # 只读 / 常规开发动作视为 benign, 彩排与网络类不在此列。
        return fn_name in ("read_file", "git_status", "pytest", "lint", "doctor")

    def _lease_scope(self, fn_args: Any, ctx: Any) -> LeaseScope:
        goal = str(getattr(ctx, "goal_digest", "") or "")
        workspace = str(getattr(ctx, "workspace", "") or self.workspace)
        return LeaseScope(goal_digest=goal, workspace=workspace)

    def _rehearse(self, fn_name: str, ctx: Any, evidence: dict[str, Any]) -> None:
        try:
            from .rehearsal import RehearsalEngine
            rep = RehearsalEngine(self.workspace).rehearse(
                getattr(ctx, "rehearsal_argv", ()) or (), timeout=15.0)
            self.dossier.append("rehearsal", tool=fn_name, payload={
                "created": list(rep.created), "modified": list(rep.modified),
                "deleted": list(rep.deleted),
                "surprising": bool(rep.verdict()["surprising"]),
                "before": rep.before_digest, "after": rep.after_digest})
            evidence["rehearsal_surprising"] = bool(rep.verdict()["surprising"])
        except Exception as exc:  # noqa: BLE001 - 彩排失败只登记, 不改裁决口径
            log.warning("ExecutionGate._rehearse(): 彩排不可用: %s", exc)
            evidence["rehearsal_error"] = type(exc).__name__

    # ------------------------------------------------------------ 效果回执
    def after_tool(self, fn_name: str, result: Any) -> None:
        """执行后落一条可复核的效果回执 (不含正文, 只含状态摘要)。"""
        try:
            text = str(result)[:200]
            self._record("effect", fn_name, {
                "status": "ok" if not text.startswith(("[已禁用]", "[已限流]", "[安全")) else "denied",
                "len": len(str(result))})
        except Exception as exc:  # noqa: BLE001 - 证据层异常不阻断主流程, 但登记失血
            log.warning("ExecutionGate.after_tool(): 回执失败: %s", exc)
            try:
                self.observe_bleed("evidence_chain_broken", detail=type(exc).__name__)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------ 复核
    def verify(self) -> dict[str, Any]:
        return verify_dossier(self.dossier.records(), session_id=self.session_id)

    def dossier_head(self) -> str:
        return self.dossier.head
