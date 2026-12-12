# -*- coding: utf-8 -*-
"""PyTorch / TorchScript 扩散推理内核 —— 自研本地后端的第二条执行路径。

与 ``onnx_backend`` 共用同一套模型清单、latent 格式、采样器与条件语义, 区别只在
**执行内核**:

  * ONNX 后端: onnxruntime.InferenceSession, 适合跨平台部署;
  * TorchScript 后端: ``torch.jit.load`` 加载 ``.pt``/``.pth``, 适合已有
    PyTorch 导出物 / 需要 GPU 原生执行的环境。

模型清单格式: ``tuan-torchscript-diffusion/v1`` (字段与 ONNX 版一致):

```json
{
  "format": "tuan-torchscript-diffusion/v1",
  "name": "my-ts-sd15",
  "latent_format": "sd15",
  "prediction_type": "epsilon",
  "timestep_mode": "sigma",
  "components": {
    "text_encoder": "text_encoder.pt",
    "unet": "unet.pt",
    "vae_decoder": "vae_decoder.pt",
    "vae_encoder": "vae_encoder.pt"
  },
  "tokenizer": {"type": "clip", "path": "tokenizer"}
}
```

TorchScript 模型通常带固定 batch/尺寸 (trace 的产物); 本后端在 VAE 编解码时
按单样本循环, 在 UNet 上按 CFG 批量调用, 尽量兼容常见导出。

诚实边界: 只支持 TorchScript (``torch.jit.load``); 原始 ``.safetensors``
checkpoint 需要先导出 TorchScript 或 ONNX (原生 checkpoint 加载器后续补)。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .conditions import Conditioning
from .latent_formats import LatentFormat, get_latent_format
from .model_management import (
    LocalBackendError,
    default_device,
    require_numpy,
    require_pillow,
    require_torch,
    soft_empty_cache,
)
from .onnx_backend import ModelManifest, _load_tokenizer, load_manifest
from .samplers import cfg_model_fn, get_sigmas, sample

__all__ = ["TorchScriptDiffusionModel", "load_torchscript_model"]


def _first_tensor(out: Any) -> Any:
    """从 TorchScript 输出 (Tensor / tuple / list / dict) 取第一个张量。"""
    torch = require_torch()
    if isinstance(out, torch.Tensor):
        return out
    if isinstance(out, dict):
        for key in ("last_hidden_state", "sample", "out", "image", "latent",
                    "hidden_states", "noise_pred"):
            val = out.get(key)
            if isinstance(val, torch.Tensor):
                return val
        for val in out.values():
            if isinstance(val, torch.Tensor):
                return val
    if isinstance(out, (tuple, list)):
        for val in out:
            if isinstance(val, torch.Tensor):
                return val
    raise LocalBackendError(f"TorchScript 输出不含张量: {type(out).__name__}")


def _to_numpy(t: Any) -> Any:
    np = require_numpy()
    return t.detach().cpu().float().numpy()


class TorchScriptDiffusionModel:
    """一个 TorchScript 扩散模型 (CLIP + UNet + VAE)。接口与 ONNX 版一致。"""

    def __init__(self, manifest: ModelManifest, *,
                 device: Optional[str] = None) -> None:
        self.manifest = manifest
        self._latent: LatentFormat = get_latent_format(manifest.latent_format)
        self.device = str(device or default_device())
        self._modules: Dict[str, Any] = {}
        self._tokenizer: Optional[Callable[[str], Any]] = None

    # -- 模块加载 --------------------------------------------------------

    def _module(self, path: Optional[Path], label: str) -> Any:
        torch = require_torch()
        if path is None:
            raise LocalBackendError(f"{label} 未提供 (fail-closed)")
        key = str(path)
        if key in self._modules:
            return self._modules[key]
        if not path.is_file():
            raise LocalBackendError(f"{label} TorchScript 文件不存在: {path}")
        try:
            module = torch.jit.load(str(path), map_location=self.device)
        except Exception as exc:  # noqa: BLE001
            # Windows 中文路径下 torch.jit.load/save 会误报 "Parent directory ... does
            # not exist"; 复制到 ASCII 临时目录重试一次。
            if not str(path).isascii() and "Parent directory" in str(exc):
                try:
                    import shutil
                    import tempfile
                    base = Path("C:/Temp") if Path("C:/Temp").is_dir() else Path.cwd()
                    tmpdir = Path(tempfile.mkdtemp(prefix="tuan_ts_", dir=str(base)))
                    tmp = tmpdir / path.name
                    shutil.copy2(path, tmp)
                    module = torch.jit.load(str(tmp), map_location=self.device)
                except Exception as exc2:  # noqa: BLE001
                    raise LocalBackendError(
                        f"加载 {label} TorchScript 失败 (含 Unicode 路径回退): "
                        f"{path}: {exc2}") from exc2
            else:
                raise LocalBackendError(
                    f"加载 {label} TorchScript 失败: {path}: {exc}") from exc
        module.eval()
        try:
            module = module.to(self.device)
        except Exception:  # noqa: BLE001 - 部分脚本模块不支持 to()
            pass
        self._modules[key] = module
        return module

    def _tokenizer_fn(self) -> Callable[[str], Any]:
        if self._tokenizer is None:
            self._tokenizer = _load_tokenizer(self.manifest)
        return self._tokenizer

    # -- 文本编码 --------------------------------------------------------

    def text_encode(self, text: str) -> Any:
        np = require_numpy()
        torch = require_torch()
        module = self._module(self.manifest.text_encoder, "text_encoder")
        ids = np.asarray(self._tokenizer_fn()(text), dtype=np.int64)
        ids_t = torch.from_numpy(ids).to(self.device)
        try:
            with torch.no_grad():
                out = module(ids_t)
        except Exception as exc:  # noqa: BLE001
            raise LocalBackendError(f"文本编码失败: {exc}") from exc
        emb = _to_numpy(_first_tensor(out))
        skip_supported = False
        if emb.ndim == 4:
            skip = min(max(1, self.manifest.clip_skip), emb.shape[1])
            emb = emb[:, -skip]
            skip_supported = True
        elif emb.ndim == 2:
            emb = emb[:, None, :]
        elif emb.ndim != 3:
            raise LocalBackendError(f"文本编码输出形状不支持: {emb.shape}")
        if self.manifest.clip_skip > 1 and not skip_supported:
            raise LocalBackendError(
                "clip_skip > 1 需要文本编码器输出全部层 (4D); 当前只输出最终层")
        return emb

    def encode_prompts(self, prompt: str, negative: str = "") -> Tuple[Any, Any]:
        return self.text_encode(prompt), self.text_encode(negative or "")

    def encode_conditioning(self, prompt: str, **meta: Any) -> Conditioning:
        return Conditioning.from_tensor(self.text_encode(prompt), **meta)

    # -- 去噪 ------------------------------------------------------------

    def _timestep(self, batch: int, sigma: float) -> Any:
        torch = require_torch()
        value: Any
        if self.manifest.timestep_mode == "zero":
            value = 0
            dtype = torch.float32
        elif self.manifest.timestep_mode == "index":
            smax = max(1e-6, self.manifest.sigma_max)
            value = int(round(self.manifest.timestep_max * sigma / smax))
            value = max(0, min(self.manifest.timestep_max, value))
            dtype = torch.int64
        else:
            value = float(sigma)
            dtype = torch.float32
        return torch.full((batch,), value, dtype=dtype, device=self.device)

    def _call_unet(self, module: Any, x: Any, t: Any, cond: Any) -> Any:
        try:
            return module(x, t, cond)
        except TypeError:
            try:
                return module(x, t, encoder_hidden_states=cond)
            except TypeError:
                return module(x, t, context=cond)

    def denoise(self, x: Any, sigma: float, cond: Any = None, **_: Any) -> Any:
        np = require_numpy()
        torch = require_torch()
        if cond is None:
            raise LocalBackendError("TorchScript UNet 去噪缺少 cond (fail-closed)")
        module = self._module(self.manifest.unet, "unet")
        x_t = torch.from_numpy(np.asarray(x, dtype=np.float32)).to(self.device)
        cond_t = torch.from_numpy(np.asarray(cond, dtype=np.float32)).to(self.device)
        batch = int(x_t.shape[0])
        t = self._timestep(batch, float(sigma))
        try:
            with torch.no_grad():
                out = self._call_unet(module, x_t, t, cond_t)
        except Exception as first_exc:  # noqa: BLE001
            # 固定 batch 的 trace 模型在 CFG 下 batch=2 会失败 → 逐样本回退
            if batch <= 1:
                raise LocalBackendError(
                    f"TorchScript UNet 推理失败: {first_exc}") from first_exc
            try:
                with torch.no_grad():
                    outs = [self._call_unet(module, x_t[i:i + 1], t[i:i + 1],
                                            cond_t[i:i + 1])
                            for i in range(batch)]
                out = torch.cat([_first_tensor(o) for o in outs], dim=0)
            except Exception as exc:  # noqa: BLE001
                raise LocalBackendError(
                    f"TorchScript UNet 推理失败: {first_exc}; 逐样本回退也失败: {exc}"
                ) from exc
        pred = _to_numpy(_first_tensor(out))
        if pred.shape != np.asarray(x).shape:
            raise LocalBackendError(
                f"UNet 输出形状与输入不一致: {pred.shape} vs {np.asarray(x).shape}")
        ptype = self.manifest.prediction_type
        if ptype == "sample":
            return pred
        if ptype in ("v_prediction", "v"):
            alpha = 1.0 / float(np.sqrt(1.0 + float(sigma) ** 2))
            return alpha * np.asarray(x) - float(sigma) * pred
        if ptype == "flow":
            return np.asarray(x) - float(sigma) * pred
        return np.asarray(x) - float(sigma) * pred

    # -- 采样 ------------------------------------------------------------

    def sample(self, prompt: str = "", negative: str = "", *,
               width: int = 512, height: int = 512, steps: int = 20,
               cfg: float = 7.0, seed: Optional[int] = None,
               sampler_name: str = "euler", scheduler: str = "normal",
               denoise: float = 1.0, batch_size: int = 1,
               latents: Any = None, cond: Any = None, uncond: Any = None,
               callback: Optional[Callable[..., None]] = None) -> Dict[str, Any]:
        np = require_numpy()
        rng = np.random.default_rng(None if seed is None else int(seed))
        sigmas = get_sigmas(
            scheduler, int(steps), denoise=float(denoise),
            sigma_min=self.manifest.sigma_min,
            sigma_max=self.manifest.sigma_max,
            shift=self.manifest.shift)
        if latents is None:
            shape = self._latent.shape_for(width, height, batch_size)
            x = rng.standard_normal(shape).astype(np.float32) * float(sigmas[0])
        else:
            base = np.asarray(latents, dtype=np.float32)
            x = base + rng.standard_normal(base.shape).astype(np.float32) * float(sigmas[0])
        if cond is None:
            cond, uncond = self.encode_prompts(prompt, negative)
        elif uncond is None and float(cfg) > 1.0:
            uncond = self.text_encode(negative or "")
        model_fn = cfg_model_fn(self.denoise, cond,
                                uncond if float(cfg) > 1.0 else None, cfg)
        out = sample(model_fn, x, sigmas, sampler_name=sampler_name,
                     extra_args={"rng": rng}, callback=callback)
        return {"latent": out, "sigmas": sigmas, "seed": seed,
                "width": int(width), "height": int(height),
                "steps": int(steps), "cfg": float(cfg),
                "sampler": sampler_name, "scheduler": scheduler,
                "denoise": float(denoise)}

    # -- VAE -------------------------------------------------------------

    def decode(self, latent: Any) -> List[Any]:
        np = require_numpy()
        Image = require_pillow()
        torch = require_torch()
        module = self._module(self.manifest.vae_decoder, "vae_decoder")
        z = self._latent.process_out(np.asarray(latent, dtype=np.float32))
        imgs: List[Any] = []
        for i in range(z.shape[0]):
            z_t = torch.from_numpy(z[i:i + 1]).to(self.device)
            try:
                with torch.no_grad():
                    out = module(z_t)
            except Exception as exc:  # noqa: BLE001
                raise LocalBackendError(f"VAE 解码失败: {exc}") from exc
            arr = _to_numpy(_first_tensor(out))
            if arr.ndim != 4:
                raise LocalBackendError(f"VAE 解码输出形状不支持: {arr.shape}")
            if arr.shape[1] == 3:
                arr = np.transpose(arr, (0, 2, 3, 1))
            elif arr.shape[-1] != 3:
                raise LocalBackendError(f"VAE 解码输出不是 3 通道: {arr.shape}")
            lo = float(arr.min())
            if lo < -0.05:
                arr = (arr + 1.0) * 0.5
            arr = np.clip(arr, 0.0, 1.0)[0]
            imgs.append(Image.fromarray((arr * 255.0).astype(np.uint8), mode="RGB"))
        return imgs

    def encode_image(self, image: Any) -> Any:
        np = require_numpy()
        torch = require_torch()
        if self.manifest.vae_encoder is None:
            raise LocalBackendError("模型清单没有 vae_encoder (fail-closed)")
        module = self._module(self.manifest.vae_encoder, "vae_encoder")
        arr = np.asarray(image.convert("RGB"), dtype=np.float32) / 127.5 - 1.0
        arr = np.transpose(arr, (2, 0, 1))[None, ...]
        try:
            with torch.no_grad():
                out = module(torch.from_numpy(arr).to(self.device))
        except Exception as exc:  # noqa: BLE001
            raise LocalBackendError(f"VAE 编码失败: {exc}") from exc
        return self._latent.process_in(_to_numpy(_first_tensor(out)))

    # -- 端到端 ----------------------------------------------------------

    def text_to_image(self, prompt: str, negative: str = "", *,
                      width: int = 512, height: int = 512, steps: int = 20,
                      cfg: float = 7.0, seed: Optional[int] = None,
                      sampler_name: str = "euler", scheduler: str = "normal",
                      callback: Optional[Callable[..., None]] = None) -> Dict[str, Any]:
        result = self.sample(prompt, negative, width=width, height=height,
                             steps=steps, cfg=cfg, seed=seed,
                             sampler_name=sampler_name, scheduler=scheduler,
                             callback=callback)
        result["images"] = self.decode(result["latent"])
        soft_empty_cache()
        return result

    def image_to_image(self, image: Any, prompt: str, negative: str = "", *,
                       width: Optional[int] = None, height: Optional[int] = None,
                       steps: int = 20, cfg: float = 7.0, denoise: float = 0.75,
                       seed: Optional[int] = None,
                       sampler_name: str = "euler", scheduler: str = "normal",
                       callback: Optional[Callable[..., None]] = None) -> Dict[str, Any]:
        if width is None:
            width = int(getattr(image, "width", 512))
        if height is None:
            height = int(getattr(image, "height", 512))
        latents = self.encode_image(image)
        result = self.sample(prompt, negative, width=width, height=height,
                             steps=steps, cfg=cfg, seed=seed,
                             sampler_name=sampler_name, scheduler=scheduler,
                             denoise=denoise, latents=latents, callback=callback)
        result["images"] = self.decode(result["latent"])
        soft_empty_cache()
        return result

    # -- 状态 ------------------------------------------------------------

    def validate_components(self) -> Dict[str, Any]:
        m = self.manifest
        components: Dict[str, Any] = {}
        ok = True
        for key, path in (("text_encoder", m.text_encoder), ("unet", m.unet),
                          ("vae_decoder", m.vae_decoder),
                          ("vae_encoder", m.vae_encoder)):
            if path is None:
                components[key] = {"present": False}
                continue
            try:
                module = self._module(path, key)
                components[key] = {
                    "present": True, "backend": "torchscript",
                    "path": str(path),
                    "has_forward": hasattr(module, "forward"),
                }
            except LocalBackendError as exc:
                ok = False
                components[key] = {"present": True, "error": str(exc)}
        return {"ok": ok, "name": m.name, "backend": "torchscript",
                "components": components, "model_path": str(m.source or m.root)}

    def summary(self) -> Dict[str, Any]:
        return self.manifest.summary()

    def unload(self) -> None:
        self._modules.clear()
        self._tokenizer = None
        soft_empty_cache()


def load_torchscript_model(source: Any) -> TorchScriptDiffusionModel:
    """从清单路径/dict 加载 TorchScript 模型。"""
    manifest = load_manifest(source)
    return TorchScriptDiffusionModel(manifest)
