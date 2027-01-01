# -*- coding: utf-8 -*-
"""真实像素级帧差 + 动态帧采样 + 视觉 token 估算。

上一版只是「整帧 hash 相等」的门控，太粗。这里：
  - numpy 逐像素比较，输出变化比例、变化 bbox、分块热区；
  - 按变化率动态调整采样间隔（静屏降频、剧变升频），而不是固定 FPS；
  - 只把变化区域裁剪送给模型，估算视觉 token 成本；
  - 滑动窗口去重，避免同一动画反复触发。
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from typing import Any, Optional

try:  # 可选 local/video extra; 未装时诚实降级, 不让整个 tools 包 import 硬崩
    import numpy as np
    from PIL import Image
except ImportError:  # pragma: no cover - 缺可选依赖
    np = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]

@dataclass
class DiffResult:
    changed_ratio: float = 0.0
    bbox: Optional[tuple[int, int, int, int]] = None   # x1,y1,x2,y2
    hotspots: list[tuple[int, int, float]] = field(default_factory=list)  # (gx,gy,ratio)
    patch_tokens: int = 0
    sampled: bool = False
    reason: str = ""

def _to_array(data: Any, width: int, height: int) -> Optional[np.ndarray]:
    """从 bytes / 路径 / ndarray 得到 RGB 灰度数组。"""
    if np is None or Image is None:
        return None
    try:
        if isinstance(data, np.ndarray):
            a = data
        elif isinstance(data, (bytes, bytearray)):
            im = Image.open(io.BytesIO(bytes(data))).convert("L")
            a = np.asarray(im, dtype=np.uint8)
        elif isinstance(data, str) and data:
            a = np.asarray(Image.open(data).convert("L"), dtype=np.uint8)
        else:
            return None
        if a.ndim == 3:
            a = a.mean(axis=2).astype(np.uint8)
        return a
    except Exception:
        return None

class FrameDifferencer:
    """带动态采样与滑窗去重的状态化差分器。"""
    def __init__(self,
                 threshold: float = 0.004,      # 变化像素占比阈值
                 pixel_delta: int = 12,         # 单像素灰度差阈值
                 patch: int = 28,               # 视觉编码器 patch 边长（token 估算）
                 min_interval_ms: float = 60.0, # 最快采样间隔
                 max_interval_ms: float = 900.0,# 静屏最慢采样间隔
                 history: int = 8,
                 token_budget: int = 4096) -> None:
        self.threshold = threshold
        self.pixel_delta = pixel_delta
        self.patch = patch
        self.min_interval_ms = min_interval_ms
        self.max_interval_ms = max_interval_ms
        self.token_budget = token_budget
        self._prev: Optional[np.ndarray] = None
        self._last_t = 0.0
        self._has_last = False
        self._interval = min_interval_ms
        self._recent: list[str] = []
        self.history = history
        self.stats = {"compared": 0, "sampled": 0, "skipped_interval": 0,
                      "skipped_duplicate": 0, "tokens_estimated": 0}

    def should_sample(self, t: float) -> bool:
        if not self._has_last:
            return True
        return (t - self._last_t) * 1000 >= self._interval

    def diff(self, data: Any, width: int = 0, height: int = 0,
             t: float = 0.0, force: bool = False) -> DiffResult:
        a = _to_array(data, width, height)
        if a is None:
            return DiffResult(reason="undecodable_frame")
        self.stats["compared"] += 1
        if not force and not self.should_sample(t):
            self.stats["skipped_interval"] += 1
            return DiffResult(reason="sampling_interval")
        self._last_t = t
        self._has_last = True
        prev = self._prev
        self._prev = a.copy()
        if prev is None or prev.shape != a.shape:
            ratio, mask = 1.0, np.ones(a.shape, dtype=bool)
        else:
            mask = np.abs(a.astype(np.int16) - prev.astype(np.int16)) > self.pixel_delta
            ratio = float(mask.mean())
        # 变化 bbox
        bbox = None
        if mask.any():
            ys, xs = np.where(mask)
            bbox = (int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1))
        # 分块热区（按 patch 网格）
        h, w = a.shape
        gh, gw = max(1, h // self.patch), max(1, w // self.patch)
        hotspots = []
        patch_tokens = 0
        for gy in range(gh):
            for gx in range(gw):
                blk = mask[gy*self.patch:(gy+1)*self.patch, gx*self.patch:(gx+1)*self.patch]
                if blk.size and blk.mean() > self.threshold / 4:
                    hotspots.append((gx, gy, float(blk.mean())))
                    patch_tokens += 1
        # 全帧 token 估算（用于成本账，不是送模型的真实量）
        full_tokens = math.ceil(w / self.patch) * math.ceil(h / self.patch)
        tokens = min(full_tokens, max(patch_tokens, 1)) if bbox else full_tokens
        # 滑窗去重：同一变化模式在短窗口内不重复送
        sig = f"{bbox}:{patch_tokens}"
        if not force and sig in self._recent:
            self.stats["skipped_duplicate"] += 1
            self._adjust(ratio)
            return DiffResult(ratio, bbox, hotspots, tokens, False, "duplicate_window")
        self._recent.append(sig)
        if len(self._recent) > self.history:
            self._recent.pop(0)
        sampled = ratio >= self.threshold or force or prev is None
        if sampled:
            self.stats["sampled"] += 1
            self.stats["tokens_estimated"] += tokens
        self._adjust(ratio)
        return DiffResult(ratio, bbox, hotspots, tokens, sampled,
                          "changed" if sampled else "below_threshold")

    def _adjust(self, ratio: float) -> None:
        """动态帧采样：剧变升频、静屏降频。"""
        if ratio >= self.threshold * 8:
            self._interval = self.min_interval_ms
        elif ratio >= self.threshold:
            self._interval = max(self.min_interval_ms, self._interval * 0.6)
        else:
            self._interval = min(self.max_interval_ms, self._interval * 1.5 + 20)

    @property
    def interval_ms(self) -> float:
        return self._interval

    def crop_changed(self, data: Any, r: DiffResult) -> Optional[bytes]:
        """只把变化区域编码成 PNG，减少上传体积。"""
        if r.bbox is None or Image is None:
            return None
        try:
            im = Image.open(io.BytesIO(bytes(data))).convert("RGB") if isinstance(data, (bytes, bytearray)) else None
            if im is None:
                return None
            x1, y1, x2, y2 = r.bbox
            pad = self.patch
            box = (max(0, x1-pad), max(0, y1-pad), min(im.width, x2+pad), min(im.height, y2+pad))
            buf = io.BytesIO()
            im.crop(box).save(buf, format="PNG", optimize=True)
            return buf.getvalue()
        except Exception:
            return None
