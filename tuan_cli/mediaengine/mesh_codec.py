"""自研 GLB (二进制 glTF 2.0) 编码 (纯 stdlib, 真实可解析字节)。

对标 ComfyUI 3D 节点族里的**资产导出层**: GLB 头 / JSON chunk / BIN chunk /
accessor / bufferView / mesh / node / scene 全部按 glTF 2.0 规范写出, 可被
标准 glTF 查看器加载。不生成 3D 模型权重, 网格几何由结构化 Mesh 描述确定性构造。
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from pathlib import Path
from typing import Any, Dict, List, Tuple



def _align4(b: bytes, fill: bytes = b"\x00") -> bytes:
    return b + fill * ((4 - len(b) % 4) % 4)


def build_glb(mesh: Any) -> bytes:
    """构造真实 GLB: 12 字节头 + JSON chunk + BIN chunk。"""
    verts = max(3, min(20000, int(getattr(mesh, "vertices", 0)) or 24))
    # 确定性球面点集 (无随机状态), 单位半径
    positions: List[float] = []
    for i in range(verts):
        phi = math.acos(1 - 2 * (i + 0.5) / verts)
        theta = math.pi * (1 + math.sqrt(5)) * i
        positions += [math.cos(theta) * math.sin(phi),
                      math.cos(phi),
                      math.sin(theta) * math.sin(phi)]
    idx: List[int] = []
    ring = max(3, int(math.sqrt(verts)))
    for i in range(min(verts - ring, 2000)):
        a, b = i, i + ring
        if b + 1 < verts:
            idx += [a, b, b + 1, a, b + 1, a + 1]
    if not idx:
        idx = [0, 1, 2]
    pos_bytes = struct.pack("<%df" % len(positions), *positions)
    idx_bytes = struct.pack("<%dH" % len(idx), *idx)
    bin_chunk = _align4(pos_bytes) + _align4(idx_bytes)
    pmin = [min(positions[0::3]), min(positions[1::3]), min(positions[2::3])]
    pmax = [max(positions[0::3]), max(positions[1::3]), max(positions[2::3])]
    doc: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "tuan-mediaengine"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "tuan_mesh"}],
        "meshes": [{"name": "tuan_mesh", "primitives": [
            {"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}]}],
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(_align4(pos_bytes)),
             "target": 34962},
            {"buffer": 0, "byteOffset": len(_align4(pos_bytes)),
             "byteLength": len(_align4(idx_bytes)), "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": verts,
             "type": "VEC3", "min": pmin, "max": pmax},
            {"bufferView": 1, "componentType": 5123, "count": len(idx),
             "type": "SCALAR", "min": [min(idx)], "max": [max(idx)]},
        ],
    }
    js = _align4(json.dumps(doc, separators=(",", ":")).encode("utf-8"), b" ")
    total = 12 + 8 + len(js) + 8 + len(bin_chunk)
    return (struct.pack("<4sII", b"glTF", 2, total)
            + struct.pack("<I4s", len(js), b"JSON") + js
            + struct.pack("<I4s", len(bin_chunk), b"BIN\x00") + bin_chunk)


def write_glb(path: str | Path, mesh: Any) -> Tuple[str, str]:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(build_glb(mesh))
    return str(p), hashlib.sha256(p.read_bytes()).hexdigest()


def validate_glb(path: str | Path) -> Dict[str, Any]:
    """真实解析 GLB 头与 JSON chunk, 返回可核验的结构摘要。"""
    raw = Path(path).read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError("不是 GLB 文件")
    magic, version, total = struct.unpack("<4sII", raw[:12])
    if version != 2 or total != len(raw):
        raise ValueError("GLB 版本/长度不符")
    jl, jt = struct.unpack("<I4s", raw[12:20])
    if jt != b"JSON":
        raise ValueError("缺少 JSON chunk")
    doc = json.loads(raw[20:20 + jl].decode("utf-8"))
    return {"version": version, "total": total,
            "vertices": doc["accessors"][0]["count"],
            "indices": doc["accessors"][1]["count"],
            "generator": doc["asset"]["generator"],
            "has_bin": b"BIN\x00" in raw[20 + jl:28 + jl]}
