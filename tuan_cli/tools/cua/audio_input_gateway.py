# -*- coding: utf-8 -*-
"""音频输入网关：把 audio token 流真正接进 agent 主链路。

此前 `EnergyVAD`、`AudioTokenStream`、`AudioVideoAligner`、`InputHooks`
四个模块都只被 backends 挂成对象或被 `__init__` 导出，**从未消费**——
与之前修掉的 `vision_tool` 假接线同类。本层补最后一处：

  PCM16 字节 → 20ms audio token（真实时间轴） + 能量 VAD 端点
  → 与连续帧 token 合并为统一序列（跨模态对齐对可验证）
  → unified_payload（结构化时间轴文本，**不含像素**）
  → partial 增量意图：命中固定命令立即短路执行（话没说完就动手）；
    生成流未结束时经 runtime.override 注入，用户输入优先于智能体输入
  → final 意图：走 agent.handle 正式链路
  → 原生输入钩子（6px / 双击 Esc / 键盘接管）显式挂到同一控制器

诚实口径：这是 harness 侧的结构化视听统一 token 表征，text_only 模式
同样可用、零图像出口；它不声称等价于模型原生 audio token 表征，也不
提供连续视频的跨帧语义建模。载荷只含 token 元数据与文本，不送像素。
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any

from . import diag
from . import audio_token as at
from . import vad as vd
from .input_hooks import InputHooks
from .router import route
from .perception import Frame

@dataclass
class GatewayResult:
    ok: bool = False
    kind: str = ""
    text: str = ""
    audio_tokens: int = 0
    video_tokens: int = 0
    aligned_pairs: int = 0
    unified_tokens: int = 0
    shortcut: bool = False
    override_queued: bool = False
    handle_path: str = ""
    latency_ms: float = 0.0
    events: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"ok": self.ok, "kind": self.kind, "text": self.text,
                "audio_tokens": self.audio_tokens, "video_tokens": self.video_tokens,
                "aligned_pairs": self.aligned_pairs,
                "unified_tokens": self.unified_tokens,
                "shortcut": self.shortcut,
                "override_queued": self.override_queued,
                "handle_path": self.handle_path,
                "latency_ms": round(self.latency_ms, 2),
                "events": self.events}

def _video_token_meta(frames: list[Frame]) -> list[dict]:
    """与 FrameToken 同形状的元数据（只含摘要，不含像素）。"""
    out = []
    for i, f in enumerate(frames):
        b = bytes(f.data or b"")
        out.append({"seq": i, "t": float(getattr(f, "ts", 0.0) or i * 0.1),
                    "w": f.width, "h": f.height, "nbytes": len(b),
                    "digest": hashlib.blake2b(b, digest_size=6).hexdigest()})
    return out

class AudioInputGateway:
    """音频与原生输入钩子的统一入口。"""
    name = "audio_input_gateway"

    def __init__(self, agent: Any, *, transcriber: Any = None,
                 hooks: Any = None) -> None:
        self.agent = agent
        self.runtime = getattr(agent, "runtime", None)
        self.bus = getattr(agent, "bus", None)
        self.controller = getattr(agent, "controller", None)
        self.vad = vd.EnergyVAD(transcriber=transcriber)
        self.tokens = getattr(agent, "audio_stream", None) or at.AudioTokenStream()
        self.aligner = getattr(agent, "aligner", None) or at.AudioVideoAligner()
        self.hooks = hooks or (InputHooks(self.controller, self.bus)
                               if self.controller is not None else None)
        self.stats = {"feeds": 0, "audio_tokens": 0, "video_tokens": 0,
                      "unified_tokens": 0, "aligned_pairs": 0,
                      "speech_start": 0, "partials": 0, "shortcuts": 0,
                      "overrides": 0, "finals": 0, "handles": 0,
                      "hook_events": 0, "hook_active": False}
        self.history: list[dict] = []
        self.last_payload: dict = {}
        self.last_sequence: list = []

    # ---------- 钩子 ----------
    def start_hooks(self) -> dict:
        if self.hooks is None:
            return {"backend": "none", "active": False, "reason": "no_controller"}
        st = self.hooks.start()
        self.stats["hook_active"] = bool(st.active)
        self._emit("input", "hooks_started", {"backend": st.backend,
                                              "active": st.active,
                                              "reason": st.reason})
        return {"backend": st.backend, "active": st.active, "reason": st.reason}

    def stop_hooks(self) -> None:
        if self.hooks is not None:
            self.hooks.stop()
            self.stats["hook_active"] = False
            self.stats["hook_events"] = self.hooks.status.events

    # ---------- 感知 ----------
    def _frames(self, limit: int = 8) -> list[Frame]:
        ring = getattr(self.runtime, "ring", None)
        if ring is not None and len(getattr(ring, "buf", [])):
            return [rf.frame for rf in list(ring.buf)[-limit:]]
        return []

    def feed_pcm(self, raw: bytes, t0: float = 0.0) -> GatewayResult:
        """真实 PCM16 → audio token + VAD 端点 + 跨模态对齐 + 载荷。"""
        t_start = time.monotonic()
        r = GatewayResult(kind="pcm")
        self.stats["feeds"] += 1
        try:
            toks = self.tokens.feed(raw, t0=t0)
            r.audio_tokens = len(toks)
            self.stats["audio_tokens"] += len(toks)
            vids = _video_token_meta(self._frames())
            r.video_tokens = len(vids)
            self.stats["video_tokens"] += len(vids)
            seq = self.aligner.merge(toks, vids)
            pairs = self.aligner.aligned_pairs(seq)
            r.unified_tokens = len(seq)
            r.aligned_pairs = len(pairs)
            self.stats["unified_tokens"] += len(seq)
            self.stats["aligned_pairs"] += len(pairs)
            self.last_sequence = [u.__dict__ for u in seq]
            # 结构化时间轴载荷：只含 token 元数据，不送任何像素
            self.last_payload = at.unified_payload(seq, frames_b64=None,
                                                   prompt="理解这段屏幕与语音")
            self._emit("input", "audio_token_batch",
                       {"audio": len(toks), "video": len(vids),
                        "unified": len(seq), "aligned_pairs": len(pairs),
                        "image_parts": 0})
            for ev in self.vad.feed(raw):
                r.events.append({"kind": ev.kind, "t": ev.t, "text": ev.text})
                if ev.kind == "speech_start":
                    self.stats["speech_start"] += 1
                    self._emit("input", "speech_start", {"t": ev.t})
                elif ev.kind == "final" and ev.text:
                    self.stats["finals"] += 1
                    fr = self.feed_final(ev.text)
                    r.events[-1]["handle"] = fr.to_dict()
                    r.handle_path = r.handle_path or fr.handle_path
            r.ok = True
        except Exception as ex:
            diag.record("audio_input_gateway.feed_pcm", ex)
            r.events.append({"kind": "error", "type": type(ex).__name__})
        r.latency_ms = (time.monotonic() - t_start) * 1000
        return self._finish(r)

    # ---------- 意图 ----------
    def feed_partial(self, text: str) -> GatewayResult:
        """增量 ASR 意图：话没说完也可动手，且优先于智能体输入。"""
        t_start = time.monotonic()
        r = GatewayResult(kind="partial", text=text)
        self.stats["partials"] += 1
        ev = self.vad.partial(text)
        r.events.append({"kind": "partial", "t": ev.t, "text": text})
        self._emit("input", "partial_intent", {"text": text})
        rt = self.runtime
        active = rt is not None and getattr(rt, "_active_gen", None) is not None
        short = route(text)
        if short is not None and not active:
            # 真实短路执行：固定命令不需要等 final、不需要模型
            self.stats["shortcuts"] += 1
            r.shortcut = True
            try:
                out = self.agent.handle(text)
                r.handle_path = out.path
                self.stats["handles"] += 1
            except Exception as ex:
                diag.record("audio_input_gateway.partial_shortcut", ex)
                r.events.append({"kind": "error", "type": type(ex).__name__})
        elif short is not None and active:
            # 生成流未结束时不重入 handle：否则内层 _run_stream 会覆盖
            # 外层 _active_gen，旧计划彻底丢失。用户输入优先由 override 承担。
            r.events.append({"kind": "shortcut_deferred_to_override",
                             "reason": "active_generation_stream"})
            self.stats["shortcut_deferred"] = self.stats.get("shortcut_deferred", 0) + 1
        if active:
            try:
                d = rt.override(text)
                r.override_queued = bool(d.get("queued"))
                if r.override_queued: self.stats["overrides"] += 1
                self._emit("input", "voice_override_queued", d)
            except Exception as ex:
                diag.record("audio_input_gateway.override", ex)
        r.ok = True
        r.latency_ms = (time.monotonic() - t_start) * 1000
        return self._finish(r)

    def feed_final(self, text: str) -> GatewayResult:
        """端点判定后的完整意图：走正式 handle 链路。"""
        t_start = time.monotonic()
        r = GatewayResult(kind="final", text=text)
        self.stats["finals"] += 1
        self._emit("input", "final_intent", {"text": text})
        try:
            out = self.agent.handle(text)
            r.handle_path = out.path
            self.stats["handles"] += 1
            r.ok = True
        except Exception as ex:
            diag.record("audio_input_gateway.final", ex)
        r.latency_ms = (time.monotonic() - t_start) * 1000
        return self._finish(r)

    # ---------- 输出 ----------
    def _emit(self, topic: str, kind: str, payload: dict) -> None:
        if self.bus is None: return
        try: self.bus.emit(topic, kind, payload)
        except Exception as ex: diag.record("audio_input_gateway.emit", ex)
        if topic == "audit": return
        # 关键节点并入既有审计总线
        try: self.bus.emit("audit", "audio_gateway_" + kind, payload)
        except Exception as ex: diag.record("audio_input_gateway.audit_emit", ex)

    def _finish(self, r: GatewayResult) -> GatewayResult:
        self.history.append(r.to_dict())
        self.history = self.history[-64:]
        return r

    def report(self) -> dict:
        return {"name": self.name, "stats": dict(self.stats),
                "hook_status": ({"backend": self.hooks.status.backend,
                                 "active": self.hooks.status.active,
                                 "events": self.hooks.status.events,
                                 "reason": self.hooks.status.reason}
                                if self.hooks is not None else None),
                "payload_has_image_parts": any(
                    "image_url" in str(c.get("type", ""))
                    for c in self.last_payload.get("messages", [{}])[0].get("content", [])),
                "vad_events": len(self.vad.events),
                "recent": self.history[-8:]}

def attach(agent: Any, **kw) -> AudioInputGateway:
    """把网关挂到 agent 上；重复调用复用同一实例。"""
    g = getattr(agent, "audio_gateway", None)
    if g is None:
        g = AudioInputGateway(agent, **kw)
        agent.audio_gateway = g
    return g
