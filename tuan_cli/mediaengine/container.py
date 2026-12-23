"""自研视频容器: 真 AVI (未压缩 RGB DIB) + 真 Y4M (YUV4MPEG2) 写出与校验。

把"视频流"从纯接入位推进为**标准可播容器输出** (纯 stdlib):
  * ``write_avi``: 真 RIFF/AVI 结构 — avih / strh / strf(BITMAPINFOHEADER) /
    movi / '00db' 帧块 / idx1 索引, RIFF 与块长度真实可校验
  * ``write_y4m``: 真 YUV4MPEG2 头 + 逐帧 FRAME, BT.709 有限范围 RGB->YCbCr
  * ``validate_avi`` / ``validate_y4m``: 真解析头与帧数, 返回可核验摘要
  * ``validate_av_sync``: 逐块对账音视频同步偏移 (样本/毫秒), 不只数帧数
  * ``encode_avi_av``: 真 AVI 双流 mux — vids/DIB 视频轨 + auds/PCM 音频轨,
    每个视频帧对应一段 '01wb' 音频块, idx1 索引双流
  * ``write_video_container`` / ``write_av_container``: 一次产出 avi + y4m +
    可选音频轨 + 清单

诚实边界: 这是**未压缩帧容器**, 不做 HEVC/HLG 10-bit 压缩编码; 播放器可播,
但不是 HDR 视频流。HDR10 静态元数据以 sidecar 形式并列输出。
"""
from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from .audio_codec import PCMAudio
from .pixels import Frame, file_sha256


def _dib(fr: Frame) -> tuple[bytes, int]:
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
    """真解析 RIFF/LIST/idx1, 双流感知地校验长度、帧数与音频轨。"""
    raw = Path(path).read_bytes()
    if raw[:4] != b"RIFF" or raw[8:12] != b"AVI ":
        raise ValueError("不是 RIFF/AVI")
    declared = struct.unpack("<I", raw[4:8])[0]
    if declared != len(raw) - 8:
        raise ValueError("RIFF 长度不符: %d != %d" % (declared, len(raw) - 8))
    found: Dict[str, int] = {}
    idx_fourcc: Dict[str, int] = {}
    off = 12
    while off + 8 <= len(raw):
        tag, n = raw[off:off + 4], struct.unpack("<I", raw[off + 4:off + 8])[0]
        key = tag.decode("latin-1")
        found[key] = found.get(key, 0) + 1
        if tag == b"avih":
            a = struct.unpack("<14I", raw[off + 8:off + 8 + 56])
            found["_usec"], found["_frames"], found["_streams"] = a[0], a[4], a[6]
            found["_w"], found["_h"] = a[8], a[9]
        if tag == b"strh":
            h = struct.unpack("<4s4sIHHIIIIIIIIhhhh", raw[off + 8:off + 8 + 56])
            if h[0] == b"auds":
                # AVISTREAMHEADER: 4s,4s,I,H,H, 8xI, 4xh
                found["_audio_scale"], found["_audio_rate"] = h[6], h[7]
                found["_audio_length"] = h[9]
                found["_audio_sample_size"] = h[12]
        if tag == b"strf" and found.get("_streams", 1) >= 2 and "_wfmt" not in found:
            # 视频 strf 先出现 (BITMAPINFOHEADER 40 字节), 音频 WAVEFORMATEX 18 字节
            if n == 18:
                w = struct.unpack("<HHIIHH", raw[off + 8:off + 8 + 16])
                found["_wfmt_tag"], found["_channels"] = w[0], w[1]
                found["_sample_rate"], found["_avg_bytes"] = w[2], w[3]
                found["_block_align"], found["_bits"] = w[4], w[5]
                found["_wfmt"] = 1
        if tag == b"idx1":
            body = raw[off + 8:off + 8 + n]
            for i in range(0, len(body) - 15, 16):
                fc = body[i:i + 4].decode("latin-1", "replace")
                idx_fourcc[fc] = idx_fourcc.get(fc, 0) + 1
        if tag in (b"LIST", b"RIFF"):
            off += 12
        else:
            off += 8 + n + (n % 2)
    frames = found.get("00db", 0)
    achunks = found.get("01wb", 0)
    entries = sum(idx_fourcc.values())
    if frames != found.get("_frames", -1):
        raise ValueError("视频帧数与 avih 不符: %d != %d" % (frames, found.get("_frames", -1)))
    if entries != frames + achunks:
        raise ValueError("idx1 索引数与块数不符: %d != %d" % (entries, frames + achunks))
    if idx_fourcc.get("00db", 0) != frames or idx_fourcc.get("01wb", 0) != achunks:
        raise ValueError("idx1 按流计数不符")
    out: Dict[str, Any] = {
        "format": "AVI/DIB", "size": len(raw), "frames": frames,
        "declared_frames": found.get("_frames"), "fps": round(1_000_000 / found["_usec"], 3),
        "width": found.get("_w"), "height": found.get("_h"),
        "streams": found.get("_streams", 1), "idx_entries": entries,
        "sha256": file_sha256(path)}
    if "_wfmt" in found:
        out["audio"] = {"format": "PCM16", "channels": found["_channels"],
                        "sample_rate": found["_sample_rate"],
                        "bits_per_sample": found["_bits"],
                        "block_align": found["_block_align"],
                        "avg_bytes_per_sec": found["_avg_bytes"],
                        "declared_samples": found.get("_audio_length"),
                        "chunks": achunks}
    return out


def _movi_chunks(raw: bytes) -> List[Tuple[bytes, bytes]]:
    """顺序取 movi LIST 内的数据块, 供同步偏移逐块对账。"""
    out: List[Tuple[bytes, bytes]] = []
    i = raw.find(b"movi")
    if i < 0: return out
    i += 4                                     # 'LIST' + size + 'movi'
    while i + 8 <= len(raw):
        tag = raw[i:i + 4]
        n = struct.unpack("<I", raw[i + 4:i + 8])[0]
        if tag == b"idx1": break
        if tag == b"LIST": i += 12; continue
        if n > len(raw) - i - 8: break
        out.append((tag, raw[i + 8:i + 8 + n]))
        i += 8 + n + (n % 2)
    return out


def validate_av_sync(path: str | Path) -> Dict[str, Any]:
    """真对账音视频同步: 每个视频帧对应的音频块样本数 vs 均匀切分期望值。

    报告最大偏移 (样本 / 毫秒) 与总时长差; 不是只看"块数等于帧数"。
    """
    m = validate_avi(path)
    a = m.get("audio")
    if not a:
        return {"in_sync": None, "reason": "单视频流, 无音频轨可对账",
                "frames": m["frames"]}
    raw = Path(path).read_bytes()
    chunks = _movi_chunks(raw)
    vp = [p for t, p in chunks if t == b"00db"]
    ap = [p for t, p in chunks if t == b"01wb"]
    sr = a["sample_rate"]; ba = a["block_align"]
    total = a["declared_samples"] or sum(len(x) // ba for x in ap)
    n = m["frames"]
    expect = [total * (i + 1) // n - total * i // n for i in range(n)]
    actual = [len(x) // ba for x in ap]
    if len(actual) < n: actual += [0] * (n - len(actual))
    diffs = [actual[i] - expect[i] for i in range(n)]
    off = max(abs(d) for d in diffs) if diffs else 0
    video_ms = n * (1_000_000 / (m["fps"] * 1000)) if m["fps"] else 0
    audio_ms = (sum(actual) / sr * 1000) if sr else 0
    return {"in_sync": off <= 1, "frames": n, "video_chunks": len(vp),
            "audio_chunks": len(ap), "sample_rate": sr, "block_align": ba,
            "total_samples": total,
            "expected_per_chunk": expect, "actual_per_chunk": actual[:n],
            "offset_samples": diffs,
            "max_offset_samples": off,
            "max_offset_ms": round(off / sr * 1000, 4) if sr else 0,
            "video_duration_ms": round(video_ms, 3),
            "audio_duration_ms": round(audio_ms, 3),
            "duration_delta_ms": round(abs(video_ms - audio_ms), 3),
            "sha256": m["sha256"]}


def encode_avi_av(frames: Sequence[Frame], audio: PCMAudio, *,
                  fps: float = 8.0, skew_samples: int = 0) -> bytes:
    """真 AVI 双流 mux: 视频 DIB 帧 + PCM16 音频块, idx1 索引两条流。"""
    if not frames:
        raise ValueError("AVI 需要至少一帧")
    w, h = frames[0].width, frames[0].height
    if any(f.width != w or f.height != h for f in frames):
        raise ValueError("AVI 要求所有帧同尺寸")
    dib0, sz = _dib(frames[0])
    n = len(frames)
    usec = int(1_000_000 / max(0.01, fps))
    avih = struct.pack("<14I", usec, w * h * 3 * 8 + audio.sample_rate * 2,
                       0, 0x10, n, 0, 2, sz, w, h, 0, 0, 0, 0)
    # 视频流头
    strh_v = struct.pack("<4s4sIHHIIIIIIIIhhhh", b"vids", b"DIB ", 0, 0, 0, 0,
                         1, usec, 0, n, sz, 0, 0, 0, 0, w, h)
    strl_v = _list(b"strl", _chunk(b"strh", strh_v) + _chunk(b"strf", dib0[:40]))
    # 音频流头: dwScale = block_align, dwRate = sample_rate * block_align
    sr, ba = audio.sample_rate, 2
    strh_a = struct.pack("<4s4sIHHIIIIIIIIhhhh", b"auds", b"\x00\x00\x00\x00",
                         0, 0, 0, 0, ba, sr * ba, 0, len(audio.samples),
                         sr * ba // max(1, int(fps)), 0, ba, 0, 0, 0, 0)
    wfmt = struct.pack("<HHIIHHH", 1, 1, sr, sr * ba, ba, 16, 0)
    strl_a = _list(b"strl", _chunk(b"strh", strh_a) + _chunk(b"strf", wfmt))
    hdrl = _list(b"hdrl", _chunk(b"avih", avih) + strl_v + strl_a)
    movi = bytearray()
    idx: List[bytes] = []
    total = len(audio.samples)
    for i, f in enumerate(frames):
        dib, _ = _dib(f)
        chunk = _chunk(b"00db", dib)
        idx.append(struct.pack("<4sIII", b"00db", 0x10, len(movi) + 4, len(dib)))
        movi += chunk
        s0, s1 = total * i // n, total * (i + 1) // n
        # skew_samples 仅用于自检: 故意让首块偏多/末块偏少, 供对账器证伪
        if skew_samples and i == 0: s1 = min(total, s1 + skew_samples)
        if skew_samples and i == n - 1: s0 += skew_samples
        pcm = struct.pack("<%dh" % (s1 - s0), *audio.samples[s0:s1])
        chunk_a = _chunk(b"01wb", pcm)
        idx.append(struct.pack("<4sIII", b"01wb", 0x10, len(movi) + 4, len(pcm)))
        movi += chunk_a
    body = b"AVI " + hdrl + _list(b"movi", bytes(movi)) + \
        _chunk(b"idx1", b"".join(idx))
    return b"RIFF" + struct.pack("<I", len(body)) + body


def write_av_container(out_dir: str | Path, frames: Sequence[Frame],
                       audio: PCMAudio, *, prefix: str = "av",
                       fps: float = 8.0, skew_samples: int = 0,
                       hdr_metadata: Dict[str, Any] | None = None
                       ) -> Dict[str, Any]:
    """一次产出双流 AVI + Y4M + WAV + 可选 HDR10 元数据 + 清单。"""
    from .audio_codec import write_wav_asset
    d = Path(out_dir); d.mkdir(parents=True, exist_ok=True)
    ap = d / (prefix + ".avi")
    ap.write_bytes(encode_avi_av(frames, audio, fps=fps,
                                 skew_samples=skew_samples))
    yp = d / (prefix + ".y4m"); yp.write_bytes(encode_y4m(frames, fps=fps))
    wp, wsha = write_wav_asset(d / (prefix + ".wav"), audio)
    a, y = validate_avi(ap), validate_y4m(yp)
    if a["frames"] != y["frames"] or a.get("audio", {}).get("chunks") != a["frames"]:
        raise ValueError("音视频帧/块数不一致")
    man: Dict[str, Any] = {"format": "tuan-av-container-v1",
                           "frames": a["frames"], "fps": fps,
                           "sync": validate_av_sync(ap),
                           "avi": {"path": str(ap), **a},
                           "y4m": {"path": str(yp), **y},
                           "wav": {"path": wp, "sha256": wsha,
                                   "samples": len(audio.samples)}}
    if hdr_metadata is not None:
        hp = d / (prefix + ".hdr10.json")
        hp.write_text(json.dumps(hdr_metadata, ensure_ascii=False, indent=2),
                      encoding="utf-8")
        man["hdr10_metadata"] = str(hp)
    mp = d / (prefix + ".container.json")
    mp.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"manifest": str(mp), "avi": str(ap), "y4m": str(yp), "wav": wp,
            "frames": a["frames"], "fps": fps, "audio": a["audio"],
            "avi_sha256": a["sha256"], "y4m_sha256": y["sha256"],
            "manifest_sha256": file_sha256(mp)}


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


def decode_avi(path: str | Path) -> Tuple[List[Frame], float]:
    """从自研 AVI (RGB DIB) **真解码回帧** (无损 RGB8 往返)。

    只认本引擎写出的 24-bit 未压缩 DIB: 先过 ``validate_avi`` 严格校验,
    再逐个 '00db' 块把自下而上、4 字节行对齐的 BGR 还原成 RGB ``Frame``。
    不是"解析个头就算载入"——每一帧的像素都真回到内存。
    """
    m = validate_avi(path)
    w, h, fps = int(m["width"]), int(m["height"]), float(m["fps"])
    stride = ((w * 3 + 3) // 4) * 4
    out: List[Frame] = []
    for tag, body in _movi_chunks(Path(path).read_bytes()):
        if tag != b"00db":
            continue                      # 双流 AVI 的 01wb 音频块不属于帧
        if len(body) < 40:
            raise ValueError("00db 块不足 BITMAPINFOHEADER")
        bisize, bw, bh, planes, bits = struct.unpack("<IiiHH", body[:16])
        if bisize < 40 or (bw, bh) != (w, h) or planes != 1 or bits != 24:
            raise ValueError("DIB 头与 avih 不一致或不是 24-bit")
        if len(body) - 40 < stride * h:
            raise ValueError("DIB 像素数据不足")
        px = bytearray(w * h * 3)
        rows = body[40:40 + stride * h]
        for y in range(h):
            # DIB 自下而上: 第 y 行 (自上而下) 对应文件里第 h-1-y 行
            src = (h - 1 - y) * stride
            dst = y * w * 3
            for x in range(w):
                b, g, r = rows[src + x * 3], rows[src + x * 3 + 1], rows[src + x * 3 + 2]
                px[dst + x * 3:dst + x * 3 + 3] = bytes((r, g, b))
        out.append(Frame(w, h, bytes(px)))
    if len(out) != int(m["frames"]):
        raise ValueError("解码帧数与 avih 不符: %d != %d" % (len(out), m["frames"]))
    return out, fps


def decode_y4m(path: str | Path) -> Tuple[List[Frame], float]:
    """从自研 Y4M (I420) **真解码回帧**; 色度下采样有损, 如实标注。

    BT.709 有限范围逆变换 + 色度最近邻上采样 (与 ``_ycbcr`` 的取样点一致)。
    RGB→YCbCr420→RGB 不可能逐字节还原, 因此 Y4M 回读只保证帧数/尺寸/内容
    近似, 无损往返请用 AVI 侧。
    """
    m = validate_y4m(path)
    w, h = int(m["width"]), int(m["height"])
    raw = Path(path).read_bytes()
    head, rest = raw.split(b"\n", 1)
    kv = {p[0]: p[1:] for p in head.decode().split()[1:]}
    f = kv.get("F", "8:1")
    num, _, den = f.partition(":")
    fps = float(num) / float(den or 1)
    plane = w * h * 3 // 2
    cw, ch = w // 2, h // 2
    out: List[Frame] = []
    body = rest
    while body.startswith(b"FRAME\n"):
        body = body[6:]
        if len(body) < plane:
            raise ValueError("Y4M 帧数据不足")
        p, body = body[:plane], body[plane:]
        y, u, v = p[:w * h], p[w * h:w * h + cw * ch], p[w * h + cw * ch:]
        px = bytearray(w * h * 3)
        for j in range(h):
            for i in range(w):
                yy = (y[j * w + i] - 16) * 255 / 219
                cb = (u[(j // 2) * cw + i // 2] - 128) * 255 / 224
                cr = (v[(j // 2) * cw + i // 2] - 128) * 255 / 224
                k = (j * w + i) * 3
                px[k] = max(0, min(255, int(yy + 1.5748 * cr)))
                px[k + 1] = max(0, min(255, int(yy - 0.1873 * cb - 0.4681 * cr)))
                px[k + 2] = max(0, min(255, int(yy + 1.8556 * cb)))
        out.append(Frame(w, h, bytes(px)))
    if len(out) != int(m["frames"]):
        raise ValueError("解码帧数与 validate_y4m 不符")
    return out, fps


def load_video_container(path: str | Path) -> Tuple[List[Frame], float, str]:
    """统一回读入口: ``.avi`` / ``.y4m`` / ``.container.json`` 都真解码回帧。

    容器清单优先走 AVI 侧 (无损 RGB8); 找不到 AVI 才降级 Y4M (色度有损)。
    返回 ``(frames, fps, source_format)``, 让调用方能如实标注用了哪条路。
    """
    p = Path(path)
    if p.suffix == ".json":
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("format") != "tuan-video-container-v1":
            raise ValueError("不是自研视频容器清单")
        avi = d.get("avi", {}).get("path")
        if avi and Path(avi).is_file():
            fr, fps = decode_avi(avi)
            return fr, fps, "AVI/DIB"
        y4m = d.get("y4m", {}).get("path")
        if y4m and Path(y4m).is_file():
            fr, fps = decode_y4m(y4m)
            return fr, fps, "YUV4MPEG2"
        raise ValueError("容器清单指向的 AVI / Y4M 都不存在")
    if p.suffix.lower() == ".avi":
        fr, fps = decode_avi(p); return fr, fps, "AVI/DIB"
    if p.suffix.lower() in (".y4m", ".yuv4mpeg2"):
        fr, fps = decode_y4m(p); return fr, fps, "YUV4MPEG2"
    raise ValueError("不支持的容器回读路径: " + str(p))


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
