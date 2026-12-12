# -*- coding: utf-8 -*-
"""Latent 格式与缩放 —— SD1.5 / SDXL / Flux / SD3 的 latent 空间差异。

对标 ComfyUI 的 ``comfy/latent_formats.py``, 独立实现。不同模型的 VAE 把像素
压到不同的通道数/缩放系数, 采样器与 VAE 编解码必须按同一格式处理, 否则会出现
灰图、过曝、色彩偏移。本模块把这些差异收敛到一个 ``LatentFormat`` 对象。

  * **SD1.5**: 4 通道, VAE 缩放 0.18215;
  * **SDXL** : 4 通道, VAE 缩放 0.13025;
  * **SD3**  : 16 通道, VAE 缩放 1.5305 (与 Flux 接近);
  * **Flux** : 16 通道, VAE 缩放 0.3611, 采样含 shift (0.1159)。

本模块只做纯 numpy 张量运算, 不依赖 torch/onnxruntime, 方便被采样器/VAE/预览
复用。像素预览用 ``latent_preview`` (PIL), 供工作台缩略图。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from .model_management import LocalBackendError, require_numpy, require_pillow

__all__ = [
    "LatentFormat",
    "LATENT_FORMATS",
    "get_latent_format",
    "detect_latent_format",
    "latent_preview",
]

#: 常规 VAE 下采样倍数 (像素 → latent 边长)。
VAE_DOWNSCALE = 8


@dataclass(frozen=True)
class LatentFormat:
    """一种 latent 空间: 通道数 + VAE 缩放 + 可选的 flow shift。"""

    name: str
    channels: int
    scale_factor: float          # latent → 模型输入 (乘)
    shift: float = 0.0           # flow 模型的 sigma shift (0 = 不用)
    vae_scale: float = 1.0       # VAE 编解码缩放 (通常等于 scale_factor)
    latent_dim: int = 2          # 2 = 图像 latent (视频模型另计)

    # -- 张量变换 --------------------------------------------------------

    def process_in(self, latent: Any) -> Any:
        """VAE latent → 模型空间 (乘 scale_factor)。"""
        return latent * self.scale_factor

    def process_out(self, latent: Any) -> Any:
        """模型空间 → VAE latent (除 scale_factor)。"""
        return latent / self.scale_factor

    def empty(self, width: int, height: int, batch: int = 1,
              dtype: Optional[Any] = None) -> Any:
        """空 latent: ``(B, C, H//8, W//8)`` 全零。"""
        np = require_numpy()
        width = int(width)
        height = int(height)
        if width <= 0 or height <= 0:
            raise LocalBackendError(f"latent 尺寸非法: {width}x{height} (fail-closed)")
        if width % VAE_DOWNSCALE or height % VAE_DOWNSCALE:
            raise LocalBackendError(
                f"宽高必须是 {VAE_DOWNSCALE} 的倍数 (收到 {width}x{height})")
        shape = (max(1, int(batch)), self.channels,
                 height // VAE_DOWNSCALE, width // VAE_DOWNSCALE)
        return np.zeros(shape, dtype=dtype or np.float32)

    def shape_for(self, width: int, height: int, batch: int = 1) -> Tuple[int, ...]:
        """返回空 latent 的形状 (不分配内存)。

        与 ``empty`` 同一套尺寸校验: 非 8 的倍数拒绝, 避免采样器用截断形状
        生成噪声而 VAE/UNet 收到不匹配 latent (静默错图)。``empty`` 已经拒绝
        非法尺寸, 这里必须一致 —— 两条路径 (latents=None / 显式 empty) 对同一
        输入的产出不能分叉。
        """
        width, height = int(width), int(height)
        if width <= 0 or height <= 0:
            raise LocalBackendError(f"latent 尺寸非法: {width}x{height} (fail-closed)")
        if width % VAE_DOWNSCALE or height % VAE_DOWNSCALE:
            raise LocalBackendError(
                f"宽高必须是 {VAE_DOWNSCALE} 的倍数 (收到 {width}x{height})")
        return (max(1, int(batch)), self.channels,
                height // VAE_DOWNSCALE, width // VAE_DOWNSCALE)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "channels": self.channels,
                "scale_factor": self.scale_factor, "shift": self.shift,
                "vae_scale": self.vae_scale, "latent_dim": self.latent_dim}


#: 命名 latent 格式 (键为规范名; 别名在 get_latent_format 中处理)。
LATENT_FORMATS: Dict[str, LatentFormat] = {
    "sd15": LatentFormat("sd15", 4, 0.18215, vae_scale=0.18215),
    "sdxl": LatentFormat("sdxl", 4, 0.13025, vae_scale=0.13025),
    "sd3": LatentFormat("sd3", 16, 1.5305, vae_scale=1.5305),
    "flux": LatentFormat("flux", 16, 0.3611, shift=0.1159, vae_scale=0.3611),
    "flux_schnell": LatentFormat("flux_schnell", 16, 0.3611, shift=0.1159,
                                 vae_scale=0.3611),
}

_ALIASES = {
    "sd": "sd15", "sd1": "sd15", "sd1.5": "sd15", "sd15": "sd15",
    "stable-diffusion": "sd15", "stable_diffusion": "sd15",
    "sdxl": "sdxl", "sd-xl": "sdxl", "sdxl-base": "sdxl",
    "sd3": "sd3", "sd-3": "sd3", "stable-diffusion-3": "sd3",
    "flux": "flux", "flux-dev": "flux", "flux-dev": "flux",
    "flux-schnell": "flux_schnell", "flux_schnell": "flux_schnell",
}


def get_latent_format(name: str) -> LatentFormat:
    """按名称/别名取 latent 格式; 未知名称 fail-closed。"""
    key = str(name or "sd15").strip().lower()
    key = _ALIASES.get(key, key)
    fmt = LATENT_FORMATS.get(key)
    if fmt is None:
        raise LocalBackendError(
            f"未知 latent 格式 {name!r} (可用: {', '.join(sorted(LATENT_FORMATS))})")
    return fmt


def detect_latent_format(channels: int, scale_factor: Optional[float] = None) -> LatentFormat:
    """按通道数 (和可选缩放) 猜测 latent 格式。

    * 16 通道 + 缩放 ≈0.3611 → Flux; ≈1.53 → SD3;
    * 4 通道 + 缩放 ≈0.13025 → SDXL; 其他 4 通道 → SD1.5。
    无法识别时返回 SD1.5 (保守但可运行), 由调用方在清单里显式覆盖。
    """
    ch = int(channels or 4)
    scale = float(scale_factor) if scale_factor else 0.0
    if ch == 16:
        if scale and abs(scale - 0.3611) < 0.02:
            return LATENT_FORMATS["flux"]
        return LATENT_FORMATS["sd3"]
    if ch == 4 and scale and abs(scale - 0.13025) < 0.01:
        return LATENT_FORMATS["sdxl"]
    return LATENT_FORMATS["sd15"]


def latent_preview(latent: Any, fmt: LatentFormat, *,
                   size: Optional[Tuple[int, int]] = None) -> Any:
    """把 latent 渲染成预览 RGB 图 (PIL), 供工作台缩略图。

    latent 是模型空间张量; 取前 3 通道, 逐通道 min-max 归一化到 0..255。
    4 通道时用前 3 通道; 16 通道 (Flux) 取前 3 通道 (仅为可视化, 非真实解码)。
    """
    np = require_numpy()
    Image = require_pillow()
    arr = np.asarray(latent, dtype=np.float32)
    if arr.ndim == 4:
        arr = arr[0]
    if arr.ndim == 3:
        arr = arr[:3] if arr.shape[0] >= 3 else np.repeat(arr[:1], 3, axis=0)
        if arr.shape[0] < 3:
            arr = np.repeat(arr[:1], 3, axis=0)
        # (3, H, W) → (H, W, 3)
        arr = np.transpose(arr, (1, 2, 0))
    elif arr.ndim == 2:
        arr = np.repeat(arr[:, :, None], 3, axis=2)
    else:
        raise LocalBackendError(f"latent_preview 不支持的张量形状: {arr.shape}")
    out = np.zeros_like(arr, dtype=np.uint8)
    for c in range(min(3, arr.shape[2])):
        ch = arr[:, :, c]
        lo, hi = float(ch.min()), float(ch.max())
        if hi - lo < 1e-6:
            out[:, :, c] = 128
        else:
            out[:, :, c] = np.clip((ch - lo) / (hi - lo) * 255.0, 0, 255).astype(np.uint8)
    img = Image.fromarray(out, mode="RGB")
    if size:
        img = img.resize(size, Image.BILINEAR)
    return img
