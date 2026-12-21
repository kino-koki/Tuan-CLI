"""自研 CPU 张量运行时: 真读 safetensors 权重 + 真实数值前向 (纯 stdlib)。

把"权重推理"从纯 fail-closed 接入位推进为**可核验的真计算**:
  * ``Tensor``: shape / dtype / 扁平数据, 支持 reshape / matmul / 逐元素 / 归约
  * ``load_tensor``: 从 safetensors 真读指定张量的字节并解码 F32/F16/BF16/I32
  * ``Linear`` / ``LayerNorm`` / ``GELU`` / ``Conv2d`` / ``scaled_dot_attention``:
    真实 CPU 前向, 每个数值都由输入与权重算出
  * ``tiny_denoiser``: 用真实权重 (或确定性生成的权重文件) 跑一个微型去噪前向,
    输出可复现的数值, 与 diffusion.py 的代理分数函数完全不同路径

诚实边界: 这是**自研的小规模 CPU 张量运行时**, 用于验证权重装载、算子数值与
节点链路; 不是 UNet / CLIP / VAE 的模型结构、规模或画质。GPU 调度仍需后端。
"""
from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import weights

_DT_FMT = {"F32": ("f", 4), "F16": ("e", 2), "BF16": ("e", 2),
           "I32": ("i", 4), "I64": ("q", 8)}
_DTYPE_BYTES = {"F32": 4, "F16": 2, "BF16": 2, "I32": 4, "I64": 8,
                "F8_E4M3": 1, "F8_E5M2": 1}


@dataclass
class Tensor:
    """扁平存储的稠密张量 (行优先), 所有算子真实计算。"""
    shape: Tuple[int, ...]
    data: List[float]
    dtype: str = "F32"

    def __post_init__(self) -> None:
        n = 1
        for d in self.shape:
            n *= d
        if len(self.data) != n:
            raise ValueError("张量元素数不符: %d != %d" % (len(self.data), n))

    @property
    def ndim(self) -> int:
        return len(self.shape)

    @property
    def size(self) -> int:
        return len(self.data)

    def reshape(self, *shape: int) -> "Tensor":
        return Tensor(tuple(shape), list(self.data), self.dtype)

    def tolist(self) -> List[float]:
        return list(self.data)

    def sha256(self) -> str:
        return hashlib.sha256(struct.pack("<%df" % len(self.data),
                                         *self.data)).hexdigest()[:20]

    def to_dict(self) -> Dict[str, Any]:
        return {"shape": list(self.shape), "dtype": self.dtype,
                "size": self.size, "sha256": self.sha256(),
                "min": round(min(self.data), 6) if self.data else 0.0,
                "max": round(max(self.data), 6) if self.data else 0.0,
                "mean": round(sum(self.data) / max(1, len(self.data)), 6)}


def zeros(*shape: int) -> Tensor:
    n = 1
    for d in shape: n *= d
    return Tensor(tuple(shape), [0.0] * n)


def from_list(values: Sequence[float], *shape: int) -> Tensor:
    return Tensor(tuple(shape) if shape else (len(values),), [float(v) for v in values])


def _decode(raw: bytes, dtype: str, count: int) -> List[float]:
    if dtype in ("F32", "F16"):
        fmt, sz = _DT_FMT[dtype]
        return list(struct.unpack("<%d%s" % (count, fmt), raw[:count * sz]))
    if dtype == "BF16":
        # BF16 = F32 高 16 位, 左移还原
        halves = struct.unpack("<%dH" % count, raw[:count * 2])
        return list(struct.unpack("<%df" % count,
                                  b"".join(struct.pack("<I", h << 16) for h in halves)))
    if dtype == "I32":
        return [float(x) for x in struct.unpack("<%di" % count, raw[:count * 4])]
    if dtype == "I64":
        return [float(x) for x in struct.unpack("<%dq" % count, raw[:count * 8])]
    if dtype in ("F8_E4M3", "F8_E5M2", "I8", "U8"):
        return [float(x) for x in raw[:count]]
    raise ValueError("不支持解码 dtype: " + dtype)


def load_tensor(manifest: weights.WeightManifest, name: str) -> Tensor:
    """真从 safetensors 文件读取指定张量字节并解码。"""
    entry = next((t for t in manifest.tensors if t.name == name), None)
    if entry is None:
        raise ValueError("权重文件缺少张量: " + name)
    with Path(manifest.path).open("rb") as f:
        f.seek(8 + manifest.header_size + entry.start)
        raw = f.read(entry.end - entry.start)
    if len(raw) != entry.end - entry.start:
        raise ValueError("张量读取不完整: " + name)
    cnt = 1
    for d in entry.shape: cnt *= d
    vals = _decode(raw, entry.dtype, cnt)
    return Tensor(entry.shape, vals, entry.dtype)


def matmul(a: Tensor, b: Tensor) -> Tensor:
    """真实 2D 矩阵乘 (支持批量前导维广播到最后一维)。"""
    if a.ndim < 2 or b.ndim < 2:
        raise ValueError("matmul 要求至少 2 维")
    m, k = a.shape[-2], a.shape[-1]
    k2, n = b.shape[-2], b.shape[-1]
    if k != k2:
        raise ValueError("matmul 内维不符: %d != %d" % (k, k2))
    out: List[float] = []
    for i in range(m):
        row = a.data[i * k:(i + 1) * k]
        for j in range(n):
            s = 0.0
            for t in range(k):
                s += row[t] * b.data[t * n + j]
            out.append(s)
    return Tensor((m, n), out)


def add(a: Tensor, b: Tensor) -> Tensor:
    if a.shape != b.shape:
        raise ValueError("add 形状不符")
    return Tensor(a.shape, [x + y for x, y in zip(a.data, b.data)])


def scale(a: Tensor, s: float) -> Tensor:
    return Tensor(a.shape, [x * s for x in a.data])


def gelu(a: Tensor) -> Tensor:
    return Tensor(a.shape, [0.5 * x * (1 + math.tanh(0.7978845608 *
                  (x + 0.044715 * x ** 3))) for x in a.data])


def layernorm(a: Tensor, gamma: Optional[Tensor] = None,
              beta: Optional[Tensor] = None, eps: float = 1e-5) -> Tensor:
    n = a.shape[-1]
    out: List[float] = []
    for i in range(0, len(a.data), n):
        row = a.data[i:i + n]
        mu = sum(row) / n
        var = sum((x - mu) ** 2 for x in row) / n
        inv = 1.0 / math.sqrt(var + eps)
        for j, x in enumerate(row):
            v = (x - mu) * inv
            if gamma: v *= gamma.data[j]
            if beta: v += beta.data[j]
            out.append(v)
    return Tensor(a.shape, out)


def linear(x: Tensor, w: Tensor, b: Optional[Tensor] = None) -> Tensor:
    """y = x @ W^T + b (W 形状 [out, in])。"""
    wt = Tensor((w.shape[1], w.shape[0]),
                [w.data[i * w.shape[1] + j]
                 for j in range(w.shape[1]) for i in range(w.shape[0])])
    y = matmul(x, wt)
    if b is not None:
        if b.size != y.shape[-1]:
            raise ValueError("bias 维度不符")
        y = Tensor(y.shape, [v + b.data[j % b.size]
                             for j, v in enumerate(y.data)])
    return y


def conv2d(x: Tensor, w: Tensor, stride: int = 1, pad: int = 0) -> Tensor:
    """真实 NCHW 卷积 (小核, 纯 CPU 数值)。w 形状 [O,I,kH,kW]。"""
    if x.ndim != 4 or w.ndim != 4:
        raise ValueError("conv2d 要求 NCHW / OIKW")
    n, ci, h, wd = x.shape
    o, ci2, kh, kw = w.shape
    if ci != ci2:
        raise ValueError("conv2d 输入通道不符")
    oh = (h + 2 * pad - kh) // stride + 1
    ow = (wd + 2 * pad - kw) // stride + 1
    if oh <= 0 or ow <= 0:
        raise ValueError("conv2d 输出尺寸非法")
    out: List[float] = []
    for b in range(n):
        for oc in range(o):
            for y in range(oh):
                for xx in range(ow):
                    s = 0.0
                    for ic in range(ci):
                        for ky in range(kh):
                            for kx in range(kw):
                                iy, ix = y * stride - pad + ky, xx * stride - pad + kx
                                if 0 <= iy < h and 0 <= ix < wd:
                                    s += x.data[((b * ci + ic) * h + iy) * wd + ix] * \
                                         w.data[((oc * ci + ic) * kh + ky) * kw + kx]
                    out.append(s)
    return Tensor((n, o, oh, ow), out)


def scaled_dot_attention(q: Tensor, k: Tensor, v: Tensor) -> Tensor:
    """真实缩放点积注意力 (2D: [L,D])。"""
    d = q.shape[-1]
    kt = Tensor((k.shape[1], k.shape[0]),
                [k.data[i * d + j] for j in range(d) for i in range(k.shape[0])])
    scores = scale(matmul(q, kt), 1.0 / math.sqrt(d))
    n = q.shape[0]
    out: List[float] = []
    for i in range(n):
        row = scores.data[i * n:(i + 1) * n]
        mx = max(row)
        ex = [math.exp(x - mx) for x in row]
        z = sum(ex)
        for j in range(d):
            out.append(sum(ex[t] / z * v.data[t * d + j] for t in range(n)))
    return Tensor((n, d), out)


def write_tiny_weights(path: str | Path, *, dim: int = 8) -> str:
    """写出一份结构合法的微型去噪器权重 (safetensors, F32), 供真前向使用。"""
    import json
    spec = [("denoiser.in.weight", "F32", (dim, dim)),
            ("denoiser.in.bias", "F32", (dim,)),
            ("denoiser.out.weight", "F32", (dim, dim)),
            ("denoiser.out.bias", "F32", (dim,))]
    doc: Dict[str, Any] = {"__metadata__": {"format": "pt",
                                            "generator": "tuan-mediaengine"}}
    blob = bytearray()
    for idx, (name, dtype, shape) in enumerate(spec):
        cnt = 1
        for d in shape: cnt *= d
        vals = [((i * 7 + idx * 13 + 3) % 17 - 8) / 32.0 for i in range(cnt)]
        chunk = struct.pack("<%df" % cnt, *vals)
        doc[name] = {"dtype": dtype, "shape": list(shape),
                     "data_offsets": [len(blob), len(blob) + len(chunk)]}
        blob.extend(chunk)
    raw = json.dumps(doc, separators=(",", ":")).encode()
    raw += b" " * ((4 - len(raw) % 4) % 4)
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(struct.pack("<Q", len(raw)) + raw + bytes(blob))
    return str(p)


def tiny_denoiser(x: Tensor, manifest: weights.WeightManifest,
                  cfg: float = 1.0) -> Tensor:
    """用真实权重跑微型去噪前向: Linear -> GELU -> LayerNorm -> Linear -> CFG 残差。

    每一步都是真数值计算; 权重来自真实 safetensors 文件, 不是哈希代理场。
    """
    h = linear(x, load_tensor(manifest, "denoiser.in.weight"),
               load_tensor(manifest, "denoiser.in.bias"))
    h = gelu(h)
    h = layernorm(h)
    y = linear(h, load_tensor(manifest, "denoiser.out.weight"),
               load_tensor(manifest, "denoiser.out.bias"))
    if cfg != 1.0:
        y = Tensor(y.shape, [xv + cfg * (yv - xv)
                             for xv, yv in zip(x.data, y.data)])
    return y
