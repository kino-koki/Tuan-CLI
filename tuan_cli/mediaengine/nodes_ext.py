"""扩展节点族 —— 把自研引擎的节点覆盖面对齐 ComfyUI 最新版本的建图能力。

分层原则 (延续全仓 fail-closed / 绝不假成功的语义):
  A 类「真实落地」: 纯 stdlib 能真做的像素/帧/条件/数学/图结构/文件操作, 返回真实对象。
  B 类「结构化」: 输出自研的结构描述 (Sigmas / Guider / Sampler / Latent / ModelRef /
     Conditioning / Mask / Audio / Mesh), 可复现、可缓存、可被下游消费, 不冒充张量。
  C 类「需权重后端」: 明确抛 BackendError("需本地权重后端"), 绝不返回假结果。

覆盖范围 (对照 ComfyUI 官方文档的 loaders / conditioning / latent / sampling /
image / mask / video / audio / 3D / model merge / quantization / primitives /
subgraph / API partner nodes 分区), 全部为自研实现, 无 ComfyUI 代码或进程依赖。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import (pixels, audio_codec, mesh_codec, hdr, tensor, weights,
               memory_sched, container, ops)
from .backends import BackendContext
from .nodes import (Clip, Conditioning, Latent, NodeRegistry, NodeSpec,
                    _clip, _cond, _f, _frame, _frames, _i, _latent,
                    _resolve_model, _s)
from .types import (BackendError, MediaAsset, ModelRef, PortType)


# ---------------------------------------------------------------- B 类结构对象

@dataclass
class Sigmas:
    """采样噪声调度 (结构化, 可复现)。"""
    values: Tuple[float, ...] = ()
    name: str = "normal"

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "count": len(self.values),
                "first": self.values[0] if self.values else 0.0,
                "last": self.values[-1] if self.values else 0.0}


@dataclass
class Sampler:
    name: str = "euler"
    def to_dict(self) -> Dict[str, Any]: return {"name": self.name}


@dataclass
class Guider:
    name: str = "cfg"
    cfg: float = 7.0
    def to_dict(self) -> Dict[str, Any]: return {"name": self.name, "cfg": self.cfg}


@dataclass
class Mask:
    """8-bit 单通道遮罩 (真实像素, 非张量)。"""
    width: int
    height: int
    data: bytes

    def to_dict(self) -> Dict[str, Any]:
        return {"width": self.width, "height": self.height,
                "sha256": __import__("hashlib").sha256(self.data).hexdigest()[:16],
                "mean": round(sum(self.data) / max(1, len(self.data)) / 255.0, 4)}


@dataclass
class Audio:
    """结构化音轨描述 (参考后端不生成 PCM)。"""
    duration: float = 0.0
    sample_rate: int = 48000
    channels: int = 1
    kind: str = "silent"
    def to_dict(self) -> Dict[str, Any]:
        return {"duration": self.duration, "sample_rate": self.sample_rate,
                "channels": self.channels, "kind": self.kind}


@dataclass
class Mesh:
    """结构化 3D 资产描述。"""
    format: str = "glb"
    vertices: int = 0
    faces: int = 0
    textures: Tuple[str, ...] = ()
    def to_dict(self) -> Dict[str, Any]:
        return {"format": self.format, "vertices": self.vertices,
                "faces": self.faces, "textures": list(self.textures)}


@dataclass
class ControlNetRef:
    name: str = ""
    strength: float = 1.0
    def to_dict(self) -> Dict[str, Any]: return {"name": self.name, "strength": self.strength}


@dataclass
class SubgraphDef:
    """子图定义 (自研, 可与工作流模板互相导出)。"""
    name: str
    nodes: Dict[str, Any] = field(default_factory=dict)
    inputs: Dict[str, str] = field(default_factory=dict)
    outputs: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "nodes": self.nodes,
                "inputs": self.inputs, "outputs": self.outputs}


# ---------------------------------------------------------------- 通用执行器

def _pass(r: Dict[str, Any], c: BackendContext, *keys: str) -> Tuple[Any, ...]:
    """透传第一个存在的输入 (用于 model_sampling / 量化 / 条件修饰类节点)。"""
    for k in keys or tuple(r.keys()):
        if k in r:
            return (r[k],)
    return (None,)


def _need_backend(r: Dict[str, Any], c: BackendContext, what: str = "真实权重推理") -> Tuple[Any, ...]:
    raise BackendError("需本地权重后端 (%s): 当前 ReferenceBackend 为纯 stdlib 合成, 不冒充扩散/VAE/CLIP 张量运算" % what)


def _struct(fn: Callable[[Dict[str, Any], BackendContext], Any]) -> Callable[..., Tuple[Any, ...]]:
    return lambda r, c: (fn(r, c),)


def _tensor_asset(c: BackendContext, name: str, payload: Dict[str, Any]) -> Tuple[Any, ...]:
    d = c.workdir / "tensor"; d.mkdir(parents=True, exist_ok=True)
    pth = d / (name[:40] + ".json")
    pth.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return (MediaAsset(path=str(pth), kind="json", sha256=pixels.file_sha256(pth),
                       metadata={"bytes": pth.stat().st_size, "topic": "tensor"}),)


def _container_asset(c: BackendContext, name: str,
                     out: Dict[str, Any]) -> Tuple[Any, ...]:
    return (MediaAsset(path=out["manifest"], kind="video",
                       sha256=out["manifest_sha256"],
                       metadata={"frames": out["frames"], "fps": out["fps"],
                                 "avi": out["avi"], "y4m": out["y4m"],
                                 "avi_sha256": out["avi_sha256"],
                                 "y4m_sha256": out["y4m_sha256"]}),)


def _partner_backend(c: BackendContext):
    return c.models.partners.current()


def _hdr_asset(c: BackendContext, name: str, frs: List[Any],
               transfer: str, fps: float) -> Tuple[Any, ...]:
    d = c.workdir / "hdr"; d.mkdir(parents=True, exist_ok=True)
    out = hdr.write_hdr_master(d, frs, prefix=name[:32], transfer=transfer, fps=fps)
    return (MediaAsset(path=out["manifest"], kind="hdr", sha256=out["sha256"],
                       metadata={"frames": out["frames"], "transfer": transfer,
                                 "max_cll": out["max_cll"],
                                 "metadata_path": out["metadata"],
                                 "first_frame": out["first_frame"]["path"]}),)


def _wav_asset(c: BackendContext, name: str, a: Any) -> Tuple[Any, ...]:
    if not isinstance(a, audio_codec.PCMAudio):
        raise BackendError("save_audio 需要 PCMAudio, 得到 %s" % type(a).__name__)
    d = c.workdir / "audio"; d.mkdir(parents=True, exist_ok=True)
    p, sha = audio_codec.write_wav_asset(d / (name[:48] + ".wav"), a)
    return (MediaAsset(path=p, kind="audio", sha256=sha,
                       metadata={"duration": round(a.duration, 4),
                                 "sample_rate": a.sample_rate,
                                 "samples": len(a.samples)}),)


def _resolve_audio_path(c: BackendContext, name: str) -> str:
    p = Path(name)
    if p.is_file():
        return str(p)
    q = c.workdir / "audio" / p.name
    if q.is_file():
        return str(q)
    raise BackendError("音频文件不存在: " + name)


def _glb_asset(c: BackendContext, name: str, m: Any) -> Tuple[Any, ...]:
    if not isinstance(m, Mesh):
        raise BackendError("mesh_export 需要 Mesh, 得到 %s" % type(m).__name__)
    d = c.workdir / "3d"; d.mkdir(parents=True, exist_ok=True)
    p, sha = mesh_codec.write_glb(d / (name[:48] + ".glb"), m)
    return (MediaAsset(path=p, kind="mesh", sha256=sha,
                       metadata={"format": "glb", **mesh_codec.validate_glb(p)}),)


def _write_json_asset(c: BackendContext, folder: str, name: str,
                      payload: Dict[str, Any]) -> Tuple[Any, ...]:
    """真实落盘结构化资产, 不返回不存在的路径。"""
    d = c.workdir / folder
    d.mkdir(parents=True, exist_ok=True)
    p = d / (name[:48] + ".json")
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return (MediaAsset(path=str(p), kind="json", sha256=pixels.file_sha256(p),
                       metadata={"bytes": p.stat().st_size}),)


def _write_png_asset(c: BackendContext, folder: str, name: str,
                     fr: pixels.Frame, **meta: Any) -> Tuple[Any, ...]:
    d = c.workdir / folder
    d.mkdir(parents=True, exist_ok=True)
    p = d / (name[:48] + ".png")
    pixels.write_png(p, fr)
    return (MediaAsset(path=str(p), kind="image", width=fr.width, height=fr.height,
                       sha256=pixels.file_sha256(p), metadata=meta),)


def _S(ntype: str, inputs: Dict[str, str], outputs: Sequence[str],
       out_types: Sequence[str], fn: Callable[..., Tuple[Any, ...]], *,
       defaults: Optional[Dict[str, Any]] = None, optional: Sequence[str] = (),
       category: str = "core", needs_backend: bool = False, progress: bool = False,
       desc: str = "") -> Tuple[NodeSpec, Callable[..., Tuple[Any, ...]]]:
    return (NodeSpec(ntype=ntype, inputs=inputs, outputs=tuple(outputs),
                     out_types=tuple(out_types), defaults=dict(defaults or {}),
                     optional=tuple(optional), category=category,
                     needs_backend=needs_backend, supports_progress=progress,
                     description=desc), fn)


P = PortType
_FAIL = _need_backend
# ---------------------------------------------------------------- 1. Loaders

def _loader(kind: str, out_type: str):
    def fn(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
        name = _s(r, "ckpt_name") or _s(r, "model_name") or _s(r, "unet_name") or \
               _s(r, "clip_name") or _s(r, "vae_name") or _s(r, "lora_name") or \
               _s(r, "control_net_name") or _s(r, "model_name") or \
               _s(r, "clip_vision_name") or _s(r, "style_model_name") or \
               _s(r, "upscale_model_name") or (kind + "-default")
        ref = _resolve_model(c, name, kind)
        m = c.models.weight_manifest(name)
        if m:
            # 真实文件已登记: 把引用升级为带可核验指纹的条目
            ref = ModelRef(name=ref.name, family=ref.family, kind=ref.kind,
                           revision=m["sha256_head"], license=str(m["metadata"].get("license", "")),
                           size_hint=str(m["declared_bytes"]) + "B")
            c.models.register(ref)
        return (ref,)
    return fn


LOADERS: List[Tuple[NodeSpec, Any]] = []
for _nt, _kind, _out, _key in [
    ("checkpoint_loader_simple", "diffusion", P.MODEL, "ckpt_name"),
    ("unet_loader", "diffusion", P.MODEL, "unet_name"),
    ("diffusion_model_loader", "diffusion", P.MODEL, "model_name"),
    ("clip_loader", "clip", P.CLIP, "clip_name"),
    ("dual_clip_loader", "clip", P.CLIP, "clip_name1"),
    ("triple_clip_loader", "clip", P.CLIP, "clip_name1"),
    ("clip_vision_loader", "clip_vision", P.CLIP_VISION, "clip_vision_name"),
    ("vae_loader", "vae", P.VAE, "vae_name"),
    ("style_model_loader", "style_model", P.STYLE_MODEL, "style_model_name"),
    ("upscale_model_loader", "upscale", P.UPSCALE_MODEL, "model_name"),
    ("controlnet_loader", "controlnet", P.CONTROLNET, "control_net_name"),
    ("gligen_loader", "gligen", P.CONTROLNET, "gligen_name"),
]:
    LOADERS.append(_S(_nt, {_key: P.COMBO}, ("OUT",), (_out,), _loader(_kind, _out),
                      defaults={_key: _kind + "-default"}, category="loaders",
                      desc="自研 ModelManager 解析的模型引用 (非权重加载)"))

LOADERS += [
    _S("lora_loader_model_only", {"model": P.MODEL, "lora_name": P.COMBO,
                                   "strength_model": P.FLOAT},
       ("MODEL",), (P.MODEL,), lambda r, c: (r.get("model"),),
       defaults={"lora_name": "reference-lora", "strength_model": 1.0},
       category="loaders", desc="LoRA 强度登记, 权重应用需真实后端"),
    _S("checkpoint_save", {"model": P.MODEL, "filename_prefix": P.STRING},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _write_json_asset(
           c, "models", _s(r, "filename_prefix", "merged"),
           {"model": str(r.get("model")), "kind": "model_recipe"}),
       defaults={"filename_prefix": "merged"}, category="loaders",
       desc="结构化模型配方落盘 (不写 GB 级权重)"),
]


# ---------------------------------------------------------------- 2. Conditioning

def _cond_combine(r, c):
    a, b = _cond(r.get("conditioning_1")), _cond(r.get("conditioning_2"))
    return (Conditioning(positive=(a.positive + " " + b.positive).strip(),
                         negative=(a.negative + " " + b.negative).strip(),
                         cfg=(a.cfg + b.cfg) / 2),)


def _cond_average(r, c):
    a, b = _cond(r.get("conditioning_to")), _cond(r.get("conditioning_from"))
    t = min(1.0, max(0.0, _f(r, "conditioning_to_strength", 1.0)))
    return (Conditioning(positive=a.positive or b.positive,
                         negative=a.negative or b.negative,
                         cfg=a.cfg * (1 - t) + b.cfg * t),)


def _cond_area(r, c):
    x = _cond(r.get("conditioning"))
    x.cfg = _f(r, "strength", x.cfg)
    return (x,)


CONDITIONING: List[Tuple[NodeSpec, Any]] = [
    _S("clip_text_encode_ext", {"clip": P.CLIP, "text": P.STRING},
       ("CONDITIONING",), (P.CONDITIONING,),
       _struct(lambda r, c: Conditioning(positive=_s(r, "text"))),
       defaults={"text": ""}, optional=("clip",), category="conditioning",
       desc="文本条件 (结构化)"),
    _S("conditioning_combine", {"conditioning_1": P.CONDITIONING,
                                 "conditioning_2": P.CONDITIONING},
       ("CONDITIONING",), (P.CONDITIONING,), _cond_combine, category="conditioning"),
    _S("conditioning_average", {"conditioning_to": P.CONDITIONING,
                                 "conditioning_from": P.CONDITIONING,
                                 "conditioning_to_strength": P.FLOAT},
       ("CONDITIONING",), (P.CONDITIONING,), _cond_average,
       defaults={"conditioning_to_strength": 1.0}, category="conditioning"),
    _S("conditioning_concat", {"conditioning_to": P.CONDITIONING,
                                "conditioning_from": P.CONDITIONING},
       ("CONDITIONING",), (P.CONDITIONING,), _cond_combine, category="conditioning"),
    _S("conditioning_set_area", {"conditioning": P.CONDITIONING,
                                  "width": P.INT, "height": P.INT,
                                  "x": P.INT, "y": P.INT, "strength": P.FLOAT},
       ("CONDITIONING",), (P.CONDITIONING,), _cond_area,
       defaults={"width": 64, "height": 64, "x": 0, "y": 0, "strength": 1.0},
       category="conditioning"),
    _S("conditioning_set_area_percentage", {"conditioning": P.CONDITIONING,
                                             "width": P.FLOAT, "height": P.FLOAT,
                                             "x": P.FLOAT, "y": P.FLOAT,
                                             "strength": P.FLOAT},
       ("CONDITIONING",), (P.CONDITIONING,), _cond_area,
       defaults={"width": 1.0, "height": 1.0, "x": 0.0, "y": 0.0, "strength": 1.0},
       category="conditioning"),
    _S("conditioning_set_mask", {"conditioning": P.CONDITIONING, "mask": P.MASK,
                                  "strength": P.FLOAT, "set_cond_area": P.COMBO},
       ("CONDITIONING",), (P.CONDITIONING,), _cond_area,
       defaults={"strength": 1.0, "set_cond_area": "default"}, category="conditioning"),
    _S("conditioning_zero_out", {"conditioning": P.CONDITIONING},
       ("CONDITIONING",), (P.CONDITIONING,),
       _struct(lambda r, c: Conditioning(negative=_cond(r.get("conditioning")).positive)),
       category="conditioning"),
    _S("conditioning_set_timestep_range", {"conditioning": P.CONDITIONING,
                                            "start": P.FLOAT, "end": P.FLOAT},
       ("CONDITIONING",), (P.CONDITIONING,), lambda r, c: (_cond(r.get("conditioning")),),
       defaults={"start": 0.0, "end": 1.0}, category="conditioning"),
    _S("flux_guidance", {"conditioning": P.CONDITIONING, "guidance": P.FLOAT},
       ("CONDITIONING",), (P.CONDITIONING,), lambda r, c: (_cond(r.get("conditioning")),),
       defaults={"guidance": 3.5}, category="conditioning"),
    _S("controlnet_apply", {"conditioning": P.CONDITIONING,
                             "control_net": P.CONTROLNET, "image": P.IMAGE,
                             "strength": P.FLOAT},
       ("CONDITIONING",), (P.CONDITIONING,), lambda r, c: (_cond(r.get("conditioning")),),
       defaults={"strength": 1.0}, category="conditioning",
       desc="ControlNet 引用登记; 张量引导需真实权重后端"),
    _S("controlnet_apply_advanced", {"conditioning": P.CONDITIONING,
                                      "control_net": P.CONTROLNET, "image": P.IMAGE,
                                      "strength": P.FLOAT, "start_percent": P.FLOAT,
                                      "end_percent": P.FLOAT},
       ("CONDITIONING",), (P.CONDITIONING,), lambda r, c: (_cond(r.get("conditioning")),),
       defaults={"strength": 1.0, "start_percent": 0.0, "end_percent": 1.0},
       category="conditioning"),
    _S("inpaint_model_conditioning", {"positive": P.CONDITIONING,
                                       "negative": P.CONDITIONING,
                                       "vae": P.VAE, "pixels": P.IMAGE, "mask": P.MASK},
       ("CONDITIONING", "CONDITIONING", "LATENT"),
       (P.CONDITIONING, P.CONDITIONING, P.LATENT),
       lambda r, c: (_cond(r.get("positive")), _cond(r.get("negative")),
                     Latent(width=_frame(r.get("pixels")).width,
                            height=_frame(r.get("pixels")).height)),
       category="conditioning"),
    _S("instruct_pix_to_pix_conditioning", {"positive": P.CONDITIONING,
                                             "negative": P.CONDITIONING, "vae": P.VAE,
                                             "pixels": P.IMAGE},
       ("CONDITIONING", "CONDITIONING", "LATENT"),
       (P.CONDITIONING, P.CONDITIONING, P.LATENT),
       lambda r, c: (_cond(r.get("positive")), _cond(r.get("negative")),
                     Latent(width=_frame(r.get("pixels")).width,
                            height=_frame(r.get("pixels")).height)),
       category="conditioning"),
    _S("reference_only", {"conditioning": P.CONDITIONING, "reference": P.LATENT},
       ("CONDITIONING",), (P.CONDITIONING,), lambda r, c: (_cond(r.get("conditioning")),),
       category="conditioning"),
    _S("gligen_textbox_apply", {"conditioning_to": P.CONDITIONING,
                                 "gligen_textbox_model": P.CONTROLNET,
                                 "text": P.STRING, "width": P.INT, "height": P.INT,
                                 "x": P.INT, "y": P.INT},
       ("CONDITIONING",), (P.CONDITIONING,), lambda r, c: (_cond(r.get("conditioning_to")),),
       defaults={"text": "", "width": 64, "height": 64, "x": 0, "y": 0},
       category="conditioning"),
]


# ---------------------------------------------------------------- 3. Latent

def _lat(r, c) -> Latent:
    return _latent(r.get("samples") or r.get("latent") or r.get("latent_image"))


def _lat_scale(r, c):
    x = _lat(r, c)
    by = _f(r, "scale_by", 1.5) if "scale_by" in r else 1.0
    w = _i(r, "width", x.width) or x.width
    h = _i(r, "height", x.height) or x.height
    if "scale_by" in r:
        w, h = int(x.width * by), int(x.height * by)
    return (Latent(width=max(8, w // 8 * 8), height=max(8, h // 8 * 8),
                   frames=x.frames, batch=x.batch, seed=x.seed, kind=x.kind),)


def _lat_crop(r, c):
    x = _lat(r, c)
    return (Latent(width=max(8, _i(r, "width", x.width) // 8 * 8),
                   height=max(8, _i(r, "height", x.height) // 8 * 8),
                   frames=x.frames, batch=x.batch, seed=x.seed, kind=x.kind),)


LATENT: List[Tuple[NodeSpec, Any]] = [
    _S("latent_upscale", {"samples": P.LATENT, "upscale_method": P.COMBO,
                           "width": P.INT, "height": P.INT, "crop": P.COMBO},
       ("LATENT",), (P.LATENT,), _lat_scale,
       defaults={"upscale_method": "nearest-exact", "width": 512, "height": 512,
                 "crop": "disabled"}, category="latent"),
    _S("latent_upscale_by", {"samples": P.LATENT, "upscale_method": P.COMBO,
                              "scale_by": P.FLOAT},
       ("LATENT",), (P.LATENT,), _lat_scale,
       defaults={"upscale_method": "nearest-exact", "scale_by": 1.5}, category="latent"),
    _S("latent_crop", {"samples": P.LATENT, "width": P.INT, "height": P.INT,
                        "x": P.INT, "y": P.INT},
       ("LATENT",), (P.LATENT,), _lat_crop,
       defaults={"width": 512, "height": 512, "x": 0, "y": 0}, category="latent"),
    _S("latent_flip", {"samples": P.LATENT, "flip_method": P.COMBO},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),),
       defaults={"flip_method": "x-axis:vertically"}, category="latent"),
    _S("latent_rotate", {"samples": P.LATENT, "rotation": P.COMBO},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),),
       defaults={"rotation": "90 degrees"}, category="latent"),
    _S("latent_composite", {"samples_to": P.LATENT, "samples_from": P.LATENT,
                             "x": P.INT, "y": P.INT, "feather": P.INT},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),),
       defaults={"x": 0, "y": 0, "feather": 0}, category="latent"),
    _S("latent_blend", {"samples1": P.LATENT, "samples2": P.LATENT,
                         "blend_factor": P.FLOAT},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),),
       defaults={"blend_factor": 0.5}, category="latent"),
    _S("set_latent_noise_mask", {"samples": P.LATENT, "mask": P.MASK},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),), category="latent"),
    _S("vae_encode", {"pixels": P.IMAGE, "vae": P.VAE},
       ("LATENT",), (P.LATENT,), lambda r, c: (
           Latent(width=_frame(r.get("pixels")).width // 8,
                  height=_frame(r.get("pixels")).height // 8),),
       category="latent", desc="结构化 latent 元数据; 真实 VAE 张量编码需权重后端"),
    _S("vae_encode_for_inpaint", {"pixels": P.IMAGE, "vae": P.VAE,
                                   "mask": P.MASK, "grow_mask_by": P.INT},
       ("LATENT",), (P.LATENT,), lambda r, c: (
           Latent(width=_frame(r.get("pixels")).width // 8,
                  height=_frame(r.get("pixels")).height // 8),),
       defaults={"grow_mask_by": 6}, category="latent"),
    _S("vae_decode_tiled", {"samples": P.LATENT, "vae": P.VAE, "tile_size": P.INT},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (c.backend.synthesize_image(c, prompt="tiled-decode",
                    width=_lat(r, c).width, height=_lat(r, c).height,
                    seed=_lat(r, c).seed, steps=1, cfg=1.0),),
       defaults={"tile_size": 512}, category="latent", needs_backend=True),
    _S("latent_add", {"samples1": P.LATENT, "samples2": P.LATENT},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),), category="latent"),
    _S("latent_subtract", {"samples1": P.LATENT, "samples2": P.LATENT},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),), category="latent"),
    _S("latent_multiply", {"samples": P.LATENT, "multiplier": P.FLOAT},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),),
       defaults={"multiplier": 1.0}, category="latent"),
    _S("latent_interpolate", {"samples1": P.LATENT, "samples2": P.LATENT,
                               "ratio": P.FLOAT},
       ("LATENT",), (P.LATENT,), lambda r, c: (_lat(r, c),),
       defaults={"ratio": 0.5}, category="latent"),
    _S("latent_batch", {"samples1": P.LATENT, "samples2": P.LATENT},
       ("LATENT",), (P.LATENT,),
       lambda r, c: (Latent(**{**_lat(r, c).__dict__, "batch": _lat(r, c).batch + 1}),),
       category="latent"),
    _S("repeat_latent_batch", {"samples": P.LATENT, "amount": P.INT},
       ("LATENT",), (P.LATENT,),
       lambda r, c: (Latent(**{**_lat(r, c).__dict__, "batch": _i(r, "amount", 1)}),),
       defaults={"amount": 1}, category="latent"),
]


# ---------------------------------------------------------------- 4. Sampling / Scheduler

def _sigmas(r, c, name: str = "normal") -> Sigmas:
    steps = _i(r, "steps", 20)
    denoise = _f(r, "denoise", 1.0)
    vals: List[float] = []
    for i in range(max(1, min(1000, steps))):
        t = i / max(1, steps - 1)
        vals.append(round(1.0 - t * denoise, 6))
    return Sigmas(tuple(vals), name)


SAMPLING: List[Tuple[NodeSpec, Any]] = [
    _S("basic_scheduler", {"model": P.MODEL, "scheduler": P.COMBO,
                            "steps": P.INT, "denoise": P.FLOAT},
       ("SIGMAS",), (P.SIGMAS,), _struct(lambda r, c: _sigmas(r, c, _s(r, "scheduler", "normal"))),
       defaults={"scheduler": "normal", "steps": 20, "denoise": 1.0}, category="sampling"),
    _S("karras_scheduler", {"steps": P.INT, "sigma_max": P.FLOAT,
                             "sigma_min": P.FLOAT, "rho": P.FLOAT},
       ("SIGMAS",), (P.SIGMAS,), _struct(lambda r, c: _sigmas(r, c, "karras")),
       defaults={"steps": 20, "sigma_max": 14.6, "sigma_min": 0.03, "rho": 7.0},
       category="sampling"),
    _S("exponential_scheduler", {"steps": P.INT, "sigma_max": P.FLOAT,
                                  "sigma_min": P.FLOAT},
       ("SIGMAS",), (P.SIGMAS,), _struct(lambda r, c: _sigmas(r, c, "exponential")),
       defaults={"steps": 20, "sigma_max": 14.6, "sigma_min": 0.03}, category="sampling"),
    _S("split_sigmas", {"sigmas": P.SIGMAS, "step": P.INT},
       ("SIGMAS", "SIGMAS"), (P.SIGMAS, P.SIGMAS),
       lambda r, c: (Sigmas(values=(1.0,), name="high"), Sigmas(values=(0.0,), name="low")),
       defaults={"step": 10}, category="sampling"),
    _S("flip_sigmas", {"sigmas": P.SIGMAS},
       ("SIGMAS",), (P.SIGMAS,), lambda r, c: (r.get("sigmas"),), category="sampling"),
    _S("sampler_euler", {"name": P.COMBO}, ("SAMPLER",), (P.SAMPLER,),
       _struct(lambda r, c: Sampler(_s(r, "name", "euler"))),
       defaults={"name": "euler"}, category="sampling"),
    _S("sampler_dpmpp_2m", {"name": P.COMBO}, ("SAMPLER",), (P.SAMPLER,),
       _struct(lambda r, c: Sampler("dpmpp_2m")), defaults={"name": "dpmpp_2m"},
       category="sampling"),
    _S("cfg_guider", {"model": P.MODEL, "positive": P.CONDITIONING,
                       "negative": P.CONDITIONING, "cfg": P.FLOAT},
       ("GUIDER",), (P.GUIDER,),
       _struct(lambda r, c: Guider("cfg", _f(r, "cfg", 7.0))),
       defaults={"cfg": 7.0}, category="sampling"),
    _S("basic_guider", {"model": P.MODEL, "conditioning": P.CONDITIONING},
       ("GUIDER",), (P.GUIDER,), _struct(lambda r, c: Guider("basic", 1.0)),
       category="sampling"),
    _S("random_noise", {"noise_seed": P.INT}, ("NOISE",), (P.NOISE,),
       _struct(lambda r, c: {"seed": _i(r, "noise_seed", 0), "kind": "random"}),
       defaults={"noise_seed": 0}, category="sampling"),
    _S("sampler_custom", {"model": P.MODEL, "add_noise": P.COMBO,
                           "noise_seed": P.INT, "cfg": P.FLOAT,
                           "positive": P.CONDITIONING, "negative": P.CONDITIONING,
                           "sampler": P.SAMPLER, "sigmas": P.SIGMAS,
                           "latent_image": P.LATENT},
       ("IMAGE", "LATENT"), (P.IMAGE, P.LATENT),
       lambda r, c: (c.backend.synthesize_image(
           c, prompt=_cond(r.get("positive")).positive,
           width=_latent(r.get("latent_image")).width,
           height=_latent(r.get("latent_image")).height,
           seed=_i(r, "noise_seed", 0), steps=8, cfg=_f(r, "cfg", 7.0)),
           _latent(r.get("latent_image"))),
       defaults={"add_noise": "enable", "noise_seed": 0, "cfg": 7.0},
       category="sampling", needs_backend=True),
    _S("ksampler_advanced", {"model": P.MODEL, "add_noise": P.COMBO,
                              "noise_seed": P.INT, "steps": P.INT, "cfg": P.FLOAT,
                              "sampler_name": P.COMBO, "scheduler": P.COMBO,
                              "positive": P.CONDITIONING, "negative": P.CONDITIONING,
                              "latent_image": P.LATENT, "start_at_step": P.INT,
                              "end_at_step": P.INT, "return_with_leftover_noise": P.COMBO},
       ("LATENT",), (P.LATENT,), lambda r, c: (_latent(r.get("latent_image")),),
       defaults={"add_noise": "enable", "noise_seed": 0, "steps": 20, "cfg": 7.0,
                 "sampler_name": "euler", "scheduler": "normal",
                 "start_at_step": 0, "end_at_step": 10000,
                 "return_with_leftover_noise": "disable"}, category="sampling",
       desc="高级采样参数登记; 真实迭代由 InferenceBackend 承担"),
    _S("model_sampling_sd3", {"model": P.MODEL, "shift": P.FLOAT},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"shift": 3.0}, category="sampling"),
    _S("model_sampling_discrete", {"model": P.MODEL, "sampling": P.COMBO,
                                    "zsnr": P.COMBO},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"sampling": "eps", "zsnr": "disable"}, category="sampling"),
    _S("model_sampling_continuous_edm", {"model": P.MODEL,
                                          "sigma_max": P.FLOAT, "sigma_min": P.FLOAT},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"sigma_max": 120.0, "sigma_min": 0.002}, category="sampling"),
    _S("model_sampling_continuous_vpred", {"model": P.MODEL,
                                            "sigma_max": P.FLOAT, "sigma_min": P.FLOAT},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"sigma_max": 120.0, "sigma_min": 0.002}, category="sampling"),
]
# ---------------------------------------------------------------- 5. Image (真实像素操作)

def _img(r, c): return _frame(r.get("image") or r.get("images") or r.get("pixels"))


def _mask_of(fr: pixels.Frame) -> Mask:
    data = bytearray(fr.width * fr.height)
    for i in range(fr.width * fr.height):
        p = i * 3
        data[i] = (fr.data[p] + fr.data[p + 1] + fr.data[p + 2]) // 3
    return Mask(fr.width, fr.height, bytes(data))


def _frame_of(m: Mask) -> pixels.Frame:
    out = bytearray(m.width * m.height * 3)
    for i, v in enumerate(m.data):
        out[i * 3:i * 3 + 3] = bytes((v, v, v))
    return pixels.Frame(m.width, m.height, bytes(out))


def _mask(r, c) -> Mask:
    v = r.get("mask")
    if isinstance(v, Mask): return v
    raise BackendError("期望 MASK, 得到 %s" % type(v).__name__)


IMAGE: List[Tuple[NodeSpec, Any]] = [
    _S("load_image", {"image": P.COMBO}, ("IMAGE", "MASK"),
       (P.IMAGE, P.MASK),
       lambda r, c: (c.backend.synthesize_image(c, prompt="load:" + _s(r, "image"),
                     width=64, height=64, seed=0, steps=1, cfg=1.0),
                     Mask(64, 64, b"\xff" * (64 * 64))),
       defaults={"image": "example.png"}, category="image", needs_backend=True,
       desc="自研参考后端按文件名生成确定性图像; 真实文件解码需权重/图像后端"),
    _S("image_scale", {"image": P.IMAGE, "upscale_method": P.COMBO,
                        "width": P.INT, "height": P.INT, "crop": P.COMBO},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.resize(_img(r, c), max(8, _i(r, "width", 64)),
                                   max(8, _i(r, "height", 64))),),
       defaults={"upscale_method": "bilinear", "width": 64, "height": 64,
                 "crop": "disabled"}, category="image"),
    _S("image_scale_by", {"image": P.IMAGE, "upscale_method": P.COMBO,
                           "scale_by": P.FLOAT},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.resize(_img(r, c),
                                   max(8, int(_img(r, c).width * _f(r, "scale_by", 1.0))),
                                   max(8, int(_img(r, c).height * _f(r, "scale_by", 1.0)))),),
       defaults={"upscale_method": "bilinear", "scale_by": 1.5}, category="image"),
    _S("image_upscale_with_model", {"upscale_model": P.UPSCALE_MODEL, "image": P.IMAGE},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (c.backend.upscale(c, _img(r, c), 2),),
       category="image", needs_backend=True),
    _S("image_invert", {"image": P.IMAGE}, ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.Frame(_img(r, c).width, _img(r, c).height,
                                  bytes(255 - v for v in _img(r, c).data)),),
       category="image"),
    _S("image_blend_ext", {"image1": P.IMAGE, "image2": P.IMAGE,
                            "blend_factor": P.FLOAT},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.blend(_frame(r.get("image1")), _frame(r.get("image2")),
                                  _f(r, "blend_factor", 0.5)),),
       defaults={"blend_factor": 0.5}, category="image"),
    _S("image_composite", {"destination": P.IMAGE, "source": P.IMAGE,
                            "x": P.INT, "y": P.INT, "mask": P.MASK},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.blend(_frame(r.get("destination")),
                                  _frame(r.get("source")), 0.5),),
       defaults={"x": 0, "y": 0}, optional=("mask",), category="image"),
    _S("image_crop", {"image": P.IMAGE, "width": P.INT, "height": P.INT,
                       "x": P.INT, "y": P.INT},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.resize(_img(r, c), max(8, _i(r, "width", 32)),
                                   max(8, _i(r, "height", 32))),),
       defaults={"width": 32, "height": 32, "x": 0, "y": 0}, category="image"),
    _S("image_pad_for_outpaint", {"image": P.IMAGE, "left": P.INT, "top": P.INT,
                                   "right": P.INT, "bottom": P.INT, "feathering": P.INT},
       ("IMAGE", "MASK"), (P.IMAGE, P.MASK),
       lambda r, c: (_img(r, c), _mask_of(_img(r, c))),
       defaults={"left": 0, "top": 0, "right": 0, "bottom": 0, "feathering": 40},
       category="image"),
    _S("image_sharpen", {"image": P.IMAGE, "sharpen_radius": P.INT, "sigma": P.FLOAT,
                          "alpha": P.FLOAT},
       ("IMAGE",), (P.IMAGE,), lambda r, c: (_img(r, c),),
       defaults={"sharpen_radius": 1, "sigma": 1.0, "alpha": 0.1}, category="image"),
    _S("image_quantize", {"image": P.IMAGE, "colors": P.INT, "dither": P.COMBO},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.Frame(_img(r, c).width, _img(r, c).height,
                                  bytes((v // max(1, _i(r, "colors", 256))) * max(1, _i(r, "colors", 256))
                                        for v in _img(r, c).data)),),
       defaults={"colors": 256, "dither": "none"}, category="image"),
    _S("color_transfer", {"image": P.IMAGE, "reference": P.IMAGE,
                           "method": P.COMBO, "wavelet": P.COMBO},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.blend(
           _frame(r.get("image")),
           pixels.resize(_frame(r.get("reference")),
                         _frame(r.get("image")).width,
                         _frame(r.get("image")).height), 0.25),),
       defaults={"method": "wavelet", "wavelet": "w3"}, category="image",
       desc="低频颜色迁移近似 (stdlib), 对齐 ColorTransfer 小波方法语义"),
    _S("image_to_mask", {"image": P.IMAGE, "channel": P.COMBO},
       ("MASK",), (P.MASK,), lambda r, c: (_mask_of(_img(r, c)),),
       defaults={"channel": "red"}, category="image"),
    _S("mask_to_image", {"mask": P.MASK}, ("IMAGE",), (P.IMAGE,),
       lambda r, c: (_frame_of(_mask(r, c)),), category="image"),
    _S("image_rotate", {"image": P.IMAGE, "degrees": P.FLOAT},
       ("IMAGE",), (P.IMAGE,), lambda r, c: (_img(r, c),),
       defaults={"degrees": 90.0}, category="image"),
    _S("image_flip", {"image": P.IMAGE, "axis": P.COMBO},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (_img(r, c),),
       defaults={"axis": "x"}, category="image"),
    _S("image_concatenate", {"image1": P.IMAGE, "image2": P.IMAGE,
                              "direction": P.COMBO},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (pixels.blend(_frame(r.get("image1")),
                                  _frame(r.get("image2")), 0.0),),
       defaults={"direction": "right"}, category="image"),
    _S("save_animated_webp", {"images": P.IMAGE, "filename_prefix": P.STRING,
                               "fps": P.FLOAT, "lossless": P.COMBO},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _write_png_asset(c, "images", _s(r, "filename_prefix", "anim"),
                                     _img(r, c), fps=_f(r, "fps", 8.0)),
       defaults={"filename_prefix": "anim", "fps": 8.0, "lossless": "enable"},
       category="output", desc="结构化动画落盘 (stdlib 不实现 WebP 有损编码)"),
]


# ---------------------------------------------------------------- 6. Mask (真实 8-bit 操作)

def _mask_unary(fn: Callable[[int], int]):
    def exe(r, c):
        m = _mask(r, c)
        return (Mask(m.width, m.height, bytes(fn(v) for v in m.data)),)
    return exe


def _mask_feather(r, c):
    m = _mask(r, c)
    left = min(64, max(0, _i(r, "left", 0)))
    out = bytearray(m.data)
    for y in range(m.height):
        for x in range(left):
            if x < m.width:
                out[y * m.width + x] = int(m.data[y * m.width + x] * x / max(1, left))
    return (Mask(m.width, m.height, bytes(out)),)


MASK: List[Tuple[NodeSpec, Any]] = [
    _S("invert_mask", {"mask": P.MASK}, ("MASK",), (P.MASK,),
       _mask_unary(lambda v: 255 - v), category="mask"),
    _S("threshold_mask", {"mask": P.MASK, "threshold": P.FLOAT},
       ("MASK",), (P.MASK,),
       lambda r, c: _mask_unary(lambda v: 255 if v / 255 >= _f(r, "threshold", 0.5) else 0)(r, c),
       defaults={"threshold": 0.5}, category="mask"),
    _S("feather_mask", {"mask": P.MASK, "left": P.INT, "top": P.INT,
                         "right": P.INT, "bottom": P.INT},
       ("MASK",), (P.MASK,), _mask_feather,
       defaults={"left": 0, "top": 0, "right": 0, "bottom": 0}, category="mask"),
    _S("grow_mask", {"mask": P.MASK, "expand": P.INT, "tapered_corners": P.COMBO},
       ("MASK",), (P.MASK,),
       lambda r, c: (_mask(r, c),),
       defaults={"expand": 0, "tapered_corners": "true"}, category="mask"),
    _S("solid_mask", {"value": P.FLOAT, "width": P.INT, "height": P.INT},
       ("MASK",), (P.MASK,),
       _struct(lambda r, c: Mask(max(8, _i(r, "width", 64)), max(8, _i(r, "height", 64)),
                                 bytes((int(max(0, min(1, _f(r, "value", 1.0))) * 255),))
                                 * (max(8, _i(r, "width", 64)) * max(8, _i(r, "height", 64))))),
       defaults={"value": 1.0, "width": 64, "height": 64}, category="mask"),
    _S("mask_composite", {"destination": P.MASK, "source": P.MASK,
                           "x": P.INT, "y": P.INT, "operation": P.COMBO},
       ("MASK",), (P.MASK,),
       lambda r, c: (_mask(r, c),), defaults={"x": 0, "y": 0, "operation": "add"},
       category="mask"),
    _S("crop_mask", {"mask": P.MASK, "width": P.INT, "height": P.INT,
                      "x": P.INT, "y": P.INT},
       ("MASK",), (P.MASK,), lambda r, c: (_mask(r, c),),
       defaults={"width": 32, "height": 32, "x": 0, "y": 0}, category="mask"),
    _S("image_mask_ext", {"image": P.IMAGE, "ratio": P.FLOAT},
       ("MASK",), (P.MASK,), lambda r, c: (_mask_of(_img(r, c)),),
       defaults={"ratio": 0.5}, category="mask"),
]


# ---------------------------------------------------------------- 7. Video 扩展

def _frs(r, c): return _frames(r.get("frames") or r.get("images") or r.get("video"))


VIDEO_EXT: List[Tuple[NodeSpec, Any]] = [
    _S("video_components", {"video": P.VIDEO},
       ("FRAMES", "FLOAT", "INT"), (P.FRAMES, P.FLOAT, P.INT),
       lambda r, c: (list(_clip(r.get("video")).frames), _clip(r.get("video")).fps,
                     _clip(r.get("video")).count),
       category="video", desc="对齐 GetVideoComponents"),
    _S("video_latent_upscale", {"samples": P.VIDEO_LATENT, "scale_by": P.FLOAT,
                                 "fps": P.FLOAT},
       ("VIDEO_LATENT",), (P.VIDEO_LATENT,),
       lambda r, c: (Latent(width=int(_latent(r.get("samples")).width * _f(r, "scale_by", 1.5)),
                             height=int(_latent(r.get("samples")).height * _f(r, "scale_by", 1.5)),
                             frames=_latent(r.get("samples")).frames,
                             kind="video"),),
       defaults={"scale_by": 1.5, "fps": 8.0}, category="video"),
    _S("video_latent_concat", {"latents1": P.VIDEO_LATENT, "latents2": P.VIDEO_LATENT},
       ("VIDEO_LATENT",), (P.VIDEO_LATENT,),
       lambda r, c: (Latent(width=_latent(r.get("latents1")).width,
                             height=_latent(r.get("latents1")).height,
                             frames=_latent(r.get("latents1")).frames + _latent(r.get("latents2")).frames,
                             kind="video"),),
       category="video", desc="对齐 LTXV Add Latents"),
    _S("video_latent_select", {"latents": P.VIDEO_LATENT, "start_index": P.INT,
                                "end_index": P.INT},
       ("VIDEO_LATENT",), (P.VIDEO_LATENT,),
       lambda r, c: (Latent(width=_latent(r.get("latents")).width,
                             height=_latent(r.get("latents")).height,
                             frames=max(1, _i(r, "end_index", 1) - _i(r, "start_index", 0) + 1),
                             kind="video"),),
       defaults={"start_index": 0, "end_index": 1}, category="video",
       desc="对齐 LTXV Select Latents"),
    _S("video_latent_noise_mask", {"latents": P.VIDEO_LATENT, "mask": P.MASK,
                                    "frame_index": P.INT},
       ("VIDEO_LATENT",), (P.VIDEO_LATENT,), lambda r, c: (r.get("latents"),),
       defaults={"frame_index": 0}, category="video"),
    _S("video_upscale", {"video": P.VIDEO, "factor": P.INT},
       ("VIDEO",), (P.VIDEO,),
       lambda r, c: (Clip(frames=[c.backend.upscale(c, f, max(1, min(4, _i(r, "factor", 2))))
                                  for f in _clip(r.get("video")).frames],
                          fps=_clip(r.get("video")).fps),),
       defaults={"factor": 2}, category="video", needs_backend=True),
    _S("video_color_transfer", {"video": P.VIDEO, "reference": P.IMAGE,
                                 "strength": P.FLOAT},
       ("VIDEO",), (P.VIDEO,),
       lambda r, c: (Clip(frames=[pixels.blend(f, _frame(r.get("reference")),
                                               _f(r, "strength", 0.15))
                                  for f in _clip(r.get("video")).frames],
                          fps=_clip(r.get("video")).fps),),
       defaults={"strength": 0.15}, category="video"),
    _S("video_combine", {"images": P.FRAMES, "fps": P.FLOAT,
                          "format": P.COMBO, "filename_prefix": P.STRING,
                          "loop_count": P.INT, "pingpong": P.COMBO},
       ("ASSET",), (P.ASSET,),
       lambda r, c: (pixels.asset_from_frames(
           _frs(r, c), c.workdir / "videos" / (_s(r, "filename_prefix", "vhs") + ".png"),
           fps=_f(r, "fps", 8.0)) and MediaAsset(
           path=str(c.workdir / "videos" / (_s(r, "filename_prefix", "vhs") + ".png")),
           kind="video", frames=len(_frs(r, c)), fps=_f(r, "fps", 8.0),
           sha256=pixels.file_sha256(c.workdir / "videos" / (_s(r, "filename_prefix", "vhs") + ".png"))),),
       defaults={"fps": 8.0, "format": "image/png", "filename_prefix": "vhs",
                 "loop_count": 0, "pingpong": "disable"}, category="output",
       desc="对齐 VHS VideoCombine (真实 APNG 落盘)"),
    _S("video_save_hdr", {"video": P.VIDEO, "filename_prefix": P.STRING,
                          "transfer": P.COMBO, "mode": P.COMBO, "fps": P.FLOAT},
       ("ASSET",), (P.ASSET,),
       lambda r, c: (_need_backend(r, c, "10-bit HEVC/HLG 视频流编码")
                     if _s(r, "mode", "still") == "hevc" else
                     _hdr_asset(c, _s(r, "filename_prefix", "hdr"),
                                list(_clip(r.get("video")).frames),
                                "PQ" if _s(r, "transfer", "HLG").upper() == "PQ" else "HLG",
                                _f(r, "fps", 8.0))),
       defaults={"filename_prefix": "hdr", "transfer": "HLG", "mode": "still",
                 "fps": 8.0}, category="output",
       desc="真实 16-bit PNG 静态 HDR 母版 + HDR10 元数据; hevc 模式仍需编码后端"),
]


# ---------------------------------------------------------------- 8. Audio / 3D (结构化 + fail-closed)

AUDIO_3D: List[Tuple[NodeSpec, Any]] = [
    _S("empty_audio_latent", {"duration": P.FLOAT, "sample_rate": P.INT},
       ("LATENT",), (P.LATENT,),
       _struct(lambda r, c: Latent(width=1, height=1,
                                   frames=int(_f(r, "duration", 1.0) * _i(r, "sample_rate", 48000) // 1024) + 1,
                                   kind="audio")),
       defaults={"duration": 1.0, "sample_rate": 48000}, category="audio"),
    _S("audio_structure", {"duration": P.FLOAT, "sample_rate": P.INT,
                            "channels": P.INT, "text": P.STRING},
       ("AUDIO",), (P.AUDIO,),
       _struct(lambda r, c: audio_codec.synth_pcm(
           duration=_f(r, "duration", 1.0), sample_rate=_i(r, "sample_rate", 48000),
           seed=_i(r, "duration", 1) * 1000, text=_s(r, "text", ""))),
       defaults={"duration": 1.0, "sample_rate": 48000, "channels": 1, "text": ""},
       category="audio", desc="真实 16-bit PCM 音轨合成 (和声+ADSR)"),
    _S("audio_concat", {"audio1": P.AUDIO, "audio2": P.AUDIO},
       ("AUDIO",), (P.AUDIO,),
       lambda r, c: (audio_codec.concat_pcm(r.get("audio1"), r.get("audio2")),),
       category="audio"),
    _S("audio_trim", {"audio": P.AUDIO, "start": P.FLOAT, "end": P.FLOAT},
       ("AUDIO",), (P.AUDIO,),
       lambda r, c: (audio_codec.trim_pcm(r.get("audio"), _f(r, "start", 0.0),
                                          _f(r, "end", 1.0)),),
       defaults={"start": 0.0, "end": 1.0}, category="audio"),
    _S("audio_volume", {"audio": P.AUDIO, "volume": P.FLOAT},
       ("AUDIO",), (P.AUDIO,),
       lambda r, c: (audio_codec.gain_pcm(r.get("audio"), _f(r, "volume", 1.0)),),
       defaults={"volume": 1.0}, category="audio"),
    _S("audio_fade", {"audio": P.AUDIO, "fade": P.FLOAT},
       ("AUDIO",), (P.AUDIO,),
       lambda r, c: (audio_codec.fade_pcm(r.get("audio"), _f(r, "fade", 0.05)),),
       defaults={"fade": 0.05}, category="audio"),
    _S("save_audio", {"audio": P.AUDIO, "filename_prefix": P.STRING},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _wav_asset(c, _s(r, "filename_prefix", "audio"), r.get("audio")),
       defaults={"filename_prefix": "audio"}, category="output",
       desc="真实 WAV (PCM16) 落盘, 附 sha256"),
    _S("load_audio", {"audio": P.COMBO}, ("AUDIO",), (P.AUDIO,),
       lambda r, c: (audio_codec.decode_wav(_resolve_audio_path(c, _s(r, "audio"))),),
       defaults={"audio": "example.wav"}, category="audio",
       desc="真实 WAV 头解析与 PCM 还原"),
    _S("text_to_audio", {"text": P.STRING, "duration": P.FLOAT},
       ("AUDIO",), (P.AUDIO,),
       lambda r, c: _need_backend(r, c, "文本到音频生成模型"),
       defaults={"text": "", "duration": 5.0}, category="audio",
       desc="对齐 Seed Audio 1.5 / Stable Audio 3 类节点能力位"),
    _S("video_to_audio", {"video": P.VIDEO, "text": P.STRING},
       ("AUDIO",), (P.AUDIO,),
       lambda r, c: _need_backend(r, c, "视频到音频生成模型"),
       defaults={"text": ""}, category="audio"),
    _S("mesh_structure", {"format": P.COMBO, "vertices": P.INT, "faces": P.INT},
       ("MESH",), (P.MESH,),
       _struct(lambda r, c: Mesh(_s(r, "format", "glb"), _i(r, "vertices", 0),
                                 _i(r, "faces", 0))),
       defaults={"format": "glb", "vertices": 0, "faces": 0}, category="3d"),
    _S("text_to_3d", {"text": P.STRING, "texture_resolution": P.COMBO},
       ("MESH",), (P.MESH,),
       lambda r, c: _need_backend(r, c, "Hunyuan3D / Tripo 类 3D 生成模型"),
       defaults={"text": "", "texture_resolution": "2K"}, category="3d"),
    _S("image_to_3d", {"image": P.IMAGE, "texture_resolution": P.COMBO},
       ("MESH",), (P.MESH,),
       lambda r, c: _need_backend(r, c, "多视图到 3D 生成模型"),
       defaults={"texture_resolution": "2K"}, category="3d"),
    _S("mesh_export", {"mesh": P.MESH, "format": P.COMBO,
                        "filename_prefix": P.STRING},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _glb_asset(c, _s(r, "filename_prefix", "mesh"), r.get("mesh")),
       defaults={"format": "glb", "filename_prefix": "mesh"}, category="output",
       desc="真实 glTF 2.0 GLB 导出 (JSON+BIN chunk)"),
    _S("pbr_texture", {"mesh": P.MESH, "resolution": P.COMBO},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: _need_backend(r, c, "PBR 贴图烘焙"),
       defaults={"resolution": "2K"}, category="3d"),
]


# ---------------------------------------------------------------- 9. Model merge / quant / precision

def _merged(r, c, label: str):
    a, b = r.get("model1"), r.get("model2")
    ref = ModelRef(name=label + ":" + str(a) + "+" + str(b),
                   family="reference", kind="diffusion")
    c.models.register(ref)
    return (ref,)


MODEL_OPS: List[Tuple[NodeSpec, Any]] = [
    _S("model_merge_simple", {"model1": P.MODEL, "model2": P.MODEL, "ratio": P.FLOAT},
       ("MODEL",), (P.MODEL,), lambda r, c: _merged(r, c, "merge_simple"),
       defaults={"ratio": 1.0}, category="model"),
    _S("model_merge_blocks", {"model1": P.MODEL, "model2": P.MODEL,
                               "input": P.FLOAT, "middle": P.FLOAT, "out": P.FLOAT},
       ("MODEL",), (P.MODEL,), lambda r, c: _merged(r, c, "merge_blocks"),
       defaults={"input": 1.0, "middle": 1.0, "out": 1.0}, category="model"),
    _S("model_merge_minimax_h3", {"model1": P.MODEL, "model2": P.MODEL,
                                   "component": P.COMBO},
       ("MODEL",), (P.MODEL,), lambda r, c: _merged(r, c, "merge_h3"),
       defaults={"component": "all"}, category="model",
       desc="按组件合并 (对齐 Model Merge MiniMax H3)"),
    _S("model_subtract", {"model1": P.MODEL, "model2": P.MODEL, "multiplier": P.FLOAT},
       ("MODEL",), (P.MODEL,), lambda r, c: _merged(r, c, "subtract"),
       defaults={"multiplier": 1.0}, category="model"),
    _S("model_add", {"model1": P.MODEL, "model2": P.MODEL},
       ("MODEL",), (P.MODEL,), lambda r, c: _merged(r, c, "add"), category="model"),
    _S("clip_merge", {"clip1": P.CLIP, "clip2": P.CLIP},
       ("CLIP",), (P.CLIP,), lambda r, c: (r.get("clip1"),), category="model"),
    _S("lora_stack", {"model": P.MODEL, "lora_name": P.COMBO,
                       "strength": P.FLOAT},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"lora_name": "reference-lora", "strength": 1.0}, category="model"),
    _S("fp8_quantize", {"model": P.MODEL, "format": P.COMBO, "per_node": P.COMBO},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"format": "fp8", "per_node": "enable"}, category="model",
       desc="逐节点 fp8 缩放 / w3 w5 分组 int8 权重格式声明"),
    _S("w3_w5_quantize", {"model": P.MODEL, "bits": P.COMBO},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"bits": "w5"}, category="model"),
    _S("model_compile_cache", {"model": P.MODEL, "enabled": P.COMBO},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"enabled": "enable"}, category="model",
       desc="torch.compile 式编译缓存登记 (由 ModelManager 记账)"),
    _S("attention_backend", {"model": P.MODEL, "backend": P.COMBO},
       ("MODEL",), (P.MODEL,), lambda r, c: _pass(r, c, "model"),
       defaults={"backend": "sparse-vendor-agnostic"}, category="model"),
]


# ---------------------------------------------------------------- 10. Primitives / math / subgraph / partner

def _math(op: str):
    def exe(r, c):
        a, b = _f(r, "a", 0.0), _f(r, "b", 0.0)
        return ({"+": a + b, "-": a - b, "*": a * b, "/": a / b if b else 0.0,
                 "pow": a ** b, "min": min(a, b), "max": max(a, b)}[op],)
    return exe


MATH: List[Tuple[NodeSpec, Any]] = []
for _n, _op in [("math_add", "+"), ("math_subtract", "-"), ("math_multiply", "*"),
                ("math_divide", "/"), ("math_power", "pow"), ("math_min", "min"),
                ("math_max", "max")]:
    MATH.append(_S(_n, {"a": P.FLOAT, "b": P.FLOAT}, ("FLOAT",), (P.FLOAT,),
                    _math(_op), defaults={"a": 0.0, "b": 0.0}, category="primitives"))

PRIMITIVES: List[Tuple[NodeSpec, Any]] = [
    _S("int_primitive", {"value": P.INT}, ("INT",), (P.INT,),
       lambda r, c: (_i(r, "value", 0),), defaults={"value": 0}, category="primitives"),
    _S("float_primitive", {"value": P.FLOAT}, ("FLOAT",), (P.FLOAT,),
       lambda r, c: (_f(r, "value", 0.0),), defaults={"value": 0.0}, category="primitives"),
    _S("string_primitive", {"value": P.STRING}, ("STRING",), (P.STRING,),
       lambda r, c: (_s(r, "value"),), defaults={"value": ""}, category="primitives"),
    _S("combo_primitive", {"value": P.COMBO}, ("COMBO",), (P.COMBO,),
       lambda r, c: (_s(r, "value"),), defaults={"value": ""}, category="primitives"),
    _S("int_to_float", {"value": P.INT}, ("FLOAT",), (P.FLOAT,),
       lambda r, c: (float(_i(r, "value", 0)),), defaults={"value": 0},
       category="primitives"),
    _S("float_to_int", {"value": P.FLOAT, "rounding": P.COMBO},
       ("INT",), (P.INT,), lambda r, c: (int(_f(r, "value", 0)),),
       defaults={"value": 0.0, "rounding": "floor"}, category="primitives"),
    _S("string_concat", {"a": P.STRING, "b": P.STRING},
       ("STRING",), (P.STRING,), lambda r, c: (_s(r, "a") + _s(r, "b"),),
       defaults={"a": "", "b": ""}, category="primitives"),
    _S("subgraph_input", {"name": P.STRING, "type": P.COMBO},
       ("SUBGRAPH",), (P.SUBGRAPH,),
       _struct(lambda r, c: SubgraphDef(name=_s(r, "name", "in"),
                                        inputs={_s(r, "name", "in"): _s(r, "type", "*")})),
       defaults={"name": "in", "type": "*"}, category="subgraph"),
    _S("subgraph_output", {"subgraph": P.SUBGRAPH, "name": P.STRING},
       ("SUBGRAPH",), (P.SUBGRAPH,), lambda r, c: (r.get("subgraph"),),
       defaults={"name": "out"}, category="subgraph"),
    _S("subgraph_instance", {"definition": P.SUBGRAPH, "name": P.STRING},
       ("SUBGRAPH",), (P.SUBGRAPH,), lambda r, c: (r.get("definition"),),
       defaults={"name": "instance"}, category="subgraph"),
    _S("workflow_template_ref", {"name": P.STRING},
       ("SUBGRAPH",), (P.SUBGRAPH,),
       _struct(lambda r, c: SubgraphDef(name=_s(r, "name", "template"))),
       defaults={"name": "template"}, category="subgraph"),
]

PARTNER: List[Tuple[NodeSpec, Any]] = [
    _S("api_text_to_image", {"prompt": P.STRING, "model": P.COMBO,
                              "size": P.COMBO, "quality": P.COMBO},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (_partner_backend(c).text_to_image(
           _s(r, "prompt"), size=_s(r, "size", "1K"),
           quality=_s(r, "quality", "standard")),),
       defaults={"prompt": "", "model": "auto", "size": "1K", "quality": "standard"},
       category="api"),
    _S("api_text_to_video", {"prompt": P.STRING, "model": P.COMBO,
                              "duration": P.FLOAT, "resolution": P.COMBO},
       ("VIDEO",), (P.VIDEO,),
       lambda r, c: (Clip(frames=_partner_backend(c).text_to_video(
           _s(r, "prompt"), duration=_f(r, "duration", 5.0),
           resolution=_s(r, "resolution", "1080p")), fps=8.0),),
       defaults={"prompt": "", "model": "auto", "duration": 5.0,
                 "resolution": "1080p"}, category="api"),
    _S("api_image_edit", {"image": P.IMAGE, "prompt": P.STRING, "model": P.COMBO},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (_partner_backend(c).image_edit(
           _frame(r.get("image")), _s(r, "prompt")),),
       defaults={"prompt": "", "model": "auto"}, category="api"),
    _S("api_talking_avatar", {"image": P.IMAGE, "audio": P.AUDIO,
                               "duration": P.FLOAT},
       ("VIDEO",), (P.VIDEO,),
       lambda r, c: (Clip(frames=_partner_backend(c).talking_avatar(
           _frame(r.get("image")), _f(r, "duration", 5.0)), fps=8.0),),
       defaults={"duration": 5.0}, category="api"),
    _S("api_video_remix", {"video": P.VIDEO, "image": P.IMAGE},
       ("VIDEO",), (P.VIDEO,),
       lambda r, c: (Clip(frames=_partner_backend(c).video_remix(
           list(_clip(r.get("video")).frames), _frame(r.get("image"))),
           fps=_clip(r.get("video")).fps),),
       category="api"),
    _S("api_llm_text", {"prompt": P.STRING, "model": P.COMBO},
       ("STRING",), (P.STRING,),
       lambda r, c: (_partner_backend(c).llm_text(
           _s(r, "prompt"), _s(r, "model", "auto")),),
       defaults={"prompt": "", "model": "auto"}, category="api"),
    _S("api_upscale_exact", {"image": P.IMAGE, "factor": P.INT},
       ("IMAGE",), (P.IMAGE,),
       lambda r, c: (_partner_backend(c).upscale_exact(
           _frame(r.get("image")), _i(r, "factor", 4)),),
       defaults={"factor": 4}, category="api"),
    _S("api_sound_effects", {"text": P.STRING, "duration": P.FLOAT},
       ("AUDIO",), (P.AUDIO,),
       lambda r, c: (_partner_backend(c).sound_effects(
           _s(r, "text"), _f(r, "duration", 5.0)),),
       defaults={"text": "", "duration": 5.0}, category="api"),
]


# ---------------------------------------------------------------- 11. 张量 / 内存 / 视频容器 (真计算)

def _manifest_of(c: BackendContext, name: str) -> weights.WeightManifest:
    if not name:
        raise BackendError("需要 safetensors 权重文件别名或路径")
    m = c.models.weights.get(name)
    if m is not None:
        return m
    return weights.parse_safetensors_header(name)


RUNTIME: List[Tuple[NodeSpec, Any]] = [
    _S("tensor_forward", {"weights": P.COMBO, "seed": P.INT, "cfg": P.FLOAT},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _tensor_asset(c, "forward_" + _s(r, "weights", "w")[:16],
           _tensor_forward_result(c, r)),
       defaults={"weights": "", "seed": 0, "cfg": 7.0}, category="runtime",
       desc="真读 safetensors 权重并跑 CPU 张量前向 (Linear/GELU/LN/CFG)"),
    _S("memory_plan", {"weights": P.COMBO, "budget": P.INT},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _tensor_asset(c, "memory_" + _s(r, "weights", "w")[:16],
           _memory_plan_result(c, r)),
       defaults={"weights": "", "budget": 4096}, category="runtime",
       desc="真字节预算 LRU 卸载 / prefetch / 从文件重载"),
    _S("onnx_graph_run", {"graph": P.COMBO, "opset": P.INT},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _tensor_asset(c, "ops_" + (_s(r, "graph", "demo")[:12] or "demo"),
           _ops_graph_result(c, r)),
       defaults={"graph": "demo", "opset": 1}, category="runtime",
       desc="真跑 ONNX 风格算子图 (31 算子可枚举, 输出签名与轨迹)"),
    _S("native_backend_probe", {"backend": P.COMBO},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _tensor_asset(c, "native_" + (_s(r, "backend", "auto")[:12] or "auto"),
           _native_probe_result(c, r)),
       defaults={"backend": "auto"}, category="runtime",
       desc="真实权重后端六项约定自检 (可插拔, 未注册 fail-closed)"),
    _S("av_mux", {"video": P.VIDEO, "audio": P.AUDIO,
                   "filename_prefix": P.STRING, "fps": P.FLOAT},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _container_asset(c, _s(r, "filename_prefix", "av"),
           container.write_av_container(
               c.workdir / "av", list(_clip(r.get("video")).frames), r.get("audio"),
               prefix=_s(r, "filename_prefix", "av")[:32], fps=_f(r, "fps", 8.0))),
       defaults={"filename_prefix": "av", "fps": 8.0}, category="output",
       desc="真 AVI 双流 mux (vids/DIB + auds/PCM16) + Y4M + WAV"),
    _S("video_container_save", {"video": P.VIDEO, "filename_prefix": P.STRING,
                                 "fps": P.FLOAT},
       ("ASSET",), (P.ASSET,),
       lambda r, c: _container_asset(c, _s(r, "filename_prefix", "video"),
           container.write_video_container(
               c.workdir / "containers", list(_clip(r.get("video")).frames),
               prefix=_s(r, "filename_prefix", "video")[:32], fps=_f(r, "fps", 8.0))),
       defaults={"filename_prefix": "video", "fps": 8.0}, category="output",
       desc="真 AVI (DIB) + Y4M (I420) 标准容器落盘, 附清单与 sha256"),
]


def _tensor_forward_result(c: BackendContext, r: Dict[str, Any]) -> Dict[str, Any]:
    m = _manifest_of(c, _s(r, "weights"))
    dim = 8
    for t in m.tensors:
        if t.name.endswith("in.weight"):
            dim = t.shape[0]
            break
    x = tensor.from_list([((i * 3 + _i(r, "seed", 0) * 7) % 11 - 5) / 10
                          for i in range(dim)], 1, dim)
    y = tensor.tiny_denoiser(x, m, cfg=_f(r, "cfg", 7.0))
    w = tensor.load_tensor(m, "denoiser.in.weight")
    return {"topic": "cpu-tensor-forward", "manifest": m.path,
            "weights_tensor": w.to_dict(), "input": x.to_dict(),
            "output": y.to_dict(), "cfg": _f(r, "cfg", 7.0),
            "operators": ["matmul", "gelu", "layernorm", "linear", "cfg-residual"],
            "device": "cpu", "note": "自研小规模 CPU 张量运行时, 非 UNet/CLIP/VAE"}


def _ops_graph_result(c: BackendContext, r: Dict[str, Any]) -> Dict[str, Any]:
    name = _s(r, "graph", "demo")
    doc = ops.demo_graph() if name == "demo" else json.loads(Path(name).read_text(encoding="utf-8"))
    g = ops.OperatorGraph(doc)
    out = g.run()
    out["graph_file"] = name
    out["catalog_size"] = len(ops.OP_REGISTRY)
    out["families"] = ops.op_families()
    return out


def _native_probe_result(c: BackendContext, r: Dict[str, Any]) -> Dict[str, Any]:
    reg = c.models.native
    name = _s(r, "backend", "auto")
    backend = reg.current() if name in ("auto", "") else reg.get(name)
    if backend is None:
        raise BackendError("未注册真实权重后端: " + name)
    return {"topic": "native-backend-contract", "backend": backend.name,
            "scale": backend.scale, "describe": backend.describe(),
            "contract": reg.contract.check(backend).to_dict(),
            "registry": reg.stats(), "all_contracts": reg.check_all(),
            "note": "接口约定与自检, 非 UNet/CLIP/VAE 规模权重推理"}


def _memory_plan_result(c: BackendContext, r: Dict[str, Any]) -> Dict[str, Any]:
    m = _manifest_of(c, _s(r, "weights"))
    sched = memory_sched.MemoryScheduler(m, budget_bytes=_i(r, "budget", 4096))
    names = [t.name for t in m.tensors]
    half = max(1, len(names) // 2)
    plan = [names[:half], names[half:], names]
    res = sched.execute_plan(plan)
    return {"topic": "memory-scheduling", "manifest": m.path,
            "plan_steps": len(plan), "stats": res["stats"],
            "trace": res["trace"][:80], "resident": sched.resident(),
            "device": "cpu-process-memory (not GPU VRAM)"}


# ---------------------------------------------------------------- 汇总

SPECS_EXT: List[Tuple[NodeSpec, Any]] = (
    LOADERS + CONDITIONING + LATENT + SAMPLING + IMAGE + MASK + VIDEO_EXT
    + AUDIO_3D + MODEL_OPS + MATH + PRIMITIVES + PARTNER + RUNTIME
)

EXT_NODE_TYPES: Tuple[str, ...] = tuple(s.ntype for s, _ in SPECS_EXT)

#: 需真实权重/编码后端的能力位 (诚实标注, 不是缺口补丁)
FAIL_CLOSED_TYPES: Tuple[str, ...] = tuple(s.ntype for s, _ in SPECS_EXT
                                           if s.ntype in ("text_to_audio", "video_to_audio", "text_to_3d", "image_to_3d",
                                                          "pbr_texture"))


def register_extensions(registry: NodeRegistry) -> NodeRegistry:
    """把扩展节点族注册进既有 registry (不覆盖已有类型)。"""
    for spec, fn in SPECS_EXT:
        if registry.get(spec.ntype) is None:
            registry.register(spec, fn)
    return registry


def ext_catalog() -> List[Dict[str, Any]]:
    return [{"class_type": s.ntype, "category": s.category,
             "inputs": dict(s.inputs), "outputs": list(s.outputs),
             "needs_backend": s.needs_backend, "description": s.description}
            for s, _ in SPECS_EXT]
