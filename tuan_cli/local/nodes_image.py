# -*- coding: utf-8 -*-
"""本地图像 / latent / 条件节点 —— 自研 ComfyUI 式节点族 (纯 numpy/Pillow)。

对标 ComfyUI 的 ImageScale / ImageCrop / ImageComposite / ImageBlend /
ImageInvert / ImageSharpen / ImageBlur / ImageToMask / MaskToImage /
MaskComposite / LatentUpscale / LatentComposite / ConditioningCombine 等,
独立实现, 不依赖 ComfyUI/diffusers。

所有节点输出 JSON 安全: 图片落 PNG, latent/conditioning 落 .npy。
缺少输入/未知参数一律 :class:`LocalBackendError` (fail-closed)。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .model_management import LocalBackendError, require_numpy, require_pillow
from .nodes_local import (
    _load_array,
    _save_array,
    _save_images,
    _workspace_of,
)

__all__ = ["IMAGE_NODE_TYPES", "exec_image_node"]

IMAGE_NODE_TYPES: tuple[str, ...] = (
    "local_image_load",
    "local_image_scale",
    "local_image_crop",
    "local_image_composite",
    "local_image_blend",
    "local_image_invert",
    "local_image_sharpen",
    "local_image_blur",
    "local_image_to_mask",
    "local_mask_to_image",
    "local_mask_composite",
    "local_mask_blur",
    "local_mask_grow",
    "local_mask_threshold",
    "local_mask_invert",
    "local_image_pad",
    "local_image_rotate",
    "local_latent_batch",
    "local_latent_upscale",
    "local_latent_composite",
    "local_latent_repeat",
    "local_conditioning_combine",
    "local_conditioning_average",
    "local_upscale_onnx",
)


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def _image_path(value: Any, workspace: str) -> str:
    from ..web.comfy_nodes import _image_path_from

    path = _image_path_from(value, workspace)
    if not path or not Path(path).is_file():
        raise LocalBackendError(f"缺有效输入图片: {value!r} (fail-closed)")
    return str(path)


def _load_rgba(value: Any, workspace: str):
    Image = require_pillow()
    return Image.open(_image_path(value, workspace)).convert("RGBA")


def _load_rgb(value: Any, workspace: str):
    Image = require_pillow()
    return Image.open(_image_path(value, workspace)).convert("RGB")


def _load_mask(value: Any, workspace: str):
    Image = require_pillow()
    return Image.open(_image_path(value, workspace)).convert("L")


def _save_one(img: Any, workspace: str, prefix: str) -> Dict[str, Any]:
    saved = _save_images([img], workspace, prefix)
    out = dict(saved[0])
    out.update({"image": out["out_path"]})
    return out


def _num(value: Any, default: float) -> float:
    """数值参数: 缺省才用默认; 0 是合法值 (不能用 ``x or default`` 吞掉)。"""
    return default if value in (None, "") else float(value)


def _bg_color(raw: Any) -> Tuple[int, int, int, int]:
    """把 ``#RRGGBB`` / ``#RRGGBBAA`` / ``black`` 解析成 RGBA 元组。"""
    s = str(raw or "black").strip().lower()
    named = {"black": (0, 0, 0, 255), "white": (255, 255, 255, 255),
             "red": (255, 0, 0, 255), "green": (0, 255, 0, 255),
             "blue": (0, 0, 255, 255), "transparent": (0, 0, 0, 0)}
    if s in named:
        return named[s]
    if s.startswith("#"):
        h = s[1:]
        try:
            if len(h) == 6:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
            if len(h) == 8:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16),
                        int(h[6:8], 16))
        except ValueError:
            pass
    raise LocalBackendError(f"无法解析颜色: {raw!r} (fail-closed)")


def _fit(img: Any, width: int, height: int, mode: str, bg: Tuple[int, int, int, int]):
    """按 mode 把图适配到目标画布: stretch/fit/crop/pad。"""
    Image = require_pillow()
    mode = str(mode or "stretch").lower()
    if mode not in ("stretch", "fit", "crop", "pad"):
        raise LocalBackendError(f"未知缩放模式: {mode} (stretch/fit/crop/pad)")
    if mode == "stretch":
        return img.resize((width, height), Image.LANCZOS)
    if mode == "fit":
        out = img.copy()
        out.thumbnail((width, height), Image.LANCZOS)
        return out
    # crop (cover) / pad (contain)
    src_w, src_h = img.size
    scale = max(width / src_w, height / src_h) if mode == "crop" else \
        min(width / src_w, height / src_h)
    nw, nh = max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale)))
    resized = img.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (width, height), bg)
    x = (width - nw) // 2
    y = (height - nh) // 2
    if mode == "crop":
        # 从 resized 中心裁一块贴到画布
        left = (nw - width) // 2
        top = (nh - height) // 2
        return resized.crop((left, top, left + width, top + height))
    canvas.alpha_composite(resized, (x, y))
    return canvas


# ---------------------------------------------------------------------------
# 图像节点
# ---------------------------------------------------------------------------

def _exec_image_load(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    """载入本地图片 (对齐 ComfyUI LoadImage)。"""
    Image = require_pillow()
    workspace = _workspace_of(ctx)
    path = _image_path(inputs.get("image") or node.params.get("image_path"), workspace)
    img = Image.open(path)
    from ..web.comfy_nodes import _media_rel

    return {"out_path": path, "image": path, "media_rel": _media_rel(workspace, path),
            "width": img.width, "height": img.height, "loaded": True}


def _exec_image_scale(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    img = _load_rgba(inputs.get("image") or node.params.get("image_path"), workspace)
    p = node.params
    width, height = int(p.get("width") or 0), int(p.get("height") or 0)
    factor = float(p.get("factor") or 0)
    if factor > 0 and not (width and height):
        width = max(1, int(round(img.width * factor)))
        height = max(1, int(round(img.height * factor)))
    if width <= 0 or height <= 0:
        raise LocalBackendError("local_image_scale 需 width+height 或 factor (fail-closed)")
    out = _fit(img, width, height, str(p.get("mode") or "stretch"),
               _bg_color(p.get("bg")))
    result = _save_one(out, workspace, "scale")
    result.update({"src_width": img.width, "src_height": img.height})
    return result


def _exec_image_crop(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    img = _load_rgba(inputs.get("image") or node.params.get("image_path"), workspace)
    p = node.params
    width, height = int(p.get("width") or 0), int(p.get("height") or 0)
    x, y = int(p.get("x") or 0), int(p.get("y") or 0)
    if width <= 0 or height <= 0:
        raise LocalBackendError("local_image_crop 需 width+height (fail-closed)")
    x = max(0, min(x, max(0, img.width - width)))
    y = max(0, min(y, max(0, img.height - height)))
    out = img.crop((x, y, x + width, y + height))
    if str(p.get("mode") or "crop").lower() == "pad":
        canvas = require_pillow().new("RGBA", (width, height), _bg_color(p.get("bg")))
        canvas.alpha_composite(out)
        out = canvas
    return _save_one(out, workspace, "crop")


def _exec_image_composite(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    base = _load_rgba(inputs.get("image") or inputs.get("destination"), workspace)
    overlay = _load_rgba(inputs.get("overlay") or inputs.get("source"), workspace)
    if overlay.size != base.size:
        overlay = overlay.resize(base.size, require_pillow().LANCZOS)
    opacity = _num(node.params.get("opacity",
                                   node.params.get("factor")), 1.0)
    opacity = min(1.0, max(0.0, opacity))
    mask_raw = inputs.get("mask") or node.params.get("mask_path")
    if mask_raw:
        mask = _load_mask(mask_raw, workspace).resize(base.size, require_pillow().LANCZOS)
    else:
        mask = require_pillow().new("L", base.size, int(round(opacity * 255)))
    out = base.copy()
    out.paste(overlay, (0, 0), mask)
    return _save_one(out, workspace, "composite")


def _exec_image_blend(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    Image = require_pillow()
    workspace = _workspace_of(ctx)
    a = _load_rgb(inputs.get("image1") or inputs.get("image_a"), workspace)
    b = _load_rgb(inputs.get("image2") or inputs.get("image_b"), workspace)
    if a.size != b.size:
        b = b.resize(a.size, Image.LANCZOS)
    factor = min(1.0, max(0.0, _num(node.params.get("factor"), 0.5)))
    return _save_one(Image.blend(a, b, factor), workspace, "blend")


def _exec_image_invert(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import ImageOps

    workspace = _workspace_of(ctx)
    img = _load_rgb(inputs.get("image") or node.params.get("image_path"), workspace)
    return _save_one(ImageOps.invert(img), workspace, "invert")


def _exec_image_sharpen(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import ImageFilter

    workspace = _workspace_of(ctx)
    img = _load_rgb(inputs.get("image") or node.params.get("image_path"), workspace)
    p = node.params
    radius = _num(p.get("radius"), 2.0)
    percent = int(_num(p.get("percent"), 150))
    threshold = int(_num(p.get("threshold"), 3))
    out = img.filter(ImageFilter.UnsharpMask(radius=radius, percent=percent,
                                             threshold=threshold))
    return _save_one(out, workspace, "sharpen")


def _exec_image_blur(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import ImageFilter

    workspace = _workspace_of(ctx)
    img = _load_rgb(inputs.get("image") or node.params.get("image_path"), workspace)
    radius = _num(node.params.get("radius"), 2.0)
    if radius <= 0:
        raise LocalBackendError("local_image_blur radius 必须 > 0 (fail-closed)")
    return _save_one(img.filter(ImageFilter.GaussianBlur(radius=radius)),
                     workspace, "blur")


def _exec_image_to_mask(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import ImageOps

    workspace = _workspace_of(ctx)
    img = _load_rgba(inputs.get("image") or node.params.get("image_path"), workspace)
    channel = str(node.params.get("channel") or "luma").lower()
    if channel == "alpha":
        mask = img.split()[-1]
    elif channel == "red":
        mask = img.split()[0]
    elif channel == "green":
        mask = img.split()[1]
    elif channel == "blue":
        mask = img.split()[2]
    elif channel in ("luma", "gray", "grey"):
        mask = img.convert("L")
    else:
        raise LocalBackendError(f"未知通道: {channel} (luma/alpha/r/g/b)")
    if bool(node.params.get("invert")):
        mask = ImageOps.invert(mask)
    return _save_one(mask.convert("RGB"), workspace, "mask")


def _exec_mask_to_image(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    mask = _load_mask(inputs.get("mask") or node.params.get("mask_path"), workspace)
    return _save_one(mask.convert("RGB"), workspace, "mask_img")


def _exec_mask_composite(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import ImageChops

    workspace = _workspace_of(ctx)
    a = _load_mask(inputs.get("mask1") or inputs.get("mask_a"), workspace)
    b = _load_mask(inputs.get("mask2") or inputs.get("mask_b"), workspace)
    if a.size != b.size:
        b = b.resize(a.size, require_pillow().LANCZOS)
    op = str(node.params.get("op") or "union").lower()
    ops = {
        "union": ImageChops.lighter,
        "or": ImageChops.lighter,
        "intersect": ImageChops.darker,
        "and": ImageChops.darker,
        "subtract": ImageChops.subtract,
        "xor": ImageChops.difference,
    }
    fn = ops.get(op)
    if fn is None:
        raise LocalBackendError(f"未知 mask 组合: {op} (union/intersect/subtract/xor)")
    return _save_one(fn(a, b).convert("RGB"), workspace, "mask_combine")


# ---------------------------------------------------------------------------
# latent / conditioning 节点
# ---------------------------------------------------------------------------

def _exec_mask_blur(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import ImageFilter
    workspace = _workspace_of(ctx)
    mask = _load_mask(inputs.get("mask") or node.params.get("mask_path"), workspace)
    radius = _num(node.params.get("radius"), 4.0)
    if radius <= 0:
        raise LocalBackendError("local_mask_blur radius 必须 > 0 (fail-closed)")
    return _save_one(mask.filter(ImageFilter.GaussianBlur(radius)).convert("RGB"),
                     workspace, "mask_blur")


def _exec_mask_grow(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import ImageFilter
    workspace = _workspace_of(ctx)
    mask = _load_mask(inputs.get("mask") or node.params.get("mask_path"), workspace)
    radius = int(_num(node.params.get("radius"), 4))
    if radius <= 0:
        raise LocalBackendError("local_mask_grow radius 必须 > 0 (fail-closed)")
    size = max(3, 2 * radius + 1)
    return _save_one(mask.filter(ImageFilter.MaxFilter(size)).convert("RGB"),
                     workspace, "mask_grow")


def _exec_mask_threshold(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    mask = _load_mask(inputs.get("mask") or node.params.get("mask_path"), workspace)
    threshold = int(_num(node.params.get("threshold"), 128))
    threshold = max(0, min(255, threshold))
    out = mask.point(lambda p: 255 if p >= threshold else 0)
    return _save_one(out.convert("RGB"), workspace, "mask_thr")


def _exec_mask_invert(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import ImageOps
    workspace = _workspace_of(ctx)
    mask = _load_mask(inputs.get("mask") or node.params.get("mask_path"), workspace)
    return _save_one(ImageOps.invert(mask).convert("RGB"), workspace, "mask_inv")


def _exec_image_pad(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    Image = require_pillow()
    workspace = _workspace_of(ctx)
    img = _load_rgba(inputs.get("image") or node.params.get("image_path"), workspace)
    p = node.params
    width, height = int(p.get("width") or 0), int(p.get("height") or 0)
    if width <= 0 or height <= 0:
        raise LocalBackendError("local_image_pad 需 width+height (fail-closed)")
    x, y = int(p.get("x") or 0), int(p.get("y") or 0)
    canvas = Image.new("RGBA", (width, height), _bg_color(p.get("bg")))
    canvas.alpha_composite(img, (x, y))
    return _save_one(canvas, workspace, "pad")


def _exec_image_rotate(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    Image = require_pillow()
    workspace = _workspace_of(ctx)
    img = _load_rgba(inputs.get("image") or node.params.get("image_path"), workspace)
    angle = int(_num(node.params.get("angle"), 0))
    if angle % 90 != 0:
        raise LocalBackendError("local_image_rotate angle 需为 90 的倍数 (fail-closed)")
    angle %= 360
    if angle:
        img = img.rotate(-angle, expand=True)  # 顺时针
    flip = str(node.params.get("flip") or "").lower()
    if flip in ("h", "horizontal"):
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    elif flip in ("v", "vertical"):
        img = img.transpose(Image.FLIP_TOP_BOTTOM)
    elif flip not in ("", "none"):
        raise LocalBackendError("local_image_rotate flip 需为 h/v (fail-closed)")
    return _save_one(img, workspace, "rotate")


def _exec_latent_batch(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    np = require_numpy()
    workspace = _workspace_of(ctx)
    arrays = []
    for key in ("latent1", "latent2", "latent3", "latent4"):
        if inputs.get(key):
            arrays.append(np.asarray(_load_array(inputs[key], workspace), dtype=np.float32))
    if not arrays:
        raw = node.params.get("latents")
        if isinstance(raw, list):
            arrays = [np.asarray(_load_array(v, workspace), dtype=np.float32) for v in raw]
    if not arrays:
        raise LocalBackendError("local_latent_batch 无 latent 输入 (fail-closed)")
    shape = arrays[0].shape[1:]
    if any(a.shape[1:] != shape for a in arrays):
        raise LocalBackendError("latent 除 batch 维外形状必须一致 (fail-closed)")
    out = np.concatenate(arrays, axis=0)
    return {"latent_path": _save_array(out, workspace, "latent_batch"),
            "shape": list(out.shape), "count": len(arrays)}


def _exec_latent_upscale(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    np = require_numpy()
    workspace = _workspace_of(ctx)
    latent = _load_array(inputs.get("latent") or node.params.get("latent_path"),
                         workspace)
    p = node.params
    factor = float(p.get("factor") or 0)
    if factor <= 1.0:
        raise LocalBackendError("local_latent_upscale factor 必须 > 1 (fail-closed)")
    arr = np.asarray(latent, dtype=np.float32)
    if arr.ndim != 4:
        raise LocalBackendError(f"latent 形状需为 [B,C,H,W] (收到 {arr.shape})")
    b, c, h, w = arr.shape
    nh, nw = max(1, int(round(h * factor))), max(1, int(round(w * factor)))
    # 双线性插值 (逐通道)
    y = np.linspace(0, h - 1, nh, dtype=np.float32)
    x = np.linspace(0, w - 1, nw, dtype=np.float32)
    y0, y1 = np.floor(y).astype(int), np.ceil(y).astype(int)
    x0, x1 = np.floor(x).astype(int), np.ceil(x).astype(int)
    wy, wx = (y - y0)[None, :, None], (x - x0)[None, None, :]
    top = arr[:, :, y0, :][:, :, :, x0] * (1 - wx) + arr[:, :, y0, :][:, :, :, x1] * wx
    bot = arr[:, :, y1, :][:, :, :, x0] * (1 - wx) + arr[:, :, y1, :][:, :, :, x1] * wx
    out = top * (1 - wy) + bot * wy
    return {"latent_path": _save_array(out.astype(np.float32), workspace, "latent_up"),
            "shape": list(out.shape), "src_shape": list(arr.shape),
            "width": nw * 8, "height": nh * 8}


def _exec_latent_composite(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    np = require_numpy()
    workspace = _workspace_of(ctx)
    a = np.asarray(_load_array(inputs.get("latent1") or inputs.get("latent_a"),
                               workspace), dtype=np.float32)
    b = np.asarray(_load_array(inputs.get("latent2") or inputs.get("latent_b"),
                               workspace), dtype=np.float32)
    if a.shape != b.shape:
        raise LocalBackendError(f"latent 形状不一致: {a.shape} vs {b.shape}")
    factor = min(1.0, max(0.0, _num(node.params.get("factor"), 0.5)))
    out = (1.0 - factor) * a + factor * b
    return {"latent_path": _save_array(out, workspace, "latent_mix"),
            "shape": list(out.shape), "factor": factor}


def _exec_latent_repeat(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    np = require_numpy()
    workspace = _workspace_of(ctx)
    arr = np.asarray(_load_array(inputs.get("latent") or node.params.get("latent_path"),
                                 workspace), dtype=np.float32)
    count = max(1, int(node.params.get("batch_size") or 1))
    out = np.repeat(arr, count, axis=0)
    return {"latent_path": _save_array(out, workspace, "latent_rep"),
            "shape": list(out.shape), "batch_size": count}


def _load_cond(value: Any, workspace: str) -> Tuple[Any, Optional[Any]]:
    """从 local_clip_encode 输出加载 (cond, uncond) 数组。"""
    if isinstance(value, dict):
        cond_path = value.get("cond_path")
        uncond_path = value.get("uncond_path")
        if not cond_path:
            raise LocalBackendError("conditioning 缺 cond_path (fail-closed)")
        cond = _load_array(cond_path, workspace)
        uncond = _load_array(uncond_path, workspace) if uncond_path else None
        return cond, uncond
    raise LocalBackendError("conditioning 输入需为 local_clip_encode 输出 (fail-closed)")


def _exec_conditioning_combine(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    np = require_numpy()
    workspace = _workspace_of(ctx)
    a, ua = _load_cond(inputs.get("conditioning1") or inputs.get("conditioning_a"),
                       workspace)
    b, ub = _load_cond(inputs.get("conditioning2") or inputs.get("conditioning_b"),
                       workspace)
    if a.shape != b.shape:
        raise LocalBackendError(f"conditioning 形状不一致: {a.shape} vs {b.shape}")
    ratio = min(1.0, max(0.0, _num(node.params.get("ratio"), 0.5)))
    cond = (1.0 - ratio) * a + ratio * b
    result = {"cond_path": _save_array(cond, workspace, "cond_mix"),
              "seq_len": int(cond.shape[1]), "dim": int(cond.shape[2]),
              "ratio": ratio}
    if ua is not None and ub is not None and ua.shape == ub.shape:
        result["uncond_path"] = _save_array((1.0 - ratio) * ua + ratio * ub,
                                            workspace, "uncond_mix")
    return result


def _exec_conditioning_average(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    np = require_numpy()
    workspace = _workspace_of(ctx)
    values = []
    for key in ("conditioning1", "conditioning2", "conditioning3", "conditioning4"):
        if inputs.get(key):
            values.append(inputs[key])
    if not values:
        raw = node.params.get("conditionings")
        if isinstance(raw, list):
            values = raw
    if not values:
        raise LocalBackendError("local_conditioning_average 无 conditioning 输入 (fail-closed)")
    conds, unconds = [], []
    for v in values:
        c, u = _load_cond(v, workspace)
        conds.append(np.asarray(c, dtype=np.float32))
        unconds.append(None if u is None else np.asarray(u, dtype=np.float32))
    shape = conds[0].shape
    if any(c.shape != shape for c in conds):
        raise LocalBackendError("conditioning 形状不一致, 无法平均")
    cond = sum(conds) / float(len(conds))
    result = {"cond_path": _save_array(cond, workspace, "cond_avg"),
              "seq_len": int(cond.shape[1]), "dim": int(cond.shape[2]),  # type: ignore[union-attr]
              "count": len(conds)}
    if all(u is not None and u.shape == shape for u in unconds):
        uncond = sum(unconds) / float(len(unconds))  # type: ignore[arg-type]
        result["uncond_path"] = _save_array(uncond, workspace, "uncond_avg")
    return result


# ---------------------------------------------------------------------------
# 本地 ONNX 超分 (Real-ESRGAN 等通用 upscaler)
# ---------------------------------------------------------------------------

_UPSCALER_CACHE: Dict[str, Any] = {}


def _upscaler_session(model_path: str) -> Any:
    path = Path(model_path).expanduser().resolve()
    key = str(path)
    if key in _UPSCALER_CACHE:
        return _UPSCALER_CACHE[key]
    if not path.is_file():
        raise LocalBackendError(f"超分模型不存在: {path} (fail-closed)")
    try:
        import onnxruntime as ort
    except ImportError as exc:  # pragma: no cover
        raise LocalBackendError("需要 onnxruntime (pip install onnxruntime)") from exc
    from .model_management import default_ort_providers, make_session_options

    try:
        sess = ort.InferenceSession(str(path),
                                    sess_options=make_session_options(),
                                    providers=default_ort_providers())
    except Exception as exc:  # noqa: BLE001
        raise LocalBackendError(f"加载超分模型失败: {exc}") from exc
    _UPSCALER_CACHE[key] = sess
    return sess


def _infer_upscale(sess: Any, arr: Any, input_name: str, rng: str) -> Any:
    """对 1CHW 输入跑一次超分推理, 返回 1HWC float [0,1]。"""
    np = require_numpy()
    x = arr
    if rng in ("-1-1", "minus1", "pm1"):
        x = x * 2.0 - 1.0
    try:
        out = sess.run(None, {input_name: x})[0]
    except Exception as exc:  # noqa: BLE001
        raise LocalBackendError(f"超分推理失败: {exc}") from exc
    out = np.asarray(out, dtype=np.float32)
    if out.ndim != 4:
        raise LocalBackendError(f"超分输出形状不支持: {out.shape}")
    if out.shape[1] == 3:
        out = np.transpose(out, (0, 2, 3, 1))
    elif out.shape[-1] != 3:
        raise LocalBackendError(f"超分输出不是 3 通道: {out.shape}")
    if float(out.min()) < -0.05:
        out = (out + 1.0) * 0.5
    return np.clip(out, 0.0, 1.0)[0]


def _exec_upscale_onnx(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    np = require_numpy()
    Image = require_pillow()
    workspace = _workspace_of(ctx)
    img = _load_rgb(inputs.get("image") or node.params.get("image_path"), workspace)
    model_path = str(node.params.get("model_path") or inputs.get("model_path") or "")
    if not model_path:
        raise LocalBackendError("local_upscale_onnx 缺 model_path (fail-closed)")
    sess = _upscaler_session(model_path)
    inputs_meta = list(sess.get_inputs())
    input_name = inputs_meta[0].name
    arr = np.asarray(img, dtype=np.float32) / 255.0
    arr = np.transpose(arr, (2, 0, 1))[None, ...]  # 1CHW
    rng = str(node.params.get("input_range") or "0-1").lower()

    # 分块 (tiled) 推理: 超大图整图推理会爆显存。tile_size>0 且图片任一边超过
    # tile_size 时, 按 tile + halo 切块推理, 再裁边拼回整图 (ComfyUI 同款策略)。
    tile_size = int(_num(node.params.get("tile_size"), 0))
    H, W = arr.shape[2], arr.shape[3]
    if tile_size > 0 and max(H, W) > tile_size:
        # halo 默认取 tile_size//4 (>=4), 保证核心区有内容且边界连续。
        tile_pad = int(_num(node.params.get("tile_pad"), max(4, tile_size // 4)))
        if tile_pad < 1 or tile_pad * 2 >= tile_size:
            raise LocalBackendError(f"无效 tile 参数: tile_size={tile_size}, tile_pad={tile_pad}")
        out = _upscale_tiled(sess, arr, input_name, rng, tile_size, tile_pad, H, W)
    else:
        out = _infer_upscale(sess, arr, input_name, rng)

    result = _save_one(Image.fromarray((out * 255.0).astype(np.uint8), mode="RGB"),
                       workspace, "upscale")
    result.update({"src_width": img.width, "src_height": img.height,
                   "scale": round(result["width"] / max(1, img.width), 3)})
    return result


def _upscale_tiled(sess: Any, arr: Any, input_name: str, rng: str,
                   tile_size: int, tile_pad: int, H: int, W: int) -> Any:
    """分块超分: 每个 tile 加 halo 推理后裁回核心, 拼回整图。

    超大图整图推理会爆显存 (CHANGELOG 记录的已知边界)。策略对标 ComfyUI:
    tile 网格按 ``tile_size`` 切, 每块四周扩 ``tile_pad`` 像素 halo 再送推理,
    取回核心区贴回画布 —— 局部操作 (Real-ESRGAN 等有限感受野) 下核心区结果
    与整图推理逐像素一致, halo 只用于边界连续性, 不参与输出。

    实现要点: 所有 tile 统一 pad 到同一固定尺寸, 因此输出尺寸一致; 先用首
    tile (左上角) 探测输出尺寸定出放大倍数, 再逐块回填。边界不足处以边缘
    复制 (edge) 补齐 halo。
    """
    np = require_numpy()
    pad = tile_pad
    ts = tile_size

    def _pad_block(block: Any, target_h: int, target_w: int) -> Any:
        """把 tile 块边缘复制到固定尺寸 (halo 不足处补边缘像素)。"""
        bh, bw = block.shape[2], block.shape[3]
        if bh == target_h and bw == target_w:
            return block
        return np.pad(block, ((0, 0), (0, 0),
                              (0, max(0, target_h - bh)),
                              (0, max(0, target_w - bw))), mode="edge")

    def _block_at(y0: int, x0: int) -> Any:
        """取源图核心区 [y0..y0+ts]x[x0..x0+ts] 加 halo 的块。

        返回 ``(block, core_off_y, core_off_x)``: block 为固定尺寸
        ``(ts+2*pad, ts+2*pad)`` 的输入, 核心区在 block 内的偏移为
        ``(core_off_y, core_off_x)``。非边界 tile 核心偏移恒为 ``pad``;
        边界 tile 因源区间被裁剪, 核心偏移 = 源区间到核心区起点的距离。
        """
        sy0, sx0 = max(0, y0 - pad), max(0, x0 - pad)
        sy1, sx1 = min(H, y0 + ts + pad), min(W, x0 + ts + pad)
        block = _pad_block(arr[:, :, sy0:sy1, sx0:sx1], ts + 2 * pad, ts + 2 * pad)
        core_off_y = y0 - sy0
        core_off_x = x0 - sx0
        return block, core_off_y, core_off_x

    # 首 tile 探测输出尺寸 -> 放大倍数。
    probe, _, _ = _block_at(0, 0)
    pout = _infer_upscale(sess, probe, input_name, rng)
    oh, ow = pout.shape[0], pout.shape[1]
    scale_y = oh / (ts + 2 * pad)
    scale_x = ow / (ts + 2 * pad)
    ch, cw = int(round(H * scale_y)), int(round(W * scale_x))
    canvas = np.zeros((ch, cw, 3), dtype=np.float32)
    for y0 in range(0, H, ts):
        for x0 in range(0, W, ts):
            block, co_y, co_x = _block_at(y0, x0)
            out = _infer_upscale(sess, block, input_name, rng)
            # 核心区在输出里的偏移 = 核心偏移 x 放大倍数。
            oy, ox = int(round(co_y * scale_y)), int(round(co_x * scale_x))
            gy0, gy1 = int(round(y0 * scale_y)), \
                min(ch, int(round((y0 + ts) * scale_y)))
            gx0, gx1 = int(round(x0 * scale_x)), \
                min(cw, int(round((x0 + ts) * scale_x)))
            # 核心区大小 (输出空间) = 目标区大小。
            canvas[gy0:gy1, gx0:gx1] = out[oy:oy + (gy1 - gy0), ox:ox + (gx1 - gx0)]
    return canvas


# ---------------------------------------------------------------------------
# 分发
# ---------------------------------------------------------------------------

_DISPATCH = {
    "local_image_load": _exec_image_load,
    "local_image_scale": _exec_image_scale,
    "local_image_crop": _exec_image_crop,
    "local_image_composite": _exec_image_composite,
    "local_image_blend": _exec_image_blend,
    "local_image_invert": _exec_image_invert,
    "local_image_sharpen": _exec_image_sharpen,
    "local_image_blur": _exec_image_blur,
    "local_image_to_mask": _exec_image_to_mask,
    "local_mask_to_image": _exec_mask_to_image,
    "local_mask_composite": _exec_mask_composite,
    "local_mask_blur": _exec_mask_blur,
    "local_mask_grow": _exec_mask_grow,
    "local_mask_threshold": _exec_mask_threshold,
    "local_mask_invert": _exec_mask_invert,
    "local_image_pad": _exec_image_pad,
    "local_image_rotate": _exec_image_rotate,
    "local_latent_batch": _exec_latent_batch,
    "local_latent_upscale": _exec_latent_upscale,
    "local_latent_composite": _exec_latent_composite,
    "local_latent_repeat": _exec_latent_repeat,
    "local_conditioning_combine": _exec_conditioning_combine,
    "local_conditioning_average": _exec_conditioning_average,
    "local_upscale_onnx": _exec_upscale_onnx,
}


def exec_image_node(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Any:
    fn = _DISPATCH.get(node.ntype)
    if fn is None:
        raise LocalBackendError(f"未知图像节点类型: {node.ntype} (fail-closed)")
    return fn(node, inputs, ctx)
