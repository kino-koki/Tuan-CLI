"""自研节点族与注册表 —— 覆盖图片/视频全链路, 不桥接任何外部节点引擎。

节点输出为真实 Python 对象:
  ``Frame`` (IMAGE) / ``List[Frame]`` (FRAMES) / ``Latent`` (LATENT) /
  ``Clip`` (VIDEO) / ``MediaAsset`` (落盘产物) / ``ModelRef`` (模型引用)。
落盘类节点只返回**确实存在**的文件路径, 并附 sha256; fail-closed 不假成功。

节点类型覆盖 ComfyUI 最新版本常见的建图拓扑与视频工作流族:
  checkpoint / clip 编码 / latent / sampler / VAE / upscale / blend / mask /
  preview / save; 以及 EmptyVideoLatent / ImageToVideoLatent / VideoSampler /
  TiledVAEDecode / FrameInterpolate / VideoDeflicker / CreateVideo / SaveVideo /
  VideoLoad / Trim / Concat / Speed / Reverse / FPS / GIF / 音频占位。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import pixels
from .backends import BackendContext
from .types import (BackendError, MediaAsset, ModelRef, NodeInstance,
                    NodeSpec, PortType, WorkflowError)


@dataclass
class Latent:
    """结构化潜空间描述 (参考后端不持有真实张量)。"""
    width: int
    height: int
    frames: int = 1
    batch: int = 1
    seed: int = 0
    kind: str = "image"

    def to_dict(self) -> Dict[str, Any]:
        return {"width": self.width, "height": self.height, "frames": self.frames,
                "batch": self.batch, "seed": self.seed, "kind": self.kind}


@dataclass
class Conditioning:
    """文本条件 (正/负向提示词 + 引导参数)。"""
    positive: str = ""
    negative: str = ""
    cfg: float = 7.0

    def to_dict(self) -> Dict[str, Any]:
        return {"positive": self.positive, "negative": self.negative, "cfg": self.cfg}


@dataclass
class Clip:
    """帧序列 + 帧率 (内存中的视频对象)。"""
    frames: List[pixels.Frame]
    fps: float = 8.0
    width: int = 0
    height: int = 0

    def __post_init__(self) -> None:
        if self.frames:
            self.width = self.frames[0].width
            self.height = self.frames[0].height

    @property
    def count(self) -> int:
        return len(self.frames)


NodeFn = Callable[[Dict[str, Any], BackendContext], Tuple[Any, ...]]


class NodeRegistry:
    """节点类型 -> (声明, 执行函数)。"""
    def __init__(self) -> None:
        self._specs: Dict[str, NodeSpec] = {}
        self._fns: Dict[str, NodeFn] = {}

    def register(self, spec: NodeSpec, fn: NodeFn) -> None:
        if spec.ntype in self._specs:
            raise WorkflowError("节点类型重复注册: " + spec.ntype)
        self._specs[spec.ntype] = spec
        self._fns[spec.ntype] = fn

    def get(self, ntype: str) -> Optional[NodeSpec]:
        return self._specs.get(ntype)

    def fn(self, ntype: str) -> NodeFn:
        fn = self._fns.get(ntype)
        if fn is None:
            raise WorkflowError("未注册的节点执行函数: " + ntype)
        return fn

    def specs(self) -> Dict[str, NodeSpec]:
        return dict(self._specs)

    def catalog(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for name in sorted(self._specs):
            s = self._specs[name]
            out.append({"class_type": name, "inputs": dict(s.inputs),
                        "outputs": list(s.outputs), "out_types": list(s.out_types),
                        "category": s.category, "needs_backend": s.needs_backend,
                        "description": s.description})
        return out

    def execute(self, node: NodeInstance, resolved: Dict[str, Any],
                ctx: BackendContext) -> Tuple[Any, ...]:
        spec = self.get(node.ntype)
        if spec is None:
            raise WorkflowError("未知节点类型: " + node.ntype)
        if spec.needs_backend and ctx.backend is None:
            raise BackendError("节点 %s 需要推理后端, 当前未注册" % node.ntype)
        return self.fn(node.ntype)(resolved, ctx)


# ---------------------------------------------------------------- 辅助

def _s(resolved: Dict[str, Any], key: str, default: str = "") -> str:
    return str(resolved.get(key, default))


def _i(resolved: Dict[str, Any], key: str, default: int = 0) -> int:
    try:
        return int(resolved.get(key, default))
    except (TypeError, ValueError):
        raise BackendError("参数 %s 需要整数" % key)


def _f(resolved: Dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(resolved.get(key, default))
    except (TypeError, ValueError):
        raise BackendError("参数 %s 需要浮点数" % key)


def _asset(path: str, kind: str, **kw: Any) -> MediaAsset:
    return MediaAsset(path=path, kind=kind, sha256=pixels.file_sha256(path), **kw)


def _cond(v: Any) -> Conditioning:
    if isinstance(v, Conditioning):
        return v
    if isinstance(v, dict):
        return Conditioning(str(v.get("positive", "")), str(v.get("negative", "")),
                            float(v.get("cfg", 7.0)))
    return Conditioning(str(v))


def _frame(v: Any) -> pixels.Frame:
    if isinstance(v, pixels.Frame):
        return v
    raise BackendError("期望 IMAGE (Frame), 得到 %s" % type(v).__name__)


def _frames(v: Any) -> List[pixels.Frame]:
    if isinstance(v, list) and all(isinstance(x, pixels.Frame) for x in v):
        return list(v)
    if isinstance(v, Clip):
        return list(v.frames)
    raise BackendError("期望 FRAMES / Clip, 得到 %s" % type(v).__name__)


def _clip(v: Any) -> Clip:
    if isinstance(v, Clip):
        return v
    raise BackendError("期望 VIDEO (Clip), 得到 %s" % type(v).__name__)


def _latent(v: Any) -> Latent:
    if isinstance(v, Latent):
        return v
    raise BackendError("期望 LATENT, 得到 %s" % type(v).__name__)


def _resolve_model(ctx: BackendContext, name: str, kind: str = "diffusion") -> ModelRef:
    try:
        return ctx.models.resolve(name)
    except BackendError:
        # 参考后端允许按名创建引用条目, 但明确标注 family=reference, 不冒充真实权重
        ref = ModelRef(name=name, family="reference", kind=kind)
        ctx.models.register(ref)
        if ctx.models.memory.model_prefetch:
            ctx.models.prefetch(name)
        return ref


# ---------------------------------------------------------------- 节点实现

def n_checkpoint(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    name = _s(r, "ckpt_name", "reference-diffusion")
    model = _resolve_model(c, name, "diffusion")
    clip = _resolve_model(c, name + "#clip", "clip")
    vae = _resolve_model(c, name + "#vae", "vae")
    if c.models.memory.model_prefetch:
        c.models.prefetch(name)
    return model, clip, vae


def n_lora(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    base = r.get("model")
    lora = _resolve_model(c, _s(r, "lora_name", "reference-lora"), "lora")
    return (base if base is not None else lora,)


def n_clip_encode(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    return (Conditioning(positive=_s(r, "text"), negative=_s(r, "negative"),
                         cfg=_f(r, "cfg", 7.0)),)


def n_empty_latent(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    return (Latent(width=_i(r, "width", 512), height=_i(r, "height", 512),
                   batch=_i(r, "batch_size", 1), seed=_i(r, "seed", 0),
                   kind="image"),)


def n_empty_video_latent(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    return (Latent(width=_i(r, "width", 640), height=_i(r, "height", 360),
                   frames=_i(r, "length", 16), seed=_i(r, "seed", 0),
                   kind="video"),)


def n_i2v_latent(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    fr = _frame(r.get("image"))
    return (Latent(width=fr.width, height=fr.height,
                   frames=_i(r, "length", 16), seed=_i(r, "seed", 0),
                   kind="video"), fr)


def n_ksampler(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    lat = _latent(r.get("latent_image"))
    cond = _cond(r.get("positive"))
    neg = _cond(r.get("negative")) if "negative" in r else Conditioning()
    if lat.kind == "video":
        raise BackendError("ksampler 不接受 VIDEO_LATENT, 请用 video_sampler")
    frame = c.backend.synthesize_image(
        c, prompt=cond.positive, width=lat.width, height=lat.height,
        seed=_i(r, "seed", lat.seed), steps=_i(r, "steps", 20),
        cfg=_f(r, "cfg", cond.cfg), negative=neg.positive + "|" + cond.negative)
    return (frame,)


def n_video_sampler(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    lat = _latent(r.get("video_latent"))
    cond = _cond(r.get("positive"))
    start = r.get("start_image")
    start_fr = _frame(start) if start is not None else None
    frames = c.backend.synthesize_video(
        c, prompt=cond.positive, width=lat.width, height=lat.height,
        frames=lat.frames, fps=_f(r, "fps", 8.0), seed=_i(r, "seed", lat.seed),
        steps=_i(r, "steps", 20), cfg=_f(r, "cfg", cond.cfg),
        start=start_fr, strength=_f(r, "strength", 0.6))
    return (frames,)


def n_vae_decode(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    v = r.get("samples")
    if isinstance(v, pixels.Frame):
        return (v,)
    if isinstance(v, list) and all(isinstance(x, pixels.Frame) for x in v):
        return (v[0],)
    lat = _latent(v)
    # 参考后端把「解码」实现为确定性重建; 真实权重后端应覆盖此语义。
    fr = c.backend.synthesize_image(c, prompt="reconstruct", width=lat.width,
                                    height=lat.height, seed=lat.seed, steps=1,
                                    cfg=1.0)
    return (fr,)


def n_tiled_vae_decode(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    lat = r.get("samples")
    if isinstance(lat, list) and all(isinstance(x, pixels.Frame) for x in lat):
        return (list(lat),)
    if isinstance(lat, Latent):
        frames = c.backend.synthesize_video(
            c, prompt="tiled-decode", width=lat.width, height=lat.height,
            frames=lat.frames, fps=_f(r, "fps", 8.0), seed=lat.seed,
            steps=1, cfg=1.0)
        return (frames,)
    raise BackendError("tiled_vae_decode 需要 VIDEO_LATENT 或 FRAMES")


def n_upscale(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    fr = _frame(r.get("image"))
    return (c.backend.upscale(c, fr, _i(r, "factor", 2)),)


def n_blend(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    return (pixels.blend(_frame(r.get("image1")), _frame(r.get("image2")),
                         _f(r, "alpha", 0.5)),)


def n_mask(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    fr = _frame(r.get("image"))
    ratio = _f(r, "ratio", 0.5)
    data = bytearray(fr.data)
    cut = int(fr.width * min(1.0, max(0.0, ratio)))
    for y in range(fr.height):
        for x in range(cut, fr.width):
            i = (y * fr.width + x) * 3
            data[i] = (data[i] + 255) // 2
    return (pixels.Frame(fr.width, fr.height, bytes(data)),)


def n_preview(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    fr = _frame(r.get("images"))
    p = c.workdir / "preview" / ("preview_%s.png" % (c.node_id or "node"))
    pixels.write_png(p, fr)
    return (_asset(str(p), "image", width=fr.width, height=fr.height),)


def n_save_image(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    fr = _frame(r.get("images"))
    prefix = _s(r, "filename_prefix", "tuan")[:48] or "tuan"
    p = c.workdir / "images" / ("%s_%s.png" % (prefix, c.node_id or "node"))
    pixels.write_png(p, fr)
    return (_asset(str(p), "image", width=fr.width, height=fr.height),)


def n_frame_interpolate(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    return (c.backend.interpolate(c, _frames(r.get("frames")), _i(r, "factor", 2)),)


def n_deflicker(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    src = _frames(r.get("frames"))
    strength = _f(r, "strength", 0.25)
    out: List[pixels.Frame] = []
    for i, fr in enumerate(src):
        c.check()
        target = src[i - 1] if i > 0 else fr
        out.append(pixels.blend(fr, target, strength) if i > 0 else fr)
        c.progress(i + 1, len(src), "deflicker")
    return (out,)


def n_create_video(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    frames = _frames(r.get("frames"))
    if not frames:
        raise BackendError("CreateVideo 收到空帧序列")
    return (Clip(frames=frames, fps=_f(r, "fps", 8.0)),)


def n_save_video(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    clip = _clip(r.get("video"))
    prefix = _s(r, "filename_prefix", "tuan_video")[:48] or "tuan_video"
    stem = "%s_%s" % (prefix, c.node_id or "node")
    path = c.workdir / "videos" / (stem + ".png")
    # v71: asset_from_frames 返回 (str, str); 旧写法把 Path 变量 path 复用成
    # str, 随后 MediaAsset(path=...) 收的其实是 str。改名如实表达。
    written_path, sha = pixels.asset_from_frames(clip.frames, path, fps=clip.fps)
    d = c.workdir / "videos" / (stem + "_frames")
    files = pixels.write_frames(d, clip.frames)
    meta = {"fps": clip.fps, "frames": clip.count, "width": clip.width,
            "height": clip.height, "apng_sha256": sha, "frame_files": files,
            "format": "APNG (lossless, stdlib)", "engine": "tuan-mediaengine"}
    mp = c.workdir / "videos" / (stem + ".json")
    mp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return (MediaAsset(path=written_path, kind="video", width=clip.width,
                       height=clip.height, frames=clip.count, fps=clip.fps,
                       sha256=sha, metadata={"manifest": str(mp)}),)


def n_video_load(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    manifest = Path(_s(r, "path"))
    if not manifest.exists():
        raise BackendError("视频清单不存在: " + str(manifest))
    data = json.loads(manifest.read_text(encoding="utf-8"))
    frs: List[pixels.Frame] = []
    # 从 PNG 帧目录重建 (stdlib PNG 解码: 仅处理本引擎写出的 filter 0 RGB8)
    for fp in data.get("frame_files", []):
        frs.append(_decode_png(Path(fp)))
    return (Clip(frames=frs, fps=float(data.get("fps", 8.0))),)


def _decode_png(p: Path) -> pixels.Frame:
    raw = p.read_bytes()
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise BackendError("不支持的 PNG: " + str(p))
    pos, idat = 8, bytearray()
    w = h = 0
    while pos < len(raw):
        ln = int.from_bytes(raw[pos:pos + 4], "big")
        tag = raw[pos + 4:pos + 8]
        body = raw[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if tag == b"IHDR":
            w = int.from_bytes(body[0:4], "big")
            h = int.from_bytes(body[4:8], "big")
            if body[8] != 8 or body[9] != 2:
                raise BackendError("仅支持 RGB8 PNG")
        elif tag == b"IDAT":
            idat.extend(body)
        elif tag == b"IEND":
            break
    data = zlib_decompress(bytes(idat))
    stride = w * 3
    out = bytearray(w * h * 3)
    for y in range(h):
        if data[y * (stride + 1)] != 0:
            raise BackendError("仅支持 filter 0 PNG")
        out[y * stride:(y + 1) * stride] = data[y * (stride + 1) + 1:(y + 1) * (stride + 1)]
    return pixels.Frame(w, h, bytes(out))


def zlib_decompress(b: bytes) -> bytes:
    import zlib
    return zlib.decompress(b)


def n_video_container_load(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    """从自研真容器 (AVI / Y4M / 容器清单) 真解码回帧, 接进剪辑链。"""
    from .container import load_video_container
    fr, fps, fmt = load_video_container(_s(r, "path"))
    return (Clip(frames=fr, fps=fps),)


def n_video_trim(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    clip = _clip(r.get("video"))
    a, b = _i(r, "start", 0), _i(r, "end", clip.count)
    frs = clip.frames[max(0, a):max(0, b)]
    if not frs:
        raise BackendError("裁剪后为空")
    return (Clip(frames=frs, fps=clip.fps),)


def n_video_concat(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    a, b = _clip(r.get("video1")), _clip(r.get("video2"))
    if (a.width, a.height) != (b.width, b.height):
        raise BackendError("拼接要求同尺寸")
    return (Clip(frames=list(a.frames) + list(b.frames), fps=a.fps),)


def n_video_speed(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    clip = _clip(r.get("video"))
    factor = _f(r, "factor", 1.0)
    if factor <= 0:
        raise BackendError("变速系数必须为正")
    return (Clip(frames=list(clip.frames), fps=clip.fps * factor),)


def n_video_reverse(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    clip = _clip(r.get("video"))
    return (Clip(frames=list(reversed(clip.frames)), fps=clip.fps),)


def n_video_fps(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    clip = _clip(r.get("video"))
    return (Clip(frames=list(clip.frames), fps=_f(r, "fps", 8.0)),)


def n_video_pingpong(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    clip = _clip(r.get("video"))
    return (Clip(frames=list(clip.frames) + list(reversed(clip.frames))[1:],
                 fps=clip.fps),)


def n_video_gif(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    """导出无损 APNG 用作 GIF 等价预览 (stdlib 不实现有损 LZW GIF 编码)。"""
    clip = _clip(r.get("video"))
    p = c.workdir / "videos" / ("%s.gif.png" % (c.node_id or "node"))
    gif_path, sha = pixels.asset_from_frames(clip.frames, p, fps=clip.fps)
    return (MediaAsset(path=gif_path, kind="video", frames=clip.count, fps=clip.fps,
                       sha256=sha, metadata={"format": "APNG-as-GIF"}),)


def n_audio_stub(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    if not c.backend.caps.supports_audio:
        raise BackendError("后端不支持音频生成 (fail-closed, 不返回假音轨)")
    raise BackendError("音频后端未注册")


def n_literal(r: Dict[str, Any], c: BackendContext, key: str = "value") -> Tuple[Any, ...]:
    return (r.get(key),)


def n_model_sampling(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    return (r.get("model"),)


def n_sparse_attention(r: Dict[str, Any], c: BackendContext) -> Tuple[Any, ...]:
    if c.sparse is not None:
        c.sparse.enabled = bool(r.get("enabled", False))
        c.sparse.block_size = _i(r, "block_size", 64)
        c.sparse.sparsity = _f(r, "sparsity", 0.5)
    return (r.get("model"),)


# ---------------------------------------------------------------- 规格表

def _spec(ntype: str, inputs: Dict[str, str], outputs: Sequence[str],
          out_types: Sequence[str], fn: NodeFn, *, defaults: Optional[Dict[str, Any]] = None,
          category: str = "core", needs_backend: bool = False,
          progress: bool = False, desc: str = "",
          optional: Sequence[str] = ()) -> Tuple[NodeSpec, NodeFn]:
    return (NodeSpec(ntype=ntype, inputs=inputs, outputs=tuple(outputs),
                     out_types=tuple(out_types), defaults=dict(defaults or {}),
                     category=category, needs_backend=needs_backend,
                     supports_progress=progress, description=desc,
                     optional=tuple(optional)), fn)


SPECS: List[Tuple[NodeSpec, NodeFn]] = [
    _spec("checkpoint_loader", {"ckpt_name": PortType.COMBO},
          ("MODEL", "CLIP", "VAE"), (PortType.MODEL, PortType.CLIP, PortType.VAE),
          n_checkpoint, defaults={"ckpt_name": "reference-diffusion"},
          category="loaders", desc="模型/文本编码器/VAE 引用, 由自研 ModelManager 解析"),
    _spec("lora_loader", {"model": PortType.MODEL, "lora_name": PortType.COMBO},
          ("MODEL",), (PortType.MODEL,), n_lora,
          defaults={"lora_name": "reference-lora"}, category="loaders"),
    _spec("model_sampling", {"model": PortType.MODEL, "shift": PortType.FLOAT},
          ("MODEL",), (PortType.MODEL,), n_model_sampling,
          defaults={"shift": 8.0}, category="loaders"),
    _spec("sparse_attention", {"model": PortType.MODEL, "enabled": PortType.COMBO,
                               "block_size": PortType.INT, "sparsity": PortType.FLOAT},
          ("MODEL",), (PortType.MODEL,), n_sparse_attention,
          defaults={"enabled": "off", "block_size": 64, "sparsity": 0.5},
          category="loaders", desc="供应商/设备无关的稀疏注意力策略声明"),
    _spec("clip_text_encode", {"clip": PortType.CLIP, "text": PortType.STRING,
                               "negative": PortType.STRING, "cfg": PortType.FLOAT},
          ("CONDITIONING",), (PortType.CONDITIONING,), n_clip_encode,
          defaults={"text": "", "negative": "", "cfg": 7.0},
          optional=("clip",), category="conditioning"),
    _spec("empty_latent_image", {"width": PortType.INT, "height": PortType.INT,
                                 "batch_size": PortType.INT, "seed": PortType.INT},
          ("LATENT",), (PortType.LATENT,), n_empty_latent,
          defaults={"width": 512, "height": 512, "batch_size": 1, "seed": 0},
          category="latent"),
    _spec("empty_video_latent", {"width": PortType.INT, "height": PortType.INT,
                                 "length": PortType.INT, "seed": PortType.INT},
          ("VIDEO_LATENT",), (PortType.VIDEO_LATENT,), n_empty_video_latent,
          defaults={"width": 640, "height": 360, "length": 16, "seed": 0},
          category="latent", desc="对齐 EmptyHunyuanLatentVideo / LTXV 空视频 latent"),
    _spec("image_to_video_latent", {"image": PortType.IMAGE, "length": PortType.INT,
                                    "seed": PortType.INT, "strength": PortType.FLOAT},
          ("VIDEO_LATENT", "IMAGE"), (PortType.VIDEO_LATENT, PortType.IMAGE),
          n_i2v_latent, defaults={"length": 16, "seed": 0, "strength": 0.6},
          category="latent", desc="图生视频起始帧条件 (对标 Wan22ImageToVideoLatent)"),
    _spec("ksampler", {"model": PortType.MODEL, "positive": PortType.CONDITIONING,
                       "negative": PortType.CONDITIONING, "latent_image": PortType.LATENT,
                       "seed": PortType.INT, "steps": PortType.INT, "cfg": PortType.FLOAT,
                       "sampler_name": PortType.COMBO, "scheduler": PortType.COMBO},
          ("IMAGE",), (PortType.IMAGE,), n_ksampler,
          defaults={"seed": 0, "steps": 20, "cfg": 7.0,
                    "sampler_name": "euler", "scheduler": "normal"},
          optional=("negative",), category="sampling", needs_backend=True,
          progress=True),
    _spec("video_sampler", {"model": PortType.MODEL, "positive": PortType.CONDITIONING,
                            "video_latent": PortType.VIDEO_LATENT,
                            "start_image": PortType.IMAGE, "seed": PortType.INT,
                            "steps": PortType.INT, "cfg": PortType.FLOAT,
                            "fps": PortType.FLOAT, "strength": PortType.FLOAT},
          ("FRAMES",), (PortType.FRAMES,), n_video_sampler,
          defaults={"seed": 0, "steps": 20, "cfg": 7.0, "fps": 8.0, "strength": 0.6},
          optional=("start_image",), category="sampling",
          needs_backend=True, progress=True,
          desc="时序一致性采样, 支持图生视频起始帧"),
    _spec("vae_decode", {"samples": PortType.LATENT, "vae": PortType.VAE},
          ("IMAGE",), (PortType.IMAGE,), n_vae_decode, category="latent",
          needs_backend=True),
    _spec("tiled_vae_decode", {"samples": PortType.VIDEO_LATENT, "fps": PortType.FLOAT},
          ("FRAMES",), (PortType.FRAMES,), n_tiled_vae_decode,
          defaults={"fps": 8.0}, category="latent", needs_backend=True,
          desc="分块视频 VAE 解码 (对标 LTXV Spatio Temporal Tiled VAE Decode)"),
    _spec("image_upscale", {"image": PortType.IMAGE, "factor": PortType.INT},
          ("IMAGE",), (PortType.IMAGE,), n_upscale, defaults={"factor": 2},
          category="image", needs_backend=True),
    _spec("image_blend", {"image1": PortType.IMAGE, "image2": PortType.IMAGE,
                          "alpha": PortType.FLOAT},
          ("IMAGE",), (PortType.IMAGE,), n_blend, defaults={"alpha": 0.5},
          category="image"),
    _spec("image_mask", {"image": PortType.IMAGE, "ratio": PortType.FLOAT},
          ("IMAGE",), (PortType.IMAGE,), n_mask, defaults={"ratio": 0.5},
          category="image"),
    _spec("preview_image", {"images": PortType.IMAGE},
          ("ASSET",), (PortType.ASSET,), n_preview, category="output"),
    _spec("save_image", {"images": PortType.IMAGE, "filename_prefix": PortType.STRING},
          ("ASSET",), (PortType.ASSET,), n_save_image,
          defaults={"filename_prefix": "tuan"}, category="output"),
    _spec("frame_interpolate", {"frames": PortType.FRAMES, "factor": PortType.INT},
          ("FRAMES",), (PortType.FRAMES,), n_frame_interpolate,
          defaults={"factor": 2}, category="video", needs_backend=True, progress=True),
    _spec("video_deflicker", {"frames": PortType.FRAMES, "strength": PortType.FLOAT},
          ("FRAMES",), (PortType.FRAMES,), n_deflicker,
          defaults={"strength": 0.25}, category="video", progress=True,
          desc="时序去闪烁 (对齐 Video Deflicker 修复语义)"),
    _spec("create_video", {"frames": PortType.FRAMES, "fps": PortType.FLOAT},
          ("VIDEO",), (PortType.VIDEO,), n_create_video,
          defaults={"fps": 8.0}, category="video"),
    _spec("save_video", {"video": PortType.VIDEO, "filename_prefix": PortType.STRING},
          ("ASSET",), (PortType.ASSET,), n_save_video,
          defaults={"filename_prefix": "tuan_video"}, category="output"),
    _spec("video_load", {"path": PortType.STRING},
          ("VIDEO",), (PortType.VIDEO,), n_video_load, category="video"),
    _spec("video_container_load", {"path": PortType.STRING},
          ("VIDEO",), (PortType.VIDEO,), n_video_container_load, category="video",
          desc="从自研 AVI(DIB) / Y4M(I420) / 容器清单真解码回帧"),
    _spec("video_trim", {"video": PortType.VIDEO, "start": PortType.INT,
                         "end": PortType.INT},
          ("VIDEO",), (PortType.VIDEO,), n_video_trim,
          defaults={"start": 0, "end": 16}, category="video"),
    _spec("video_concat", {"video1": PortType.VIDEO, "video2": PortType.VIDEO},
          ("VIDEO",), (PortType.VIDEO,), n_video_concat, category="video"),
    _spec("video_speed", {"video": PortType.VIDEO, "factor": PortType.FLOAT},
          ("VIDEO",), (PortType.VIDEO,), n_video_speed,
          defaults={"factor": 1.0}, category="video"),
    _spec("video_reverse", {"video": PortType.VIDEO},
          ("VIDEO",), (PortType.VIDEO,), n_video_reverse, category="video"),
    _spec("video_pingpong", {"video": PortType.VIDEO},
          ("VIDEO",), (PortType.VIDEO,), n_video_pingpong, category="video"),
    _spec("video_fps", {"video": PortType.VIDEO, "fps": PortType.FLOAT},
          ("VIDEO",), (PortType.VIDEO,), n_video_fps,
          defaults={"fps": 8.0}, category="video"),
    _spec("video_gif", {"video": PortType.VIDEO},
          ("ASSET",), (PortType.ASSET,), n_video_gif, category="output"),
    _spec("audio_stub", {"text": PortType.STRING},
          ("AUDIO",), (PortType.AUDIO,), n_audio_stub,
          defaults={"text": ""}, category="audio", needs_backend=True,
          desc="音频能力占位: 未注册后端时 fail-closed"),
    _spec("int_literal", {"value": PortType.INT},
          ("INT",), (PortType.INT,),
          lambda r, c: n_literal(r, c), category="primitives"),
    _spec("float_literal", {"value": PortType.FLOAT},
          ("FLOAT",), (PortType.FLOAT,),
          lambda r, c: n_literal(r, c), category="primitives"),
    _spec("string_literal", {"value": PortType.STRING},
          ("STRING",), (PortType.STRING,),
          lambda r, c: n_literal(r, c), category="primitives"),
]

NODE_SPECS: Dict[str, NodeSpec] = {s.ntype: s for s, _ in SPECS}


def default_registry() -> NodeRegistry:
    reg = NodeRegistry()
    for spec, fn in SPECS:
        reg.register(spec, fn)
    # 延迟导入避免循环: 扩展节点族依赖本模块的 NodeSpec / 执行辅助函数
    from .nodes_ext import register_extensions
    return register_extensions(reg)
