# -*- coding: utf-8 -*-
"""采样器与 sigma 调度 —— 自研 ComfyUI 式采样核心。

对标 ComfyUI 的 ``comfy/samplers.py`` + ``comfy/k_diffusion/sampling.py``, 独立实现:

  * **sigma 调度**: normal / karras / exponential / beta / ddim_uniform;
  * **采样器**: euler / euler_ancestral / heun / ddim / dpmpp_2m / lms;
  * **CFG**: cond/uncond 批量拼接, 一次模型调用完成分类器引导。

接口约定 (与 ONNX/PyTorch 后端解耦):
  ``model_fn(x, sigma, **extra_args) -> denoised``
  —— 输入当前带噪 latent 与 sigma, 返回 **x0 预测** (不是 epsilon)。后端负责把
  epsilon/v_prediction/flow 统一转成 x0, 采样器只做数值积分。

本模块只依赖 numpy; 不依赖 torch/onnxruntime, 可被 ONNX 后端直接复用。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional

from .model_management import LocalBackendError, require_numpy

__all__ = [
    "SAMPLER_NAMES",
    "SCHEDULER_NAMES",
    "get_sigmas",
    "sampler_names",
    "scheduler_names",
    "sample",
    "cfg_model_fn",
    "sample_with_cfg",
]

#: 已实现的采样器名 (与 ComfyUI 常用名对齐)。
SAMPLER_NAMES: tuple[str, ...] = (
    "euler", "euler_ancestral", "heun", "ddim", "dpmpp_2m", "lms",
)

#: 已实现的 sigma 调度名。
SCHEDULER_NAMES: tuple[str, ...] = (
    "normal", "karras", "exponential", "beta", "ddim_uniform",
)

ModelFn = Callable[..., Any]


def sampler_names() -> List[str]:
    return list(SAMPLER_NAMES)


def scheduler_names() -> List[str]:
    return list(SCHEDULER_NAMES)


# ---------------------------------------------------------------------------
# sigma 调度
# ---------------------------------------------------------------------------

def _schedule(kind: str, steps: int, sigma_min: float, sigma_max: float) -> Any:
    """生成 steps 个 sigma (从高到低, 不含末尾 0)。"""
    np = require_numpy()
    steps = int(steps)
    if steps <= 0:
        raise LocalBackendError(f"steps 必须 > 0 (收到 {steps})")
    if sigma_min <= 0 or sigma_max <= sigma_min:
        raise LocalBackendError(
            f"sigma 范围非法: min={sigma_min}, max={sigma_max} (fail-closed)")
    t = np.linspace(0.0, 1.0, steps, dtype=np.float64)
    key = str(kind or "normal").strip().lower()
    if key in ("normal", "linear"):
        sigmas = sigma_max + (sigma_min - sigma_max) * t
    elif key == "karras":
        rho = 7.0
        a, b = sigma_max ** (1.0 / rho), sigma_min ** (1.0 / rho)
        sigmas = (a + (b - a) * t) ** rho
    elif key in ("exponential", "exp"):
        sigmas = sigma_max * (sigma_min / sigma_max) ** t
    elif key in ("beta", "beta57"):
        # Beta(0.5,0.5) 近似: 用对称 beta 分位点 (无 scipy, 用正态近似)
        u = t
        x = (u - 0.5) * 2.0
        # 近似 CDF 反函数: 保留端点, 中间更密 (beta 分布两端集中)
        sigmas = sigma_max * (sigma_min / sigma_max) ** (0.5 - 0.5 * np.cos(np.pi * u))
        sigmas = np.clip(sigmas, sigma_min, sigma_max)
        _ = x  # 保留变量说明, 避免 lint 误判
    elif key in ("ddim_uniform", "ddim"):
        # DDIM 的 alpha_cumprod 均匀: sigma = sqrt((1-a)/a)
        a_max = 1.0 / (1.0 + sigma_max ** 2)
        a_min = 1.0 / (1.0 + sigma_min ** 2)
        alphas = a_max + (a_min - a_max) * t
        sigmas = np.sqrt(np.maximum(1e-12, (1.0 - alphas) / alphas))
    else:
        raise LocalBackendError(
            f"未知 sigma 调度 {kind!r} (可用: {', '.join(SCHEDULER_NAMES)})")
    return sigmas.astype(np.float64)


def _apply_flow_shift(sigmas: Any, shift: float) -> Any:
    """flow matching 的 sigma shift (Flux 常用 shift=3)。"""
    np = require_numpy()
    if not shift or shift <= 0:
        return sigmas
    s = sigmas.astype(np.float64)
    return (s * shift) / (1.0 + (shift - 1.0) * s)


def get_sigmas(scheduler: str = "normal", steps: int = 20, *,
               denoise: float = 1.0, sigma_min: float = 0.0292,
               sigma_max: float = 14.6146, shift: float = 0.0) -> Any:
    """生成完整 sigma 序列 (含末尾 0), 供采样器逐步积分。

    ``denoise`` < 1 时丢掉前段 sigma (img2img/重绘): 起点越靠近 0 保留越多
    原始 latent 信息。``shift`` 用于 Flux 等 flow 模型。
    """
    np = require_numpy()
    if not (0.0 < denoise <= 1.0):
        raise LocalBackendError(f"denoise 必须在 (0, 1] (收到 {denoise})")
    raw = _schedule(scheduler, steps, float(sigma_min), float(sigma_max))
    raw = _apply_flow_shift(raw, float(shift or 0.0))
    if denoise < 1.0:
        keep = max(2, int(round(steps * denoise)))
        raw = raw[-keep:]
    sigmas = np.concatenate([raw, np.zeros(1, dtype=np.float64)])
    return sigmas


# ---------------------------------------------------------------------------
# 采样器
# ---------------------------------------------------------------------------

def _check_sigmas(sigmas: Any) -> Any:
    np = require_numpy()
    s = np.asarray(sigmas, dtype=np.float64)
    if s.ndim != 1 or s.size < 2:
        raise LocalBackendError("sigmas 必须是长度 ≥2 的一维序列 (fail-closed)")
    if abs(float(s[-1])) > 1e-8:
        raise LocalBackendError("sigmas 末项必须为 0 (fail-closed)")
    if np.any(s[:-1] <= 0):
        raise LocalBackendError("sigmas 中间项必须 > 0 (fail-closed)")
    return s


def _euler(model_fn: ModelFn, x: Any, sigmas: Any, extra: Dict[str, Any],
           callback: Optional[Callable[..., None]]) -> Any:
    np = require_numpy()
    x = np.asarray(x, dtype=np.float32)
    for i in range(len(sigmas) - 1):
        s, s_next = float(sigmas[i]), float(sigmas[i + 1])
        denoised = model_fn(x, s, **extra)
        d = (x - denoised) / s
        x = x + d * (s_next - s)
        if callback:
            callback(i, x, denoised)
    return x


def _euler_ancestral(model_fn: ModelFn, x: Any, sigmas: Any, extra: Dict[str, Any],
                     callback: Optional[Callable[..., None]]) -> Any:
    np = require_numpy()
    rng = extra.pop("rng", None)  # 可选 numpy Generator, 保证种子可复现
    x = np.asarray(x, dtype=np.float32)
    for i in range(len(sigmas) - 1):
        s, s_next = float(sigmas[i]), float(sigmas[i + 1])
        denoised = model_fn(x, s, **extra)
        d = (x - denoised) / s
        sigma_up = float(np.sqrt(max(0.0, s_next ** 2 * (s ** 2 - s_next ** 2) / (s ** 2))))
        sigma_down = float(np.sqrt(max(0.0, s_next ** 2 - sigma_up ** 2)))
        x = x + d * (sigma_down - s)
        if sigma_up > 0:
            noise = (rng.standard_normal(x.shape) if rng is not None
                     else np.random.randn(*x.shape))
            x = x + noise.astype(np.float32) * sigma_up
        if callback:
            callback(i, x, denoised)
    return x


def _heun(model_fn: ModelFn, x: Any, sigmas: Any, extra: Dict[str, Any],
          callback: Optional[Callable[..., None]]) -> Any:
    np = require_numpy()
    x = np.asarray(x, dtype=np.float32)
    for i in range(len(sigmas) - 1):
        s, s_next = float(sigmas[i]), float(sigmas[i + 1])
        denoised = model_fn(x, s, **extra)
        d = (x - denoised) / s
        x2 = x + d * (s_next - s)
        if s_next > 0:
            denoised2 = model_fn(x2, s_next, **extra)
            d2 = (x2 - denoised2) / s_next
            x = x + (d + d2) * 0.5 * (s_next - s)
        else:
            x = x2
        if callback:
            callback(i, x, denoised)
    return x


def _ddim(model_fn: ModelFn, x: Any, sigmas: Any, extra: Dict[str, Any],
          callback: Optional[Callable[..., None]]) -> Any:
    np = require_numpy()
    x = np.asarray(x, dtype=np.float32)
    for i in range(len(sigmas) - 1):
        s, s_next = float(sigmas[i]), float(sigmas[i + 1])
        denoised = model_fn(x, s, **extra)
        alpha = 1.0 / (1.0 + s ** 2)
        alpha_next = 1.0 / (1.0 + s_next ** 2)
        eps = (x - denoised) / s
        x = (float(np.sqrt(alpha_next)) * denoised
             + float(np.sqrt(max(0.0, 1.0 - alpha_next))) * eps)
        _ = alpha
        if callback:
            callback(i, x, denoised)
    return x


def _dpmpp_2m(model_fn: ModelFn, x: Any, sigmas: Any, extra: Dict[str, Any],
              callback: Optional[Callable[..., None]]) -> Any:
    """DPM-Solver++(2M) 简化实现 (VP 参数化, alpha=1)。"""
    np = require_numpy()
    x = np.asarray(x, dtype=np.float32)
    old_denoised: Optional[Any] = None
    old_h = 0.0
    for i in range(len(sigmas) - 1):
        s, s_next = float(sigmas[i]), float(sigmas[i + 1])
        denoised = model_fn(x, s, **extra)
        if s_next <= 0:
            # sigma 归零步走解析极限, 不能拿 h=0 硬代: 更新式
            #   x = (s_next/s) * x - (exp(-h) - 1) * D,  h = log(s / s_next) → +inf
            # 的极限是 (0) * x - (-1) * D = D, 即 x0 预测本身。
            # 若按 h=0 代入会得到 x = 0 —— 最终一步把整张图清零 (黑图)。
            x = np.asarray(denoised, dtype=np.float32)
        else:
            h = float(np.log(s / s_next))
            if old_denoised is None or h <= 0:
                D = denoised
            else:
                r = old_h / h
                D = (1.0 + 1.0 / (2.0 * r)) * denoised \
                    - (1.0 / (2.0 * r)) * old_denoised
            x = (s_next / s) * x - (float(np.exp(-h)) - 1.0) * D
            old_denoised = denoised
            old_h = h
        if callback:
            callback(i, x, denoised)
    return x


def _lms(model_fn: ModelFn, x: Any, sigmas: Any, extra: Dict[str, Any],
         callback: Optional[Callable[..., None]]) -> Any:
    """线性多步 (Adams-Bashforth 4 阶), 前几步退化为 Euler。"""
    np = require_numpy()
    x = np.asarray(x, dtype=np.float32)
    hist: List[Any] = []
    for i in range(len(sigmas) - 1):
        s, s_next = float(sigmas[i]), float(sigmas[i + 1])
        denoised = model_fn(x, s, **extra)
        d = (x - denoised) / s
        hist.append(d)
        h = s_next - s
        if len(hist) == 1:
            x = x + d * h
        elif len(hist) == 2:
            x = x + (3.0 * hist[-1] - hist[-2]) * 0.5 * h
        elif len(hist) == 3:
            x = x + (23.0 * hist[-1] - 16.0 * hist[-2] + 5.0 * hist[-3]) / 12.0 * h
        else:
            x = x + (55.0 * hist[-1] - 59.0 * hist[-2] + 37.0 * hist[-3]
                     - 9.0 * hist[-4]) / 24.0 * h
        if callback:
            callback(i, x, denoised)
    return x


_SAMPLERS: Dict[str, Callable[..., Any]] = {
    "euler": _euler,
    "euler_ancestral": _euler_ancestral,
    "euler_a": _euler_ancestral,
    "heun": _heun,
    "ddim": _ddim,
    "dpmpp_2m": _dpmpp_2m,
    "dpmpp2m": _dpmpp_2m,
    "lms": _lms,
}


def sample(model_fn: ModelFn, x: Any, sigmas: Any, *,
           sampler_name: str = "euler",
           extra_args: Optional[Dict[str, Any]] = None,
           callback: Optional[Callable[..., None]] = None) -> Any:
    """按采样器名执行完整去噪积分, 返回最终 latent (numpy)。"""
    key = str(sampler_name or "euler").strip().lower()
    fn = _SAMPLERS.get(key)
    if fn is None:
        raise LocalBackendError(
            f"未知采样器 {sampler_name!r} (可用: {', '.join(SAMPLER_NAMES)})")
    s = _check_sigmas(sigmas)
    return fn(model_fn, x, s, dict(extra_args or {}), callback)


# ---------------------------------------------------------------------------
# CFG (classifier-free guidance)
# ---------------------------------------------------------------------------

def cfg_model_fn(model_fn: ModelFn, cond: Any, uncond: Any,
                 cfg_scale: float = 7.0, *,
                 cond_conding: Any = None, sigma_max: float | None = None) -> ModelFn:
    """把 cond/uncond 合成一个 model_fn, 内部做一次批量前向 + CFG 混合。

    ``cond``/``uncond`` 为 numpy 数组 (batch 维第 0 维); 后端拿到的是批量
    ``2B`` 的输入, 负责拆分。``cfg_scale <= 1`` 时只用 cond, 省一半算力。

    ``cond_conding`` 传入 ``Conditioning`` 时, 每步按采样进度
    ``1 - sigma/sigma_max`` 调用 ``select_at`` 选取当前生效的时间窗分段
    (分段提示词真正生效; 多个 entry 同段命中则等权平均)。若生效段的
    ``meta`` 带 ``negative`` 张量 (分段负向), 该段生效时同步用它做 CFG
    基准, 否则回退到全局 ``uncond``。
    """
    np = require_numpy()
    scale = float(cfg_scale)

    def _fn(x: Any, sigma: float, **extra: Any) -> Any:
        c = cond
        u = uncond
        if cond_conding is not None and sigma_max and float(sigma_max) > 0:
            prog = 1.0 - float(sigma) / float(sigma_max)
            active = cond_conding.select_at(prog)
            if active:
                # 多 entry 同段命中 → 等权平均; 空 → 保持原 cond (无条件段)
                if len(active) == 1:
                    c = active.tensor()
                    # 分段可自带负向条件 (meta["negative"]): 该段生效时同步
                    # 用它做 CFG 基准, 而不是用全局 uncond —— 否则用户给了
                    # 分段负向却被静默丢弃。
                    _neg = active.meta().get("negative")
                    if _neg is not None:
                        u = np.asarray(_neg)
                else:
                    tensors = [np.asarray(t) for t, _ in active.entries]
                    shape = tensors[0].shape
                    if all(t.shape == shape for t in tensors):
                        c = sum(tensors) / float(len(tensors))
        if u is None or scale <= 1.0:
            return model_fn(x, sigma, cond=c, **extra)
        x2 = np.concatenate([np.asarray(x), np.asarray(x)], axis=0)
        c2 = np.concatenate([np.asarray(c), np.asarray(u)], axis=0)
        out = model_fn(x2, sigma, cond=c2, **extra)
        cond_out, uncond_out = np.split(np.asarray(out), 2, axis=0)
        return uncond_out + scale * (cond_out - uncond_out)

    return _fn


def sample_with_cfg(model_fn: ModelFn, x: Any, sigmas: Any, *,
                    cond: Any, uncond: Any = None, cfg_scale: float = 7.0,
                    sampler_name: str = "euler",
                    extra_args: Optional[Dict[str, Any]] = None,
                    callback: Optional[Callable[..., None]] = None) -> Any:
    """便捷入口: 自动套 CFG 后采样。"""
    fn = cfg_model_fn(model_fn, cond, uncond, cfg_scale)
    return sample(fn, x, sigmas, sampler_name=sampler_name,
                  extra_args=extra_args, callback=callback)
