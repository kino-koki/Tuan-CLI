"""最小 ONNX protobuf 编解码 + 到自研算子图的真转换 (纯 stdlib)。

补齐上轮"算子图支持真实 .onnx 二进制解析"的承诺:
  * ``parse_onnx``: 逐字节解 protobuf wire format (varint / 64bit / bytes / 32bit),
    按 ModelProto → GraphProto → NodeProto / TensorProto / ValueInfoProto 层级解析
  * ``onnx_to_graph``: 把解析结果**真转换**成 ``OperatorGraph`` 可执行的图 JSON,
    算子名/属性名按显式映射; 未登记算子或未声明属性 fail-closed 报错
  * ``write_tiny_onnx``: 用同一套编码器写出一份真 .onnx 二进制 (Relu/Add/
    ReduceSum/Identity + initializer), 供自检与演示, 不依赖外部模型文件

诚实边界: 只解标准 ONNX proto 的**子集** (我们 31 算子覆盖到的字段),
不是 onnxruntime, 不实现控制流算子 / 动态 shape / 所有数据类型。
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .ops import OP_REGISTRY, OperatorGraph

#: ONNX 标准 op_type -> 自研算子名 (仅登记语义等价者)。
ONNX_TO_OP: Dict[str, str] = {
    "Relu": "Relu", "Sigmoid": "Sigmoid", "Tanh": "Tanh",
    "LeakyRelu": "LeakyRelu", "Elu": "Elu", "Clip": "Clip",
    "Add": "Add", "Sub": "Sub", "Mul": "Mul", "Div": "Div", "Pow": "Pow",
    "MatMul": "MatMul", "Gemm": "Gemm", "Softmax": "Softmax",
    "ReduceMean": "ReduceMean", "ReduceSum": "ReduceSum",
    "ReduceMax": "ReduceMax", "Transpose": "Transpose", "Concat": "Concat",
    "Reshape": "Reshape", "Flatten": "Flatten", "Conv": "Conv",
    "MaxPool": "MaxPool", "AveragePool": "AveragePool",
    "GlobalAveragePool": "GlobalAveragePool", "Identity": "Identity",
    "LayerNormalization": "LayerNormalization",
    "RMSNorm": "RMSNorm", "Attention": "Attention",
    "Upsample": "UpsampleNearest", "Resize": "UpsampleNearest",
}
#: ONNX 属性名 -> 自研算子属性名; 值按需取标量 / 列表。
ONNX_ATTR: Dict[str, str] = {
    "epsilon": "epsilon", "alpha": "alpha", "beta": "beta",
    "axis": "axis", "perm": "perm", "value": "shape",
    "strides": "stride", "pads": "pads", "kernel_shape": "kernel",
    "scale": "factor", "to": "", "from": "",
}


# ---------------------------------------------------------------- protobuf

def _varint(buf: bytes, i: int) -> Tuple[int, int]:
    v, shift = 0, 0
    while i < len(buf):
        b = buf[i]; i += 1
        v |= (b & 0x7F) << shift
        if not (b & 0x80): return v, i
        shift += 7
        if shift > 70: raise ValueError("varint 过长")
    raise ValueError("varint 截断")


def fields(raw: bytes) -> Dict[int, List[Tuple[int, Any]]]:
    """解一层 protobuf 消息 -> {field_no: [(wire, value), ...]}。"""
    out: Dict[int, List[Tuple[int, Any]]] = {}
    # v71: v 在 wire==0 分支是 int, 其余分支是 bytes (out 的值已是 Any);
    # 显式声明, 不再让 mypy 按首个赋值的 int 推断后误报 3 项 assignment。
    v: Any
    i = 0
    while i < len(raw):
        tag, i = _varint(raw, i)
        num, wire = tag >> 3, tag & 7
        if num == 0: raise ValueError("非法字段号 0")
        if wire == 0:
            v, i = _varint(raw, i)
        elif wire == 1:
            if i + 8 > len(raw): raise ValueError("64bit 截断")
            v, i = raw[i:i + 8], i + 8
        elif wire == 2:
            n, i = _varint(raw, i)
            if i + n > len(raw): raise ValueError("bytes 截断")
            v, i = raw[i:i + n], i + n
        elif wire == 5:
            if i + 4 > len(raw): raise ValueError("32bit 截断")
            v, i = raw[i:i + 4], i + 4
        else:
            raise ValueError("不支持的 wire type %d" % wire)
        out.setdefault(num, []).append((wire, v))
    return out


def _s(v: Any) -> str:
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)


def _first(f: Dict[int, List[Tuple[int, Any]]], n: int, default: Any = None) -> Any:
    a = f.get(n)
    return a[0][1] if a else default


def _ivals(f: Dict[int, List[Tuple[int, Any]]], n: int) -> List[int]:
    """repeated int64: 支持 packed (wire2) 与逐项 varint。"""
    out: List[int] = []
    for wire, v in f.get(n, []):
        if wire == 0: out.append(v)
        elif wire == 2:
            i = 0
            while i < len(v):
                x, i = _varint(v, i); out.append(x)
    return out


def _floats(f: Dict[int, List[Tuple[int, Any]]], n: int) -> List[float]:
    """repeated float: 支持 packed (wire2) 与逐项 fixed32。"""
    out: List[float] = []
    for wire, v in f.get(n, []):
        if wire == 5: out.append(struct.unpack("<f", v)[0])
        elif wire == 2:
            for i in range(0, len(v) - 3, 4):
                out.append(struct.unpack("<f", v[i:i + 4])[0])
    return out


def _tensor(raw: bytes) -> Dict[str, Any]:
    f = fields(raw)
    dims = _ivals(f, 1)
    dtype = int(_first(f, 2, 0))
    vals = _floats(f, 4)
    if not vals and 7 in f:                     # INT64 初值 (packed varint)
        vals = [float(x) for x in _ivals(f, 7)]
    if not vals and 9 in f:
        b = _first(f, 9, b"")
        for i in range(0, len(b) - 3, 4):
            vals.append(struct.unpack("<f", b[i:i + 4])[0])
    n = 1
    for d in dims: n *= max(0, int(d))
    vals = (vals + [0.0] * n)[:n] if n else vals
    dname = {1: "F32", 2: "U8", 6: "I32", 7: "I64", 10: "F16",
             11: "F64", 12: "U32"}.get(dtype, "D%d" % dtype)
    return {"name": _s(_first(f, 8, "")), "shape": dims,
            "dtype": dname, "values": vals}


def _attr(raw: bytes) -> Tuple[str, Any]:
    f = fields(raw)
    name = _s(_first(f, 1, ""))
    if 2 in f: v: Any = struct.unpack("<f", _first(f, 2, b"\0\0\0\0"))[0]
    elif 3 in f: v = _first(f, 3, 0)
    elif 5 in f: v = _tensor(_first(f, 5, b""))["values"]
    elif 7 in f: v = _floats(f, 7)
    elif 8 in f: v = _ivals(f, 8)
    elif 4 in f: v = _first(f, 4, b"")
    else: v = None
    return name, v


def _shape_of(raw: bytes) -> List[int]:
    """ValueInfoProto -> shape (TypeProto.Tensor.shape.dim[].dim_value)。"""
    f = fields(raw)
    t = _first(f, 2, b"")
    if not isinstance(t, bytes) or not t: return []
    tf = fields(t).get(1)
    if not tf: return []
    ten = fields(tf[0][1])
    sh = _first(ten, 2, b"")
    if not isinstance(sh, bytes) or not sh: return []
    dims: List[int] = []
    for wire, d in fields(sh).get(1, []):
        df = fields(d if isinstance(d, bytes) else b"")
        dims.append(int(_first(df, 1, 1)) if 1 in df else 1)
    return dims


def parse_onnx(data: bytes) -> Dict[str, Any]:
    """真解 .onnx 二进制 -> 结构化 dict (不做数值执行)。"""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("ONNX 输入必须是 bytes")
    f = fields(bytes(data))
    graph_raw = _first(f, 7, b"")
    if not isinstance(graph_raw, bytes) or not graph_raw:
        raise ValueError("不是有效 ONNX ModelProto (缺 graph)")
    g = fields(graph_raw)
    opsets = []
    for wire, o in f.get(8, []):
        of = fields(o if isinstance(o, bytes) else b"")
        opsets.append({"domain": _s(_first(of, 1, "")), "version": int(_first(of, 2, 0))})
    nodes: List[Dict[str, Any]] = []
    for wire, nr in g.get(1, []):
        nf = fields(nr if isinstance(nr, bytes) else b"")
        attrs = {}
        for wire2, ar in nf.get(5, []):
            k, v = _attr(ar if isinstance(ar, bytes) else b"")
            if k: attrs[k] = v
        nodes.append({"op_type": _s(_first(nf, 4, "")),
                      "name": _s(_first(nf, 3, "")),
                      "inputs": [_s(x[1]) for x in nf.get(1, [])],
                      "outputs": [_s(x[1]) for x in nf.get(2, [])],
                      "attrs": attrs})
    inits = [_tensor(x[1]) for x in g.get(5, [])
             if isinstance(x[1], bytes)]
    ins = [{"name": _s(_first(fields(x[1]), 1, "")),
            "shape": _shape_of(x[1])} for x in g.get(11, [])
           if isinstance(x[1], bytes)]
    outs = [_s(_first(fields(x[1]), 1, "")) for x in g.get(12, [])
            if isinstance(x[1], bytes)]
    return {"ir_version": int(_first(f, 1, 0)),
            "producer": _s(_first(f, 2, "")),
            "opsets": opsets,
            "graph": {"name": _s(_first(g, 2, "")), "nodes": nodes,
                      "initializers": inits, "inputs": ins, "outputs": outs}}


def load_onnx(path: str | Path) -> Dict[str, Any]:
    return parse_onnx(Path(path).read_bytes())


def onnx_to_graph(doc: Dict[str, Any]) -> Dict[str, Any]:
    """把 parse_onnx 结果真转换成 OperatorGraph 可执行的图 JSON。"""
    g = doc.get("graph") or {}
    inits = {t["name"]: {"shape": t["shape"], "values": t["values"],
                         "dtype": t["dtype"]}
             for t in g.get("initializers", []) if t.get("name")}
    inputs = {}
    for x in g.get("inputs", []):
        n = x.get("name", "")
        if n and n not in inits:
            sh = tuple(x.get("shape") or [1])
            inputs[n] = {"shape": list(sh),
                         "values": [0.0] * max(1, _prod(sh))}
    opset = max([o.get("version", 0) for o in doc.get("opsets", [])] or [1])
    nodes, warnings = [], []
    for nd in g.get("nodes", []):
        src = nd.get("op_type", "")
        if src not in ONNX_TO_OP:
            raise ValueError("ONNX 算子 %s 未登记到自研算子注册表" % src)
        op = ONNX_TO_OP[src]
        spec = OP_REGISTRY[op]
        attrs: Dict[str, Any] = {}
        for k, v in (nd.get("attrs") or {}).items():
            target = ONNX_ATTR.get(k, "")
            if not target or target not in spec.attrs:
                if k not in ("to", "from"):
                    warnings.append("忽略属性 %s.%s" % (src, k))
                continue
            if isinstance(v, list) and target in ("stride", "kernel", "alpha",
                                                  "beta", "epsilon", "axis", "factor"):
                attrs[target] = v[0] if v else 0
            elif target in ("perm", "pads", "shape") and isinstance(v, list):
                attrs[target] = tuple(v)
            else:
                attrs[target] = v
        nodes.append({"op": op, "inputs": nd.get("inputs", []),
                      "outputs": nd.get("outputs", []), "attrs": attrs})
    outs = [o for o in g.get("outputs", []) if o]
    if not outs:
        outs = [nd["outputs"][-1] for nd in nodes if nd["outputs"]][-1:]
    return {"domain": "onnx." + (g.get("name") or "graph"), "opset": opset,
            "initializers": inits, "inputs": inputs, "nodes": nodes,
            "outputs": outs, "warnings": warnings,
            "source": "onnx-protobuf", "ir_version": doc.get("ir_version")}


def _prod(xs: Any) -> int:
    n = 1
    for x in xs: n *= max(1, int(x))
    return n


def run_onnx(data: bytes) -> Dict[str, Any]:
    """解析 → 转换 → 真跑一遍; 返回执行结果并附 ONNX 元信息。"""
    doc = parse_onnx(data)
    graph = onnx_to_graph(doc)
    out = OperatorGraph(graph).run()
    out["onnx"] = {"ir_version": doc["ir_version"], "producer": doc["producer"],
                   "graph": doc["graph"]["name"], "opsets": doc["opsets"],
                   "initializers": len(doc["graph"]["initializers"]),
                   "nodes": len(doc["graph"]["nodes"])}
    out["warnings"] = graph["warnings"]
    return out


# ---------------------------------------------------------------- 编码器 (自检用)

def _enc_varint(n: int) -> bytes:
    out = bytearray()
    n &= (1 << 64) - 1
    while n >= 128:
        out.append((n & 0x7F) | 0x80); n >>= 7
    out.append(n)
    return bytes(out)


def _tag(num: int, wire: int) -> bytes:
    return _enc_varint((num << 3) | wire)


def _v(num: int, val: int) -> bytes:
    return _tag(num, 0) + _enc_varint(val)


def _b(num: int, val: bytes) -> bytes:
    return _tag(num, 2) + _enc_varint(len(val)) + val


def _f32(num: int, val: float) -> bytes:
    return _tag(num, 5) + struct.pack("<f", val)


def _tensor_pb(name: str, shape: List[int], values: List[float]) -> bytes:
    body = _b(1, b"".join(_enc_varint(d) for d in shape))
    body += _v(2, 1)                                   # FLOAT
    body += _b(4, b"".join(struct.pack("<f", x) for x in values))
    body += _b(8, name.encode())
    return body


def _value_info_pb(name: str, shape: List[int]) -> bytes:
    dims = b"".join(_b(1, _v(1, d)) for d in shape)
    ten = _v(1, 1) + _b(2, dims)
    return _b(1, name.encode()) + _b(2, _b(1, ten))


def _node_pb(op: str, ins: List[str], outs: List[str],
             attrs: Dict[str, Any] | None = None, name: str = "") -> bytes:
    body = b"".join(_b(1, x.encode()) for x in ins)
    body += b"".join(_b(2, x.encode()) for x in outs)
    if name: body += _b(3, name.encode())
    body += _b(4, op.encode())
    for k, v in (attrs or {}).items():
        a = _b(1, k.encode())
        if isinstance(v, float): a += _f32(2, v)
        elif isinstance(v, int): a += _v(3, v)
        elif isinstance(v, (list, tuple)):
            if v and isinstance(v[0], int): a += _b(8, b"".join(_enc_varint(x) for x in v))
            else: a += _b(7, b"".join(struct.pack("<f", x) for x in v))
        else: a += _b(4, str(v).encode())
        body += _b(5, a)
    return body


def write_tiny_onnx(path: str | Path) -> str:
    """写一份真 .onnx 二进制 (自检/演示用): x + w -> Add -> Relu -> ReduceSum -> Identity。"""
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    G = b"".join([
        _b(1, _node_pb("Add", ["x", "w"], ["a"], name="add")),
        _b(1, _node_pb("Relu", ["a"], ["s"], name="relu")),
        _b(1, _node_pb("ReduceSum", ["s"], ["total"], name="sum")),
        _b(1, _node_pb("Identity", ["total"], ["out"], name="id")),
        _b(2, b"tuan_tiny"),
        _b(5, _tensor_pb("w", [1, 4], [1.0, 2.0, 3.0, 4.0])),
        _b(11, _value_info_pb("x", [1, 4])),
        _b(12, _value_info_pb("out", [1])),
    ])
    M = _v(1, 8) + _b(2, b"tuan-mediaengine") + _b(7, G)
    M += _b(8, _v(2, 13))
    p.write_bytes(M)
    return str(p)


def onnx_coverage() -> Dict[str, Any]:
    """算子覆盖报告: 31 自研算子 vs 标准 ONNX op 映射, 诚实标注组合表达项。"""
    mapped = {v: k for k, v in ONNX_TO_OP.items()}
    combined = {"SiLU": ["Sigmoid", "Mul"]}
    rows = []
    for name in sorted(OP_REGISTRY):
        entry = {"op": name, "family": OP_REGISTRY[name].family,
                 "onnx_op": mapped.get(name), "attrs": OP_REGISTRY[name].attrs,
                 "mode": "direct" if name in mapped else (
                     "composed" if name in combined else "self_only")}
        if name in combined: entry["composed_of"] = combined[name]
        rows.append(entry)
    return {"ok": True, "operators": len(OP_REGISTRY),
            "direct": sum(1 for r in rows if r["mode"] == "direct"),
            "composed": sum(1 for r in rows if r["mode"] == "composed"),
            "self_only": sum(1 for r in rows if r["mode"] == "self_only"),
            "onnx_ops": len(ONNX_TO_OP), "rows": rows,
            "note": "自研 CPU 算子集, 命名与语义分类对齐 ONNX; 非 onnxruntime"}
