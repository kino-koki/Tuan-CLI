# -*- coding: utf-8 -*-
"""动作效果校验闭环：执行后核对"预期是否真的发生"，失败给替代而非盲目前进。

Skydive 的"动作时仍持续看屏"在模型侧；本模块做 harness 侧可测等价物：
每个动作执行后，比较执行前后观测（控件树/OCR/帧变化/帧差），把结果分成
confirmed / no_change / ambiguous，连续无效动作升级为重新观察请求与安全
替代建议，并写审计总线。默认**只观测与建议**，不改命令轨迹、不改闸门判定；
`strict=True` 时才让 runtime 追加一次 observe 命令到待处理事件。

这是真接线（由 build_agent 挂到 runtime.effect_hooks），不是标签。
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any

from . import diag

# 期望产生可见变化的命令
EXPECT_CHANGE = frozenset({"click", "dblclick", "rightclick", "press",
                           "hotkey", "drag", "scroll", "type", "open"})
NO_EXPECT = frozenset({"done", "observe", "wait", "stop", "say", "mark"})

@dataclass
class EffectRecord:
    seq: int = 0
    cmd: str = ""
    verdict: str = ""            # confirmed | no_change | ambiguous | not_applicable
    reasons: tuple = ()
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    suggestion: str = ""
    t: float = 0.0
    def to_dict(self) -> dict:
        return {"seq": self.seq, "cmd": self.cmd, "verdict": self.verdict,
                "reasons": list(self.reasons), "before": self.before,
                "after": self.after, "suggestion": self.suggestion,
                "t": round(self.t, 4)}

def _digest(obs: Any) -> dict:
    """观测的结构化摘要：绝不存像素，只存计数、签名与帧哈希。"""
    ax = list(getattr(obs, "ax_tree", []) or [])
    ocr = list(getattr(obs, "ocr", []) or [])
    fr = getattr(obs, "frame", None)
    h = ""
    if fr is not None and getattr(fr, "data", None):
        h = hashlib.blake2b(bytes(fr.data), digest_size=8).hexdigest()
    names = [str(x.get("name", "")) for x in ax if isinstance(x, dict)]
    texts = [str(x.get("text", "")) for x in ocr if isinstance(x, dict)]
    return {"ax_count": len(ax), "ocr_count": len(ocr),
            "frame_hash": h,
            "ax_sig": hashlib.blake2b("|".join(names).encode(), digest_size=6).hexdigest(),
            "ocr_sig": hashlib.blake2b("|".join(texts).encode(), digest_size=6).hexdigest()}

class EffectVerifier:
    name = "action_effect"

    def __init__(self, bus: Any = None, strict: bool = False,
                 escalate_after: int = 2) -> None:
        self.bus = bus
        self.strict = strict
        self.escalate_after = max(1, int(escalate_after))
        self.records: list[EffectRecord] = []
        self.stats = {"checks": 0, "confirmed": 0, "no_change": 0,
                      "ambiguous": 0, "escalations": 0, "suggestions": 0}
        self._streak = 0
        self._last: dict = {}
        self._seq = 0

    def attach(self, agent: Any) -> "EffectVerifier":
        rt = getattr(agent, "runtime", None)
        if rt is not None:
            hooks = getattr(rt, "effect_hooks", None)
            if hooks is None:
                hooks = []
                rt.effect_hooks = hooks
            hooks.append(self.note)
        self.bus = self.bus or getattr(agent, "bus", None)
        agent.effect = self
        return self

    def note(self, cmd: Any, obs_after: Any) -> EffectRecord:
        """runtime 在 post_action_verify 后调用；cmd 为已执行命令对象。"""
        self._seq += 1
        line = cmd.to_line() if hasattr(cmd, "to_line") else str(cmd)
        name = getattr(cmd, "name", "")
        after = _digest(obs_after)
        before = dict(self._last)
        self._last = after
        rec = EffectRecord(self._seq, line, "not_applicable", (), before, after,
                           "", time.monotonic())
        try:
            self.stats["checks"] += 1
            if name in NO_EXPECT or not before:
                rec.verdict = "not_applicable"
                rec.reasons = ("首次观测或无预期变化",)
            elif name in EXPECT_CHANGE:
                structured = (after["ax_sig"] != before["ax_sig"]
                              or after["ocr_sig"] != before["ocr_sig"]
                              or after["ax_count"] != before["ax_count"])
                frame = (before["frame_hash"] and after["frame_hash"]
                         and before["frame_hash"] != after["frame_hash"])
                if structured or frame:
                    rec.verdict = "confirmed"
                    rec.reasons = ("控件树/文本变化" if structured else "帧内容变化",)
                    self.stats["confirmed"] += 1
                    self._streak = 0
                elif not before["frame_hash"] and not after["frame_hash"]:
                    # 没有真实帧（dry-run）：无法判定，不谎称成功
                    rec.verdict = "ambiguous"
                    rec.reasons = ("无真实帧可比对（dry-run/结构化观测）",)
                    self.stats["ambiguous"] += 1
                else:
                    rec.verdict = "no_change"
                    rec.reasons = ("动作后画面与控件树均未变化",)
                    self.stats["no_change"] += 1
                    self._streak += 1
                    rec.suggestion = ("建议：先 observe 重新取屏；检查坐标/权限；"
                                      "或改用控件树编号定位")
                    self.stats["suggestions"] += 1
                    if self._streak >= self.escalate_after:
                        self.stats["escalations"] += 1
                        self._emit("audit", "effect_escalation",
                                   {"streak": self._streak, "cmd": line,
                                    "suggestion": rec.suggestion})
            self._emit("audit", "effect_verification", rec.to_dict())
        except Exception as ex:
            diag.record("action_effect.note", ex)
        self.records.append(rec)
        self.records = self.records[-128:]
        return rec

    def _emit(self, topic: str, kind: str, payload: dict) -> None:
        if self.bus is None: return
        try: self.bus.emit(topic, kind, payload)
        except Exception as ex: diag.record("action_effect.emit", ex)

    @property
    def should_reobserve(self) -> bool:
        return self.strict and self._streak >= self.escalate_after

    def report(self) -> dict:
        return {"name": self.name, "strict": self.strict,
                "stats": dict(self.stats), "streak": self._streak,
                "should_reobserve": self.should_reobserve,
                "recent": [r.to_dict() for r in self.records[-8:]]}
