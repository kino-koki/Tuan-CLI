# -*- coding: utf-8 -*-
"""Conditioning (条件) 组合 —— 提示词/图像/区域/时间步的统一容器。

对标 ComfyUI 的 ``comfy/conds.py``, 独立实现。Conditioning 是
``[(tensor, metadata), ...]`` 的有序列表: 每个 entry 是一段条件张量
(文本 embedding / 图像 embedding) 加上元数据 (区域、时间步范围、权重)。

本模块只做**结构组合**, 不关心张量来自 CLIP 还是图像编码器。后端接线现状:

* ``start_percent``/``end_percent`` (时间窗分段提示词) **已被消费** —— ONNX
  后端的 CFG 合成器按采样进度调 ``select_at()`` 选取当前生效的 entry;
* ``area`` (区域/局部重绘) 目前**只标注不消费**: 它需要 mask 通道与多分支
  前向混合, 尚未在 ONNX/TorchScript 后端实现。调用方若传 ``set_area``,
  元数据会被原样保留在 ``meta()``/``to_dict()`` 里 (可审计), 但**不会**
  改变出图 —— 不要把它当成已生效的区域重绘。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .model_management import LocalBackendError, require_numpy

__all__ = ["Conditioning", "ConditioningEntry"]


ConditioningEntry = Tuple[Any, Dict[str, Any]]


@dataclass
class Conditioning:
    """一组条件 entry: ``[(tensor, meta), ...]``。"""

    entries: List[ConditioningEntry] = field(default_factory=list)

    # -- 构造 ------------------------------------------------------------

    @classmethod
    def from_tensor(cls, tensor: Any, **meta: Any) -> "Conditioning":
        """用单个张量构造 (常见: CLIP 文本 embedding)。"""
        return cls([(tensor, dict(meta))])

    @classmethod
    def empty(cls) -> "Conditioning":
        return cls([])

    # -- 容器协议 --------------------------------------------------------

    def __iter__(self):
        return iter(self.entries)

    def __len__(self) -> int:
        return len(self.entries)

    def __bool__(self) -> bool:
        return bool(self.entries)

    def __add__(self, other: "Conditioning") -> "Conditioning":
        return self.concat(other)

    # -- 组合 ------------------------------------------------------------

    def concat(self, other: "Conditioning") -> "Conditioning":
        """顺序拼接两组条件 (同一批 prompt 的多段 embedding)。"""
        if not isinstance(other, Conditioning):
            raise LocalBackendError("Conditioning 只能与 Conditioning 拼接")
        return Conditioning(list(self.entries) + list(other.entries))

    def combine(self, other: "Conditioning", ratio: float = 0.5) -> "Conditioning":
        """按比例线性混合两组条件 (逐 entry 对齐; 数量不同时取交集)。"""
        np = require_numpy()
        ratio = min(1.0, max(0.0, float(ratio)))
        out: List[ConditioningEntry] = []
        for (ta, ma), (tb, mb) in zip(self.entries, other.entries):
            a, b = np.asarray(ta), np.asarray(tb)
            if a.shape != b.shape:
                raise LocalBackendError(
                    f"条件张量形状不一致, 无法混合: {a.shape} vs {b.shape}")
            meta = dict(ma)
            meta.update({k: v for k, v in mb.items() if k not in meta})
            out.append(((1.0 - ratio) * a + ratio * b, meta))
        if not out:
            raise LocalBackendError("两组条件均为空, 无法混合 (fail-closed)")
        return Conditioning(out)

    def average(self, others: Sequence["Conditioning"]) -> "Conditioning":
        """对多组条件做等权平均 (数量取最短)。"""
        np = require_numpy()
        groups = [self] + list(others)
        if not groups:
            return Conditioning.empty()
        n = min(len(g) for g in groups)
        if n <= 0:
            raise LocalBackendError("没有可平均的条件 entry (fail-closed)")
        out: List[ConditioningEntry] = []
        for i in range(n):
            tensors = [np.asarray(g.entries[i][0]) for g in groups]
            shape = tensors[0].shape
            if any(t.shape != shape for t in tensors):
                raise LocalBackendError("条件张量形状不一致, 无法平均")
            meta = dict(groups[0].entries[i][1])
            out.append((sum(tensors) / float(len(tensors)), meta))
        return Conditioning(out)

    # -- 元数据 ----------------------------------------------------------

    def set_area(self, width: int, height: int, x: int = 0, y: int = 0,
                 strength: float = 1.0) -> "Conditioning":
        """给所有 entry 标注区域 (区域条件/局部重绘用)。

        注意: 当前 ONNX/TorchScript 后端**尚未消费** area (只标注不生效)。
        调用它不会出区域重绘效果; 若要诚实失败, 请在上游节点显式拒绝。
        """
        w, h = int(width), int(height)
        if w <= 0 or h <= 0:
            raise LocalBackendError(f"区域尺寸非法: {w}x{h} (fail-closed)")
        out: List[ConditioningEntry] = []
        for tensor, meta in self.entries:
            m = dict(meta)
            m.update({"area": (w, h), "area_x": int(x), "area_y": int(y),
                      "area_strength": float(strength)})
            out.append((tensor, m))
        return Conditioning(out)

    def set_timestep_range(self, start_percent: float, end_percent: float) -> "Conditioning":
        """限定条件生效的采样时间窗 (0..1); 用于分段提示词。"""
        a, b = float(start_percent), float(end_percent)
        if not (0.0 <= a < b <= 1.0):
            raise LocalBackendError(
                f"时间步范围非法: [{a}, {b}] (需 0 ≤ start < end ≤ 1)")
        out: List[ConditioningEntry] = []
        for tensor, meta in self.entries:
            m = dict(meta)
            m.update({"start_percent": a, "end_percent": b})
            out.append((tensor, m))
        return Conditioning(out)

    def select_at(self, progress: float) -> "Conditioning":
        """按采样进度 (0=加噪起点, 1=收敛) 选出当前生效的 entry。

        没有标注时间窗的 entry 始终生效; 标注过的 entry 只在进度落入
        ``[start_percent, end_percent]`` 时生效。这是分段提示词能否真正
        影响出图的关键 —— 后端每步调它选条件, 而不是把整段元数据丢弃。

        全部 entry 都不命中时返回空条件 (调用方按"无条件"或 fail-closed 处理),
        而不是静默回退到第一组 —— 那会让用户以为分段生效了。
        """
        p = min(1.0, max(0.0, float(progress)))
        # 没有任何 entry 标注时间窗时, 原样返回 —— 分段提示词未被使用时
        # 绝不能悄悄改变条件的混合方式 (多 entry 组合语义由 combine 负责)。
        if not any(("start_percent" in m or "end_percent" in m)
                   for _, m in self.entries):
            return self
        out: List[ConditioningEntry] = []
        for tensor, meta in self.entries:
            has_range = "start_percent" in meta or "end_percent" in meta
            if not has_range:
                out.append((tensor, meta))
                continue
            lo = float(meta.get("start_percent", 0.0))
            hi = float(meta.get("end_percent", 1.0))
            if lo <= p <= hi:
                out.append((tensor, meta))
        return Conditioning(out)

    def set_meta(self, **meta: Any) -> "Conditioning":
        """给所有 entry 追加/覆盖元数据。"""
        out: List[ConditioningEntry] = []
        for tensor, old in self.entries:
            m = dict(old)
            m.update(meta)
            out.append((tensor, m))
        return Conditioning(out)

    # -- 查询 ------------------------------------------------------------

    def tensor(self) -> Any:
        """取第一个 entry 的张量; 空条件 fail-closed。"""
        if not self.entries:
            raise LocalBackendError("Conditioning 为空 (fail-closed)")
        return self.entries[0][0]

    def meta(self) -> Dict[str, Any]:
        """取第一个 entry 的元数据 (无则空 dict)。"""
        return dict(self.entries[0][1]) if self.entries else {}

    def to_dict(self) -> List[Dict[str, Any]]:
        """序列化描述 (不含张量本体, 供日志/前端)。"""
        out = []
        for _, meta in self.entries:
            out.append({k: v for k, v in meta.items()})
        return out
