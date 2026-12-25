# -*- coding: utf-8 -*-
"""音频 token 与视频帧在同一时间轴的统一表征入口（v3 遗留项落地）。

之前 `native_audio_token=False` 说的是「harness 没有把音频变成与视频对齐的
token 流」。本模块把这条管线做成真实可跑：
  PCM16 / 采集成字节 → 20ms 分帧 → 能量 VAD → audio token（t, energy, conf）
  → AudioVideoAligner 与 frame token 合并成一条统一 token 序列（同 Timeline 口径）

诚实口径：模型是否在同一表征空间理解 audio+video 取决于所接模型；
harness 侧提供的是对齐后的 token 流与 provider 载荷，不承诺模型内部机制。
"""
from __future__ import annotations

from typing import Any

import base64
import json
import math
import struct
import subprocess
from dataclasses import dataclass, field
from . import diag

@dataclass
class AudioToken:
    seq: int
    t: float
    energy: float
    conf: float
    voiced: bool

@dataclass
class UnifiedToken:
    seq: int
    t: float
    modality: str          # audio | video
    digest: str
    payload: dict = field(default_factory=dict)

def pcm_from_bytes(raw: bytes, sample_rate: int = 16000,
                   frame_ms: int = 20) -> list[AudioToken]:
    """PCM16 单声道字节 → 20ms 帧 → 能量 VAD token（真实数值计算）。"""
    n = len(raw) // 2
    samples = struct.unpack(f"<{n}h", raw[:n*2]) if n else ()
    hop = max(1, int(sample_rate * frame_ms / 1000))
    out: list[AudioToken] = []
    for i, off in enumerate(range(0, len(samples), hop)):
        seg = samples[off:off+hop]
        if not seg: break
        e = math.sqrt(sum(float(s)*float(s) for s in seg) / len(seg)) / 32768.0
        voiced = e > 0.012
        out.append(AudioToken(i, i*frame_ms/1000.0, e,
                              min(1.0, e*22.0), voiced))
    return out

def synth_pcm(duration_s: float = 0.6, sample_rate: int = 16000,
              freq: float = 440.0) -> bytes:
    """无真实采集设备时，用 ffmpeg lavfi 生成真 PCM 作为可跑输入。"""
    import shutil
    if shutil.which("ffmpeg"):
        try:
            p = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                 "-i", f"sine=frequency={freq}:duration={duration_s}:sample_rate={sample_rate}",
                 "-f", "s16le", "-ac", "1", "-"],
                capture_output=True, timeout=10.0)
            if p.returncode == 0 and p.stdout: return p.stdout
        except Exception as ex:
            diag.record("audio_token.ffmpeg_synth", ex)
    # 纯 Python 合成兜底（仍是真实 PCM16 字节）
    n = int(duration_s * sample_rate)
    vals = [int(12000*math.sin(2*math.pi*freq*i/sample_rate)) for i in range(n)]
    return struct.pack(f"<{n}h", *vals)

class AudioTokenStream:
    """把音频字节流切成连续 token，并维护时间轴。"""
    def __init__(self, sample_rate: int = 16000, frame_ms: int = 20) -> None:
        self.sample_rate, self.frame_ms = sample_rate, frame_ms
        self.tokens: list[AudioToken] = []
    def feed(self, raw: bytes, t0: float = 0.0) -> list[AudioToken]:
        ts = pcm_from_bytes(raw, self.sample_rate, self.frame_ms)
        offset = len(self.tokens)
        for k, t in enumerate(ts):
            self.tokens.append(AudioToken(offset+k, t0+t.t, t.energy, t.conf, t.voiced))
        return self.tokens[offset:]
    def voiced(self) -> list[AudioToken]:
        return [t for t in self.tokens if t.voiced]

class AudioVideoAligner:
    """按时间戳把 audio token 与 video frame token 合并为统一序列。"""
    def __init__(self, tolerance_ms: float = 25.0) -> None:
        self.tolerance = tolerance_ms / 1000.0
    def merge(self, audio: list[AudioToken], video: list[dict],
              text: str = "") -> list[UnifiedToken]:
        seq: list[UnifiedToken] = []
        for a in audio:
            seq.append(UnifiedToken(0, a.t, "audio", f"a{a.seq}",
                                    {"energy": round(a.energy, 6),
                                     "conf": round(a.conf, 3), "voiced": a.voiced}))
        for v in video:
            seq.append(UnifiedToken(0, float(v.get("t", 0.0)), "video",
                                    str(v.get("digest", "")),
                                    {"w": v.get("w"), "h": v.get("h"),
                                     "nbytes": v.get("nbytes")}))
        seq.sort(key=lambda x: x.t)
        for i, u in enumerate(seq): u.seq = i
        return seq
    def aligned_pairs(self, seq: list[UnifiedToken]) -> list[dict]:
        """时间容差内的跨模态对齐对，用于验证「同一时间轴」确实成立。"""
        au = [u for u in seq if u.modality == "audio"]
        vi = [u for u in seq if u.modality == "video"]
        pairs = []
        for v in vi:
            best, bd = None, self.tolerance
            for a in au:
                d = abs(a.t - v.t)
                if d < bd: best, bd = a, d
            if best: pairs.append({"video_t": v.t, "audio_t": best.t,
                                   "delta_ms": round(bd*1000, 2)})
        return pairs

def unified_payload(seq: list[UnifiedToken], frames_b64: list[str] | None = None,
                    prompt: str = "") -> dict:
    """统一表征 → 模型可消费载荷（audio 摘要 + video parts + 文本）。"""
    # v74: content 的项值混合 str / dict, 旧推断 dict[str,str] 让第二个
    # append (image_url 嵌套 dict) 报 dict-item; 写真实形状, 不改内容。
    content: list[dict[str, Any]] = [
        {"type": "text", "text": prompt or "理解这段屏幕与语音"}]
    n_a = sum(1 for u in seq if u.modality == "audio")
    n_v = sum(1 for u in seq if u.modality == "video")
    content.append({"type": "text", "text": json.dumps(
        {"audio_tokens": n_a, "video_tokens": n_v,
         "timeline": [{"seq": u.seq, "t": u.t, "modality": u.modality}
                      for u in seq[:64]]}, ensure_ascii=False)})
    for b in (frames_b64 or [])[:16]:
        content.append({"type": "image_url", "image_url": {
            "url": "data:image/png;base64," + b}})
    return {"stream": False, "messages": [{"role": "user", "content": content}]}

def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()
