# -*- coding: utf-8 -*-
"""依赖无关的 ``.safetensors`` 读取器 —— 不依赖 ``safetensors`` 包。

为什么要自己读: ``safetensors`` 是一个**零依赖、无安全执行**的纯格式 (u64 LE
header 长度 + JSON header + 原始字节块), 读它根本不需要那个包 —— 而 ``safetensors``
PyPI 包还引入了 ``huggingface_hub`` 等重依赖, 首次导入可达数十秒 (与 torch/
transformers 同罪, 见 ``model_management.status()`` 的刻意不导入策略)。

本模块提供:

  * :func:`load_safetensors` —— 解析 ``.safetensors`` 文件, 返回
    ``(header: dict, data: bytes)``, 不做张量物化;
  * :func:`read_tensor` / :func:`load_tensors` —— 按需把指定张量转成 numpy
    (零拷贝视图, 仅 dtype 转换时复制);
  * :func:`tensor_bytes` —— 单个张量裸字节 (供 torch 从 buffer 加载)。

格式 (safetensors spec 1.0):

  .. code-block:: text

      [0:8)    u64 little-endian: header 长度 (不含这 8 字节)
      [8:8+N)  header: UTF-8 JSON
               {"tensor_name": {"dtype": "F32", "shape": [..],
                                "data_offsets": [begin, end]}}
      [8+N:)   data: 原始字节块, data_offsets 是相对此段起点的偏移

安全: 只读文件头/索引, 对 header 大小、偏移越界、非法 dtype 做显式校验,
失败一律抛 :class:`SafetensorsError` (fail-closed), 绝不盲读。

诚实边界: 只读, 不写; 不解析分片 (``model.safetensors.index.json``), 那是
模型清单层的事。dtype 支持 F32/F16/BF16/F64/I64/I32/U8/U32 (numpy 原生)。
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .model_management import LocalBackendError, require_numpy

__all__ = [
    "SafetensorsError",
    "DTYPE_TO_NP",
    "load_safetensors",
    "read_tensor",
    "load_tensors",
    "tensor_bytes",
    "inspect_safetensors",
]

#: safetensors dtype 名 → numpy dtype。
DTYPE_TO_NP = {
    "F64": "float64",
    "F32": "float32",
    "F16": "float16",
    "BF16": "float16",      # numpy 无 bfloat16, 以 fp16 承载 (精度降级, 诚实记录)
    "I64": "int64",
    "I32": "int32",
    "I16": "int16",
    "I8": "int8",
    "U8": "uint8",
    "U32": "uint32",
    "U64": "uint64",
}


class SafetensorsError(LocalBackendError):
    """safetensors 解析/校验失败 (fail-closed)。"""


def _u64le(buf: bytes, off: int) -> int:
    return int(struct.unpack_from("<Q", buf, off)[0])


def _parse_header(buf: bytes, data_len: int) -> Dict[str, Any]:
    """解析 header 段 (UTF-8 JSON), 返回 ``{tensor_name: info}``。

    ``data_len`` 是紧随其后的 data 段字节数 —— ``data_offsets`` 是相对 data
    段起点的偏移, 必须用它 (而非 header 长度) 校验越界。全部合法才返回。
    """
    try:
        header = json.loads(buf.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise SafetensorsError(f"header 不是合法 UTF-8 JSON: {exc}") from exc
    if not isinstance(header, dict):
        raise SafetensorsError("header 不是 JSON 对象")
    for name, info in header.items():
        if name == "__metadata__":
            continue
        if not isinstance(info, dict):
            raise SafetensorsError(f"张量 {name!r} 的元数据不是对象")
        dtype = info.get("dtype")
        if dtype not in DTYPE_TO_NP:
            raise SafetensorsError(f"张量 {name!r} dtype 不支持: {dtype!r}")
        shape = info.get("shape")
        if not isinstance(shape, list) or any(not isinstance(s, int) or s < 0 for s in shape):
            raise SafetensorsError(f"张量 {name!r} shape 非法: {shape!r}")
        offsets = info.get("data_offsets")
        if not (isinstance(offsets, list) and len(offsets) == 2
                and all(isinstance(o, int) and o >= 0 for o in offsets)):
            raise SafetensorsError(f"张量 {name!r} data_offsets 非法: {offsets!r}")
        begin, end = offsets
        if begin > end or end > data_len:
            raise SafetensorsError(
                f"张量 {name!r} 偏移越界: [{begin}, {end}] > {data_len}")
    return header


def load_safetensors(path: str | Path) -> Tuple[Dict[str, Any], bytes]:
    """读取 ``.safetensors`` 文件, 返回 ``(header, data)``。

    ``data`` 是原始字节块 (零拷贝), ``header`` 为解析后的索引。不做张量物化,
    调用方可按需 :func:`read_tensor`。
    """
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise SafetensorsError(f"读取 {p} 失败: {exc}") from exc
    if len(raw) < 8:
        raise SafetensorsError(f"{p} 太短 (<8 字节), 不是合法 safetensors")
    hlen = _u64le(raw, 0)
    if hlen > len(raw) - 8:
        raise SafetensorsError(f"{p} header 长度越界: {hlen} > {len(raw) - 8}")
    header = _parse_header(raw[8:8 + hlen], len(raw) - 8 - hlen)
    data = raw[8 + hlen:]
    return header, data


def read_tensor(header: Dict[str, Any], data: bytes,
                name: str) -> Any:
    """按名字读单个张量为 numpy 数组 (零拷贝视图, 仅 dtype 转换时复制)。"""
    np = require_numpy()
    info = header.get(name)
    if info is None:
        raise SafetensorsError(f"张量 {name!r} 不在 header 中")
    begin, end = info["data_offsets"]
    shape = tuple(int(s) for s in info["shape"])
    dtype = np.dtype(DTYPE_TO_NP[info["dtype"]])
    nbytes = end - begin
    if nbytes != int(np.prod(shape)) * dtype.itemsize:
        raise SafetensorsError(
            f"张量 {name!r} 字节数不符: {nbytes} != "
            f"{np.prod(shape)} x {dtype.itemsize}")
    view = np.frombuffer(data, dtype=dtype, count=nbytes // dtype.itemsize,
                         offset=begin)
    return view.reshape(shape)


def load_tensors(header: Dict[str, Any], data: bytes,
                 names: Optional[list[str]] = None) -> Dict[str, Any]:
    """按名字列表读多个张量; ``names=None`` 读全部 (跳过 __metadata__)。"""
    out: Dict[str, Any] = {}
    targets = names if names is not None else [
        n for n in header if n != "__metadata__"]
    for name in targets:
        if name in header:
            out[name] = read_tensor(header, data, name)
    return out


def tensor_bytes(header: Dict[str, Any], data: bytes, name: str) -> bytes:
    """返回单个张量的裸字节切片 (供 torch 从 buffer 加载, 避免 numpy 往返)。"""
    info = header.get(name)
    if info is None:
        raise SafetensorsError(f"张量 {name!r} 不在 header 中")
    begin, end = info["data_offsets"]
    return data[begin:end]


def inspect_safetensors(path: str | Path, *,
                        sample_names: int = 5) -> Dict[str, Any]:
    """做一次**不物化张量**的格式层体检, 返回轻量摘要。

    这是读取器面向用户的真实暴露面 (不污染 :func:`onnx_backend.discover_models`
    的可加载清单 —— 单文件 ``.safetensors`` 无法自证架构, 硬塞进清单只会产出
    后端加载不了的假阳性条目, 违背 fail-closed)。用途: 让用户确认文件可读、
    看张量计数/占用/前几个张量名, 为后续架构解析 (需真实权重验证) 提供输入。

    ``sample_names`` 限制头部列出的张量名数量 (默认 5, 0 则不列)。
    """
    p = Path(path)
    header, data = load_safetensors(p)
    names = [n for n in header if n != "__metadata__"]
    nbytes = len(data)
    per_dtype: Dict[str, int] = {}
    for name, info in header.items():
        if name == "__metadata__" or not isinstance(info, dict):
            continue
        dt = str(info.get("dtype") or "")
        per_dtype[dt] = per_dtype.get(dt, 0) + 1
    return {
        "path": str(p),
        "ok": True,
        "tensor_count": len(names),
        "data_bytes": nbytes,
        "data_mb": round(nbytes / 1048576.0, 2),
        "dtypes": dict(sorted(per_dtype.items())),
        "names": names[: max(0, sample_names)],
        "has_metadata": "__metadata__" in header,
    }
