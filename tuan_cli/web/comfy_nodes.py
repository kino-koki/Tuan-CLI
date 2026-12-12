"""ComfyUI 式核心节点族 —— 视频工作台能力对齐 ComfyUI 最新版本。

定位: 让本工作台能表达 ComfyUI 的**核心建图拓扑** (checkpoint → CLIP 文本编码 →
latent → KSampler → VAE decode → 预览/保存), 使 ComfyUI 工作流能较直接地映射过来。
与 graph_api.py 既有节点 (diffusion_image / diffusion_video / audio_* / video_encode)
互补: 那批是"一句话出图出片"; 这批是 ComfyUI 式**可组合管线节点**。

诚实边界 (与全仓 fail-closed / "绝不假成功" 语义一致):
  * 本项目后端是**远端扩散 API** (together / stability / openai), 不是本地
    Stable Diffusion 进程。因此 ComfyUI 里依赖**本地 latent 空间**的操作
    (``vae_encode`` 图→latent、``controlnet``) 无法在远端 API 上等价实现 ——
    这些节点**注册存在、拓扑可连**, 但执行时明确抛"需本地 SD 后端", 绝不
    返回假结果冒充成功。
  * 能在远端/本地真实落地的节点则**真做事**:
      - ``ksampler``        → 走 DiffusionClient.text_to_image (steps/cfg/seed 映射)
      - ``clip_text_encode``→ 正/负向提示词构造 (conditioning)
      - ``checkpoint_loader``→ provider/model 选择 (模型引用)
      - ``video_t2v`` / ``video_i2v`` → 远端扩散文生/图生视频 (Wan2.2 / Sora, 真出片)
      - ``video_interpolate`` / ``video_upscale`` / ``video_noise`` → ffmpeg 真实像素处理
        (帧插值 minterpolate / 超分 scale+unsharp / 颗粒 noise)
      - ``video_fade`` / ``video_flow`` / ``video_blend`` → ffmpeg 转场/光流/混合合成
      - ``upscale`` / ``image_blend`` / ``image_mask`` → 本地 Pillow 真实像素操作
      - ``preview_image`` / ``image_save`` → 落盘供前端预览
      - ``latent_empty``    → 结构性占位 (携带宽高/批次), 无需后端
  * 所有节点沿用 graph_api 的输出形状 ``{out_path, image, media_rel, ...}``,
    前端画布无需改动即可消费。

Pillow 属可选 extra (video/pdf); 未安装时像素类节点 fail-closed 报"缺 Pillow",
不静默降级。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .dataflow_graph import FlowNode

#: 本模块提供的 ComfyUI 式节点类型 (供 suite_exec_fn 注册 / 前端调色板)。
COMFY_NODE_TYPES: tuple[str, ...] = (
    "checkpoint_loader",   # 模型选择 (provider/model 引用)
    "clip_text_encode",    # 提示词条件 (正/负向)
    "latent_empty",        # 空 latent 占位 (宽高/批次)
    "ksampler",            # 采样: model+正/负条件+latent → 图片 (远端 text_to_image)
    "vae_decode",          # latent→图片 (远端 API 内部解码, 此处透传)
    "vae_encode",          # 图片→latent (需本地 SD, fail-closed)
    "controlnet",          # ControlNet 引导 (需本地 SD, fail-closed)
    "img2img",             # 图生图 (远端 image-to-image; 端点缺失时 fail-closed)
    "upscale",             # 本地放大 (Pillow LANCZOS)
    "image_blend",         # 本地混合 (Pillow alpha)
    "image_mask",          # 本地遮罩 (Pillow)
    "preview_image",       # 预览落盘
    "image_save",          # 保存落盘 (显式命名)
    # --- AI 视频工作流 (对齐 ComfyUI Video Helper Suite / VHS, ffmpeg 真实落地) ---
    "video_load",          # 载入视频 → 元数据 (时长/fps/分辨率, ffprobe)
    "video_frames",        # 抽帧 → 序列图片 (供 diffusion/upscale 逐帧处理)
    "video_concat",        # 拼接多段视频 (VHS VideoCombine)
    "video_trim",          # 裁剪时间段 [start, end]
    "video_speed",         # 变速 (setpts)
    "video_reverse",       # 倒放
    "video_pingpong",      # 正放+倒放循环 (boomerang)
    "video_fps",           # 改帧率
    "video_gif",           # 导出 GIF
    # --- AI 视频生成 (远端扩散: Wan2.2 / Sora, 真实落地) ---
    "video_t2v",           # 文生视频 (Wan2.2-T2V / sora-2)
    "video_i2v",           # 图生视频 (Wan2.2-I2V / sora-2, 接上游 image)
    "video_to_video",      # 视频到视频像素管线 (超分/加噪/重定时/变速, 单遍 ffmpeg)
    # --- AI 视频后处理 (ffmpeg 真实落地: 帧插值/超分/噪点/转场/光流/混合) ---
    "video_interpolate",   # 帧插值 (RIFE/FILM 风格, minterpolate)
    "video_upscale",       # 视频超分 (scale+unsharp)
    "video_noise",         # 加颗粒噪点 (AddNoise)
    "video_fade",          # 淡入/淡出转场
    "video_flow",          # 光流合成 (flow-based compositing)
    "video_blend",         # 两段视频混合合成 (blend/overlay)
    # --- 团队协作 (共享任务板, 真实落盘 <workspace>/.tuan/task_board.json) ---
    "team_task_create",    # 建任务 (标题/指派/优先级/描述, 角色化 fail-closed)
    "team_task_assign",    # 改派任务 (接上游 task 或显式 task_id, 仅管理层)
)


def exec_comfy_node(node: FlowNode, inputs: Dict[str, Any], ctx: Dict[str, Any]) -> Any:
    """ComfyUI 式节点统一分发 (由 suite_exec_fn 调用)。fail-closed: 未知类型抛错。"""
    ntype = node.ntype
    if ntype == "checkpoint_loader":
        return _exec_checkpoint_loader(node, inputs)
    if ntype == "clip_text_encode":
        return _exec_clip_text_encode(node, inputs)
    if ntype == "latent_empty":
        return _exec_latent_empty(node, inputs)
    if ntype == "ksampler":
        return _exec_ksampler(node, inputs, ctx)
    if ntype == "vae_decode":
        return _exec_vae_decode(node, inputs, ctx)
    if ntype == "vae_encode":
        raise ValueError(
            "vae_encode (图→latent) 需要本地 Stable Diffusion 后端; "
            "当前后端为远端扩散 API, 无法在 latent 空间操作 (fail-closed, 不返回假结果)")
    if ntype == "controlnet":
        raise ValueError(
            "controlnet 需要本地 Stable Diffusion + ControlNet 权重; "
            "当前后端为远端扩散 API, 暂不支持 (fail-closed)")
    if ntype == "upscale":
        return _exec_upscale(node, inputs, ctx)
    if ntype == "img2img":
        return _exec_img2img(node, inputs, ctx)
    if ntype == "image_blend":
        return _exec_image_blend(node, inputs, ctx)
    if ntype == "image_mask":
        return _exec_image_mask(node, inputs, ctx)
    if ntype in ("preview_image", "image_save"):
        return _exec_image_save(node, inputs, ctx)
    # --- AI 视频工作流 (VHS 式, ffmpeg 真实落地) ---
    if ntype == "video_load":
        return _exec_video_load(node, inputs, ctx)
    if ntype == "video_frames":
        return _exec_video_frames(node, inputs, ctx)
    if ntype == "video_concat":
        return _exec_video_concat(node, inputs, ctx)
    if ntype == "video_trim":
        return _exec_video_trim(node, inputs, ctx)
    if ntype == "video_speed":
        return _exec_video_speed(node, inputs, ctx)
    if ntype == "video_reverse":
        return _exec_video_reverse(node, inputs, ctx)
    if ntype == "video_pingpong":
        return _exec_video_pingpong(node, inputs, ctx)
    if ntype == "video_fps":
        return _exec_video_fps(node, inputs, ctx)
    if ntype == "video_gif":
        return _exec_video_gif(node, inputs, ctx)
    # --- AI 视频生成 (远端扩散, 真实落地) ---
    if ntype == "video_t2v":
        return _exec_video_t2v(node, inputs, ctx)
    if ntype == "video_i2v":
        return _exec_video_i2v(node, inputs, ctx)
    if ntype == "video_to_video":
        return _exec_video_to_video(node, inputs, ctx)
    # --- AI 视频后处理 (ffmpeg 真实落地) ---
    if ntype == "video_interpolate":
        return _exec_video_interpolate(node, inputs, ctx)
    if ntype == "video_upscale":
        return _exec_video_upscale(node, inputs, ctx)
    if ntype == "video_noise":
        return _exec_video_noise(node, inputs, ctx)
    if ntype == "video_fade":
        return _exec_video_fade(node, inputs, ctx)
    if ntype == "video_flow":
        return _exec_video_flow(node, inputs, ctx)
    if ntype == "video_blend":
        return _exec_video_blend(node, inputs, ctx)
    # --- 团队协作 (共享任务板, 真实落盘) ---
    if ntype == "team_task_create":
        return _exec_team_task_create(node, inputs, ctx)
    if ntype == "team_task_assign":
        return _exec_team_task_assign(node, inputs, ctx)
    raise ValueError(f"未知 ComfyUI 节点类型: {ntype}")


# ---------------------------------------------------------------------------
# 复用 graph_api 的媒体辅助 (避免复制): 延迟导入防循环。
# ---------------------------------------------------------------------------

def _workspace_of(ctx: Dict[str, Any]) -> str:
    from .graph_api import _workspace_of as _w

    return _w(ctx)


def _media_out_path(workspace: str, suffix: str, prefix: str) -> str:
    from .graph_api import _media_out_path as _m

    return _m(workspace, suffix, prefix)


def _media_rel(workspace: str, out_path: str) -> str:
    from .graph_api import _media_rel as _r

    return _r(workspace, out_path)


def _save_bytes(data: bytes, path: str) -> None:
    from .graph_api import _save_bytes as _s

    _s(data, path)


def _image_path_from(value: Any, workspace: str) -> str:
    from .graph_api import _image_path_from as _i

    return _i(value, workspace)


def _dict_input(inputs: Dict[str, Any], key: str) -> Dict[str, Any]:
    """取上游输出里的 dict 字段 (单次 isinstance 收窄, 供 mypy 与运行时共用)。

    上游节点 (checkpoint_loader / clip_text_encode / latent_empty / ksampler)
    输出的是 dict; 非 dict (缺失/None/裸值) 一律回落空 dict, 让调用方 `.get`
    安全取默认值, 避免 union-attr。
    """
    val = inputs.get(key)
    return val if isinstance(val, dict) else {}


def _require_pillow() -> Any:
    """返回 PIL.Image 模块; 未安装则 fail-closed 抛错 (不静默降级)。"""
    try:
        from PIL import Image  # noqa: F401

        return Image
    except ImportError as exc:  # pragma: no cover - 环境相关
        raise ValueError(
            "该节点需要 Pillow (pip install 'tuan-cli[video]'); 当前未安装 (fail-closed)") from exc


def _load_image(value: Any, workspace: str) -> Any:
    """从上游输出/参数加载 PIL Image; 缺有效路径则 fail-closed。"""
    Image = _require_pillow()
    path = _image_path_from(value, workspace)
    if not path or not Path(path).exists():
        raise ValueError(f"缺少有效输入图片: {value!r}")
    return Image.open(path)


def _emit_image(img: Any, ctx: Dict[str, Any], prefix: str,
                name: Optional[str] = None) -> Dict[str, Any]:
    """把 PIL Image 落盘 PNG 并返回标准输出形状。"""
    workspace = _workspace_of(ctx)
    if name:
        base = Path(workspace) / "media"
        base.mkdir(parents=True, exist_ok=True)
        out = str(base / name)
        if not out.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            out += ".png"
    else:
        out = _media_out_path(workspace, ".png", prefix)
    img.save(out)
    return {"out_path": out, "image": out,
            "media_rel": _media_rel(workspace, out)}


# ---------------------------------------------------------------------------
# 模型 / 条件 / latent
# ---------------------------------------------------------------------------

def _exec_checkpoint_loader(node: FlowNode, inputs: Dict[str, Any]) -> Dict[str, Any]:
    """checkpoint_loader: 选定 provider + model, 产出模型引用 (下游 ksampler 消费)。

    对齐 ComfyUI "CheckpointLoaderSimple": 输出 MODEL / CLIP / VAE 三端口语义;
    这里合并为一个 model 引用 dict (远端 API 下 CLIP/VAE 由 provider 内部持有)。
    """
    p = node.params
    provider = str(p.get("provider") or inputs.get("provider") or "auto")
    model = str(p.get("model") or inputs.get("model") or p.get("ckpt_name") or "")
    if not model:
        raise ValueError("checkpoint_loader 缺 model (如 FLUX.1-schnell / sdxl) (fail-closed)")
    return {"provider": provider, "model": model.split(",")[0].strip(),
            "ckpt_name": model}


def _exec_clip_text_encode(node: FlowNode, inputs: Dict[str, Any]) -> Dict[str, Any]:
    """clip_text_encode: 正/负向提示词条件 (对齐 CLIPTextEncode)。

    输出 {text, negative, conditioning}: text 为正向提示 (供 ksampler),
    negative 为负向 (远端 API 若不支持负向则被 ksampler 拼接进正向作为引导)。
    """
    p = node.params
    text = str(p.get("text") or p.get("prompt") or inputs.get("text")
               or inputs.get("prompt") or "")
    negative = str(p.get("negative") or inputs.get("negative") or "")
    if not text:
        raise ValueError("clip_text_encode 缺 text/prompt (fail-closed)")
    return {"text": text, "prompt": text, "negative": negative,
            "conditioning": text}


def _exec_latent_empty(node: FlowNode, inputs: Dict[str, Any]) -> Dict[str, Any]:
    """latent_empty: 空 latent 占位 (对齐 EmptyLatentImage) —— 携带宽高/批次。

    远端 API 不暴露真 latent, 但本节点承载"画布尺寸/批次"语义, ksampler 据此
    取 width/height/batch_size。纯结构, 无需后端。
    """
    p = node.params
    width = int(p.get("width") or inputs.get("width") or 1024)
    height = int(p.get("height") or inputs.get("height") or 1024)
    batch_size = int(p.get("batch_size") or 1)
    return {"width": width, "height": height, "batch_size": batch_size,
            "latent": True}


# ---------------------------------------------------------------------------
# 采样 / 解码
# ---------------------------------------------------------------------------

def _exec_ksampler(node: FlowNode, inputs: Dict[str, Any],
                   ctx: Dict[str, Any]) -> Dict[str, Any]:
    """ksampler: 采样节点 (对齐 KSampler) —— 远端 text_to_image 落地。

    ComfyUI 语义映射:
      model      ← checkpoint_loader
      positive   ← clip_text_encode.text
      negative   ← clip_text_encode.negative (远端不支持则并入正向)
      latent     ← latent_empty (取 width/height/batch)
    参数: steps / cfg / seed / sampler_name / denoise。
    """
    from ..media.diffusion_client import DiffusionClient, detect_provider

    p = node.params
    workspace = _workspace_of(ctx)

    # 模型引用: 上游 checkpoint_loader 优先, 否则节点参数
    model_ref = _dict_input(inputs, "model")
    provider = str(p.get("provider") or model_ref.get("provider") or "auto")
    prov = detect_provider(provider)
    if not prov:
        raise ValueError("ksampler: 未检测到扩散 provider "
                         "(设置 TOGETHER_API_KEY / STABILITY_API_KEY / OPENAI_API_KEY)")
    model = str(p.get("model") or model_ref.get("model") or "")
    if not model:
        defaults = {"together": "black-forest-labs/FLUX.1-schnell",
                    "stability": "stable-diffusion-xl-1024-v1-0",
                    "openai": "gpt-image-1"}
        model = defaults.get(prov, "")
    model = model.split(",")[0].strip()

    api_key_env = {"together": "TOGETHER_API_KEY",
                   "stability": "STABILITY_API_KEY",
                   "openai": "OPENAI_API_KEY"}.get(prov, "")
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        raise ValueError(f"ksampler: 缺少 {api_key_env}")

    # 提示词: 正向 (上游 clip_text_encode.text / prompt)
    pos_src = _dict_input(inputs, "positive")
    prompt = str(p.get("prompt") or pos_src.get("text") or inputs.get("prompt")
                 or inputs.get("text") or "")
    if not prompt:
        raise ValueError("ksampler 缺正向提示词 (接 clip_text_encode 或给 prompt) (fail-closed)")
    # 负向: 远端多数不单列负向 → 并入正向作为引导 (诚实标注)
    negative = str(pos_src.get("negative") or p.get("negative") or "")
    effective_prompt = f"{prompt}\n避免: {negative}" if negative else prompt

    # 尺寸: 上游 latent_empty 优先
    latent = _dict_input(inputs, "latent_image")
    width = int(p.get("width") or latent.get("width") or 1024)
    height = int(p.get("height") or latent.get("height") or 1024)
    steps = int(p.get("steps") or 30)
    seed = p.get("seed")
    seed_i = int(seed) if seed not in (None, "") else None

    client = DiffusionClient()
    result = client.text_to_image(prov, model, effective_prompt, width=width,
                                  height=height, steps=steps, api_key=api_key,
                                  seed=seed_i)
    if "error" in result:
        raise ValueError(f"ksampler 失败: {result['error']}")

    out = _media_out_path(workspace, ".png", "ksampler")
    _save_bytes(result["data"], out)
    return {"out_path": out, "image": out, "media_rel": _media_rel(workspace, out),
            "provider": prov, "model": model, "steps": steps, "cfg": p.get("cfg"),
            "seed": seed_i, "latent": {"width": width, "height": height,
                                       "batch_size": int(latent.get("batch_size") or 1)}}


def _exec_vae_decode(node: FlowNode, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """vae_decode: latent→图片 (对齐 VAEDecode)。

    远端扩散 API 在出图时已在服务端完成 latent→像素解码, 故本节点为**诚实透传**:
    把 ksampler 产出的图片端口透传给下游 (preview/save/upscale)。绝无本地 latent。
    """
    workspace = _workspace_of(ctx)
    for key in ("samples", "image", "latent"):
        if key in inputs:
            val = inputs[key]
            path = _image_path_from(val, workspace)
            if path and Path(path).exists():
                return {"out_path": path, "image": path,
                        "media_rel": _media_rel(workspace, path), "decoded": True}
            # 上游是 ksampler 输出 dict (含 image 键) 但路径解析失败 → 继续找
    raise ValueError("vae_decode 缺上游图片 (接 ksampler.samples) (fail-closed)")


# ---------------------------------------------------------------------------
# 本地像素操作 (Pillow): upscale / blend / mask / save
# ---------------------------------------------------------------------------

def _exec_upscale(node: FlowNode, inputs: Dict[str, Any],
                  ctx: Dict[str, Any]) -> Dict[str, Any]:
    """upscale: 本地放大 (对齐 ImageUpscale / UpscaleLatent 的像素版)。

    按 factor 倍数或 target 目标宽高等比放大, LANCZOS 重采样。纯本地。
    """
    Image = _require_pillow()
    workspace = _workspace_of(ctx)
    src = None
    for key in ("image", "samples", "pixels"):
        if key in inputs:
            src = inputs[key]
            break
    img = _load_image(src if src is not None else node.params.get("image_path"), workspace)
    p = node.params
    factor = float(p.get("factor") or 0)
    tw = int(p.get("target_width") or 0)
    th = int(p.get("target_height") or 0)
    w, h = img.size
    if tw and th:
        new_w, new_h = tw, th
    elif factor > 0:
        new_w, new_h = max(1, int(w * factor)), max(1, int(h * factor))
    else:
        raise ValueError("upscale 需 factor 或 target_width/target_height (fail-closed)")
    up = img.resize((new_w, new_h), Image.LANCZOS)
    out = _emit_image(up, ctx, "upscale")
    out.update({"width": new_w, "height": new_h, "src_width": w, "src_height": h})
    return out


def _exec_image_blend(node: FlowNode, inputs: Dict[str, Any],
                      ctx: Dict[str, Any]) -> Dict[str, Any]:
    """image_blend: 两图 alpha 混合 (对齐 ImageBlend)。blend 比例取自 factor。"""
    Image = _require_pillow()
    workspace = _workspace_of(ctx)
    a = _load_image(inputs.get("image1") or inputs.get("image_a"), workspace).convert("RGBA")
    b = _load_image(inputs.get("image2") or inputs.get("image_b"), workspace).convert("RGBA")
    if a.size != b.size:
        b = b.resize(a.size, Image.LANCZOS)
    factor = float(node.params.get("factor") or node.params.get("blend") or 0.5)
    factor = min(1.0, max(0.0, factor))
    blended = Image.blend(a, b, factor)
    out = _emit_image(blended, ctx, "blend")
    out.update({"blend": factor})
    return out


def _exec_image_mask(node: FlowNode, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """image_mask: 用遮罩图 alpha 合成 (对齐 ImageCompositeMasked 的简化版)。

    source 图按 mask 图的灰度/alpha 合成到 destination 上。
    """
    Image = _require_pillow()
    workspace = _workspace_of(ctx)
    dest = _load_image(inputs.get("destination") or inputs.get("base"), workspace).convert("RGBA")
    src = _load_image(inputs.get("source") or inputs.get("image"), workspace).convert("RGBA")
    mask = _load_image(inputs.get("mask"), workspace).convert("L").resize(dest.size, Image.LANCZOS)
    if src.size != dest.size:
        src = src.resize(dest.size, Image.LANCZOS)
    dest.paste(src, (0, 0), mask)
    out = _emit_image(dest, ctx, "mask")
    return out


def _exec_image_save(node: FlowNode, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """preview_image / image_save: 落盘供前端预览 (对齐 SaveImage / PreviewImage)。

    支持显式 filename_prefix; 复制上游图片到 media/ 下标准命名。
    """
    workspace = _workspace_of(ctx)
    src = None
    for key in ("image", "samples", "pixels"):
        if key in inputs:
            src = inputs[key]
            break
    img = _load_image(src if src is not None else node.params.get("image_path"), workspace)
    prefix = str(node.params.get("filename_prefix") or "comfyui")
    out = _emit_image(img, ctx, prefix)
    out["saved"] = True
    return out


# ===========================================================================
# AI 视频工作流 (对齐 ComfyUI Video Helper Suite / VHS) —— ffmpeg 真实落地
# ---------------------------------------------------------------------------
# 这些节点把 ComfyUI 生态最流行的视频工作流 (VHS: LoadVideo/VideoCombine/抽帧/
# 变速/倒放/拼GIF) 原生搬进 Tuan 的节点图, 全部经 ffmpeg 真实执行 (非假成功)。
# ffmpeg 是可选依赖: 缺失时 fail-closed 明确报错, 绝不静默返回假结果。
# ===========================================================================

def _require_ffmpeg() -> str:
    """定位 ffmpeg 可执行文件; 缺失则 fail-closed (视频节点全依赖它)。

    复用 code_anim_render.find_ffmpeg 的稳健定位 (TUAN_FFMPEG 环境变量 →
    mh cache → imageio-ffmpeg 捆绑二进制 → 系统 PATH), 比裸 shutil.which 更可靠。
    返回 ffmpeg 可执行路径。
    """
    from .code_anim_render import find_ffmpeg

    exe = find_ffmpeg()
    if not exe:
        raise ValueError(
            "视频节点需要 ffmpeg (未找到)。请安装 ffmpeg (winget install ffmpeg / "
            "apt install ffmpeg) 或 pip install imageio-ffmpeg, 或设 TUAN_FFMPEG 指向 "
            "ffmpeg 可执行文件。")
    return exe


def _ff_run(args: List[str], timeout: float = 300.0) -> "tuple[int, str]":
    """用定位到的 ffmpeg 执行一条命令, 返回 (rc, stderr)。

    与 videowatch._ff.ffmpeg_run 不同: 这里不依赖 ffmpeg 在 PATH 上, 而是用
    find_ffmpeg() 定位到的绝对路径直接调用 (兼容 Windows 无 PATH 场景)。
    """
    import subprocess
    import sys as _sys

    exe = _require_ffmpeg()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if _sys.platform == "win32" else 0
    cmd = [exe, "-nostdin", "-hide_banner", "-loglevel", "error", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=flags)
        return proc.returncode, proc.stderr.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return -1, f"timeout after {timeout}s"
    except OSError as exc:
        return -1, str(exc)


_VCODEC: Optional[str] = None  # 缓存探测到的可用视频编码器


def _vcodec() -> str:
    """选一个可用的视频编码器 (优先 libx264, 回退 mpeg4), 探测一次并缓存。

    不同 ffmpeg 构建编码器差异很大 (精简构建常无 libx264), 故运行时探测而非
    硬编码: libx264 (H.264, 兼容性最好) > libopenh264 > mpeg4 (ffmpeg 原生, 始终可用)。
    """
    global _VCODEC
    if _VCODEC:
        return _VCODEC
    exe = _require_ffmpeg()
    rc, out, _err = _ff_run_raw([exe, "-hide_banner", "-encoders"], timeout=30.0)
    available = out if rc == 0 else ""
    for codec in ("libx264", "libopenh264", "mpeg4"):
        if codec in available:
            _VCODEC = codec
            return codec
    _VCODEC = "mpeg4"  # ffmpeg 原生编码器, 兜底始终可用
    return _VCODEC


def _video_path_from(value: Any, workspace: str) -> str:
    """从上游输出/参数解析视频路径 (支持 dict.out_path/video/path 或裸字符串)。"""
    if isinstance(value, dict):
        value = (value.get("out_path") or value.get("video") or value.get("path"))
    if not isinstance(value, str) or not value.strip():
        return ""
    p = Path(value)
    if not p.is_absolute():
        p = Path(workspace) / value
    return str(p)


def _video_input(node: FlowNode, inputs: Dict[str, Any], workspace: str) -> str:
    """取视频输入路径 (上游 video 端口优先, 否则节点参数 video_path)。fail-closed。"""
    src = None
    for key in ("video", "clip", "media"):
        if key in inputs:
            src = inputs[key]
            break
    path = _video_path_from(src if src is not None else node.params.get("video_path"),
                            workspace)
    if not path or not Path(path).exists():
        raise ValueError("视频节点缺有效输入视频 (接上游 video 或给 video_path) (fail-closed)")
    return path


def _ff_run_raw(cmd: List[str], timeout: float = 60.0) -> "tuple[int, str, str]":
    """执行外部命令 (返回 stdout+stderr), 供 ffprobe 等需要读 stdout 的场景。"""
    import subprocess
    import sys as _sys

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if _sys.platform == "win32" else 0
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=flags)
        return (proc.returncode,
                proc.stdout.decode(errors="replace"),
                proc.stderr.decode(errors="replace"))
    except subprocess.TimeoutExpired:
        return (-1, "", f"timeout after {timeout}s")
    except OSError as exc:
        return (-1, "", str(exc))


def _ffprobe_exe() -> str:
    """定位 ffprobe 可执行文件 (Windows 需带 .exe 扩展名)。

    优先级: ffmpeg 同目录的 ffprobe[.exe] → 系统 PATH。找不到抛错 (fail-closed)。
    注: 之前用 Path.with_name("ffprobe") 漏了 Windows 的 .exe 扩展名, 导致
    exists() 永远 False → 元数据解析全挂。这里显式处理扩展名。
    """
    exe = Path(_require_ffmpeg())
    suffix = ".exe" if sys.platform == "win32" else ""
    for name in (f"ffprobe{suffix}", "ffprobe"):
        cand = exe.with_name(name)
        if cand.exists():
            return str(cand)
    import shutil

    found = shutil.which("ffprobe")
    if found:
        return found
    raise ValueError(
        "ffprobe 未找到 (视频元数据解析需要它)。请确认 ffmpeg 安装完整 (含 ffprobe), "
        "或设 TUAN_FFMPEG 指向 ffmpeg 所在目录。")


def _ffprobe_meta(path: str) -> Dict[str, Any]:
    """ffprobe 取视频元数据 (时长/fps/宽高); 用 _ffprobe_exe 定位, 失败 fail-closed。"""
    import json

    ffprobe = _ffprobe_exe()
    rc, out, err = _ff_run_raw([ffprobe, "-v", "error", "-print_format", "json",
                                "-show_format", "-show_streams", path], timeout=30.0)
    meta: Optional[Dict[str, Any]] = None
    if rc == 0 and out.strip():
        try:
            data = json.loads(out)
            meta = data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            meta = None
    if not meta:
        raise ValueError(f"ffprobe 无法解析视频: {path}")
    vstream: Dict[str, Any] = next((s for s in meta.get("streams", [])
                    if s.get("codec_type") == "video"), {})
    duration = float(meta.get("format", {}).get("duration", 0) or 0)
    rate = vstream.get("r_frame_rate", "0/1")
    try:
        num, den = rate.split("/")
        fps = float(num) / float(den) if float(den) else 0.0
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    return {
        "duration": duration, "fps": round(fps, 3),
        "width": int(vstream.get("width", 0) or 0),
        "height": int(vstream.get("height", 0) or 0),
        "codec": vstream.get("codec_name", ""),
    }


def _emit_video(path: str, ctx: Dict[str, Any], **extra: Any) -> Dict[str, Any]:
    """视频节点标准输出形状 (与 diffusion_video 一致, 前端画布直接消费)。"""
    workspace = _workspace_of(ctx)
    out = {"out_path": path, "video": path, "media_rel": _media_rel(workspace, path)}
    out.update(extra)
    return out


def _exec_video_load(node: FlowNode, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_load (对齐 VHS LoadVideo): 探测视频元数据 (时长/fps/分辨率/编码)。"""
    _require_ffmpeg()
    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    meta = _ffprobe_meta(path)
    return {"out_path": path, "video": path, "media_rel": _media_rel(workspace, path),
            **meta, "loaded": True}


def _exec_video_frames(node: FlowNode, inputs: Dict[str, Any],
                       ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_frames: 抽帧 → 序列 PNG (供 diffusion/upscale 逐帧处理)。

    fps 参数控制抽帧密度 (默认 1 = 每秒一帧; 0 = 全部帧)。
    """
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    fps = float(node.params.get("fps") or 1.0)
    out_dir = Path(workspace) / "media" / f"frames_{int(time.time() * 1000)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(out_dir / "frame_%05d.png")
    vf = "fps=0" if fps <= 0 else f"fps={fps}"
    rc, err = _ff_run(["-i", path, "-vf", vf, "-start_number", "0", pattern],
                         timeout=180.0)
    if rc != 0:
        raise ValueError(f"video_frames 抽帧失败: {err[:200]}")
    frames = sorted(out_dir.glob("frame_*.png"))
    if not frames:
        raise ValueError("video_frames 未抽到任何帧 (fail-closed)")
    return {"out_dir": str(out_dir), "frames": [str(f) for f in frames],
            "count": len(frames), "fps": fps,
            "media_rel": _media_rel(workspace, str(frames[0]))}


def _exec_video_concat(node: FlowNode, inputs: Dict[str, Any],
                       ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_concat (对齐 VHS VideoCombine): 拼接多段视频为一个。

    inputs.clips 可为列表, 或多个 video1/video2 端口; 用 ffmpeg concat demuxer。
    """
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    clips: List[str] = []
    if isinstance(inputs.get("clips"), list):
        for c in inputs["clips"]:
            p = _video_path_from(c, workspace)
            if p and Path(p).exists():
                clips.append(p)
    for key in sorted(k for k in inputs if k.startswith("video")):
        p = _video_path_from(inputs[key], workspace)
        if p and Path(p).exists() and p not in clips:
            clips.append(p)
    if len(clips) < 2:
        raise ValueError("video_concat 需 ≥2 段输入视频 (接 clips 或 video1/video2) (fail-closed)")
    # concat demuxer 需要清单文件 (同编码 safest); re-encode 保证兼容
    listing = Path(workspace) / "media" / f"concat_{int(time.time() * 1000)}.txt"
    listing.parent.mkdir(parents=True, exist_ok=True)
    listing.write_text("\n".join(f"file '{c}'" for c in clips), encoding="utf-8")
    out = _media_out_path(workspace, ".mp4", "concat")
    rc, err = _ff_run(["-f", "concat", "-safe", "0", "-i", str(listing),
                          "-c", "copy", "-movflags", "+faststart", out], timeout=300.0)
    listing.unlink(missing_ok=True)
    if rc != 0:
        # copy 失败 (编码不一致) → 回退重编码
        listing.write_text("\n".join(f"file '{c}'" for c in clips), encoding="utf-8")
        rc, err = _ff_run(["-f", "concat", "-safe", "0", "-i", str(listing),
                              "-c:v", _vcodec(), "-c:a", "aac", out], timeout=600.0)
        listing.unlink(missing_ok=True)
        if rc != 0:
            raise ValueError(f"video_concat 拼接失败: {err[:200]}")
    return _emit_video(out, ctx, clips=len(clips))


def _exec_video_trim(node: FlowNode, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_trim: 裁剪 [start, end] 秒区间 (stream copy, 快)。"""
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    start = float(node.params.get("start") or 0.0)
    end = node.params.get("end")
    if start < 0:
        start = 0.0
    args = ["-ss", f"{start:.3f}", "-i", path]
    if end is not None and float(end) > start:
        args += ["-t", f"{float(end) - start:.3f}"]
    out = _media_out_path(workspace, ".mp4", "trim")
    args += ["-c", "copy", "-movflags", "+faststart", out]
    rc, err = _ff_run(args, timeout=300.0)
    if rc != 0:
        raise ValueError(f"video_trim 裁剪失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, start=start, **meta)


def _exec_video_speed(node: FlowNode, inputs: Dict[str, Any],
                      ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_speed: 变速播放 (setpts=PTS/factor; factor>1 加速, <1 减速)。"""
    # 参数校验前置 (fail-fast)。注意: 不能用 `x or 1.0` —— factor=0 会被 `or`
    # 当作 falsy 吞成 1.0, 导致校验永不触发 (真实 bug)。显式取"未提供才默认"。
    raw = node.params.get("factor", node.params.get("speed"))
    factor = float(raw) if raw is not None else 1.0
    if factor <= 0:
        raise ValueError("video_speed factor 必须 > 0 (fail-closed)")
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    out = _media_out_path(workspace, ".mp4", "speed")
    rc, err = _ff_run(["-i", path, "-vf", f"setpts=PTS/{factor}",
                          "-an", "-c:v", _vcodec(), "-movflags", "+faststart", out],
                         timeout=300.0)
    if rc != 0:
        raise ValueError(f"video_speed 变速失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, speed_factor=factor, **meta)


def _exec_video_reverse(node: FlowNode, inputs: Dict[str, Any],
                        ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_reverse: 倒放 (ffmpeg reverse 滤镜)。"""
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    out = _media_out_path(workspace, ".mp4", "reverse")
    rc, err = _ff_run(["-i", path, "-vf", "reverse", "-an",
                          "-c:v", _vcodec(), "-movflags", "+faststart", out],
                         timeout=600.0)
    if rc != 0:
        raise ValueError(f"video_reverse 倒放失败: {err[:200]}")
    return _emit_video(out, ctx, reversed=True)


def _exec_video_pingpong(node: FlowNode, inputs: Dict[str, Any],
                         ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_pingpong: 正放+倒放首尾相接 (boomerang 循环)。"""
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    # 先做倒放片段, 再 concat 正放+倒放
    rev = Path(_media_out_path(workspace, ".mp4", "pp_rev"))
    rc, err = _ff_run(["-i", path, "-vf", "reverse", "-an",
                          "-c:v", _vcodec(), "-movflags", "+faststart", str(rev)],
                         timeout=600.0)
    if rc != 0:
        raise ValueError(f"video_pingpong 倒放段失败: {err[:200]}")
    listing = Path(workspace) / "media" / f"pp_{int(time.time() * 1000)}.txt"
    listing.write_text(f"file '{path}'\nfile '{rev}'\n", encoding="utf-8")
    out = _media_out_path(workspace, ".mp4", "pingpong")
    rc, err = _ff_run(["-f", "concat", "-safe", "0", "-i", str(listing),
                          "-c:v", _vcodec(), "-movflags", "+faststart", out],
                         timeout=600.0)
    listing.unlink(missing_ok=True)
    rev.unlink(missing_ok=True)
    if rc != 0:
        raise ValueError(f"video_pingpong 拼接失败: {err[:200]}")
    return _emit_video(out, ctx, pingpong=True)


def _exec_video_fps(node: FlowNode, inputs: Dict[str, Any],
                    ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_fps: 改帧率 (重定时, r=目标fps)。"""
    # 参数校验前置 (fail-fast): 先校验 fps, 再碰文件/ffmpeg。
    fps = float(node.params.get("fps") or 0)
    if fps <= 0:
        raise ValueError("video_fps 需正的 fps 参数 (fail-closed)")
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    out = _media_out_path(workspace, ".mp4", "fps")
    rc, err = _ff_run(["-i", path, "-r", f"{fps}", "-c:v", _vcodec(),
                          "-movflags", "+faststart", out], timeout=300.0)
    if rc != 0:
        raise ValueError(f"video_fps 改帧率失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, target_fps=fps, **meta)


def _exec_video_gif(node: FlowNode, inputs: Dict[str, Any],
                    ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_gif: 导出 GIF (调色板优化, fps/width 可配)。"""
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    fps = int(node.params.get("fps") or 12)
    width = int(node.params.get("width") or 480)
    out = _media_out_path(workspace, ".gif", "gif")
    # 调色板两段式 (palettegen/paletteuse) 画质更好
    palette = Path(_media_out_path(workspace, ".png", "palette"))
    rc, err = _ff_run(["-i", path, "-vf", f"fps={fps},scale={width}:-1:flags=lanczos,"
                          "palettegen", "-y", str(palette)], timeout=300.0)
    if rc != 0:
        palette.unlink(missing_ok=True)
        raise ValueError(f"video_gif 调色板生成失败: {err[:200]}")
    rc, err = _ff_run(["-i", path, "-i", str(palette), "-lavfi",
                          f"fps={fps},scale={width}:-1:flags=lanczos [x];[x][1:v]paletteuse",
                          "-y", out], timeout=300.0)
    palette.unlink(missing_ok=True)
    if rc != 0:
        raise ValueError(f"video_gif 导出失败: {err[:200]}")
    return {"out_path": out, "gif": out, "video": out,
            "media_rel": _media_rel(workspace, out), "fps": fps, "width": width}


# ===========================================================================
# AI 视频生成 (远端扩散: Wan2.2 / Sora) + AI 视频后处理 (ffmpeg)
# ---------------------------------------------------------------------------
# 对齐 ComfyUI 生态里最主流的两类 AI 视频工作流:
#   1) 生成: 文生视频 (Wan2.2-T2V / Sora) 与图生视频 (Wan2.2-I2V / Sora)。
#      经 DiffusionClient 真实调用远端扩散 API 出片 (与 ksampler 同一后端语义)。
#   2) 后处理: 帧插值 (RIFE/FILM 风格)、超分、加噪、淡入淡出、光流合成、双轨混合。
#      全部经 ffmpeg 滤镜真实执行 (非假成功); ffmpeg 缺失时 fail-closed。
# ===========================================================================

#: minterpolate 支持的帧插值模式 (ffmpeg 滤镜 mi_mode 取值域)。
_MINTERP_MODES: tuple[str, ...] = ("dup", "blend", "mci", "mcdi")

#: noise 滤镜 allf 标志位 (type 参数 → 颗粒特征映射)。
_NOISE_FLAGS: Dict[str, str] = {
    "grain": "t+u",      # 时域+均匀 (默认胶片颗粒感)
    "uniform": "u",      # 纯均匀噪声
    "temporal": "t",     # 纯时域噪声 (闪烁)
    "avg": "a",          # 平均时域 (去噪方向)
    "pattern": "p",      # 模式噪声
}


def _resolve_video_model(p: Dict[str, Any], prov: str, mode: str) -> str:
    """取 AI 视频模型名: 显式参数优先, 否则按 provider+模式给默认。

    mode: "t2v" 或 "i2v"。返回裸模型名 (去逗号多模型串)。
    """
    model = str(p.get("model") or "")
    if not model:
        defaults = {
            ("together", "t2v"): "Wan-AI/Wan2.2-T2V-A14B",
            ("together", "i2v"): "Wan-AI/Wan2.2-I2V-A14B",
            ("openai", "t2v"): "sora-2",
            ("openai", "i2v"): "sora-2",
        }
        model = defaults.get((prov, mode), "")
    return model.split(",")[0].strip()


def _video_gen_common(node: FlowNode, inputs: Dict[str, Any], mode: str):
    """video_t2v / video_i2v 共用前置: 解析 provider/模型/提示词/时长/宽高比。

    返回 (prov, model, api_key, prompt, duration, aspect_ratio)。
    缺任何必填项即 fail-closed, 绝不发起请求。图片路径由调用方 (i2v) 自行按
    ctx 工作区解析, 此处不触碰 (避免假工作区)。
    """
    from ..media.diffusion_client import detect_provider

    p = node.params
    provider = str(p.get("provider") or "auto")
    prov = detect_provider(provider)
    if not prov:
        raise ValueError("未检测到扩散 provider (设置 TOGETHER_API_KEY / OPENAI_API_KEY)")
    model = _resolve_video_model(p, prov, mode)
    if not model:
        raise ValueError(f"{mode}: provider {prov} 无可用视频模型 (fail-closed)")
    api_key_env = {"together": "TOGETHER_API_KEY",
                   "openai": "OPENAI_API_KEY"}.get(prov, "")
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        raise ValueError(f"{mode}: 缺少 {api_key_env}")

    prompt = str(p.get("prompt") or inputs.get("prompt") or "")
    duration = float(p.get("duration") or 5.0)
    aspect_ratio = str(p.get("aspect_ratio") or "16:9")
    return prov, model, api_key, prompt, duration, aspect_ratio


def _exec_video_t2v(node: FlowNode, inputs: Dict[str, Any],
                    ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_t2v: 文生视频 (对齐 ComfyUI Wan2.2-T2V / Sora text-to-video)。

    远端扩散 API 真实出片; duration/aspect_ratio 透传给 provider。
    """
    from ..media.diffusion_client import DiffusionClient

    prov, model, api_key, prompt, duration, aspect_ratio = \
        _video_gen_common(node, inputs, "t2v")
    if not prompt:
        raise ValueError("video_t2v 缺 prompt (文生视频必须有提示词) (fail-closed)")

    client = DiffusionClient()
    result = client.text_to_video(prov, model, prompt, duration=duration,
                                  aspect_ratio=aspect_ratio, api_key=api_key)
    if "error" in result:
        raise ValueError(f"video_t2v 失败: {result['error']}")

    workspace = _workspace_of(ctx)
    out = _media_out_path(workspace, ".mp4", "t2v")
    _save_bytes(result["data"], out)
    return _emit_video(out, ctx, provider=prov, model=model, mode="t2v",
                       prompt=prompt, duration=duration, aspect_ratio=aspect_ratio)


def _exec_video_i2v(node: FlowNode, inputs: Dict[str, Any],
                    ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_i2v: 图生视频 (对齐 ComfyUI Wan2.2-I2V / Sora image-to-video)。

    接上游 ``image`` 端口 (diffusion_image / ksampler / vae_decode 产出),
    以该图为首帧驱动生成; 缺有效图片 fail-closed。
    """
    from ..media.diffusion_client import DiffusionClient

    workspace = _workspace_of(ctx)
    image_path = _image_path_from(inputs.get("image") or node.params.get("image_path"),
                                  workspace)
    if not image_path or not Path(image_path).exists():
        raise ValueError("video_i2v 缺有效输入图片 (接上游 image 或给 image_path) (fail-closed)")

    prov, model, api_key, _prompt, duration, aspect_ratio = \
        _video_gen_common(node, inputs, "i2v")
    prompt = str(node.params.get("prompt") or inputs.get("prompt") or "")

    client = DiffusionClient()
    result = client.image_to_video(prov, model, image_path, prompt,
                                   duration=duration, aspect_ratio=aspect_ratio,
                                   api_key=api_key)
    if "error" in result:
        raise ValueError(f"video_i2v 失败: {result['error']}")

    out = _media_out_path(workspace, ".mp4", "i2v")
    _save_bytes(result["data"], out)
    return _emit_video(out, ctx, provider=prov, model=model, mode="i2v",
                       prompt=prompt, duration=duration, aspect_ratio=aspect_ratio,
                       image=image_path)


# --- AI 视频后处理 (ffmpeg 真实像素处理) ------------------------------------

def _exec_video_interpolate(node: FlowNode, inputs: Dict[str, Any],
                             ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_interpolate: 帧插值 (对齐 RIFE / FILM 式 Frame Interpolation)。

    用 ffmpeg minterpolate 做运动补偿, 在真实帧间合成中间帧 —— AI 视频工作流里
    常用来把 24/25fps 生成片平滑到 50/60fps。mi_mode 默认 mci (运动补偿插值)。
    """
    fps = float(node.params.get("fps") or 0)
    if fps <= 0:
        raise ValueError("video_interpolate 需正的 fps (目标帧率) (fail-closed)")
    mi_mode = str(node.params.get("mi_mode") or "mci")
    if mi_mode not in _MINTERP_MODES:
        raise ValueError(
            f"video_interpolate mi_mode 需为 {_MINTERP_MODES} (fail-closed)")
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    out = _media_out_path(workspace, ".mp4", "interp")
    rc, err = _ff_run(["-i", path, "-vf", f"minterpolate=fps={fps}:mi_mode={mi_mode}",
                       "-c:v", _vcodec(), "-movflags", "+faststart", out], timeout=600.0)
    if rc != 0:
        raise ValueError(f"video_interpolate 帧插值失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, target_fps=fps, mi_mode=mi_mode, **meta)


def _exec_video_upscale(node: FlowNode, inputs: Dict[str, Any],
                        ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_upscale: 视频超分 (对齐 ComfyUI Video Upscale / ESRGAN 的像素版)。

    ffmpeg scale (LANCZOS) 放大 + 可选 unsharp 锐化, 还原超分工作流的收尾画质。
    """
    p = node.params
    width = int(p.get("width") or 0)
    height = int(p.get("height") or 0)
    factor = float(p.get("factor") or 0)
    if width and height:
        scale = f"{width}:{height}:flags=lanczos"
    elif factor > 0:
        scale = f"iw*{factor}:ih*{factor}:flags=lanczos"
    else:
        raise ValueError("video_upscale 需 width/height 或 factor (fail-closed)")
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    vf = f"scale={scale}"
    sharpen = float(p.get("unsharp") or 0)
    if sharpen > 0:
        vf += f",unsharp=5:5:{sharpen}:5:5:0.0"
    out = _media_out_path(workspace, ".mp4", "upscale")
    rc, err = _ff_run(["-i", path, "-vf", vf, "-c:v", _vcodec(),
                       "-movflags", "+faststart", out], timeout=600.0)
    if rc != 0:
        raise ValueError(f"video_upscale 超分失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, mode="upscale", factor=factor or None, **meta)


def _exec_video_noise(node: FlowNode, inputs: Dict[str, Any],
                       ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_noise: 加颗粒噪点 (对齐 ComfyUI AddNoise / 胶片颗粒)。

    type 映射到 ffmpeg noise 滤镜标志: grain (默认) / uniform / temporal / avg /
    pattern; amount 为强度 (0-100)。
    """
    amount = float(node.params.get("amount") or node.params.get("strength") or 8)
    if amount < 0:
        raise ValueError("video_noise amount 需 ≥0 (fail-closed)")
    ntype = str(node.params.get("type") or "grain")
    flags = _NOISE_FLAGS.get(ntype, _NOISE_FLAGS["grain"])
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    out = _media_out_path(workspace, ".mp4", "noise")
    rc, err = _ff_run(["-i", path, "-vf", f"noise=alls={amount}:allf={flags}",
                       "-c:v", _vcodec(), "-movflags", "+faststart", out], timeout=600.0)
    if rc != 0:
        raise ValueError(f"video_noise 加噪失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, mode="noise", amount=amount, type=ntype, **meta)


def _exec_video_fade(node: FlowNode, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_fade: 淡入/淡出 (对齐 VHS 转场 + Fade)。

    fade_in/fade_out 为秒; fade_out 自动从视频总长倒推起始点。
    """
    fade_in = float(node.params.get("fade_in") or 0)
    fade_out = float(node.params.get("fade_out") or 0)
    if fade_in < 0 or fade_out < 0:
        raise ValueError("video_fade 时长需 ≥0 (fail-closed)")
    if fade_in <= 0 and fade_out <= 0:
        raise ValueError("video_fade 需 fade_in 或 fade_out > 0 (fail-closed)")
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    color = str(node.params.get("color") or "black")
    vf_parts: List[str] = []
    if fade_in > 0:
        vf_parts.append(f"fade=t=in:st=0:d={fade_in:.3f}:color={color}")
    if fade_out > 0:
        meta = _ffprobe_meta(path)
        st = max(0.0, float(meta["duration"]) - fade_out)
        vf_parts.append(f"fade=t=out:st={st:.3f}:d={fade_out:.3f}:color={color}")
    out = _media_out_path(workspace, ".mp4", "fade")
    rc, err = _ff_run(["-i", path, "-vf", ",".join(vf_parts), "-c:v", _vcodec(),
                       "-movflags", "+faststart", out], timeout=300.0)
    if rc != 0:
        raise ValueError(f"video_fade 转场失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, fade_in=fade_in, fade_out=fade_out, color=color, **meta)


def _exec_video_flow(node: FlowNode, inputs: Dict[str, Any],
                     ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_flow: 光流合成 (对齐 ComfyUI Optical Flow / flow-based compositing)。

    用运动补偿插值沿光流场合成新帧:
      mode=mci (默认) 运动补偿插值; blend 沿流加权混合; dup 帧复制。
    """
    mode = str(node.params.get("mode") or "mci")
    if mode not in _MINTERP_MODES:
        raise ValueError(f"video_flow mode 需为 {_MINTERP_MODES} (fail-closed)")
    fps = float(node.params.get("fps") or 0)
    if fps <= 0:
        raise ValueError("video_flow 需正的 fps (fail-closed)")
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    out = _media_out_path(workspace, ".mp4", "flow")
    rc, err = _ff_run(["-i", path, "-vf", f"minterpolate=fps={fps}:mi_mode={mode}",
                       "-c:v", _vcodec(), "-movflags", "+faststart", out], timeout=600.0)
    if rc != 0:
        raise ValueError(f"video_flow 光流合成失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, mode=mode, target_fps=fps, **meta)


def _exec_video_blend(node: FlowNode, inputs: Dict[str, Any],
                       ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_blend: 双轨视频混合合成 (对齐 ComfyUI video blend / compositing)。

    ``video`` 为背景轨, ``overlay`` (或 overlay_path) 为前景轨; 用 scale2ref 对齐
    分辨率后按 mode (overlay/screen/multiply/lighten/darken/softlight…) 混合。
    opacity 控制前景不透明度 (0-1)。
    """
    mode = str(node.params.get("mode") or "overlay")
    opacity = float(node.params.get("opacity") or node.params.get("alpha") or 1.0)
    opacity = min(1.0, max(0.0, opacity))
    _require_ffmpeg()

    workspace = _workspace_of(ctx)
    bg = _video_input(node, inputs, workspace)
    fg_path = _video_path_from(
        inputs.get("overlay") or inputs.get("blend") or node.params.get("overlay_path"),
        workspace)
    if not fg_path or not Path(fg_path).exists():
        raise ValueError("video_blend 缺前景视频 (接 overlay 或给 overlay_path) (fail-closed)")
    out = _media_out_path(workspace, ".mp4", "blend")
    fc = (f"[0:v][1:v]scale2ref[bg][fg];"
          f"[bg][fg]blend=all_mode={mode}:all_opacity={opacity}[v]")
    rc, err = _ff_run(["-i", bg, "-i", fg_path, "-filter_complex", fc, "-map", "[v]",
                       "-c:v", _vcodec(), "-movflags", "+faststart", out], timeout=600.0)
    if rc != 0:
        raise ValueError(f"video_blend 混合失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, mode=mode, opacity=opacity, clips=2, **meta)


# ===========================================================================
# img2img (图生图) —— ComfyUI 最主流的 AI 工作流之一
# ---------------------------------------------------------------------------
# 诚实边界 (与 vae_encode / controlnet 同一约定): 远端 DiffusionClient 当前只提供
# text_to_image / image_to_video / text_to_video, **没有 image-to-image 端点**。
# 因此本节点注册存在、拓扑可连 (上游接 image 端口), 但执行时先做真实校验,
# 再按后端**实际能力**探测: 若 client 具备 ``image_to_image`` 则真调用, 否则
# 明确抛"需远端 image-to-image 端点", 绝不把上游原图改名后冒充 AI 生图。
# ===========================================================================

def _exec_img2img(node: FlowNode, inputs: Dict[str, Any],
                  ctx: Dict[str, Any]) -> Dict[str, Any]:
    """img2img: 图生图 (对齐 ComfyUI ImageToImage / 重绘工作流)。

    参数: ``prompt`` (重绘提示词), ``image``/``image_path`` (源图), ``provider``/
    ``model``, ``denoise`` (重绘强度 0-1, 透传给后端)。
    fail-closed: 缺源图/缺提示词/缺 provider 或远端无 i2i 端点均抛错。
    """
    from ..media.diffusion_client import DiffusionClient, detect_provider

    workspace = _workspace_of(ctx)
    src_path = _image_path_from(inputs.get("image") or node.params.get("image_path"),
                               workspace)
    if not src_path or not Path(src_path).exists():
        raise ValueError("img2img 缺源图 (接上游 image 端口或给 image_path) (fail-closed)")

    prompt = str(node.params.get("prompt") or inputs.get("prompt") or "")
    if not prompt:
        raise ValueError("img2img 缺 prompt (重绘必须有提示词) (fail-closed)")

    prov = detect_provider(str(node.params.get("provider") or "auto"))
    if not prov:
        raise ValueError("img2img: 未检测到扩散 provider "
                          "(设置 TOGETHER_API_KEY / STABILITY_API_KEY / OPENAI_API_KEY)")
    api_key_env = {"together": "TOGETHER_API_KEY",
                   "stability": "STABILITY_API_KEY",
                   "openai": "OPENAI_API_KEY"}.get(prov, "")
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        raise ValueError(f"img2img: 缺少 {api_key_env}")

    client = DiffusionClient()
    call = getattr(client, "image_to_image", None)
    if call is None:
        raise ValueError(
            "img2img 需远端 image-to-image 端点; 当前 DiffusionClient 仅提供 "
            "text_to_image / image_to_video / text_to_video (fail-closed, 不返回假结果)")
    try:
        result = call(prov, str(node.params.get("model") or ""), src_path, prompt,
                      denoise=float(node.params.get("denoise") or 0.75),
                      api_key=api_key)
    except TypeError as exc:  # 后端签名不一致: 明确报错而非静默降级
        raise ValueError(f"img2img 后端端点签名不兼容: {exc}") from exc
    if "error" in result:
        raise ValueError(f"img2img 失败: {result['error']}")

    out = _media_out_path(workspace, ".png", "img2img")
    _save_bytes(result["data"], out)
    return {"out_path": out, "image": out, "media_rel": _media_rel(workspace, out),
            "provider": prov, "prompt": prompt,
            "denoise": float(node.params.get("denoise") or 0.75),
            "src": src_path}


# ===========================================================================
# video_to_video (视频到视频) —— ComfyUI VideoToVideo / VHS 链的收尾环节
# ---------------------------------------------------------------------------
# 与 video_upscale / video_noise / video_fps / video_speed 单个节点互补: 本节点把
# 一条 V2V 链 (超分 → 锐化 → 加噪 → 重定时 → 变速) 收敛为**单遍 ffmpeg** 编码,
# 避免多次重编码的画质损失。全为真实像素操作, 无假成功。
# ===========================================================================

def _exec_video_to_video(node: FlowNode, inputs: Dict[str, Any],
                         ctx: Dict[str, Any]) -> Dict[str, Any]:
    """video_to_video: 视频到视频像素管线 (单遍 ffmpeg, 可选参数可组合)。

    参数: ``factor`` (等比超分倍数), ``target_width``/``target_height`` (目标分辨率,
    优先于 factor), ``unsharp`` (锐化 0-10), ``noise`` (颗粒 alls, >0), ``fps``
    (重定时, >0), ``speed`` (变速 setpts, 显式取"未提供才默认")。
    fail-closed: 未指定任何处理或 speed<=0 均抛错。
    """
    _require_ffmpeg()
    p = node.params

    tw = int(p.get("target_width") or 0)
    th = int(p.get("target_height") or 0)
    factor = float(p.get("factor") or 0)
    chain: List[str] = []
    if tw and th:
        chain.append(f"scale={tw}:{th}:flags=lanczos")
    elif factor > 0 and abs(factor - 1.0) > 1e-6:
        chain.append(f"scale=iw*{factor}:ih*{factor}:flags=lanczos")
    sharpen = float(p.get("unsharp") or 0)
    if sharpen > 0:
        chain.append(f"unsharp=5:5:{sharpen}:5:5:0.0")
    noise = float(p.get("noise") or 0)
    if noise > 0:
        chain.append(f"noise=alls={noise}:allf=t")
    fps = float(p.get("fps") or 0)
    if fps > 0:
        chain.append(f"fps={fps}")
    raw_speed = p.get("speed")
    if raw_speed is not None:  # 显式取"未提供才默认", 不能用 `or` 吞掉 0
        speed = float(raw_speed)
        if speed <= 0:
            raise ValueError("video_to_video speed 必须 > 0 (fail-closed)")
        if abs(speed - 1.0) > 1e-6:
            chain.append(f"setpts=PTS/{speed}")

    if not chain:
        raise ValueError(
            "video_to_video 未指定任何处理 (factor/target_width+target_height/"
            "unsharp/noise/fps/speed) (fail-closed)")

    workspace = _workspace_of(ctx)
    path = _video_input(node, inputs, workspace)
    out = _media_out_path(workspace, ".mp4", "v2v")
    rc, err = _ff_run(["-i", path, "-vf", ",".join(chain), "-c:v", _vcodec(),
                       "-movflags", "+faststart", out], timeout=600.0)
    if rc != 0:
        raise ValueError(f"video_to_video 管线失败: {err[:200]}")
    meta = _ffprobe_meta(out)
    return _emit_video(out, ctx, mode="v2v", chain=chain, **meta)


# ===========================================================================
# 团队协作 (共享任务板: <workspace>/.tuan/task_board.json, 真实落盘)
# ---------------------------------------------------------------------------
# 让「团队协作」主推模块进入节点图: 建任务 / 改派 可作为图里的可连线节点,
# 与媒体/视频链路组合 (例: 出片成功后自动建一条验收任务)。
# fail-closed: 缺 workspace/标题/task_id/被指派者时抛 ValueError, 不静默成功;
# 权限由 TaskBoard 自身角色化校验 (standalone 下 role_of 默认 owner)。
# ===========================================================================

def _task_board_of(workspace: str) -> Any:
    """加载工作区共享任务板 (standalone: 所有身份视为 owner)。"""
    from ..core.task_board import load_task_board

    return load_task_board(workspace)


def _upstream_task_id(inputs: Dict[str, Any]) -> str:
    """从上游 task 结果里取 task_id (兼容 {task_id}/{task:{task_id}}/{id})。"""
    for key in ("task", "out", "task_id", "task_out"):
        v = inputs.get(key)
        if isinstance(v, dict):
            for k in ("task_id", "id"):
                if v.get(k):
                    return str(v[k])
            nested = v.get("task")
            if isinstance(nested, dict) and nested.get("task_id"):
                return str(nested["task_id"])
        elif isinstance(v, str) and v and key == "task_id":
            return v
    return ""


def _exec_team_task_create(node: FlowNode, inputs: Dict[str, Any],
                           ctx: Dict[str, Any]) -> Dict[str, Any]:
    """team_task_create: 在共享任务板建任务 (需 title; 指派者须为有效成员)。"""
    workspace = _workspace_of(ctx)
    title = str(node.params.get("title") or "").strip()
    if not title:
        raise ValueError("team_task_create 需要 title (fail-closed)")
    assignee = str(node.params.get("assignee") or "").strip()
    actor = str(node.params.get("actor") or "graph").strip() or "graph"
    desc = str(node.params.get("desc") or node.params.get("description") or "")
    priority = str(node.params.get("priority") or "normal")
    board = _task_board_of(workspace)
    try:
        task = board.create_task(title, assignee, actor,
                                 description=desc, priority=priority)
    except Exception as exc:  # noqa: BLE001 — TaskBoardError 及落盘异常统一 fail-closed
        raise ValueError(f"team_task_create 失败: {exc} (fail-closed)") from exc
    tid = str(task.get("task_id") or "")
    return {"task": task, "task_id": tid, "out": task}


def _exec_team_task_assign(node: FlowNode, inputs: Dict[str, Any],
                           ctx: Dict[str, Any]) -> Dict[str, Any]:
    """team_task_assign: 改派任务 (接上游 task 或显式 task_id; 需管理层角色)。"""
    workspace = _workspace_of(ctx)
    task_id = str(node.params.get("task_id") or "").strip() or _upstream_task_id(inputs)
    if not task_id:
        raise ValueError(
            "team_task_assign 需要 task_id 或接上游 task 输出 (fail-closed)")
    assignee = str(node.params.get("assignee") or "").strip()
    if not assignee:
        raise ValueError("team_task_assign 需要 assignee (fail-closed)")
    actor = str(node.params.get("actor") or "graph").strip() or "graph"
    board = _task_board_of(workspace)
    try:
        task = board.assign(task_id, assignee, actor)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"team_task_assign 失败: {exc} (fail-closed)") from exc
    return {"task": task, "task_id": task_id, "out": task}
