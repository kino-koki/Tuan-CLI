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
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .capability_lease import LeaseAuthority, LeaseScope
from .decision_dossier import DecisionDossier, verify_dossier
from .delegation_chain import DelegationLedger, verify_chain
from .posture_budget import PostureBudget
from .receipt_ledger import ReceiptLedger, window_nonce
from .recovery_probe import RecoveryProbe
from .clock_guard import ClockGuard
from .argument_binding import ArgumentBinder, canonical_args
from .ledger_registry import LedgerRegistry
from .evidence_write_receipt import (SinkBleedWindow,
                                     WriteReceiptLedger)
from .seal_sequence import RestoreLedger, SealSequence, guard_restore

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


class _FidelityCtx:
    """v96 保真探针: 只读诊断上下文, 不请求任何特权。"""

    def __init__(self) -> None:
        self.session_id = ""
        self.workspace = ""
        self.diagnostic = True
        self.benign = False


class ExecutionGate:
    """会话级执行决策闸门: 唯一前置出口 + 效果回执 + 决策证明包。"""

    def __init__(self, session_id: str, *, clock: Any = None,
                 workspace: str = "") -> None:
        self.session_id = str(session_id)
        self.workspace = str(workspace)
        # v86: 恢复证据来自真实只读探测 + 一次性凭证消费, 不认口头声明。
        self.receipt_ledger = ReceiptLedger()
        self._guard_healthy = True
        self.recovery_probe = RecoveryProbe(
            chain_ok=lambda: self.verify(),
            guard_ok=lambda: self._guard_healthy,
            # v98: 证据 sink 解除凭证由真实账本自动采集, 调用方
            # 填 True 不得覆盖 (AUTOMATED_FIELDS)
            clearance_ok=self._clearance_valid)
        self.posture = PostureBudget(clock=clock,
                                     probe=self.recovery_probe,
                                     ledger=self.receipt_ledger,
                                     authority_check=self._recovery_authority_check)
        self.leases = LeaseAuthority(clock=clock)
        self.delegation = DelegationLedger()
        self.dossier = DecisionDossier(self.session_id, clock=clock)
        self._clock = clock or time.time
        self._issued: set[str] = set()
        self._decisions: dict[str, int] = {}
        # v63: 裁决 + 租约消耗必须原子 (只读工具并行执行会并发进入 before_tool)。
        # RLock 而非 Lock: before_tool 内部经 observe_bleed 会再写同一证明包。
        self._lock = threading.RLock()
        # 真实运行姿态信号的水位 (只登记增量, 防同一失败被反复计入失血预算)。
        self._signal_watermark: dict[str, int] = {}
        self._signals_seen: list[str] = []
        # 隔离后端探测较重 (可能试运行 bwrap); 节流到首次 + 每 30s 一次。
        self._signal_probe_interval = 30.0
        self._last_signal_probe = 0.0
        # v87: gate 自己的 after_tool 回执序列 (内部真值, 不冒充外部独立观测)
        self._dispatches: list[str] = []
        # v88: wall/mono 双读数时钟守卫 (异常不让传感器静默)
        self.clock_guard = ClockGuard()
        self._clock_skew_seen = False
        # v89: 裁决-实参绑定 (内容层) + 跨链纪元锚 (结构层)
        self.arguments = ArgumentBinder()
        self.ledgers = LedgerRegistry()
        self.last_concurrency_audit: dict[str, Any] | None = None
        # v92: 封条单调守卫 + 恢复动作账本 (合法封条不该是洗白券)
        self.seal_seq = SealSequence()
        self.restore_ledger = RestoreLedger()
        # v93: 逐次证据写入的因果凭证 (链内自洽 != 没有漏写)
        self.write_receipts = WriteReceiptLedger()
        self.sink_window = SinkBleedWindow()
        # v94: 证据 sink 失败标志 (degraded 仍放行 benign, 不够硬)
        self._evidence_sink_failed = False
        # v97: 当前会话由哪份封条延续而来; 有值时 _before 每次重算保真
        self._fidelity_seal: Any = None
        self._fidelity_last: dict[str, Any] = {}
        # v101: 每轮审批锚守卫结论 (只读摘要, 供离线复核)
        self._authority_guard_last: dict[str, Any] = {}
        # 第二十四轮: 闸门自己知道自己本轮拒绝了哪个工具。v104 的
        # decision 锚写进 dossier 才有离线真值, 但证据 sink 降级时
        # _receipted_append 返回 False (v93 "漏写不假装已裁决"), 锚消失;
        # 对账层因此无法区分"合法拦截"与"真绕行"。这份进程内登记**不依赖
        # 写入成功**, 是"闸门拒绝过什么"的独立真源, 上限 32 条防增长。
        self._deny_anchors: list[str] = []
        # v98: fail-closed 的合规出口 (不进 manifest/封条, 跨进程重签)
        from .sink_clearance import SinkClearance
        self.sink_clearance = SinkClearance(self)
        # 第十八轮: v99 clearance 的恢复审批豁免只在**签发时的姿态恢复
        # 窗口**有效, 不得变成任意后续失血窗口的永久授权。
        self._clearance_recovery_window = ""
        # 已消费豁免的恢复窗口 (独立一次性标记, 不占 RA 审批消费账本)
        self._clearance_waiver_consumed = ""
        # v100: 恢复审批决策锚 (fail_closed -> normal 的整窗姿态恢复)
        from .recovery_authority import RecoveryApprovalLedger
        self.recovery_approvals = RecoveryApprovalLedger()
        self._register_ledgers()

    def _register_ledgers(self) -> None:
        """v89: 声明式登记 gate 自有链 (只读 head/count 摘要)。"""
        reg = self.ledgers
        reg.register("dossier",
                     lambda: str(self.dossier.head),
                     lambda: len(self.dossier.records()),
                     instance=lambda: str(id(self.dossier)),
                     lock=self._lock)
        reg.register("posture",
                     lambda: str(self.posture.verify_chain().get("head", "")),
                     lambda: len(self.posture.chain()),
                     instance=lambda: str(id(self.posture)),
                     lock=self._lock)
        reg.register("receipt",
                     lambda: str(self.receipt_ledger.verify().get("head", "")),
                     lambda: len(self.receipt_ledger.chain),
                     instance=lambda: str(id(self.receipt_ledger)),
                     lock=self._lock)
        reg.register("clock",
                     lambda: str(self.clock_guard.verify().get("head", "")),
                     lambda: len(self.clock_guard.chain),
                     instance=lambda: str(id(self.clock_guard)),
                     lock=self._lock)
        # ArgumentBinder.verify() 返回 dataclass (不是 dict), 用属性取值
        reg.register("arguments",
                     lambda: str(self.arguments.verify().digest),
                     lambda: len(self.arguments.chain),
                     instance=lambda: str(id(self.arguments)),
                     lock=self.arguments.lock)
        reg.register("write_receipts",
                     lambda: str(self.write_receipts.verify()["head"]),
                     lambda: len(self.write_receipts.chain),
                     instance=lambda: str(id(self.write_receipts)),
                     lock=self.write_receipts.lock)
        # v101: v99/v100 新增的两条链此前漏登记 —— 把它们换成全新
        # 空实例时 registry.anchor() 全绿、v91 manifest 无落地证据、
        # v90 并发守恒不含它们, 实测可静默抹掉审批消费记录。
        # 与其余注册项同构: Callable 动态 instance + 写入该链的锁。
        reg.register("sink_clearance",
                     lambda: str(self.sink_clearance.verify()["head"]),
                     lambda: len(self.sink_clearance.chain),
                     instance=lambda: str(id(self.sink_clearance)),
                     lock=self.sink_clearance._lock)  # noqa: SLF001
        reg.register("recovery_approvals",
                     lambda: str(self.recovery_approvals.verify()["head"]),
                     lambda: len(self.recovery_approvals.chain),
                     instance=lambda: str(id(self.recovery_approvals)),
                     lock=self.recovery_approvals._lock)  # noqa: SLF001
        # v91: 注册表自身的违规 (含 enforce 首纪元锚) 接回姿态预算,
        # 与 anchor_ledgers 的手工注入互斥, 避免同一事件双重失血。
        reg.bleed_sink = self.observe_bleed

    def resume_from_seal(self, data: Any, *,
                         enforce: bool = False) -> dict[str, Any]:
        """v91: 显式 opt-in 续跑 —— 延续姿态后, 用封条清单锚定首纪元。

        顺序是**接线时抓出的真实缺陷**: v87 ``restore_gate`` 会把
        ``posture._events`` / ``_posture`` **原样覆盖**成封条值。若先
        anchor (enforce 喂回 ``ledger_reset`` 失血) 再 restore, 那次失血
        会被 restore 静默抹掉 —— 链里写过、姿态却假装没发生。因此
        restore 必须在前, 锚定在后; ``enforce=True`` 的失血落在 restore
        之后, 不会被覆盖。

        新进程的 ``LedgerRegistry`` 首纪元原本 ``prev_snap=None`` 跳过
        全部对账, 空链被当成合法健康起点; v2 封条的 ``ledger_manifest``
        提供上一会话真值。跨会话清零默认只如实登记 (不误伤正常重启),
        ``enforce=True`` 才接回制动器。``verify_seal`` 失败时不锚定,
        只走 restore 的 ``seal_corrupt`` 失血路径。首纪元已过时如实标
        ``skipped``, 不编造锚定结论。
        """
        from .session_seal import verify_seal
        check = verify_seal(data)
        restored = self.restore_from_seal(data)
        anchor: dict[str, Any] | None = None
        # v96: enforce 模式下, 落地对账不一致喂回姿态预算 (不改裁决口径)
        fid = restored.get("fidelity")
        if enforce and isinstance(fid, dict) and not fid.get("ok"):
            self.observe_bleed("restore_fidelity_gap",
                               detail=";".join(fid.get("failed_ids", []))[:180])
        if check.ok and check.version in (2, 3) \
                and not restored.get("blocked"):
            man = data.get("ledger_manifest") if isinstance(data, dict) else None
            if self.ledgers.chain == []:
                anchor = self.ledgers.anchor(from_manifest=man,
                                             enforce=enforce)
            else:
                anchor = {"ok": False, "skipped": True,
                          "epoch": len(self.ledgers.chain),
                          "reason": "first epoch already passed; "
                                    "manifest used for restore audit only"}
        return {"seal_check": check.to_dict(),
                "epoch_anchor": anchor,
                "restored": restored,
                "fidelity": fid,
                "ok": bool(check.ok and restored.get("ok")
                          and not restored.get("blocked")),
                "note": ("首纪元由封条清单锚定; 新账本如实标 rebuilt_empty"
                         if not restored.get("blocked") else
                         "封条被单调守卫拒绝, 不锚定、不延续姿态")}

    def anchor_ledgers(self) -> dict[str, Any]:
        """v89: 跨链纪元对账; v91: 由注册表自身接回制动器 (不双重失血)。"""
        a = self.ledgers.anchor()
        if not a["ok"] and self.ledgers.bleed_sink is None:
            self.observe_bleed(
                "ledger_reset",
                detail=";".join(x["rule"] + ":" + x["ledger"]
                                for x in a["violations"])[:180])
        return a

    def check_argument_binding(self, fn_name: str, fn_args: Any
                               ) -> tuple[bool, str]:
        """v89: 真实 dispatch 前重算实参; 漂移则拒绝并喂回失血。"""
        v = self.arguments.verify_dispatch(fn_name, fn_args)
        if v.ok:
            return False, ""
        rules = [x["rule"] for x in v.violations]
        self.observe_bleed("argument_drift",
                           detail=";".join(rules)[:180])
        self._record("decision", fn_name, {
            "allowed": False, "reason": "argument binding drift: "
            + ",".join(rules)[:100], "posture": self.posture.posture})
        return True, ("[裁决实参绑定拦截] 裁决与执行实参不一致 (%s), 已拒绝执行"
                      % ",".join(rules)[:100])

    @property
    def signals_seen(self) -> list[str]:
        return list(self._signals_seen)

    def _now(self) -> float:
        return float(self._clock())

    # ------------------------------------------------------------ 状态登记
    def issue_lease(self, capability: str, scope: LeaseScope, *,
                    ttl_s: float = 300.0, idle_s: float = 90.0,
                    max_uses: int = 10) -> str:
        lease = self.leases.issue(capability, scope, session_id=self.session_id,
                                  ttl_s=ttl_s, idle_s=idle_s, max_uses=max_uses)
        self._issued.add(capability)
        self._receipted_append("lease_issued", tool=capability,
                            payload={"lease_id": lease.lease_id,
                                     "scope": scope.body(), "ttl_s": ttl_s})
        return lease.lease_id

    def observe_bleed(self, kind: str, *, detail: str = "") -> str:
        """外部安全子系统把失血信号喂进来: 这是姿态制动器的真实触发口。"""
        p = self.posture.observe(kind, detail=detail)
        self._receipted_append("posture_change", payload={"posture": p, "kind": kind})
        return p

    def _safe_bleed(self, kind: str, *, detail: str = "") -> None:
        """第二十四轮: 传感器自身的失血登记失败不得让 before_tool 逃逸。

        ``before_tool`` 的契约是"任何异常 -> fail-closed 拒绝 + 登记失血",
        但三个前置传感器 except 分支直接调 ``observe_bleed``; 当 posture
        相关对象被损毁时 (第二十三轮形态), 探针异常触发的失血登记自己再抛
        一次, 异常从 before_tool 逃出, ``_before_guarded`` 与它的决策锚
        接线完全没跑 —— 只剩 ToolExecutor 的无根因兜底消息。这里如实记
        ``_guard_healthy=False`` 并继续走完 fail-closed 链路, 不静默。
        """
        try:
            self.observe_bleed(kind, detail=detail)
        except Exception as exc:  # noqa: BLE001 - 传感器异常不阻断主链
            self._guard_healthy = False
            log.error("ExecutionGate: 失血登记异常, 降级但不逃逸: %s", exc)

    def _clearance_valid(self) -> bool:
        """v98: 自动探针读真实解除凭证 (getattr 避开构造期属性排序)。"""
        sc = getattr(self, "sink_clearance", None)
        if sc is None:
            return False
        return bool(sc.current().get("valid", False))

    def recover(self, *, reason: str, reviewer: str = "",
                evidence: dict | None = None,
                approval: dict | None = None) -> str:
        p = self.posture.recover(reason=reason, reviewer=reviewer,
                                 evidence=evidence, approval=approval)
        a = self.posture.last_attestation
        self._receipted_append("recovery", payload={
            "reviewer": reviewer, "posture": p,
            "granted": bool(a.granted) if a is not None else False,
            "replay": bool(a.replay) if a is not None else False,
            "receipt": a.receipt_digest if a is not None else "",
            "sources": dict(a.sources or {}) if a is not None else {},
            "approval_digest": str(
                self.posture.last_authority.get(
                    "approval_digest", "")),
            "authority": "v99_clearance" if self.posture.last_authority.get(
                "waived") else "recovery_authority"
            if self.posture.last_authority.get("consumed") else "none"})
        return p

    def _recovery_authority_check(self, approval: Any, nonce: str,
                                  reviewer: str) -> dict[str, Any]:
        """v100: PostureBudget.recover 的审批锚回调 (注入, 不反向依赖)。

        豁免: 签发 v99 clearance 时的**同一姿态恢复窗口**视为等效审批 ——
        SC07 已经要求过真实审批决策 + delegation 授权 + 真跑写入探针,
        不该再逼用户签第二次 (否则 v98/v99 的合规出口会被重新锁死)。

        第十八轮收紧: clearance 的 nonce 是 sink 失败固有量, 而本回调的
        nonce 是 posture 失血窗口, 两套真源本不相干。旧实现只查
        ``sc.current()["valid"]`` 就无条件、无限次豁免, 于是旧窗口凭证
        可豁免后续任意新失血窗口的整窗恢复, 且完全不走 RA05 一次性
        消费 (reviewer 仍是任意字符串)。现在豁免必须同时满足:
        (1) clearance 仍有效; (2) 恢复窗口与签发时记录的窗口一致;
        (3) 该窗口的豁免未被消费过 (独立一次性标记, 不占 RA 审批账本,
        保持 v100 官方契约「豁免不逼签第二次、不额外消费审批凭证」)。
        诚实边界同上游: 不防能同时改全部账本与窗口属性的持写权限者。
        """
        sc = getattr(self, "sink_clearance", None)
        cur = sc.current() if sc is not None else {}
        bound_window = (bool(cur.get("valid"))
                        and bool(getattr(self, "_clearance_recovery_window", ""))
                        and str(nonce) == str(self._clearance_recovery_window))
        if bound_window:
            digest = str(cur.get("digest", ""))[:16]
            consumed_before = str(
                getattr(self, "_clearance_waiver_consumed", ""))
            if consumed_before != str(nonce):
                self._clearance_waiver_consumed = str(nonce)
                return {"ok": True, "waived": "v99_clearance",
                        "consumed": True, "approval_digest": digest,
                        "note": "v99 clearance 审批已成立, 等效恢复审批 "
                                "(绑定签发时恢复窗口 + 一次性消费)"}
            return {"ok": False, "consumed": False,
                    "approval_digest": digest,
                    "problems": ["v99 clearance waiver replay"],
                    "note": "同一恢复窗口的豁免凭证已消费过"}
        from .recovery_authority import verify_binding
        b = verify_binding(self, approval, nonce=nonce,
                           reviewer=str(reviewer or ""))
        consumed = self.recovery_approvals.consume(
            str(b["approval_digest"]), nonce=str(nonce),
            reviewer=str(reviewer or ""), binding_ok=bool(b["ok"]))
        out = dict(b)
        out["consumed"] = consumed
        out["ok"] = bool(b["ok"]) and consumed
        out["problems"] = list(b["problems"])
        if b["ok"] and not consumed:
            out["problems"].append("RA05 approval replay / consumption denied")
        out["approval_digest"] = str(b["approval_digest"])
        return out

    def authorize_recovery(self, *, reviewer: str = "",
                           reason: str = "",
                           grant: str = "") -> dict[str, Any]:
        """v100: 姿态恢复的**审批决策**入口, 写进 dossier 决策链。

        v99 把"解除"钉成审批锚, 但 ``PostureBudget.recover`` 仍靠
        任意 reviewer 字符串 + 自动证据就从 fail_closed 回 normal
        (实测复现)。本方法要求真实 delegation grant 显式声明
        ``posture_recovery`` capability, 把批准写成 ``decision``
        记录并绑定当前失血窗口 nonce (``receipt_ledger.window_nonce``),
        返回审批凭证供 ``recover(approval=...)`` 使用。
        """
        from .receipt_ledger import window_nonce
        from .delegation_chain import verify_chain
        from .recovery_authority import (CAPABILITY, approval_digest,
                                         approval_payload)
        rid = str(reviewer or "").strip()
        if not rid:
            return {"ok": False, "note": "恢复审批须有具名 reviewer"}
        chain = self.delegation.chain_to(str(grant or ""))
        v = verify_chain(chain) if chain else {"ok": False}
        if not chain or not v.get("ok"):
            return {"ok": False, "note": "grant 不在有效 delegation 链上"}
        if CAPABILITY not in set(str(x) for x in getattr(
                chain[-1], "capabilities", ())):
            return {"ok": False,
                    "note": "grant 未声明 %s capability" % CAPABILITY}
        nonce = window_nonce(self.posture.events())
        payload = approval_payload(reviewer=rid, reason=reason,
                                   nonce=nonce, grant=str(grant))
        if not self._receipted_append("decision", payload=payload):
            return {"ok": False, "note": "审批决策写入失败"}
        recs = [x for x in self.dossier.records()
                if str(getattr(x, "kind", "")) == "decision"
                and dict(getattr(x, "payload", {})).get("kind")
                == "posture_recovery_approval"
                and approval_digest(dict(getattr(x, "payload", {})))
                == approval_digest(payload)]
        if not recs:
            return {"ok": False, "note": "审批决策未落地"}
        return {"ok": True, "digest": approval_digest(payload),
                "seq": int(getattr(recs[-1], "seq", 0)),
                "nonce": nonce, "grant": str(grant),
                "reviewer": rid,
                "note": "恢复审批决策已写入 dossier 并绑定当前失血窗口"}

    def authorize_clearance(self, *, reviewer: str = "",
                            reason: str = "",
                            grant: str = "") -> dict[str, Any]:
        """v99: 解除 fail-closed 的**审批决策**入口, 写进 dossier 决策链。

        v98 的 SC01 只要求 reviewer 非空, 而 reviewer 是任意字符串:
        没有任何 capability、没有审批动作、没有授权来源, 凭证链与
        RF14 仍全绿; 抹掉 dossier 回执后凭证依旧有效 (实测复现)。
        本方法要求一个**真实 delegation grant** (链复核 + 显式
        ``sink_clearance`` capability), 然后把批准动作写成一条
        ``decision`` 记录并绑定当前失败窗口 nonce, 返回审批凭证供
        ``clear_sink_failure(approval=...)`` 使用。

        诚实边界: 不防能调 ``delegation_root(("sink_clearance",))``
        的持写权限者; 落地的是"审批动作必须是链内可复核、与凭证
        绑定的真实决策"。
        """
        from .clearance_authority import (CAPABILITY, approval_digest,
                                          approval_payload)
        from .delegation_chain import verify_chain
        rid = str(reviewer or "").strip()
        if not rid:
            return {"ok": False, "note": "审批须有具名 reviewer"}
        chain = self.delegation.chain_to(str(grant or ""))
        v = verify_chain(chain) if chain else {"ok": False}
        if not chain or not v.get("ok"):
            return {"ok": False, "note": "grant 不在有效 delegation 链上"}
        caps = set(str(x) for x in getattr(
            chain[-1], "capabilities", ()))
        if CAPABILITY not in caps:
            return {"ok": False,
                    "note": "grant 未声明 %s capability" % CAPABILITY}
        nonce = self.sink_clearance.window_nonce()
        payload = approval_payload(reviewer=rid, reason=reason,
                                   nonce=nonce, grant=str(grant))
        ok = self._receipted_append("decision", payload=payload)
        if not ok:
            return {"ok": False, "note": "审批决策写入失败 (凭证链不完整)"}
        recs = [x for x in self.dossier.records()
                if str(getattr(x, "kind", "")) == "decision"
                and dict(getattr(x, "payload", {})).get("approval")
                and approval_digest(dict(getattr(x, "payload", {})))
                == approval_digest(payload)]
        if not recs:
            return {"ok": False, "note": "审批决策未落地"}
        rec = recs[-1]
        return {"ok": True, "digest": approval_digest(payload),
                "seq": int(getattr(rec, "seq", 0)),
                "nonce": nonce, "grant": str(grant),
                "reviewer": rid,
                "note": "审批决策已写入 dossier 并绑定当前失败窗口"}

    def clear_sink_failure(self, *, reviewer: str = "",
                           reason: str = "",
                           approval: dict | None = None) -> dict[str, Any]:
        """v98: 解除 v94 硬 fail-closed 的**唯一**合规入口。

        v94 置位 ``_evidence_sink_failed`` 后全仓无清除路径; v95 v3
        封条又把它跨进程延续, v86 恢复凭证因规则表缺条目永远
        ``unknown``, 于是"证据 sink 失败一次 = 会话及其封条续跑永久
        锁死"。本方法先由 ``SinkClearance`` 真跑写入通道探针并签发
        绑定当前失败窗口的一次性凭证, 通过才清标志:

        - 凭证未签发 -> 标志保持置位, 返回 ok=False;
        - 签发成功 -> 清标志 + 复位失血去重窗口 + 写 ``recovery``
          回执带凭证 digest / sources;
        - **``_fidelity_seal`` 持续守卫不关闭**: v97 每轮重算保真,
          RF02 接受合规解除, RF14 校验凭证与窗口绑定。

        签发后调用 ``recover()`` 时, ``RecoveryProbe`` 自动采集
        ``sink_clearance_ok=True``, v86 ``attest_recovery`` 才能
        granted —— 恢复链至此闭环。跨进程必须重新签发。
        """
        res = self.sink_clearance.issue(reviewer=reviewer,
                                       reason=reason,
                                       approval=approval)
        if not res.get("ok"):
            return {"ok": False, "cleared": False,
                    "clearance": None, "evaluation": res["evaluation"],
                    "note": "解除凭证未签发; 标志保持置位"}
        cl = res["clearance"]
        self._evidence_sink_failed = False
        # 第十八轮: 把"免二次签发"的豁免钉在解除那一刻的姿态恢复窗口上。
        # 两套 nonce 真源 (sink 失败固有量 / posture 失血事件) 此前没有任何
        # 交叉绑定, 一次合法 clearance 可无限豁免后续任意新失血窗口的整窗
        # 姿态恢复, 且完全绕过 RA05 一次性消费 (实测复现)。
        self._clearance_recovery_window = window_nonce(self.posture.events())
        self.sink_window.clear("dossier")
        self._receipted_append("recovery", payload={
            "reviewer": str(cl["reviewer"]), "posture": self.posture.posture,
            "granted": True, "replay": False,
            "receipt": str(cl["digest"]),
            "sources": {"seal": "sink_clearance.issue",
                        "nonce": str(cl["nonce"]),
                        "approval_digest": str(cl["approval_digest"]),
                        "grant": str(cl["grant"]),
                        "probe_rounds": 3}})
        return {"ok": True, "cleared": True,
                "clearance": dict(cl),
                "evaluation": res["evaluation"],
                "fidelity_guard": "active" if self._fidelity_seal
                is not None else "inactive",
                "clearance_chain": self.sink_clearance.verify(),
                "note": "当前写入通道已恢复且失败历史已如实记账; "
                        "历史丢失证据不补, 跨进程需重新签发"}

    def delegation_root(self, capabilities: tuple[str, ...]) -> str:
        g = self.delegation.root(capabilities, agent_id=self.session_id)
        self._receipted_append("delegation", payload={"agent_id": self.session_id,
                                                   "grant": g.digest})
        return g.digest

    # ------------------------------------------------------------ 运行姿态信号桥
    def ingest_runtime_signals(self, ctx: Any = None) -> list[str]:
        """把**真实**安全子系统的失血读数喂进姿态预算 (v63 的主链闭环)。

        这是 PostureBudget 从「可运行但没人触发」变成真制动器的关键: 信号源是
        `core/runtime_posture.py` 的只读探测 (审计写失败 / 重放 / 丢弃计数、
        隔离后端可用性), 不是门禁里手敲的 observe_bleed。带水位去重: 同一累积
        计数只登记**增量**, 不因每次工具调用反复刷屏。

        诚实边界: 探测失败一律返回空 (fail-soft), 不把「读不到」伪造成「失血」;
        也不把「读不到」当成「健康证明」—— 桥接层只搬运可观测增量。
        """
        found: list[str] = []
        try:
            from . import runtime_posture as rp
        except Exception:  # noqa: BLE001 - 桥接不可用不阻断主链
            return found
        with self._lock:
            counters = (("audit_write_failed", rp.audit_failures),
                        ("evidence_chain_broken", rp.audit_replayed),
                        ("probe_timeout", rp.audit_dropped))
            for kind, fn in counters:
                try:
                    n = int(fn() or 0)
                except Exception:  # noqa: BLE001
                    continue
                prev = self._signal_watermark.get(kind, 0)
                if n > prev:
                    self._signal_watermark[kind] = n
                    # 每一次新的失败都是独立失血事件, 按真实增量次数登记;
                    # 水位保证不重复。上限防一次性巨量把姿态瞬间打穿 (detail 记全量)。
                    delta = n - prev
                    for _ in range(min(delta, 10)):
                        self.observe_bleed(kind,
                                           detail="runtime counter %d -> %d (+%d)"
                                           % (prev, n, delta))
                    found.append("%s:+%d" % (kind, delta))
            # 隔离后端: 只有「显式要求非 local 却退到 local / 不可用」才算降级,
            # 与 doctor 的 WARN 口径一致, 不因默认 auto 探测安静而误报。
            # v88: 节流基准用单调推算时间, 不受系统改时间影响
            now = self.clock_guard.now()
            if now - self._last_signal_probe >= self._signal_probe_interval:
                self._last_signal_probe = now
                try:
                    name, available, prefer = rp.effective_isolation_backend()
                    if (not available) or (prefer not in ("auto", "local", "")
                                           and name == "local"):
                        key = "isolation_degraded"
                        if key not in self._signal_watermark:
                            self._signal_watermark[key] = 1
                            self.observe_bleed(key, detail="backend=%s prefer=%s available=%s"
                                               % (name, prefer, available))
                            found.append(key)
                except Exception:  # noqa: BLE001
                    pass
            self._signals_seen.extend(found)
        return found

    # ------------------------------------------------------------ 前置裁决
    def check_clock(self) -> str:
        """v88: 时钟异常单独记失血, 并重置节流基准防传感器静默。

        水位去重: 连续异常期间只登记一次, 不每次工具调用刷屏;
        异常恢复后重新武装。不改 score()/window 语义。
        """
        state = self.clock_guard.check()
        if state == "ok":
            self._clock_skew_seen = False
            return state
        self._last_signal_probe = 0.0   # 让下一次立即重探测, 不被回拨卡死
        if not self._clock_skew_seen:
            self._clock_skew_seen = True
            self.observe_bleed(
                "clock_skew",
                detail="%s skew=%.3fs (wall/mono 双读数)" %
                       (state, self.clock_guard.last_skew))
        return state

    def before_tool(self, fn_name: str, fn_args: Any, ctx: Any) -> GateDecision:
        """唯一前置出口。任何异常 → fail-closed 拒绝 + 登记失血。"""
        with self._lock:
            # v88: 时钟异常先看, 再做任何依赖时间基准的探测
            try:
                self.check_clock()
            except Exception:  # noqa: BLE001 - 守卫异常不静默
                self._safe_bleed("guard_unwired",
                                 detail="clock_guard check failed")
            # 每次裁决前同步真实安全子系统读数: 失血即自动收紧执行边界。
            try:
                self.ingest_runtime_signals(ctx)
            except Exception as exc:  # noqa: BLE001 - 桥接异常不静默, 记为 guard 失血
                log.warning("ExecutionGate: 运行姿态桥接异常: %s", exc)
                self._guard_healthy = False
                self._safe_bleed("guard_unwired",
                                 detail="signal bridge: " + type(exc).__name__)
            decision = self._before_guarded(fn_name, fn_args, ctx)
            # v89: 每次裁决后做一次跨链纪元对账 (最后一道结构层传感器)
            try:
                self.anchor_ledgers()
            except Exception as exc:  # noqa: BLE001 - 守卫异常不静默
                log.warning("ExecutionGate: 跨链纪元对账异常: %s", exc)
                self._safe_bleed("guard_unwired",
                                 detail="ledger anchor: " + type(exc).__name__)
            return decision

    def _before_guarded(self, fn_name: str, fn_args: Any, ctx: Any) -> GateDecision:
        try:
            decision = self._before(fn_name, fn_args, ctx)
        except Exception as exc:  # noqa: BLE001 - 闸门异常一律拒绝
            log.error("ExecutionGate.before_tool(): 闸门异常, fail-closed: %s", exc)
            try:
                self._guard_healthy = False
                self.observe_bleed("guard_unwired", detail=type(exc).__name__)
            except Exception:  # noqa: BLE001
                pass
            # 第二十四轮: 旧兜底自己读 self.posture.posture, 而异常恰恰可能
            # 来自 posture 相关对象缺失 (第二十三轮形态) —— 兜底再抛一次,
            # _before_guarded 连 decision 锚都写不出, ToolExecutor 只能给
            # 一条 "[执行闸门异常] ...: AttributeError" 的无根因消息。
            # 兜底必须自身异常安全, 并用只读 chain_health 补上根因诊断。
            posture = str(getattr(getattr(self, "posture", None),
                                  "posture", ""))
            bad: list[str] = []
            try:
                from .session_seal import chain_health
                bad = list(chain_health(self).get("bad") or [])
            except Exception:  # noqa: BLE001 - 探测失败不伪造健康
                bad = ["chain_health probe failed"]
            hint = ""
            if bad:
                hint = " [守卫=gate_exception 链=%s; 修复后重试]" % (
                    ",".join(bad)[:100])
            reason = "执行闸门异常, fail-closed 拒绝" + hint
            try:
                self._record("decision", fn_name, {
                    "allowed": False, "reason": reason,
                    "posture": posture, "renewal_required": False,
                    "guard": "execution_gate_exception",
                    "rules": [], "chains": bad,
                    "exception": type(exc).__name__})
            except Exception as log_exc:  # noqa: BLE001 - 锚写不进也不静默
                log.error("ExecutionGate: fail-closed 决策锚写入异常: %s",
                          log_exc)
            self._deny_anchors.append(str(fn_name))
            del self._deny_anchors[:-32]
            return GateDecision(False, reason, posture)

        # 第二十四轮: 所有 deny 都在这个唯一出口登记进程内锚, 不依赖
        # dossier 是否写成功。v104 只给 AG06 gap 分支补了 decision 锚,
        # 而 _before 的 v93/v94/v97 三个早期 fail-closed 分支直接 return
        # GateDecision, 同样没有锚 —— 合法拦截又被对账判成绕行。
        if not decision.allowed:
            self._deny_anchors.append(str(fn_name))
            del self._deny_anchors[:-32]
        return decision

    def _record(self, kind: str, tool: str, payload: dict[str, Any]) -> bool:
        # v93: 只有真实写入成功才登记 decision 序号; 漏写不假装已裁决
        ok = self._receipted_append(kind, tool=tool, payload=payload)
        if ok and kind == "decision":
            self._decisions[tool] = len(self.dossier.records())
        return ok

    # -------------------------------------------------- v93 证据写入凭证
    def _sink_bleed(self, component: str, exc_kind: str) -> None:
        """证据写入失败喂回制动器; 同 component 只喂一次, 凭证仍逐条记。

        v94: 无论去重是否放行, 都登记 sink 失败标志与账本计数 ——
        证据写不进去必须 fail-closed, 不能只靠 degraded 软降级。
        """
        self._evidence_sink_failed = True
        try:
            self.write_receipts.note_sink_failure(exc_kind)
        except Exception as exc:  # noqa: BLE001 - 计数异常不静默
            log.error("ExecutionGate: sink 失败计数异常: %s", exc)
            self._guard_healthy = False
        if not self.sink_window.should_bleed(component):
            return
        try:
            self.observe_bleed("evidence_sink_failure",
                               detail="%s:%s" % (component, exc_kind))
        except Exception as exc:  # noqa: BLE001 - posture 已 observe, 不二次静默
            log.error("ExecutionGate: 元失血登记异常: %s", exc)
            self._guard_healthy = False

    def _receipted_append(self, kind: str, *, tool: str = "",
                          payload: dict[str, Any] | None = None) -> bool:
        """每次 dossier 写入前后发凭证; 漏写变成显式 lost 记录。

        ``expected_len`` 由写入**之前**的真实记录数 +1 得出, 是独立于
        链内 hash 的期望真值; ``confirm`` 把写入后的真实记录数钉进
        凭证, 离线重算即可发现"本该 +1 却没 +1"。
        """
        def length() -> int:
            return len(self.dossier.records())

        expected = length() + 1
        seq, bad = self.write_receipts.issue(
            "dossier", kind, expected_len=expected)
        if bad:
            # 元账本自身坏了: 不用凭证链证明凭证链, 直接 fail-closed
            self._guard_healthy = False
            self._evidence_sink_failed = True
            try:
                self.posture.observe("evidence_sink_failure",
                                     detail="meta ledger failure")
            except Exception as exc:  # noqa: BLE001
                log.error("ExecutionGate: 元账本 fail-closed 异常: %s", exc)
            return False
        kw: dict[str, Any] = {"payload": payload or {}}
        if tool:
            kw["tool"] = tool
        try:
            # 真实写入 (不可走凭证包装, 防递归)。返回 sealed record:
            # 这是"这条写入真的进链了"的**逐条**真值, 不受并发交织影响。
            rec = self.dossier.append(kind, **kw)
        except Exception as exc:  # noqa: BLE001 - 不改控制流, 但绝不静默
            self.write_receipts.lose(seq, type(exc).__name__)
            self._sink_bleed("dossier", type(exc).__name__)
            return False
        # v94: 期望/实际长度对账从"事后离线"提前到"当轮实时"。
        # append 返回 None 静默丢弃 (unknown kind / 跨会话 / 时间倒填)
        # 时不抛异常, v93 只会在 verify 里留一条 expected_len_mismatch,
        # 当轮却 lost=0 / 无失血 / 姿态 normal / dispatch 照走。
        # 用 rec.seq 而非全局 length(): 并发下 length() 会被别的线程
        # 推高, 相等比较会把正常并发误判成 silent_drop (接线时实测,
        # 40 个并行调用只剩 13 次 dispatch)。
        if rec is None:
            self.write_receipts.lose(seq, "silent_drop",
                                     actual_len=length(), floor=True)
            self._sink_bleed("dossier", "silent_drop")
            return False
        if not self.write_receipts.confirm(
                seq, int(getattr(rec, "seq", expected)), floor=True):
            self._guard_healthy = False
            self._evidence_sink_failed = True
        return True

    def _before(self, fn_name: str, fn_args: Any, ctx: Any) -> GateDecision:
        # v93: 凭证账本自身异常不走"链内自洽"那套, 直接 fail-closed
        if self.write_receipts.meta_failures:
            return GateDecision(False, "证据凭证账本异常, fail-closed 拒绝",
                                self.posture.posture)
        # v94: 证据 sink 失败后必须硬 fail-closed。degraded 仍允许
        # benign dev commands / diagnostics, 软降级挡不住后续写入,
        # 而证据链已经不完整 —— 这是 v93 实测留下的绕行路径。
        if self._evidence_sink_failed:
            return GateDecision(False, "证据写入失败, fail-closed 拒绝",
                                self.posture.posture)
        # v97: 恢复落地保真是**持续守卫**, 不是 restore 时算一次就完。
        # v96 的 assess() 只在 restore_from_seal 里跑一次; 之后把
        # _evidence_sink_failed 清掉 + 清空凭证链, benign 工具全部放行
        # (degraded 软降级只拦非 benign), 而空链 verify()['ok']=True、
        # registry 判红却没人喂失血 —— 实测复现的绕行路径。
        if self._fidelity_seal is not None:
            from .restore_fidelity import assess, snapshot_gate
            f = assess(self._fidelity_seal, snapshot_gate(self))
            self._fidelity_last = f
            if not f["ok"]:
                self.observe_bleed("restore_fidelity_gap",
                                   detail=";".join(f["failed_ids"])[:180])
                return GateDecision(False,
                                    "恢复落地保真失效, fail-closed 拒绝",
                                    self.posture.posture)
        # v101: 恢复审批锚的**运行时**守卫。v97 持续守卫绑定
        # _fidelity_seal, 只有 restore_from_seal 之后才每轮 assess();
        # 普通会话不跑保真对账, RF16 完全不生效 —— 实测把
        # recovery_approvals 换成空实例后姿态链仍有 recovery 事件
        # (独立真值), 三个 benign 却全放行且 registry 已喂 ledger_reset
        # 失血也只到 degraded (软降级挡不住 benign)。
        from .authority_guard import assess as _ag_assess
        ag = _ag_assess(self)
        self._authority_guard_last = ag
        if ag["gap"]:
            self.observe_bleed("recovery_authority_gap",
                               detail=";".join(ag["problems"])[:180])
            # v104: 与其它 deny 分支一样留下**决策锚**。此前本分支直接
            # return GateDecision, dossier 里只有 posture_change 没有
            # allowed=False 的 decision —— 一次合法拦截被 v87
            # grant_dispatch (第十九轮逐条 deny 排除) 对账判成
            # ungranted_dispatch / state=gap, 凭空多一次假阳失血与
            # "绕过闸门"的错误根因。实测: clock 链坏 -> 本分支拒绝 ->
            # denied_decisions=[] 且 reconcile 报 ungranted_dispatch。
            bad = list(ag.get("chain_health_bad") or [])
            rules = sorted(k for k, v in (ag.get("checks") or {}).items()
                           if not v)
            # v104: 统一 reason 会让人去查审批凭证, 而真实根因可能是
            # AG06 的 clock/arguments 链坏了。保留既有前缀子串以兼容
            # 静态钉住, 追加可复核的具体规则与链名作为下一步。
            hint = ""
            if rules or bad:
                hint = " [守卫=%s%s; 按具体规则修复后重试]" % (
                    ",".join(rules) or "-",
                    (" 链=" + ",".join(bad)) if bad else "")
            # 第二十四轮: 第二十轮的探测失败形态里 assess 返回
            # checks={} / chain_health_bad=[] / probe_failed=True,
            # 旧 hint 为空 -> reason 只剩通用前缀, 运维被指向"查审批凭证"
            # 而真实根因是只读传感器异常。如实把 problems 拼进诊断。
            if not hint and ag.get("probe_failed"):
                probs = [str(p) for p in (ag.get("problems") or [])][:3]
                hint = " [只读探测失败:%s; 修复守卫探测后重试]" % (
                    ";".join(probs)[:120] or "unknown")
            reason = ("恢复审批锚失效, fail-closed 拒绝" + hint)
            self._record("decision", fn_name, {
                "allowed": False, "reason": reason,
                "posture": self.posture.posture,
                "guard": "authority_guard",
                "rules": rules, "chains": bad})
            return GateDecision(False, reason, self.posture.posture)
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

        args_digest, _shape = canonical_args(fn_args)
        decision_ok = self._record("decision", fn_name, {
            "allowed": True, "reason": "gate allow", "posture": pv.posture,
            "args_digest": args_digest,
            "lease_checked": bool(cap and cap in self._issued)})
        # 只有放行的决策才登记绑定; decision_seq 与 dossier 序号一致
        # v93: 本轮才出现的元账本异常也不能放行 (发现轮即制动)
        if self.write_receipts.meta_failures:
            return GateDecision(False, "证据凭证账本异常, fail-closed 拒绝",
                                self.posture.posture)
        # v94: 本轮 decision 写入静默丢弃/异常时, 发现轮即拒绝,
        # 不 bind、不返回 allow (否则 dispatch 已经越过闸门)
        if not decision_ok or self._evidence_sink_failed:
            return GateDecision(False, "证据写入失败, fail-closed 拒绝",
                                self.posture.posture)
        self.arguments.bind(fn_name, fn_args,
                            decision_seq=self._decisions.get(fn_name, 0))
        evidence["args_digest"] = args_digest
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
            self._receipted_append("rehearsal", tool=fn_name, payload={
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
            self._dispatches.append(str(fn_name))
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

    # ------------------------------------------------------------ v87 终态 / 因果对账
    @property
    def dispatches(self) -> list[str]:
        """gate 自身 after_tool 回执序列 (只读, 不是外部独立真值)。"""
        return list(self._dispatches)

    def seal(self, *, path: str | None = None,
             created_at: float | None = None) -> dict[str, Any]:
        """显式封存会话终态; 链不自洽时如实拒绝。"""
        from .session_seal import seal_gate
        return seal_gate(self, path=path, created_at=created_at)

    def restore_from_seal(self, data: Any) -> dict[str, Any]:
        """按封条延续姿态; v92: 先过封条单调守卫, 拒绝则不覆盖姿态。

        v87 ``restore_gate`` 会把 ``posture._events`` / ``_posture``
        整体覆盖成封条值; 一份合法但**更旧更松**的封条足以把当前
        fail_closed 洗白成 normal, 且可无限重放 (实测复现)。守卫在
        restore **之前**判定, 命中 ``seal_replay`` / ``seal_rollback`` /
        ``seal_downgrade_attempt`` 即拒绝并记失血 + deny decision,
        当前姿态与失血窗口**原封不动**。
        """
        from .session_seal import restore_gate
        cur = str(self.posture.posture)
        v = guard_restore(data, current_posture=cur,
                          sequence=self.seal_seq,
                          bleed_sink=self.observe_bleed)
        if not v["seal_ok"]:
            # 损坏封条仍走 v87 的 seal_corrupt 路径
            r = restore_gate(data, self)
            self.restore_ledger.note(
                seal_digest=v["digest"], before=cur,
                after=str(self.posture.posture), decision="rejected",
                rules=v["rules"], session_id=getattr(self, "session_id", ""))
            return {**r, "monotonic": v,
                    "restore_ledger": self.restore_ledger.verify()}
        if not v["allowed"]:
            self._record("decision", "restore_from_seal", {
                "allowed": False,
                "reason": "seal monotonic guard: "
                + ",".join(v["rules"])[:100], "posture": cur})
            self.restore_ledger.note(
                seal_digest=v["digest"], before=cur, after=cur,
                decision="rejected", rules=v["rules"],
                session_id=getattr(self, "session_id", ""))
            return {"restored": False, "ok": False, "blocked": True,
                    "posture": cur, "rules": list(v["rules"]),
                    "remedies": list(v["remedies"]),
                    "monotonic": v,
                    "restore_ledger": self.restore_ledger.verify(),
                    "note": "旧/重放/更松封条不放行; 不覆盖当前姿态, "
                            "失血已登记且尝试已留痕"}
        self.seal_seq.accept(data)
        r = restore_gate(data, self)
        self.restore_ledger.note(
            seal_digest=v["digest"], before=cur,
            after=str(self.posture.posture), decision="accepted",
            rules=(), session_id=getattr(self, "session_id", ""))
        # v96: 封条声明 vs 新进程落地的跨层不变量对账 (纯函数, 可离线重算)
        from .restore_fidelity import assess, snapshot_gate
        brake_probe = None
        if bool(getattr(self, "_evidence_sink_failed", False)):
            d = self.before_tool("read_file", "{}", _FidelityCtx())
            brake_probe = not bool(d.allowed)
        fidelity = assess(data, snapshot_gate(self),
                          brake_probe=brake_probe)
        self._record("decision", "restore_fidelity", {
            "allowed": bool(fidelity["ok"]),
            "reason": "restore fidelity: %s" % (
                ",".join(fidelity["failed_ids"]) or "consistent")[:100],
            "posture": str(self.posture.posture),
            "fidelity_digest": fidelity["digest"]})
        # v97: 激活持续守卫 (放在 fidelity 算完之后, 避免 brake_probe
        # 真跑 before_tool 时守卫与尚未定稿的回执互相耦合)
        self._fidelity_seal = data
        self._fidelity_last = fidelity
        return {**r, "blocked": False, "monotonic": v,
                "fidelity_guard": "active",
                "fidelity": fidelity,
                "restore_ledger": self.restore_ledger.verify(),
                "seal_sequence": self.seal_seq.verify()}

    def concurrency_audit(self, *, n_calls: int = 0,
                          before: Any = None,
                          adjudication: Any = None) -> dict[str, Any]:
        """v90: 并行批次结束后的原子性归因 + 计数守恒 (只读, 不改裁决)。

        ``before`` 是批次前的 ``chain_atomicity.counts()`` 快照;
        不传时只做归因、如实标 ``conservation=None``, 不编造守恒结论。
        """
        from .chain_atomicity import (batch_conservation, classify,
                                      counts, delta, recompute,
                                      interleave_stats)
        adj = adjudication
        probs: list[dict[str, Any]] = []
        for obj in (adj, self.arguments, self.ledgers):
            if obj is None:
                continue
            v = obj.verify()
            probs.extend(v.violations)
        records = (list(adj.chain) if adj is not None else []) + \
                  list(self.arguments.chain) + list(self.ledgers.chain)
        verdict = classify(records, probs)
        after = counts(adjudication=adj, arguments=self.arguments,
                       ledgers=self.ledgers)
        cons = None
        if isinstance(before, dict) and n_calls > 0:
            d = delta(before, after)
            cons = batch_conservation(
                n_calls=n_calls, binds=d["binds"],
                dispatch_checks=d["dispatch_checks"],
                stage_notes=d["stage_notes"], epochs=d["epochs"])
        out = {"ok": bool(verdict["ok"] and (cons is None or cons["ok"])),
               "verdict": verdict["verdict"],
               "classification": verdict, "conservation": cons,
               "stats": interleave_stats(records),
               "counts": after,
               "verify": recompute(records, probs, verdict)}
        self.last_concurrency_audit = out
        return out

    def reconcile_dispatches(self, tool_calls: Any = None, *,
                            external: bool = False) -> dict[str, Any]:
        """授权—执行因果对账; 发现绕行/回执缺失则喂回姿态预算。

        ``tool_calls`` 应来自**独立真值** (``ToolExecutor`` 的
        ``session_append("tool_call", ...)``) 并置 ``external=True``;
        不传时只用 gate 内部回执序列, 如实标 ``external=False``,
        不写"能抓到绕过闸门"这种做不到的断言。
        """
        from .grant_dispatch import reconcile, verify_reconciliation
        calls = (self._dispatches if tool_calls is None else tool_calls)
        r = reconcile(self.dossier.records(), calls,
                      internal_dispatches=self._dispatches,
                      external=external)
        out = r.to_dict()
        out["verify"] = verify_reconciliation(
            self.dossier.records(), calls, out,
            internal_dispatches=self._dispatches, external=external)
        out["external"] = bool(external)
        out["ok"] = bool(r.ok and out["verify"]["ok"])
        # 第二十四轮: v104 在 AG06 gap 分支补的 decision 锚, 在**证据 sink
        # 降级**时写不进去 (_receipted_append 返回 False, v93 "漏写不假装
        # 已裁决")。此时 dossier 里没有 allowed=False 的 decision, 一次
        # 合法拦截被 reconcile 判成 ungranted_dispatch / state=gap —— 凭空
        # 多一次假阳失血与"绕过闸门"的错误根因, 正是 v104 声明修掉的问题
        # 在降级路径复现 (实测 decision sink down / meta ledger down 两形态)。
        # 但有独立真值能区分它与真的绕行: write_receipts 的 lost 凭证 /
        # _evidence_sink_failed 标志证明"这段窗口的决策锚不完整"。据此如实
        # 标 inconclusive, 不断言绕过, 也**不静默放行**: 仍判红、仍喂失血,
        # 只是失血根因写明"证据锚不完整, 不可判定"而非 "绕行"。
        # 注意 out["ungranted_dispatch"] 保持原值: verify_reconciliation
        # 要求随包结论与重算严格一致, 伪造清空会破坏离线复核。
        anchor_incomplete = False
        try:
            wr = getattr(self, "write_receipts", None)
            lost = int((wr.verify().get("lost", 0))
                       if wr is not None else 0)
            sink_events = sum(
                1 for e in getattr(getattr(self, "posture", None),
                                   "events", lambda: [])()
                if getattr(e, "kind", "") in (
                    "evidence_sink_failure", "guard_unwired"))
            # 只把"证据不完整能解释的"调用标 inconclusive:
            # ① 有降级真值 (lost 凭证 / 进程内 fail-closed 标志)
            # ② 数量不超过 lost 凭证 + 失血事件 + 1 (meta-ledger 形态)
            # ③ 没有其它对账异常 (after_unobserved / order / duplicate)
            # 否则一次历史 sink 故障会永久把**真绕行**洗成 inconclusive,
            # 反而削弱第十九轮的绕行检测 —— 判据必须绑独立真值, 不能凭
            # 一个永不复位的进程内标志无条件洗白。
            explainable = max(lost, sink_events) + 1
            anchor_incomplete = bool(
                (getattr(self, "_evidence_sink_failed", False) or lost > 0)
                and len(r.ungranted_dispatch) <= explainable
                and not (r.after_unobserved or r.order_breaks
                         or r.duplicate_dispatch)
                # 闸门内存真值: 这些调用必须是它本轮**亲自拒绝过**的,
                # 否则 sink 降级历史会把一次真绕行洗成 inconclusive。
                and set(r.ungranted_dispatch).issubset(
                    set(self._deny_anchors)))
        except Exception:  # noqa: BLE001 - 探测失败不伪造健康
            anchor_incomplete = False
        if anchor_incomplete and r.ungranted_dispatch:
            out["evidence_anchor_incomplete"] = True
            out["inconclusive_dispatch"] = list(r.ungranted_dispatch)
            out["state"] = "inconclusive"
            out["root_cause"] = ("evidence anchor incomplete: "
                                 "cannot assert dispatch bypass")
        if not out["ok"]:
            tag = (" [evidence-anchor incomplete: inconclusive, not bypass]"
                   if out.get("evidence_anchor_incomplete") else "")
            self.observe_bleed("grant_dispatch_gap",
                               detail=("ungranted=%s order=%s dup=%s after=%s"
                                       % (",".join(r.ungranted_dispatch),
                                          ",".join(r.order_breaks),
                                          ",".join(r.duplicate_dispatch),
                                          ",".join(r.after_unobserved)))[:140]
                                      + tag)
            self._receipted_append("decision", tool="reconcile_dispatches",
                                payload={"allowed": False,
                                         "reason": "grant-dispatch gap",
                                         "digest": r.digest})
        return out

    # ------------------------------------------------------------ 复核
    def verify(self) -> dict[str, Any]:
        return verify_dossier(self.dossier.records(), session_id=self.session_id)

    def dossier_head(self) -> str:
        return self.dossier.head
