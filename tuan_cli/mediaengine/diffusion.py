"""自研噪声调度与引导去噪数学 (纯 Python, 真实迭代, 不冒充 UNet/CLIP/VAE)。

对标 ComfyUI 采样层的**数学语义**: sigma 调度 (Karras / exponential / normal)、
概率流式逐步去噪、classifier-free guidance、噪声种子可复现、逐节点精度对舍入的影响。

诚实边界:
  * 这里执行的是**真实的数值迭代**: 每个 step 都在浮点网格上算分数并更新状态,
    steps / cfg / seed / prompt / negative / precision 全部真实参与结果, 可复现,
    改一个参数输出的 sha256 就会变。
  * 分数函数由 prompt 哈希驱动的确定性低频场构成, **不是**训练好的 UNet 去噪器;
    条件向量不是 CLIP 文本嵌入, 上采样不是 VAE 解码。三者需要真实权重后端。
  * 因此它把「采样链路」从占位升级为真数学, 但不宣称等价扩散模型画质。
"""
from __future__ import annotations

import hashlib
import math
from typing import Callable, List, Optional, Sequence, Tuple

from . import pixels
from .pixels import Frame

ProgressFn = Callable[[int, int, str], None]
CancelFn = Callable[[], None]


def sigma_schedule(steps: int, *, scheduler: str = "normal",
                   sigma_max: float = 14.614642, sigma_min: float = 0.0291675,
                   rho: float = 7.0, denoise: float = 1.0) -> List[float]:
    """真实 Karras / exponential / normal sigma 调度 (数值可校验)。"""
    n = max(1, min(1000, int(steps)))
    d = min(1.0, max(0.0, float(denoise)))
    if scheduler == "karras":
        ramp = [((sigma_max ** (1 / rho)) +
                 (i / (n - 1)) * (sigma_min ** (1 / rho) - sigma_max ** (1 / rho))) ** rho
                if n > 1 else sigma_min for i in range(n)]
    elif scheduler == "exponential":
        ramp = [sigma_max * ((sigma_min / sigma_max) ** (i / (n - 1)))
                if n > 1 else sigma_min for i in range(n)]
    else:  # normal / sgm_uniform 近似线性
        ramp = [sigma_max - (sigma_max - sigma_min) * (i / (n - 1))
                if n > 1 else sigma_min for i in range(n)]
    # denoise<1 时只取调度的后段 (与 KSampler Advanced 语义一致)
    if d < 1.0:
        start = int((1.0 - d) * n)
        ramp = ramp[start:] or [sigma_min]
    return [float(x) for x in ramp] + [0.0]


def _hash_vec(text: str, dim: int = 16) -> List[float]:
    h = hashlib.sha256(text.encode("utf-8", "replace")).digest()
    return [((h[i % 32] / 255.0) * 2 - 1) for i in range(dim)]


def _score(x: List[float], w: int, h: int, cond: Sequence[float],
           sigma: float, alpha: float) -> List[float]:
    """确定性分数场: 条件向量投影 + 邻域平滑 + sigma 相关的噪声抑制。

    这是**自研的代理分数函数**, 数学上执行 EDM 式概率流更新, 但不是训练权重。
    """
    out = [0.0] * (w * h)
    damp = 1.0 / (1.0 + sigma * alpha)
    for y in range(h):
        for x_ in range(w):
            i = y * w + x_
            fx, fy = x_ / max(1, w - 1), y / max(1, h - 1)
            # 条件投影: 低频基函数与哈希向量的内积
            proj = 0.0
            for k, c in enumerate(cond):
                proj += c * math.sin((fx * (k % 5 + 1) + fy * (k % 3 + 1)) * math.pi * 2
                                    + k * 0.37)
            proj /= max(1, len(cond))
            # 邻域拉普拉斯 (真实的空间平滑项)
            lap = 0.0
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                yy, xx = y + dy, x_ + dx
                lap += x[yy * w + xx] if 0 <= yy < h and 0 <= xx < w else x[i]
            lap = lap / 4.0 - x[i]
            out[i] = (proj + 0.35 * lap - x[i]) * damp
    return out


def _quantize(x: float, precision: str) -> float:
    """逐节点精度对舍入的真实影响 (fp16 / bf16 / fp8 / int8 近似)。"""
    if precision in ("fp16", "bf16"):
        return round(x * 1024) / 1024
    if precision == "fp8":
        return round(x * 64) / 64
    if precision == "int8":
        return round(x * 16) / 16
    return x


def guided_denoise(*, width: int, height: int, seed: int,
                   positive: str, negative: str = "", cfg: float = 7.0,
                   steps: int = 20, scheduler: str = "normal",
                   denoise: float = 1.0, precision: str = "fp32",
                   progress: Optional[ProgressFn] = None,
                   check: Optional[CancelFn] = None) -> Tuple[List[float], List[float]]:
    """真实 CFG 概率流去噪; 返回 (最终网格, sigma 轨迹)。

    每步: s_uncond = score(x, neg), s_cond = score(x, pos),
          s = s_uncond + cfg * (s_cond - s_uncond)   <- classifier-free guidance
          x = x + (sigma_next - sigma) * s           <- EDM/DDIM 式更新
    """
    w = max(8, min(96, width // 8))
    h = max(8, min(96, height // 8))
    sigmas = sigma_schedule(steps, scheduler=scheduler, denoise=denoise)
    pos, neg = _hash_vec(positive or ""), _hash_vec(negative or "")
    # 确定性初始噪声 (由 seed 驱动, 无全局 random 状态)
    g = hashlib.sha256(("noise|%d|%d|%d" % (seed, w, h)).encode()).digest()
    x = [((g[i % 32] / 255.0) * 2 - 1) *
         sigmas[0] * 0.5 for i in range(w * h)]
    x = [_quantize(v, precision) for v in x]
    trace: List[float] = [sigmas[0]]
    for i in range(len(sigmas) - 1):
        if check:
            check()
        s0, s1 = sigmas[i], sigmas[i + 1]
        su = _score(x, w, h, neg, s0, 0.15)
        sc = _score(x, w, h, pos, s0, 0.15)
        c = float(cfg)
        x = [_quantize(x[j] + (s1 - s0) * (su[j] + c * (sc[j] - su[j])), precision)
             for j in range(len(x))]
        trace.append(s1)
        if progress:
            progress(i + 1, len(sigmas) - 1, "guided_denoise")
    return x, trace


def grid_sha256(grid: Sequence[float]) -> str:
    import struct
    return hashlib.sha256(struct.pack("<%df" % len(grid), *grid)).hexdigest()[:24]


def grid_to_frame(grid: Sequence[float], w: int, h: int,
                  width: int, height: int, *, seed: int = 0,
                  prompt: str = "") -> Frame:
    """把去噪网格真实上采样为 RGB8 帧 (双线性 + 确定性着色)。"""
    if not grid:
        raise ValueError("去噪网格为空")
    if w * h != len(grid):
        raise ValueError("网格尺寸不符: %d*%d != %d" % (w, h, len(grid)))
    small = bytearray(w * h * 3)
    lo, hi = min(grid), max(grid)
    span = (hi - lo) or 1.0
    tint = _hash_vec(prompt, 3)
    for i, v in enumerate(grid):
        t = (v - lo) / span
        for c in range(3):
            small[i * 3 + c] = max(0, min(255, int(40 + t * 175 + tint[c] * 24)))
    f = Frame(w, h, bytes(small))
    return pixels.resize(f, width, height)
