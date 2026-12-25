# -*- coding: utf-8 -*-
"""界面/目标漂移守卫：切错窗口后不许把别处文字当成目标达成证据。

CUA 最常见也最难自证的失败：中途切到别的应用或弹出了全新界面，
Agent 还在按老计划继续点，甚至把**新界面上的文字**误当成"任务完成"
的屏幕证据。已有 ``ProgressLedger`` 只管"条件有没有被观测证实"，
不管"这次观测到底来自哪个界面" —— 这正是空着的一层。

本模块做三件事，全部只观测/判定/建议，不改命令轨迹与闸门：

1. 首次观测建立**目标界面基线**（ax 签名 / ocr 签名 / 帧哈希 / app）。
2. 每次观测判 ``established / stable / unknown / context_switch``：
   只有"结构化整体替换 + 帧变化"或 app 变化才判切换；仅帧动但控件
   文本稳定属正常刷新，无线索时如实 unknown，不猜。
3. 判切换时标 ``suspect=True``，交给 ``ProgressLedger.note`` 让
   **屏幕类判据在 suspect 期间不得 confirmed**（命令回执类不受影响），
   证据链上如实留痕；基线**绝不自动更新**，防止"漂移洗白"。

用法::

    g = DriftGuard()
    v = g.assess(observation)
    if v.suspect: ...  # 契约条件此轮不推进
    g.reset_baseline(observation)   # 显式确认已回到目标界面
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any

from . import diag
from .task_contract import summarize

#: 屏幕类判据单一真源在 task_contract.SCREEN_KINDS；本模块不重复定义，
#: 也不反向导入（避免循环），只在 verdict 里给出 suspect 供账本判定。


def _sig(items: list[str]) -> str:
    return hashlib.blake2b("|".join(items).encode("utf-8", "replace"),
                           digest_size=8).hexdigest()


@dataclass(frozen=True)
class DriftVerdict:
    status: str = "unknown"   # established | stable | unknown | context_switch
    reason: str = ""
    suspect: bool = False
    baseline: dict[str, Any] = field(default_factory=dict)
    current: dict[str, Any] = field(default_factory=dict)
    t: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "reason": self.reason,
                "suspect": self.suspect, "baseline": dict(self.baseline),
                "current": dict(self.current), "t": round(self.t, 6)}


class DriftGuard:
    """目标界面一致性守卫；不参与执行裁决，不自动重放任何动作。"""
    name = "viewport_drift"

    def __init__(self, bus: Any = None) -> None:
        self.bus = bus
        self.baseline: dict[str, Any] | None = None
        self.verdicts: list[DriftVerdict] = []
        self.stats = {"assessments": 0, "established": 0, "stable": 0,
                      "unknown": 0, "context_switch": 0,
                      "suspect_blocks": 0, "resets": 0}

    @staticmethod
    def _digest(obs: Any, summary: dict[str, Any] | None) -> dict[str, Any]:
        s = summary if summary is not None else summarize(obs)
        ax = [str(x) for x in (s.get("ax_names") or [])]
        ocr = [str(x) for x in (s.get("ocr_texts") or [])]
        return {"ax_sig": _sig(ax), "ocr_sig": _sig(ocr),
                "frame_hash": str(s.get("frame_hash") or ""),
                "app": str(getattr(obs, "app", "") or ""),
                "ax_count": len(ax), "ocr_count": len(ocr)}

    def assess(self, obs: Any, *,
               summary: dict[str, Any] | None = None) -> DriftVerdict:
        """对一次真实观测判定界面漂移；首次调用建立基线。"""
        cur = self._digest(obs, summary)
        self.stats["assessments"] += 1
        if self.baseline is None:
            self.baseline = dict(cur)
            v = DriftVerdict("established", "首次观测建立目标界面基线",
                             False, dict(self.baseline), cur, time.monotonic())
            self.stats["established"] += 1
        else:
            b = self.baseline
            app_change = bool(b.get("app")) and bool(cur["app"]) \
                and b.get("app") != cur["app"]
            # 结构化整体替换: **两个独立信号同时**整体换掉且帧也变。
            # 只用 count 判"有没有结构化内容" —— 空列表的 _sig 也是非空
            # 哈希, 直接 bool(sig) 会把无控件树误当成有信号。
            # 单信号变化 (例如任务完成时 OCR 从"就绪"变"导出成功")
            # 一律不判漂移, 否则每次成功都会被误伤; 纯 OCR / 纯 ax
            # 场景无法可靠区分"界面内更新"与"切到别处", 如实 stable/unknown。
            ax_avail = (int(b.get("ax_count", 0) or 0) > 0
                        and int(cur["ax_count"]) > 0)
            ocr_avail = (int(b.get("ocr_count", 0) or 0) > 0
                         and int(cur["ocr_count"]) > 0)
            ax_swap = ax_avail and b.get("ax_sig") != cur["ax_sig"]
            ocr_swap = ocr_avail and b.get("ocr_sig") != cur["ocr_sig"]
            frame_diff = (bool(b.get("frame_hash")) and bool(cur["frame_hash"])
                          and b.get("frame_hash") != cur["frame_hash"])
            structured_swap = ax_swap and ocr_swap and frame_diff
            no_signal = (not int(cur["ax_count"]) and not int(cur["ocr_count"])
                         and not cur["frame_hash"])
            if app_change or structured_swap:
                reason = ("应用/窗口已切换 (app 变化)" if app_change
                          else "控件树与文本整体替换且帧变化, 疑似切到别处")
                v = DriftVerdict("context_switch", reason, True,
                                 dict(b), cur, time.monotonic())
                self.stats["context_switch"] += 1
                self.stats["suspect_blocks"] += 1
            elif no_signal:
                v = DriftVerdict("unknown", "无可比对的结构化/帧信号, 不猜测",
                                 False, dict(b), cur, time.monotonic())
                self.stats["unknown"] += 1
            else:
                v = DriftVerdict("stable", "界面签名一致或仅帧内容正常刷新",
                                 False, dict(b), cur, time.monotonic())
                self.stats["stable"] += 1
        self.verdicts.append(v)
        self.verdicts = self.verdicts[-128:]
        self._emit("audit", "cua_viewport_drift", v.to_dict())
        return v

    def reset_baseline(self, obs: Any, *,
                       summary: dict[str, Any] | None = None) -> dict[str, Any]:
        """显式确认已回到目标界面；只有人/上层明确调用才可重置。"""
        self.baseline = self._digest(obs, summary)
        self.stats["resets"] += 1
        self._emit("audit", "cua_drift_baseline_reset",
                   {"baseline": dict(self.baseline), "resets": self.stats["resets"]})
        return dict(self.baseline)

    def _emit(self, topic: str, kind: str, payload: dict[str, Any]) -> None:
        if self.bus is None:
            return
        try:
            self.bus.emit(topic, kind, payload)
        except Exception as ex:  # noqa: BLE001 - 诊断层不得影响主链路
            diag.record("viewport_drift.emit", ex)

    @property
    def status(self) -> str:
        return self.verdicts[-1].status if self.verdicts else "unknown"

    @property
    def suspect(self) -> bool:
        return bool(self.verdicts and self.verdicts[-1].suspect)

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status,
                "suspect": self.suspect,
                "baseline": dict(self.baseline or {}),
                "stats": dict(self.stats),
                "last": self.verdicts[-1].to_dict() if self.verdicts else None}
