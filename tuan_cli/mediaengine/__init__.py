"""自研媒体生成引擎 (TUAN Media Engine)。

与 ``tuan_cli/web/comfy_nodes.py`` 的表达层、``tuan_cli/media/diffusion_client.py``
的远端 API 客户端**完全正交**: 本包自带节点图执行引擎、推理后端协议、
内置纯 Python 参考后端、模型/显存调度、事件流与独立媒体供应商注册表。

诚实边界:
  * 不启动、不连接、不桥接任何 ComfyUI 进程或端口; 不复用其代码。
  * 内置 ``ReferenceBackend`` 是确定性、可复现的纯 stdlib 合成后端, 真实产出
    像素与帧并落盘, 用于验证调度语义与离线可跑性; 它**不是**扩散模型推理。
  * 真实权重推理通过 ``InferenceBackend`` 协议接入 (自研实现或本地引擎),
    未注册时相关节点 fail-closed, 绝不返回假结果冒充成功。
  * 媒体供应商目录独立于 63 家 LLM provider (见 ``providers.py``)。

对标 ComfyUI 最新版本的架构能力 (不是模型权重): DAG 部分重执行与缓存、
多工作流并发、model prefetch / prompt cache、逐节点精度策略、稀疏注意力策略、
异步队列与中断、execution 事件流、模型清单与设备显存策略、视频节点族。
"""
from __future__ import annotations

from .types import (MediaAsset, ModelRef, NodeInstance, NodeSpec, PortType,
                    Workflow, WorkflowError, BackendError, Interrupted)
from .graph import (cache_key, diff_workflows, resolve_inputs,
                    topological_order, validate_workflow)
from .backends import (BackendCaps, InferenceBackend, MemoryPolicy, ModelManager,
                       PrecisionPolicy, ReferenceBackend, SparseAttentionPolicy)
from .nodes import NODE_SPECS, NodeRegistry, default_registry
from .engine import MediaEngine, Job, ExecutionEvent
from .providers import MediaProvider, ProviderRegistry, default_providers
from .api import MediaEngineAPI
from .protocol import MediaEngineProtocol
from .templates import (BUILTIN_TEMPLATES, TemplateLibrary, expand_subgraphs,
                        export_workflow, import_workflow, roundtrip)
from .capability import capability_markdown, capability_matrix
from .nodes_ext import EXT_NODE_TYPES, FAIL_CLOSED_TYPES, register_extensions
from .diffusion import (grid_sha256, grid_to_frame, guided_denoise, sigma_schedule)
from .audio_codec import PCMAudio, decode_wav, synth_pcm, write_wav
from .mesh_codec import build_glb, validate_glb, write_glb
from .weights import (WeightManifest, WeightRegistry, parse_safetensors_header,
                      write_demo_safetensors)
from .transport import MediaEngineWebSocketServer, accept_key, encode_text_frame
from .execution_cache import ExecutionCache, estimate_bytes
from .extensions import Extension, ExtensionManager
from .partner import (LocalPartnerAdapter, PartnerBackend, PartnerRegistry)
from .hdr import (decode_png16_meta, encode_png16, hdr10_metadata, write_hdr_master)
from .viz import layout, render_apng, render_html, write_showreel
from .tensor import (Tensor, conv2d, gelu, layernorm, linear, load_tensor,
                     matmul, scaled_dot_attention, tiny_denoiser, write_tiny_weights)
from .container import (encode_avi, encode_y4m, validate_avi, validate_y4m,
                        write_video_container)
from .memory_sched import MemoryScheduler, ResidentBlock
from .canvas import canvas_catalog, render_canvas, write_canvas
from .ops import (OP_REGISTRY, OperatorGraph, demo_graph, op_catalog, op_families)
from .native_backend import (BackendContract, NativeBackendRegistry,
                             NativeWeightBackend, OperatorBackend)
from .container import encode_avi_av, validate_av_sync, write_av_container
from .showcase import render_showcase, write_showcase
from .onnx_proto import onnx_coverage
from .template_bridge import (ENGINE_TO_CF, template_catalog, template_names,
                              template_to_cfdata)
from .onnx_proto import (ONNX_TO_OP, load_onnx, onnx_to_graph, parse_onnx,
                         run_onnx, write_tiny_onnx)

__all__ = [
    "MediaAsset", "ModelRef", "NodeInstance", "NodeSpec", "PortType",
    "Workflow", "WorkflowError", "BackendError", "Interrupted",
    "cache_key", "diff_workflows", "resolve_inputs", "topological_order",
    "validate_workflow", "BackendCaps", "InferenceBackend", "MemoryPolicy",
    "ModelManager", "PrecisionPolicy", "ReferenceBackend", "SparseAttentionPolicy",
    "NODE_SPECS", "NodeRegistry", "default_registry", "MediaEngine", "Job",
    "ExecutionEvent", "MediaProvider", "ProviderRegistry", "default_providers",
    "MediaEngineAPI", "MediaEngineProtocol", "BUILTIN_TEMPLATES",
    "TemplateLibrary", "expand_subgraphs", "export_workflow", "import_workflow",
    "roundtrip", "capability_matrix", "capability_markdown", "EXT_NODE_TYPES",
    "FAIL_CLOSED_TYPES", "register_extensions", "sigma_schedule",
    "guided_denoise", "grid_sha256", "grid_to_frame", "PCMAudio", "synth_pcm",
    "decode_wav", "write_wav", "build_glb", "validate_glb", "write_glb",
    "WeightManifest", "WeightRegistry", "parse_safetensors_header",
    "write_demo_safetensors", "MediaEngineWebSocketServer", "accept_key",
    "encode_text_frame", "ExecutionCache", "estimate_bytes", "Extension",
    "ExtensionManager", "PartnerBackend", "PartnerRegistry", "LocalPartnerAdapter",
    "encode_png16", "decode_png16_meta", "hdr10_metadata", "write_hdr_master",
    "layout", "render_apng", "render_html", "write_showreel", "Tensor", "matmul",
    "linear", "gelu", "layernorm", "conv2d", "scaled_dot_attention",
    "load_tensor", "tiny_denoiser", "write_tiny_weights", "encode_avi",
    "encode_y4m", "validate_avi", "validate_y4m", "write_video_container",
    "MemoryScheduler", "ResidentBlock", "canvas_catalog", "render_canvas",
    "write_canvas", "OP_REGISTRY", "OperatorGraph", "demo_graph", "op_catalog",
    "op_families", "BackendContract", "NativeBackendRegistry",
    "NativeWeightBackend", "OperatorBackend", "encode_avi_av", "write_av_container",
    "validate_av_sync", "ONNX_TO_OP", "load_onnx", "onnx_to_graph", "parse_onnx",
    "run_onnx", "write_tiny_onnx", "render_showcase", "write_showcase",
    "onnx_coverage", "ENGINE_TO_CF", "template_catalog", "template_names",
    "template_to_cfdata",
]
