# -*- coding: utf-8 -*-
"""跨通道证据融合：OCR / 控件树 / 帧三个观测通道互相印证才许证实目标。

这是 CUA 正确性里几乎没人做的一层。已有 ``ProgressLedger`` 的每条判据
只看**单个通道**：``ocr_contains`` 命中就 confirmed，``ax_contains`` 命中
就 confirmed。但真实界面里三个通道经常互相矛盾：

- OCR 读到"导出成功"（其实是后台通知/水印/上一屏残影），
  控件树里"确认"对话框还杵着，帧哈希也几乎没变；
- 控件树出现"完成"按钮（仅表示可点，不表示已完成），
  OCR 却仍显示"处理中"；
- 帧变了（只是动画/光标），结构化文本一个没动。

单通道命中就把契约判成"已由屏幕证据证实"，等于把假阳性当成功。

本模块做**可选**的融合门控，默认行为逐字不变：

- 把观测拆成三通道证据 ``ax / ocr / frame``，计算每个通道对某条
  ``Criterion`` 的 ``supports / contradicts / silent``。
- 只有 ``supports`` 通道数 ≥ ``min_corroboration`` 且无任何
  ``contradicts`` 才允许该判据 confirmed；冲突时标 ``conflict``，
  给出可复核的 ``reasons``，链上留痕而非静默吞掉。
- 面板/动画这类"帧变但文本稳定"如实标 ``frame_only``，不猜语义；
  通道缺失（无 OCR 后端 / 无控件树）如实标 ``silent``，不假装印证。

诚实边界：只观测/判定/建议，不改命令轨迹与闸门；融合不是语义理解，
"两通道都说 X"仍不等于"目标真的达成"，只是把假阳性门槛抬高。
不存像素。

用法::

    f = EvidenceFusion()
    v = f.assess(Criterion("ocr_contains", "导出成功"), summary)
    ProgressLedger.note(obs, fusion=v)   # 未传 fusion 时旧行为不变
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .task_contract import Criterion, summarize

CHANNELS = ("ax", "ocr", "frame")
_DECISIONS = frozenset({"supports", "contradicts", "silent"})
_VERDICTS = frozenset({"corroborated", "single_channel", "conflict",
                       "no_signal", "frame_only"})


@dataclass(frozen=True)
class ChannelVote:
    channel: str = ""
    decision: str = "silent"
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"channel": self.channel, "decision": self.decision,
                "reason": self.reason}


@dataclass(frozen=True)
class FusionVerdict:
    """一次判据级融合裁决，可离线复核。"""
    key: str = ""
    kind: str = ""
    value: str = ""
    verdict: str = "no_signal"
    allow_confirm: bool = False
    supports: int = 0
    contradicts: int = 0
    min_corroboration: int = 2
    votes: tuple[ChannelVote, ...] = ()
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "kind": self.kind, "value": self.value,
                "verdict": self.verdict, "allow_confirm": self.allow_confirm,
                "supports": self.supports, "contradicts": self.contradicts,
                "min_corroboration": self.min_corroboration,
                "votes": [v.to_dict() for v in self.votes],
                "reasons": list(self.reasons)}


def _texts(s: dict[str, Any]) -> tuple[list[str], list[str]]:
    ax = [str(x) for x in (s.get("ax_names") or [])]
    ocr = [str(x) for x in (s.get("ocr_texts") or [])]
    return ax, ocr


def _has_value(items: list[str], value: str) -> bool:
    return any(value in x for x in items)


class EvidenceFusion:
    """判据级跨通道印证门控；无状态、确定性、无网络。"""
    name = "evidence_fusion"

    def __init__(self, *, min_corroboration: int = 2) -> None:
        self.min_corroboration = max(1, int(min_corroboration))
        self.stats = {"assessments": 0, "corroborated": 0,
                      "single_channel": 0, "conflict": 0,
                      "no_signal": 0, "frame_only": 0, "blocks": 0}

    # ------------------------------------------------------------ 通道投票
    def _vote(self, c: Criterion, s: dict[str, Any]) -> list[ChannelVote]:
        ax, ocr = _texts(s)
        frame = str(s.get("frame_hash") or "")
        votes: list[ChannelVote] = []
        v = str(c.value)

        if c.kind == "ocr_contains":
            votes.append(ChannelVote(
                "ocr", "supports" if _has_value(ocr, v) else
                ("contradicts" if ocr else "silent"),
                "OCR 文本命中 %r" % v if _has_value(ocr, v) else
                ("OCR 有内容但未命中（仍显示旧状态）" if ocr else "无 OCR 后端/无文本")))
            # 控件树同名文本可作独立印证；若控件树仍是对话框/处理中则冲突
            if ax:
                if _has_value(ax, v):
                    votes.append(ChannelVote("ax", "supports",
                                            "控件树也出现 %r" % v))
                elif any(k in x for x in ax
                         for k in ("处理中", "加载中", "请稍候", "确认", "取消")):
                    votes.append(ChannelVote(
                        "ax", "contradicts",
                        "控件树仍是未完成态控件（对话框/进行中），与完成文本矛盾"))
                else:
                    votes.append(ChannelVote("ax", "silent", "控件树无相关线索"))
            else:
                votes.append(ChannelVote("ax", "silent", "无控件树后端"))
            votes.append(ChannelVote("frame", "silent",
                                     "帧哈希不承载文本语义，不参与文本判据投票"))

        elif c.kind == "ax_contains":
            votes.append(ChannelVote(
                "ax", "supports" if _has_value(ax, v) else
                ("contradicts" if ax else "silent"),
                "控件树命中 %r" % v if _has_value(ax, v) else
                ("控件树有内容但未命中" if ax else "无控件树后端")))
            if ocr:
                if _has_value(ocr, v):
                    votes.append(ChannelVote("ocr", "supports",
                                            "OCR 文本也出现 %r" % v))
                elif any(k in x for x in ocr
                         for k in ("处理中", "加载中", "请稍候", "失败", "错误")):
                    votes.append(ChannelVote("ocr", "contradicts",
                                             "OCR 仍显示进行中/失败，与目标态矛盾"))
                else:
                    votes.append(ChannelVote("ocr", "silent", "OCR 无相关线索"))
            else:
                votes.append(ChannelVote("ocr", "silent", "无 OCR 后端/无文本"))
            votes.append(ChannelVote("frame", "silent",
                                     "帧哈希不承载控件名语义，不参与投票"))

        elif c.kind == "ax_count_min":
            n = int(s.get("ax_count", 0) or 0)
            ok = n >= int(c.value)
            votes.append(ChannelVote("ax", "supports" if ok else "silent",
                                     "控件数 %d ≥ %s" % (n, c.value) if ok
                                     else "控件数 %d 未达 %s" % (n, c.value)))
            votes.append(ChannelVote("ocr", "supports" if ocr else "silent",
                                     "OCR 有内容，佐证界面可观测" if ocr
                                     else "无 OCR 后端"))
            votes.append(ChannelVote("frame", "supports" if frame else "silent",
                                     "有真实帧" if frame else "无真实帧"))

        elif c.kind == "command_executed":
            # 命令回执不是屏幕证据，三个通道都不投票；由账本独立判定
            votes = [ChannelVote(ch, "silent", "命令回执类不走屏幕融合")
                     for ch in CHANNELS]
        else:  # frame_changed
            votes.append(ChannelVote("frame", "supports" if frame else "silent",
                                     "有帧哈希" if frame else "无真实帧"))
            votes.append(ChannelVote("ax", "silent", "帧变化判据不读控件语义"))
            votes.append(ChannelVote("ocr", "silent", "帧变化判据不读文本语义"))
        return votes

    # ------------------------------------------------------------ 裁决
    def assess(self, c: Criterion, obs_or_summary: Any,
               *, min_corroboration: int | None = None) -> FusionVerdict:
        """对一条判据 + 一次观测做融合裁决。"""
        s = (dict(obs_or_summary) if isinstance(obs_or_summary, dict)
             else summarize(obs_or_summary))
        need = (self.min_corroboration if min_corroboration is None
                else max(1, int(min_corroboration)))
        votes = self._vote(c, s)
        assert all(v.decision in _DECISIONS for v in votes)
        sup = sum(1 for v in votes if v.decision == "supports")
        con = sum(1 for v in votes if v.decision == "contradicts")
        reasons = [v.reason for v in votes if v.decision != "silent"]
        if con:
            verdict = "conflict"
        elif sup >= need:
            verdict = "corroborated"
        elif sup == 0:
            verdict = "no_signal"
        elif c.kind in ("frame_changed", "ax_count_min") or (
                sup == 1 and votes and votes[0].channel == "frame"):
            verdict = "frame_only"
        else:
            verdict = "single_channel"
        allow = verdict == "corroborated"
        self.stats["assessments"] += 1
        self.stats[verdict] = self.stats.get(verdict, 0) + 1
        if not allow and verdict in ("conflict", "single_channel", "frame_only"):
            self.stats["blocks"] += 1
        return FusionVerdict(c.key or "%s:%s" % (c.kind, c.value), c.kind,
                             str(c.value), verdict, allow, sup, con, need,
                             tuple(votes), tuple(reasons))

    def assess_all(self, criteria: list[Criterion], obs_or_summary: Any,
                   *, min_corroboration: int | None = None
                   ) -> dict[str, FusionVerdict]:
        return {c.key: self.assess(c, obs_or_summary,
                                  min_corroboration=min_corroboration)
                for c in criteria}

    def report(self) -> dict[str, Any]:
        return {"name": self.name,
                "min_corroboration": self.min_corroboration,
                "stats": dict(self.stats),
                "channels": list(CHANNELS),
                "verdicts": list(_VERDICTS)}


def verdicts_digest(verdicts: dict[str, FusionVerdict]) -> str:
    """可放进证据链的稳定摘要（不含像素）。"""
    import hashlib
    raw = json.dumps({k: v.to_dict() for k, v in sorted(verdicts.items())},
                     ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]
