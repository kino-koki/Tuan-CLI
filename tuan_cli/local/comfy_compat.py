# -*- coding: utf-8 -*-
"""ComfyUI API workflow → Tuan 本地节点图 转换器。

目标: 让用户把 ComfyUI 的 **API 格式** workflow (节点 id → ``{class_type,
inputs}``) 直接导入 Tuan 工作台, 自动映射到自研本地节点:

  * ``CheckpointLoaderSimple`` → ``local_checkpoint_loader``
  * ``CLIPTextEncode``        → ``local_clip_encode``
  * ``EmptyLatentImage``      → ``local_empty_latent``
  * ``KSampler``              → ``local_ksampler``
  * ``VAEDecode`` / ``VAEEncode`` → ``local_vae_decode`` / ``local_vae_encode``
  * ``LoadImage``             → ``local_image_load``
  * ``ImageScale`` / ``ImageBlend`` → ``local_image_scale`` / ``local_image_blend``
  * ``SaveImage`` / ``PreviewImage`` → ``image_save`` / ``preview_image``

**诚实边界**: ComfyUI 的 ``ckpt_name`` 是 ComfyUI 模型目录里的文件名, 不是 Tuan
的 ONNX/TorchScript 清单路径; 转换后会把 ``ckpt_name`` 原样放进 ``model_path``
并给出 warning, 由用户改为本地模型清单。未支持的节点 (LoRA/ControlNet/自定义
节点等) 默认 fail-closed; ``strict=False`` 时跳过并记录 warning。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .model_management import LocalBackendError

__all__ = ["convert_api_workflow", "SUPPORTED_CLASS_TYPES"]

#: 已支持的 ComfyUI class_type。
SUPPORTED_CLASS_TYPES: tuple[str, ...] = (
    "CheckpointLoaderSimple",
    "CLIPTextEncode",
    "EmptyLatentImage",
    "KSampler",
    "VAEDecode",
    "VAEEncode",
    "LoadImage",
    "ImageScale",
    "ImageBlend",
    "SaveImage",
    "PreviewImage",
)

#: Tuan 节点端口 (输入名, 输出名)。
_PORTS: Dict[str, Tuple[List[str], List[str]]] = {
    "local_checkpoint_loader": ([], ["model"]),
    "local_clip_encode": (["model"], ["conditioning"]),
    "local_empty_latent": (["model"], ["latent"]),
    "local_ksampler": (["model", "positive", "negative_cond", "latent"], ["latent"]),
    "local_vae_decode": (["model", "latent"], ["image"]),
    "local_vae_encode": (["model", "image"], ["latent"]),
    "local_image_load": ([], ["image"]),
    "local_image_scale": (["image"], ["image"]),
    "local_image_blend": (["image1", "image2"], ["image"]),
    "image_save": (["image"], ["out"]),
    "preview_image": (["image"], ["image"]),
}

#: 上游节点的输出端口名。
_SOURCE_PORT = {
    "local_checkpoint_loader": "model",
    "local_clip_encode": "conditioning",
    "local_empty_latent": "latent",
    "local_ksampler": "latent",
    "local_vae_decode": "image",
    "local_vae_encode": "latent",
    "local_image_load": "image",
    "local_image_scale": "image",
    "local_image_blend": "image",
    "image_save": "out",
    "preview_image": "image",
}

#: API 输入键 → Tuan 输入端口名。
_TARGET_PORT = {
    "local_clip_encode": {"clip": "model"},
    "local_ksampler": {"model": "model", "positive": "positive",
                       "negative": "negative_cond", "latent_image": "latent"},
    "local_vae_decode": {"samples": "latent", "vae": "model"},
    "local_vae_encode": {"pixels": "image", "vae": "model"},
    "image_save": {"images": "image"},
    "preview_image": {"images": "image"},
    "local_image_scale": {"image": "image"},
    "local_image_blend": {"image1": "image1", "image2": "image2"},
}

_SAMPLERS = {
    "euler": "euler", "euler_ancestral": "euler_ancestral", "euler_a": "euler_ancestral",
    "heun": "heun", "ddim": "ddim", "dpmpp_2m": "dpmpp_2m", "lms": "lms",
}

_SCHEDULERS = {
    "normal": "normal", "simple": "normal", "sgm_uniform": "normal",
    "karras": "karras", "exponential": "exponential", "beta": "beta",
    "ddim_uniform": "ddim_uniform",
}


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _num(inputs: Dict[str, Any], key: str, default: float) -> float:
    value = inputs.get(key)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _map_node(class_type: str, inputs: Dict[str, Any],
              warnings: List[str]) -> Optional[Tuple[str, Dict[str, Any]]]:
    """把单个 ComfyUI API 节点映射成 (Tuan ntype, params)。"""
    ct = class_type
    if ct == "CheckpointLoaderSimple":
        ckpt = str(inputs.get("ckpt_name") or "")
        warnings.append(
            f"CheckpointLoaderSimple.ckpt_name={ckpt!r} 不是 Tuan 模型路径; "
            f"请把 local_checkpoint_loader.model_path 改为本地 ONNX/TorchScript 清单")
        return "local_checkpoint_loader", {"model_path": ckpt}
    if ct == "CLIPTextEncode":
        text = inputs.get("text")
        if not isinstance(text, str):
            warnings.append("CLIPTextEncode.text 不是字符串 (动态提示词未支持), 置空")
            text = ""
        return "local_clip_encode", {"text": text, "negative": ""}
    if ct == "EmptyLatentImage":
        return "local_empty_latent", {
            "width": int(inputs.get("width") or 512),
            "height": int(inputs.get("height") or 512),
            "batch_size": int(inputs.get("batch_size") or 1),
            "latent_format": "",
        }
    if ct == "KSampler":
        sampler = str(inputs.get("sampler_name") or "euler")
        scheduler = str(inputs.get("scheduler") or "normal")
        if sampler not in _SAMPLERS:
            raise LocalBackendError(
                f"KSampler.sampler_name={sampler!r} 未支持 "
                f"(可用: {', '.join(sorted(_SAMPLERS))})")
        if scheduler not in _SCHEDULERS:
            raise LocalBackendError(
                f"KSampler.scheduler={scheduler!r} 未支持 "
                f"(可用: {', '.join(sorted(_SCHEDULERS))})")
        return "local_ksampler", {
            "prompt": "", "negative": "",
            "width": 0, "height": 0,
            "steps": int(inputs.get("steps") or 20),
            "cfg": _num(inputs, "cfg", 7.0),
            "seed": int(inputs.get("seed") or 0),
            "denoise": _num(inputs, "denoise", 1.0),
            "sampler": _SAMPLERS[sampler],
            "scheduler": _SCHEDULERS[scheduler],
            "batch_size": 1,
        }
    if ct == "VAEDecode":
        return "local_vae_decode", {}
    if ct == "VAEEncode":
        return "local_vae_encode", {}
    if ct == "LoadImage":
        name = str(inputs.get("image") or "")
        warnings.append(f"LoadImage.image={name!r} 需改为本地图片路径")
        return "local_image_load", {"image_path": name}
    if ct == "ImageScale":
        return "local_image_scale", {
            "width": int(inputs.get("width") or 512),
            "height": int(inputs.get("height") or 512),
            "factor": 0, "mode": "stretch", "bg": "black",
        }
    if ct == "ImageBlend":
        return "local_image_blend", {
            "factor": _num(inputs, "blend_factor", 0.5)}
    if ct == "SaveImage":
        return "image_save", {"filename_prefix": str(inputs.get("filename_prefix") or "comfy")}
    if ct == "PreviewImage":
        return "preview_image", {}
    return None


def convert_api_workflow(workflow: Any, *, strict: bool = True) -> Dict[str, Any]:
    """ComfyUI API workflow → Tuan 图数据 ``{nodes, edges, warnings}``。

    ``strict=True`` 时遇到未支持节点直接抛 :class:`LocalBackendError`;
    ``strict=False`` 时跳过未支持节点并记录 warning。
    """
    if not isinstance(workflow, dict) or not workflow:
        raise LocalBackendError("workflow 必须是非空 API 格式对象 (fail-closed)")
    if isinstance(workflow.get("nodes"), list):
        raise LocalBackendError(
            "这是 ComfyUI UI 格式 (含 nodes 数组), 请用开发模式 Save (API Format) 导出")
    warnings: List[str] = []
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, str]] = []
    mapped: Dict[str, str] = {}  # 原 node_id → Tuan ntype
    unsupported: List[str] = []

    # 第一遍: 节点映射
    for raw_id, raw_node in workflow.items():
        if not isinstance(raw_node, dict):
            continue
        class_type = str(raw_node.get("class_type") or "")
        inputs = _as_dict(raw_node.get("inputs"))
        mapped_node = _map_node(class_type, inputs, warnings)
        if mapped_node is None:
            unsupported.append(f"{raw_id}:{class_type or '?'}")
            continue
        ntype, params = mapped_node
        in_names, out_names = _PORTS[ntype]
        nodes.append({
            "node_id": str(raw_id),
            "ntype": ntype,
            "params": params,
            "inputs": [{"name": n, "ptype": "any"} for n in in_names],
            "outputs": [{"name": n, "ptype": "any"} for n in out_names],
        })
        mapped[str(raw_id)] = ntype

    if unsupported and strict:
        raise LocalBackendError(
            f"未支持的 ComfyUI 节点: {', '.join(unsupported)} "
            f"(strict=True; 可用 strict=False 跳过)")
    for item in unsupported:
        warnings.append(f"跳过未支持节点: {item}")

    # 第二遍: 连线
    for raw_id, raw_node in workflow.items():
        nid = str(raw_id)
        mapped_type = mapped.get(nid)
        if mapped_type is None or not isinstance(raw_node, dict):
            continue
        inputs = _as_dict(raw_node.get("inputs"))
        target_ports = _TARGET_PORT.get(mapped_type, {})
        for key, port in target_ports.items():
            link = inputs.get(key)
            if not isinstance(link, (list, tuple)) or len(link) < 2:
                continue
            src_id = str(link[0])
            src_type = mapped.get(src_id)
            if src_type is None:
                warnings.append(f"连线 {src_id}->{nid}.{key} 的上游未映射, 已跳过")
                continue
            src_port = _SOURCE_PORT.get(src_type)
            if not src_port:
                warnings.append(f"连线 {src_id}->{nid}.{key} 的上游输出未知, 已跳过")
                continue
            edge = {"src_node": src_id, "src_port": src_port,
                    "dst_node": nid, "dst_port": port}
            if edge not in edges:
                edges.append(edge)

    if not nodes:
        raise LocalBackendError("转换后没有任何节点 (fail-closed)")
    return {"nodes": nodes, "edges": edges, "warnings": warnings,
            "source_nodes": len(workflow), "mapped_nodes": len(nodes)}
