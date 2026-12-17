# -*- coding: utf-8 -*-
"""视觉必需任务的真实桥接：让 `vision_tool` 从审计标签变成送图链路。

v9 的运行时策略会为视觉必需任务给出 ``vision_tool`` 决策，v10 的主链接线
此前只发了一个审计事件——决策字符串变了，但没有任何图像/视频载荷被消费。
本层补上真实消费点：

  * 取当前观测与连续帧缓冲，优先走 ``VisionFallback`` 的结构化定位，
    失败才用已配置的视觉 backend 做单帧定位；
  * 有连续帧时跑 ``VideoTokenPipeline``，产生真实 token 载荷与 provider 回复；
  * 每次送图显式计入 ``RuntimeBudget``，统计 ``image_calls`` / ``video_runs``；
  * text_only 模式直接拒绝（双保险，不依赖上游判定正确）；
  * 产出 ``click`` 命令交给既有安全闸门，或明确 ``cannot_locate``。

本层不假装能提供模型内部激活或原生连续视频建模；只把 harness 持有的
载荷、协议与预算真实跑通并留证。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Optional

from . import diag
from .protocol import Command
from .perception import Observation

_COORD = re.compile(r'\{[^{}]*?"x"\s*:\s*(\d+)[^{}]*?"y"\s*:\s*(\d+)[^{}]*?\}', re.S)

def _in_bounds(cmd: Optional[Command], obs: Any = None) -> bool:
    """保守坐标校验：负坐标 / 明显超出观测尺寸一律拒绝，不盲点。"""
    if cmd is None or cmd.name != "click": return True
    x, y = cmd.args.get("x"), cmd.args.get("y")
    try: x, y = int(x), int(y)
    except (TypeError, ValueError): return False
    if x < 0 or y < 0: return False
    w = int(getattr(getattr(obs, "frame", None), "width", 0) or 0)
    h = int(getattr(getattr(obs, "frame", None), "height", 0) or 0)
    # 无尺寸信息时只做保守上限，避免 999999 这类明显无效坐标
    if w and h: return x <= w and y <= h
    return x <= 16384 and y <= 16384

@dataclass
class VisionTaskResult:
    ok: bool = False
    command: Optional[Command] = None
    reason: str = ""
    image_calls: int = 0
    video_runs: int = 0
    video_tokens: int = 0
    native_model_called: bool = False
    backend: str = ""
    latency_ms: float = 0.0
    payload_bytes: int = 0

    def to_dict(self) -> dict:
        return {"ok": self.ok, "command": self.command.to_line() if self.command else None,
                "reason": self.reason, "image_calls": self.image_calls,
                "video_runs": self.video_runs, "video_tokens": self.video_tokens,
                "native_model_called": self.native_model_called,
                "backend": self.backend, "latency_ms": round(self.latency_ms, 2),
                "payload_bytes": self.payload_bytes}

class VisionTaskBridge:
    """在 vision 模式下把视觉必需任务真实接到看屏链路。"""
    name = "vision_task_bridge"

    def __init__(self, agent: Any, runtime: Any = None, policy: Any = None) -> None:
        self.agent = agent
        self.runtime = runtime or getattr(agent, "runtime", None)
        self.policy = policy
        self.stats = {"tasks": 0, "located": 0, "cannot_locate": 0,
                      "out_of_bounds": 0,
                      "image_calls": 0, "video_runs": 0, "video_tokens": 0,
                      "rejected_text_only": 0, "native_calls": 0}
        self.history: list[dict] = []

    def _mode(self) -> str:
        h = getattr(self.agent, "hybrid", None)
        return getattr(h, "mode", "text_only")

    def _frames(self) -> list:
        rt = self.runtime
        ring = getattr(rt, "ring", None)
        if ring is not None and len(getattr(ring, "buf", [])):
            return [rf.frame for rf in list(ring.buf)[-8:]]
        p = getattr(rt, "perception", None)
        return list(p.fresh_frames(8)) if p is not None else []

    def _observe(self, text: str):
        rt = self.runtime
        return rt.observe(force=True, reason="vision_task") if rt is not None else None

    def execute(self, text: str) -> VisionTaskResult:
        t0 = time.monotonic()
        r = VisionTaskResult()
        self.stats["tasks"] += 1
        if self._mode() != "vision":
            self.stats["rejected_text_only"] += 1
            r.reason = "text_only_mode_no_image_to_model"
            return self._finish(r, t0, text)
        rt = self.runtime
        if rt is None:
            r.reason = "no_runtime"
            return self._finish(r, t0, text)
        obs = self._observe(text)
        fs = self._frames()
        # 观测本身没采到像素帧时，用连续帧缓冲里的真实帧补齐，
        # 否则 VisionFallback 会因 obs.frame=None 跳过 VLM 定位。
        if obs is not None and getattr(obs, "frame", None) is None and fs:
            obs = Observation(fs[-1], ax_tree=list(obs.ax_tree or []),
                              ocr=list(obs.ocr or []), app=obs.app,
                              reason="vision_task_buffer_frame")
        # ① 结构化优先 / 已配置视觉 backend 单帧定位
        cmd = None
        before_calls = int(getattr(getattr(rt, "vision", None), "calls", 0))
        try:
            cmd = rt.vision.click_command(obs, text) if obs is not None else None
            after_calls = int(getattr(getattr(rt, "vision", None), "calls", 0))
            # 只有真正调用了视觉 backend（而非结构化命中）才算送图
            r.image_calls = max(0, after_calls - before_calls)
            if cmd is not None:
                r.backend = "vision_backend" if r.image_calls else "structured"
        except Exception as ex:
            diag.record("vision_task_bridge.locate", ex)
        # ② 连续帧 → 视频 token 载荷 → provider（真实送图，显式记账）
        vp = getattr(self.agent, "video_pipeline", None)
        if fs and vp is not None and not vp.__class__.__name__ == "TextOnlyVideoGuard":
            try:
                vr = vp.run(fs, prompt=text or "描述屏幕变化")
                r.video_runs = 1
                r.video_tokens = len(vr.tokens)
                r.native_model_called = bool(vr.native_model_called)
                r.payload_bytes = int(vr.encoded_bytes) + len(str(vr.payload)) // 4
                self.stats["video_runs"] += 1
                self.stats["video_tokens"] += r.video_tokens
                if r.native_model_called: self.stats["native_calls"] += 1
                r.image_calls += 1
                # 视频 provider 回复里若带坐标，可作为兜底定位
                if cmd is None and vr.reply:
                    m = _COORD.search(vr.reply)
                    if m:
                        cand = Command("click", {"x": int(m.group(1)),
                                                 "y": int(m.group(2))})
                        if _in_bounds(cand, obs):
                            cmd = cand
                            r.backend = "video_provider_coordinate"
                        else:
                            self.stats["out_of_bounds"] += 1
                            diag.record("vision_task_bridge.out_of_bounds",
                                        ValueError(str(cand.args)))
            except Exception as ex:
                diag.record("vision_task_bridge.video", ex)
        # ③ 预算真实记账（不只返回字符串）
        if self.policy is not None and r.image_calls:
            self.policy.budget.spend(image_calls=r.image_calls,
                                     ms=(time.monotonic() - t0) * 1000)
            self.policy.stats["image_calls"] = self.policy.stats.get("image_calls", 0) + r.image_calls
        self.stats["image_calls"] += r.image_calls
        if cmd is not None and not _in_bounds(cmd, obs):
            self.stats["out_of_bounds"] += 1
            diag.record("vision_task_bridge.out_of_bounds", ValueError(str(cmd.args)))
            cmd = None
        if cmd is not None:
            r.ok = True; r.command = cmd; r.reason = "located"
            self.stats["located"] += 1
        else:
            r.reason = "cannot_locate_conservative_block"
            self.stats["cannot_locate"] += 1
        return self._finish(r, t0, text)

    def _finish(self, r: VisionTaskResult, t0: float, text: str) -> VisionTaskResult:
        r.latency_ms = (time.monotonic() - t0) * 1000
        self.history.append({"text": text[:100], **r.to_dict()})
        self.history = self.history[-64:]
        return r

    def report(self) -> dict:
        return {"name": self.name, "mode": self._mode(),
                "stats": dict(self.stats), "recent": self.history[-8:]}
