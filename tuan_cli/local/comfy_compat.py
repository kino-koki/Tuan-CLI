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

__all__ = ["convert_api_workflow", "export_api_workflow",
           "SUPPORTED_CLASS_TYPES"]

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
        try:
            mapped_node = _map_node(class_type, inputs, warnings)
        except LocalBackendError as exc:
            # _map_node 会因未支持 sampler/scheduler、非法输入抛错。
            # strict=False 的承诺是「跳过并记录」, 不能让这类节点把整个
            # 转换炸掉 —— 否则 strict=False 形同虚设 (只跳过返回 None 的)。
            if strict:
                raise
            unsupported.append(f"{raw_id}:{class_type or '?'} ({exc})")
            continue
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


# ---------------------------------------------------------------------------
# 反向: Tuan 图 → ComfyUI API workflow
# ---------------------------------------------------------------------------

#: Tuan ntype → ComfyUI class_type。
_EXPORT_TYPE = {
    "local_checkpoint_loader": "CheckpointLoaderSimple",
    "local_clip_encode": "CLIPTextEncode",
    "local_empty_latent": "EmptyLatentImage",
    "local_ksampler": "KSampler",
    "local_vae_decode": "VAEDecode",
    "local_vae_encode": "VAEEncode",
    "local_image_load": "LoadImage",
    "local_image_scale": "ImageScale",
    "local_image_blend": "ImageBlend",
    "image_save": "SaveImage",
    "preview_image": "PreviewImage",
}

#: Tuan 输入端口 → ComfyUI API 输入键。
_EXPORT_TARGET = {
    "local_clip_encode": {"model": "clip"},
    "local_ksampler": {"model": "model", "positive": "positive",
                       "negative_cond": "negative", "latent": "latent_image"},
    "local_vae_decode": {"latent": "samples", "model": "vae"},
    "local_vae_encode": {"image": "pixels", "model": "vae"},
    "image_save": {"image": "images"},
    "preview_image": {"image": "images"},
    "local_image_scale": {"image": "image"},
    "local_image_blend": {"image1": "image1", "image2": "image2"},
}

#: 目标节点 + 输入端口 → 更精确的 ComfyUI 输出 slot。
#: checkpoint 的 MODEL/CLIP/VAE 在 ComfyUI 里是 slot 0/1/2; Tuan 图只存
#: ``model`` 端口, 导出时要按**下游用途**还原 slot。
_EXPORT_TARGET_SLOT = {
    ("local_ksampler", "model"): 0,
    ("local_clip_encode", "model"): 1,
    ("local_vae_decode", "model"): 2,
    ("local_vae_encode", "model"): 2,
}

#: Tuan ntype 的输出端口 → ComfyUI 输出 slot。
_EXPORT_SLOT = {
    "local_checkpoint_loader": {"model": 0, "clip": 1, "vae": 2},
    "local_clip_encode": {"conditioning": 0},
    "local_empty_latent": {"latent": 0},
    "local_ksampler": {"latent": 0},
    "local_vae_decode": {"image": 0},
    "local_vae_encode": {"latent": 0},
    "local_image_load": {"image": 0},
    "local_image_scale": {"image": 0},
    "local_image_blend": {"image": 0},
    "image_save": {"out": 0},
    "preview_image": {"image": 0},
}


def _export_params(ntype: str, params: Dict[str, Any],
                   warnings: List[str]) -> Dict[str, Any]:
    p = params or {}
    if ntype == "local_checkpoint_loader":
        path = str(p.get("model_path") or "")
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        if path and name != path:
            warnings.append(
                f"model_path={path!r} 已导出为 ckpt_name={name!r} "
                f"(ComfyUI 需要模型文件名, 不是本地清单路径)")
        return {"ckpt_name": name}
    if ntype == "local_clip_encode":
        return {"text": str(p.get("text") or "")}
    if ntype == "local_empty_latent":
        return {"width": int(p.get("width") or 512),
                "height": int(p.get("height") or 512),
                "batch_size": int(p.get("batch_size") or 1)}
    if ntype == "local_ksampler":
        return {"seed": int(p.get("seed") or 0),
                "steps": int(p.get("steps") or 20),
                "cfg": float(p.get("cfg") or 7.0),
                "sampler_name": str(p.get("sampler") or p.get("sampler_name") or "euler"),
                "scheduler": str(p.get("scheduler") or "normal"),
                "denoise": float(p.get("denoise") or 1.0)}
    if ntype == "local_image_load":
        return {"image": str(p.get("image_path") or "")}
    if ntype == "local_image_scale":
        return {"width": int(p.get("width") or 512),
                "height": int(p.get("height") or 512),
                "upscale_method": "lanczos"}
    if ntype == "local_image_blend":
        return {"blend_factor": float(p.get("factor") or 0.5)}
    if ntype == "image_save":
        return {"filename_prefix": str(p.get("filename_prefix") or "tuan")}
    return {}


def export_api_workflow(graph: Any, *, strict: bool = True) -> Dict[str, Any]:
    """Tuan 图数据 → ComfyUI API workflow ``{workflow, warnings}``。

    只导出与 ComfyUI 核心节点等价的部分; 本地专有节点 (latent upsample /
    conditioning combine / 逐帧扩散等) 默认 fail-closed, ``strict=False`` 时跳过。
    """
    if not isinstance(graph, dict):
        raise LocalBackendError("graph 必须是对象 (fail-closed)")
    raw_nodes = graph.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise LocalBackendError("graph.nodes 必须是非空数组 (fail-closed)")
    raw_edges = graph.get("edges")
    edges: List[Any] = raw_edges if isinstance(raw_edges, list) else []
    warnings: List[str] = []
    by_id: Dict[str, Dict[str, Any]] = {}
    for node in raw_nodes:
        if isinstance(node, dict) and node.get("node_id"):
            by_id[str(node["node_id"])] = node

    workflow: Dict[str, Any] = {}
    exported: Dict[str, str] = {}
    unsupported: List[str] = []
    for nid, node in by_id.items():
        ntype = str(node.get("ntype") or node.get("type") or "")
        class_type = _EXPORT_TYPE.get(ntype)
        if class_type is None:
            unsupported.append(f"{nid}:{ntype}")
            continue
        inputs = _export_params(ntype, _as_dict(node.get("params")), warnings)
        workflow[nid] = {"class_type": class_type, "inputs": inputs}
        exported[nid] = ntype

    if unsupported and strict:
        raise LocalBackendError(
            f"这些 Tuan 节点没有 ComfyUI 等价节点: {', '.join(unsupported)} "
            f"(strict=True; 可用 strict=False 跳过)")
    for item in unsupported:
        warnings.append(f"跳过无法导出的节点: {item}")

    # 连线 → API inputs
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        src = str(edge.get("src_node") or edge.get("src") or "")
        dst = str(edge.get("dst_node") or edge.get("dst") or "")
        src_port = str(edge.get("src_port") or edge.get("srcPort") or "")
        dst_port = str(edge.get("dst_port") or edge.get("dstPort") or "")
        if src not in exported or dst not in exported:
            continue
        api_key = _EXPORT_TARGET.get(exported[dst], {}).get(dst_port)
        slot = _EXPORT_TARGET_SLOT.get((exported[dst], dst_port))
        if slot is None:
            slot = _EXPORT_SLOT.get(exported[src], {}).get(src_port)
        if api_key is None or slot is None:
            warnings.append(
                f"连线 {src}.{src_port}->{dst}.{dst_port} 无 ComfyUI 等价映射, 已跳过")
            continue
        workflow[dst]["inputs"][api_key] = [src, slot]

    if not workflow:
        raise LocalBackendError("没有可导出的节点 (fail-closed)")
    return {"workflow": workflow, "warnings": warnings,
            "source_nodes": len(raw_nodes), "exported_nodes": len(workflow)}
