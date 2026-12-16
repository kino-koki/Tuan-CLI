"""引擎的公共数据类型与异常层次。"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


class MediaEngineError(Exception):
    """引擎基础异常。"""


class WorkflowError(MediaEngineError):
    """工作流校验/结构错误 (提交阶段, 对齐 /prompt 的 node_errors)。"""


class BackendError(MediaEngineError):
    """推理后端能力缺失或执行失败 (fail-closed, 绝不静默降级)。"""


class Interrupted(MediaEngineError):
    """任务被显式中断 (对齐 execution_interrupted)。"""


class PortType:
    """端口类型字符串常量 (自研 schema, 便于 JSON 序列化)。"""
    MODEL = "MODEL"
    CLIP = "CLIP"
    VAE = "VAE"
    LATENT = "LATENT"
    VIDEO_LATENT = "VIDEO_LATENT"
    CONDITIONING = "CONDITIONING"
    IMAGE = "IMAGE"
    FRAMES = "FRAMES"
    VIDEO = "VIDEO"
    AUDIO = "AUDIO"
    MASK = "MASK"
    INT = "INT"
    FLOAT = "FLOAT"
    STRING = "STRING"
    COMBO = "COMBO"
    ASSET = "ASSET"
    SIGMAS = "SIGMAS"
    SAMPLER = "SAMPLER"
    SCHEDULER = "SCHEDULER"
    GUIDER = "GUIDER"
    NOISE = "NOISE"
    CONTROLNET = "CONTROLNET"
    CLIP_VISION = "CLIP_VISION"
    STYLE_MODEL = "STYLE_MODEL"
    UPSCALE_MODEL = "UPSCALE_MODEL"
    MESH = "MESH"
    SUBGRAPH = "SUBGRAPH"
    ANY = "*"

    ALL = frozenset({MODEL, CLIP, VAE, LATENT, VIDEO_LATENT, CONDITIONING,
                     IMAGE, FRAMES, VIDEO, AUDIO, MASK, INT, FLOAT, STRING,
                     COMBO, ASSET, ANY, SIGMAS, SAMPLER, SCHEDULER, GUIDER,
                     NOISE, CONTROLNET, CLIP_VISION, STYLE_MODEL,
                     UPSCALE_MODEL, MESH, SUBGRAPH})


@dataclass(frozen=True)
class NodeSpec:
    """节点类型声明: 输入/输出端口与默认值、能力标记。"""
    ntype: str
    inputs: Dict[str, str] = field(default_factory=dict)
    outputs: Tuple[str, ...] = ()
    out_types: Tuple[str, ...] = ()
    defaults: Dict[str, Any] = field(default_factory=dict)
    category: str = "core"
    needs_backend: bool = False
    supports_progress: bool = False
    description: str = ""
    optional: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.out_types and len(self.out_types) != len(self.outputs):
            raise WorkflowError("out_types 与 outputs 长度不一致")
        bad = [k for k in self.optional if k not in self.inputs]
        if bad:
            raise WorkflowError("optional 含未声明的输入: %s" % bad)
        for t in list(self.inputs.values()) + list(self.out_types):
            if t not in PortType.ALL:
                raise WorkflowError("未知端口类型: " + str(t))


@dataclass
class NodeInstance:
    """工作流中的一个节点 (自研 prompt 格式, 与画布无关)。"""
    id: str
    ntype: str
    inputs: Dict[str, Any] = field(default_factory=dict)
    mode: str = "normal"          # normal | bypass | mute
    precision: str = ""           # 逐节点精度覆盖 (对标 per-node fp8 scaling)

    @staticmethod
    def link(node_id: str, slot: int = 0) -> List[Any]:
        """链接引用 [node_id, slot] —— 沿用通用节点图引用形状便于前端迁移。"""
        return [str(node_id), int(slot)]


@dataclass
class Workflow:
    """一份可提交的工作流。"""
    nodes: Dict[str, NodeInstance] = field(default_factory=dict)
    client_id: str = ""
    prompt_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.prompt_id:
            self.prompt_id = "p_" + uuid.uuid4().hex[:12]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "prompt_id": self.prompt_id,
            "client_id": self.client_id,
            "prompt": {k: {"class_type": v.ntype, "inputs": v.inputs,
                           "mode": v.mode, "precision": v.precision}
                       for k, v in self.nodes.items()},
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Workflow":
        prompt = data.get("prompt") or {}
        nodes: Dict[str, NodeInstance] = {}
        for nid, raw in prompt.items():
            if not isinstance(raw, dict) or "class_type" not in raw:
                raise WorkflowError("节点 %s 缺少 class_type" % nid)
            nodes[str(nid)] = NodeInstance(
                id=str(nid), ntype=str(raw["class_type"]),
                inputs=dict(raw.get("inputs") or {}),
                mode=str(raw.get("mode") or "normal"),
                precision=str(raw.get("precision") or ""),
            )
        return cls(nodes=nodes, client_id=str(data.get("client_id") or ""),
                   prompt_id=str(data.get("prompt_id") or ""),
                   metadata=dict(data.get("metadata") or {}))


@dataclass
class ModelRef:
    """模型引用 (与权重文件解耦, 由 ModelManager 解析)。"""
    name: str
    family: str = "reference"
    kind: str = "diffusion"        # diffusion | vae | clip | clip_vision | upscale | lora
    revision: str = ""
    license: str = ""
    size_hint: str = ""

    def to_dict(self) -> Dict[str, str]:
        return {"name": self.name, "family": self.family, "kind": self.kind,
                "revision": self.revision, "license": self.license,
                "size_hint": self.size_hint}


@dataclass
class MediaAsset:
    """真实落盘的产物描述 (绝不伪造不存在的路径)。"""
    path: str
    kind: str                      # image | frames | video | audio | json
    width: int = 0
    height: int = 0
    frames: int = 0
    fps: float = 0.0
    sha256: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"path": self.path, "kind": self.kind, "width": self.width,
                "height": self.height, "frames": self.frames, "fps": self.fps,
                "sha256": self.sha256, "metadata": self.metadata}


@dataclass
class ExecutionEvent:
    """引擎事件 (事件名对齐通用节点图执行语义, 前端可复用既有监听)。"""
    event: str
    prompt_id: str = ""
    node_id: Optional[str] = None
    node_type: Optional[str] = None
    data: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        d = {"event": self.event, "prompt_id": self.prompt_id,
             "data": self.data, "timestamp": self.timestamp}
        if self.node_id is not None:
            d["node"] = self.node_id
        if self.node_type is not None:
            d["node_type"] = self.node_type
        return d
