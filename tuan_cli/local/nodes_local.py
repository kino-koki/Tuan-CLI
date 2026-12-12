# -*- coding: utf-8 -*-
"""本地推理节点 —— 把自研 ONNX 内核接入 Tuan 数据流图。

对标 ComfyUI 的 CheckpointLoader / CLIPTextEncode / EmptyLatentImage /
KSampler / VAEDecode / VAEEncode / LoadImage / SaveImage, 独立实现:

  * ``local_model_scan``      扫描本地模型清单;
  * ``local_checkpoint_loader`` 加载模型 (返回路径/清单, 不返回对象);
  * ``local_clip_encode``     文本 → conditioning embedding (.npy);
  * ``local_empty_latent``    空 latent (.npy);
  * ``local_ksampler``        去噪采样 → latent (.npy);
  * ``local_vae_decode``      latent → PNG;
  * ``local_vae_encode``      图片 → latent (.npy);
  * ``local_t2i`` / ``local_img2img`` 一步出图;
  * ``local_model_info``      模型摘要。

## 为什么用 .npy 承载中间张量

节点结果会经 ``/api/graph/run`` 以 JSON 返回前端; numpy 数组无法 JSON 序列化。
latent/conditioning 落盘为 ``<workspace>/media/.arrays/*.npy``, 节点间传路径,
既保证 JSON 安全, 也让缓存/异步运行可复用。张量文件是中间产物, 可随时清理。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .model_management import LocalBackendError, require_numpy
from .onnx_backend import (
    ModelManifest,
    OnnxDiffusionModel,
    discover_models,
    load_manifest,
)

__all__ = [
    "LOCAL_NODE_TYPES",
    "exec_local_node",
    "load_local_model",
    "unload_local_models",
]

#: 本模块提供的节点类型 (供 suite_exec_fn / 前端调色板注册)。
LOCAL_NODE_TYPES: tuple[str, ...] = (
    "local_model_scan",
    "local_checkpoint_loader",
    "local_clip_encode",
    "local_empty_latent",
    "local_ksampler",
    "local_vae_decode",
    "local_vae_encode",
    "local_t2i",
    "local_img2img",
    "local_inpaint",
    "local_frames_t2i",
    "local_frames_i2i",
    "local_model_info",
    "local_model_validate",
)

_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: Dict[str, Any] = {}


# ---------------------------------------------------------------------------
# 模型缓存 / 路径工具
# ---------------------------------------------------------------------------

def load_local_model(model_path: str, *,
                     providers: Optional[List[str]] = None) -> Any:
    """按清单路径加载并缓存模型 (ONNX 或 TorchScript, 由清单 format 决定)。"""
    key = str(Path(str(model_path)).resolve())
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(key)
        if cached is not None:
            return cached
        manifest = load_manifest(key)
        if "torchscript" in manifest.format:
            from .torch_backend import TorchScriptDiffusionModel
            model: Any = TorchScriptDiffusionModel(manifest)
        else:
            model = OnnxDiffusionModel(manifest, providers=providers)
        _MODEL_CACHE[key] = model
        return model


def unload_local_models() -> int:
    """卸载所有缓存模型, 返回卸载数量。"""
    with _MODEL_LOCK:
        count = len(_MODEL_CACHE)
        for model in _MODEL_CACHE.values():
            try:
                model.unload()
            except Exception:  # noqa: BLE001 - 卸载失败不阻断
                pass
        _MODEL_CACHE.clear()
        return count


def _workspace_of(ctx: Dict[str, Any]) -> str:
    graph = ctx.get("graph")
    return getattr(graph, "workspace", None) or "."


def _array_dir(workspace: str) -> Path:
    d = Path(workspace) / "media" / ".arrays"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sampling_callback(ctx: Dict[str, Any], node: Any, total_steps: int) -> Any:
    """构造采样步进度回调 (供 ComfyUI 式进度条); 无 progress_key 时返回 None。"""
    key = str(ctx.get("progress_key") or "")
    if not key:
        return None
    node_id = str(getattr(node, "node_id", ""))

    def cb(step: int, _x: Any, _denoised: Any) -> None:
        try:
            from .progress import set_progress
            set_progress(key, int(step) + 1, max(1, int(total_steps)),
                         node_id=node_id, message="sampling")
        except Exception:  # noqa: BLE001 - 进度上报绝不阻断采样
            pass

    return cb


def _save_array(value: Any, workspace: str, prefix: str) -> str:
    """把 numpy 数组落盘 .npy, 返回绝对路径。"""
    np = require_numpy()
    arr = np.asarray(value)
    path = _array_dir(workspace) / f"{prefix}_{int(time.time() * 1000)}_{id(arr) & 0xFFFF}.npy"
    np.save(path, arr)
    return str(path)


def _resolve_path(value: Any, workspace: str) -> str:
    if isinstance(value, dict):
        value = (value.get("path") or value.get("latent_path")
                 or value.get("cond_path") or value.get("out_path"))
    if not isinstance(value, str) or not value.strip():
        return ""
    p = Path(value)
    if not p.is_absolute():
        p = Path(workspace) / value
    return str(p)


def _load_array(value: Any, workspace: str, *,
                key: str = "latent_path") -> Any:
    """从节点输出/路径加载 .npy; 也接受已经是 ndarray 的值。"""
    np = require_numpy()
    if isinstance(value, dict):
        inner = value.get(key) or value.get("latent_path") or value.get("cond_path")
        if inner is None and isinstance(value.get("array"), np.ndarray):
            return value["array"]
        value = inner
    if isinstance(value, np.ndarray):
        return value
    path = _resolve_path(value, workspace)
    if not path or not Path(path).is_file():
        raise LocalBackendError(f"张量文件不存在: {value!r} (fail-closed)")
    try:
        return np.load(path, allow_pickle=False)
    except (OSError, ValueError) as exc:
        raise LocalBackendError(f"加载张量失败: {path}: {exc}") from exc


def _model_from_inputs(node: Any, inputs: Dict[str, Any],
                       workspace: str) -> Any:
    """从上游 model 端口 / 节点参数解析模型; 缺模型 fail-closed。"""
    value = inputs.get("model")
    path = ""
    if isinstance(value, dict):
        path = str(value.get("model_path") or value.get("path") or "")
    elif isinstance(value, str):
        path = value
    if not path:
        path = str(node.params.get("model_path") or node.params.get("model") or "")
    if not path:
        raise LocalBackendError(
            f"{node.ntype}: 缺 model (接 local_checkpoint_loader 或给 model_path) "
            f"(fail-closed)")
    p = Path(path)
    if not p.is_absolute():
        p = Path(workspace) / path
    return load_local_model(str(p))


def _save_images(images: List[Any], workspace: str, prefix: str) -> List[Dict[str, Any]]:
    from ..web.comfy_nodes import _media_out_path, _media_rel

    out: List[Dict[str, Any]] = []
    stamp = int(time.time() * 1000)
    for i, img in enumerate(images):
        base = Path(workspace) / "media"
        base.mkdir(parents=True, exist_ok=True)
        path = str(base / f"{prefix}_{stamp}_{i}.png")
        img.save(path)
        out.append({"out_path": path, "image": path,
                    "media_rel": _media_rel(workspace, path),
                    "width": img.width, "height": img.height})
    return out


def _image_result(images: List[Any], workspace: str, prefix: str,
                  **extra: Any) -> Dict[str, Any]:
    saved = _save_images(images, workspace, prefix)
    if not saved:
        raise LocalBackendError("模型未产出任何图像 (fail-closed)")
    primary = saved[0]
    result = dict(primary)
    result.update({"images": [s["out_path"] for s in saved],
                   "media_rels": [s["media_rel"] for s in saved],
                   "count": len(saved), **extra})
    return result


def _image_path_input(node: Any, inputs: Dict[str, Any], workspace: str) -> str:
    from ..web.comfy_nodes import _image_path_from

    value = inputs.get("image") or node.params.get("image_path")
    path = _image_path_from(value, workspace)
    if not path or not Path(path).is_file():
        raise LocalBackendError(f"{node.ntype}: 缺有效输入图片 (fail-closed)")
    return str(path)


# ---------------------------------------------------------------------------
# 节点执行
# ---------------------------------------------------------------------------

def exec_local_node(node: Any, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Any:
    """本地推理节点统一分发; 未知类型 fail-closed。"""
    ntype = node.ntype
    if ntype == "local_model_scan":
        return _exec_model_scan(node, inputs, ctx)
    if ntype == "local_checkpoint_loader":
        return _exec_checkpoint_loader(node, inputs, ctx)
    if ntype == "local_clip_encode":
        return _exec_clip_encode(node, inputs, ctx)
    if ntype == "local_empty_latent":
        return _exec_empty_latent(node, inputs, ctx)
    if ntype == "local_ksampler":
        return _exec_ksampler(node, inputs, ctx)
    if ntype == "local_vae_decode":
        return _exec_vae_decode(node, inputs, ctx)
    if ntype == "local_vae_encode":
        return _exec_vae_encode(node, inputs, ctx)
    if ntype == "local_t2i":
        return _exec_t2i(node, inputs, ctx)
    if ntype == "local_img2img":
        return _exec_img2img(node, inputs, ctx)
    if ntype == "local_inpaint":
        return _exec_inpaint(node, inputs, ctx)
    if ntype == "local_frames_t2i":
        return _exec_frames_t2i(node, inputs, ctx)
    if ntype == "local_frames_i2i":
        return _exec_frames_i2i(node, inputs, ctx)
    if ntype == "local_model_info":
        return _exec_model_info(node, inputs, ctx)
    if ntype == "local_model_validate":
        return _exec_model_validate(node, inputs, ctx)
    raise ValueError(f"未知本地推理节点类型: {ntype} (fail-closed)")


def _exec_model_scan(node: Any, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    raw = node.params.get("dirs") or inputs.get("dirs")
    dirs: Optional[List[str]] = None
    if isinstance(raw, str) and raw.strip():
        dirs = [x.strip() for x in raw.split(";") if x.strip()]
    elif isinstance(raw, list):
        dirs = [str(x) for x in raw if str(x).strip()]
    models = discover_models(dirs, workspace=workspace)
    return {"models": models, "count": len(models),
            "dirs": dirs or "default"}


def _exec_checkpoint_loader(node: Any, inputs: Dict[str, Any],
                            ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    m = model.manifest
    return {
        "model_path": str(m.source or m.root),
        "name": m.name,
        "manifest": m.to_dict(),
        "summary": m.summary(),
        "latent_format": m.latent_format,
        "prediction_type": m.prediction_type,
        "backend": "torchscript" if "torchscript" in m.format else "onnx",
        "has_vae_encoder": bool(m.vae_encoder),
    }


def _exec_clip_encode(node: Any, inputs: Dict[str, Any],
                      ctx: Dict[str, Any]) -> Dict[str, Any]:
    """编码正/负向提示词为条件张量, 落盘 .npy。

    支持 ``segments`` (可选 JSON 列表) 做**时间窗分段提示词**: 每段
    ``{text, negative?, start_percent, end_percent}`` 独立编码, 输出
    ``cond_segments`` (JSON 安全描述, 含每段的 .npy 路径与时间窗 meta),
    供 ``local_ksampler`` 重建 :class:`Conditioning` 容器, 让
    ``start_percent``/``end_percent`` 真正驱动 CFG 按采样进度选条件。

    无 ``segments`` 时走单段路径 (兼容旧行为), 输出 ``cond_path``/``uncond_path``。
    """
    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    text = str(node.params.get("text") or node.params.get("prompt")
               or inputs.get("text") or inputs.get("prompt") or "")
    negative = str(node.params.get("negative") or inputs.get("negative") or "")
    # 空提示词是合法输入 (ComfyUI 的负向提示词常为空), 编码空串而不是报错
    cond = model.text_encode(text)
    uncond = model.text_encode(negative)
    out: Dict[str, Any] = {
        "cond_path": _save_array(cond, workspace, "cond"),
        "uncond_path": _save_array(uncond, workspace, "uncond"),
        "seq_len": int(cond.shape[1]),
        "dim": int(cond.shape[2]),
        "text": text,
        "negative": negative,
    }
    raw_segments = node.params.get("segments") or inputs.get("segments")
    if not raw_segments:
        return out
    if not isinstance(raw_segments, list):
        raise LocalBackendError(
            "local_clip_encode.segments 必须是列表 (fail-closed)")
    segments = []
    for i, seg in enumerate(raw_segments):
        if not isinstance(seg, dict):
            raise LocalBackendError(
                f"segments[{i}] 必须是对象 (fail-closed)")
        seg_text = str(seg.get("text") or "")
        if not seg_text:
            raise LocalBackendError(
                f"segments[{i}].text 为空 (fail-closed)")
        seg_cond = model.text_encode(seg_text)
        seg_uncond = None
        seg_neg = seg.get("negative")
        if seg_neg is not None and str(seg_neg):
            seg_uncond = model.text_encode(str(seg_neg))
        meta: Dict[str, Any] = {}
        if seg.get("start_percent") is not None:
            meta["start_percent"] = float(seg["start_percent"])
        if seg.get("end_percent") is not None:
            meta["end_percent"] = float(seg["end_percent"])
        # 时间窗校验 (fail-closed): 非法窗口会让该段在 select_at 里永不命中
        # (静默无效, 用户以为分段生效了其实没有), 必须在入口拦住。
        _lo = meta.get("start_percent", 0.0)
        _hi = meta.get("end_percent", 1.0)
        if not (0.0 <= _lo < _hi <= 1.0):
            raise LocalBackendError(
                f"segments[{i}] 时间窗非法: start={_lo} end={_hi} "
                f"(需 0 ≤ start < end ≤ 1)")
        entry: Dict[str, Any] = {
            "cond_path": _save_array(seg_cond, workspace, f"seg_{i}_cond"),
            "text": seg_text,
        }
        if seg_uncond is not None:
            entry["uncond_path"] = _save_array(
                seg_uncond, workspace, f"seg_{i}_uncond")
        if meta:
            entry.update(meta)
        segments.append(entry)
    out["cond_segments"] = segments
    out["segment_count"] = len(segments)
    return out


def _exec_empty_latent(node: Any, inputs: Dict[str, Any],
                       ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    np = require_numpy()
    fmt_name = str(node.params.get("latent_format") or "")
    if inputs.get("model"):
        model = _model_from_inputs(node, inputs, workspace)
        fmt = model.manifest.latent
    else:
        from .latent_formats import get_latent_format

        fmt = get_latent_format(fmt_name or "sd15")
    width = int(node.params.get("width") or 512)
    height = int(node.params.get("height") or 512)
    batch = max(1, int(node.params.get("batch_size") or 1))
    latent = fmt.empty(width, height, batch)
    return {
        "latent_path": _save_array(latent, workspace, "latent"),
        "shape": list(latent.shape),
        "width": width, "height": height, "batch_size": batch,
        "channels": fmt.channels, "latent_format": fmt.name,
        "bytes": int(latent.nbytes),
    }


def _exec_ksampler(node: Any, inputs: Dict[str, Any],
                   ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    p = node.params
    prompt = str(p.get("prompt") or inputs.get("prompt") or "")
    negative = str(p.get("negative") or inputs.get("negative") or "")

    # 条件: 上游 local_clip_encode 优先; 否则由模型现算
    cond = uncond = None
    conding = None
    pos = inputs.get("positive")
    if isinstance(pos, dict) and pos.get("cond_path"):
        cond = _load_array(pos, workspace, key="cond_path")
        if pos.get("uncond_path"):
            uncond = _load_array(pos, workspace, key="uncond_path")
        # 时间窗分段: 上游 local_clip_encode 给了 cond_segments (JSON 安全),
        # 重建 Conditioning 容器, 让 start_percent/end_percent 真正驱动 CFG
        # 按采样进度选条件 (而不是被 _load_array 丢成裸张量)。
        segments = pos.get("cond_segments")
        if isinstance(segments, list) and segments:
            from .conditions import Conditioning
            entries = []
            for i, seg in enumerate(segments):
                if not isinstance(seg, dict):
                    raise LocalBackendError(
                        f"cond_segments[{i}] 不是对象 (fail-closed)")
                seg_cond = _load_array(seg, workspace, key="cond_path")
                meta = {k: float(seg[k]) for k in ("start_percent", "end_percent")
                        if k in seg}
                # 每段可自带负向条件 (seg["uncond_path"]): 放进 entry meta 的
                # "negative", 供 cfg_model_fn 在该段生效时同步切换 CFG 基准
                # —— 否则用户给了分段负向却被静默丢弃 (只消费了正条件)。
                if seg.get("uncond_path"):
                    meta["negative"] = _load_array(
                        seg, workspace, key="uncond_path")
                entries.append((seg_cond, meta))
            conding = Conditioning(entries)
    neg = inputs.get("negative_cond") or inputs.get("negative")
    if isinstance(neg, dict) and neg.get("cond_path"):
        uncond = _load_array(neg, workspace, key="cond_path")

    # latent: 上游优先
    latents = None
    latent_in = inputs.get("latent") or p.get("latent_path")
    if latent_in:
        latents = _load_array(latent_in, workspace, key="latent_path")

    width = int(p.get("width") or 0)
    height = int(p.get("height") or 0)
    if latents is not None:
        shape = list(latents.shape)
        if len(shape) == 4:
            width = width or int(shape[3]) * 8
            height = height or int(shape[2]) * 8
    width = width or 512
    height = height or 512

    seed_raw = p.get("seed")
    seed = None
    if seed_raw not in (None, ""):
        try:
            seed = int(seed_raw)
        except (TypeError, ValueError):
            seed = None
    result = model.sample(
        prompt, negative, width=width, height=height,
        steps=int(p.get("steps") or 20), cfg=float(p.get("cfg") or 7.0),
        seed=seed,
        # 时间窗分段时传 Conditioning 容器 (而非裸 cond), 让后端 select_at 生效;
        # 否则传裸张量 (旧路径)。
        cond=conding if conding is not None else cond,
        uncond=uncond,
        sampler_name=str(p.get("sampler_name") or p.get("sampler") or "euler"),
        scheduler=str(p.get("scheduler") or p.get("scheduler_name") or "normal"),
        denoise=float(p.get("denoise") or 1.0),
        batch_size=max(1, int(p.get("batch_size") or 1)),
        latents=latents,
        callback=_sampling_callback(ctx, node, int(p.get("steps") or 20)))
    latent = result["latent"]
    out: Dict[str, Any] = {
        "latent_path": _save_array(latent, workspace, "latent"),
        "shape": list(latent.shape),
        "model_path": str(model.manifest.source or model.manifest.root),
        "width": result["width"], "height": result["height"],
        "steps": result["steps"], "cfg": result["cfg"], "seed": result["seed"],
        "sampler": result["sampler"], "scheduler": result["scheduler"],
        "denoise": result["denoise"],
    }
    if conding is not None:
        out["segment_count"] = len(conding.entries)
    return out


def _exec_vae_decode(node: Any, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    latent_in = inputs.get("latent") or node.params.get("latent_path")
    if not latent_in:
        raise LocalBackendError("local_vae_decode 缺 latent 输入 (fail-closed)")
    latent = _load_array(latent_in, workspace, key="latent_path")
    images = model.decode(latent)
    return _image_result(images, workspace, "local_vae")


def _exec_vae_encode(node: Any, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import Image

    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    path = _image_path_input(node, inputs, workspace)
    image = Image.open(path).convert("RGB")
    latent = model.encode_image(image)
    return {"latent_path": _save_array(latent, workspace, "latent"),
            "shape": list(latent.shape),
            "src_width": image.width, "src_height": image.height,
            "src": path}


def _exec_t2i(node: Any, inputs: Dict[str, Any],
              ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    p = node.params
    prompt = str(p.get("prompt") or inputs.get("prompt") or "")
    if not prompt:
        raise LocalBackendError("local_t2i 缺 prompt (fail-closed)")
    seed = p.get("seed")
    seed_i = int(seed) if seed not in (None, "") else None
    result = model.text_to_image(
        prompt, str(p.get("negative") or ""),
        width=int(p.get("width") or 512), height=int(p.get("height") or 512),
        steps=int(p.get("steps") or 20), cfg=float(p.get("cfg") or 7.0),
        seed=seed_i,
        sampler_name=str(p.get("sampler_name") or p.get("sampler") or "euler"),
        scheduler=str(p.get("scheduler") or "normal"),
        callback=_sampling_callback(ctx, node, int(p.get("steps") or 20)))
    return _image_result(result["images"], workspace, "local_t2i",
                         seed=seed_i, steps=result["steps"], cfg=result["cfg"])


def _exec_img2img(node: Any, inputs: Dict[str, Any],
                  ctx: Dict[str, Any]) -> Dict[str, Any]:
    from PIL import Image

    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    path = _image_path_input(node, inputs, workspace)
    prompt = str(node.params.get("prompt") or inputs.get("prompt") or "")
    if not prompt:
        raise LocalBackendError("local_img2img 缺 prompt (fail-closed)")
    image = Image.open(path).convert("RGB")
    seed = node.params.get("seed")
    seed_i = int(seed) if seed not in (None, "") else None
    result = model.image_to_image(
        image, prompt, str(node.params.get("negative") or ""),
        width=int(node.params.get("width") or image.width),
        height=int(node.params.get("height") or image.height),
        steps=int(node.params.get("steps") or 20),
        cfg=float(node.params.get("cfg") or 7.0),
        denoise=float(node.params.get("denoise") or 0.75),
        seed=seed_i,
        sampler_name=str(node.params.get("sampler_name") or "euler"),
        scheduler=str(node.params.get("scheduler") or "normal"),
        callback=_sampling_callback(ctx, node, int(node.params.get("steps") or 20)))
    return _image_result(result["images"], workspace, "local_i2i",
                         seed=seed_i, denoise=result["denoise"], src=path)


def _exec_inpaint(node: Any, inputs: Dict[str, Any],
                  ctx: Dict[str, Any]) -> Dict[str, Any]:
    """local_inpaint: 局部重绘 (VAE 编码 → 局部去噪 → 按遮罩合成)。

    对齐 ComfyUI 的 inpainting 工作流: 原图编码到 latent, 以 denoise 强度
    重新采样, 解码后只把遮罩区域贴回原图。遮罩为 L 图 (非零=重绘区)。
    """
    from PIL import Image

    from ..web.comfy_nodes import _image_path_from

    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    image_path = _image_path_input(node, inputs, workspace)
    mask_path = _image_path_from(inputs.get("mask") or node.params.get("mask_path"),
                                 workspace)
    if not mask_path or not Path(mask_path).is_file():
        raise LocalBackendError("local_inpaint 缺有效遮罩 (mask/mask_path) (fail-closed)")
    prompt = str(node.params.get("prompt") or inputs.get("prompt") or "")
    if not prompt:
        raise LocalBackendError("local_inpaint 缺 prompt (fail-closed)")
    image = Image.open(image_path).convert("RGB")
    mask = Image.open(mask_path).convert("L").resize(image.size, Image.LANCZOS)
    latents = model.encode_image(image)
    seed_raw = node.params.get("seed")
    seed = None
    if seed_raw not in (None, ""):
        try:
            seed = int(seed_raw)
        except (TypeError, ValueError):
            seed = None
    result = model.sample(
        prompt, str(node.params.get("negative") or ""),
        width=image.width, height=image.height,
        steps=int(node.params.get("steps") or 20),
        cfg=float(node.params.get("cfg") or 7.0),
        seed=seed,
        sampler_name=str(node.params.get("sampler") or "euler"),
        scheduler=str(node.params.get("scheduler") or "normal"),
        denoise=float(node.params.get("denoise") or 0.75),
        latents=latents,
        callback=_sampling_callback(ctx, node, int(node.params.get("steps") or 20)))
    generated = model.decode(result["latent"])[0]
    composite = image.copy()
    composite.paste(generated, (0, 0), mask)
    out = _image_result([composite], workspace, "local_inpaint",
                        seed=seed, denoise=float(node.params.get("denoise") or 0.75),
                        src=image_path, mask=mask_path)
    return out


def _exec_frames_t2i(node: Any, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """逐帧文生图: 多个提示词 → 帧序列 (配合 video_from_frames 出片)。

    ``prompts`` 用换行或 ``|`` 分隔; 每帧 seed = base_seed + 帧序号, 保证
    相邻帧有变化又可复现。这是纯本地 "文生视频" 的实用路径 (无需视频模型)。
    """
    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    p = node.params
    raw = str(p.get("prompts") or p.get("prompt")
              or inputs.get("prompts") or inputs.get("prompt") or "")
    prompts = [x.strip() for x in raw.replace("|", "\n").splitlines() if x.strip()]
    if not prompts:
        raise LocalBackendError("local_frames_t2i 缺 prompts/prompt (fail-closed)")
    negative = str(p.get("negative") or "")
    seed_raw = p.get("seed")
    base_seed = None
    if seed_raw not in (None, ""):
        try:
            base_seed = int(seed_raw)
        except (TypeError, ValueError):
            base_seed = None
    images: List[Any] = []
    for i, prompt in enumerate(prompts):
        result = model.text_to_image(
            prompt, negative,
            width=int(p.get("width") or 512), height=int(p.get("height") or 512),
            steps=int(p.get("steps") or 20), cfg=float(p.get("cfg") or 7.0),
            seed=None if base_seed is None else base_seed + i,
            sampler_name=str(p.get("sampler") or p.get("sampler_name") or "euler"),
            scheduler=str(p.get("scheduler") or "normal"))
        images.extend(result["images"])
    saved = _save_images(images, workspace, "local_frames")
    return {
        "frames": [s["out_path"] for s in saved],
        "media_rels": [s["media_rel"] for s in saved],
        "count": len(saved), "prompts": prompts,
        "fps": int(p.get("fps") or 8),
        "width": saved[0]["width"], "height": saved[0]["height"],
    }


def _exec_frames_i2i(node: Any, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """逐帧图生图: 视频抽帧 → 本地重绘 → 帧序列 (本地视频转绘)。

    接 ``video_frames`` 的 ``frames`` 列表; 每帧以相同 prompt/denoise 重绘,
    seed = base_seed + 帧序号。下游用 ``video_from_frames`` 合成视频。
    """
    from PIL import Image
    from ..web.comfy_nodes import _image_path_from

    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    p = node.params
    raw = inputs.get("frames") or inputs.get("images") or p.get("frames")
    if isinstance(raw, dict):
        raw = raw.get("frames") or raw.get("images")
    items = raw if isinstance(raw, list) else ([raw] if raw else [])
    paths: List[str] = []
    for item in items:
        path = _image_path_from(item, workspace)
        if path and Path(path).is_file():
            paths.append(path)
    if not paths:
        raise LocalBackendError("local_frames_i2i 无有效帧输入 (fail-closed)")
    prompt = str(p.get("prompt") or inputs.get("prompt") or "")
    if not prompt:
        raise LocalBackendError("local_frames_i2i 缺 prompt (fail-closed)")
    negative = str(p.get("negative") or "")
    seed_raw = p.get("seed")
    base_seed = None
    if seed_raw not in (None, ""):
        try:
            base_seed = int(seed_raw)
        except (TypeError, ValueError):
            base_seed = None
    images: List[Any] = []
    for i, path in enumerate(paths):
        image = Image.open(path).convert("RGB")
        result = model.image_to_image(
            image, prompt, negative,
            steps=int(p.get("steps") or 20), cfg=float(p.get("cfg") or 7.0),
            # 与 _exec_img2img 默认 denoise 一致 (0.75), 避免逐帧重绘默认
            # 强度与单帧图生图分叉 —— 同源语义应同默认。
            denoise=float(p.get("denoise") or 0.75),
            seed=None if base_seed is None else base_seed + i,
            sampler_name=str(p.get("sampler") or "euler"),
            scheduler=str(p.get("scheduler") or "normal"))
        images.extend(result["images"])
    saved = _save_images(images, workspace, "local_frames_i2i")
    return {
        "frames": [s["out_path"] for s in saved],
        "media_rels": [s["media_rel"] for s in saved],
        "count": len(saved), "src_count": len(paths),
        "fps": int(p.get("fps") or 8),
        "width": saved[0]["width"], "height": saved[0]["height"],
    }


def _exec_model_info(node: Any, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    m = model.manifest
    return {"manifest": m.to_dict(), "summary": m.summary(),
            "model_path": str(m.source or m.root)}


def _exec_model_validate(node: Any, inputs: Dict[str, Any],
                         ctx: Dict[str, Any]) -> Dict[str, Any]:
    """校验模型各 ONNX 组件能否加载, 并报告输入/输出形状 (不推理)。"""
    workspace = _workspace_of(ctx)
    model = _model_from_inputs(node, inputs, workspace)
    if hasattr(model, "validate_components"):
        return dict(model.validate_components())
    m = model.manifest
    components: Dict[str, Any] = {}
    ok = True
    for key, path in (("text_encoder", m.text_encoder), ("unet", m.unet),
                      ("vae_decoder", m.vae_decoder),
                      ("vae_encoder", m.vae_encoder)):
        if path is None:
            components[key] = {"present": False}
            continue
        try:
            sess = model._session(path, key)  # noqa: SLF001 - 同包内部复用
            components[key] = {
                "present": True,
                "inputs": [{"name": i.name, "shape": list(i.shape or []),
                            "type": str(i.type)} for i in sess.get_inputs()],
                "outputs": [{"name": o.name, "shape": list(o.shape or []),
                             "type": str(o.type)} for o in sess.get_outputs()],
            }
        except LocalBackendError as exc:
            ok = False
            components[key] = {"present": True, "error": str(exc)}
    return {"ok": ok, "name": m.name, "components": components,
            "model_path": str(m.source or m.root)}
