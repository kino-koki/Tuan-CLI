# -*- coding: utf-8 -*-
"""效果校验演练：confirmed / no_change / 升级 / strict reobserve 全链路。"""
from __future__ import annotations
from dataclasses import dataclass, field
from types import SimpleNamespace
from . import diag
from .action_effect import EffectVerifier
from .backends import build_agent
from .protocol import Command

def _obs(ax=None, ocr=None, frame=None):
    return SimpleNamespace(ax_tree=ax or [], ocr=ocr or [], frame=frame)

class _Frame:
    def __init__(self, tag): self.data = tag.encode(); self.width = 320; self.height = 240

@dataclass
class EffectDrillReport:
    all_ok: bool = False
    checks: dict = field(default_factory=dict)
    report: dict = field(default_factory=dict)
    verdicts: list = field(default_factory=list)
    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": self.checks,
                "report": self.report, "verdicts": self.verdicts}

class EffectDrill:
    def run(self) -> EffectDrillReport:
        out = EffectDrillReport()
        try:
            a, caps = build_agent()
            v = EffectVerifier(strict=True, escalate_after=2).attach(a)
            c = Command("click", {"x": 10, "y": 10})
            # 首帧（建立基线）→ 变化帧（confirmed）→ 连两次静止（no_change + 升级）
            r0 = v.note(c, _obs(frame=_Frame("A")))
            r1 = v.note(c, _obs(ax=[{"name": "新窗口"}], frame=_Frame("B")))
            same = _obs(ax=[{"name": "新窗口"}], frame=_Frame("B"))
            r2 = v.note(c, same)
            r3 = v.note(c, same)
            out.verdicts = [r0.verdict, r1.verdict, r2.verdict, r3.verdict]
            # strict 下 runtime 的钩子应请求一次 observe
            a.runtime._emit_reobserve(a.controller.epoch())
            pending = [x.to_line() for x in a.runtime.pending_events]
            out.report = v.report()
            out.checks = {
                "first_is_not_applicable": r0.verdict == "not_applicable",
                "change_confirmed": r1.verdict == "confirmed",
                "stale_detected": r2.verdict == "no_change" and r3.verdict == "no_change",
                "suggestion_given": bool(r2.suggestion),
                "escalation_counted": out.report["stats"]["escalations"] >= 1,
                "strict_should_reobserve": out.report["should_reobserve"],
                "reobserve_queued": "observe" in pending,
                "audit_emitted": any(e.kind == "effect_verification"
                                     for e in a.bus.by_topic("audit")),
                "no_pixels_stored": all("frame_hash" in r.after
                                        and len(r.after["frame_hash"]) == 16
                                        for r in (r0, r1, r2, r3)),
                "hook_wired": len(a.runtime.effect_hooks) >= 2,
            }
            out.all_ok = all(out.checks.values())
            return out
        except Exception as ex:
            diag.record("effect_drill", ex)
            out.checks = {"exception": type(ex).__name__}
            return out
