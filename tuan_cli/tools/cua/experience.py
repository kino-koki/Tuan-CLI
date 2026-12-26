# -*- coding: utf-8 -*-
"""CUA 体验闭环层：一次运行必须给得出「做成没有 / 卡在哪 / 下一步怎么走」。

此前主链路的体验断点是真实存在的，不是包装问题：

- ``CuaAgent._detail_of`` 返回的是静态路径文案（"逐行流式执行 +
  四队列 + 抢占状态机"），完全不消费 ``RuntimeReport.trace``；用户跑完
  一次任务拿到的是描述，不是结论。
- ``Runtime._step`` 的 deny 只往 trace 写 ``reason``，闸门已算出的
  ``Decision.alternative`` 在主链路结果里彻底丢失；用户看到"被拒"却
  不知道怎么继续。
- ``EffectVerifier`` 已经把每个动作的 confirmed / no_change / ambiguous
  写进审计总线，但 ``HandleResult`` / ``status()`` 都不带它 —— 连点三次
  点空了，外层依然只看到"执行成功 3 步"。
- ``override`` / ``interrupt`` 直接切新计划或停机，上一次运行没有可续跑
  摘要；插一句话之后上下文全丢。

本模块补四件事，全部只**观测、判定与建议**，不改命令轨迹、不改闸门
判定、不自动重放已执行动作（重放会产生二次真实副作用，属红线）：

1. ``Outcome`` 运行结果卡：achieved / partial / blocked / stalled /
   cancelled，带 evidence（效果计数、拒绝原因、耗时、trace 尾部）、
   一句话 human_summary 与置信度。
2. ``NextBestAction`` 可执行恢复手册：把 deny / probe_block /
   cannot_locate / no_planner / 中断 / 卡住 映射成具体 command / config /
   human 动作 + 原因 + 是否无副作用，而不是空泛文案。
3. ``Checkpoint`` 续跑检查点：压缩已执行命令、卡住位置、续跑提示；
   ``resume()`` 明确 advisory 模式，只刷新无副作用观察并给出提示。
4. ``ExperienceLoop`` 统一挂到 agent，结果卡进 ``HandleResult.detail``
   与 ``status()``，override / stop 前自动落检查点。

用法::

    loop = ExperienceLoop().attach(agent)
    outcome = loop.debrief("点开设置", handle_result)
    loop.playbook("用户未确认敏感动作")
    agent.resume()

判据诚实：dry-run / 无真实帧时效果判 ambiguous 而非 confirmed，
不谎称成功；恢复建议的 ``safe`` 只表示"该建议本身无副作用"，不表示
"照做一定成"。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from . import diag
from . import cross_ledger_invariants
from .advice_executability import AdviceExecutability, assess
from .advice_forecast import forecast, report as forecast_report
from .perception_health import PerceptionHealth
from .remedy_ledger import RemedyLedger
from .contract_scope import ContractScope, criteria_digest
from .failure_taxonomy import arbitrate, report as failure_taxonomy_report
from .outcome_attestation import (attest, report as attestation_report,
                                  Attestation)
from .capability_preflight import CapabilityPreflight
from .contract_compiler import ContractCompiler
from .effort_ledger import EffortLedger
from .evidence_fusion import EvidenceFusion
from .observation_freshness import ObservationFreshness
from .resume_integrity import ResumeIntegrity
from .playbook_memory import PlaybookMemory
from .session_timeline import SessionTimeline
from .task_contract import Criterion, ProgressLedger
from .viewport_drift import DriftGuard

# 运行结果终态
ACHIEVED = "achieved"
PARTIAL = "partial"
BLOCKED = "blocked"
STALLED = "stalled"
CANCELLED = "cancelled"

BLOCK_REASONS = frozenset({
    "cannot_locate_conservative_block", "no_planner_configured",
})
CANCEL_REASONS = frozenset({
    "stop", "interrupted_during_confirm", "epoch_invalid", "interrupted",
})
# runtime._run_stream 正常结束也会写 reason, 不能把 "done"/"stream_ended"
# 误当异常; 以前 `not reason` 的达成判据实际上永远不成立。
NORMAL_END_REASONS = frozenset({"done", "stream_ended"})


@dataclass
class NextBestAction:
    """一条能直接执行/照做的下一步，不是安慰性文案。"""
    kind: str = "command"          # command | config | human | resume
    action: str = ""
    why: str = ""
    safe: bool = True              # 该建议本身无副作用
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "action": self.action, "why": self.why,
                "safe": self.safe, "source": self.source}


@dataclass
class Outcome:
    """一次 handle 的可判定结论。"""
    status: str = PARTIAL
    goal: str = ""
    human_summary: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    next_best: NextBestAction | None = None
    confidence: str = "low"        # high | medium | low
    t: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "goal": self.goal,
                "human_summary": self.human_summary,
                "evidence": self.evidence,
                "next_best": self.next_best.to_dict() if self.next_best else None,
                "confidence": self.confidence, "t": round(self.t, 4)}


@dataclass
class Checkpoint:
    """可续跑摘要；**不**包含可自动重放的有副作用动作。"""
    goal: str = ""
    epoch: int = 0
    done_lines: list[str] = field(default_factory=list)
    blocked_at: str = ""
    reason: str = ""
    resume_hint: str = ""
    replay_safe: bool = False
    t: float = 0.0
    # v81: 落点环境指纹 (续跑一致性契约对账用)
    env_fingerprint: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"goal": self.goal, "epoch": self.epoch,
                "done_lines": list(self.done_lines),
                "blocked_at": self.blocked_at, "reason": self.reason,
                "resume_hint": self.resume_hint,
                "replay_safe": self.replay_safe, "t": round(self.t, 4),
                "env_fingerprint": dict(self.env_fingerprint)}


# ---------------------------------------------------------------- 恢复手册
#: reason / 判据 -> (kind, action, why, safe, source)
_PLAYBOOK: dict[str, tuple[str, str, str, bool, str]] = {
    "cannot_locate_conservative_block": (
        "command", "observe",
        "单帧定位失败是保守拒绝而非盲点；强制重取屏后再用控件树编号定位", True,
        "vision_locate"),
    "no_planner_configured": (
        "config", "tuan setup 配置 planner，或改用固定命令（tuan help quickstart）",
        "没有规划器时主链路直接拒绝，不假装能跑", True, "planner"),
    "用户未确认敏感动作": (
        "human", "在确认窗口批准该动作，或改用闸门给出的安全替代",
        "硬红线不放宽；YOLO 也只自动批准确认环节", True, "safety_gate"),
    "动作预算耗尽": (
        "config", "调高 max_actions 后重新发起，或拆成多个短任务",
        "动作预算是防失控上限，不允许静默绕过", True, "safety_gate"),
    "动作速率限制": (
        "command", "wait 500",
        "速率限制是防抖保护，等待即可恢复；行协议 wait 需要整数 ms，"
        "不写'后重试'这类解析不了的自然语言", True, "safety_gate"),
    "probe_block": (
        "command", "observe",
        "稳定性探针判此动作高风险；重取屏后换更保守的路径", True, "probe"),
    "no_change": (
        "command", "observe",
        "动作后画面与控件树均未变化：检查坐标/权限，或改用控件树编号定位", True,
        "action_effect"),
    "ambiguous": (
        "config", "接入真实帧源或切换非 dry-run 后端后重跑",
        "无真实帧可比对，效果不可判定，不谎称成功", True, "action_effect"),
    "stale_evidence": (
        "command", "observe",
        "屏幕证据已过期（超时未重取屏或连续复用旧观测）：重取屏后再判，"
        "过期证据不会证实目标契约；行协议 observe 不带 --force 假参数"
        "（强制取屏由 observe 直调承担）",
        True, "observation_freshness"),
    "channel_failure": (
        "config", "修复/接入 ax_provider / ocr_provider / 帧源后重跑",
        "ax/ocr 双通道连续无信号 (传感器故障): 单纯重取屏或重试动作"
        "不会恢复信号, 不把'没看到条件'伪装成'任务卡住'",
        True, "perception_health"),
    "rebind_contract": (
        "config", "重新编译或显式绑定当前目标的完成契约",
        "契约落点目标与当前目标不一致：旧目标的完成条件不得判本轮达成，"
        "可用 handle(auto_contract=True) 或重新 set_contract",
        True, "contract_scope"),
    "resume_mismatch": (
        "command", "observe",
        "检查点与当前环境不一致：先重取屏并重新核对目标与完成条件，"
        "必要时重新落检查点后再规划，不按旧 hint 盲目续跑；"
        "observe 行命令不带假 --force 参数（强制取屏由 observe 直调承担）",
        True, "resume_integrity"),
    "preflight_impossible": (
        "config", "接入缺失后端或改用可证实的完成条件",
        "开工前能力对账判为 impossible：部分完成条件在当前后端上物理上"
        "永不可能被证实，不产生徒劳轨迹",
        True, "capability_preflight"),
    "budget_stop": (
        "human", "连续多个动作未推进任何契约条件：停止重试同一路径，"
        "重取屏 / 核对坐标与权限 / 确认是否切错界面后再决定",
        "基于轨迹的停止条件，不是文案升级", True, "effort_ledger"),
    "context_switch": (
        "command", "observe",
        "界面疑似已切换：先回到目标应用/窗口，再强制重取屏；切走期间的观测"
        "不会证实目标契约", True, "viewport_drift"),
    "interrupted_during_confirm": (
        "resume", "resume",
        "确认窗口被打断；续跑不重放已执行动作，避免二次副作用", True, "interrupt"),
    "stop": (
        "resume", "resume",
        "用户停机；续跑只给上下文与建议，不自动重放", True, "interrupt"),
    "epoch_invalid": (
        "resume", "resume",
        "插话使 epoch 失效；新 epoch 下重新规划，不重放旧动作", True, "override"),
}


def playbook(reason: str, *, alternative: str = "", source: str = "") -> NextBestAction:
    """把原因映射成一条具体可执行的下一步；未知原因也有保守兜底。"""
    key = (reason or "").strip()
    hit = _PLAYBOOK.get(key)
    if hit is None:
        # 子串匹配: 闸门 reason 常带 "；" 拼接的多条原因
        for k, v in _PLAYBOOK.items():
            if k and k in key:
                hit = v
                break
    if hit is None:
        return NextBestAction(
            "command", "observe",
            "原因未收录于恢复手册，保守重取屏后再决定；不猜测、不盲目前进",
            True, source or "fallback")
    kind, action, why, safe, src = hit
    if alternative and kind == "human":
        action = "在确认窗口批准该动作，或改用安全替代: " + alternative
    return NextBestAction(kind, action, why, safe, source or src)


class ExperienceLoop:
    """挂在 CuaAgent 上的体验闭环；不改轨迹、不改闸门。"""
    name = "cua_experience"

    def __init__(self, *, stall_after: int = 2) -> None:
        self.agent: Any = None
        self.stall_after = max(1, int(stall_after))
        self.outcomes: list[Outcome] = []
        self.checkpoints: list[Checkpoint] = []
        self.stats = {"debriefs": 0, "achieved": 0, "partial": 0,
                      "blocked": 0, "stalled": 0, "cancelled": 0,
                      "playbooks": 0, "checkpoints": 0, "resumes": 0,
                      "advice_adopted": 0, "advice_resolved": 0,
                      "advice_escalations": 0, "remedy_escalations": 0}
        # v76: 可选任务契约 / 建议采纳闭环
        self.contract: ProgressLedger | None = None
        self.adoptions: list[dict[str, Any]] = []
        # v77: 自然语言契约自动编译 + 会话级体验时间线
        self.compiler = ContractCompiler()
        self.compilations: list[dict[str, Any]] = []
        self.timeline = SessionTimeline()
        # v78: 界面漂移守卫 + 可迁移经验剧本 (只读先验)
        self.drift = DriftGuard()
        self.playbook = PlaybookMemory()
        # v79: 跨通道融合 / 动作预算归因 / 会话移交 (均可选、只读)
        self.fusion: EvidenceFusion | None = None
        self.effort = EffortLedger()
        # v80: 能力预检 / 观测新鲜度 / 安全姿态联动 (均可选、只读)
        self.preflight = CapabilityPreflight()
        self.resume_integrity = ResumeIntegrity()
        self.advice_exec = AdviceExecutability()
        self.perception_health = PerceptionHealth()
        self.remedy = RemedyLedger()
        self.attestations: list[Attestation] = []
        self.freshness: ObservationFreshness | None = None
        self.bleed_sink: Any = None
        self._last_advice: NextBestAction | None = None
        self._prev_status: str = ""
        self._repeat_count: int = 0
        self._resumes_at_debrief: int = 0

    def attach(self, agent: Any) -> "ExperienceLoop":
        self.agent = agent
        agent.experience = self
        self.timeline.bus = self.timeline.bus or getattr(agent, "bus", None)
        self.drift.bus = self.drift.bus or getattr(agent, "bus", None)
        self.playbook.bus = self.playbook.bus or getattr(agent, "bus", None)
        self.effort.bus = self.effort.bus or getattr(agent, "bus", None)
        self.preflight.bus = self.preflight.bus or getattr(agent, "bus", None)
        self.resume_integrity.bus = getattr(agent, "bus", None)
        self.perception_health.bus = getattr(agent, "bus", None)
        self.remedy.bus = getattr(agent, "bus", None)
        # v76 真接线: runtime 每次 post_action_verify 后都会调
        # effect_hooks 里的 (cmd, obs)。这样契约消费的是**真实观测**,
        # 不是另造一次 observe, 也不改命令轨迹。
        rt = getattr(agent, "runtime", None)
        if rt is not None:
            hooks = getattr(rt, "effect_hooks", None)
            if hooks is None:
                hooks = []
                rt.effect_hooks = hooks
            if self.on_effect not in hooks:
                hooks.append(self.on_effect)
        return self

    # ------------------------------------------------------ v76 任务契约
    def _epoch(self) -> int:
        ctrl = getattr(self.agent, "controller", None)
        ep = getattr(ctrl, "epoch", 0)
        return int(ep() if callable(ep) else (ep or 0))

    def set_contract(self, criteria: list[Criterion], *,
                     stall_after: int = 3,
                     bound_goal: str | None = None) -> ProgressLedger:
        """启用可选目标契约；未调用时 v75 行为逐字不变。

        v82: ``bound_goal`` 非空时把契约绑定到落点目标/epoch, 之后目标
        变化会被 ``check_scope`` 判为 mismatched 并阻断屏幕证实。
        """
        self.contract = ProgressLedger(criteria, stall_after=stall_after,
                                       bus=getattr(self.agent, "bus", None))
        self.contract.bus = self.contract.bus or getattr(self.agent, "bus", None)
        self.contract.fusion = self.fusion
        if bound_goal is not None:
            sc = ContractScope(bus=getattr(self.agent, "bus", None))
            sc.bind(bound_goal, self._epoch(), criteria_digest(criteria))
            self.contract.scope = sc
        return self.contract

    def check_scope(self, goal: str) -> dict[str, Any]:
        """v82: 当前目标 ↔ 契约落点对账 (只读, 不自动清除契约)。"""
        c = self.contract
        if c is None or c.scope is None:
            if c is not None:
                c.scope_mismatch = False
            return ContractScope().assess(goal, self._epoch(),
                                         criteria_digest(
                                             c.criteria if c else [])).to_dict()
        sc: ContractScope = c.scope
        v = sc.assess(goal, self._epoch(), criteria_digest(c.criteria))
        c.scope_mismatch = v.status == "mismatch"
        self.timeline.note(kind="scope", goal=goal, status=v.status,
                           summary=v.reason[:180],
                           contract={"status": v.status,
                                     "bound_goal": v.bound_goal,
                                     "digest": v.digest})
        out: dict[str, Any] = v.to_dict()
        return out

    def enable_freshness(self, *, max_age_s: float = 5.0,
                         max_gated: int = 3) -> ObservationFreshness:
        """v80: 启用观测新鲜度门控; 未调用时证据无 TTL, 行为逐字不变。"""
        self.freshness = ObservationFreshness(
            max_age_s=max_age_s, max_gated=max_gated)
        self.freshness.bus = getattr(self.agent, "bus", None)
        self.timeline.note(kind="freshness", goal="", status="enabled",
                           summary="max_age_s=%s max_gated=%d"
                                   % (max_age_s, max_gated))
        return self.freshness

    def run_preflight(self, goal: str = "") -> dict[str, Any]:
        """v80: 开工前能力对账 (只读); impossible 时如实上报, 不改运行时。"""
        criteria = (self.contract.criteria
                    if self.contract is not None else [])
        rep = self.preflight.check(self.agent, list(criteria)).to_dict()
        self.timeline.note(kind="preflight", goal=goal, status=rep["status"],
                           summary="missing=%s" % ",".join(rep["missing"]),
                           contract={"status": rep["status"],
                                     "missing": rep["missing"],
                                     "digest": rep["digest"]})
        if rep["status"] == "impossible":
            self._emit_bleed("cua_capability_gap",
                             "preflight impossible missing=%s"
                             % ",".join(rep["missing"]))
        return rep

    def _emit_bleed(self, kind: str, detail: str) -> None:
        """v80: 把 CUA 证据质量恶化注入安全姿态预算 (可选 sink, fail-soft)。"""
        if self.bleed_sink is None:
            return
        try:
            self.bleed_sink(kind, detail=detail)
        except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
            diag.record("experience.emit_bleed", ex)

    def enable_fusion(self, *, min_corroboration: int = 2) -> EvidenceFusion:
        """v79: 启用跨通道印证门控; 未调用时单通道判据行为逐字不变。"""
        self.fusion = EvidenceFusion(min_corroboration=min_corroboration)
        if self.contract is not None:
            self.contract.fusion = self.fusion
        self.timeline.note(kind="fusion", goal="", status="enabled",
                           summary="min_corroboration=%d" % min_corroboration)
        return self.fusion

    def handoff(self) -> dict[str, Any]:
        """v79: 生成可离线复核的只读会话移交包 (不重放任何命令)。"""
        from .handoff import build
        return build(self)

    def compile_and_set(self, goal: str) -> dict[str, Any]:
        """v77: 从自然语言编译完成条件; unknown 时**不**设契约, 如实记录。

        显式 set_contract() 优先: 已有契约时不覆盖用户的裁决。
        """
        c = self.compiler.compile(goal)
        d = c.to_dict()
        self.compilations.append(d)
        self.compilations = self.compilations[-32:]
        applied = False
        # v82: 编译器自己创建的契约 (带 scope 绑定) 可随新目标刷新;
        # 显式 set_contract 不带绑定, 永远优先, 不被覆盖。
        compiled_owned = (self.contract is not None
                          and getattr(self.contract, "scope", None) is not None
                          and self.contract.scope.bound_goal is not None)
        if c.criteria and (self.contract is None or compiled_owned):
            self.set_contract(c.criteria_list(), bound_goal=c.goal)
            applied = True
            self.timeline.note(kind="contract", goal=c.goal,
                               status="compiled", summary=c.source,
                               contract={"confidence": c.confidence,
                                         "source": c.source,
                                         "required": len(c.criteria)})
        d["applied"] = applied
        if not c.criteria:
            self.timeline.note(kind="contract", goal=c.goal,
                               status="unknown",
                               summary="无线索, 不推断完成条件",
                               contract={"confidence": "unknown",
                                         "source": c.source})
        return d

    def on_effect(self, cmd: Any, obs: Any) -> None:
        """effect_hook: 以动作后的真实观测做漂移判定并推进契约条件。

        v78: 漂移守卫**独立于契约**工作 —— 没设契约也会评估界面一致性,
        只是不往账本写条件; 切走时的 suspect 才交给账本阻断证实。
        """
        line = cmd.to_line() if hasattr(cmd, "to_line") else str(cmd)
        # Executor.execute 每次都把真实结果写进 history; hook 紧随其后
        # 被调用, history[-1] 就是本动作, 不靠猜。
        executed = False
        try:
            h = self.agent.executor.history[-1]
            executed = bool(h.get("ok")) and not bool(h.get("skipped"))
        except Exception:  # noqa: BLE001 - 诊断层不得影响主链路
            executed = False
        # 感知层帧差门控会返回 "frame_gated" 空观测 (静态帧不重复 OCR)。
        # 此时回退到 perception.last() —— 那是**上一次真实观测**,
        # 并在账本里如实标 gated=True; frame_changed 判据在 gated 时
        # 一律不推进, 不拿旧帧假称新变化。
        eff_obs, gated = obs, False
        has_any = (bool(getattr(obs, "ax_tree", None))
                   or bool(getattr(obs, "ocr", None))
                   or bool(getattr(getattr(obs, "frame", None), "data", None)))
        if not has_any:
            try:
                last = self.agent.perception.last()
            except Exception:  # noqa: BLE001
                last = None
            if last is not None:
                eff_obs, gated = last, True
        dv = self.drift.assess(eff_obs)
        # v84: 观测通道健康归因 —— 消费同一份真实观测, 不另取屏。
        # 通道静默失效时, '没看到条件' 不能被伪装成 '任务卡住'。
        hv = self.perception_health.note(eff_obs, gated=gated)
        if hv.status == "failure":
            self._emit_bleed("cua_channel_failure", hv.reason)
            self.timeline.note(kind="channel", goal="", status="failure",
                               summary=hv.reason[:180],
                               contract={"status": hv.status,
                                         "digest": hv.digest,
                                         "reason": hv.reason})
        fv_fresh = (self.freshness.assess(eff_obs, gated=gated)
                    if self.freshness is not None else None)
        stale = bool(fv_fresh and fv_fresh.stale)
        if stale and fv_fresh is not None:
            self._emit_bleed("cua_stale_evidence",
                             fv_fresh.reason or "stale observation")
        if dv.status == "context_switch":
            self.timeline.note(kind="drift", goal="", status=dv.status,
                               summary=dv.reason,
                               contract={"status": dv.status,
                                         "reason": dv.reason,
                                         "hint": "回到目标界面后重取屏"})
        fv: dict[str, Any] = {}
        if self.fusion is not None and self.contract is not None:
            try:
                fv = self.fusion.assess_all(self.contract.criteria, eff_obs)
            except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
                diag.record("experience.fusion", ex)
                fv = {}
        before = len(self.contract.chain) if self.contract is not None else 0
        if self.contract is not None:
            try:
                self.contract.note(eff_obs, cmd_line=line, executed=executed,
                                   gated=gated, suspect=dv.suspect,
                                   evidence_stale=stale,
                                   fusion_verdicts=fv)
            except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
                diag.record("experience.on_effect", ex)
        # v79: 每个真实动作记一次努力归因; transitions 取自本次契约链记录
        tr: dict[str, str] = {}
        fusion_label = ""
        if self.contract is not None and len(self.contract.chain) > before:
            tr = dict(self.contract.chain[-1].get("transitions") or {})
            fv_raw = self.contract.chain[-1].get("fusion") or {}
            if isinstance(fv_raw, dict):
                fusion_label = ",".join(
                    "%s=%s" % (k, x.get("verdict"))
                    for k, x in sorted(fv_raw.items()) if isinstance(x, dict))
        cs = self.contract.status() if self.contract is not None else None
        self.effort.note(cmd=line, ok=executed, skipped=not executed,
                         transitions=tr,
                         has_contract=self.contract is not None,
                         contract_satisfied=bool(cs and cs["satisfied"]),
                         fusion=fusion_label, drift=dv.status)

    # ------------------------------------------------------------ 证据采集
    def _effect(self) -> dict[str, Any]:
        eff = getattr(self.agent, "effect", None)
        if eff is None or not hasattr(eff, "report"):
            return {"available": False, "stats": {}, "streak": 0}
        try:
            r = eff.report()
            return {"available": True,
                    "stats": dict(r.get("stats") or {}),
                    "streak": int(r.get("streak") or 0),
                    "should_reobserve": bool(r.get("should_reobserve")),
                    "recent": list(r.get("recent") or [])}
        except Exception:  # noqa: BLE001 - 诊断层异常不得影响主链路
            return {"available": False, "stats": {}, "streak": 0}

    def _denials(self) -> list[dict[str, str]]:
        gate = getattr(self.agent, "gate", None)
        if gate is None or not hasattr(gate, "export"):
            return []
        try:
            rows = gate.export() or []
        except Exception:  # noqa: BLE001
            return []
        out: list[dict[str, str]] = []
        for r in rows[-16:]:
            if not isinstance(r, dict):
                continue
            d = str(r.get("decision", ""))
            if "deny" in d or "block" in d:
                out.append({"command": str(r.get("command", "")),
                            "decision": d, "reason": str(r.get("reason", ""))})
        return out

    def _alternative(self, cmd_line: str) -> str:
        """闸门拒绝时的安全替代：优先用策略引擎给出的真实 alternative。"""
        gate = getattr(self.agent, "gate", None)
        if gate is None:
            return ""
        try:
            from .protocol import parse_line
            from .policy import safe_alternative
            c = parse_line(cmd_line)
            return safe_alternative(c) if c is not None else ""
        except Exception:  # noqa: BLE001
            return ""

    # ------------------------------------------------------------ 结果卡
    def debrief(self, goal: str, result: Any) -> Outcome:
        """消费真实报告 + 效果校验 + 闸门审计，产出可判定结论。"""
        rep = getattr(result, "report", None)
        self.stats["debriefs"] += 1
        o = Outcome(goal=str(goal or ""), t=time.monotonic())
        if rep is None:
            o.status = BLOCKED
            o.human_summary = "无运行报告，无法判定是否达成"
            o.next_best = playbook("no_planner_configured")
            o.confidence = "low"
            self._store(o)
            return o

        effect = self._effect()
        denials = self._denials()
        eff_stats = effect.get("stats") or {}
        n_confirmed = int(eff_stats.get("confirmed", 0) or 0)
        n_no_change = int(eff_stats.get("no_change", 0) or 0)
        n_ambiguous = int(eff_stats.get("ambiguous", 0) or 0)
        streak = int(effect.get("streak", 0) or 0)
        reason = str(getattr(rep, "reason", "") or "")
        executed = int(getattr(rep, "executed", 0) or 0)
        denied = int(getattr(rep, "denied", 0) or 0)
        cancelled = int(getattr(rep, "cancelled", 0) or 0)
        commands = int(getattr(rep, "commands", 0) or 0)
        trace = list(getattr(rep, "trace", None) or [])

        skipped = sum(1 for x in trace if x.get("skipped"))
        modes = sorted({str(x.get("mode", "")) for x in trace if x.get("mode")})
        contract = self.contract
        contract_state = contract.status() if contract is not None else None
        prior = self.playbook.lookup(str(goal or ""))
        contract_hint = contract.next_hint() if contract is not None else ""
        effort = self.effort.report(
            contract_satisfied=bool(contract_state and contract_state["satisfied"]))
        fresh = (self.freshness.report()
                 if self.freshness is not None else None)
        scope_off = (self.contract is not None
                     and self.contract.scope_mismatch)
        hv_failure = self.perception_health.failure
        o.evidence = {
            "path": getattr(rep, "path", ""), "reason": reason,
            "compilation": (self.compilations[-1]
                            if self.compilations else None),
            "drift": {"status": self.drift.status,
                      "suspect": self.drift.suspect,
                      "stats": dict(self.drift.stats)},
            "playbook_prior": prior,
            "fusion": self.fusion.report() if self.fusion is not None else None,
            "effort": effort,
            "freshness": fresh,
            "preflight": self.preflight.report(),
            "perception_health": self.perception_health.report()["last"],
            "remedy": None,   # debrief 末尾按维度对账后回填
            "skipped": skipped, "modes": modes,
            "commands": commands, "executed": executed, "denied": denied,
            "cancelled": cancelled,
            "first_action_ms": round(float(getattr(rep, "first_action_ms", 0) or 0), 2),
            "total_ms": round(float(getattr(rep, "total_ms", 0) or 0), 2),
            "effect": {"available": effect.get("available", False),
                       "confirmed": n_confirmed, "no_change": n_no_change,
                       "ambiguous": n_ambiguous, "streak": streak},
            "denials": denials[-5:], "trace_tail": trace[-5:],
            "contract": ({"satisfied": contract_state["satisfied"],
                          "confirmed": contract_state["confirmed"],
                          "required": contract_state["required"],
                          "progress": contract_state["progress"],
                          "pending": contract_state["pending"],
                          "stalled": contract_state["stalled"],
                          "chain_ok": contract_state["chain_ok"],
                          "records": contract_state["records"],
                          "hint": contract_hint,
                          "applicable": not scope_off,
                          "scope_mismatch": contract_state.get(
                              "scope_mismatch", False),
                          "scope_blocks": contract_state.get(
                              "scope_blocks", 0)}
                         if contract_state is not None else None),
        }

        # 判定优先级：取消 > 明确阻塞 > 卡住 > 正常终态 > 部分
        normal_end = reason in NORMAL_END_REASONS
        if reason in CANCEL_REASONS or (cancelled > 0 and executed == 0 and not normal_end):
            o.status = CANCELLED
            o.confidence = "high"
            o.next_best = playbook(reason or "stop", source="runtime")
        elif (reason in BLOCK_REASONS
              or (denied > 0 and executed == 0 and commands > 0)
              or (denied > 0 and reason)):
            o.status = BLOCKED
            o.confidence = "high"
            # v75: runtime._run_stream 正常收尾会把 rep.reason 写成 "done",
            # 它会遮蔽真实拒绝原因。必须从 trace / 闸门审计回溯 deny 原因,
            # 否则结果卡显示"被阻断: done"并落到兜底建议, 等于没诊断。
            deny_reason = ""
            last_cmd = ""
            for item in reversed(trace):
                if str(item.get("decision", "")).startswith("deny") or \
                        str(item.get("decision", "")) == "probe_block":
                    deny_reason = str(item.get("reason", "")) or deny_reason
                    last_cmd = str(item.get("cmd", "")) or last_cmd
            if not deny_reason and denials:
                deny_reason = denials[-1]["reason"]
            dr = (reason if reason in BLOCK_REASONS else
                  deny_reason or (reason if reason not in NORMAL_END_REASONS else "")
                  or "deny")
            o.evidence["block_reason"] = dr
            o.next_best = playbook(dr, alternative=self._alternative(last_cmd),
                                   source="safety_gate")
        elif (scope_off and not self.drift.suspect
              and streak < self.stall_after):
            # v82: 旧目标的完成契约不得判本轮达成。即使链上已 satisfied
            # (上一轮的目标), 对当前目标而言这份契约**不适用** —— 结果卡
            # 标 applicable=False, 不把旧成就静默沿用成新成就。
            o.status = PARTIAL
            o.confidence = "high"
            o.next_best = playbook("rebind_contract", source="contract_scope")
        elif (hv_failure and not self.drift.suspect
              and streak < self.stall_after
              and (contract_state is None
                   or not contract_state["satisfied"])):
            # v84: 传感器故障不是任务卡住 —— 给通道级恢复动作,
            # 不让 agent 在空观测上继续无效重试。
            o.status = PARTIAL
            o.confidence = "high"
            o.next_best = playbook("channel_failure",
                                   source="perception_health")
        elif (fresh is not None and fresh["stale"]
              and not self.drift.suspect
              and streak < self.stall_after
              and (contract_state is None
                   or not contract_state["satisfied"])):
            # v80: 证据过期是时间维度的独立根因, 恢复动作是"强制重取屏"
            o.status = PARTIAL
            o.confidence = "high"
            o.next_best = playbook("stale_evidence",
                                   source="observation_freshness")
        elif (effort["should_stop"] and not self.drift.suspect
              and streak < self.stall_after
              and (contract_state is None or not contract_state["satisfied"])):
            # v79: 基于轨迹的停止条件。有更具体根因 (界面漂移 / 效果验证器
            # 已判卡住) 时让位给它们, 只在"纯空转、无更具体解释"时兜底,
            # 免得泛化建议盖掉可执行的根因恢复动作。
            o.status = PARTIAL
            o.confidence = "high"
            o.next_best = playbook("budget_stop", source="effort_ledger")
        elif self.drift.suspect and (contract_state is None
                                     or not contract_state["satisfied"]):
            # v78: 界面已切走时, 不把本轮命令流当作目标推进; 给"回目标界面"建议
            o.status = PARTIAL
            o.confidence = "high"
            o.next_best = playbook("context_switch", source="viewport_drift")
        elif streak >= self.stall_after or (n_no_change >= self.stall_after and executed > 0):
            o.status = STALLED
            o.confidence = "medium" if effect.get("available") else "low"
            o.next_best = playbook("no_change", source="action_effect")
        elif normal_end and denied == 0 and cancelled == 0:
            if contract_state is not None and not contract_state["satisfied"]:
                # v76: 命令流走完 ≠ 目标达成。没有屏幕证据证实契约,
                # 一律 partial, 并给未满足条件的具体下一步。
                stalled_keys = contract_state["stalled"]
                o.status = PARTIAL
                o.confidence = "high" if contract_state["confirmed"] else "low"
                o.next_best = NextBestAction(
                    "config" if stalled_keys else "command",
                    contract_hint if stalled_keys else "observe",
                    contract_hint, True, "task_contract")
            elif n_ambiguous > 0 and n_confirmed == 0:
                # 有真实帧但效果不可判定：不把"命令跑完"谎称成"目标达成"
                o.status = PARTIAL
                o.confidence = "low"
                o.next_best = playbook("ambiguous", source="action_effect")
            elif skipped > 0 and executed == 0:
                # dry-run / guide: 命令走完但按设计跳过真实副作用。
                # 判 achieved, 但置信度 low 且摘要明说"未产生真实副作用"。
                o.status = ACHIEVED
                o.confidence = "low"
                o.next_best = None
            else:
                o.status = ACHIEVED
                o.confidence = "high" if n_confirmed > 0 else "medium"
                o.next_best = None
        else:
            o.status = PARTIAL
            o.confidence = "medium"
            o.next_best = playbook(reason or "no_change", source="runtime")

        # v82: 声明式根因裁决 (只读旁路) —— 把 if/elif 的隐式"让位"
        # 变成可复核的 primary/secondary/suppressed 结论, 不改判定本身。
        rc = arbitrate(o)
        o.evidence["root_cause"] = rc.to_dict()
        # v83: 最后一公里 —— 结果卡给出的"下一步"必须真的能被行协议
        # 解析, 且不得带被静默吞掉的假参数。只静态校验, 不执行。
        ae = self.advice_exec.note(o.next_best)
        o.evidence["advice_executability"] = ae.to_dict()
        # v84: 发出前自检这条建议会不会被现状吃掉 (只读预演)
        fc = forecast(o)
        o.evidence["advice_forecast"] = fc.to_dict()
        self.stats[o.status] = self.stats.get(o.status, 0) + 1
        if o.next_best is not None:
            self.stats["playbooks"] += 1
        # v85: 按根因维度预看恢复后果 (采纳闭环只看 status, 看不出
        # "换了动作但同一根因还挂着")。peek 不写链, 便于先定稿 next_best。
        _trans, ineffective = self.remedy.peek(o)
        self._track_adoption(o, rep)
        if ineffective and o.status != ACHIEVED and o.next_best is not None:
            # 给过药、维度没解除 -> 升级成人工动作, 不继续在同一坑里转
            self.stats["remedy_escalations"] += 1
            o.next_best = NextBestAction(
                "human",
                "恢复动作未解除根因 (%s)：先逐项核实对应子系统是否真的恢复，"
                "再决定是否继续；不再换皮重试同一路径"
                % ", ".join(ineffective),
                "按阻断维度对账: 上一轮给过对应建议, 本轮维度仍 persisting",
                True, "remedy_ledger")
            self._last_advice = o.next_best
        # next_best 定稿后重算所有依赖它的派生字段, 避免
        # "局部一致、全局撒谎" (I17/I19/I20 对最终卡重算会判红)。
        rv = self.remedy.note(o)
        o.evidence["remedy"] = rv.to_dict()
        o.evidence["root_cause"] = arbitrate(o).to_dict()
        o.evidence["advice_executability"] = assess(o.next_best).to_dict()
        self.advice_exec.last = assess(o.next_best)
        o.evidence["advice_forecast"] = forecast(o).to_dict()
        o.human_summary = self._summary(o)
        self._store(o)
        self._sync_playbook(o, rep, prior, contract_state)
        return o

    def _summary(self, o: Outcome) -> str:
        e = o.evidence
        eff = e.get("effect") or {}
        base = ("%d 个动作/执行 %d/拒绝 %d，耗时 %.0fms" %
                (e.get("commands", 0), e.get("executed", 0), e.get("denied", 0),
                 e.get("total_ms", 0)))
        if o.status == ACHIEVED:
            tail = ("（%d 步确认生效）" % eff.get("confirmed", 0)
                    if eff.get("confirmed") else "")
            if e.get("skipped") and not e.get("executed"):
                tail += "（%s 按设计跳过，未产生真实副作用）" % (
                    "/".join(e.get("modes") or []) or "dry-run")
            c = e.get("contract")
            if c and c.get("satisfied"):
                tail += "（目标契约 %d/%d 已由屏幕证据证实）" % (
                    c.get("confirmed", 0), c.get("required", 0))
            return "已达成: " + base + tail
        if o.status == STALLED:
            return ("卡住: 连续 %d 个动作画面无变化；" % eff.get("streak", eff.get("no_change", 0))
                    + base)
        if o.status == BLOCKED:
            return "被阻断: %s；%s" % (e.get("block_reason") or e.get("reason")
                                      or "闸门拒绝", base)
        if o.status == CANCELLED:
            return "已中断: %s；%s" % (e.get("reason") or "用户停机", base)
        c = e.get("contract")
        tail = "；效果不可判定（无真实帧）" if eff.get("ambiguous") else ""
        if c and not c.get("satisfied"):
            tail += ("；目标契约 %d/%d 已由屏幕证据证实" %
                     (c.get("confirmed", 0), c.get("required", 0)))
        return "部分完成: " + base + tail

    def _store(self, o: Outcome) -> None:
        self.outcomes.append(o)
        self.outcomes = self.outcomes[-64:]
        # v77: 每次结果卡都是一次真实状态转移, 写进会话时间线。
        # 即便无报告的早退分支也走 _store, 叙事不会断链。
        self.timeline.note(
            kind="outcome", goal=o.goal, status=o.status,
            summary=o.human_summary, contract=o.evidence.get("contract"),
            advice=self.adoptions[-1] if self.adoptions else None)
        # v83: 结果卡决策签名 —— 结论字节与时间线叙事绑定, 防卡片
        # 被事后改写 / 与叙事脱节 (I19 三方离线对账)。
        a = attest(o, seq=len(self.outcomes) - 1)
        self.attestations.append(a)
        self.attestations = self.attestations[-64:]
        self.timeline.note(
            kind="attestation", goal=o.goal, status=o.status,
            summary=a.digest,
            contract={"attestation": a.digest, "status": o.status,
                      "confidence": o.confidence})

    # ------------------------------------------------------------ 用户出口
    def render_detail(self, result: Any, base_detail: str) -> str:
        """保留原路径描述，追加结论与可执行下一步。"""
        o = getattr(result, "outcome", None)
        if o is None:
            o = self.outcomes[-1] if self.outcomes else None
        if o is None:
            return base_detail
        parts = [base_detail, o.human_summary]
        prior = o.evidence.get("playbook_prior")
        if isinstance(prior, dict) and o.status != ACHIEVED:
            parts.append("[只读先验] " + str(prior.get("advisory", "")))
        if o.next_best is not None and o.next_best.action:
            parts.append("下一步[%s]: %s" % (o.next_best.kind, o.next_best.action))
            ae = o.evidence.get("advice_executability")
            if isinstance(ae, dict) and ae.get("dishonest"):
                parts.append("[建议可执行性告警] %s: %s"
                             % (ae.get("status"), ae.get("remedy")))
            fc = o.evidence.get("advice_forecast")
            if isinstance(fc, dict) and fc.get("status") != "viable":
                parts.append("[建议有效性预演] %s (%s): %s"
                             % (fc.get("status"), fc.get("blocked_by"),
                                fc.get("remedy")))
        return " | ".join(p for p in parts if p)

    # ------------------------------------------------------------ 检查点 / 续跑
    def checkpoint(self, goal: str = "", *, reason: str = "",
                   hint: str = "") -> Checkpoint:
        o = self.outcomes[-1] if self.outcomes else None
        rep = None
        hist = getattr(self.agent, "history", None) or []
        if hist:
            rep = getattr(hist[-1], "report", None)
        # v75: dry-run/guide 下 ok=true 但 skipped=true 也是"走过的命令",
        # 只收 not skipped 会让续跑摘要永远是空列表。
        done: list[str] = []
        if rep is not None:
            for item in getattr(rep, "trace", None) or []:
                if item.get("ok") and item.get("cmd"):
                    done.append(str(item.get("cmd", "")))
        nb = o.next_best if o is not None else None
        ctrl = getattr(self.agent, "controller", None)
        ep = getattr(ctrl, "epoch", 0)
        epoch = int(ep() if callable(ep) else (ep or 0))
        cp = Checkpoint(
            goal=str(goal or (o.goal if o else "")),
            epoch=epoch,
            done_lines=done[-32:],
            blocked_at=done[-1] if done else "",
            reason=str(reason or (o.evidence.get("reason") if o else "") or ""),
            resume_hint=str(hint or (nb.action if nb else "")),
            replay_safe=False, t=time.monotonic(),
            env_fingerprint=ResumeIntegrity.snapshot(self))
        self.resume_integrity.stats["snapshots"] += 1
        self.checkpoints.append(cp)
        self.checkpoints = self.checkpoints[-32:]
        self.stats["checkpoints"] += 1
        self.timeline.note(kind="checkpoint", goal=cp.goal,
                           status=cp.reason, summary=cp.resume_hint,
                           checkpoint=cp.blocked_at)
        return cp

    def resume(self) -> dict[str, Any]:
        """advisory 续跑：先对账落点环境, 再只刷新观察, 不重放动作。"""
        self.stats["resumes"] += 1
        cp = self.checkpoints[-1] if self.checkpoints else None
        if cp is None:
            return {"ok": False, "mode": "advisory", "replayed": 0,
                    "reason": "无检查点", "hint": "重新发起一次任务"}
        integ = self.resume_integrity.check(cp.env_fingerprint, self)
        refreshed = False
        try:
            # observe 是 NO_EXPECT 命令: 只取屏, 无真实副作用
            self.agent.observe()
            refreshed = True
        except Exception:  # noqa: BLE001 - 续跑不得掩盖原异常
            refreshed = False
        self.timeline.note(
            kind="resume", goal=cp.goal,
            status="resume_mismatch" if not integ.ok else "advisory",
            summary=integ.advisory or cp.resume_hint or "续跑",
            contract={"consistent": integ.ok,
                      "mismatches": [x.field for x in integ.mismatches],
                      "digest": integ.digest})
        return {"ok": True, "mode": "advisory", "replayed": 0,
                "refreshed_observation": refreshed,
                "goal": cp.goal, "done_count": len(cp.done_lines),
                "blocked_at": cp.blocked_at, "reason": cp.reason,
                "hint": cp.resume_hint or "该轮已正常完成，无需续跑；可直接发起新任务",
                "resume_consistent": integ.ok,
                "integrity": integ.to_dict(),
                "advisory": integ.advisory,
                "next_best": (playbook("resume_mismatch",
                                       source="resume_integrity").to_dict()
                              if not integ.ok else None),
                "note": "不自动重放已执行动作，避免二次副作用；"
                        "ok 仅表示刷新观察完成，续跑是否可照旧 hint 看 "
                        "resume_consistent"}

    # ------------------------------------------------------ v78 经验剧本同步
    def _sync_playbook(self, o: Outcome, rep: Any,
                       prior: dict[str, Any] | None,
                       contract_state: dict[str, Any] | None) -> None:
        """本轮落库 (只准入已证实达成) + 如实记录先验复用效果。"""
        trace = list(getattr(rep, "trace", None) or [])
        cmds = [str(x.get("cmd", "")) for x in trace if x.get("ok")]
        modes = sorted({str(x.get("mode", "")) for x in trace
                        if x.get("skipped") and x.get("mode")})
        src = str(self.timeline.chain[-1]["hash"]) if self.timeline.chain else ""
        try:
            self.playbook.record(goal=o.goal, status=o.status, commands=cmds,
                                 contract=contract_state,
                                 timeline_ok=bool(self.timeline.verify().ok),
                                 source_hash=src, skipped_modes=modes)
        except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
            diag.record("experience.sync_playbook", ex)
        if prior is not None:
            self.playbook.note_reuse(o.goal, o.status)

    # ------------------------------------------------------ v76 建议采纳闭环
    def _track_adoption(self, o: Outcome, rep: Any) -> None:
        """上一轮建议有没有被真采纳、有没有真解决问题；重复无效则升级。"""
        prev = self._last_advice
        from_status = self._prev_status
        if prev is not None:
            adopted = False
            if prev.kind == "command" and prev.action:
                lines = [str(x.get("cmd", ""))
                         for x in (getattr(rep, "trace", None) or [])]
                adopted = any(prev.action in ln for ln in lines)
            elif prev.kind == "resume":
                adopted = self.stats["resumes"] > self._resumes_at_debrief
            # config / human 无法从 trace 证实采纳 -> 如实 False, 不猜
            resolved = (from_status in (BLOCKED, STALLED, PARTIAL, CANCELLED)
                        and o.status == ACHIEVED)
            if adopted:
                self.stats["advice_adopted"] += 1
            if resolved:
                self.stats["advice_resolved"] += 1
            rec = {"advice": prev.to_dict(), "adopted": adopted,
                   "resolved": resolved, "from_status": from_status,
                   "to_status": o.status, "t": time.monotonic()}
            self.adoptions.append(rec)
            self.adoptions = self.adoptions[-64:]
            same = (o.next_best is not None
                    and o.next_best.action == prev.action
                    and o.status != ACHIEVED)
            self._repeat_count = (self._repeat_count + 1
                                  if same and from_status in
                                  (BLOCKED, STALLED, PARTIAL, CANCELLED) else 0)
            if self._repeat_count >= 2 and o.next_best is not None:
                # 建议疲劳: 连续同一条建议没解决问题, 不再重复给 observe
                self.stats["advice_escalations"] += 1
                o.next_best = NextBestAction(
                    "human",
                    "重复建议 %r 未解决问题：停止重试同一动作，检查坐标/权限/"
                    "后端是否有真实帧，或改用控件树编号定位与 config 调整"
                    % prev.action,
                    "连续两轮同一建议未转化状态，继续原样建议只会浪费动作预算",
                    True, "advice_escalation")
                self._repeat_count = 0
        self._last_advice = o.next_best
        self._prev_status = o.status
        self._resumes_at_debrief = self.stats["resumes"]

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "latest": self.outcomes[-1].to_dict() if self.outcomes else None,
                "checkpoint": self.checkpoints[-1].to_dict() if self.checkpoints else None,
                "contract": self.contract.report() if self.contract is not None else None,
                "compilation": self.compilations[-1] if self.compilations else None,
                "timeline": self.timeline.report(),
                "drift": self.drift.report(),
                "playbook": self.playbook.report(),
                "fusion": (self.fusion.report()
                           if self.fusion is not None else None),
                "effort": self.effort.report(),
                "freshness": (self.freshness.report()
                              if self.freshness is not None else None),
                "preflight": self.preflight.report(),
                "resume_integrity": self.resume_integrity.report(),
                "invariants": cross_ledger_invariants.report(),
                "failure_taxonomy": failure_taxonomy_report(),
                "advice_executability": self.advice_exec.report(),
                "outcome_attestation": attestation_report(),
                "perception_health": self.perception_health.report(),
                "advice_forecast": forecast_report(),
                "remedy": self.remedy.report(),
                "contract_scope": (self.contract.scope.report()
                                   if self.contract is not None
                                   and self.contract.scope is not None
                                   else None),
                "adoptions": [dict(x) for x in self.adoptions[-5:]],
                "recent": [o.to_dict() for o in self.outcomes[-5:]]}
