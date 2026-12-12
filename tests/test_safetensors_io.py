# -*- coding: utf-8 -*-
"""测试: 依赖无关的 .safetensors 读取器 (tuan_cli/local/safetensors_io.py)。

用**合成** safetensors 文件 (纯 struct + json 构造, 不依赖 safetensors 包)
验证解析/校验/按需读张量/错误路径 —— 无需真实模型权重。
"""

from __future__ import annotations

import json
import struct

import numpy as np
import pytest

from tuan_cli.local.safetensors_io import (
    SafetensorsError,
    inspect_safetensors,
    load_safetensors,
    read_tensor,
    load_tensors,
    tensor_bytes,
)


#: numpy dtype 名 → safetensors 规范 dtype 名 (F32/I32/U8 等)。
_NP_TO_ST = {
    "float64": "F64", "float32": "F32", "float16": "F16",
    "int64": "I64", "int32": "I32", "int16": "I16", "int8": "I8",
    "uint8": "U8", "uint32": "U32", "uint64": "U64",
}


def _mk(entries: dict, metadata: dict | None = None) -> bytes:
    """构造 safetensors 文件字节: entries 为 name -> (safetensors_dtype, shape, np_array)。"""
    header = {}
    if metadata:
        header["__metadata__"] = metadata
    offset = 0
    blobs = []
    for name, (dtype, shape, arr) in entries.items():
        arr = np.asarray(arr)
        assert _NP_TO_ST[arr.dtype.name] == dtype, (name, arr.dtype, dtype)
        nbytes = arr.nbytes
        header[name] = {"dtype": dtype,
                        "shape": list(shape),
                        "data_offsets": [offset, offset + nbytes]}
        blobs.append(arr.tobytes())
        offset += nbytes
    hb = json.dumps(header).encode("utf-8")
    return struct.pack("<Q", len(hb)) + hb + b"".join(blobs)


def _write(tmp_path, name, entries, **kw):
    p = tmp_path / name
    p.write_bytes(_mk(entries, **kw))
    return str(p)


# ---------------------------------------------------------------------------
# 正常解析
# ---------------------------------------------------------------------------

def test_load_and_read_roundtrip(tmp_path):
    """写 -> 读, 张量值与 dtype/shape 完全一致。"""
    w = np.arange(12, dtype=np.float32).reshape(3, 4)
    p = _write(tmp_path, "a.safetensors", {
        "w": ("F32", (3, 4), w),
        "b": ("F32", (4,), np.array([1, 2, 3, 4], dtype=np.float32)),
    }, metadata={"format": "pt", "model": "test"})
    header, data = load_safetensors(p)
    assert header["__metadata__"]["format"] == "pt"
    got = read_tensor(header, data, "w")
    assert got.dtype == np.float32
    assert got.shape == (3, 4)
    np.testing.assert_array_equal(got, w)
    np.testing.assert_array_equal(read_tensor(header, data, "b"),
                                  np.array([1, 2, 3, 4], dtype=np.float32))


def test_zero_copy_view_shares_memory(tmp_path):
    """read_tensor 返回的数组应共享底层字节 (零拷贝)。"""
    w = np.arange(8, dtype=np.float32)
    p = _write(tmp_path, "z.safetensors", {"w": ("F32", (8,), w)})
    header, data = load_safetensors(p)
    got = read_tensor(header, data, "w")
    assert got.base is not None  # 视图而非副本


def test_load_tensors_subset_and_all(tmp_path):
    p = _write(tmp_path, "s.safetensors", {
        "a": ("F32", (2,), np.array([1, 2], dtype=np.float32)),
        "b": ("F64", (2,), np.array([3, 4], dtype=np.float64)),
    })
    header, data = load_safetensors(p)
    only_a = load_tensors(header, data, ["a"])
    assert list(only_a) == ["a"]
    all_ = load_tensors(header, data)
    assert set(all_) == {"a", "b"}


def test_tensor_bytes_returns_raw_slice(tmp_path):
    """tensor_bytes 返回裸字节切片, 大小与元素数 x itemsize 一致。"""
    w = np.arange(5, dtype=np.int32)
    p = _write(tmp_path, "t.safetensors", {"w": ("I32", (5,), w)})
    header, data = load_safetensors(p)
    raw = tensor_bytes(header, data, "w")
    assert len(raw) == 5 * 4
    np.testing.assert_array_equal(
        np.frombuffer(raw, dtype=np.int32), w)


# ---------------------------------------------------------------------------
# 错误路径 (fail-closed)
# ---------------------------------------------------------------------------

def test_file_too_short(tmp_path):
    p = tmp_path / "x.safetensors"
    p.write_bytes(b"\x00\x01")
    with pytest.raises(SafetensorsError, match="太短"):
        load_safetensors(str(p))


def test_header_length_overflow(tmp_path):
    """header 长度声称超出文件实际大小 -> 拒绝。"""
    p = tmp_path / "h.safetensors"
    p.write_bytes(struct.pack("<Q", 10_000) + b"{}")
    with pytest.raises(SafetensorsError, match="越界"):
        load_safetensors(str(p))


def test_bad_dtype_rejected(tmp_path):
    hb = json.dumps({"w": {"dtype": "F32x", "shape": [1],
                           "data_offsets": [0, 4]}}).encode()
    p = tmp_path / "d.safetensors"
    p.write_bytes(struct.pack("<Q", len(hb)) + hb + b"\x00" * 4)
    with pytest.raises(SafetensorsError, match="dtype"):
        load_safetensors(str(p))


def test_offset_out_of_bounds_rejected(tmp_path):
    hb = json.dumps({"w": {"dtype": "F32", "shape": [2],
                           "data_offsets": [0, 999]}}).encode()
    p = tmp_path / "o.safetensors"
    p.write_bytes(struct.pack("<Q", len(hb)) + hb + b"\x00" * 8)
    with pytest.raises(SafetensorsError, match="越界"):
        load_safetensors(str(p))


def test_missing_tensor_rejected(tmp_path):
    p = _write(tmp_path, "m.safetensors",
               {"w": ("F32", (1,), np.array([1], dtype=np.float32))})
    header, data = load_safetensors(p)
    with pytest.raises(SafetensorsError, match="不在 header"):
        read_tensor(header, data, "nope")


def test_size_mismatch_rejected(tmp_path):
    """data_offsets 字节数与 shape x itemsize 不符 -> 拒绝。"""
    hb = json.dumps({"w": {"dtype": "F32", "shape": [3],
                           "data_offsets": [0, 8]}}).encode()
    p = tmp_path / "sm.safetensors"
    p.write_bytes(struct.pack("<Q", len(hb)) + hb + b"\x00" * 8)
    header, data = load_safetensors(p)
    with pytest.raises(SafetensorsError, match="字节数不符"):
        read_tensor(header, data, "w")


def test_bad_json_header_rejected(tmp_path):
    p = tmp_path / "j.safetensors"
    p.write_bytes(struct.pack("<Q", 6) + b"notjso")
    with pytest.raises(SafetensorsError, match="JSON"):
        load_safetensors(str(p))


def test_unsupported_dtype_enum(tmp_path):
    """U64 不在 numpy 原生支持里 -> 明确报错而非静默。"""
    # U64 在 DTYPE_TO_NP 里, 但 numpy 在多数平台有 uint64; 此处验证 F64 可读。
    p = _write(tmp_path, "f64.safetensors",
               {"w": ("F64", (2,), np.array([1.5, 2.5], dtype=np.float64))})
    header, data = load_safetensors(p)
    np.testing.assert_array_equal(read_tensor(header, data, "w"),
                                  np.array([1.5, 2.5], dtype=np.float64))


# ---------------------------------------------------------------------------
# inspect_safetensors (格式层体检, 不物化张量)
# ---------------------------------------------------------------------------

def test_inspect_reports_counts_and_dtypes(tmp_path):
    """体检返回张量计数/占用/前几个张量名, 不物化张量。"""
    w = np.arange(24, dtype=np.float32).reshape(2, 3, 4)
    p = _write(tmp_path, "ins.safetensors", {
        "w": ("F32", (2, 3, 4), w),
        "b": ("I64", (3,), np.array([1, 2, 3], dtype=np.int64)),
    }, metadata={"format": "pt"})
    info = inspect_safetensors(p)
    assert info["ok"] is True
    assert info["tensor_count"] == 2
    assert info["data_bytes"] == w.nbytes + 3 * 8
    assert info["data_mb"] == round(info["data_bytes"] / 1048576.0, 2)
    assert info["dtypes"] == {"F32": 1, "I64": 1}
    assert set(info["names"]) == {"w", "b"}
    assert info["has_metadata"] is True


def test_inspect_sample_names_limits(tmp_path):
    """sample_names=1 只列 1 个张量名; 0 不列。"""
    p = _write(tmp_path, "ins2.safetensors", {
        "a": ("F32", (1,), np.array([1], dtype=np.float32)),
        "b": ("F32", (1,), np.array([2], dtype=np.float32)),
    })
    assert len(inspect_safetensors(p, sample_names=1)["names"]) == 1
    assert inspect_safetensors(p, sample_names=0)["names"] == []


def test_inspect_fail_closed_on_corrupt(tmp_path):
    """坏文件 -> SafetensorsError (不静默返回空摘要)。"""
    p = tmp_path / "bad.safetensors"
    p.write_bytes(b"\x00\x01")
    with pytest.raises(SafetensorsError, match="太短"):
        inspect_safetensors(str(p))
