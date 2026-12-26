# -*- coding: utf-8 -*-
"""观测通道健康：分清"任务没完成"和"传感器自己坏了"。

前面每一层都**默认观测通道还能用**：`observation_freshness` 管证据 TTL
（时间），`viewport_drift` 管界面来源，`evidence_fusion` 管单轮印证，
`ProgressLedger` 管"没看到条件就记一次 miss"。但通道静默失效时
（ax_provider 恒返回 [] / OCR 后端掉线 / 帧源断流），这些层会把
"根本没观测到"当成"条件未满足"，一路把 agent 推向 stalled /
budget_stop / 无效重试 —— **传感器故障被伪装成任务卡住**。

本模块给三个结构化通道（ax / ocr / frame）做只读健康归因：

- `note(obs, ...)` 消费 `on_effect` 里**同一份真实观测**（不另取屏），
  逐通道记 present / absent，写 sha256 链可离线复核；
- 连续缺席达阈值 → `failure`，附 `channels`、`reason`、`remedy`；
  静帧只记 `static_frames` 辅助信号，**不**把正常静态屏判成故障；
- `inconclusive=True` 明确声明"本轮无信号不等于条件未满足"，
  由根因裁决 / 建议预演 / 姿态预算消费，不偷偷改 `ProgressLedger`
  的既有 misses 语义；
- `verify()` 离线重算链：seq 连续、prev 衔接、hash 一致、状态字段
  白名单，篡改/断链/乱序全判红。

诚实边界：只做**可用性归因**，不证明通道内容正确、不修复通道、
不改命令轨迹与闸门；阈值是工程约定，`degraded` 与 `failure` 都如实
标注置信度，不声称覆盖所有感知后端。

用法::

    h = PerceptionHealth()
    v = h.note(obs)
    v.status, v.inconclusive, h.verify(), h.report()
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from .task_contract import summarize

_CHANNELS = ("ax", "ocr", "frame")
_STATES = ("healthy", "degraded", "failure")


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class ChannelVerdict:
    status: str = "healthy"
    channels: tuple[str, ...] = ()
    absent: tuple[str, ...] = ()
    absent_streak: int = 0
    static_frames: int = 0
    inconclusive: bool = False
    confidence: str = "high"
    reason: str = ""
    remedy: str = ""
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "channels": list(self.channels),
                "absent": list(self.absent),
                "absent_streak": self.absent_streak,
                "static_frames": self.static_frames,
                "inconclusive": self.inconclusive,
                "confidence": self.confidence, "reason": self.reason,
                "remedy": self.remedy, "digest": self.digest,
                "note": "通道无信号不等于条件未满足; 只做可用性归因"}


class PerceptionHealth:
    """三通道可用性账本；只读归因, 不改闸门与契约链。"""
    name = "perception_health"

    def __init__(self, *, absent_after: int = 3,
                 bus: Any = None) -> None:
        self.absent_after = max(2, int(absent_after))
        self.bus = bus
        self.chain: list[dict[str, Any]] = []
        self.verdicts: list[ChannelVerdict] = []
        self.absent_streak = 0
        self.static_frames = 0
        self.last_frame_hash = ""
        self.stats = {"notes": 0, "healthy": 0, "degraded": 0,
                      "failure": 0, "inconclusive": 0,
                      "ax_present": 0, "ocr_present": 0,
                      "frame_present": 0, "static_frames": 0}

    @staticmethod
    def channels_of(obs_or_summary: Any) -> dict[str, bool]:
        """逐通道可用性（只读；summary dict 与观测对象都可）。"""
        if isinstance(obs_or_summary, dict) and "ax_count" in obs_or_summary:
            s = dict(obs_or_summary)
        else:
            s = summarize(obs_or_summary)
        ax = int(s.get("ax_count", 0) or 0) > 0 or bool(s.get("ax_names"))
        ocr = int(s.get("ocr_count", 0) or 0) > 0 or bool(s.get("ocr_texts"))
        frame = bool(str(s.get("frame_hash", "") or ""))
        return {"ax": bool(ax), "ocr": bool(ocr), "frame": bool(frame)}

    def note(self, obs_or_summary: Any, *,
             gated: bool = False) -> ChannelVerdict:
        """记一轮真实观测的通道健康（不执行、不取屏）。"""
        self.stats["notes"] += 1
        present = self.channels_of(obs_or_summary)
        for c, ok in present.items():
            if ok:
                self.stats[c + "_present"] += 1
        absent = tuple(c for c in _CHANNELS if not present[c])
        # 两个结构化文本通道全缺席才算"本轮无信号"; 仅 frame 缺席时
        # 仍有 ax/ocr 可用, 不能判成无信号。
        text_absent = not (present["ax"] or present["ocr"])
        if text_absent:
            self.absent_streak += 1
        else:
            self.absent_streak = 0
        # 静帧只作辅助信号: 正常静态屏不算通道故障
        if isinstance(obs_or_summary, dict):
            fh = str(obs_or_summary.get("frame_hash", "") or "")
        else:
            fh = str(summarize(obs_or_summary).get("frame_hash", "") or "")
        if fh and fh == self.last_frame_hash:
            self.static_frames += 1
            self.stats["static_frames"] += 1
        else:
            self.static_frames = 0
        if fh:
            self.last_frame_hash = fh

        if self.absent_streak >= self.absent_after:
            status = "failure"
            confidence = "high"
            reason = ("连续 %d 轮 ax/ocr 双通道无信号%s；本轮'没看到条件'"
                      "不能判成条件未满足"
                      % (self.absent_streak,
                         " (gated 回退旧观测)" if gated else ""))
            remedy = ("先修复/接入观测通道 (ax_provider / ocr_provider / "
                      "帧源)，再重跑；单纯重取屏或重试动作不会恢复信号")
        elif self.absent_streak > 0:
            status = "degraded"
            confidence = "medium"
            reason = ("连续 %d 轮 ax/ocr 双通道无信号，尚未达 failure 阈值 %d"
                      % (self.absent_streak, self.absent_after))
            remedy = ("留意通道是否持续掉线；达阈值后按通道故障处理，"
                      "不把无信号当任务卡住")
        else:
            status = "healthy"
            confidence = "high"
            reason = "ax/ocr 至少一通道有结构化信号"
            remedy = ""
        inconclusive = status in ("degraded", "failure")
        v = ChannelVerdict(status, tuple(c for c in _CHANNELS
                                         if present[c]), absent,
                           self.absent_streak, self.static_frames,
                           inconclusive, confidence, reason, remedy, "")
        body: dict[str, Any] = {
            "seq": len(self.chain) + 1,
            "present": present, "absent": list(absent),
            "absent_streak": self.absent_streak,
            "static_frames": self.static_frames,
            "status": status, "confidence": confidence,
            "inconclusive": inconclusive, "gated": bool(gated),
            "channels": list(v.channels)}
        prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
        body["prev_hash"] = prev
        body["hash"] = _sha({"prev": prev, **{k: v2 for k, v2 in
                                               body.items()
                                               if k not in ("hash",
                                                            "prev_hash")}})
        v = ChannelVerdict(v.status, v.channels, v.absent,
                           v.absent_streak, v.static_frames,
                           v.inconclusive, v.confidence, v.reason,
                           v.remedy, body["hash"][:16])
        self.chain.append(body)
        self.verdicts.append(v)
        self.stats[status] = self.stats.get(status, 0) + 1
        if inconclusive:
            self.stats["inconclusive"] += 1
        return v

    @property
    def status(self) -> str:
        return self.verdicts[-1].status if self.verdicts else "healthy"

    @property
    def failure(self) -> bool:
        return self.status == "failure"

    def verify(self) -> dict[str, Any]:
        """离线复核链；篡改/断链/乱序/未知状态全判红。"""
        prev = "0" * 64
        for i, r in enumerate(self.chain):
            if not isinstance(r, dict):
                return {"ok": False, "reason": "non-dict at %d" % i}
            if int(r.get("seq", -1)) != i + 1:
                return {"ok": False, "reason": "seq gap at %d" % i}
            if str(r.get("prev_hash", "")) != prev:
                return {"ok": False, "reason": "prev_hash break at %d" % i}
            if str(r.get("status", "")) not in _STATES:
                return {"ok": False, "reason": "bad status at %d" % i}
            body = {k: v for k, v in r.items() if k != "hash"}
            if _sha({"prev": prev, **{k: v for k, v in body.items()
                                       if k != "prev_hash"}}) != r["hash"]:
                return {"ok": False, "reason": "hash mismatch at %d" % i}
            prev = str(r["hash"])
        return {"ok": True, "records": len(self.chain),
                "head": prev[:16],
                "note": "链内复核; 与跨账本不变量互补"}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status,
                "failure": self.failure,
                "absent_after": self.absent_after,
                "stats": dict(self.stats),
                "last": self.verdicts[-1].to_dict()
                if self.verdicts else None,
                "chain": [dict(x) for x in self.chain],
                "verify": self.verify(),
                "note": "只做可用性归因, 不证明通道内容正确"}
