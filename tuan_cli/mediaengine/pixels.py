"""纯 stdlib 像素缓冲与无损产物编码 (PNG / APNG / 帧目录)。

自研参考后端需要**真实落盘、可复现**的产物, 不依赖 Pillow / torch / ffmpeg。
所有字节都由本模块计算, sha256 可校验, 因此「有没有真的生成」是可验证的。
"""
from __future__ import annotations

import hashlib
import math
import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence, Tuple


@dataclass
class Frame:
    """RGB8 帧缓冲。"""
    width: int
    height: int
    data: bytes

    def __post_init__(self) -> None:
        need = self.width * self.height * 3
        if len(self.data) != need:
            raise ValueError("帧字节数不符: %d != %d" % (len(self.data), need))

    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


def _clamp(v: float) -> int:
    return 0 if v < 0 else (255 if v > 255 else int(v))


def synth_frame(width: int, height: int, *, seed: int = 0, phase: float = 0.0,
                prompt: str = "", style: str = "field") -> Frame:
    """确定性合成一帧 (参考后端, 不是扩散推理)。

    由 seed + prompt 哈希驱动的低频场 + 移动条纹 + 径向光晕, 保证:
      同参数 -> 逐字节相同; 不同 phase -> 平滑连续变化 (可做时序一致性测试)。
    """
    h = hashlib.sha256(("%d|%s|%s" % (seed, prompt, style)).encode()).digest()
    base = [h[i] for i in range(6)]
    freq = 1.4 + (h[6] / 255.0) * 2.2
    hue = (h[7] / 255.0) * math.tau
    buf = bytearray(width * height * 3)
    for y in range(height):
        fy = y / max(1, height - 1)
        for x in range(width):
            fx = x / max(1, width - 1)
            dx, dy = fx - 0.5, fy - 0.5
            wave = math.sin((fx * freq + fy * 1.3 + phase) * math.tau)
            stripe = math.sin((fx * 3.0 - phase * 0.6) * math.tau)
            radial = math.exp(-(dx * dx + dy * dy) * 5.0)
            band = 0.5 + 0.5 * math.sin(hue + wave * 1.7 + stripe * 0.5)
            v = 0.42 * band + 0.34 * radial + 0.16 * (0.5 + 0.5 * wave)
            i = (y * width + x) * 3
            buf[i] = _clamp(base[0] * 0.35 + v * base[3] * 0.85)
            buf[i + 1] = _clamp(base[1] * 0.35 + v * base[4] * 0.85)
            buf[i + 2] = _clamp(base[2] * 0.35 + v * base[5] * 0.85)
    return Frame(width, height, bytes(buf))


def blend(a: Frame, b: Frame, alpha: float) -> Frame:
    """两帧线性混合 (真实像素操作, 供 i2v / 插值 / 混合节点使用)。"""
    if (a.width, a.height) != (b.width, b.height):
        raise ValueError("混合要求同尺寸")
    t = min(1.0, max(0.0, float(alpha)))
    out = bytearray(len(a.data))
    for i in range(0, len(a.data), 3):
        for c in range(3):
            out[i + c] = _clamp(a.data[i + c] * (1 - t) + b.data[i + c] * t)
    return Frame(a.width, a.height, bytes(out))


def resize(frame: Frame, width: int, height: int) -> Frame:
    """双线性缩放 (纯 stdlib, 不依赖 Pillow)。"""
    if (frame.width, frame.height) == (width, height):
        return frame
    out = bytearray(width * height * 3)
    for y in range(height):
        sy = (y + 0.5) * frame.height / height - 0.5
        y0 = max(0, min(frame.height - 1, int(math.floor(sy))))
        y1 = max(0, min(frame.height - 1, y0 + 1))
        ty = sy - y0
        for x in range(width):
            sx = (x + 0.5) * frame.width / width - 0.5
            x0 = max(0, min(frame.width - 1, int(math.floor(sx))))
            x1 = max(0, min(frame.width - 1, x0 + 1))
            tx = sx - x0
            i = (y * width + x) * 3
            for c in range(3):
                p00 = frame.data[(y0 * frame.width + x0) * 3 + c]
                p01 = frame.data[(y0 * frame.width + x1) * 3 + c]
                p10 = frame.data[(y1 * frame.width + x0) * 3 + c]
                p11 = frame.data[(y1 * frame.width + x1) * 3 + c]
                v = (p00 * (1 - tx) + p01 * tx) * (1 - ty) + \
                    (p10 * (1 - tx) + p11 * tx) * ty
                out[i + c] = _clamp(v)
    return Frame(width, height, bytes(out))


# ---------------------------------------------------------------- PNG

def _chunk(tag: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))


def encode_png(frame: Frame) -> bytes:
    """RGB8 PNG (filter 0, 单 IDAT)。"""
    raw = bytearray()
    stride = frame.width * 3
    for y in range(frame.height):
        raw.append(0)
        raw.extend(frame.data[y * stride:(y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", frame.width, frame.height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _chunk(b"IEND", b""))


def write_png(path: str | Path, frame: Frame) -> str:
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(encode_png(frame))
    return str(p)


def write_frames(directory: str | Path, frames: Sequence[Frame],
                 prefix: str = "frame") -> List[str]:
    """逐帧落盘, 返回真实存在的文件路径列表。"""
    d = Path(directory); d.mkdir(parents=True, exist_ok=True)
    paths: List[str] = []
    for i, fr in enumerate(frames):
        f = d / ("%s_%04d.png" % (prefix, i))
        f.write_bytes(encode_png(fr))
        paths.append(str(f))
    return paths


def encode_apng(frames: Sequence[Frame], *, fps: float = 8.0) -> bytes:
    """APNG 动画 (无损、纯 stdlib)。首帧复用 IDAT, 后续帧 fcTL + fdAT。"""
    if not frames:
        raise ValueError("APNG 至少一帧")
    w, h = frames[0].width, frames[0].height
    delay = max(1, int(round(1000.0 / max(0.01, fps))))
    head = b"\x89PNG\r\n\x1a\n"
    ihdr = _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    actl = _chunk(b"acTL", struct.pack(">II", len(frames), 0))
    out = bytearray(head + ihdr + actl)
    seq = 0
    for idx, fr in enumerate(frames):
        raw = bytearray()
        stride = fr.width * 3
        for y in range(fr.height):
            raw.append(0)
            raw.extend(fr.data[y * stride:(y + 1) * stride])
        fctl = _chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, w, h, 0, 0,
                                           delay, 1000, 0, 0))
        out.extend(fctl)
        comp = zlib.compress(bytes(raw), 9)
        if idx == 0:
            out.extend(_chunk(b"IDAT", comp))
        else:
            out.extend(_chunk(b"fdAT", struct.pack(">I", seq) + comp))
        seq += 1
    out.extend(_chunk(b"IEND", b""))
    return bytes(out)


def write_apng(path: str | Path, frames: Sequence[Frame], *, fps: float = 8.0) -> str:
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(encode_apng(frames, fps=fps))
    return str(p)


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def asset_from_frames(frames: Sequence[Frame], out_path: str | Path, *,
                      fps: float = 8.0) -> Tuple[str, str]:
    """写 APNG 并返回 (路径, sha256)。"""
    p = write_apng(out_path, frames, fps=fps)
    return p, file_sha256(p)
