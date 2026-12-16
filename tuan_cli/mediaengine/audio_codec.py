"""自研 PCM/WAV 编解码 (纯 stdlib, 真实字节, 不冒充神经音频生成)。

对标 ComfyUI 音频节点族里的**文件与音轨层**: 48k/16-bit PCM、正弦/和声/包络
合成、拼接/裁剪/音量/淡入淡出、WAV 头解析与往返。不生成语音或音乐模型内容。

``encode_wav`` 写出的文件可被任何播放器/``wave`` 模块读取; ``decode_wav``
做真实头校验并还原采样点, 因此 load_audio / save_audio 不再是 fail-closed 接入位。
"""
from __future__ import annotations

import hashlib
import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import List


@dataclass
class PCMAudio:
    """16-bit 单声道 PCM 采样 (真实整数序列)。"""
    samples: List[int]
    sample_rate: int = 48000

    @property
    def duration(self) -> float:
        return len(self.samples) / max(1, self.sample_rate)

    def sha256(self) -> str:
        return hashlib.sha256(struct.pack("<%dh" % len(self.samples),
                                         *self.samples)).hexdigest()

    def to_wav_bytes(self) -> bytes:
        import io
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sample_rate)
            w.writeframes(struct.pack("<%dh" % len(self.samples), *self.samples))
        return buf.getvalue()


def synth_pcm(*, duration: float = 1.0, sample_rate: int = 48000,
              seed: int = 0, text: str = "", mood: str = "tone") -> PCMAudio:
    """确定性音轨合成 (和声 + ADSR 包络), 由 text/seed 驱动。"""
    n = max(1, min(sample_rate * 30, int(duration * sample_rate)))
    h = hashlib.sha256(("%d|%s|%s" % (seed, text, mood)).encode()).digest()
    base = 110.0 + (h[0] / 255.0) * 330.0
    ratios = (1.0, 1.5 + h[1] / 255.0, 2.0 + h[2] / 255.0)
    amps = (0.55, 0.25, 0.12)
    out: List[int] = []
    for i in range(n):
        t = i / sample_rate
        env = min(1.0, t / 0.02) * min(1.0, (n - i) / max(1, sample_rate * 0.05))
        v = sum(a * math.sin(2 * math.pi * base * r * t + k)
                for k, (r, a) in enumerate(zip(ratios, amps)))
        out.append(max(-32768, min(32767, int(v * env * 22000))))
    return PCMAudio(out, sample_rate)


def concat_pcm(a: PCMAudio, b: PCMAudio) -> PCMAudio:
    if a.sample_rate != b.sample_rate:
        raise ValueError("拼接要求同采样率")
    return PCMAudio(list(a.samples) + list(b.samples), a.sample_rate)


def trim_pcm(a: PCMAudio, start: float, end: float) -> PCMAudio:
    s = max(0, int(start * a.sample_rate))
    e = min(len(a.samples), int(end * a.sample_rate))
    return PCMAudio(list(a.samples[s:e]), a.sample_rate)


def gain_pcm(a: PCMAudio, volume: float) -> PCMAudio:
    g = max(0.0, min(8.0, float(volume)))
    return PCMAudio([max(-32768, min(32767, int(x * g))) for x in a.samples],
                    a.sample_rate)


def fade_pcm(a: PCMAudio, fade: float = 0.05) -> PCMAudio:
    n = len(a.samples)
    k = max(1, int(min(n, fade * a.sample_rate)))
    out = list(a.samples)
    for i in range(k):
        out[i] = int(out[i] * i / k)
        out[n - 1 - i] = int(out[n - 1 - i] * i / k)
    return PCMAudio(out, a.sample_rate)


def write_wav(path: str | Path, a: PCMAudio) -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(a.to_wav_bytes())
    return str(p)


def decode_wav(path: str | Path) -> PCMAudio:
    """真实读取 WAV 头与 PCM 采样; 非 PCM16 单声道抛错 (fail-closed)。"""
    p = Path(path)
    if not p.is_file():
        raise ValueError("音频文件不存在: " + str(p))
    with wave.open(str(p), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("仅支持 16-bit 单声道 PCM WAV")
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    if len(raw) % 2:
        raise ValueError("WAV 数据长度非法")
    samples = list(struct.unpack("<%dh" % (len(raw) // 2), raw))
    return PCMAudio(samples, rate)


def write_wav_asset(path: str | Path, a: PCMAudio) -> tuple[str, str]:
    p = write_wav(path, a)
    return p, hashlib.sha256(Path(p).read_bytes()).hexdigest()
