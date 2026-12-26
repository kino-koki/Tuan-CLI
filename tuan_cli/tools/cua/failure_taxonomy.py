# -*- coding: utf-8 -*-
"""声明式根因裁决：把散落在 if/elif 里的"让位逻辑"变成可复核结论。

`ExperienceLoop.debrief` 的判定分支从 v75 长到 v81，根因优先级是
**隐式**的：`stale` 让位给 `drift.suspect` 与 `streak >= stall_after`，
`budget_stop` 也让位，注释写着"有更具体根因时让位给它们"，但用户
永远看不到"这轮到底为什么判成这个、还有哪些根因被压住了"。改一处
elif 顺序就可能悄悄改变结论，没有任何可复核记录。

本模块做**只读旁路**，不改任何判定分支：

- `TAXONOMY` 把根因写成带优先级的声明式单一真源；每个根因有
  `detect` 条件、`source`（对应 `NextBestAction.source`）、`remedy`。
- `arbitrate(outcome)` 从结果卡的 `evidence` 提取信号，收集
  **所有**满足条件的候选，按优先级裁决 `primary` 与 `secondary`；
  被显式条件压制的候选单独列 `suppressed` 并写明 `suppressed_by`。
- `consistent_with_next_action` 校验裁决与实际给出的 `next_best.source`
  是否一致；不一致时如实标 `arbitration_mismatch`，**不偷偷改判定**，
  而是把"隐式优先级与声明式优先级分歧"变成可诊断事实。
- `digest` 稳定可离线重算；结果卡 / 移交包 / `status()` 统一出口。

诚实边界：优先级是**工程约定**，不是形式化因果证明；本层只把已有
判定显式化并复核一致性，不新增判定、不改命令轨迹与闸门。

用法::

    from tuan_cli.tools.cua.failure_taxonomy import arbitrate
    rep = arbitrate(outcome)
    rep.primary, rep.suppressed, rep.consistent_with_next_action
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

#: (id, priority, source, 简述, 恢复建议) —— 数字越小越优先, 与 debrief 顺序一致
TAXONOMY: tuple[tuple[str, int, str, str, str], ...] = (
    ("cancelled", 10, "runtime", "用户取消且无真实执行",
     "重新发起任务或按 resume 提示重新规划"),
    ("blocked", 20, "safety_gate", "命令被闸门明确拒绝",
     "查看 denials / block_reason, 采用安全替代或人工确认"),
    ("scope_mismatch", 25, "contract_scope", "契约落点目标与当前目标不一致",
     "重新编译或显式绑定当前目标的完成契约, 旧尺子不得判本轮达成"),
    ("ineffective_remedy", 27, "remedy_ledger",
     "按维度对账: 上一轮给过的恢复动作没解除根因 (换了动作也在同一坑里)",
     "先逐项核实对应子系统是否真的恢复, 不换皮重试同一路径"),
    ("perception_channel_failure", 28, "perception_health",
     "ax/ocr 双通道连续无信号 (传感器故障, 不等于任务卡住)",
     "先修复/接入观测通道, 不在空观测上继续无效重试"),
    ("stale_evidence", 30, "observation_freshness", "屏幕证据已过期",
     "observe --force 强制重取屏后再判"),
    ("budget_stop", 40, "effort_ledger", "连续动作未推进任何契约条件",
     "停止重试同一路径, 重取屏 / 核对坐标与权限"),
    ("context_switch", 50, "viewport_drift", "已切到别的界面",
     "回到目标应用/窗口后重取屏, 显式确认界面"),
    ("stalled", 60, "action_effect", "连续动作无可观测效果",
     "换定位方式 / 核对权限 / 重新取屏"),
    ("contract_unmet", 70, "task_contract", "命令流走完但完成契约未证实",
     "按契约 hint 用屏幕证据推进, 不凭命令流判完成"),
    ("ambiguous_effect", 80, "action_effect", "有真实帧但效果不可判定",
     "重新取屏或补充可印证的观测通道"),
    ("no_signal", 90, "runtime", "无明确根因的普通未完成",
     "按 runtime 给出的提示重新规划"),
)

def _dict(x: Any) -> dict[str, Any]:
    return dict(x) if isinstance(x, dict) else {}


def _signals(o: Any) -> dict[str, Any]:
    """从结果卡 evidence 提取只读信号（支持对象与 to_dict 后的字典）。"""
    if isinstance(o, dict):
        e = _dict(o.get("evidence"))
        status = str(o.get("status", "") or "")
        nb = o.get("next_best")
    else:
        e = _dict(getattr(o, "evidence", None))
        status = str(getattr(o, "status", "") or "")
        nb = getattr(o, "next_best", None)
    eff = _dict(e.get("effect"))
    fresh = _dict(e.get("freshness"))
    effort = _dict(e.get("effort"))
    drift = _dict(e.get("drift"))
    cs = _dict(e.get("contract"))
    return {
        "status": status,
        "reason": str(e.get("reason", "") or ""),
        "block_reason": str(e.get("block_reason", "") or ""),
        "denied": int(e.get("denied", 0) or 0),
        "cancelled": int(e.get("cancelled", 0) or 0),
        "executed": int(e.get("executed", 0) or 0),
        "commands": int(e.get("commands", 0) or 0),
        "skipped": int(e.get("skipped", 0) or 0),
        "stale": bool(fresh.get("stale")),
        "budget_stop": bool(effort.get("should_stop")),
        "drift_suspect": bool(drift.get("suspect")),
        "streak": int(eff.get("streak", 0) or 0),
        "no_change": int(eff.get("no_change", 0) or 0),
        "n_confirmed": int(eff.get("confirmed", 0) or 0),
        "n_ambiguous": int(eff.get("ambiguous", 0) or 0),
        "contract_set": bool(cs),
        "contract_satisfied": bool(cs.get("satisfied")),
        "scope_mismatch": bool(cs.get("scope_mismatch")),
        "channel_failure": str(_dict(e.get("perception_health"))
                               .get("status", "")) == "failure",
        "ineffective_remedy": bool(_dict(e.get("remedy"))
                                   .get("ineffective")),
        "next_source": (str(nb.get("source", "") or "") if isinstance(nb, dict)
                        else str(getattr(nb, "source", "") or "")),
        "has_next": nb is not None,
    }


@dataclass(frozen=True)
class RootCauseCandidate:
    id: str = ""
    priority: int = 0
    source: str = ""
    detail: str = ""
    remedy: str = ""
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "priority": self.priority,
                "source": self.source, "detail": self.detail,
                "remedy": self.remedy, "evidence": self.evidence}


@dataclass(frozen=True)
class RootCauseReport:
    primary: str = "achieved"     # 达成时无失败根因
    primary_source: str = ""
    candidates: tuple[RootCauseCandidate, ...] = ()
    secondary: tuple[str, ...] = ()
    suppressed: tuple[dict[str, Any], ...] = ()
    rationale: str = ""
    consistent_with_next_action: bool = True
    arbitration_mismatch: bool = False
    digest: str = ""
    signals: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"primary": self.primary,
                "primary_source": self.primary_source,
                "candidates": [x.to_dict() for x in self.candidates],
                "secondary": list(self.secondary),
                "suppressed": [dict(x) for x in self.suppressed],
                "rationale": self.rationale,
                "consistent_with_next_action":
                    self.consistent_with_next_action,
                "arbitration_mismatch": self.arbitration_mismatch,
                "digest": self.digest,
                "note": "声明式优先级是工程约定, 不是形式化因果证明; "
                        "本层只读复核, 不改判定"}


def _digest(body: dict[str, Any]) -> str:
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _detect(rid: str, s: dict[str, Any]) -> tuple[bool, str, str]:
    """返回 (是否成立, 被谁压制, 可复核证据串)。"""
    status, reason = s["status"], s["reason"]
    stall_after = 3  # 与 ExperienceLoop 默认同口径, 仅作裁决展示用
    if rid == "cancelled":
        ok = status == "cancelled" or (
            s["cancelled"] > 0 and s["executed"] == 0
            and reason not in ("done", "planner_done_end"))
        return ok, "", "status=%s cancelled=%d" % (status, s["cancelled"])
    if rid == "blocked":
        ok = (status == "blocked" or s["block_reason"] != ""
              or (s["denied"] > 0 and s["executed"] == 0
                  and s["commands"] > 0))
        return ok, "", "status=%s block_reason=%r denied=%d" % (
            status, s["block_reason"], s["denied"])
    if rid == "scope_mismatch":
        if not s["scope_mismatch"]:
            return False, "", "contract.scope_mismatch=False"
        if s["drift_suspect"]:
            return False, "context_switch", "drift.suspect=True 时让位"
        if s["streak"] >= stall_after:
            return False, "stalled", "streak>=stall_after 时让位"
        return True, "", "scope_mismatch=True 且无更具体根因"
    if rid == "ineffective_remedy":
        if not s["ineffective_remedy"]:
            return False, "", "remedy.ineffective 为空"
        if s["drift_suspect"]:
            return False, "context_switch", "drift.suspect=True 时让位"
        if s["streak"] >= stall_after:
            return False, "stalled", "streak>=stall_after 时让位"
        return True, "", "remedy.ineffective 非空且无更具体根因"
    if rid == "perception_channel_failure":
        if not s["channel_failure"]:
            return False, "", "perception_health.status != failure"
        if s["drift_suspect"]:
            return False, "context_switch", "drift.suspect=True 时让位"
        if s["streak"] >= stall_after:
            return False, "stalled", "streak>=stall_after 时让位"
        return True, "", "channel_failure=True 且无更具体根因"
    if rid == "stale_evidence":
        if not s["stale"]:
            return False, "", "freshness.stale=False"
        # debrief 里 stale 让位给 drift / stall
        if s["drift_suspect"]:
            return False, "context_switch", "drift.suspect=True 时让位"
        if s["streak"] >= stall_after:
            return False, "stalled", "streak>=stall_after 时让位"
        return True, "", "freshness.stale=True 且无更具体根因"
    if rid == "budget_stop":
        if not s["budget_stop"]:
            return False, "", "effort.should_stop=False"
        if s["drift_suspect"]:
            return False, "context_switch", "drift.suspect=True 时让位"
        if s["streak"] >= stall_after:
            return False, "stalled", "streak>=stall_after 时让位"
        return True, "", "effort.should_stop=True 且无更具体根因"
    if rid == "context_switch":
        return (bool(s["drift_suspect"]), "",
                "drift.suspect=%s" % s["drift_suspect"])
    if rid == "stalled":
        ok = (status == "stalled" or s["streak"] >= stall_after
              or (s["no_change"] >= stall_after and s["executed"] > 0))
        return ok, "", "status=%s streak=%d no_change=%d" % (
            status, s["streak"], s["no_change"])
    if rid == "contract_unmet":
        ok = s["contract_set"] and not s["contract_satisfied"]
        return ok, "", "contract_set=%s satisfied=%s" % (
            s["contract_set"], s["contract_satisfied"])
    if rid == "ambiguous_effect":
        return (s["n_ambiguous"] > 0 and s["n_confirmed"] == 0, "",
                "ambiguous=%d confirmed=%d" % (s["n_ambiguous"],
                                               s["n_confirmed"]))
    if rid == "no_signal":
        ok = status not in ("achieved", "cancelled", "blocked", "stalled")
        return ok, "", "status=%s reason=%r" % (status, reason)
    return False, "", "unknown root cause id"


def arbitrate(o: Any) -> RootCauseReport:
    """对一张结果卡做只读根因裁决（纯函数、离线）。"""
    s = _signals(o)
    candidates: list[RootCauseCandidate] = []
    suppressed: list[dict[str, Any]] = []
    for rid, pri, src, detail, remedy in TAXONOMY:
        ok, by, why = _detect(rid, s)
        if ok:
            candidates.append(RootCauseCandidate(rid, pri, src, detail,
                                                 remedy, why))
        elif by:
            suppressed.append({"id": rid, "suppressed_by": by,
                               "detail": why})
    candidates.sort(key=lambda x: x.priority)
    primary = candidates[0].id if candidates else "achieved"
    primary_source = candidates[0].source if candidates else ""
    secondary = tuple(x.id for x in candidates[1:])
    expected = primary_source
    has_next = s["has_next"]
    next_source = s["next_source"]
    consistent = ((not has_next and not candidates)
                  or (has_next and next_source == expected))
    mismatch = not consistent
    if candidates:
        rationale = ("%d 个根因候选 (%s); 按声明式优先级 P=%d 由 %r 胜出"
                     % (len(candidates), ",".join(x.id for x in candidates),
                        candidates[0].priority, primary))
    else:
        rationale = "无失败根因候选 (本轮按结果卡判为达成/无未完成信号)"
    if suppressed:
        rationale += "; 被显式压制: %s" % ",".join(
            "%s←%s" % (x["id"], x["suppressed_by"]) for x in suppressed)
    if mismatch:
        rationale += ("; ⚠ 裁决与 next_best 分歧 (裁决=%r, next_best=%r), "
                      "如实标记仲裁不一致, 不偷偷改判定"
                      % (expected, next_source))
    body = {"primary": primary, "candidates":
            [x.to_dict() for x in candidates],
            "suppressed": suppressed, "rationale": rationale,
            "consistent": consistent}
    return RootCauseReport(primary, primary_source, tuple(candidates),
                           secondary, tuple(suppressed), rationale,
                           consistent, mismatch, _digest(body), dict(s))


def report() -> dict[str, Any]:
    """规则清单（只读, 供 status() 暴露）。"""
    return {"name": "failure_taxonomy",
            "count": len(TAXONOMY),
            "taxonomy": [{"id": i, "priority": p, "source": s,
                          "detail": d, "remedy": r}
                         for i, p, s, d, r in TAXONOMY],
            "note": "数字越小越优先; 声明式工程约定, 不是形式化因果证明"}
