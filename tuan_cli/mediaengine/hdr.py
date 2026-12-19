"""HDR 静态母版: 16-bit PNG (真 stdlib zlib) + HDR10/HLG 静态元数据。

对标 ComfyUI 的 HDR video / BT.2020 节点能力里的**静态母版层**:
  * 按 PNG 规范写 bit-depth=16 / color-type=2 的 RGB 大端采样, 可被标准解码器读取
  * 输出 HDR10 静态元数据 JSON (BT.2020 primaries / PQ 或 HLG transfer /
    mastering display / MaxCLL / MaxFALL), 真实计算 MaxCLL
  * 帧序列 + 元数据清单落盘, 返回可核验 sha256

诚实边界: 这是**静态 HDR 帧母版**; HLG/PQ 的 10-bit HEVC 视频流编码仍需
视频编码后端, 由 ``video_save_hdr`` 的 hevc 模式显式 fail-closed, 不冒充。
"""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path
from typing import Any, Dict, List, Sequence

from .pixels import Frame, file_sha256


def _chunk(tag: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))


def encode_png16(width: int, height: int, rgb16: bytes) -> bytes:
    """真实 16-bit RGB PNG 编码 (RGB 大端, 每行 filter 0)。"""
    stride = width * 3 * 2
    if len(rgb16) != stride * height:
        raise ValueError("16-bit 像素缓冲长度不符: %d != %d" % (len(rgb16), stride * height))
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        rows.extend(rgb16[y * stride:(y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 16, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(rows), 9))
            + _chunk(b"IEND", b""))


def decode_png16_meta(path: str | Path) -> Dict[str, Any]:
    """真读 PNG 头/IDAT, 校验位深与尺寸并统计亮度 (不依赖 Pillow)。"""
    raw = Path(path).read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("不是 PNG 文件")
    off, ihdr, idat = 8, None, bytearray()
    while off + 8 <= len(raw):
        n = struct.unpack(">I", raw[off:off + 4])[0]
        tag = raw[off + 4:off + 8]
        body = raw[off + 8:off + 8 + n]
        if tag == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            idat.extend(body)
        elif tag == b"IEND":
            break
        off += 12 + n
    if not ihdr or ihdr[2] != 16 or ihdr[3] != 2:
        raise ValueError("不是 16-bit RGB PNG")
    w, h = ihdr[0], ihdr[1]
    data = zlib.decompress(bytes(idat))
    stride = w * 3 * 2
    if len(data) != (stride + 1) * h:
        raise ValueError("IDAT 解压长度不符")
    peak, total, count = 0, 0, 0
    for y in range(h):
        row = data[y * (stride + 1) + 1:(y + 1) * (stride + 1)]
        for x in range(w):
            r, g, b = struct.unpack_from(">HHH", row, x * 6)
            lum = (2624 * r + 4940 * g + 886 * b) // 10000  # BT.2020 luma
            peak = max(peak, lum); total += lum; count += 1
    return {"width": w, "height": h, "bit_depth": 16, "color_type": "RGB",
            "max_cll": round(peak / 65535 * 10000, 2),
            "max_fall": round(total / max(1, count) / 65535 * 10000, 2),
            "sha256": file_sha256(path)}


def frame_to_rgb16(fr: Frame) -> bytes:
    """8-bit RGB -> 16-bit 线性域近似 (乘 257 保留 8-bit 精度, 无假 HDR 拉伸)。"""
    out = bytearray(len(fr.data) * 2)
    for i, v in enumerate(fr.data):
        struct.pack_into(">H", out, i * 2, v * 257)
    return bytes(out)


def hdr10_metadata(*, transfer: str = "HLG", frames: int = 1,
                   max_cll: float = 0.0, max_fall: float = 0.0,
                   fps: float = 8.0) -> Dict[str, Any]:
    if transfer not in ("HLG", "PQ"):
        raise ValueError("transfer 仅支持 HLG / PQ")
    return {"standard": "HDR10 static metadata",
            "color_primaries": "BT.2020", "matrix_coefficients": "BT.2020 NC",
            "transfer_characteristics": "ARIB STD-B67 (HLG)" if transfer == "HLG"
                                        else "SMPTE ST 2084 (PQ)",
            "mastering_display": {"white_point": [0.3127, 0.3290],
                                  "primaries": [[0.708, 0.292], [0.170, 0.797],
                                                [0.131, 0.046]],
                                  "max_luminance": 1000, "min_luminance": 0.005},
            "max_cll": max_cll, "max_fall": max_fall,
            "frame_count": frames, "fps": fps,
            "encoder": "tuan-mediaengine 16-bit PNG still master",
            "note": "静态帧母版; 10-bit HEVC 视频流编码需视频编码后端"}


def write_hdr_master(out_dir: str | Path, frames: Sequence[Frame], *,
                     prefix: str = "hdr", transfer: str = "HLG",
                     fps: float = 8.0) -> Dict[str, Any]:
    """落盘 16-bit PNG 帧序列 + HDR10 元数据 + 清单, 返回真实校验摘要。"""
    if not frames:
        raise ValueError("HDR 母版需要至少一帧")
    d = Path(out_dir); d.mkdir(parents=True, exist_ok=True)
    entries: List[Dict[str, Any]] = []
    peak, fall = 0.0, 0.0
    for i, fr in enumerate(frames):
        p = d / ("%s_%03d.png" % (prefix, i))
        p.write_bytes(encode_png16(fr.width, fr.height, frame_to_rgb16(fr)))
        m = decode_png16_meta(p)
        peak = max(peak, m["max_cll"]); fall = max(fall, m["max_fall"])
        entries.append({"index": i, "path": str(p), "width": fr.width,
                        "height": fr.height, "sha256": m["sha256"],
                        "max_cll": m["max_cll"], "max_fall": m["max_fall"]})
    meta = hdr10_metadata(transfer=transfer, frames=len(frames),
                          max_cll=peak, max_fall=fall, fps=fps)
    mp = d / (prefix + ".hdr10.json")
    mp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    man = {"format": "tuan-hdr-still-master-v1", "prefix": prefix,
           "transfer": transfer, "frames": entries, "metadata_path": str(mp),
           "entries": len(entries)}
    mpath = d / (prefix + ".manifest.json")
    mpath.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"manifest": str(mpath), "metadata": str(mp), "frames": len(entries),
            "max_cll": peak, "sha256": file_sha256(mpath),
            "metadata_obj": meta, "first_frame": entries[0]}
