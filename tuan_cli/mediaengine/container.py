"""自研视频容器: 真 AVI (未压缩 RGB DIB) + 真 Y4M (YUV4MPEG2) 写出与校验。

把"视频流"从纯接入位推进为**标准可播容器输出** (纯 stdlib):
  * ``write_avi``: 真 RIFF/AVI 结构 — avih / strh / strf(BITMAPINFOHEADER) /
    movi / '00db' 帧块 / idx1 索引, RIFF 与块长度真实可校验
  * ``write_y4m``: 真 YUV4MPEG2 头 + 逐帧 FRAME, BT.709 有限范围 RGB->YCbCr
  * ``validate_avi`` / ``validate_y4m``: 真解析头与帧数, 返回可核验摘要
  * ``write_video_container``: 由 Frame 序列一次产出 avi + y4m + 清单

诚实边界: 这是**未压缩帧容器**, 不做 HEVC/HLG 10-bit 压缩编码; 播放器可播,
但不是 HDR 视频流。HDR10 静态元数据以 sidecar 形式并列输出。
"""
from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Dict, List, Sequence

from .pixels import Frame, file_sha256


def _dib(fr: Frame) -> bytes:
    """BITMAPINFOHEADER + 自下而上的 BGR 行 (每行 4 字节对齐)。"""
    w, h = fr.width, fr.height
    stride = ((w * 3 + 3) // 4) * 4
    body = bytearray()
    for y in range(h - 1, -1, -1):
        row = bytearray()
        for x in range(w):
            i = (y * w + x) * 3
            row += bytes((fr.data[i + 2], fr.data[i + 1], fr.data[i]))
        row += bytes(stride - w * 3)
        body += row
    hdr = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(body), 0, 0, 0, 0)
    return hdr + bytes(body), stride * h


def _chunk(fourcc: bytes, payload: bytes) -> bytes:
    n = len(payload)
    return fourcc + struct.pack("<I", n) + payload + (b"\x00" if n % 2 else b"")


def _list(fourcc: bytes, payload: bytes) -> bytes:
    return b"LIST" + struct.pack("<I", len(payload) + 4) + fourcc + payload


def encode_avi(frames: Sequence[Frame], *, fps: float = 8.0) -> bytes:
    """真 AVI 编码 (未压缩 24-bit RGB), 返回完整 RIFF 字节。"""
    if not frames:
        raise ValueError("AVI 需要至少一帧")
    w, h = frames[0].width, frames[0].height
    if any(f.width != w or f.height != h for f in frames):
        raise ValueError("AVI 要求所有帧同尺寸")
    dib0, sz = _dib(frames[0])
    n = len(frames)
    usec = int(1_000_000 / max(0.01, fps))
    avih = struct.pack("<14I", usec, w * h * 3 * 8, 0, 0x10, n, 0, 1, sz,
                       w, h, 0, 0, 0, 0)
    strh = struct.pack("<4s4sIHHIIIIIIIIhhhh", b"vids", b"DIB ", 0, 0, 0, 0,
                       1, usec, 0, n, sz, 0, 0, 0, 0, w, h)
    strf = dib0[:40]
    strl = _list(b"strl", _chunk(b"strh", strh) + _chunk(b"strf", strf))
    hdrl = _list(b"hdrl", _chunk(b"avih", avih) + strl)
    movi = bytearray()
    idx: List[bytes] = []
    for f in frames:
        dib, _ = _dib(f)
        chunk = _chunk(b"00db", dib)
        idx.append(struct.pack("<4sIII", b"00db", 0x10,
                               len(movi) + 4, len(dib)))
        movi += chunk
    movil = _list(b"movi", bytes(movi))
    idx1 = _chunk(b"idx1", b"".join(idx))
    body = b"AVI " + hdrl + movil + idx1
    return b"RIFF" + struct.pack("<I", len(body)) + body


def validate_avi(path: str | Path) -> Dict[str, Any]:
    """真解析 RIFF/LIST/idx1, 校验长度与帧数。"""
    raw = Path(path).read_bytes()
    if raw[:4] != b"RIFF" or raw[8:12] != b"AVI ":
        raise ValueError("不是 RIFF/AVI")
    declared = struct.unpack("<I", raw[4:8])[0]
    if declared != len(raw) - 8:
        raise ValueError("RIFF 长度不符: %d != %d" % (declared, len(raw) - 8))
    found: Dict[str, int] = {}
    frames = 0
    off = 12
    while off + 8 <= len(raw):
        tag, n = raw[off:off + 4], struct.unpack("<I", raw[off + 4:off + 8])[0]
        found[tag.decode("latin-1")] = found.get(tag.decode("latin-1"), 0) + 1
        if tag == b"avih":
            a = struct.unpack("<14I", raw[off + 8:off + 8 + 56])
            found["_usec"], found["_frames"], found["_w"], found["_h"] = a[0], a[4], a[8], a[9]
        if tag == b"00db":
            frames += 1
        if tag == b"idx1":
            found["_idx_entries"] = n // 16
        if tag in (b"LIST", b"RIFF"):
            # LIST/RIFF 的 size 含四字节类型; 线性遍历内部块而不跳过
            off += 12
        else:
            off += 8 + n + (n % 2)
    if frames != found.get("_idx_entries", -1):
        raise ValueError("帧数与 idx1 索引不符")
    return {"format": "AVI/DIB", "size": len(raw), "frames": frames,
            "declared_frames": found.get("_frames"), "fps": round(1_000_000 / found["_usec"], 3),
            "width": found.get("_w"), "height": found.get("_h"),
            "idx_entries": found["_idx_entries"], "sha256": file_sha256(path)}


def _ycbcr(fr: Frame) -> bytes:
    """BT.709 有限范围 RGB -> Y/Cb/Cr 三分量 (I420 平面)。"""
    w, h = fr.width, fr.height
    y = bytearray(w * h); u = bytearray((w // 2) * (h // 2)); v = bytearray(len(u))
    for j in range(h):
        for i in range(w):
            k = (j * w + i) * 3
            r, g, b = fr.data[k], fr.data[k + 1], fr.data[k + 2]
            yy = 16 + (0.2126 * r + 0.7152 * g + 0.0722 * b) * 219 / 255
            cb = 128 + (-0.1146 * r - 0.3854 * g + 0.5 * b) * 224 / 255
            cr = 128 + (0.5 * r - 0.4542 * g - 0.0458 * b) * 224 / 255
            y[j * w + i] = max(0, min(255, int(yy)))
            if i % 2 == 0 and j % 2 == 0:
                t = (j // 2) * (w // 2) + i // 2
                u[t] = max(0, min(255, int(cb)))
                v[t] = max(0, min(255, int(cr)))
    return bytes(y) + bytes(u) + bytes(v)


def encode_y4m(frames: Sequence[Frame], *, fps: float = 8.0) -> bytes:
    """真 YUV4MPEG2 (C420jpeg, 有限范围 BT.709)。"""
    if not frames:
        raise ValueError("Y4M 需要至少一帧")
    w, h = frames[0].width, frames[0].height
    if w % 2 or h % 2 or any(f.width != w or f.height != h for f in frames):
        raise ValueError("Y4M 要求偶数且同尺寸")
    num, den = (int(fps), 1) if float(fps).is_integer() else (int(fps * 1000), 1000)
    head = ("YUV4MPEG2 W%d H%d F%d:%d Ip A1:1 C420jpeg\n"
            % (w, h, num, den)).encode()
    out = bytearray(head)
    for f in frames:
        plane = _ycbcr(f)
        out += b"FRAME\n" + plane
    return bytes(out)


def validate_y4m(path: str | Path) -> Dict[str, Any]:
    raw = Path(path).read_bytes()
    if not raw.startswith(b"YUV4MPEG2"):
        raise ValueError("不是 Y4M")
    head, rest = raw.split(b"\n", 1)
    parts = head.decode().split()
    kv = {p[0]: p[1:] for p in parts[1:]}
    w, h = int(kv["W"]), int(kv["H"])
    plane = w * h * 3 // 2
    n, ok = 0, True
    body = rest
    while body.startswith(b"FRAME\n"):
        body = body[6:]
        if len(body) < plane:
            ok = False; break
        body = body[plane:]; n += 1
    if not ok or body:
        raise ValueError("Y4M 帧数据长度不符")
    return {"format": "YUV4MPEG2", "size": len(raw), "frames": n,
            "width": w, "height": h, "fps": kv.get("F"), "chroma": kv.get("C"),
            "sha256": file_sha256(path)}


def write_video_container(out_dir: str | Path, frames: Sequence[Frame], *,
                          prefix: str = "video", fps: float = 8.0,
                          hdr_metadata: Dict[str, Any] | None = None
                          ) -> Dict[str, Any]:
    """一次产出 avi + y4m + 可选 HDR10 元数据 + 清单, 返回真实校验摘要。"""
    d = Path(out_dir); d.mkdir(parents=True, exist_ok=True)
    ap = d / (prefix + ".avi"); ap.write_bytes(encode_avi(frames, fps=fps))
    yp = d / (prefix + ".y4m"); yp.write_bytes(encode_y4m(frames, fps=fps))
    a, y = validate_avi(ap), validate_y4m(yp)
    if a["frames"] != y["frames"]:
        raise ValueError("AVI / Y4M 帧数不一致")
    man: Dict[str, Any] = {"format": "tuan-video-container-v1",
                           "frames": a["frames"], "fps": fps,
                           "avi": {"path": str(ap), **a},
                           "y4m": {"path": str(yp), **y}}
    if hdr_metadata is not None:
        hp = d / (prefix + ".hdr10.json")
        hp.write_text(json.dumps(hdr_metadata, ensure_ascii=False, indent=2),
                      encoding="utf-8")
        man["hdr10_metadata"] = str(hp)
    mp = d / (prefix + ".container.json")
    mp.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"manifest": str(mp), "avi": str(ap), "y4m": str(yp),
            "frames": a["frames"], "fps": fps,
            "avi_sha256": a["sha256"], "y4m_sha256": y["sha256"],
            "manifest_sha256": file_sha256(mp)}
