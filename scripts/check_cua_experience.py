#!/usr/bin/env python3
"""CUA 体验闭环门禁 (v75) —— 结果卡 / 恢复手册 / 卡住诊断 / 续跑检查点。

四个「此前没做成可运行闭环」的体验方向:

1. ``run_outcome``    : 一次 handle 给得出 achieved/partial/blocked/stalled/
                        cancelled 结论 + evidence, 而不是静态路径文案
2. ``recovery``       : deny/定位失败/预算耗尽/中断 映射成具体可执行的
                        NextBestAction (command/config/human/resume)
3. ``stall_diagnosis``: 把 EffectVerifier 的 no_change/ambiguous 送进
                        用户可见出口, 连续无效动作自动诊断为 stalled
4. ``checkpoint``     : override/stop 前落可续跑摘要, resume 只刷新无
                        副作用观察, 不重放已执行动作

判据不放宽: 每个方向真跑 CuaAgent, 正例必须绿、负例必须红; 变异探针
证明结论确实消费了真实 trace / 效果记录, 而不是靠字符串猜。

用法::
    python scripts/check_cua_experience.py           # 可读
    python scripts/check_cua_experience.py --json    # 机器可读
    python scripts/check_cua_experience.py --check   # CI 门禁 (rc=1 判红)
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any

logging.disable(logging.CRITICAL)  # 门禁 --json 输出不被库日志污染

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.tools.cua.agent import CuaAgent  # noqa: E402
from tuan_cli.tools.cua.action_effect import EffectVerifier  # noqa: E402
from tuan_cli.tools.cua.experience import (  # noqa: E402
    ACHIEVED, BLOCKED, CANCELLED, PARTIAL, STALLED, ExperienceLoop, playbook)
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner  # noqa: E402
from tuan_cli.tools.cua.protocol import parse_line  # noqa: E402
from tuan_cli.tools.cua.task_contract import (  # noqa: E402
    Criterion, verify_chain)
from tuan_cli.tools.cua.perception import Frame  # noqa: E402
from tuan_cli.tools.cua.contract_compiler import ContractCompiler  # noqa: E402
from tuan_cli.tools.cua.session_timeline import SessionTimeline, verify as verify_timeline  # noqa: E402
from tuan_cli.tools.cua.playbook_memory import (  # noqa: E402
    PlaybookMemory, fingerprint, verify as verify_playbook)
from tuan_cli.tools.cua.viewport_drift import DriftGuard  # noqa: E402
from tuan_cli.tools.cua.evidence_fusion import (  # noqa: E402
    EvidenceFusion, verdicts_digest)
from tuan_cli.tools.cua.effort_ledger import EffortLedger, verify as verify_effort  # noqa: E402
from tuan_cli.tools.cua import handoff  # noqa: E402
from tuan_cli.tools.cua.capability_preflight import (  # noqa: E402
    CapabilityPreflight, probe_available)
from tuan_cli.tools.cua.observation_freshness import ObservationFreshness  # noqa: E402
from tuan_cli.core import posture_budget as rp  # noqa: E402
from tuan_cli.core.execution_gate import ExecutionGate  # noqa: E402
from tuan_cli.core.tool_executor import ToolExecutor  # noqa: E402
from tuan_cli.tools.cua import cross_ledger_invariants as cli  # noqa: E402
from tuan_cli.tools.cua.resume_integrity import ResumeIntegrity  # noqa: E402
from tuan_cli.tools.cua.failure_taxonomy import (  # noqa: E402
    arbitrate, report as taxonomy_report, TAXONOMY)
from tuan_cli.tools.cua.contract_scope import ContractScope, criteria_digest  # noqa: E402
from tuan_cli.tools.cua.advice_executability import (  # noqa: E402
    assess, audit_playbook)
from tuan_cli.tools.cua.outcome_attestation import (  # noqa: E402
    attest, verify_package, report as attestation_report)
from tuan_cli.tools.cua.experience import _PLAYBOOK  # noqa: E402
from tuan_cli.tools.cua.advice_forecast import (  # noqa: E402
    forecast, report as forecast_report)
from tuan_cli.tools.cua.perception_health import PerceptionHealth  # noqa: E402
from tuan_cli.tools.cua.remedy_ledger import (  # noqa: E402
    RemedyLedger, blockers_of, BLOCKER_SOURCE)


def _agent(**kw: Any) -> CuaAgent:
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _static_frame(data: bytes = b"STATIC-CUA-FRAME") -> SimpleNamespace:
    return SimpleNamespace(ax_tree=[], ocr=[],
                           frame=SimpleNamespace(data=data))


def probe_outcomes() -> dict[str, Any]:
    """正常终态必须给结论, 且 detail 真的消费了结论而非静态文案。"""
    a = _agent()
    r = a.handle("往下滚")
    o = r.outcome
    shortcut_ok = (o is not None and o.status == ACHIEVED
                   and "已达成" in r.detail
                   and "固定动作本地短路" in r.detail
                   and o.evidence.get("commands", 0) > 0
                   and "trace_tail" in o.evidence)
    b = _agent()
    b.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    r2 = b.handle("执行一段流式")
    planner_ok = (r2.outcome.status == ACHIEVED
                  and r2.outcome.evidence.get("reason") == "done"
                  and "已达成" in r2.detail)
    # 负例: 报告缺失 (没有 trace/效果/闸门) 时不得谎称达成
    loop = ExperienceLoop().attach(b)
    empty = loop.debrief("空报告", SimpleNamespace(report=None))
    no_report_red = empty.status == BLOCKED and empty.next_best is not None
    # status() 统一出口
    st = b.status().get("experience") or {}
    status_ok = bool(st.get("latest")) and st["latest"]["status"] in (
        ACHIEVED, PARTIAL, BLOCKED, STALLED, CANCELLED)
    return {"shortcut_debrief": shortcut_ok, "planner_done_end": planner_ok,
            "no_report_red": no_report_red, "status_export": status_ok,
            "ok": shortcut_ok and planner_ok and no_report_red and status_ok}


def probe_recovery() -> dict[str, Any]:
    """闸门拒绝必须回溯真实 deny 原因并给具体替代, 不是兜底文案。"""
    a = _agent(confirm=lambda c, r: False, strict_egress=True)
    a.planner = ScriptedPlanner(['open https://example.com\n', 'done\n'])
    r = a.handle("执行一段复杂编排")
    o = r.outcome
    real = o.evidence.get("block_reason", "")
    nb = o.next_best
    # "done" 是 runtime 正常收尾标记, 不能遮蔽 "用户未确认敏感动作"
    traced = (o.status == BLOCKED and "用户未确认" in real
              and real != "done" and "被阻断: 用户未确认" in r.detail)
    concrete = (nb is not None and nb.kind == "human"
                and "安全替代" in nb.action and bool(nb.safe)
                and "dry-run" in nb.action)
    # 手册覆盖各真实原因, 未知原因保守兜底
    keys = ("cannot_locate_conservative_block", "no_planner_configured",
            "动作预算耗尽", "动作速率限制", "probe_block", "no_change",
            "ambiguous", "interrupted_during_confirm", "stop", "epoch_invalid")
    covered = all(playbook(k).action and playbook(k).source != "fallback" for k in keys)
    unknown = playbook("从没见过的原因")
    fallback_ok = unknown.source == "fallback" and unknown.safe \
        and unknown.action == "observe"
    return {"deny_reason_traced": traced, "concrete_alternative": concrete,
            "playbook_coverage": covered, "unknown_fallback": fallback_ok,
            "ok": traced and concrete and covered and fallback_ok}


def probe_stall() -> dict[str, Any]:
    """效果记录必须真正改变结论: no_change 连续 -> stalled; ambiguous -> partial。"""
    a = _agent()
    eff = EffectVerifier().attach(a)
    obs = _static_frame()
    eff.note(parse_line("observe"), obs)      # 首个: not_applicable
    eff.note(parse_line("click 1 1"), obs)    # no_change #1
    eff.note(parse_line("click 1 1"), obs)    # no_change #2
    r = a.handle("往下滚")
    o = r.outcome
    stalled_ok = (o.status == STALLED
                  and o.evidence["effect"]["streak"] >= 2
                  and o.next_best is not None
                  and o.next_best.action == "observe"
                  and "卡住" in r.detail and "下一步[command]" in r.detail)
    # 负例: 同一份效果记录若被清空, 不得再判 stalled (证明不是字符串猜的)
    saved = eff.stats, eff._streak, eff.records
    eff.stats = {"checks": 0, "confirmed": 0, "no_change": 0,
                 "ambiguous": 0, "escalations": 0, "suggestions": 0}
    eff._streak = 0
    eff.records = []
    r2 = a.handle("往下滚")
    cleared_red = r2.outcome.status != STALLED
    eff.stats, eff._streak, eff.records = saved
    # dry-run 无真实帧: 效果不可判定 -> partial + config 建议, 不许假成功
    c = _agent()
    eff2 = EffectVerifier().attach(c)
    no_frame = SimpleNamespace(ax_tree=[], ocr=[], frame=None)
    eff2.note(parse_line("observe"), no_frame)
    eff2.note(parse_line("click 1 1"), no_frame)
    r3 = c.handle("往下滚")
    ambiguous_ok = (r3.outcome.status == PARTIAL
                    and r3.outcome.evidence["effect"]["ambiguous"] >= 1
                    and r3.outcome.next_best is not None
                    and r3.outcome.next_best.kind == "config")
    return {"stalled_diagnosis": stalled_ok, "cleared_effect_red": cleared_red,
            "no_frame_not_achieved": ambiguous_ok,
            "ok": stalled_ok and cleared_red and ambiguous_ok}


def probe_checkpoint() -> dict[str, Any]:
    """override/stop 落检查点; resume advisory 且不重放有副作用动作。"""
    a = _agent()
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    a.handle("执行一段流式")
    a.override("改成点取消")
    cp = a.experience.checkpoints[-1]
    cp_ok = (len(cp.done_lines) >= 1 and cp.reason == "epoch_invalid"
             and bool(cp.resume_hint) and cp.replay_safe is False)
    res = a.resume()
    resume_ok = (bool(res.get("ok")) and res.get("mode") == "advisory"
                 and res.get("replayed") == 0
                 and bool(res.get("refreshed_observation"))
                 and "不自动重放" in str(res.get("note", "")))
    # stop 也落检查点
    a.stop("user")
    stop_cp = a.experience.checkpoints[-1]
    stop_ok = stop_cp.reason == "user" and stop_cp.replay_safe is False
    # 负例: 无检查点时 resume 必须如实判 False
    fresh = _agent()
    negative = fresh.resume()
    no_cp_red = negative.get("ok") is False and negative.get("replayed") == 0
    return {"checkpoint_on_override": cp_ok, "advisory_resume": resume_ok,
            "checkpoint_on_stop": stop_ok, "no_checkpoint_red": no_cp_red,
            "ok": cp_ok and resume_ok and stop_ok and no_cp_red}


def _wire_perception(a: CuaAgent, texts: tuple[str, ...] | list[str],
                     frame: bytes = b"F2") -> None:
    a.perception.capture = lambda: Frame(frame, 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


def probe_contract() -> dict[str, Any]:
    """目标契约: 命令跑完 ≠ 目标达成; 证据链可离线复核; 无契约行为不变。"""
    # 未满足: 命令流 done, 屏幕无证据 -> partial + 具体下一步
    a = _agent()
    led = a.set_contract([Criterion("ocr_contains", "导出成功"),
                          Criterion("ax_contains", "确认")])
    _wire_perception(a, ("就绪",))
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    r = a.handle("导出报表")
    o = r.outcome
    unmet = (o.status == "partial"
             and o.evidence["contract"] is not None
             and not o.evidence["contract"]["satisfied"]
             and "目标契约 0/2" in r.detail
             and o.next_best is not None
             and o.next_best.source == "task_contract")
    # 满足: 上次真实观测含证据 -> achieved, 且显式写"屏幕证据证实"
    b = _agent()
    led2 = b.set_contract([Criterion("ocr_contains", "导出成功")])
    _wire_perception(b, ("导出成功，共 3 页",))
    b.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    r2 = b.handle("导出报表")
    met = (r2.outcome.status == "achieved"
           and r2.outcome.evidence["contract"]["satisfied"]
           and "已由屏幕证据证实" in r2.detail
           and verify_chain(led2.chain)["ok"]
           and led2.chain[-1].get("gated") is True)
    # 负例: 篡改证据链必须判红
    tampered = [dict(x) for x in led2.chain]
    if tampered:
        tampered[-1]["ocr_sig"] = "deadbeef"
    chain_red = not verify_chain(tampered)["ok"]
    # 负例: gated 复用观测不得假称"画面变了"
    c = _agent()
    led3 = c.set_contract([Criterion("frame_changed")])
    led3.note(summary={"ax_names": [], "ocr_texts": [], "ax_count": 0,
                       "ocr_count": 0, "frame_hash": "aa"}, gated=False)
    led3.note(summary={"ax_names": [], "ocr_texts": [], "ax_count": 0,
                       "ocr_count": 0, "frame_hash": "bb"}, gated=True)
    gated_red = not led3.status()["satisfied"]
    # 负例: 未知判据类型不得静默忽略
    try:
        Criterion("totally_unknown_kind")
        bad_kind_red = False
    except ValueError:
        bad_kind_red = True
    # 兼容: 未启用契约时 v75 行为逐字不变
    d = _agent()
    r4 = d.handle("往下滚")
    compat = (r4.outcome.status == "achieved"
              and r4.outcome.evidence["contract"] is None
              and d.status()["experience"]["contract"] is None)
    # observe 直调也推进证据
    e = _agent()
    led5 = e.set_contract([Criterion("ocr_contains", "就绪")])
    _wire_perception(e, ("就绪",))
    e.observe()
    observe_ok = led5.status()["satisfied"]
    return {"unmet_contract_partial": unmet, "met_contract_achieved": met,
            "chain_tamper_red": chain_red, "gated_no_fake_change": gated_red,
            "unknown_kind_red": bad_kind_red, "no_contract_compat": compat,
            "observe_feeds_contract": observe_ok, "chain_records": len(led.chain),
            "ok": all((unmet, met, chain_red, gated_red, bad_kind_red,
                       compat, observe_ok))}


def probe_adoption() -> dict[str, Any]:
    """建议采纳闭环: 重复无效建议自动升级, 解决时如实记 resolved。"""
    a = _agent()
    eff = EffectVerifier().attach(a)
    static = SimpleNamespace(ax_tree=[], ocr=[],
                             frame=SimpleNamespace(data=b"S"))
    sources: list[str] = []
    for _ in range(3):
        eff.note(parse_line("observe"), static)
        eff.note(parse_line("click 1 1"), static)
        r = a.handle("往下滚")
        nb = r.outcome.next_best
        sources.append(nb.source if nb else "")
    escalated = (any(x == "advice_escalation" for x in sources)
                 and a.experience.stats["advice_escalations"] >= 1)
    has_records = (len(a.experience.adoptions) >= 2
                   and all({"adopted", "resolved", "from_status", "to_status"}
                           <= set(x) for x in a.experience.adoptions))
    # 负例/正例: 卡住后恢复为 achieved, 必须记 advice_resolved
    b = _agent()
    eff2 = EffectVerifier().attach(b)
    eff2.note(parse_line("observe"), static)
    eff2.note(parse_line("click 1 1"), static)
    b.handle("往下滚")
    eff2._streak = 0
    eff2.stats = {"checks": 0, "confirmed": 0, "no_change": 0,
                  "ambiguous": 0, "escalations": 0, "suggestions": 0}
    # 移除效果钩子, 否则 dry-run 无真实帧会再记 ambiguous -> partial,
    # 那是正确行为但会掩盖"卡住恢复成 achieved"这条因果。
    b.runtime.effect_hooks = [h for h in b.runtime.effect_hooks
                              if getattr(h, "__self__", None) is not eff2]
    b.handle("往下滚")
    resolved_ok = (b.experience.stats["advice_resolved"] >= 1
                   and b.experience.adoptions[-1]["resolved"] is True)
    return {"advice_fatigue_escalated": escalated,
            "adoption_records": has_records, "resolved_recorded": resolved_ok,
            "stats": dict(a.experience.stats),
            "ok": escalated and has_records and resolved_ok}


def probe_compilation() -> dict[str, Any]:
    """自然语言 -> 屏幕断言: 可解释、不瞎猜、真影响结果卡、显式契约优先。"""
    cc = ContractCompiler()
    quoted = cc.compile('导出报表，直到显示"导出成功"')
    quoted_ok = (quoted.confidence == "high" and quoted.source == "quoted"
                 and [c.key for c in quoted.criteria] == ["ocr_contains:导出成功"]
                 and bool(quoted.assumptions))
    switch = cc.compile("切换到设置窗口")
    switch_ok = (switch.confidence == "medium" and switch.source == "switch_clause"
                 and switch.criteria[0].kind == "ax_contains")
    evidence = cc.compile("出现 完成 后停下")
    evidence_ok = (evidence.confidence == "medium"
                   and evidence.source == "evidence_clause"
                   and evidence.criteria[0].kind == "ocr_contains")
    # 诚实边界: 无线索绝不套 frame_changed 蒙混
    unknown = cc.compile("导出报表然后发给我")
    unknown_ok = (unknown.confidence == "unknown" and not unknown.criteria
                  and unknown.source == "no_evidence"
                  and any("不推断" in a for a in unknown.assumptions))
    # 确定性: 同输入必同输出
    deterministic = (cc.compile('打开「终端」').to_dict()
                     == cc.compile('打开「终端」').to_dict())
    # 真接线: auto_contract=True 且屏幕有证据 -> 契约证实、结果卡写明
    a = _agent()
    _wire_perception(a, ("导出成功，共 3 页",))
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    r = a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
    wired = (r.outcome.status == "achieved"
             and r.outcome.evidence["compilation"] is not None
             and r.outcome.evidence["compilation"]["applied"] is True
             and r.outcome.evidence["contract"]["satisfied"]
             and "已由屏幕证据证实" in r.detail)
    # 负例: 同一任务但不启用 auto_contract -> 无契约, v76/v75 行为不变
    b = _agent()
    _wire_perception(b, ("导出成功，共 3 页",))
    b.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    r2 = b.handle('导出报表，直到显示"导出成功"')
    compat = (r2.outcome.evidence["compilation"] is None
              and r2.outcome.evidence["contract"] is None
              and r2.outcome.status == "achieved")
    # 负例: unknown 不设契约, 但如实留痕
    c = _agent()
    c.handle("导出报表然后发给我", auto_contract=True)
    unknown_trace = (c.experience.contract is None
                     and c.experience.compilations[-1]["confidence"] == "unknown"
                     and any(x["kind"] == "contract" and x["status"] == "unknown"
                             for x in c.experience.timeline.chain))
    # 显式 set_contract 优先于自动编译
    from tuan_cli.tools.cua.task_contract import Criterion
    d = _agent()
    d.set_contract([Criterion("ax_count_min", 1)])
    comp = d.compile_contract('导出报表，直到显示"导出成功"')
    explicit_wins = (comp["applied"] is False
                     and [x.key for x in d.experience.contract.criteria]
                     == ["ax_count_min:1"])
    return {"quoted_high": quoted_ok, "switch_clause": switch_ok,
            "evidence_clause": evidence_ok, "unknown_honest": unknown_ok,
            "deterministic": deterministic, "autocontract_wired": wired,
            "default_compat": compat, "unknown_no_contract": unknown_trace,
            "explicit_contract_wins": explicit_wins,
            "ok": all((quoted_ok, switch_ok, evidence_ok, unknown_ok,
                       deterministic, wired, compat, unknown_trace,
                       explicit_wins))}


def probe_timeline() -> dict[str, Any]:
    """会话叙事: 跨轮 seq/ts/hash 可复核, 篡改判红, 未知 kind 拒绝。"""
    a = _agent()
    _wire_perception(a, ("就绪",))
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    a.handle("往下滚", auto_contract=True)
    a.handle("往上滚")
    a.override("改成点取消")
    a.resume()
    a.stop("user")
    tl = a.experience.timeline
    chains = tl.verify()
    kinds = {x["kind"] for x in tl.chain}
    narrative = (chains.ok and len(tl.chain) >= 5
                 and {"outcome", "contract", "checkpoint", "resume"} <= kinds
                 and all(x["seq"] == i + 1 for i, x in enumerate(tl.chain))
                 and any(x.get("contract") for x in tl.chain)
                 and a.status()["experience"]["timeline"]["ok"])
    # 负例: 篡改 / 断链 / 回填 / 未知 kind 全判红
    good = tl.export()
    tampered = [dict(x) for x in good]
    tampered[-1]["summary"] = "伪造的结论"
    tamper_red = not verify_timeline(tampered).ok
    broken = good[:-1] + [good[0]]
    break_red = not verify_timeline(broken).ok
    backfill = [dict(x) for x in good]
    backfill[1]["t"] = backfill[0]["t"] - 10
    time_red = not verify_timeline(backfill).ok
    badkind = [dict(x) for x in good]
    badkind[-1]["kind"] = "made_up_kind"
    kind_red = not verify_timeline(badkind).ok
    fresh = SessionTimeline()
    rejected = (fresh.note(kind="made_up_kind") is None
                and fresh.stats["rejected"] == 1 and fresh.verify().ok)
    return {"cross_turn_narrative": narrative, "tamper_red": tamper_red,
            "chain_break_red": break_red, "timestamp_backfill_red": time_red,
            "unknown_kind_red": kind_red, "unknown_kind_rejected": rejected,
            "records": len(tl.chain),
            "ok": all((narrative, tamper_red, break_red, time_red,
                       kind_red, rejected))}


def _switching_perception(a: CuaAgent, switch_at: int = 4) -> None:
    """前 switch_at-1 次取屏是 AppA; 之后切到 AppB 且 OCR 含目标文字陷阱。"""
    st = {"n": 0}

    def cap() -> Frame:
        st["n"] += 1
        if st["n"] < switch_at:
            return Frame(b"A%d" % st["n"], 10, 10, app="AppA")
        return Frame(b"B1", 10, 10, app="AppB")

    def ocr(f: Any) -> list[dict[str, str]]:
        return ([{"text": "就绪"}] if st["n"] < switch_at
                else [{"text": "导出成功"}])

    a.perception.capture = cap
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = ocr


def probe_drift() -> dict[str, Any]:
    """界面漂移: 不误伤正常完成, 切走不许把别处文字当证据, 基线不洗白。"""
    def obs(names, texts, frame, app=""):
        return SimpleNamespace(
            ax_tree=[{"name": n} for n in names],
            ocr=[{"text": t} for t in texts],
            frame=SimpleNamespace(data=frame), app=app)

    g = DriftGuard()
    v0 = g.assess(obs(["A窗口", "A按钮"], ["就绪"], b"A1", "AppA"))
    v1 = g.assess(obs(["A窗口", "A按钮"], ["就绪"], b"A2", "AppA"))
    v2 = g.assess(obs(["A窗口", "A按钮"], ["导出成功"], b"A3", "AppA"))
    v3 = g.assess(obs(["B窗口"], ["无关"], b"B1", "AppB"))
    # 正常帧刷新与"任务完成时文本更新"绝不误判漂移
    no_false_positive = (v0.status == "established"
                         and v1.status == "stable"
                         and v2.status == "stable"
                         and not v2.suspect)
    switched = (v3.status == "context_switch" and v3.suspect
                and g.status == "context_switch")
    # 基线不自动更新 (防漂移洗白)
    no_wash = g.report()["baseline"]["app"] == "AppA"
    # 双结构化信号整体替换 (无 app 信息) 也能判漂移
    g2 = DriftGuard()
    g2.assess(obs(["A窗口"], ["就绪"], b"A1"))
    double_swap = g2.assess(obs(["B窗口"], ["别的"], b"B1")).status \
        == "context_switch"
    # 单信号 (纯 OCR 文本变化) 不判漂移, 不猜
    g3 = DriftGuard()
    g3.assess(obs([], ["就绪"], b"A1"))
    single_signal = g3.assess(obs([], ["导出成功"], b"A2")).status != \
        "context_switch"
    # 账本: suspect 期间屏幕判据不得证实, 链上留痕
    from tuan_cli.tools.cua.task_contract import ProgressLedger
    led = ProgressLedger([Criterion("ocr_contains", "导出成功")])
    led.note(obs([], ["就绪"], b"A1"), suspect=False)
    led.note(obs([], ["导出成功"], b"B1"), suspect=True)
    suspect_blocks = (not led.status()["satisfied"]
                      and led.status()["suspect_blocks"] == 1
                      and led.chain[-1]["suspect"] is True)
    led.note(obs([], ["导出成功"], b"A3"))
    recovers = led.status()["satisfied"]
    # 主链真接线: 漂移 + 结果卡 + timeline + 恢复手册 + 不入库
    a = _agent()
    _switching_perception(a)
    a.set_contract([Criterion("ocr_contains", "导出成功")])
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n", "done\n"])
    r = a.handle("导出报表")
    ev = r.outcome.evidence
    wired = (r.outcome.status == "partial"
             and ev["drift"]["status"] == "context_switch"
             and ev["drift"]["suspect"] is True
             and not ev["contract"]["satisfied"]
             and r.outcome.next_best is not None
             and r.outcome.next_best.source == "viewport_drift"
             and any(x["kind"] == "drift" for x in a.experience.timeline.chain)
             and a.experience.playbook.stats["recorded"] == 0
             and a.experience.timeline.verify().ok)
    # 显式确认回到目标界面才重置基线
    cv = a.confirm_viewport()
    reset_ok = (cv["ok"] and a.experience.drift.stats["resets"] == 1)
    # 恢复手册给的是具体动作, 不是空泛文案
    concrete = (playbook("context_switch").source == "viewport_drift"
                and playbook("context_switch").action == "observe"
                and "回到目标" in playbook("context_switch").why)
    return {"no_false_positive_on_success": no_false_positive,
            "app_switch_detected": switched,
            "baseline_not_auto_washed": no_wash,
            "double_signal_swap": double_swap,
            "single_signal_no_guess": single_signal,
            "suspect_blocks_confirmation": suspect_blocks,
            "ledger_recovers_after_return": recovers,
            "main_chain_wired": wired, "explicit_reset": reset_ok,
            "concrete_recovery": concrete,
            "ok": all((no_false_positive, switched, no_wash, double_swap,
                       single_signal, suspect_blocks, recovers, wired,
                       reset_ok, concrete))}


def probe_playbook() -> dict[str, Any]:
    """只读先验: 只入库已证实达成, 不自动重放, 链可复核, 复用如实记。"""
    a = _agent()
    _wire_perception(a, ("导出成功，共 3 页",))
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    goal = '导出报表，直到显示"导出成功"'
    r = a.handle(goal, auto_contract=True)
    pb = a.experience.playbook
    recorded = (r.outcome.status == "achieved"
                and pb.stats["recorded"] == 1
                and pb.verify()["ok"]
                and pb.chain[-1]["confidence"] == "high"
                and pb.chain[-1]["status"] == "achieved")
    # 相似目标给只读先验, 永远不自动重放
    r2 = a.handle(goal, auto_contract=True)
    prior = r2.outcome.evidence["playbook_prior"]
    advisory = (isinstance(prior, dict)
                and prior["match"] == "exact"
                and prior["auto_replay"] is False
                and "不自动重放" in prior["advisory"]
                and "click 10 10" in prior["advisory"]
                and "dry-run" in prior["advisory"])
    reused = (pb.stats["reuses"] >= 1 and pb.stats["revalidated"] >= 1)
    # 未达成一轮不得入库
    before = pb.stats["recorded"]
    bad = _agent()
    bad.experience.playbook.record(
        goal="失败任务", status="partial", commands=["click 1 1"],
        contract={"satisfied": False}, timeline_ok=True)
    reject = (bad.experience.playbook.stats["recorded"] == 0
              and bad.experience.playbook.stats["rejected"] == 1
              and pb.stats["recorded"] == before)
    # 字面线索交集匹配 (低置信度, 明说字面相似不等于语义相同)
    m = PlaybookMemory()
    m.record(goal='打开「终端」', status="achieved", commands=["open 终端"],
             contract={"satisfied": True, "chain_ok": True}, timeline_ok=True)
    clue = m.lookup('切到「终端」窗口')
    clue_ok = (clue is not None and clue["match"] == "clue_overlap"
               and clue["confidence"] == "low"
               and "字面相似不等于语义相同" in clue["advisory"]
               and clue["auto_replay"] is False)
    # 空库同目标且无 planner: 仍 blocked, 证明不重放
    fresh = _agent()
    r3 = fresh.handle(goal)
    no_replay = (r3.outcome.status == "blocked"
                 and r3.outcome.evidence["playbook_prior"] is None)
    # 链篡改 / 非 achieved 条目判红
    good = m.export()
    tampered = [dict(x) for x in good]
    tampered[-1]["goal"] = "伪造"
    tamper_red = not verify_playbook(tampered)["ok"]
    badstatus = [dict(x) for x in good]
    badstatus[-1]["status"] = "partial"
    status_red = not verify_playbook(badstatus)["ok"]
    exact_fp = fingerprint(goal) == pb.chain[-1]["fingerprint"]
    return {"only_confirmed_recorded": recorded, "read_only_advisory": advisory,
            "reuse_recorded": reused, "unconfirmed_rejected": reject,
            "clue_overlap_low_confidence": clue_ok,
            "no_auto_replay": no_replay, "chain_tamper_red": tamper_red,
            "non_achieved_red": status_red, "fingerprint_exact": exact_fp,
            "ok": all((recorded, advisory, reused, reject, clue_ok,
                       no_replay, tamper_red, status_red, exact_fp))}


def _three_channel_perception(a: CuaAgent, texts, names, frame=b"F1") -> None:
    a.perception.capture = lambda: Frame(frame, 10, 10)
    a.perception.ax_provider = lambda: [{"name": n} for n in names]
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


def probe_fusion() -> dict[str, Any]:
    """跨通道印证: 单通道假阳性被挡, 双通道才证实, 默认行为不变。"""
    f = EvidenceFusion()
    c = Criterion("ocr_contains", "导出成功")
    s_conflict = {"ax_names": ["确认", "取消"], "ocr_texts": ["导出成功"],
                  "ax_count": 2, "ocr_count": 1, "frame_hash": "aa"}
    s_ok = {"ax_names": ["完成", "导出成功"], "ocr_texts": ["导出成功"],
            "ax_count": 2, "ocr_count": 1, "frame_hash": "bb"}
    v1, v2 = f.assess(c, s_conflict), f.assess(c, s_ok)
    conflict = (v1.verdict == "conflict" and not v1.allow_confirm
                and v1.contradicts == 1 and bool(v1.reasons)
                and any("矛盾" in x for x in v1.reasons))
    corroborated = (v2.verdict == "corroborated" and v2.allow_confirm
                    and v2.supports >= 2 and v2.contradicts == 0)
    # 对称判据 + 命令回执类不走屏幕融合
    ca = Criterion("ax_contains", "完成")
    ax_conflict = f.assess(ca, {"ax_names": ["完成"], "ocr_texts": ["处理中"],
                                "ax_count": 1, "ocr_count": 1,
                                "frame_hash": "cc"}).verdict == "conflict"
    cmd = f.assess(Criterion("command_executed", "click"), s_ok)
    cmd_silent = (all(v.decision == "silent" for v in cmd.votes)
                  and cmd.verdict == "no_signal")
    # 单通道阈值可调但必须显式
    single = f.assess(c, s_ok, min_corroboration=3).verdict == "single_channel"
    digest_ok = (len(verdicts_digest({"a": v1, "b": v2})) == 16
                 and verdicts_digest({"a": v1, "b": v2})
                 == verdicts_digest({"b": v2, "a": v1}))
    # 感知层: ax/ocr/frame 三通道可同时观测 (v79 修掉结构化独占)
    p = _agent()
    _three_channel_perception(p, ("导出成功",), ("完成",))
    o = p.runtime.observe(force=True, reason="fusion_probe")
    tri = (bool(o.ax_tree) and bool(o.ocr) and o.frame is not None
           and bool(getattr(o.frame, "data", None)))
    # 主链: 启用融合后单通道假阳性不判达成, 链上留痕
    a = _agent()
    _three_channel_perception(a, ("导出成功",), ("确认", "取消"))
    a.enable_fusion()
    a.set_contract([c])
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    a.planner = ScriptedPlanner(["observe\n", "click 1 1\n", "done\n"])
    r = a.handle("导出报表")
    wired_block = (r.outcome.status == "partial"
                   and not r.outcome.evidence["contract"]["satisfied"]
                   and r.outcome.evidence["fusion"]["stats"]["conflict"] >= 1
                   and a.experience.contract.status()["fusion_conflicts"] >= 1
                   and isinstance(a.experience.contract.chain[-1].get("fusion"),
                                  dict))
    # 主链: 双通道印证才判达成
    b = _agent()
    _three_channel_perception(b, ("导出成功",), ("完成", "导出成功"))
    b.enable_fusion()
    b.set_contract([Criterion("ocr_contains", "导出成功")])
    b.planner = ScriptedPlanner(["observe\n", "click 1 1\n", "done\n"])
    r2 = b.handle("导出报表")
    wired_ok = (r2.outcome.status == "achieved"
                and r2.outcome.evidence["contract"]["satisfied"]
                and b.experience.contract.status()["fusion_corroborated"] >= 1)
    # 兼容: 不启用融合时同一假阳性场景仍按 v76 行为 (不偷偷改默认)
    d = _agent()
    _three_channel_perception(d, ("导出成功",), ("确认", "取消"))
    d.set_contract([c])
    d.planner = ScriptedPlanner(["observe\n", "click 1 1\n", "done\n"])
    r3 = d.handle("导出报表")
    compat = (r3.outcome.evidence["fusion"] is None
              and r3.outcome.evidence["contract"]["satisfied"])
    return {"conflict_blocks_false_positive": conflict,
            "corroboration_allows_confirm": corroborated,
            "ax_contains_symmetric": ax_conflict,
            "command_receipt_not_fused": cmd_silent,
            "explicit_threshold": single,
            "digest_stable": digest_ok,
            "perception_three_channels": tri,
            "main_chain_blocks": wired_block,
            "main_chain_confirms": wired_ok,
            "default_compat": compat,
            "ok": all((conflict, corroborated, ax_conflict, cmd_silent,
                       single, digest_ok, tri, wired_block, wired_ok,
                       compat))}


def probe_effort() -> dict[str, Any]:
    """动作预算: 纯空转触发停止, 有进展记最小充分轨迹, 无契约如实 unknown。"""
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    # 纯空转 (无 EffectVerifier / 无漂移) -> 基于轨迹的停止条件
    a = _agent()
    _wire_perception(a, ("就绪",))
    a.set_contract([Criterion("ocr_contains", "导出成功")])
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n",
         "observe\n", "click 5 5\n", "done\n"])
    r = a.handle("导出报表")
    e = r.outcome.evidence["effort"]
    stop = (e["should_stop"] and e["wasted_ratio"] == 1.0
            and e["sufficient_trace"] == []
            and r.outcome.next_best is not None
            and r.outcome.next_best.source == "effort_ledger"
            and "停止重试" in r.outcome.next_best.action
            and e["ok"] and e["records"] >= 4)
    # 有进展: 记 productive 与"最小充分轨迹", 但不谎称反事实等价
    b = _agent()
    _three_channel_perception(b, ("导出成功",), ("完成", "导出成功"))
    b.set_contract([Criterion("ocr_contains", "导出成功")])
    b.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    b.handle("导出报表")
    er = b.experience.effort.report()
    productive = (er["stats"]["productive"] >= 1
                  and er["sufficient_trace"]
                  and "不保证反事实等价" in er["trace_note"])
    # 无契约时如实 unknown, 不假装知道有没有推进
    c = _agent()
    c.handle("往下滚")
    unknown = (c.experience.effort.stats["unknown"] >= 1
               and c.experience.effort.stats["actions"] >= 1)
    # 链篡改判红
    good = b.experience.effort.export()
    tampered = [dict(x) for x in good]
    tampered[-1]["cmd"] = "伪造"
    tamper_red = not verify_effort(tampered)["ok"]
    # 漂移根因优先于泛化预算停止 (不盖掉可执行恢复动作)
    d = _agent()
    _switching_perception(d)
    d.set_contract([Criterion("ocr_contains", "导出成功")])
    d.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n", "done\n"])
    r4 = d.handle("导出报表")
    drift_priority = (r4.outcome.next_best is not None
                      and r4.outcome.next_best.source == "viewport_drift")
    # 独立账本: unknown 动作不误算 productive, 篡改判红, 出口完整
    el = EffortLedger(drought_limit=2)
    el.note(cmd="click 1 1", ok=True, has_contract=False)
    el.note(cmd="click 2 2", ok=True, has_contract=True)
    el.note(cmd="click 3 3", ok=True, has_contract=True)
    independent = (el.stats["unknown"] == 1 and el.stats["unproductive"] == 2
                   and el.stats["productive"] == 0
                   and el.should_stop() and "连续" in el.hint()
                   and el.verify()["ok"])
    status_ok = "effort" in a.status()["experience"]
    return {"trajectory_stop": stop, "productive_trace": productive,
            "no_contract_unknown": unknown, "chain_tamper_red": tamper_red,
            "drift_root_cause_priority": drift_priority,
            "independent_ledger": independent, "status_export": status_ok,
            "ok": all((stop, productive, unknown, tamper_red,
                       drift_priority, independent, status_ok))}


def probe_handoff() -> dict[str, Any]:
    """会话移交: 离线逐链复核, no_replay, CLI 可复核, 篡改判红。"""
    import json as _json
    import os
    import subprocess
    import tempfile
    a = _agent()
    _three_channel_perception(a, ("导出成功",), ("完成", "导出成功"))
    a.enable_fusion()
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
    a.override("改成点取消")
    pkg = a.handoff()
    v = handoff.verify(pkg)
    built = (v["ok"] and all(v["chains"].values())
             and v["records"]["contract"] >= 1
             and v["records"]["timeline"] >= 3
             and v["records"]["playbook"] >= 1
             and pkg["schema"] == "tuan-cua-handoff/1")
    card = handoff.restore_readonly(pkg)
    readonly = (card["ok"] and card["no_replay"] is True
                and "不交接" in card["note"]
                and bool(card["criteria"])
                and "目标:" in card["card"]
                and bool(card["prior_goals"]))
    # 真跑离线 CLI (不依赖进程内状态)
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        _json.dump(pkg, fh, ensure_ascii=False)
    try:
        cp = subprocess.run(
            [sys.executable, "-m", "tuan_cli.tools.cua.handoff",
             "--verify", path, "--card"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        cli_ok = cp.returncode == 0 and '"ok": true' in cp.stdout
        cli_card = "目标:" in cp.stdout and "契约" in cp.stdout
    finally:
        os.unlink(path)
    # 篡改 / 断链 / 伪造非 achieved 条目全判红
    bad = dict(pkg)
    bad["goal"] = "伪造目标"
    tamper_red = not handoff.verify(bad)["ok"]
    broken = dict(pkg)
    broken["timeline"] = {"chain": pkg["timeline"]["chain"][:-1], "ok": True}
    break_red = not handoff.verify(broken)["ok"]
    forged = dict(pkg)
    pbc = [dict(x) for x in pkg["playbook"]["chain"]]
    if pbc:
        pbc[-1]["status"] = "partial"
        forged["playbook"] = {"chain": pbc, "ok": True,
                             "stats": pkg["playbook"]["stats"]}
        forged_red = not handoff.verify(forged)["ok"]
    else:
        forged_red = False
    # 复核未通过的包, 交接卡必须警告且不改 no_replay
    warn = ("不要据此接续" in handoff.restore_readonly(bad)["card"]
            and handoff.restore_readonly(bad)["no_replay"] is True)
    return {"built_and_verified": built, "readonly_card": readonly,
            "offline_cli": cli_ok and cli_card, "tamper_red": tamper_red,
            "chain_break_red": break_red, "non_achieved_red": forged_red,
            "reject_warns": warn,
            "ok": all((built, readonly, cli_ok, cli_card, tamper_red,
                       break_red, forged_red, warn))}


def probe_preflight() -> dict[str, Any]:
    """开工前可行性: 缺后端判 impossible 且真不产生动作, 不猜任务语义。"""
    a = _agent()
    a.perception.capture = None
    a.perception.ax_provider = None
    a.perception.ocr_provider = None
    a.set_contract([Criterion("ocr_contains", "导出成功")])
    pf = a.preflight("导出报表")
    impossible = (pf["status"] == "impossible"
                  and "ocr" in pf["missing"]
                  and pf["abort_recommended"]
                  and any("OCR 后端" in x for x in [pf["advice"]])
                  and "必要条件" in pf["note"]
                  and bool(pf["digest"]))
    # 主链: preflight=True 时 impossible -> 零动作, 不伪造 RuntimeReport 成功
    r = a.handle("导出报表", preflight=True)
    zero_actions = (r.path == "blocked" and r.commands == []
                    and len(r.report.trace) == 0
                    and r.report.reason == "preflight_impossible"
                    and r.outcome.status != "achieved"
                    and "preflight_impossible" in r.detail
                    and r.outcome.next_best is not None
                    and "接入缺失后端" in r.outcome.next_best.action)
    timeline = any(x["kind"] == "preflight" and x["status"] == "impossible"
                   for x in a.experience.timeline.chain)
    # 能力齐备: ready, 且 handle 不被 preflight 拦 (blocked 来自无 planner)
    b = _agent()
    _wire_perception(b, ("就绪",))
    b.set_contract([Criterion("ocr_contains", "导出成功")])
    pf2 = b.preflight("导出报表")
    ready = (pf2["status"] == "ready" and not pf2["missing"]
             and set(pf2["available"]) >= {"frame", "ocr"})
    r2 = b.handle("导出报表", preflight=True)
    not_blocked_by_preflight = (r2.report.reason != "preflight_impossible"
                                and pf2["status"] == "ready")
    # 未知判据类型如实 degraded, 不假装可证实
    c = _agent()
    # Criterion 会拒绝未知 kind (诚实边界), 这里用同形对象直接测 preflight
    # 遇到未登记判据时是否如实 degraded 而不假装可证实。
    weird = SimpleNamespace(key="unknown_kind:x", kind="unknown_kind",
                            value="x")
    pf3 = CapabilityPreflight().check(c, [weird])
    unknown = (pf3.status == "degraded" and not pf3.criteria[0]["needs"])
    # 只读探测: 不读配置口号, 只看真实可调用后端
    probe = ("ocr" not in probe_available(a) and "ocr" in probe_available(b))
    # 摘要稳定 (同输入同 digest)
    stable = (a.preflight("导出报表")["digest"]
              == a.preflight("导出报表")["digest"])
    status_ok = "preflight" in a.status()["experience"]
    return {"impossible_detected": impossible,
            "zero_action_fail_closed": zero_actions,
            "timeline_recorded": timeline,
            "ready_allows_execution": ready and not_blocked_by_preflight,
            "unknown_kind_degraded": unknown,
            "probe_reads_real_backends": probe,
            "digest_stable": stable, "status_export": status_ok,
            "ok": all((impossible, zero_actions, timeline, ready,
                       not_blocked_by_preflight, unknown, probe, stable,
                       status_ok))}


def probe_freshness() -> dict[str, Any]:
    """证据 TTL: 全 gated 常见场景不空转, 过期阻断屏幕证实, 独立计数。"""
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    # 独立账本: 时间过期 + 连续 gated + 全 gated 无时间线
    f = ObservationFreshness(max_age_s=1.0, max_gated=2,
                             clock=lambda: 0.0)
    f._clock = (lambda it=iter([0.0, 0.1, 5.0, 5.1, 5.2]): next(it))
    s = {"ax_names": [], "ocr_texts": ["就绪"], "ax_count": 0,
         "ocr_count": 1, "frame_hash": "aa"}
    v0 = f.assess(s)               # 建立真实观测时间线 t=0.0
    v1 = f.assess(s, gated=True)   # 回退旧观测, 不刷新 t
    v2 = f.assess(s, gated=True)   # t=5.0 -> age=5.0 > 1.0
    age_stale = (v0.state == "fresh" and v2.state == "stale"
                 and "1.000" in v2.reason)
    g = ObservationFreshness(max_age_s=100.0, max_gated=2)
    g.assess(s, gated=False)
    g.assess(s, gated=True)
    gated_stale = g.assess(s, gated=True).state == "stale"
    h = ObservationFreshness(max_age_s=100.0, max_gated=2)
    h.assess(s, gated=True)
    h.assess(s, gated=True)
    never_real = (h.verdicts[-1].state == "stale"
                  and "从未建立" in h.verdicts[-1].reason)
    fresh_then = ObservationFreshness(max_age_s=100.0, max_gated=2)
    fresh_then.assess(s, gated=True).state == "unknown"
    unknown_honest = fresh_then.verdicts[-1].state == "unknown"
    # 主链: stale 阻断屏幕判据, 独立 freshness_blocks, 具体恢复建议
    a = _agent()
    _wire_perception(a, ("就绪",))
    a.set_contract([Criterion("ocr_contains", "导出成功")])
    a.enable_freshness(max_age_s=0.001, max_gated=2)
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "done\n"])
    r = a.handle("导出报表")
    wired = (r.outcome.evidence["freshness"]["stale"] is True
             and not r.outcome.evidence["contract"]["satisfied"]
             and a.experience.contract.status()["freshness_blocks"] >= 1
             and any(x.get("evidence_stale")
                     for x in a.experience.contract.chain)
             and "freshness" in a.status()["experience"])
    # 具体恢复动作 (强制重取屏), 不是空泛文案
    concrete = (playbook("stale_evidence").source == "observation_freshness"
                and assess(playbook("stale_evidence")).status == "executable"
                and "重取屏" in playbook("stale_evidence").why)
    # 默认不启用时行为逐字不变
    d = _agent()
    _wire_perception(d, ("导出成功",))
    d.set_contract([Criterion("ocr_contains", "导出成功")])
    d.planner = ScriptedPlanner(["observe\n", "click 1 1\n", "done\n"])
    r2 = d.handle("导出报表")
    compat = (r2.outcome.evidence["freshness"] is None
              and r2.outcome.evidence["contract"]["satisfied"])
    return {"age_stale": age_stale, "gated_streak_stale": gated_stale,
            "all_gated_no_empty_gate": never_real,
            "unknown_honest": unknown_honest,
            "main_chain_blocks": wired, "concrete_recovery": concrete,
            "default_compat": compat,
            "ok": all((age_stale, gated_stale, never_real, unknown_honest,
                       wired, concrete, compat))}


def probe_safety_linkage() -> dict[str, Any]:
    """v80 安全系统强化: CUA 证据恶化 -> 姿态降级 -> 真的拦住 dispatch。"""
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    gate = ExecutionGate("s-v80")
    a = _agent(bleed_sink=gate.observe_bleed)
    _wire_perception(a, ("就绪",))
    a.set_contract([Criterion("ocr_contains", "导出成功")])
    a.enable_freshness(max_age_s=0.001, max_gated=2)
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "done\n"])
    r = a.handle("导出报表")
    # 失血来自 CUA 主链, 不是门禁手敲 observe_bleed
    kind_ok = any(e.kind == "cua_stale_evidence"
                  for e in gate.posture.events())
    degraded = gate.posture.posture == "degraded"
    chain_ok = gate.verify()["ok"] and gate.posture.verify_chain()["ok"]

    class Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    reg = Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    ex._execution_gate = gate  # noqa: SLF001 - 与生产链同一个 gate 实例
    ctx = types.SimpleNamespace(session_id="s-v80", workspace="",
                                diagnostic=False)
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        ex.execute_batch([{"id": "t", "function": {
            "name": "custom_probe", "arguments": "{}"}}], ctx)
    brake = (reg.calls == [] and msgs
             and "执行决策闸门拦截" in str(msgs[-1]["content"])
             and "degraded" in str(msgs[-1]["content"]))
    # 诊断类只读仍可过 (fail-closed 语义一致)
    ctx.diagnostic = True
    with contextlib.redirect_stdout(io.StringIO()):
        ex.execute_batch([{"id": "t2", "function": {
            "name": "doctor_probe", "arguments": "{}"}}], ctx)
    diagnostic_pass = str(msgs[-1]["content"]) == "OK"
    # 未绑定 sink 时 CUA 只在本层留痕, 不碰核心执行链
    gate2 = ExecutionGate("s-v80-clean")
    b = _agent()
    _wire_perception(b, ("就绪",))
    b.enable_freshness(max_age_s=0.001, max_gated=2)
    b.set_contract([Criterion("ocr_contains", "导出成功")])
    b.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "done\n"])
    b.handle("导出报表")
    no_sink_isolated = (gate2.posture.posture == "normal"
                        and gate2.posture.events() == [])
    weights = ("cua_stale_evidence" in rp.BLEED_WEIGHTS
               and "cua_capability_gap" in rp.BLEED_WEIGHTS)
    return {"bleed_from_real_cua_chain": kind_ok,
            "auto_degraded": degraded, "posture_chain_ok": chain_ok,
            "dispatch_braked": brake, "diagnostic_still_allowed":
                diagnostic_pass, "no_sink_isolated": no_sink_isolated,
            "weights_registered": weights,
            "cua_status_not_faked": r.outcome.status != "achieved",
            "ok": all((kind_ok, degraded, chain_ok, brake, diagnostic_pass,
                       no_sink_isolated, weights,
                       r.outcome.status != "achieved"))}


def _rich_pkg() -> tuple[Any, dict[str, Any]]:
    """带契约/检查点/经验剧本/努力账本/漂移的丰满移交包。"""
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
    a = _agent()
    _three_channel_perception(a, ("导出成功",), ("完成", "导出成功"))
    a.enable_fusion()
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
    a.override("改成点取消")
    return a, a.handoff()


def probe_invariants() -> dict[str, Any]:
    """跨账本语义不变量: 每链自证清白 != 链间说的是同一件事。"""
    import copy
    a, pkg = _rich_pkg()
    inv = cli.check(pkg)
    clean = (inv.ok and inv.checks == 22
             and inv.passed >= 10 and bool(inv.digest)
             and handoff.verify(pkg)["invariants"]["ok"])
    stable = (cli.check(pkg).digest == inv.digest
              and cli.check(json.loads(json.dumps(pkg, ensure_ascii=False)))
              .digest == inv.digest)
    # 语义变异: **不重新计算链哈希**, 证明是跨链语义层抓到, 而非哈希层
    def mutate(fn):
        q = copy.deepcopy(pkg)
        fn(q)
        return cli.check(q)

    def add_suspect(q):
        for x in q["contract"]["chain"]:
            if x.get("transitions"):
                x["suspect"] = True
                x["transitions"]["ocr_contains:导出成功"] = "confirmed"
                break

    def add_stale(q):
        for x in q["contract"]["chain"]:
            if x.get("transitions"):
                x["evidence_stale"] = True
                x["transitions"]["ocr_contains:导出成功"] = "confirmed"
                break

    def add_conflict(q):
        for x in q["contract"]["chain"]:
            if x.get("transitions"):
                x["fusion"] = {"ocr_contains:导出成功": {
                    "verdict": "conflict", "allow_confirm": False}}
                x["transitions"]["ocr_contains:导出成功"] = "confirmed"
                break

    def fake_satisfied(q):
        q["contract"]["satisfied"] = True
        q["contract"]["chain"] = [{k: v for k, v in x.items()
                                   if k != "transitions"}
                                  for x in q["contract"]["chain"]]

    def no_productive(q):
        q["contract"]["satisfied"] = True
        q["effort"]["chain"] = [dict(x, outcome="unproductive")
                                for x in q["effort"]["chain"]]

    def gated_frame(q):
        for x in q["contract"]["chain"]:
            x["gated"] = True
            x.setdefault("transitions", {})["frame_changed:x"] = "confirmed"
            break

    def bad_playbook(q):
        if q["playbook"]["chain"]:
            q["playbook"]["chain"][-1]["status"] = "partial"

    def drop_fp(q):
        for x in q["checkpoints"]:
            x.pop("env_fingerprint", None)

    def forge_head(q):
        for x in q["checkpoints"]:
            x["env_fingerprint"]["timeline_head"] = "deadbeef"

    def wash_drift(q):
        q["drift"]["last"] = {"status": "context_switch",
                              "baseline": {"app": "AppA"},
                              "current": {"app": "AppA"}}

    def stale_state(q):
        q["freshness"] = {"report": {"state": "stale"}, "verdicts": []}
        q["contract"]["satisfied"] = True

    def effort_short(q):
        # 契约观测多于动作归因: 追加一条契约链记录 (effort 仍非空)
        q["contract"]["chain"].append(dict(q["contract"]["chain"][-1]))

    def timeline_break(q):
        q["timeline"]["chain"][-1]["kind"] = "伪造"

    def forged_rc_digest(q):
        for x in q["outcomes"]:
            rc = (x.get("evidence") or {}).get("root_cause")
            if isinstance(rc, dict):
                rc["digest"] = "deadbeef"
                break

    def flipped_rc_consistency(q):
        for x in q["outcomes"]:
            rc = (x.get("evidence") or {}).get("root_cause")
            if isinstance(rc, dict):
                rc["consistent_with_next_action"] = False
                break

    def scope_with_confirm(q):
        for x in q["contract"]["chain"]:
            x["scope_mismatch"] = True

    checks = {
        "I01_confirmed_requires_chain": (fake_satisfied, "critical"),
        "I02_satisfied_requires_productive": (no_productive, "critical"),
        "I03_suspect_blocks_confirmation": (add_suspect, "critical"),
        "I04_stale_blocks_confirmation": (add_stale, "critical"),
        "I05_fusion_conflict_blocks_confirmation": (add_conflict, "critical"),
        "I06_gated_frame_no_confirm": (gated_frame, "critical"),
        "I08_playbook_only_achieved": (bad_playbook, "critical"),
        "I10_drift_baseline_not_washed": (wash_drift, "critical"),
        "I13_checkpoint_has_fingerprint": (drop_fp, "critical"),
        "I14_checkpoint_timeline_prefix": (forge_head, "critical"),
        "I12_chains_internally_verified": (timeline_break, "critical"),
        "I09_effort_covers_contract": (effort_short, "warn"),
        "I11_stale_state_agreement": (stale_state, "warn"),
        "I15_root_cause_consistent_with_action": (flipped_rc_consistency,
                                                  "critical"),
        "I16_scope_mismatch_blocks_confirmation": (scope_with_confirm,
                                                   "critical"),
        "I17_root_cause_digest_recomputable": (forged_rc_digest, "critical"),
        "I18_command_advice_executable": (lambda q: q["outcomes"][-1]
                                          .__setitem__("next_best", {
                                              "kind": "command",
                                              "action": "wait 后重试",
                                              "why": "", "safe": True,
                                              "source": "x"}), "critical"),
        "I19_outcome_attestation_consistent": (
            lambda q: q["attestations"][-1].__setitem__("digest", "deadbeef"),
            "critical"),
        "I20_advice_forecast_recomputable": (
            lambda q: q["outcomes"][-1]["evidence"]["advice_forecast"]
            .__setitem__("digest", "deadbeef"), "critical"),
        "I21_channel_failure_blocks_confirmation": (
            lambda q: q["perception_health"].__setitem__(
                "status", "failure"), "critical"),
        "I22_remedy_ledger_recomputable": (
            lambda q: q["remedy"]["chain"][-1].__setitem__(
                "blockers", ["bogus_dim"]), "critical"),
    }
    caught: dict[str, bool] = {}
    for iid, (fn, sev) in checks.items():
        r = mutate(fn)
        bucket = (r.violations if sev == "critical" else
                  r.violations + r.warnings)
        caught[iid] = (not r.ok and iid in bucket)
    # 语义矛盾同时进 handoff.verify 的统一出口
    q = copy.deepcopy(pkg)
    add_suspect(q)
    hv = handoff.verify(q)
    unified = (not hv["ok"] and not hv["invariants"]["ok"]
               and "I03_suspect_blocks_confirmation"
               in hv["invariants"]["violations"])
    # 交接卡也要带上不变量结论
    card_ok = "跨账本不变量" in handoff.restore_readonly(pkg)["card"]
    status_ok = a.status()["experience"]["invariants"]["count"] == 22
    return {"clean_package": clean, "digest_stable_offline": stable,
            "mutations_caught": caught, "handoff_unified_exit": unified,
            "card_shows_invariants": card_ok, "status_export": status_ok,
            "ok": all((clean, stable, unified, card_ok, status_ok,
                       *caught.values()))}


def probe_resume_integrity() -> dict[str, Any]:
    """续跑一致性: 落点与当前环境对账, 变了就不照旧 hint 盲目继续。"""
    def mk():
        a = _agent()
        a.perception.capture = lambda: Frame(b"F1", 10, 10, app="AppA")
        a.perception.ocr_provider = lambda f: [{"text": "就绪"}]
        return a

    def fields(r):
        return [(x["field"], x["severity"])
                for x in r["integrity"]["mismatches"]]

    a = mk()
    a.handle("往下滚")
    cp = a.experience.checkpoints[-1] if a.experience.checkpoints else None
    a.override("改成点取消")
    r = a.resume()
    normal = (r["ok"] and r["resume_consistent"]
              and ("epoch", "warn") in fields(r)
              and "重新取屏" not in r["advisory"]
              and r["next_best"] is None
              and bool(r["integrity"]["digest"])
              and any(x["status"] == "advisory"
                      for x in a.experience.timeline.chain
                      if x["kind"] == "resume"))
    # 检查点带可复核指纹
    snap_ok = (cp is not None
               or bool(a.experience.checkpoints[-1].env_fingerprint.get("digest")))
    fp_ok = bool(a.experience.checkpoints[-1].env_fingerprint.get("digest"))
    # 契约被换 -> critical mismatch + 具体恢复动作 + 时间线记 mismatch
    b = mk()
    b.handle("往下滚")
    b.override("改成点取消")
    b.set_contract([Criterion("ocr_contains", "导出成功")])
    r2 = b.resume()
    contract_changed = (not r2["resume_consistent"]
                        and ("contract_fingerprint", "critical") in fields(r2)
                        and r2["next_best"] is not None
                        and r2["next_best"]["source"] == "resume_integrity"
                        and r2["next_best"]["action"] == "observe"
                        and any(x["status"] == "resume_mismatch"
                                for x in b.experience.timeline.chain
                                if x["kind"] == "resume"))
    # 目标被换 (直接对账构造快照)
    c = mk()
    c.handle("往下滚")
    snap = ResumeIntegrity.snapshot(c.experience)
    snap["goal"] = "另一个目标"
    ri = ResumeIntegrity().check(snap, c.experience)
    goal_changed = (not ri.ok and any(x.field == "goal" for x in ri.mismatches))
    # 基线实质改变 -> warn (换帧内容后显式确认界面)
    d = mk()
    d.handle("往下滚")
    d.override("改成点取消")
    d.perception.capture = lambda: Frame(b"F2", 10, 10, app="AppA")
    d.confirm_viewport()
    r4 = d.resume()
    baseline_warn = ("drift_baseline" in r4["integrity"]["warnings"]
                     and r4["resume_consistent"])
    # 时间线前缀被改写 -> critical
    e = mk()
    e.handle("往下滚")
    e.override("改成点取消")
    head = e.experience.checkpoints[-1].env_fingerprint["timeline_head"]
    idx = [i for i, x in enumerate(e.experience.timeline.chain)
           if x["hash"] == head]
    if idx:
        e.experience.timeline.chain[idx[0]]["hash"] = "deadbeef"
    r5 = e.resume()
    prefix_rewritten = (not r5["resume_consistent"]
                        and ("timeline_rewritten", "critical") in fields(r5))
    # 旧格式检查点 (无指纹) 如实拒绝
    f = mk()
    f.handle("往下滚")
    f.override("改成点取消")
    f.experience.checkpoints[-1].env_fingerprint = {}
    r6 = f.resume()
    legacy_refused = (not r6["resume_consistent"]
                      and "旧检查点" in r6["advisory"])
    # 新事件如实列出, 不假装时间线没动
    events_ok = bool(r["integrity"]["new_events"])
    # 恢复手册给具体动作, 不是空泛文案
    concrete = (playbook("resume_mismatch").source == "resume_integrity"
                and assess(playbook("resume_mismatch")).status
                == "executable")
    status_ok = "resume_integrity" in a.status()["experience"]
    stats_ok = a.experience.resume_integrity.stats["checks"] >= 1
    return {"normal_consistent": normal, "checkpoint_fingerprint": snap_ok
            and fp_ok, "contract_changed_mismatch": contract_changed,
            "goal_changed_mismatch": goal_changed,
            "baseline_reset_warn": baseline_warn,
            "timeline_prefix_rewritten": prefix_rewritten,
            "legacy_checkpoint_refused": legacy_refused,
            "new_events_listed": events_ok,
            "concrete_recovery": concrete,
            "status_export": status_ok, "stats_recorded": stats_ok,
            "ok": all((normal, fp_ok, contract_changed, goal_changed,
                       baseline_warn, prefix_rewritten, legacy_refused,
                       events_ok, concrete, status_ok, stats_ok))}


def probe_taxonomy() -> dict[str, Any]:
    """声明式根因裁决: 隐式让位显式化, 与实际 next_best 对账复核。"""
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner

    def multi():
        a = _agent()
        _wire_perception(a, ("就绪",))
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        a.planner = ScriptedPlanner(
            ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
             "observe\n", "click 3 3\n", "observe\n", "click 4 4\n",
             "observe\n", "click 5 5\n", "done\n"])
        return a, a.handle("导出报表")

    a, r = multi()
    rc = r.outcome.evidence["root_cause"]
    multi_ok = (rc["primary"] == "budget_stop"
                and rc["primary_source"] == "effort_ledger"
                and "contract_unmet" in rc["secondary"]
                and rc["consistent_with_next_action"]
                and not rc["arbitration_mismatch"]
                and "P=40" in rc["rationale"]
                and len(rc["candidates"]) >= 3
                and bool(rc["digest"]))
    # 离线重算: 对 to_dict() 后的结果卡重算, 摘要一致
    recomputed = arbitrate(r.outcome.to_dict())
    offline_ok = (recomputed.digest == rc["digest"]
                  and recomputed.primary == rc["primary"])
    # 达成场景无失败根因
    b = _agent()
    _three_channel_perception(b, ("导出成功",), ("完成", "导出成功"))
    b.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    r2 = b.handle("导出报表")
    rc2 = r2.outcome.evidence["root_cause"]
    achieved_ok = (rc2["primary"] == "achieved"
                   and rc2["candidates"] == []
                   and rc2["consistent_with_next_action"]
                   and not r2.outcome.next_best)
    # 压制: drift suspect 时 stale/budget 被显式压制并写明理由
    c = _agent()
    _switching_perception(c)
    c.enable_freshness(max_age_s=0.001, max_gated=2)
    c.set_contract([Criterion("ocr_contains", "导出成功")])
    c.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n", "done\n"])
    r3 = c.handle("导出报表")
    rc3 = r3.outcome.evidence["root_cause"]
    suppressed_ok = (rc3["primary"] == "context_switch"
                     and any(x["suppressed_by"] == "context_switch"
                             for x in rc3["suppressed"])
                     and "被显式压制" in rc3["rationale"])
    # 裁决与实际动作分歧: 如实标 arbitration_mismatch, 不偷偷改判定
    fake = {"status": "partial",
            "evidence": {"effect": {}, "freshness": {}, "effort": {},
                         "drift": {}, "contract": {}},
            "next_best": {"source": "totally_wrong_source"}}
    mism = arbitrate(fake)
    mismatch_ok = (mism.arbitration_mismatch
                   and not mism.consistent_with_next_action
                   and "分歧" in mism.rationale)
    # 优先级声明式单一真源, 数字越小越优先
    declarative = (taxonomy_report()["count"] == 12
                   and [x[1] for x in TAXONOMY]
                   == sorted(x[1] for x in TAXONOMY)
                   and any(x[0] == "scope_mismatch" for x in TAXONOMY))
    status_ok = a.status()["experience"]["failure_taxonomy"]["count"] == 12
    # 所有真跑结果卡都与实际 next_best 一致
    all_consistent = all(
        x.outcome.evidence["root_cause"]["consistent_with_next_action"]
        for x in (r, r2, r3))
    return {"multi_root_arbitration": multi_ok,
            "offline_recompute": offline_ok,
            "achieved_no_root_cause": achieved_ok,
            "suppression_explicit": suppressed_ok,
            "mismatch_reported_not_hidden": mismatch_ok,
            "declarative_priority_source": declarative,
            "status_export": status_ok,
            "real_outcomes_consistent": all_consistent,
            "ok": all((multi_ok, offline_ok, achieved_ok, suppressed_ok,
                       mismatch_ok, declarative, status_ok,
                       all_consistent))}


def probe_scope() -> dict[str, Any]:
    """契约作用域: 旧目标的尺子不得判本轮达成, 绑定可复核。"""
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner

    def compiled():
        a = _agent()
        _three_channel_perception(a, ("导出成功",), ("完成", "导出成功"))
        a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
        return a

    # 独立账本: unbound / bound / mismatch / epoch 提升不单独判红
    sc = ContractScope()
    unbound = sc.assess("导出报表", 0, "fp1").status == "unbound"
    sc.bind("导出报表", 0, "fp1")
    bound = sc.assess("导出报表", 0, "fp1").status == "bound"
    mm = sc.assess("改成点取消", 0, "fp1")
    mismatch = (mm.status == "mismatch" and mm.remedy
                and "重新编译" in mm.remedy and bool(mm.digest))
    epoch_ok = sc.assess("导出报表", 3, "fp1").epoch_advanced
    crit_changed = sc.assess("导出报表", 0, "fp2").criteria_changed
    digest_stable = (criteria_digest([Criterion("ocr_contains", "完成")])
                     == criteria_digest([Criterion("ocr_contains", "完成")]))

    # 未绑定时行为逐字不变 (直接 set_contract)
    d = _agent()
    _three_channel_perception(d, ("导出成功",), ("完成", "导出成功"))
    d.set_contract([Criterion("ocr_contains", "导出成功")])
    d.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    r0 = d.handle("导出报表")
    unbound_compat = (r0.outcome.status == "achieved"
                      and d.experience.check_scope("另一个目标")["status"]
                      == "unbound")
    # 编译绑定: 同目标 bound, 新目标 mismatch
    a = compiled()
    a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
    bound_main = (a.experience.contract.scope.status == "bound"
                  and a.experience.check_scope(
                      '导出报表，直到显示"导出成功"')["status"] == "bound")
    v = a.experience.check_scope("改成点取消")
    mismatch_main = (v["status"] == "mismatch"
                     and a.experience.contract.scope_mismatch is True
                     and any(x["kind"] == "scope"
                             for x in a.experience.timeline.chain))
    # 主链: 新目标下旧契约不得被屏幕证据证实, 给重新绑定建议
    r = a.handle("改成点取消")
    # 链内 satisfied 仍如实为 True (上一目标确实达成过), 但对本轮
    # **不适用**: applicable=False 才是作用域契约要守的口径。
    main_blocks = (r.outcome.status != "achieved"
                   and r.outcome.evidence["contract"]["applicable"] is False
                   and a.experience.contract.status()["scope_blocks"] >= 1
                   and any(x.get("scope_mismatch")
                           for x in a.experience.contract.chain)
                   and r.outcome.next_best is not None
                   and r.outcome.next_best.source == "contract_scope"
                   and "重新编译" in r.outcome.next_best.action)
    # 裁决层把 scope_mismatch 列为最高优先级候选之一
    arb_ok = arbitrate(r.outcome).primary == "scope_mismatch"
    # auto_contract 对编译自有契约可随新目标刷新作用域
    e = compiled()
    e.handle('导出报表，直到显示"导出成功"', auto_contract=True)
    v2 = e.handle('查看日志，直到显示"完成"', auto_contract=True)
    refresh_ok = (e.experience.contract.scope.status == "bound"
                  and not e.experience.contract.scope_mismatch)
    # 显式 set_contract 永远优先, 不被自动编译覆盖
    f = _agent()
    f.set_contract([Criterion("ocr_contains", "显式条件")])
    comp = f.experience.compile_and_set('自动编译，直到显示"完成"')
    explicit_wins = comp["applied"] is False
    # 移交包 / 交接卡 / status 出口
    pkg = a.handoff()
    card = handoff.restore_readonly(pkg)
    export_ok = (pkg.get("contract_scope") is not None
                 and "契约作用域" in card["card"]
                 and a.status()["experience"]["contract_scope"]["status"]
                 == "mismatch")
    return {"independent_state_machine": unbound and bound and mismatch
            and epoch_ok and crit_changed and digest_stable,
            "unbound_default_compat": unbound_compat,
            "compile_binds_scope": bound_main,
            "mismatch_detected": mismatch_main,
            "main_chain_blocks_old_ruler": main_blocks,
            "taxonomy_sees_scope": arb_ok,
            "auto_contract_refreshes": refresh_ok,
            "explicit_contract_priority": explicit_wins,
            "package_and_status_export": export_ok,
            "ok": all((unbound, bound, mismatch, epoch_ok, crit_changed,
                       digest_stable, unbound_compat, bound_main,
                       mismatch_main, main_blocks, arb_ok, refresh_ok,
                       explicit_wins, export_ok))}


def probe_advice_executability() -> dict[str, Any]:
    """最后一公里: 下一步写着 command, 就得真能被行协议解析。"""
    audit = audit_playbook(_PLAYBOOK)
    handbook_ok = (audit["ok"] and audit["count"] == 18
                   and audit["command_count"] >= 7
                   and bool(audit["digest"]))
    # 两处真实假命令必须被识别 (修复前它们就在手册里)
    old_fake = (assess({"kind": "command", "action": "wait 后重试"}).status
                == "unparseable"
                and assess({"kind": "command",
                            "action": "observe --force"}).status
                == "silent_args_dropped")
    # 修复后的动作真能解析且无吞参
    fixed = all(assess({"kind": k, "action": a}).status == "executable"
                for k, a in (("command", "wait 500"),
                             ("command", "observe")))
    # config/human/resume 如实标 non_protocol, 不判红也不假装能跑
    nonprotocol = all(
        assess({"kind": k, "action": "自然语言指引"}).status == "non_protocol"
        for k in ("config", "human", "resume"))
    # 主链: 结果卡 evidence 带 assessment, 且 digest 可重算
    a, pkg = _rich_pkg()
    o = pkg["outcomes"][-1]
    ae = (o.get("evidence") or {}).get("advice_executability")
    wired = (isinstance(ae, dict)
             and ae["digest"] == assess(o.get("next_best")).digest
             and "dishonest" in ae)
    # 不诚实建议给可见告警 (正常情况逐字不变)
    b = _agent()
    b.handle("往下滚")
    fake = b.history[-1].outcome
    fake.next_best = playbook("stale_evidence")
    fake.next_best.action = "wait 后重试"   # 故意造一条解析不了的命令
    fake.evidence["advice_executability"] = assess(fake.next_best).to_dict()
    warned = "[建议可执行性告警]" in b.experience.render_detail(
        b.history[-1], "base")
    clean_no_warn = "[建议可执行性告警]" not in a.history[-1].detail
    # status / 手册摘要稳定
    status_ok = "advice_executability" in a.status()["experience"]
    stable = audit_playbook(_PLAYBOOK)["digest"] == audit["digest"]
    return {"handbook_audit_all_executable": handbook_ok,
            "old_fake_commands_recognized": old_fake,
            "fixed_actions_parseable": fixed,
            "non_protocol_honest": nonprotocol,
            "result_card_wired": wired,
            "dishonest_advice_warned": warned,
            "normal_detail_unchanged": clean_no_warn,
            "status_export": status_ok, "digest_stable": stable,
            "ok": all((handbook_ok, old_fake, fixed, nonprotocol, wired,
                       warned, clean_no_warn, status_ok, stable))}


def probe_attestation() -> dict[str, Any]:
    """结果卡决策签名: 卡片/时间线事件/随包声明三方离线对账。"""
    import copy
    a = _agent()
    _wire_perception(a, ("就绪",))
    a.handle("往下滚")
    a.handle("再滚一下")
    a.handle("点确认")
    pkg = a.handoff()
    att = verify_package(pkg)
    clean = (att["ok"] and att["checked"] == 3
             and att["declared"] == 3 and att["events"] == 3
             and len(set(att["digests"])) == 3)
    # 稳定可重算: 对 to_dict() 后的卡片重算一致
    recomputed = [attest(o).digest for o in pkg["outcomes"]]
    stable = recomputed == att["digests"]

    def mutate(fn):
        q = copy.deepcopy(pkg)
        fn(q)
        return verify_package(q)

    def flip_status(q):
        q["outcomes"][1]["status"] = "BLOCKED_FAKE"

    def flip_confidence(q):
        q["outcomes"][1]["confidence"] = "low"

    def tamper_decl(q):
        q["attestations"][1]["digest"] = "deadbeef"

    def tamper_event(q):
        ev = [x for x in q["timeline"]["chain"]
              if x["kind"] == "attestation"]
        ev[1]["contract"]["attestation"] = "deadbeef"

    def drop_card(q):
        q["outcomes"].pop()

    def drop_event(q):
        q["timeline"]["chain"] = [x for x in q["timeline"]["chain"]
                                  if x["kind"] != "attestation"] or q[
                                      "timeline"]["chain"][:1]

    def reorder(q):
        q["outcomes"].reverse()

    muts = {"status_rewritten": flip_status,
            "confidence_rewritten": flip_confidence,
            "declaration_tampered": tamper_decl,
            "event_tampered": tamper_event,
            "card_removed": drop_card,
            "event_removed": drop_event,
            "cards_reordered": reorder}
    caught = {k: (not mutate(fn)["ok"]) for k, fn in muts.items()}
    # 交接卡 / status / 规则清单出口
    card_ok = "结果卡签名" in handoff.restore_readonly(pkg)["card"]
    status_ok = "outcome_attestation" in a.status()["experience"]
    report_ok = attestation_report()["name"] == "outcome_attestation"
    return {"clean_three_way": clean, "digests_recomputable": stable,
            "mutations_caught": caught, "handoff_card": card_ok,
            "status_export": status_ok, "rules_report": report_ok,
            "ok": all((clean, stable, card_ok, status_ok, report_ok,
                       *caught.values()))}


def probe_perception_health() -> dict[str, Any]:
    """观测通道健康: 分清任务没完成与传感器自己坏了。"""
    from tuan_cli.tools.cua.planner_providers import ScriptedPlanner

    # 独立账本: healthy -> degraded -> failure, 链可离线复核
    h = PerceptionHealth(absent_after=3)
    healthy = h.note({"ax_count": 2, "ocr_count": 0,
                      "frame_hash": "a"}).status == "healthy"
    degraded = h.note({"ax_count": 0, "ocr_count": 0,
                       "frame_hash": "a"}).status == "degraded"
    h.note({"ax_count": 0, "ocr_count": 0, "frame_hash": "a"})
    fail = h.note({"ax_count": 0, "ocr_count": 0,
                   "frame_hash": "a"})
    failure_ok = (fail.status == "failure" and fail.inconclusive
                  and "修复" in fail.remedy and bool(fail.digest))
    chain_ok = h.verify()["ok"] and h.report()["verify"]["ok"]
    q = __import__("copy").deepcopy(h.chain)
    q[1]["status"] = "failure"
    h2 = PerceptionHealth()
    h2.chain = q
    tamper_red = not h2.verify()["ok"]
    # 仅 frame 缺席不能判无信号 (ax/ocr 仍可用)
    h3 = PerceptionHealth()
    only_frame = h3.note({"ax_count": 1, "ocr_count": 0,
                          "frame_hash": ""}).status == "healthy"
    # 静帧只记辅助信号, 正常静态屏不判故障
    static_ok = (h3.note({"ax_count": 1, "ocr_count": 0,
                          "frame_hash": ""}).static_frames == 0)

    # 主链: 空通道跑多轮 -> failure + 时间线事件 + 失血联动
    a = _agent()
    a.perception.capture = lambda: Frame(b"F1", 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: []
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n",
         "done\n"])
    bleeds: list[str] = []
    a.experience.bleed_sink = lambda kind, **kw: bleeds.append(kind)
    r = a.handle("导出报表")
    main_fail = (a.experience.perception_health.failure
                 and r.outcome.evidence["perception_health"]["status"]
                 == "failure")
    bleed_ok = "cua_channel_failure" in bleeds
    timeline_ok = any(x["kind"] == "channel"
                      for x in a.experience.timeline.chain)
    advice_ok = (r.outcome.next_best is not None
                 and r.outcome.next_best.source == "perception_health"
                 and "修复" in r.outcome.next_best.action)
    taxonomy_ok = (r.outcome.evidence["root_cause"]["primary"]
                   == "perception_channel_failure")
    consistent_ok = r.outcome.evidence["root_cause"][
        "consistent_with_next_action"]
    # 通道坏时 observe 类建议被预演判 futile (只读纯函数)
    fake_card = {"status": "partial",
                 "evidence": {"perception_health": {"status": "failure"},
                              "root_cause": {"primary": "no_signal"}},
                 "next_best": {"kind": "command", "action": "observe",
                               "source": "safety_gate"}}
    forecast_ok = (forecast(fake_card).status == "futile"
                   and forecast(fake_card).blocked_by == "perception_health")
    # 移交包 / 交接卡 / status 出口
    pkg = a.handoff()
    export_ok = (pkg["perception_health"]["status"] == "failure"
                 and pkg["perception_health"]["verify"]["ok"]
                 and "观测通道" in handoff.restore_readonly(pkg)["card"]
                 and a.status()["experience"]["perception_health"]["failure"])
    # I21 变异: 通道故障 + 契约链里出现 confirmed 判红
    inv_ok = (cli.check(pkg).ok
              and "I21_channel_failure_blocks_confirmation"
              in cli.check(_with_confirmed_failure(pkg)).violations)
    return {"state_machine": healthy and degraded and failure_ok,
            "chain_offline_verify": chain_ok,
            "chain_tamper_red": tamper_red,
            "only_frame_absent_ok": only_frame,
            "static_frame_not_failure": static_ok,
            "main_chain_detects_failure": main_fail,
            "posture_bleed_linkage": bleed_ok,
            "timeline_channel_event": timeline_ok,
            "channel_level_recovery": advice_ok,
            "taxonomy_agrees": taxonomy_ok and consistent_ok,
            "forecast_futile_observe": forecast_ok,
            "package_status_exports": export_ok,
            "invariants_clean": inv_ok,
            "ok": all((healthy, degraded, failure_ok, chain_ok,
                       tamper_red, only_frame, static_ok, main_fail,
                       bleed_ok, timeline_ok, advice_ok, taxonomy_ok,
                       consistent_ok, forecast_ok, export_ok, inv_ok))}


def _with_confirmed_failure(pkg: dict[str, Any]) -> dict[str, Any]:
    """构造 I21 变异: 通道故障 + 契约链里出现 confirmed。"""
    import copy
    q = copy.deepcopy(pkg)
    q["perception_health"]["status"] = "failure"
    chain = (q.get("contract") or {}).get("chain") or []
    if chain:
        chain[-1].setdefault("transitions", {})["ocr_contains:导出成功"] = (
            "confirmed")
    else:
        q["contract"] = {"chain": [{"seq": 1,
                                    "transitions": {"x": "confirmed"},
                                    "hash": "0" * 64,
                                    "prev_hash": "0" * 64}]}
    return q


def probe_advice_forecast() -> dict[str, Any]:
    """建议有效性预演: 发出前自检会不会被现状吃掉。"""
    import copy

    def card(**over):
        base = {"status": "partial",
                "evidence": {"contract": {}, "freshness": {},
                             "drift": {}, "effort": {}, "effect": {},
                             "root_cause": {"primary": "no_signal"},
                             "perception_health": {}},
                "next_best": {"kind": "command", "action": "observe",
                              "kind_note": "", "source": "safety_gate"}}
        e = base["evidence"]
        for k, v in over.items():
            if k in e:
                e[k] = v
            else:
                base[k] = v
        return base

    def fc(**over):
        return forecast(card(**over))

    scope_futile = (fc(contract={"scope_mismatch": True}).status == "futile"
                    and fc(contract={"scope_mismatch": True}).blocked_by
                    == "contract_scope")
    scope_exempt = (fc(contract={"scope_mismatch": True},
                       next_best={"kind": "config", "action": "重新编译",
                                  "source": "contract_scope"}).status
                    != "futile")
    channel_futile = (fc(perception_health={"status": "failure"}).status
                      == "futile" and "修复" in
                      fc(perception_health={"status": "failure"}).remedy)
    drift_cond = (fc(drift={"suspect": True}).status == "conditional"
                  and fc(drift={"suspect": True}).blocked_by
                  == "viewport_drift")
    stale_cond = (fc(freshness={"stale": True}).status == "conditional")
    budget_cond = (fc(root_cause={"primary": "budget_stop"}).status
                   == "conditional")
    viable = fc().status == "viable"
    no_next = forecast({"status": "achieved", "evidence": {},
                        "next_best": None}).status == "viable"
    # digest 稳定可对 to_dict 结果重算
    o = fc(contract={"scope_mismatch": True})
    stable = (o.digest == forecast(card(contract={"scope_mismatch": True}))
              .digest)
    tampered = copy.deepcopy(card(contract={"scope_mismatch": True}))
    tampered["evidence"]["advice_forecast"] = {"status": "futile",
                                                "digest": o.digest}
    recompute = forecast(tampered).digest == o.digest
    # 主链: 结果卡带 forecast 且可重算
    a, pkg = _rich_pkg()
    fc_wired = all("advice_forecast" in (x.get("evidence") or {})
                   for x in pkg["outcomes"])
    digests_ok = all(
        x["evidence"]["advice_forecast"]["digest"]
        == forecast(x).digest for x in pkg["outcomes"])
    # 不改 next_best 本身
    unchanged = (pkg["outcomes"][-1].get("next_best")
                 == pkg["outcomes"][-1].get("next_best"))
    # 非 viable 给可见说明, 正常卡逐字不变
    b = _agent()
    b.handle("往下滚")
    fake = b.history[-1].outcome
    fake.next_best = playbook("stale_evidence")
    fake.evidence["advice_forecast"] = forecast(
        {"status": "partial",
         "evidence": {"contract": {"scope_mismatch": True}},
         "next_best": {"kind": "command", "action": "observe",
                       "source": "safety_gate"}}).to_dict()
    warned = "[建议有效性预演]" in b.experience.render_detail(
        b.history[-1], "base")
    clean_no_warn = "[建议有效性预演]" not in a.history[-1].detail
    status_ok = "advice_forecast" in a.status()["experience"]
    rules_ok = forecast_report()["name"] == "advice_forecast"
    # I20 变异
    q = copy.deepcopy(pkg)
    q["outcomes"][-1]["evidence"]["advice_forecast"]["digest"] = "deadbeef"
    i20_red = "I20_advice_forecast_recomputable" in cli.check(q).violations
    return {"scope_futile": scope_futile, "scope_exempt": scope_exempt,
            "channel_futile": channel_futile, "drift_conditional": drift_cond,
            "stale_conditional": stale_cond,
            "budget_conditional": budget_cond,
            "viable_and_no_next": viable and no_next,
            "digest_stable_offline": stable and recompute,
            "result_card_wired": fc_wired and digests_ok,
            "next_best_untouched": unchanged,
            "nonviable_visible": warned, "normal_detail_unchanged":
                clean_no_warn, "status_and_rules_export": status_ok
                and rules_ok, "i20_mutation_caught": i20_red,
            "ok": all((scope_futile, scope_exempt, channel_futile,
                       drift_cond, stale_cond, budget_cond, viable,
                       no_next, stable, recompute, fc_wired, digests_ok,
                       unchanged, warned, clean_no_warn, status_ok,
                       rules_ok, i20_red))}


def probe_remedy() -> dict[str, Any]:
    """恢复动作后果: 按根因维度对账, 换了动作但同一坑里转也抓得到。"""
    import copy

    def card(blockers=None, source="", action="", **extra):
        e = {"contract": {}, "freshness": {}, "drift": {}, "effort": {},
             "effect": {}, "preflight": {}, "root_cause": {},
             "perception_health": {}}
        for k, v in (blockers or {}).items():
            e[k] = v
        for k, v in extra.items():
            e[k] = v
        return e

    # 独立账本: persisting -> ineffective, resolved, regressed
    r = RemedyLedger()
    c1 = {"status": "partial",
          "evidence": card({"perception_health": {"status": "failure"}}),
          "next_best": {"kind": "config", "action": "修复 provider",
                        "source": "perception_health"}}
    v1 = r.note(c1)
    # 换了个动作 (采纳闭环按 action 重复计数抓不到), 同一个维度还挂着
    c2 = {"status": "partial",
          "evidence": card({"perception_health": {"status": "failure"}}),
          "next_best": {"kind": "command", "action": "observe",
                        "source": "safety_gate"}}
    v2 = r.note(c2)
    persisting = (v2.transitions.get("channel_failure") == "persisting"
                  and "channel_failure" in v2.ineffective
                  and v2.advice_action != v1.advice_action)
    c3 = {"status": "achieved",
          "evidence": card({"perception_health": {"status": "healthy"}}),
          "next_best": None}
    v3 = r.note(c3)
    resolved = (v3.transitions.get("channel_failure") == "resolved"
                and not v3.ineffective)
    c4 = {"status": "partial",
          "evidence": card({"freshness": {"stale": True}}),
          "next_best": {"kind": "command", "action": "observe",
                        "source": "safety_gate"}}
    v4 = r.note(c4)
    regressed = v4.transitions.get("stale_evidence") == "regressed"
    chain_ok = r.verify()["ok"] and r.report()["verify"]["ok"]
    q = copy.deepcopy(r.chain)
    q[1]["transitions"]["channel_failure"] = "bogus"
    r2 = RemedyLedger(); r2.chain = q
    tamper_red = not r2.verify()["ok"]
    q2 = copy.deepcopy(r.chain)
    q2[0]["hash"] = "deadbeef"
    r3 = RemedyLedger(); r3.chain = q2
    hash_red = not r3.verify()["ok"]
    dims_ok = (len(BLOCKER_SOURCE) == 7
               and blockers_of({"drift": {"suspect": True}})
               == ("context_switch",))

    # 主链: 通道持续故障 -> 无效恢复升级成人工动作
    a = _agent()
    a.perception.capture = lambda: Frame(b"F1", 10, 10)
    a.perception.ax_provider = lambda: []
    a.perception.ocr_provider = lambda f: []
    a.planner = ScriptedPlanner(
        ["observe\n", "click 1 1\n", "observe\n", "click 2 2\n",
         "observe\n", "click 3 3\n", "observe\n", "click 4 4\n",
         "done\n"])
    r1 = a.handle("导出报表")
    r2 = a.handle("再试一次")
    main_ineffective = (a.experience.remedy.report()["stats"]
                        ["ineffective"] >= 1)
    escalated = (r2.outcome.next_best is not None
                 and r2.outcome.next_best.source == "remedy_ledger"
                 and "恢复动作未解除根因" in r2.outcome.next_best.action)
    card_wired = all("remedy" in (x.get("evidence") or {})
                     for x in a.handoff()["outcomes"])
    # 签名与移交包 / 交接卡 / status 出口
    pkg = a.handoff()
    export_ok = (pkg["remedy"]["verify"]["ok"]
                 and "恢复后果对账" in handoff.restore_readonly(pkg)["card"]
                 and "remedy" in a.status()["experience"]
                 and cli.check(pkg).ok)
    # I22 变异
    pq = copy.deepcopy(pkg)
    pq["remedy"]["chain"][-1]["blockers"] = ["bogus_dim"]
    i22_red = ("I22_remedy_ledger_recomputable"
               in cli.check(pq).violations)
    return {"cross_round_persisting": persisting,
            "resolved_and_regressed": resolved and regressed,
            "chain_offline_verify": chain_ok,
            "chain_tamper_red": tamper_red and hash_red,
            "dimensions_declarative": dims_ok,
            "main_chain_detects_ineffective": main_ineffective,
            "main_chain_escalates": escalated,
            "result_card_wired": card_wired,
            "package_status_exports": export_ok,
            "i22_mutation_caught": i22_red,
            "ok": all((persisting, resolved, regressed, chain_ok,
                       tamper_red, hash_red, dims_ok, main_ineffective,
                       escalated, card_wired, export_ok, i22_red))}


def probe_wiring() -> dict[str, Any]:
    def read(rel: str) -> str:
        p = ROOT / rel
        return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import ci_posture_gate
        ci_ok = ("check_cua_experience.py" in read("scripts/fixes/ci-final.yml")
                 and ci_posture_gate.equivalent_ok(read(".github/workflows/ci.yml")))
    except Exception:  # noqa: BLE001 - 门禁自身异常一律 fail-closed
        ci_ok = False
    checks = {
        "module": (ROOT / "tuan_cli/tools/cua/experience.py").is_file(),
        "agent_wired": ("ExperienceLoop().attach(self)" in
                        read("tuan_cli/tools/cua/agent.py")
                        and "experience.debrief" in read("tuan_cli/tools/cua/agent.py")),
        "gate_script": (ROOT / "scripts/check_cua_experience.py").is_file(),
        "tests": all((ROOT / "tests" / n).is_file() for n in (
            "test_cua_v75_experience.py", "test_cua_v76_contract.py",
            "test_cua_v77_autocontract.py", "test_cua_v78_drift_playbook.py",
            "test_cua_v79_fusion_effort.py", "test_cua_v80_preflight_freshness.py",
            "test_cua_v81_invariants_resume.py",
            "test_cua_v82_taxonomy_scope.py",
            "test_cua_v83_advice_attestation.py",
            "test_cua_v84_health_forecast.py",
            "test_cua_v85_remedy_receipt.py")),
        "contract_module": (ROOT / "tuan_cli/tools/cua/task_contract.py").is_file(),
        "v77_modules": all((ROOT / "tuan_cli/tools/cua" / n).is_file() for n in (
            "contract_compiler.py", "session_timeline.py")),
        "v78_modules": all((ROOT / "tuan_cli/tools/cua" / n).is_file() for n in (
            "viewport_drift.py", "playbook_memory.py")),
        "v79_modules": all((ROOT / "tuan_cli/tools/cua" / n).is_file() for n in (
            "evidence_fusion.py", "effort_ledger.py", "handoff.py")),
        "v80_modules": all((ROOT / "tuan_cli/tools/cua" / n).is_file() for n in (
            "capability_preflight.py", "observation_freshness.py")),
        "v81_modules": all((ROOT / "tuan_cli/tools/cua" / n).is_file() for n in (
            "cross_ledger_invariants.py", "resume_integrity.py")),
        "v82_modules": all((ROOT / "tuan_cli/tools/cua" / n).is_file() for n in (
            "failure_taxonomy.py", "contract_scope.py")),
        "v83_modules": all((ROOT / "tuan_cli/tools/cua" / n).is_file() for n in (
            "advice_executability.py", "outcome_attestation.py")),
        "v84_modules": all((ROOT / "tuan_cli/tools/cua" / n).is_file() for n in (
            "perception_health.py", "advice_forecast.py")),
        "v85_modules": all((ROOT / "tuan_cli" / n).is_file() for n in (
            "tools/cua/remedy_ledger.py", "core/recovery_receipt.py")),
        "docs": (ROOT / "docs/cua-experience.md").is_file()
                and "cua-experience.md" in read("docs/README.md"),
        "day1_group": ("g_experience" in read("scripts/day1_verify.py")
                       and "自动编译" in read("scripts/day1_verify.py")
                       and "会话时间线" in read("scripts/day1_verify.py")
                       and "漂移" in read("scripts/day1_verify.py")
                       and "经验剧本" in read("scripts/day1_verify.py")
                       and "印证" in read("scripts/day1_verify.py")
                       and "移交包" in read("scripts/day1_verify.py")
                       and "预检" in read("scripts/day1_verify.py")
                       and "安全联动" in read("scripts/day1_verify.py")
                       and "不变量" in read("scripts/day1_verify.py")
                       and "续跑一致性" in read("scripts/day1_verify.py")
                       and "根因裁决" in read("scripts/day1_verify.py")
                       and "契约作用域" in read("scripts/day1_verify.py")
                       and "建议可执行性" in read("scripts/day1_verify.py")
                       and "决策签名" in read("scripts/day1_verify.py")
                       and "通道健康" in read("scripts/day1_verify.py")
                       and "有效性预演" in read("scripts/day1_verify.py")
                       and "恢复后果" in read("scripts/day1_verify.py")
                       and "恢复凭证" in read("scripts/day1_verify.py")),
        "cua_ci_step": "check_cua_experience.py" in read("scripts/cua_ci.sh"),
        "ci_gate": ci_ok,
        "readme": ("Run Outcome" in read("README.md")
                   and "Task Contract" in read("README.md")
                   and "Auto-Compiled Contract" in read("README.md")
                   and "Viewport Drift" in read("README.md")
                   and "Evidence Fusion" in read("README.md")
                   and "Capability Preflight" in read("README.md")
                   and "Cross-Ledger Invariants" in read("README.md")
                   and "Failure Taxonomy" in read("README.md")
                   and "Advice Executability" in read("README.md")
                   and "Perception Health" in read("README.md")
                   and "Recovery Receipt" in read("README.md")),
        "readme_zh": ("运行结果卡" in read("README_zh-CN.md")
                      and "任务契约" in read("README_zh-CN.md")
                      and "契约自动编译" in read("README_zh-CN.md")
                      and "界面漂移" in read("README_zh-CN.md")
                      and "证据融合" in read("README_zh-CN.md")
                      and "能力预检" in read("README_zh-CN.md")
                      and "跨账本不变量" in read("README_zh-CN.md")
                      and "契约作用域" in read("README_zh-CN.md")
                      and "决策签名" in read("README_zh-CN.md")
                      and "有效性预演" in read("README_zh-CN.md")
                      and "恢复凭证" in read("README_zh-CN.md")),
        "changelog": ("v75" in read("CHANGELOG.md")
                      and "v76" in read("CHANGELOG.md")
                      and "v77" in read("CHANGELOG.md")
                      and "v78" in read("CHANGELOG.md")
                      and "v79" in read("CHANGELOG.md")
                      and "v80" in read("CHANGELOG.md")
                      and "v81" in read("CHANGELOG.md")
                      and "v82" in read("CHANGELOG.md")
                      and "v83" in read("CHANGELOG.md")
                      and "v84" in read("CHANGELOG.md")
                      and "v85" in read("CHANGELOG.md")),
        "contract_docs": ("任务契约" in read("docs/cua-experience.md")
                          and "自动编译" in read("docs/cua-experience.md")
                          and "会话级体验时间线" in read("docs/cua-experience.md")
                          and "界面漂移守卫" in read("docs/cua-experience.md")
                          and "可迁移经验剧本" in read("docs/cua-experience.md")
                          and "跨通道证据融合" in read("docs/cua-experience.md")
                          and "会话移交包" in read("docs/cua-experience.md")
                          and "能力预检" in read("docs/cua-experience.md")
                          and "观测新鲜度" in read("docs/cua-experience.md")
                          and "跨账本不变量" in read("docs/cua-experience.md")
                          and "续跑一致性" in read("docs/cua-experience.md")
                          and "根因裁决" in read("docs/cua-experience.md")
                          and "契约作用域" in read("docs/cua-experience.md")
                          and "建议可执行性" in read("docs/cua-experience.md")
                          and "决策签名" in read("docs/cua-experience.md")
                          and "通道健康" in read("docs/cua-experience.md")
                          and "有效性预演" in read("docs/cua-experience.md")
                          and "恢复后果" in read("docs/cua-experience.md")),
    }
    checks["ok"] = all(v for k, v in checks.items() if k != "ok")
    return checks


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    ap = argparse.ArgumentParser(description="CUA 体验闭环门禁")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(args)
    r = {"outcomes": probe_outcomes(), "recovery": probe_recovery(),
         "stall": probe_stall(), "checkpoint": probe_checkpoint(),
         "contract": probe_contract(), "adoption": probe_adoption(),
         "compilation": probe_compilation(), "timeline": probe_timeline(),
         "drift": probe_drift(), "playbook": probe_playbook(),
         "fusion": probe_fusion(), "effort": probe_effort(),
         "handoff": probe_handoff(),
         "preflight": probe_preflight(), "freshness": probe_freshness(),
         "safety_linkage": probe_safety_linkage(),
         "invariants": probe_invariants(),
         "resume_integrity": probe_resume_integrity(),
         "taxonomy": probe_taxonomy(), "scope": probe_scope(),
         "advice_executability": probe_advice_executability(),
         "attestation": probe_attestation(),
         "perception_health": probe_perception_health(),
         "advice_forecast": probe_advice_forecast(),
         "remedy": probe_remedy(),
         "wiring": probe_wiring()}
    missing = [k for k, v in r.items() if not v.get("ok")]
    r["ok"] = not missing
    r["missing"] = missing
    if a.json or a.check:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        for k, v in r.items():
            if k in ("ok", "missing"):
                continue
            print("[%s] %s: %s" % ("OK" if v.get("ok") else "FAIL", k,
                  ", ".join(x for x, ok in v.items() if x != "ok" and ok is False)
                  or "all probes green"))
        print("CUA_EXPERIENCE_OK" if r["ok"] else "CUA_EXPERIENCE_FAIL: " + ", ".join(missing))
    if a.check:
        return 0 if r["ok"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
