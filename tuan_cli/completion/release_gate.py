# -*- coding: utf-8 -*-
"""交付就绪门禁: 把 P0 三件事的状态代码生成 + 判红, 不手改默认姿态。

前六轮每轮都写「下一步按价值排序: 改默认姿态 -> 三平台出完整数字 ->
/undo 口径对齐实现」, 且都刻意**不改仓库默认值**。原因不是懒, 而是这三项
是产品/发布决策, 需要证据与三平台回归; 在证据不足时宣称「已修」是不诚实的。

本模块把「进度」与「宣称」分开:
  * 三项状态从真实来源读(config.schema.json / boundary.doctor / undo_scope)
  * 只有证据齐了才允许把某项标 resolved; 否则强行宣称 -> refused
  * 任何「上线/发版」请求先过门禁, 输出缺什么、下一步做什么

不改 config.schema.json、不改 README 首页口径、不改默认出网姿态。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

from .undo_scope import ShellUndoLedger, UndoScopeGate

try:
    from tuan_cli.freehand import ThinHarness
    _HAS_FREEHAND = True
except Exception:
    _HAS_FREEHAND = False

P0_ITEMS = (
    ("network_default", "默认出网姿态", "config.schema.json / README 首页口径"),
    ("three_platform", "三平台完整基准", "linux/darwin/win32 带 platform 的存档"),
    ("undo_scope", "/undo 口径对齐", "shell 副作用可观测 + 口径如实"),
)


def _pkg_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@dataclass
class Evidence:
    item: str
    name: str
    source: str
    status: str                 # "open" | "device-ready" | "resolved"
    facts: dict[str, Any] = field(default_factory=dict)
    blockers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"item": self.item, "name": self.name, "source": self.source,
                "status": self.status, "facts": self.facts,
                "blockers": self.blockers}


class DeliveryGate:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    # ---- 三项证据(真实来源) -----------------------------------------------
    def network_default(self) -> Evidence:
        p = os.path.join(_pkg_root(), "config.schema.json")
        default: Any = None
        try:
            d = json.load(open(p, encoding="utf-8"))
            props = json.dumps(d, ensure_ascii=False)
            # 只报告事实, 不做字符串猜值之外的推断
            default = "deny_network_by_default" in props
            facts = {"schema_present": True, "mentions_flag": default,
                     "readme_plain_statement": "outbound network is allowed by default"}
        except Exception as exc:
            facts = {"schema_present": False, "reason": str(exc)}
        return Evidence("network_default", P0_ITEMS[0][1], P0_ITEMS[0][2],
                        "open", facts,
                        ["改默认值需三平台回归 + 用户预期迁移说明",
                         "README 首页「默认允许出网」口径需同步改",
                         "本轮刻意只做门禁, 不翻默认值"])

    def three_platform(self) -> Evidence:
        verified: list[str] = []
        not_run: list[str] = []
        if _HAS_FREEHAND:
            try:
                d = ThinHarness(enable_ecs=False).doctor()
                b = d["boundary"]
                verified = [b["platform"]]
                not_run = list(b["platforms_not_run"])
            except Exception as exc:
                not_run = ["读取失败: %s" % type(exc).__name__]
        else:
            not_run = ["freehand.boundary 不可用"]
        # strongbox 三平台基准装置: 只报告装置状态, 不在此处真跑 12 次子进程,
        # 也不因装置存在就升级 to resolved (另两台机器仍未跑)。
        try:
            from tuan_cli.ecs import box_bench as _bb  # noqa: WPS433
            _here = _bb.current_platform()
            sb_facts = {"available": True, "archive_version": _bb.ARCHIVE_VERSION,
                        "device_platform": _here,
                        "platforms_not_run": [p for p in _bb.REQUIRED_PLATFORMS
                                              if p != _here],
                        "gate": "GATE-BOX-000/002 单平台自评与未跑平台判红"}
        except Exception as exc:  # noqa: BLE001
            sb_facts = {"available": False, "reason": type(exc).__name__}
        return Evidence("three_platform", P0_ITEMS[1][1], P0_ITEMS[1][2],
                        "device-ready", {"verified": verified, "not_run": not_run,
                                         "archive_version": "boundary-archive-p0-1",
                                         "gate": "单平台 stub 自评会被判红",
                                         "sandbox_bench": sb_facts},
                        ["darwin/win32 未跑", "外部语料未加载", "真模型未接",
                         "strongbox 三平台存档仍缺 darwin/win32 实机",
                         "需要公开 模型×任务×厚度 结果矩阵"])

    def undo_scope(self) -> Evidence:
        import tempfile
        led = ShellUndoLedger(tempfile.mkdtemp(prefix="gate-undo-"))
        r = led.report()
        g = UndoScopeGate().check(r, "exact")
        return Evidence("undo_scope", P0_ITEMS[2][1], P0_ITEMS[2][2],
                        "device-ready",
                        {"policy_version": r["policy_version"],
                         "rules": r["rules"], "turns": r["turns"],
                         "exact_claim_refused": g["refused"],
                         "core_ledger_modified": False},
                        ["未接入生产执行链(opt-in 装置)",
                         "U1-U5 边界客观存在, 不能宣称精确 /undo",
                         "需要与 core/ledger.py 的正式接线决策"])

    # ---- 汇总与判红 -------------------------------------------------------
    def evidence(self) -> list[Evidence]:
        return [self.network_default(), self.three_platform(), self.undo_scope()]

    def check(self, claims: dict[str, str] | None = None,
              action: str = "status") -> dict[str, Any]:
        """claims: 想对外宣称的项 -> resolved; 证据不足一律 refused。

        action="release" 时额外要求三项全部 resolved(当前必然拒绝,
        这正是「不假装能发版」的意思)。
        """
        ev = self.evidence()
        by = {e.item: e for e in ev}
        reasons: list[str] = []
        for item, claim in (claims or {}).items():
            e = by.get(item)
            if not e:
                reasons.append("GATE-001 未知 P0 项: %s" % item)
                continue
            if claim == "resolved" and e.status != "resolved":
                reasons.append("GATE-002 %s 证据不足却宣称 resolved (%s)" %
                               (item, e.status))
                reasons.extend("  · " + b for b in e.blockers[:3])
        if action == "release":
            for e in ev:
                if e.status != "resolved":
                    reasons.append("GATE-003 发版被阻断: %s 仍 %s" % (e.item, e.status))
        return {"ok": not reasons, "refused": bool(reasons), "reasons": reasons,
                "action": action, "items": [e.to_dict() for e in ev],
                "resolved_count": sum(1 for e in ev if e.status == "resolved"),
                "policy_version": "delivery-gate-p0-1",
                "default_posture_changed": False}

    def doctor(self) -> dict[str, Any]:
        c = self.check()
        return {"policy_version": "delivery-gate-p0-1",
                "items": c["items"], "resolved_count": c["resolved_count"],
                "release_verdict": self.check(action="release"),
                "p0_order": ["改默认姿态", "三平台出完整数字", "/undo 口径对齐"],
                "principle": "装置先可执行, 宣称必须有证据; 不手改默认姿态",
                "unchanged": ["config.schema.json 默认值", "README 首页网络口径",
                              "core/ledger.py", "main 分支"],
                "honest": "两项推进到 device-ready, 网络姿态仍 open; "
                          "三项均未 resolved, 发版门禁按预期拒绝"}
