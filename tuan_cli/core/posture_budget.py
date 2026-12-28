# -*- coding: utf-8 -*-
"""姿态降级预算 (Posture Budget) —— 安全子系统自身失血时, 自动收紧执行边界。

## 为什么这层几乎没人做成可运行闭环

Harness 的论文与工程都在强调「检测是传感器, 不是制动器」。但几乎所有实现里,
**安全子系统自己的故障** 只是被记一条计数: 审计写失败累加 ``audit_failures``、
隔离后端降级到 ``local`` 打一条 WARN、探针超时记日志 —— 主流程照跑, 用户不
盯 doctor 就不知道, 而此时「可审计 / 强隔离 / 有证据」这些前提实际上已经不
成立。等于制动器坏了, 车还在按原来的速度开。

本模块把「子系统健康」变成**可消耗的预算**与**自动姿态切换**:

* 五类失血信号 (审计写失败 / 隔离降级 / 探针超时 / guard 未接线 / 证据链断裂)
  各带权重与滑动窗口, 累计分超过 ``degraded_at`` → ``degraded``,
  超过 ``fail_closed_at`` → ``fail_closed``;
* ``gate()`` 按姿态给出单一出口: ``normal`` 放行; ``degraded`` 只放行
  benign 开发命令 (与 ``safety_engine.is_benign_dev_command`` 同口径, 由调用方
  传入 ``is_benign``); ``fail_closed`` 只剩 doctor 类只读诊断可过;
* 恢复**不自动**: 必须显式 ``recover(reason, reviewer)``, 并写入带哈希的审计
  链 (``prev`` / ``digest``), 防止「悄悄把姿态调回去」;
* 窗口单调过期, 不后台线程、不联网、不落盘用户状态 (可选内存账本)。

与既有层的分工:
* ``audit_failures`` 计数 / doctor WARN = **观测**; 本模块 = **制动器**;
* L0–L3 滤网 / 硬红线 = 命令级裁决; 本模块 = 全仓姿态级预算, 优先级更高
  (姿态 fail_closed 时任何非诊断命令都不进入滤网);
* 不替代 fail-closed 的既有单点规则, 而是把它们从「各自打日志」收口成
  「共享一份可复核的失血预算」。

诚实边界:
* 姿态默认本机进程内状态, 重启即回 normal; 审计链同样是进程内账本,
  未落盘时**不会**自动跨进程存在。v87 起可显式 ``gate.seal()`` 封存终态
  并用 ``gate.restore_from_seal()`` 延续姿态; 未封存时不假装跨进程持久;
* 权重与阈值是**工程默认值**, 不是形式化安全证明, 可按部署调整;
* 不主动杀进程、不改配置、不联网, 只通过 ``gate`` 给裁决。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["BleedEvent", "PostureVerdict", "PostureBudget", "BLEED_WEIGHTS"]

BLEED_WEIGHTS: dict[str, float] = {
    "audit_write_failed": 3.0,
    "isolation_degraded": 2.0,
    "probe_timeout": 1.0,
    "guard_unwired": 4.0,
    "evidence_chain_broken": 4.0,
    # v80: CUA 证据质量恶化也是安全子系统失血 (由 ExperienceLoop 通过
    # 可选 bleed_sink 注入, 例如 core.execution_gate.observe_bleed)
    "cua_stale_evidence": 2.0,
    "cua_channel_failure": 2.5,
    "cua_capability_gap": 1.0,
    # v87: 会话封条损坏 / 授权-执行因果对账发现绕行, 都是制动器级失血
    "seal_corrupt": 4.0,
    "grant_dispatch_gap": 4.0,
    # v88: 时钟异常 / 多级裁决阶段异常 —— 制动器级失血
    "clock_skew": 4.0,
    "gate_stage_gap": 4.0,
    # v89: 裁决-实参漂移 (内容层) / 账本被静默换新实例 (结构层)
    "argument_drift": 4.0,
    "ledger_reset": 4.0,
    # v92: 封条重放 / 回滚 / 拿旧松封条洗白当前制动器
    "seal_monotonic_violation": 4.0,
    # v93: 证据 sink 写入失败 (链内自洽看不出的漏写)
    "evidence_sink_failure": 4.0,
    # v96: 封条声明状态与恢复落地对账不一致 (enforce 模式才喂)
    "restore_fidelity_gap": 3.0,
    # v101: 运行时审批锚缺口 (换空消费账本 / 漏登记新链)
    "recovery_authority_gap": 4.0,
    # v102: 封条链健康声明落地不一致 (不直达 fail_closed, 如实收紧)
    "seal_chain_verdict_gap": 3.0,
    # 终审: 封条版本降级裁掉 sink 状态, 但封条自身失血窗口如实留有
    # 证据 sink 失败事件 —— 不得靠"legacy 不含该字段"清零 v95 制动器
    "seal_sink_state_downgrade": 4.0,
}

_POSTURES = ("normal", "degraded", "fail_closed")


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class BleedEvent:
    kind: str
    weight: float
    at: float
    detail: str = ""


@dataclass(frozen=True)
class PostureVerdict:
    allowed: bool
    posture: str
    reason: str
    score: float
    recovery_required: bool = False

    def body(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "posture": self.posture,
                "reason": self.reason, "score": round(self.score, 3),
                "recovery_required": self.recovery_required}


class PostureBudget:
    """失血预算 + 姿态状态机 + 显式恢复审计链。"""

    def __init__(self, *, degraded_at: float = 4.0, fail_closed_at: float = 9.0,
                 window_s: float = 600.0, clock: Any = None,
                 probe: Any = None, ledger: Any = None,
                 authority_check: Any = None) -> None:
        self._degraded_at = float(degraded_at)
        self._fail_closed_at = float(fail_closed_at)
        self._window = float(window_s)
        self._clock = clock or time.time
        self._events: list[BleedEvent] = []
        self._posture = "normal"
        self._chain: list[dict[str, Any]] = []
        # v86: 可选注入真实证据探针与防重放凭证账本; 都未注入时保持 v85 行为。
        self.probe = probe
        self.ledger = ledger
        # v100: 由 gate 注入的恢复审批锚回调 (approval, nonce, reviewer) -> dict
        # 底层类不反向依赖 gate; 未注入时保持 v86 行为 (直接构造 PostureBudget
        # 的既有测试/门禁不受影响)。
        self._authority_check = authority_check
        self.last_authority: dict[str, Any] = {}
        self.last_attestation: Any = None

    def _now(self, now: float | None = None) -> float:
        return float(now if now is not None else self._clock())

    def _record(self, kind: str, posture: str, detail: str, at: float) -> None:
        prev = self._chain[-1]["digest"] if self._chain else ""
        body = {"kind": kind, "posture": posture, "detail": detail,
                "at": at, "prev": prev}
        body["digest"] = _sha(_canon(body) + prev.encode("utf-8"))
        self._chain.append(body)

    def observe(self, kind: str, *, detail: str = "",
                now: float | None = None) -> str:
        """登记一次失血信号, 返回切换后的姿态。未知 kind 按最高权重 fail-closed 处理。"""
        t = self._now(now)
        weight = BLEED_WEIGHTS.get(kind)
        if weight is None:
            kind, weight, detail = "guard_unwired", BLEED_WEIGHTS["guard_unwired"], \
                "unknown bleed kind -> fail-closed conservative: " + kind
        self._events.append(BleedEvent(kind, weight, t, detail[:200]))
        old = self._posture
        self._posture = self._posture_for(self.score(t), old)
        if self._posture != old:
            self._record("posture_change", self._posture,
                         "%s -> %s (%s)" % (old, self._posture, detail[:120]), t)
        else:
            self._record("bleed", self._posture, kind + ": " + detail[:120], t)
        return self._posture

    def _posture_for(self, score: float, old: str) -> str:
        if score >= self._fail_closed_at:
            return "fail_closed"
        if score >= self._degraded_at:
            return "degraded"
        # 单调: 一旦升级, 窗口内不因过期自动降级回 normal (需显式 recover)
        if old in ("degraded", "fail_closed"):
            return old
        return "normal"

    def score(self, now: float | None = None) -> float:
        t = self._now(now)
        self._events = [e for e in self._events if t - e.at <= self._window]
        return sum(e.weight for e in self._events)

    @property
    def posture(self) -> str:
        return self._posture

    def events(self) -> list[BleedEvent]:
        return list(self._events)

    def chain(self) -> list[dict[str, Any]]:
        return [dict(x) for x in self._chain]

    def gate(self, *, is_benign: bool = False, is_diagnostic: bool = False,
             now: float | None = None) -> PostureVerdict:
        """单一出口: 姿态优先于命令级裁决。"""
        t = self._now(now)
        s = self.score(t)
        p = self._posture
        if p == "fail_closed":
            return PostureVerdict(is_diagnostic, p,
                                 "fail_closed: only read-only diagnostics allowed", s, True)
        if p == "degraded":
            return PostureVerdict(bool(is_benign or is_diagnostic), p,
                                 "degraded: only benign dev commands / diagnostics", s, True)
        return PostureVerdict(True, p, "normal", s)

    def recover(self, *, reason: str, reviewer: str = "",
                now: float | None = None,
                evidence: dict[str, Any] | None = None,
                approval: dict[str, Any] | None = None) -> str:
        """v85: 恢复必须逐项出示失血来源的已解除证据, 不再凭一句话回 normal。

        原实现只要 ``reason`` 非空就整窗清空并一步回 ``normal``：
        哈希链只防"悄悄调回去", 不防"无证据调回去"。现在：

        * 有 ``evidence`` 且 ``verify_recovery`` 判定 granted → 回 normal,
          链里记凭证 digest；
        * 否则**只降一档** (fail_closed → degraded), 不清空事件窗口,
          链里如实记 ``unverified_recovery`` 与 missing/unknown 清单。
        """
        from .receipt_ledger import attest_recovery, window_nonce
        if not reason.strip():
            raise ValueError("recovery requires an explicit reason")
        t = self._now(now)
        kinds = [e.kind for e in self._events]
        nonce = window_nonce(self._events)
        check = attest_recovery(kinds, reviewer=reviewer, reason=reason,
                                probe=self.probe,
                                caller_evidence=evidence,
                                nonce=nonce, ledger=self.ledger)
        self.last_attestation = check
        # v100: v86 的 granted 只表示"自动证据齐备 + reviewer 非空";
        # 而 reviewer 是任意字符串。fail_closed/degraded -> normal 的整窗
        # 姿态恢复必须另有**审批决策锚** (真实 delegation 授权 + dossier
        # 决策 + 窗口绑定 + 一次性消费)。实测缺口: 三次规则表内失血到
        # fail_closed, recover(reviewer="anyone...") 直接回 normal,
        # dossier 审批决策数=0, clearance=0 —— v99 的 SC07 被完全绕过。
        auth: dict[str, Any] = {"ok": True, "skipped": True,
                                "note": "no authority_check injected"}
        granted = bool(check.granted)
        if check.granted and self._authority_check is not None:
            auth = self._authority_check(approval, nonce, reviewer) or {}
            granted = bool(auth.get("ok"))
        self.last_authority = auth
        if granted:
            self._events = []
            self._posture = "normal"
            src = ",".join(sorted(set(
                (check.sources or {}).values())))[:110]
            # v100: 审批 digest 标记放最前且不被 src 截断, 供
            # RF16 对真实 recovery 事件做独立绑定复核。
            mark = ("recovery_authority=%s " %
                    str(auth["approval_digest"])[:16]
                    ) if auth.get("approval_digest") else ""
            src = (mark + src)[:160]
            self._record("recovery", "normal",
                         "reviewer=%s reason=%s receipt=%s sources=%s"
                         % (reviewer[:60], reason[:110],
                            check.receipt_digest, src), t)
        else:
            old = self._posture
            # 只降一档; 已经是 degraded 就原地不动, 绝不静默回 normal
            self._posture = ("degraded" if old == "fail_closed" else old)
            why = ("replay_rejected" if check.replay
                   else "authority_unverified_recovery"
                   if (check.granted and not granted) else "unverified")
            detail = ("reviewer=%s reason=%s %s: missing=%s unknown=%s "
                      "unavailable=%s overrides=%s"
                      % (reviewer[:60], reason[:80], why,
                         ",".join(check.missing)[:110],
                         ",".join(check.unknown)[:60],
                         ",".join(check.unavailable)[:60],
                         ",".join(check.override_rejected)[:60]))
            if why == "unverified_recovery" and auth.get("problems"):
                detail += (" authority=%s"
                           % ",".join(str(x) for x in auth["problems"])[:90])
            self._record(("%s_recovery" % why) if check.replay
                         else ("unverified_recovery"
                               if why == "unverified"
                               else "authority_unverified_recovery"),
                         self._posture, detail, t)
        return self._posture

    def verify_chain(self) -> dict[str, Any]:
        problems: list[str] = []
        prev = ""
        for i, e in enumerate(self._chain):
            body = {k: v for k, v in e.items() if k != "digest"}
            expect = _sha(_canon(body) + prev.encode("utf-8"))
            if e["digest"] != expect:
                problems.append("seq %d digest mismatch" % i)
            if e["prev"] != prev:
                problems.append("seq %d prev mismatch" % i)
            prev = e["digest"]
        return {"ok": not problems, "count": len(self._chain),
                "head": prev, "problems": problems[:20]}
