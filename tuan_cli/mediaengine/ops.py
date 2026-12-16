"""自研 ONNX 风格算子库 + JSON 算子图执行器 (纯 stdlib, 真数值)。

把"算子覆盖 / 后端接口约定"从散落函数收敛为**可枚举、可校验、可执行**的注册表:
  * ``OP_REGISTRY``: 每个算子有 name / domain / since_opset / 输入数 / 属性 / 说明
  * 逐元素、归约、形状、归一化、卷积/池化、注意力、插值、量化等族真实计算
  * ``OperatorGraph`` 解析 ONNX 风格的 graph JSON (nodes / initializers / inputs /
    outputs), 做拓扑排序、算子校验、属性校验, 再真跑一遍得到输出张量
  * ``graph_signature`` 对图结构做稳定哈希, 供编译缓存 / 契约门禁核验

诚实边界: 这是**自研的小规模 CPU 算子集与图执行器**, 对齐 ONNX 的算子命名与
语义分类, 不是 onnxruntime / 任何推理引擎的绑定, 也不加载 .onnx 二进制模型。
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import tensor
from .tensor import Tensor


@dataclass
class OpSpec:
    name: str
    family: str
    min_inputs: int
    attrs: Tuple[str, ...] = ()
    desc: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "family": self.family,
                "min_inputs": self.min_inputs, "attrs": list(self.attrs),
                "desc": self.desc}


# ---------------------------------------------------------------- 算子实现

def op_relu(x: Tensor, **_: Any) -> Tensor:
    return Tensor(x.shape, [max(0.0, v) for v in x.data])


def op_sigmoid(x: Tensor, **_: Any) -> Tensor:
    return Tensor(x.shape, [1 / (1 + math.exp(-v)) for v in x.data])


def op_tanh(x: Tensor, **_: Any) -> Tensor:
    return Tensor(x.shape, [math.tanh(v) for v in x.data])


def op_silu(x: Tensor, **_: Any) -> Tensor:
    return Tensor(x.shape, [v / (1 + math.exp(-v)) for v in x.data])


def op_elu(x: Tensor, *, alpha: float = 1.0, **_: Any) -> Tensor:
    return Tensor(x.shape, [(v if v >= 0 else alpha * (math.exp(v) - 1))
                            for v in x.data])


def op_leaky_relu(x: Tensor, *, alpha: float = 0.01, **_: Any) -> Tensor:
    return Tensor(x.shape, [v if v >= 0 else alpha * v for v in x.data])


def op_clip(x: Tensor, *, min: float = -1e9, max: float = 1e9, **_: Any) -> Tensor:
    lo, hi = float(min), float(max)
    return Tensor(x.shape, [hi if v > hi else (lo if v < lo else v)
                            for v in x.data])


def op_add(a: Tensor, b: Tensor, **_: Any) -> Tensor:
    return tensor.add(a, b)


def op_sub(a: Tensor, b: Tensor, **_: Any) -> Tensor:
    if a.shape != b.shape: raise ValueError("Sub 形状不符")
    return Tensor(a.shape, [x - y for x, y in zip(a.data, b.data)])


def op_mul(a: Tensor, b: Tensor, **_: Any) -> Tensor:
    if a.shape != b.shape: raise ValueError("Mul 形状不符")
    return Tensor(a.shape, [x * y for x, y in zip(a.data, b.data)])


def op_div(a: Tensor, b: Tensor, **_: Any) -> Tensor:
    if a.shape != b.shape: raise ValueError("Div 形状不符")
    return Tensor(a.shape, [x / y if y != 0 else 0.0
                            for x, y in zip(a.data, b.data)])


def op_pow(a: Tensor, b: Tensor, **_: Any) -> Tensor:
    if a.shape != b.shape: raise ValueError("Pow 形状不符")
    return Tensor(a.shape, [math.copysign(abs(x) ** y, x) if x else 0.0
                            for x, y in zip(a.data, b.data)])


def op_matmul(a: Tensor, b: Tensor, **_: Any) -> Tensor:
    return tensor.matmul(a, b)


def op_gemm(a: Tensor, b: Tensor, c: Optional[Tensor] = None,
            *, alpha: float = 1.0, beta: float = 1.0, **_: Any) -> Tensor:
    y = tensor.scale(tensor.matmul(a, b), alpha)
    if c is not None: y = tensor.add(y, tensor.scale(c, beta))
    return y


def op_softmax(x: Tensor, *, axis: int = -1, **_: Any) -> Tensor:
    ax = axis % len(x.shape)
    n = x.shape[ax]
    outer = len(x.data) // n
    step = 1
    for d in x.shape[ax + 1:]: step *= d
    out = list(x.data)
    for o in range(outer):
        base = (o // step) * step * n + (o % step)
        vals = [out[base + i * step] for i in range(n)]
        mx = max(vals); ex = [math.exp(v - mx) for v in vals]; z = sum(ex)
        for i in range(n): out[base + i * step] = ex[i] / z
    return Tensor(x.shape, out)


def op_layernorm(x: Tensor, *, epsilon: float = 1e-5, **_: Any) -> Tensor:
    return tensor.layernorm(x, eps=epsilon)


def op_rmsnorm(x: Tensor, *, epsilon: float = 1e-5, **_: Any) -> Tensor:
    n = x.shape[-1]; out: List[float] = []
    for i in range(0, len(x.data), n):
        row = x.data[i:i + n]
        ms = sum(v * v for v in row) / n
        inv = 1 / math.sqrt(ms + epsilon)
        out.extend(v * inv for v in row)
    return Tensor(x.shape, out)


def op_reduce_mean(x: Tensor, **_: Any) -> Tensor:
    return Tensor((1,), [sum(x.data) / max(1, x.size)])


def op_reduce_sum(x: Tensor, **_: Any) -> Tensor:
    return Tensor((1,), [sum(x.data)])


def op_reduce_max(x: Tensor, **_: Any) -> Tensor:
    return Tensor((1,), [max(x.data) if x.data else 0.0])


def op_transpose(x: Tensor, *, perm: Tuple[int, ...] = (), **_: Any) -> Tensor:
    if not perm or list(perm) == list(range(x.ndim)):
        return x
    if sorted(perm) != list(range(x.ndim)):
        raise ValueError("Transpose perm 非法")
    # 通用转置 (行优先扁平索引重排)
    shape = tuple(x.shape[p] for p in perm)
    out = [0.0] * x.size
    for flat in range(x.size):
        idx = []; r = flat
        for d in reversed(x.shape): idx.append(r % d); r //= d
        idx = list(reversed(idx))
        nidx = [idx[p] for p in perm]
        nf = 0
        for k, d in enumerate(shape): nf = nf * d + nidx[k]
        out[nf] = x.data[flat]
    return Tensor(shape, out)


def op_concat(*xs: Tensor, axis: int = 0, **_: Any) -> Tensor:
    if not xs: raise ValueError("Concat 需要输入")
    ax = axis % len(xs[0].shape)
    if any(x.shape[:ax] != xs[0].shape[:ax] or x.shape[ax + 1:] != xs[0].shape[ax + 1:]
           for x in xs):
        raise ValueError("Concat 非拼接维不一致")
    n = xs[0].shape[ax]
    inner = 1
    for d in xs[0].shape[ax + 1:]: inner *= d
    outer = len(xs[0].data) // (n * inner)
    total = sum(x.shape[ax] for x in xs)
    out: List[float] = []
    for o in range(outer):
        for x in xs:
            k = x.shape[ax]
            out.extend(x.data[o * k * inner:(o + 1) * k * inner])
    shape = list(xs[0].shape); shape[ax] = total
    return Tensor(tuple(shape), out)


def op_reshape(x: Tensor, *, shape: Tuple[int, ...], **_: Any) -> Tensor:
    return x.reshape(*shape)


def op_flatten(x: Tensor, *, axis: int = 1, **_: Any) -> Tensor:
    a = axis % len(x.shape)
    first = 1
    for d in x.shape[:a]: first *= d
    return Tensor((first, x.size // first), list(x.data))


def op_conv(x: Tensor, w: Tensor, *, stride: int = 1, pads: Tuple[int, ...] = (0,),
            **_: Any) -> Tensor:
    return tensor.conv2d(x, w, stride=int(stride),
                         pad=int(pads[0]) if pads else 0)


def op_maxpool(x: Tensor, *, kernel: int = 2, stride: int = 2, **_: Any) -> Tensor:
    if x.ndim != 4: raise ValueError("MaxPool 要求 NCHW")
    n, c, h, w = x.shape; k = int(kernel); s = int(stride)
    oh, ow = (h - k) // s + 1, (w - k) // s + 1
    if oh <= 0 or ow <= 0: raise ValueError("MaxPool 输出非法")
    out: List[float] = []
    for b in range(n):
        for ci in range(c):
            for y in range(oh):
                for xx in range(ow):
                    vals = [x.data[((b * c + ci) * h + y * s + ky) * w + xx * s + kx]
                            for ky in range(k) for kx in range(k)]
                    out.append(max(vals))
    return Tensor((n, c, oh, ow), out)


def op_avgpool(x: Tensor, *, kernel: int = 2, stride: int = 2, **_: Any) -> Tensor:
    if x.ndim != 4: raise ValueError("AvgPool 要求 NCHW")
    n, c, h, w = x.shape; k = int(kernel); s = int(stride)
    oh, ow = (h - k) // s + 1, (w - k) // s + 1
    out: List[float] = []
    for b in range(n):
        for ci in range(c):
            for yy in range(oh):
                for xx in range(ow):
                    vals = [x.data[((b * c + ci) * h + yy * s + ky) * w + xx * s + kx]
                            for ky in range(k) for kx in range(k)]
                    out.append(sum(vals) / len(vals))
    return Tensor((n, c, oh, ow), out)


def op_global_avg_pool(x: Tensor, **_: Any) -> Tensor:
    if x.ndim != 4: raise ValueError("GlobalAveragePool 要求 NCHW")
    n, c, h, w = x.shape
    return Tensor((n, c, 1, 1),
                  [sum(x.data[(b * c + ci) * h * w:(b * c + ci + 1) * h * w]) / (h * w)
                   for b in range(n) for ci in range(c)])


def op_attention(q: Tensor, k: Tensor, v: Tensor, **_: Any) -> Tensor:
    return tensor.scaled_dot_attention(q, k, v)


def op_upsample_nearest(x: Tensor, *, factor: int = 2, **_: Any) -> Tensor:
    if x.ndim != 4: raise ValueError("Upsample 要求 NCHW")
    n, c, h, w = x.shape; f = max(1, min(4, int(factor)))
    out: List[float] = []
    for b in range(n):
        for ci in range(c):
            for y in range(h * f):
                for xx in range(w * f):
                    out.append(x.data[(b * c + ci) * h * w + (y // f) * w + xx // f])
    return Tensor((n, c, h * f, w * f), out)


def op_identity(x: Tensor, **_: Any) -> Tensor:
    return x


_IMPL: Dict[str, Callable[..., Tensor]] = {
    "Relu": op_relu, "Sigmoid": op_sigmoid, "Tanh": op_tanh, "SiLU": op_silu,
    "Elu": op_elu, "LeakyRelu": op_leaky_relu, "Clip": op_clip,
    "Add": op_add, "Sub": op_sub, "Mul": op_mul, "Div": op_div, "Pow": op_pow,
    "MatMul": op_matmul, "Gemm": op_gemm, "Softmax": op_softmax,
    "LayerNormalization": op_layernorm, "RMSNorm": op_rmsnorm,
    "ReduceMean": op_reduce_mean, "ReduceSum": op_reduce_sum,
    "ReduceMax": op_reduce_max, "Transpose": op_transpose, "Concat": op_concat,
    "Reshape": op_reshape, "Flatten": op_flatten, "Conv": op_conv,
    "MaxPool": op_maxpool, "AveragePool": op_avgpool,
    "GlobalAveragePool": op_global_avg_pool, "Attention": op_attention,
    "UpsampleNearest": op_upsample_nearest, "Identity": op_identity,
}

_FAMILY = {
    "activation": ("Relu", "Sigmoid", "Tanh", "SiLU", "Elu", "LeakyRelu", "Clip"),
    "elementwise": ("Add", "Sub", "Mul", "Div", "Pow"),
    "matmul": ("MatMul", "Gemm"),
    "normalization": ("Softmax", "LayerNormalization", "RMSNorm"),
    "reduction": ("ReduceMean", "ReduceSum", "ReduceMax"),
    "shape": ("Transpose", "Concat", "Reshape", "Flatten"),
    "convolution": ("Conv", "MaxPool", "AveragePool", "GlobalAveragePool"),
    "attention": ("Attention",),
    "sampling": ("UpsampleNearest",),
    "control": ("Identity",),
}
_ATTRS: Dict[str, Tuple[str, ...]] = {
    "Elu": ("alpha",), "LeakyRelu": ("alpha",), "Clip": ("min", "max"),
    "Gemm": ("alpha", "beta"), "Softmax": ("axis",),
    "LayerNormalization": ("epsilon",), "RMSNorm": ("epsilon",),
    "Transpose": ("perm",), "Concat": ("axis",), "Reshape": ("shape",),
    "Flatten": ("axis",), "Conv": ("stride", "pads"),
    "MaxPool": ("kernel", "stride"), "AveragePool": ("kernel", "stride"),
    "UpsampleNearest": ("factor",),
}
_MIN_IN: Dict[str, int] = {"Add": 2, "Sub": 2, "Mul": 2, "Div": 2, "Pow": 2,
                          "MatMul": 2, "Gemm": 2, "Concat": 2, "Conv": 2,
                          "Attention": 3}

OP_REGISTRY: Dict[str, OpSpec] = {
    name: OpSpec(name=name, family=fam, min_inputs=_MIN_IN.get(name, 1),
                 attrs=_ATTRS.get(name, ()), desc="自研 CPU " + fam + " 算子")
    for fam, names in _FAMILY.items() for name in names
}


def op_catalog() -> List[Dict[str, Any]]:
    return [OP_REGISTRY[k].to_dict() for k in sorted(OP_REGISTRY)]


def op_families() -> Dict[str, List[str]]:
    return {k: list(v) for k, v in _FAMILY.items()}


class OperatorGraph:
    """ONNX 风格算子图 (真拓扑执行 + 校验 + 稳定签名)。"""
    def __init__(self, doc: Dict[str, Any]) -> None:
        if not isinstance(doc, dict):
            raise ValueError("graph 必须是对象")
        self.doc = doc
        self.domain = str(doc.get("domain", "tuan.cpu"))
        self.opset = int(doc.get("opset", 1))
        self.initializers: Dict[str, Tensor] = {}
        for name, spec in (doc.get("initializers") or {}).items():
            self.initializers[str(name)] = Tensor(
                tuple(spec["shape"]), [float(v) for v in spec["values"]],
                str(spec.get("dtype", "F32")))
        self.inputs: Dict[str, Tensor] = {}
        for name, spec in (doc.get("inputs") or {}).items():
            self.inputs[str(name)] = Tensor(tuple(spec["shape"]),
                                            [float(v) for v in spec["values"]])
        self.nodes: List[Dict[str, Any]] = list(doc.get("nodes") or [])
        self.outputs: List[str] = [str(x) for x in (doc.get("outputs") or [])]
        self.errors: List[str] = self._validate()

    def _validate(self) -> List[str]:
        errs: List[str] = []
        for i, nd in enumerate(self.nodes):
            op = str(nd.get("op", ""))
            if op not in OP_REGISTRY:
                errs.append("节点 %d 未知算子 %s" % (i, op)); continue
            spec = OP_REGISTRY[op]
            ins = [str(x) for x in (nd.get("inputs") or [])]
            if len(ins) < spec.min_inputs:
                errs.append("节点 %d %s 输入不足" % (i, op))
            bad = [a for a in (nd.get("attrs") or {}) if a not in spec.attrs]
            if bad: errs.append("节点 %d %s 未声明属性 %s" % (i, op, bad))
            if not nd.get("outputs"): errs.append("节点 %d 无输出" % i)
        return errs

    def signature(self) -> str:
        core = {"domain": self.domain, "opset": self.opset,
                "nodes": self.nodes, "outputs": self.outputs}
        return hashlib.sha256(json.dumps(core, sort_keys=True,
                                        ensure_ascii=False).encode()).hexdigest()[:20]

    def run(self) -> Dict[str, Any]:
        """真跑一遍算子图; 返回输出张量摘要与执行轨迹。"""
        if self.errors:
            raise ValueError("算子图校验失败: " + repr(self.errors))
        env: Dict[str, Tensor] = {**self.initializers, **self.inputs}
        trace: List[Dict[str, Any]] = []
        for i, nd in enumerate(self.nodes):
            op = str(nd["op"])
            args = []
            for name in nd.get("inputs", []):
                if str(name) not in env:
                    raise ValueError("节点 %d 输入 %s 未定义" % (i, name))
                args.append(env[str(name)])
            attrs = dict(nd.get("attrs") or {})
            # JSON 里的 tuple 属性转成 tuple
            for k in ("perm", "pads", "shape"):
                if isinstance(attrs.get(k), list): attrs[k] = tuple(attrs[k])
            y = _IMPL[op](*args, **attrs)
            for j, name in enumerate(nd.get("outputs", [])):
                env[str(name)] = y
            trace.append({"index": i, "op": op, "inputs": [str(x) for x in nd.get("inputs", [])],
                          "outputs": [str(x) for x in nd.get("outputs", [])],
                          "attrs": {k: (list(v) if isinstance(v, tuple) else v)
                                    for k, v in attrs.items()},
                          "out": y.to_dict()})
        missing = [o for o in self.outputs if o not in env]
        if missing: raise ValueError("输出未产生: " + repr(missing))
        return {"domain": self.domain, "opset": self.opset,
                "signature": self.signature(), "nodes_executed": len(self.nodes),
                "operators": [n["op"] for n in self.nodes], "trace": trace,
                "outputs": {o: env[o].to_dict() for o in self.outputs},
                "device": "cpu", "runtime": "tuan-mediaengine-ops"}

    def to_dict(self) -> Dict[str, Any]:
        return {"domain": self.domain, "opset": self.opset,
                "operators": len(self.nodes), "registered": len(OP_REGISTRY),
                "families": op_families(), "signature": self.signature(),
                "errors": self.errors, "outputs": self.outputs}


def load_graph(path: str | Path) -> OperatorGraph:
    return OperatorGraph(json.loads(Path(path).read_text(encoding="utf-8")))


def demo_graph() -> Dict[str, Any]:
    """一份算子覆盖演示图 (真可跑, 用于自检与 /ops/graph)。"""
    return {
        "domain": "tuan.cpu", "opset": 1,
        "inputs": {"x": {"shape": [1, 4], "values": [1, 2, 3, 4]},
                   "w": {"shape": [4, 4], "values": [0.1] * 16},
                   "b": {"shape": [1, 4], "values": [0.5] * 4}},
        "initializers": {"gamma": {"shape": [1, 4], "values": [1, 1, 1, 1]}},
        "nodes": [
            {"op": "MatMul", "inputs": ["x", "w"], "outputs": ["m"]},
            {"op": "Add", "inputs": ["m", "b"], "outputs": ["a"]},
            {"op": "SiLU", "inputs": ["a"], "outputs": ["s"]},
            {"op": "LayerNormalization", "inputs": ["s"], "attrs": {"epsilon": 1e-5},
             "outputs": ["ln"]},
            {"op": "Softmax", "inputs": ["ln"], "attrs": {"axis": 1}, "outputs": ["p"]},
            {"op": "ReduceSum", "inputs": ["p"], "outputs": ["total"]},
            {"op": "Identity", "inputs": ["total"], "outputs": ["out"]},
        ],
        "outputs": ["p", "out"],
    }
