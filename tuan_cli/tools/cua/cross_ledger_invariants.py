# -*- coding: utf-8 -*-
"""跨账本语义不变量：每条链自证清白 != 这些链说的是同一件事。

前面每一层都能**链内**自证：契约链、会话时间线、经验剧本、努力账本、
漂移判定、姿态预算、移交包都各带哈希复核。但没有任何一层检查
**链与链之间互相矛盾** —— 例如契约声称 `satisfied` 而努力账本说
本场 0 个动作产生过推进；或某条契约记录同时标 `suspect=True`
却又写进了 `confirmed` 转移。单条链内部哈希完全正确，合起来却是
互相打架的证据。这类"局部一致、全局撒谎"几乎没人做成可运行闭环。

本模块把跨链约束写成一组**可证伪、带 ID、带 remedy** 的不变量，
输入是 `handoff.build()` 的只读移交包（纯 dict），因此：

- 完全**离线可复核**：不依赖运行时状态、不联网、不碰任何链路；
- 与链内哈希**互补**：哈希防事后改写，本层防语义矛盾；
  篡改一条链时两处都会响，但报的是不同根因；
- 接进 `handoff.verify()` 作为统一出口，结果卡 / `status()` 也可读。

诚实边界：不变量是工程约束，不是形式化证明；`skipped` 表示"该场景
没有足够信息判定"，如实跳过而非假装通过。只观测/判定/建议，不改
命令轨迹与闸门。

用法::

    from tuan_cli.tools.cua import cross_ledger_invariants as cli
    rep = cli.check(handoff.build(agent.experience))
    rep.ok, rep.violations, rep.digest
    cli.check(pkg).to_dict()
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from . import effort_ledger, playbook_memory, session_timeline, task_contract

_SEVERITIES = ("critical", "warn")
_STATUSES = ("pass", "fail", "skipped")

#: ID -> (严重度, 说明, 违反复法)
_RULES: dict[str, tuple[str, str, str]] = {
    "I01_confirmed_requires_chain": (
        "critical", "契约声称已由屏幕证据证实, 但契约链里无任何 confirmed 转移",
        "重取屏并重新走证据链; 不要把结论直接写成 satisfied"),
    "I02_satisfied_requires_productive": (
        "critical", "契约已证实, 但努力账本显示本场没有任何动作产生过推进",
        "核对契约确认发生在哪个动作之后, 补齐/修正努力归因"),
    "I03_suspect_blocks_confirmation": (
        "critical", "界面漂移 suspect 的记录里出现了 confirmed 转移",
        "切走期间的观测不得证实屏幕判据; 显式确认回到目标界面后重取屏"),
    "I04_stale_blocks_confirmation": (
        "critical", "证据过期 evidence_stale 的记录里出现了 confirmed 转移",
        "过期证据不得证实屏幕判据; 强制重取屏后再判"),
    "I05_fusion_conflict_blocks_confirmation": (
        "critical", "跨通道裁决为 conflict 的记录里出现了 confirmed 转移",
        "冲突未消解不得证实判据; 补齐互相印证的通道"),
    "I06_gated_frame_no_confirm": (
        "critical", "gated 回退旧观测的记录里出现了 frame_changed 的 confirmed",
        "帧差门控期间不得拿旧帧假称新变化"),
    "I07_playbook_requires_clean_timeline": (
        "critical", "经验剧本已入库, 但会话时间线复核未通过",
        "时间线不干净时不得准入经验剧本"),
    "I08_playbook_only_achieved": (
        "critical", "经验剧本含非 achieved 条目",
        "只准入已证实达成的一轮"),
    "I09_effort_covers_contract": (
        "warn", "契约链记录数多于努力账本动作数, 存在未归因的契约观测",
        "每个契约 note 都应有对应的动作归因记录"),
    "I10_drift_baseline_not_washed": (
        "critical", "判为界面切换, 但基线与当前界面完全相同 (漂移洗白)",
        "基线绝不自动更新; 只有显式 confirm_viewport 才重置"),
    "I11_stale_state_agreement": (
        "warn", "新鲜度读数为 stale, 契约却已证实且链上无 stale 留痕",
        "过期状态下的证实应有可复核的例外说明"),
    "I12_chains_internally_verified": (
        "critical", "至少一条证据链自身哈希复核未通过",
        "先修复链内完整性, 再谈跨链一致性"),
    "I13_checkpoint_has_fingerprint": (
        "critical", "移交包含检查点但缺少落点环境指纹 (旧格式检查点)",
        "重新落一次检查点; 无指纹的落点不参与续跑对账"),
    "I14_checkpoint_timeline_prefix": (
        "critical", "检查点落点的时间线头不在当前时间线链中 (叙事被改写)",
        "时间线只可追加不可改写; 重新落检查点后再交接"),
    "I15_root_cause_consistent_with_action": (
        "critical", "结果卡的声明式根因裁决与实际 next_best 分歧",
        "核对 debrief 隐式优先级与 TAXONOMY 声明式优先级, 如实修正裁决表"),
    "I16_scope_mismatch_blocks_confirmation": (
        "critical", "契约作用域不一致的记录里出现了 confirmed 转移",
        "旧目标的完成契约不得判本轮达成; 重新编译/绑定契约"),
    "I17_root_cause_digest_recomputable": (
        "critical", "结果卡根因裁决摘要无法离线重算 (裁决被事后改写)",
        "用 failure_taxonomy.arbitrate 对结果卡重算, 不接受随包写死的摘要"),
    "I18_command_advice_executable": (
        "critical", "结果卡给出 command 类下一步但行协议解析不了或带假参数",
        "用 protocol.parse_line 校验动作串, 去掉被静默吞掉的多余 token"),
    "I19_outcome_attestation_consistent": (
        "critical", "结果卡结论与时间线 attestation 事件/随包签名三方脱节",
        "用 outcome_attestation.verify_package 离线重算, 改写卡片或事件都不接受"),
    "I20_advice_forecast_recomputable": (
        "critical", "结果卡建议有效性预演摘要无法离线重算 (预演被事后改写)",
        "用 advice_forecast.forecast 对结果卡重算, 不接受随包写死的结论"),
    "I21_channel_failure_blocks_confirmation": (
        "critical", "ax/ocr 双通道故障 (传感器坏) 的记录里出现了 confirmed 转移",
        "通道无信号不等于条件未满足; 先修复观测通道, 不接受空观测证实判据"),
    "I22_remedy_ledger_recomputable": (
        "critical", "恢复后果账本链无法离线复核 (维度对账被事后改写)",
        "重算 remedy 链 seq/prev/hash/维度白名单; 无效恢复不得谎称 resolved"),
}


@dataclass(frozen=True)
class InvariantResult:
    id: str = ""
    severity: str = "critical"
    status: str = "skipped"
    evidence: str = ""
    remedy: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "severity": self.severity,
                "status": self.status, "evidence": self.evidence,
                "remedy": self.remedy}


@dataclass(frozen=True)
class InvariantReport:
    ok: bool = True
    checks: int = 0
    passed: int = 0
    violations: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    results: tuple[InvariantResult, ...] = ()
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "checks": self.checks,
                "passed": self.passed,
                "violations": list(self.violations),
                "warnings": list(self.warnings),
                "skipped": list(self.skipped),
                "results": [x.to_dict() for x in self.results],
                "digest": self.digest,
                "note": "链内哈希防改写, 本层防链间语义矛盾; 两者互补",
                "rules": {k: {"severity": v[0], "detail": v[1],
                              "remedy": v[2]} for k, v in _RULES.items()}}


def _dict(x: Any) -> dict[str, Any]:
    return dict(x) if isinstance(x, dict) else {}


def _confirmed(rec: dict[str, Any]) -> list[str]:
    tr = rec.get("transitions") or {}
    return [k for k, v in tr.items() if v == "confirmed"] if isinstance(tr, dict) else []


def _fusion_verdicts(rec: dict[str, Any]) -> list[str]:
    f = rec.get("fusion") or {}
    if not isinstance(f, dict):
        return []
    return [str(x.get("verdict", "")) for x in f.values()
            if isinstance(x, dict)]


def _hash(results: list[InvariantResult]) -> str:
    raw = json.dumps([x.to_dict() for x in results], ensure_ascii=False,
                     sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def check(pkg: dict[str, Any]) -> InvariantReport:
    """对一份只读移交包做跨链语义一致性复核（纯函数、离线）。"""
    if not isinstance(pkg, dict):
        return InvariantReport(ok=False, checks=0,
                               results=(InvariantResult(
                                   "I00_package", "critical", "fail",
                                   "非字典移交包", "重新生成移交包"),))
    contract = _dict(pkg.get("contract"))
    cchain = [dict(x) for x in (contract.get("chain") or [])
              if isinstance(x, dict)]
    csat = bool(contract.get("satisfied"))
    tl = [dict(x) for x in (_dict(pkg.get("timeline")).get("chain") or [])
          if isinstance(x, dict)]
    pb = [dict(x) for x in (_dict(pkg.get("playbook")).get("chain") or [])
          if isinstance(x, dict)]
    ef = [dict(x) for x in (_dict(pkg.get("effort")).get("chain") or [])
          if isinstance(x, dict)]
    drift = _dict(pkg.get("drift"))
    fresh = _dict(_dict(pkg.get("freshness")).get("report"))

    verdicts: dict[str, bool | None] = {}

    # I12: 链内完整性是跨链判定的前提
    chain_checks = {
        "contract": (task_contract.verify_chain(cchain)["ok"] if cchain else True),
        "timeline": (session_timeline.verify(tl).ok if tl else True),
        "playbook": (playbook_memory.verify(pb)["ok"] if pb else True),
        "effort": (effort_ledger.verify(ef)["ok"] if ef else True),
    }
    verdicts["I12_chains_internally_verified"] = all(chain_checks.values())

    # I13 / I14: 检查点落点指纹与当前时间线叙事一致
    cps = [dict(x) for x in (pkg.get("checkpoints") or [])
           if isinstance(x, dict)]
    tl_hashes = {str(x.get("hash", "")) for x in tl}
    if cps:
        verdicts["I13_checkpoint_has_fingerprint"] = all(
            bool(str(_dict(x.get("env_fingerprint")).get("digest", "")))
            for x in cps)
        heads = [str(_dict(x.get("env_fingerprint")).get("timeline_head", ""))
                 for x in cps]
        verdicts["I14_checkpoint_timeline_prefix"] = all(
            (not h) or h in tl_hashes for h in heads)
    else:
        verdicts["I13_checkpoint_has_fingerprint"] = None
        verdicts["I14_checkpoint_timeline_prefix"] = None

    # I15 / I17: 结果卡根因裁决与实际动作一致, 且摘要可离线重算
    from .failure_taxonomy import arbitrate
    outcomes = [dict(x) for x in (pkg.get("outcomes") or [])
                if isinstance(x, dict)]
    rcs: list[dict[str, Any]] = []
    for _o in outcomes:
        _rc = _dict(_o.get("evidence")).get("root_cause")
        if isinstance(_rc, dict):
            rcs.append(dict(_rc))
    if rcs:
        verdicts["I15_root_cause_consistent_with_action"] = all(
            bool(x.get("consistent_with_next_action")) for x in rcs)
        recomputed = [arbitrate(x).digest for x in outcomes
                      if isinstance(_dict(x.get("evidence")).get("root_cause"),
                                    dict)]
        verdicts["I17_root_cause_digest_recomputable"] = all(
            a == b for a, b in zip(recomputed,
                                   [str(x.get("digest", "")) for x in rcs]))
    else:
        verdicts["I15_root_cause_consistent_with_action"] = None
        verdicts["I17_root_cause_digest_recomputable"] = None

    # I16: 契约作用域不一致不得证实旧尺子
    verdicts["I16_scope_mismatch_blocks_confirmation"] = not any(
        bool(x.get("scope_mismatch")) and _confirmed(x) for x in cchain)

    # I18 / I19: 建议可执行性 + 结果卡决策签名三方对账
    from .advice_executability import assess
    from .outcome_attestation import verify_package
    bad_advice: list[str] = []
    for i, _o in enumerate(outcomes):
        _nb = _o.get("next_best")
        if isinstance(_nb, dict) and _nb.get("kind") == "command":
            _a = assess(_nb)
            if _a.status in ("unparseable", "silent_args_dropped"):
                bad_advice.append("outcomes[%d]:%s" % (i, _a.status))
    verdicts["I18_command_advice_executable"] = not bad_advice
    att = verify_package(pkg)
    verdicts["I19_outcome_attestation_consistent"] = bool(att["ok"])

    # I20: 建议有效性预演可离线重算
    from .advice_forecast import forecast
    forecasts = [_dict(_dict(x.get("evidence")).get("advice_forecast"))
                 for x in outcomes]
    real_fc = [(i, f) for i, f in enumerate(forecasts) if f]
    if real_fc:
        recomputed_fc = [forecast(outcomes[i]).digest for i, _ in real_fc]
        declared_fc = [str(f.get("digest", "")) for _, f in real_fc]
        verdicts["I20_advice_forecast_recomputable"] = (
            recomputed_fc == declared_fc)
        futile = [(i, f) for i, f in real_fc
                  if f.get("status") == "futile"]
        ok_futile = all(bool(f.get("remedy")) for _, f in futile)
    else:
        verdicts["I20_advice_forecast_recomputable"] = None
        ok_futile = True
    # I21: 传感器故障时不得拿空观测证实屏幕判据
    ph = _dict(pkg.get("perception_health"))
    verdicts["I21_channel_failure_blocks_confirmation"] = not (
        ph.get("status") == "failure" and any(_confirmed(x) for x in cchain))
    # futile 必须带 remedy, 并入 I20 的判定 (不新增 ID)
    if real_fc and not ok_futile:
        verdicts["I20_advice_forecast_recomputable"] = False

    # I22: 恢复后果账本链可离线复核, 且无效恢复不得谎称 resolved
    from .remedy_ledger import RemedyLedger
    rem = _dict(pkg.get("remedy"))
    if rem:
        lr = RemedyLedger()
        lr.chain = [dict(x) for x in (rem.get("chain") or [])
                    if isinstance(x, dict)]
        vchain = lr.verify()
        declared_last = _dict(rem.get("last"))
        ineffective = declared_last.get("ineffective") or []
        trans = _dict(declared_last.get("transitions"))
        consistent = all(trans.get(d) != "resolved" for d in ineffective)
        verdicts["I22_remedy_ledger_recomputable"] = bool(
            vchain["ok"] and consistent)
    else:
        verdicts["I22_remedy_ledger_recomputable"] = None

    # I01: satisfied 必须有链上 confirmed 转移
    any_confirmed = any(_confirmed(x) for x in cchain)
    verdicts["I01_confirmed_requires_chain"] = (not csat) or any_confirmed

    # I02: 有努力账本时, satisfied 需要至少一个 productive 动作
    if csat and ef:
        verdicts["I02_satisfied_requires_productive"] = any(
            x.get("outcome") == "productive" for x in ef)
    else:
        verdicts["I02_satisfied_requires_productive"] = None

    # I03-I06: 每条阻断标记都不得与 confirmed 同现
    for key, pred in (
        ("I03_suspect_blocks_confirmation",
         lambda x: bool(x.get("suspect"))),
        ("I04_stale_blocks_confirmation",
         lambda x: bool(x.get("evidence_stale"))),
        ("I05_fusion_conflict_blocks_confirmation",
         lambda x: "conflict" in _fusion_verdicts(x)),
    ):
        verdicts[key] = not any(pred(x) and _confirmed(x) for x in cchain)
    verdicts["I06_gated_frame_no_confirm"] = not any(
        bool(x.get("gated")) and any(k.startswith("frame_changed")
                                     for k in _confirmed(x)) for x in cchain)

    # I07 / I08: 经验剧本准入
    verdicts["I07_playbook_requires_clean_timeline"] = (
        not pb or chain_checks["timeline"])
    verdicts["I08_playbook_only_achieved"] = all(
        x.get("status") == "achieved" for x in pb)

    # I09: 契约观测不应多于动作归因
    if cchain and ef:
        verdicts["I09_effort_covers_contract"] = len(ef) >= len(cchain)
    else:
        verdicts["I09_effort_covers_contract"] = None

    # I10: 漂移基线不自动洗白
    last = _dict(drift.get("last"))
    if last.get("status") == "context_switch":
        verdicts["I10_drift_baseline_not_washed"] = (
            _dict(last.get("baseline")) != _dict(last.get("current")))
    else:
        verdicts["I10_drift_baseline_not_washed"] = None

    # I11: stale 读数与链上留痕一致
    if fresh.get("state") == "stale" and csat:
        verdicts["I11_stale_state_agreement"] = any(
            x.get("evidence_stale") for x in cchain)
    else:
        verdicts["I11_stale_state_agreement"] = None

    results: list[InvariantResult] = []
    for iid, (sev, detail, remedy) in _RULES.items():
        v = verdicts.get(iid)
        if v is None:
            status, ev = "skipped", "该场景无足够信息判定, 如实跳过"
        elif v:
            status, ev = "pass", detail + " —— 未发现违反"
        else:
            status, ev = "fail", detail
        results.append(InvariantResult(iid, sev, status, ev, remedy))

    fails = [x.id for x in results if x.status == "fail"]
    crit = [x.id for x in results
            if x.status == "fail" and x.severity == "critical"]
    warns = [x.id for x in results
             if x.status == "fail" and x.severity == "warn"]
    skip = [x.id for x in results if x.status == "skipped"]
    return InvariantReport(not fails, len(results),
                           sum(1 for x in results if x.status == "pass"),
                           tuple(crit), tuple(warns), tuple(skip),
                           tuple(results), _hash(results))


def report() -> dict[str, Any]:
    """规则清单（只读, 供 status() 暴露）。"""
    return {"name": "cross_ledger_invariants",
            "rules": {k: {"severity": v[0], "detail": v[1],
                          "remedy": v[2]} for k, v in _RULES.items()},
            "count": len(_RULES)}
