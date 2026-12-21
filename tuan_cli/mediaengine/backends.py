"""自研推理后端协议、内置纯 Python 参考后端与模型/显存调度。

对标 ComfyUI 最新版本的架构特性, 但实现完全自有:
  * ``ModelManager`` — 模型清单、prefetch、跨会话 prompt cache、权重流式加载抽象
  * ``PrecisionPolicy`` — 逐节点精度/量化 (对标 per-node fp8 scaling)
  * ``MemoryPolicy`` — 显存预算、卸载、流式权重、torch.compile 式编译缓存登记
  * ``SparseAttentionPolicy`` — 供应商/设备无关的稀疏注意力策略声明
  * ``InferenceBackend`` — 可插拔真实权重推理协议; 未注册则 fail-closed
  * ``ReferenceBackend`` — 确定性 stdlib 合成, 真实产出像素与帧

没有任何 ComfyUI / torch / 远端扩散 API 依赖, 也不冒充模型推理。
"""
from __future__ import annotations

import hashlib
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .pixels import (Frame, blend, resize, synth_frame)
from . import diffusion
from .weights import WeightRegistry
from .partner import PartnerRegistry
from .native_backend import NativeBackendRegistry
from .types import BackendError, Interrupted, ModelRef

ProgressFn = Callable[[int, int, str], None]
CancelCheck = Callable[[], bool]


@dataclass
class BackendCaps:
    """后端能力声明 (fail-closed 的依据)。"""
    name: str = "reference"
    device: str = "cpu"
    supports_t2i: bool = True
    supports_t2v: bool = True
    supports_i2v: bool = True
    supports_interpolation: bool = True
    supports_upscale: bool = True
    supports_audio: bool = False
    max_frames: int = 240
    max_side: int = 2048
    sparse_attention: bool = False
    native_weights: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in (
            "name", "device", "supports_t2i", "supports_t2v", "supports_i2v",
            "supports_interpolation", "supports_upscale", "supports_audio",
            "max_frames", "max_side", "sparse_attention", "native_weights")}


@dataclass
class PrecisionPolicy:
    """逐节点精度策略 (对标 per-node fp8 scaling / 量化开关)。"""
    default: str = "fp32"
    per_node: Dict[str, str] = field(default_factory=dict)
    allowed: Tuple[str, ...] = ("fp32", "fp16", "bf16", "fp8", "int8")

    def for_node(self, node_id: str, override: str = "") -> str:
        v = override or self.per_node.get(node_id) or self.default
        if v not in self.allowed:
            raise BackendError("不支持的精度: " + v)
        return v

    def to_dict(self) -> Dict[str, Any]:
        return {"default": self.default, "per_node": dict(self.per_node),
                "allowed": list(self.allowed)}


@dataclass
class MemoryPolicy:
    """显存/内存调度策略 (声明 + 使用登记, 不虚报实际占用)。"""
    vram_budget_mb: int = 0          # 0 = 由后端自决
    offload: bool = True
    stream_weights: bool = True
    model_prefetch: bool = True
    compile_cache: bool = True
    reserved_mb: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in (
            "vram_budget_mb", "offload", "stream_weights", "model_prefetch",
            "compile_cache", "reserved_mb")}


@dataclass
class SparseAttentionPolicy:
    """稀疏注意力策略声明 (对标 v0.48 的 N 卡 / A 卡通用稀疏注意力)。"""
    enabled: bool = False
    vendor_agnostic: bool = True
    block_size: int = 64
    sparsity: float = 0.5

    def to_dict(self) -> Dict[str, Any]:
        return {"enabled": self.enabled, "vendor_agnostic": self.vendor_agnostic,
                "block_size": self.block_size, "sparsity": self.sparsity}


class ModelManager:
    """模型清单 + prefetch + 跨会话 prompt cache + 权重流式加载钩子。

    真实权重由可插拔 backend 通过 ``stream_weights`` 钩子按需装载;
    本类只做调度与记账, 不假装已经把 GB 级权重读进显存。
    """
    def __init__(self, memory: Optional[MemoryPolicy] = None,
                 precision: Optional[PrecisionPolicy] = None) -> None:
        self.memory = memory or MemoryPolicy()
        self.precision = precision or PrecisionPolicy()
        self._models: Dict[str, ModelRef] = {}
        self._prefetched: set[str] = set()
        self._prompt_cache: Dict[str, Any] = {}
        self._compile_cache: Dict[str, str] = {}
        self._weight_hook: Optional[Callable[[ModelRef, str], str]] = None
        self.weights = WeightRegistry()
        self.partners = PartnerRegistry()
        self.native = NativeBackendRegistry()
        self._lock = threading.RLock()

    def register_weight_file(self, path: str, alias: str = "") -> Dict[str, Any]:
        """登记真实 safetensors 权重文件, 返回可核验清单; 失败抛错不静默。"""
        return self.weights.register(path, alias).to_dict()

    def weight_manifest(self, alias: str) -> Optional[Dict[str, Any]]:
        m = self.weights.get(alias)
        return m.to_dict() if m else None

    def register(self, *refs: ModelRef) -> None:
        with self._lock:
            for r in refs:
                self._models[r.name] = r

    def list_models(self, kind: str = "") -> List[Dict[str, str]]:
        with self._lock:
            return [r.to_dict() for r in self._models.values()
                    if not kind or r.kind == kind]

    def resolve(self, name: str) -> ModelRef:
        with self._lock:
            r = self._models.get(name)
        if r is None:
            raise BackendError("模型未注册: " + name)
        return r

    def set_weight_hook(self, fn: Optional[Callable[[ModelRef, str], str]]) -> None:
        """注册权重流式加载钩子 (backend 自研实现, 返回状态串)。"""
        self._weight_hook = fn

    def prefetch(self, name: str, precision: str = "") -> str:
        ref = self.resolve(name)
        p = precision or self.precision.for_node("model")
        if not self.memory.model_prefetch:
            return "disabled"
        with self._lock:
            self._prefetched.add(name)
        if self.memory.stream_weights and self._weight_hook:
            return self._weight_hook(ref, p)
        return "prefetched"

    @property
    def prefetched(self) -> List[str]:
        with self._lock:
            return sorted(self._prefetched)

    def prompt_cache_get(self, key: str) -> Any:
        with self._lock:
            return self._prompt_cache.get(key)

    def prompt_cache_put(self, key: str, value: Any) -> None:
        with self._lock:
            self._prompt_cache[key] = value

    def compile_cache_key(self, graph_key: str, precision: str) -> str:
        return hashlib.sha256((graph_key + "|" + precision).encode()).hexdigest()[:20]

    def compile_cache_get(self, key: str) -> Optional[str]:
        if not self.memory.compile_cache:
            return None
        with self._lock:
            return self._compile_cache.get(key)

    def compile_cache_put(self, key: str, artifact: str) -> None:
        if self.memory.compile_cache:
            with self._lock:
                self._compile_cache[key] = artifact

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {"registered": len(self._models), "prefetched": len(self._prefetched),
                    "prompt_cache": len(self._prompt_cache),
                    "compile_cache": len(self._compile_cache),
                    "weights": self.weights.stats(),
                    "partners": self.partners.stats(),
                    "native": self.native.stats(),
                    "memory": self.memory.to_dict()}


@dataclass
class BackendContext:
    """单次节点执行上下文。"""
    backend: "InferenceBackend"
    models: ModelManager
    workdir: Path
    progress: ProgressFn = lambda v, m, n: None
    cancelled: CancelCheck = lambda: False
    precision: str = "fp32"
    sparse: Optional[SparseAttentionPolicy] = None
    node_id: str = ""

    def check(self) -> None:
        if self.cancelled():
            raise Interrupted("execution_interrupted")


class InferenceBackend(ABC):
    """真实权重推理的可插拔协议 (自研实现, 不桥接任何外部节点引擎)。"""
    caps = BackendCaps()

    @abstractmethod
    def synthesize_image(self, ctx: BackendContext, *, prompt: str,
                         width: int, height: int, seed: int, steps: int,
                         cfg: float, negative: str = "") -> Frame:
        ...

    @abstractmethod
    def synthesize_video(self, ctx: BackendContext, *, prompt: str,
                         width: int, height: int, frames: int, fps: float,
                         seed: int, steps: int, cfg: float,
                         start: Optional[Frame] = None,
                         strength: float = 0.6) -> List[Frame]:
        ...

    @abstractmethod
    def interpolate(self, ctx: BackendContext, frames: List[Frame],
                    factor: int) -> List[Frame]:
        ...

    @abstractmethod
    def upscale(self, ctx: BackendContext, frame: Frame, factor: int) -> Frame:
        ...

    def capabilities(self) -> Dict[str, Any]:
        return self.caps.to_dict()


class ReferenceBackend(InferenceBackend):
    """内置确定性参考后端: 纯 stdlib, 真实产帧, 可复现, 无外部依赖。

    定位是「把调度/缓存/事件/产物链路真正跑通」的后端, 不是扩散模型。
    ``native_weights=False`` 明确标注: 它不做权重推理。
    """
    caps = BackendCaps(name="reference", device="cpu", native_weights=False,
                       max_frames=240, max_side=2048)

    def __init__(self, *, max_side: int = 2048) -> None:
        self.caps = BackendCaps(name="reference", device="cpu",
                                native_weights=False, max_side=max_side)

    @staticmethod
    def _guard(ctx: BackendContext, width: int, height: int, frames: int = 1) -> None:
        caps = ctx.backend.caps
        if width > caps.max_side or height > caps.max_side:
            raise BackendError("分辨率超出后端上限 %d" % caps.max_side)
        if frames > caps.max_frames:
            raise BackendError("帧数超出后端上限 %d" % caps.max_frames)
        if width < 8 or height < 8:
            raise BackendError("分辨率过小")

    def synthesize_image(self, ctx: BackendContext, *, prompt: str,
                         width: int, height: int, seed: int, steps: int,
                         cfg: float, negative: str = "") -> Frame:
        self._guard(ctx, width, height)
        # 真实 sigma 调度 + CFG 概率流去噪 (纯 Python 数值迭代, 非权重推理)
        grid, trace = diffusion.guided_denoise(
            width=width, height=height, seed=seed, positive=prompt,
            negative=negative, cfg=cfg, steps=steps, scheduler="normal",
            precision=ctx.precision,
            progress=lambda v, m, n: ctx.progress(v, m, n),
            check=ctx.check)
        gw = max(8, min(96, width // 8))
        gh = max(8, min(96, height // 8))
        return diffusion.grid_to_frame(grid, gw, gh, width, height,
                                       seed=seed, prompt=prompt + "|" + negative)

    def synthesize_video(self, ctx: BackendContext, *, prompt: str,
                         width: int, height: int, frames: int, fps: float,
                         seed: int, steps: int, cfg: float,
                         start: Optional[Frame] = None,
                         strength: float = 0.6) -> List[Frame]:
        self._guard(ctx, width, height, frames)
        if not ctx.backend.caps.supports_t2v:
            raise BackendError("后端不支持文生视频")
        if start is not None and not ctx.backend.caps.supports_i2v:
            raise BackendError("后端不支持图生视频")
        out: List[Frame] = []
        for i in range(frames):
            ctx.check()
            phase = (seed % 97) / 97.0 + i * (0.62 / max(1.0, fps))
            fr = synth_frame(width, height, seed=seed, phase=phase,
                             prompt=prompt, style="video")
            if start is not None:
                decay = min(1.0, max(0.0, 1.0 - i / max(1, frames) * (1 - strength)))
                fr = blend(resize(start, width, height), fr, 1.0 - decay)
            out.append(fr)
            ctx.progress(i + 1, frames, "synthesize_video")
        return out

    def interpolate(self, ctx: BackendContext, frames: List[Frame],
                    factor: int) -> List[Frame]:
        if not ctx.backend.caps.supports_interpolation:
            raise BackendError("后端不支持帧插值")
        n = max(2, min(8, int(factor)))
        out: List[Frame] = []
        for i in range(len(frames) - 1):
            a, b = frames[i], frames[i + 1]
            out.append(a)
            for j in range(1, n):
                ctx.check()
                out.append(blend(a, b, j / n))
                ctx.progress(i * n + j, len(frames) * n, "interpolate")
        out.append(frames[-1])
        return out

    def upscale(self, ctx: BackendContext, frame: Frame, factor: int) -> Frame:
        if not ctx.backend.caps.supports_upscale:
            raise BackendError("后端不支持放大")
        n = max(1, min(4, int(factor)))
        return resize(frame, frame.width * n, frame.height * n)


def negotiate_caps(caps: BackendCaps, *, required: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """后端能力协商: 逐项核验必需能力, 缺项抛错 (fail-closed), 不静默降级。"""
    d = caps.to_dict()
    missing = [k for k in required if not d.get(k, False)]
    if missing:
        raise BackendError("后端 %s 缺必需能力: %s" % (caps.name, ", ".join(missing)))
    return {"backend": caps.name, "device": caps.device,
            "required": list(required), "missing": missing,
            "native_weights": caps.native_weights, "caps": d}
