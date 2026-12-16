"""自研 safetensors 权重清单解析与校验 (纯 stdlib, 不加载张量到显存)。

对标 ComfyUI 的模型识别 / 模型清单 / 加载器能力层: 真实读取 safetensors
文件头的 8 字节长度 + JSON header, 校验 dtype / shape / data_offsets 边界,
产出可核验的权重清单; 让 loader 节点从「按名引用」升级为「可校验真实文件」。

诚实边界: 只解析**元数据并校验字节边界**, 不反序列化张量、不做 GPU 权重流式
装载、不执行 UNet/CLIP/VAE 计算。真实推理仍由 InferenceBackend 实现承担。
"""
from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_DTYPE_BYTES = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2, "I64": 8,
                "I32": 4, "I16": 2, "I8": 1, "U8": 1, "BOOL": 1,
                "F8_E4M3": 1, "F8_E5M2": 1}


@dataclass
class TensorEntry:
    name: str
    dtype: str
    shape: Tuple[int, ...]
    start: int
    end: int

    @property
    def nbytes(self) -> int:
        n = 1
        for d in self.shape:
            n *= d
        return n * _DTYPE_BYTES.get(self.dtype, 1)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "dtype": self.dtype, "shape": list(self.shape),
                "data_offsets": [self.start, self.end], "nbytes": self.nbytes}


@dataclass
class WeightManifest:
    """一份真实文件的权重清单。"""
    path: str
    file_size: int
    header_size: int
    sha256_head: str
    metadata: Dict[str, Any]
    tensors: List[TensorEntry]

    @property
    def tensor_count(self) -> int:
        return len(self.tensors)

    @property
    def declared_bytes(self) -> int:
        return sum(t.nbytes for t in self.tensors)

    def to_dict(self) -> Dict[str, Any]:
        return {"path": self.path, "file_size": self.file_size,
                "header_size": self.header_size, "sha256_head": self.sha256_head,
                "metadata": self.metadata, "tensor_count": self.tensor_count,
                "declared_bytes": self.declared_bytes,
                "dtypes": sorted({t.dtype for t in self.tensors}),
                "tensors": [t.to_dict() for t in self.tensors]}


def parse_safetensors_header(path: str | Path) -> WeightManifest:
    """真实解析 safetensors 头并校验所有边界; 不读取张量数据块。"""
    p = Path(path)
    if not p.is_file():
        raise ValueError("权重文件不存在: " + str(p))
    size = p.stat().st_size
    with p.open("rb") as f:
        head = f.read(8)
        if len(head) != 8:
            raise ValueError("safetensors 头不足 8 字节")
        n = struct.unpack("<Q", head)[0]
        if n <= 0 or n > 100 * 1024 * 1024 or 8 + n > size:
            raise ValueError("safetensors header 长度越界: %d" % n)
        raw = f.read(n)
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict):
        raise ValueError("header 不是 JSON 对象")
    meta = doc.pop("__metadata__", {}) or {}
    entries: List[TensorEntry] = []
    max_end = 0
    for name, t in doc.items():
        if not isinstance(t, dict) or "dtype" not in t or "shape" not in t:
            raise ValueError("张量 %s 描述不完整" % name)
        off = t.get("data_offsets")
        if not isinstance(off, (list, tuple)) or len(off) != 2:
            raise ValueError("张量 %s 缺 data_offsets" % name)
        a, b = int(off[0]), int(off[1])
        if a < 0 or b < a:
            raise ValueError("张量 %s 偏移非法" % name)
        shape = tuple(int(x) for x in t["shape"])
        e = TensorEntry(str(name), str(t["dtype"]), shape, a, b)
        if e.nbytes != b - a:
            raise ValueError("张量 %s 的 dtype/shape 与字节数不符" % name)
        entries.append(e)
        max_end = max(max_end, b)
    if 8 + n + max_end > size:
        raise ValueError("data_offsets 超出文件实际大小")
    # 重叠检测
    ordered = sorted(entries, key=lambda x: x.start)
    for x, y in zip(ordered, ordered[1:]):
        if x.end > y.start:
            raise ValueError("张量区间重叠: %s / %s" % (x.name, y.name))
    return WeightManifest(path=str(p), file_size=size, header_size=n,
                          sha256_head=hashlib.sha256(head + raw).hexdigest()[:20],
                          metadata=dict(meta), tensors=entries)


def write_demo_safetensors(path: str | Path, *,
                           tensors: Optional[List[Tuple[str, str, Tuple[int, ...]]]] = None
                           ) -> str:
    """写出一份**结构合法**的 safetensors 文件 (填充字节), 用于自检与测试。"""
    spec = tensors or [("model.diffusion.weight", "F16", (16, 16)),
                       ("model.diffusion.bias", "F32", (16,))]
    doc: Dict[str, Any] = {"__metadata__": {"format": "pt", "generator": "tuan-mediaengine"}}
    blob = bytearray()
    for name, dtype, shape in spec:
        n = 1
        for d in shape:
            n *= d
        nb = n * _DTYPE_BYTES.get(dtype, 1)
        doc[name] = {"dtype": dtype, "shape": list(shape),
                     "data_offsets": [len(blob), len(blob) + nb]}
        blob.extend(bytes((i * 7 + 13) % 256 for i in range(nb)))
    raw = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    raw += b" " * ((4 - len(raw) % 4) % 4)
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(struct.pack("<Q", len(raw)) + raw + bytes(blob))
    return str(p)


class WeightRegistry:
    """多文件权重清单登记 (给 ModelManager 用)。"""
    def __init__(self) -> None:
        self._by_path: Dict[str, WeightManifest] = {}
        self._alias: Dict[str, str] = {}

    def register(self, path: str | Path, alias: str = "") -> WeightManifest:
        m = parse_safetensors_header(path)
        self._by_path[m.path] = m
        if alias:
            self._alias[alias] = m.path
        return m

    def get(self, alias: str) -> Optional[WeightManifest]:
        p = self._alias.get(alias)
        return self._by_path.get(p) if p else None

    def list(self) -> List[Dict[str, Any]]:
        return [{"path": m.path, "alias": a, "tensors": m.tensor_count,
                 "declared_bytes": m.declared_bytes, "sha256_head": m.sha256_head}
                for a, p in self._alias.items() for m in [self._by_path[p]]
                ] + [{"path": m.path, "alias": "", "tensors": m.tensor_count,
                      "declared_bytes": m.declared_bytes, "sha256_head": m.sha256_head}
                     for p, m in self._by_path.items()
                     if p not in set(self._alias.values())]

    def stats(self) -> Dict[str, Any]:
        return {"files": len(self._by_path), "aliases": len(self._alias),
                "tensors": sum(m.tensor_count for m in self._by_path.values()),
                "declared_bytes": sum(m.declared_bytes for m in self._by_path.values())}
