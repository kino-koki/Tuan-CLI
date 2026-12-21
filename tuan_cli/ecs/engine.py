# -*- coding: utf-8 -*-
"""ECS 编排引擎: 把六个平面串成一条闭环。

    模型请求 -> 能力代理 -> 效应清单 -> 预算检查 -> 派生内核规则 ->
    COW 工作区执行 -> 证明校验 -> (不符: 终止+回滚+告警) / (一致: 账本落盘)

污点控制横切所有平面。统一入口 ECS.submit() / ECS.verify() / ECS.undo()。
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Iterable

from .contracts import (Budget, Certificate, ECSVerdict, Effect, EffectManifest,
                        ProofVerdict, Verdict)
from .planes import (BudgetPlane, CapabilityBroker, EffectPlane, ExecutionPlane,
                     ProofPlane, RecoveryPlane, TaintPlane)


class ECS:
    """效应契约沙箱。默认「观察模式」可设 observe_only=True, 不静默强制。"""

    def __init__(self, session: str = "", workspace: str = ".",
                 db: str = ":memory:", recovery_root: str = ".tuan/ecs",
                 observe_only: bool = False, disabled_rules: Iterable[str] = (),
                 allowed_hosts: Iterable[str] | None = None,
                 semantic_gate: bool = False) -> None:
        self.session = session or "ecs-session"
        self.observe_only = observe_only
        # opt-in: 第三条判据进裁决链; 关闭时 submit() 默认路径不变
        self.semantic_gate = bool(semantic_gate)
        self.broker = CapabilityBroker(self.session)
        self.effect = EffectPlane(workspace, disabled_rules)
        self.budget = BudgetPlane(db, workspace)
        self.execution = ExecutionPlane(allowed_hosts=allowed_hosts)
        self.proof = ProofPlane()
        self.recovery = RecoveryPlane(recovery_root)
        self.taint = TaintPlane()
        self.alerts: list[dict[str, Any]] = []
        self.revoked: list[str] = []

    # ---- 并立判据: 语义/结构化交叉核对 (opt-in, 不改 submit) --------------
    def cross_check_semantics(self, command: str) -> dict[str, Any]:
        """第三条判据只做交叉核对, 不改写 submit() 的既有裁决。

        返回 agreement=undeclared_semantics 时, 调用方应把该命令升级为
        ISOLATE/人工确认 —— 效应清单没标 opaque, 但语义目标尚未判定。
        """
        try:
            from .semantic_judge import cross_check  # noqa: WPS433
            return cross_check(command)
        except Exception as exc:  # noqa: BLE001
            self.alerts.append({"kind": "semantic_judge.unavailable",
                                "reason": type(exc).__name__})
            return {"command": command, "agreement": "declared_opaque",
                    "recommended": "isolate",
                    "note": "判据层不可用 -> fail-closed 交隔离",
                    "error": type(exc).__name__}

    # ---- 执行期: ISOLATE 裁决真接强隔离后端 (opt-in) ----------------------
    def execute_isolated(self, verdict: ECSVerdict, command: str = "",
                         workspace: str = ".", actor: str = "model") -> dict[str, Any]:
        """把 ISOLATE 裁决交给 strongbox 真执行, 并把证明结果并入 alerts。

        仅 ISOLATE 可走此口; 其它裁决一律 fail-closed 不执行。
        证书/清单随行, 让「实际效应 ⊆ 声明效应」在执行后真被校验,
        而不是只留在 ProofPlane 的接口里。
        """
        if verdict.action is not Verdict.ISOLATE:
            self.alerts.append({"kind": "strongbox.refused",
                                "reason": "裁决非 ISOLATE, fail-closed 不执行"})
            return {"executed": False, "enforced": False,
                    "reason": "裁决非 ISOLATE, fail-closed 不执行"}
        try:
            from .enforce import SandboxAdapter  # noqa: WPS433
            out = SandboxAdapter().execute_isolated(
                command or (verdict.manifest.command if verdict.manifest else ""),
                workspace, verdict_action="isolate",
                manifest=verdict.manifest, certificate=verdict.certificate)
        except Exception as exc:  # noqa: BLE001
            self.alerts.append({"kind": "strongbox.unavailable",
                                "reason": type(exc).__name__})
            return {"executed": False, "enforced": False,
                    "reason": "强隔离后端异常: %s (fail-closed)" % type(exc).__name__}
        if not out.get("enforced"):
            self.alerts.append({"kind": "strongbox.not_enforced",
                                "reason": out.get("reason", "核心护栏缺失")})
        elif out.get("proof") and not out["proof"].get("ok"):
            # 这份来自 strongbox 内部独立 ProofPlane; ECS 证明面的结论由
            # execute_and_verify 走 self.verify() 单独记 proof.mismatch
            self.alerts.append({"kind": "proof.strongbox_mismatch",
                                "reason": out["proof"].get("reason", "差分不符")})
        return out

    # ---- 注册期: 能力面 ---------------------------------------------------
    def register_tool(self, name: str, params: Iterable[str],
                      effect_schema: Iterable[str]) -> bool:
        return self.broker.register(name, params, effect_schema)

    # ---- 提交期: 三契约一次给齐 -------------------------------------------
    def submit(self, tool: str, args: dict[str, Any] | None = None,
               command: str = "", actor: str = "model") -> ECSVerdict:
        """模型不是「申请执行命令」, 而是「提交一份效应合同」。"""
        args = args or {}
        reasons: list[str] = []
        command = command or str(args.get("command") or args.get("cmd") or "")

        # 1) 能力面: 未声明 effect schema 的工具默认拒绝; 令牌不进模型上下文
        token = self.broker.issue(tool, args)
        if token is None:
            reasons.append("能力面: 工具未声明 effect schema 或未注册, 默认拒绝")
            return self._verdict(Verdict.DENY, command, reasons, tier=self.execution.tier)
        if not self.broker.verify(token):
            reasons.append("能力面: 令牌会话绑定校验失败")
            return self._verdict(Verdict.DENY, command, reasons, tier=self.execution.tier)

        # 横切: 污点不授权
        claims = args.get("claims")
        if isinstance(claims, dict):
            for claim in claims:
                ok, why = self.taint.authorize(str(claim))
                if not ok:
                    reasons.append(why)

        # 2) 效应面: 编译声明契约
        manifest = self.effect.compile(command, self.session)
        if manifest.opaque or manifest.unparsed:
            reasons.append("效应面: 无法静态判定 -> fail-closed, 交隔离后端或人工")
            action = Verdict.ISOLATE if not self.observe_only else Verdict.ASK
            return self._verdict(action, command, reasons, manifest=manifest,
                                 tier=self.execution.tier, needs_human=True)

        # 2.5) 第三条判据 (opt-in): 效应层没标 opaque 但语义目标尚未判定。
        #      默认关闭; 开启后 undeclared_semantics 升级为 ISOLATE/人工,
        #      不改写既有裁决逻辑, 只补上「正则补不完的结构化形状」。
        if self.semantic_gate:
            try:
                from .semantic_judge import cross_check  # noqa: WPS433
                sv = cross_check(command)
            except Exception as exc:  # noqa: BLE001
                # 判据层不可用 -> fail-closed 拒绝放行, 交隔离/人工
                sv = {"agreement": "undeclared_semantics", "hits": ["S0"],
                      "evidence": ["判据层不可用: %s" % type(exc).__name__],
                      "recommended": "isolate"}
            if sv.get("agreement") == "undeclared_semantics":
                reasons.append("语义判据: 未声明语义缺口 %s -> 交隔离/人工 (%s)" %
                               (", ".join(sv.get("hits") or []),
                                "; ".join(sv.get("evidence") or [])[:120]))
                self.execution.degrade("语义判据: 未声明语义缺口")
                action = Verdict.ISOLATE if not self.observe_only else Verdict.ASK
                return self._verdict(action, command, reasons, manifest=manifest,
                                     tier=self.execution.tier, needs_human=True)
            reasons.append("语义判据: %s (无未声明缺口)" % sv.get("agreement"))

        # 3) 可逆化改写: OS 沙箱只有 allow/deny, ECS 有第三条裁决。
        #    按命令形状命中(force / curl|sh / 覆盖写 等), 不以清单里是否已有
        #    不可逆效应为前提 —— exec+net 类破坏同样要被改写。
        rw = self.effect.rewrite(command)
        m = manifest
        if rw:
            reasons.append("效应面: 改写 %s — %s" % (rw.rule, rw.reason))
            # 证书签改写后的实际清单(不是原命令), 否则证明面必然差分不符
            m = EffectPlane.mark_reversible(
                self.effect.compile(rw.rewritten, self.session), rw)

        # 4) 硬红线: 灾难类硬约束, 优先级高于预算。
        #    改写能成立的(force-with-lease / 隔离下载)已消除灾难语义, 不再 DENY;
        #    改写不了的(rm -rf /)在 _catastrophic_target 里被挡掉, 由红线收口。
        effective_cmd = rw.rewritten if rw else command
        if self.effect.is_hard_redline(effective_cmd):
            reasons.append("效应面: 灾难类硬约束, 优先级高于预算")
            return self._verdict(Verdict.DENY, command, reasons, manifest=m,
                                 tier=self.execution.tier)

        # 横切: 近期上下文含污点 + 不可逆效应 -> 强制人工确认
        tainted = self.taint.recently_tainted()
        if tainted and m.has_irreversible():
            reasons.append("污点控制: 近期上下文含污点, 不可逆效应强制人工确认")
            return self._verdict(Verdict.ASK, command, reasons, manifest=m,
                                 tier=self.execution.tier, rewrite=rw,
                                 tainted=True, needs_human=True)

        # 5) 预算面: 单调递增, 超额不是直接拒绝而是降级
        delta = self.budget.measure(m)
        snap = self.budget.snapshot(self.session)
        over = snap.exceeded_by(delta)
        if over:
            reasons.append("预算面: 超额 %s -> 降级(隔离/人工确认/更省替代)" % ", ".join(over))
            self.execution.degrade("预算超额")
            return self._verdict(Verdict.ISOLATE, command, reasons, manifest=m,
                                 budget=snap, delta=delta, tier=self.execution.tier,
                                 rewrite=rw, tainted=tainted, needs_human=True)

        # 6) 执行面: 按本次清单派生最紧规则
        unlisted = self.execution.unlisted_hosts(m)
        if unlisted:
            reasons.append("执行面: 白名单外域名 %s -> 交隔离/人工确认" % ", ".join(unlisted))
            self.execution.degrade("未登记域名")
            return self._verdict(Verdict.ISOLATE, command, reasons, manifest=m,
                                 budget=snap, delta=delta, tier=self.execution.tier,
                                 rewrite=rw, tainted=tainted, needs_human=True)
        try:
            rules = self.execution.derive(m)
            reasons.append("执行面: 派生 %s 规则集 (每条命令独立, 结束即销毁)" % self.execution.platform)
        except Exception as exc:
            self.execution.degrade("规则派生失败: %s" % exc)
            reasons.append("执行面: 派生失败, 已如实降级到 %s" % self.execution.tier)
            rules = {}
        self.last_rules = rules

        # 7) 证明面: 执行前证书写入 append-only 事件总线
        cert = self.proof.issue(m, self.session)
        reasons.append("证明面: 证书 %s 已签发" % cert.cert_id[:10])

        action = (Verdict.REWRITE if rw else Verdict.ALLOW) if not self.observe_only else Verdict.ASK
        return ECSVerdict(action=action, manifest=m, certificate=cert,
                          budget=snap, delta=delta, reasons=tuple(reasons),
                          rewrite=rw, tainted=tainted, tier=self.execution.tier,
                          needs_human=action is Verdict.ASK)

    def _verdict(self, action: Verdict, command: str, reasons: list[str],
                 manifest: EffectManifest | None = None,
                 budget: Budget | None = None, delta: dict[str, int] | None = None,
                 tier: str = "", rewrite=None, tainted: bool = False,
                 needs_human: bool = False) -> ECSVerdict:
        m = manifest or EffectManifest(command=command, session=self.session)
        return ECSVerdict(action=action, manifest=m, certificate=None,
                          budget=budget or self.budget.snapshot(self.session),
                          delta=delta or {}, reasons=tuple(reasons), rewrite=rewrite,
                          tainted=tainted, tier=tier or self.execution.tier,
                          needs_human=needs_human)

    # ---- 执行期 -----------------------------------------------------------
    def commit(self, verdict: ECSVerdict) -> Budget:
        """执行前扣减预算(只增); 同时把改写/删除目标按效应落账以便回滚。"""
        b = self.budget.commit(self.session, verdict.delta)
        step = verdict.certificate.cert_id[:10] if verdict.certificate else ""
        targets: list[tuple[Effect, str]] = []
        # 改写场景: 先把「被移走/被覆盖的原始目标」落账, 补上 shell 副作用不可回滚的短板
        if verdict.rewrite and verdict.rewrite.rule == "delete_to_trash":
            mm = re.search(r"\brm\s+-[a-z]*r[a-z]*\s+(\S+)", verdict.rewrite.original)
            if mm:
                orig = os.path.abspath(mm.group(1))
                targets.append((Effect("delete", orig, reversible=True,
                                       note="ecs-rewrite:delete_to_trash"), orig))
        for e in verdict.manifest.effects:
            if e.kind in ("delete", "write", "persist") and e.target:
                targets.append((e, e.target))
        seen: set[str] = set()
        for e, tgt in targets:
            if tgt in seen:
                continue
            seen.add(tgt)
            try:
                with open(tgt, "rb") as f:
                    blob = self.recovery.store(f.read(8 * 1024 * 1024))
            except Exception:
                blob = self.recovery.store(b"")
            self.recovery.record(e, blob, tgt, step=step, session=self.session)
        return b

    # ---- 闭环: 真执行 -> 真证明 -> 不符即终止/回滚/吊销/告警 ------------
    def execute_and_verify(self, verdict: ECSVerdict, command: str = "",
                           workspace: str = ".") -> dict[str, Any]:
        """ISOLATE 裁决真起强隔离子进程, 再用本 ECS 的证明面验收。

        前几轮三套装置各自能跑, 但没串起来:
          * strongbox.execute 内部 new ProofPlane().verify, 事件不进
            self.proof.bus, ECS.doctor 的 proof_events 不会因真执行增长;
          * ECS.verify 的「不符即终止+回滚+吊销令牌+告警」只被单测直接调,
            从未接过真实执行产生的 observed。
        本方法把两者接上: 用 strongbox 的**真文件树 SHA-256 差分**当
        observed, 走 self.verify() 的完整闭环 (含 recovery.undo), 并如实
        回填 proof_events / alerts / revoked。

        没有执行前证书 (ISOLATE 裁决通常 certificate=None) 时不伪造证书:
        明确报 proof_not_verifiable + 告警, 保持 fail-closed。
        """
        cmd = command or (verdict.manifest.command if verdict.manifest else "")
        out = self.execute_isolated(verdict, command=cmd, workspace=workspace)
        # strongbox 内部独立 ProofPlane 的结论另存, 不覆盖 ECS 证明面结论
        strongbox_proof = out.pop("proof", None)
        if not out.get("executed"):
            out["loop"] = "not_executed"
            out["proof"] = {"ok": False, "reason": "未执行, 证明面无对象可验收"}
            out["strongbox_proof"] = strongbox_proof
            self.alerts.append({"kind": "proof.no_execution",
                                "reason": out.get("reason", "执行被拒")})
            return out
        if verdict.certificate is None:
            out["loop"] = "proof_not_verifiable"
            out["proof"] = {"ok": False,
                            "reason": "ISOLATE 裁决无执行前证书, fail-closed 不伪造证书"}
            out["strongbox_proof"] = strongbox_proof
            self.alerts.append({"kind": "proof.no_certificate",
                                "reason": "真执行已发生但无证书可验收"})
            return out
        # strongbox 已给出 observed: ["write:path", "delete:path", ...]
        observed: list[dict[str, Any]] = []
        try:
            # strongbox.StrongboxResult.to_dict() 的字段名是 "observed";
            # "strongbox_observed" 是 SandboxManager._execute_strongbox 的
            # SandboxExecResult 字段名, 早期版本读错导致 observed 恒为空,
            # 漏报场景被 ECS.verify 误判 "声明覆盖实际效应" (假绿)。
            for item in (out.get("observed") or out.get("strongbox_observed") or []):
                kind, _, target = str(item).partition(":")
                if kind in ("write", "delete", "read", "exec", "net", "persist"):
                    observed.append({"kind": kind, "target": target})
        except Exception as exc:  # noqa: BLE001
            self.alerts.append({"kind": "proof.observed_parse_failed",
                                "reason": type(exc).__name__})
            observed = []
        ev = ("filetree-hash-diff", "proxy_access.jsonl", "sandbox_deny.jsonl")
        pv = self.verify(verdict, observed, evidence=ev)
        out["loop"] = "verified" if pv["ok"] else "mismatch_closed"
        out["proof"] = pv["proof"]
        out["actions"] = list(pv["actions"])
        out["proof_events"] = len(self.proof.bus)
        # 两份证据并列保留, 便于对照是否一致 (不互相覆盖、不挑好看的报)
        out["strongbox_proof"] = strongbox_proof
        return out

    # ---- 验收期: 证明面 fail-closed ---------------------------------------
    def verify(self, verdict: ECSVerdict,
               observed: Iterable[Effect | dict[str, Any]],
               evidence: Iterable[str] = ()) -> dict[str, Any]:
        """执行后差分。不符即: 杀进程树 -> 回滚 COW 层 -> 吊销令牌 -> 告警 -> 记入 bench。"""
        if verdict.certificate is None:
            return {"ok": False, "reason": "无执行前证书, fail-closed", "actions": []}
        pv = self.proof.verify(verdict.certificate, verdict.manifest, observed, evidence)
        actions: list[str] = []
        if not pv.ok:
            actions = ["terminate-process-tree", "rollback-cow-layer",
                       "revoke-capability-token", "alert", "record-in-bench"]
            self.revoked.append(verdict.certificate.cert_id)
            self.alerts.append({"kind": "proof.mismatch",
                                "cert": verdict.certificate.cert_id,
                                "undeclared": list(pv.undeclared), "ts": time.time()})
            undone = self.recovery.undo("step",
                        verdict.certificate.cert_id[:10] if verdict.certificate else "")
            actions.append("rollback-%d-effects" % len(undone))
        else:
            actions = ["ledger-commit"]
        return {"ok": pv.ok, "proof": pv.to_dict(), "actions": actions,
                "reason": pv.reason}

    # ---- 恢复期 -----------------------------------------------------------
    def undo(self, granularity: str = "step", value: str = "") -> list[dict[str, Any]]:
        return self.recovery.undo(granularity, value)

    # ---- 可观测性 ---------------------------------------------------------
    def doctor(self) -> dict[str, Any]:
        return {"policy_version": "ecs-p0-1", "session": self.session,
                "observe_only": self.observe_only,
                "semantic_gate": self.semantic_gate,
                "planes": ["capability", "effect", "budget", "execution", "proof", "recovery"],
                "crosscut": "taint",
                "tools_registered": len(self.broker.describe_tools()),
                "tools_rejected": list(self.broker.rejections),
                "budget": self.budget.snapshot(self.session).to_dict(),
                "execution": self.execution.doctor(),
                "proof_events": len(self.proof.bus),
                "recovery": self.recovery.stats(),
                "taint_recent": self.taint.recently_tainted(),
                "alerts": len(self.alerts),
                "honest_boundary": "面对带内核漏洞的恶意原生代码, 任何纯软件方案都打不过微虚机; "
                                   "ECS 是控制平面, 跑不可信代码应把执行面切到微虚机后端"}
