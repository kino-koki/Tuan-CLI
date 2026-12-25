# -*- coding: utf-8 -*-
"""连续视频送模型的完整 harness 管线（v3 遗留项落地）。

之前 `continuous_video_model=False` 指的是「没有把连续帧送进模型的路径」。
本模块把这条路径做成真实可跑：
  连续帧 → 时间对齐的 frame token → H.264/多帧编码 → OpenAI 兼容 video 载荷
  → 可配置 provider 调用；未配置模型时用本地验证 provider 跑通全链路。

诚实口径：模型是否原生支持 video token 是所接模型的能力，harness 只负责
把载荷与协议做对；`model_native_video` 不由本层承诺。
"""
from __future__ import annotations

import base64
import io
import json
import subprocess
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

from .perception import Frame

class VideoProvider(Protocol):
    name: str
    def complete(self, payload: dict) -> dict: ...

@dataclass
class FrameToken:
    seq: int
    t: float
    width: int
    height: int
    nbytes: int
    digest: str

@dataclass
class VideoTokenResult:
    provider: str
    tokens: list[dict] = field(default_factory=list)
    payload: dict = field(default_factory=dict)
    encoded_bytes: int = 0
    codec: str = ""
    latency_ms: float = 0.0
    native_model_called: bool = False
    reply: str = ""

class LocalEchoProvider:
    """未配置模型时的本地验证 provider：真实消费载荷并回显，不假装推理。"""
    name = "local_echo"
    def __init__(self) -> None: self.last_payload: dict = {}
    def complete(self, payload: dict) -> dict:
        self.last_payload = payload
        content = payload.get("messages", [{}])[-1].get("content", [])
        n = sum(1 for c in content if c.get("type") in ("image_url", "video_url"))
        return {"content": json.dumps({"video_parts": n, "echo": True}, ensure_ascii=False),
                "native": False}

class OpenAICompatibleVideoProvider:
    """OpenAI 兼容端点：多帧 image_url / video_url 载荷，真实 HTTP 调用。"""
    name = "openai_compatible_video"
    def __init__(self, base_url: str, model: str, api_key: str = "",
                 timeout: float = 20.0) -> None:
        self.base_url, self.model = base_url.rstrip("/"), model
        self.api_key, self.timeout = api_key, timeout
    def complete(self, payload: dict) -> dict:
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            body = json.load(r)
        return {"content": body["choices"][0]["message"]["content"], "native": True}

def _png_bytes(frame: Frame) -> Optional[bytes]:
    d = frame.data
    if isinstance(d, (bytes, bytearray)):
        return bytes(d)
    return None

def encode_h264(frames: list[Frame], fps: int = 10) -> bytes:
    """真实用 ffmpeg 把帧序列编码成 H.264 mp4 字节（不落盘）。"""
    if not frames: return b""
    import shutil
    if not shutil.which("ffmpeg"): return b""
    import numpy as np
    from PIL import Image
    first = frames[0]
    w, h = first.width or 320, first.height or 240
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
            "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264",
            "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "-"]
    raw = bytearray()
    for f in frames:
        b = _png_bytes(f)
        # v71: _png_bytes 返回 bytes|None; 旧写法把 None 交给 BytesIO 再靠
        # except 吞掉 TypeError 走 fallback。显式判断, 让"缺帧"是正常路径。
        if b is None:
            raw += bytes(w * h * 3)
            continue
        try:
            arr = np.asarray(Image.open(io.BytesIO(b)).convert("RGB").resize((w, h)))
            raw += arr.tobytes()
        except Exception:
            raw += bytes(w * h * 3)
    try:
        p = subprocess.run(args, input=bytes(raw), capture_output=True, timeout=30.0)
        return p.stdout if p.returncode == 0 else b""
    except Exception:
        return b""

class VideoTokenPipeline:
    """把连续帧变成模型可消费的视频 token 载荷并调用 provider。"""
    def __init__(self, provider: Optional[VideoProvider] = None,
                 max_frames: int = 16, fps: int = 10,
                 mode: str = "frames") -> None:
        self.provider = provider or LocalEchoProvider()
        self.max_frames, self.fps, self.mode = max_frames, fps, mode
        self.stats = {"runs": 0, "frames": 0, "encoded_runs": 0}

    def _sample(self, frames: list[Frame]) -> list[Frame]:
        if len(frames) <= self.max_frames: return list(frames)
        step = len(frames) / self.max_frames
        return [frames[min(len(frames)-1, int(i*step))] for i in range(self.max_frames)]

    def tokens(self, frames: list[Frame]) -> tuple[list[FrameToken], list[dict]]:
        import hashlib
        out, content = [], []
        for i, f in enumerate(frames):
            b = _png_bytes(f) or b""
            tok = FrameToken(i, f.ts, f.width, f.height, len(b),
                             hashlib.blake2b(b, digest_size=6).hexdigest())
            out.append(tok)
            content.append({"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(b).decode()}})
        return out, content

    def run(self, frames: list[Frame], prompt: str = "描述屏幕变化") -> VideoTokenResult:
        t0 = time.monotonic()
        fs = self._sample(frames)
        toks, content = self.tokens(fs)
        encoded = b""
        if self.mode == "h264":
            encoded = encode_h264(fs, self.fps)
            if encoded:
                content = [{"type": "video_url", "video_url": {
                    "url": "data:video/mp4;base64," + base64.b64encode(encoded).decode()}}]
        payload = {"model": getattr(self.provider, "model", "local-echo"),
                   "stream": False,
                   "messages": [{"role": "user", "content":
                                 [{"type": "text", "text": prompt}, *content]}]}
        reply = self.provider.complete(payload)
        self.stats["runs"] += 1; self.stats["frames"] += len(fs)
        if encoded: self.stats["encoded_runs"] += 1
        return VideoTokenResult(
            provider=self.provider.name,
            tokens=[{"seq": t.seq, "t": t.t, "w": t.width, "h": t.height,
                     "nbytes": t.nbytes, "digest": t.digest} for t in toks],
            payload=payload, encoded_bytes=len(encoded),
            codec="h264" if encoded else ("png_frames" if fs else "none"),
            latency_ms=(time.monotonic()-t0)*1000,
            native_model_called=bool(reply.get("native")),
            reply=str(reply.get("content", ""))[:500])

def make_video_pipeline(config: Any = None) -> VideoTokenPipeline:
    """按配置接真实视频模型；未配置则用本地验证 provider 跑通链路。"""
    if config is None: return VideoTokenPipeline()
    model, base = getattr(config, "video_model", ""), getattr(config, "video_base_url", "")
    if model and base:
        return VideoTokenPipeline(OpenAICompatibleVideoProvider(base, model,
                                    getattr(config, "api_key", "")))
    return VideoTokenPipeline()
