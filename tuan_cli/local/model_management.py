# -*- coding: utf-8 -*-
"""本地推理运行时管理 —— 设备 / 精度 / ORT provider / 显存。

对标 ComfyUI 的 ``comfy/model_management.py``, 但完全独立实现: 只负责回答
"在哪跑、用什么精度、显存够不够、该用哪个 ONNX provider", 不碰具体模型。

设计原则 (与全仓 fail-closed 一致):
  * 所有重依赖 (torch / onnxruntime / numpy / Pillow) **lazy import**:
    导入本模块不报错, 真正调用时才检查;
  * 缺依赖 → :class:`LocalBackendError` (``ValueError`` 子类), 带可执行的安装指引;
  * 设备优先级: 显式环境变量 > CUDA > DirectML > CPU;
  * 不静默降级到半精度/CPU 之外的怪异配置; 用户显式选择才用。
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import sys
from typing import Any, Dict, List, Optional

__all__ = [
    "LocalBackendError",
    "available_ort_providers",
    "default_ort_providers",
    "make_session_options",
    "default_device",
    "default_dtype",
    "torch_dtype",
    "require_torch",
    "require_onnxruntime",
    "require_numpy",
    "require_pillow",
    "status",
    "memory_info",
    "soft_empty_cache",
]

#: 推荐的 ORT provider 顺序: GPU 优先, CPU 永远兜底。
_PROVIDER_ORDER = (
    "CUDAExecutionProvider",
    "DmlExecutionProvider",
    "CoreMLExecutionProvider",
    "OpenVINOExecutionProvider",
    "CPUExecutionProvider",
)


class LocalBackendError(ValueError):
    """本地推理后端不可用 / 参数非法 (fail-closed)。"""


# ---------------------------------------------------------------------------
# 依赖检查 (lazy)
# ---------------------------------------------------------------------------

def require_numpy() -> Any:
    """返回 numpy 模块; 缺失抛错 (数值/图像处理的基础依赖)。"""
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - 环境相关
        raise LocalBackendError(
            "本地推理需要 numpy (pip install numpy)") from exc
    return np


def require_pillow() -> Any:
    """返回 PIL.Image 模块; 缺失抛错。"""
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - 环境相关
        raise LocalBackendError(
            "本地推理需要 Pillow (pip install 'tuan-cli[video]')") from exc
    return Image


def require_torch() -> Any:
    """返回 torch 模块; 缺失抛错。"""
    try:
        import torch
    except ImportError as exc:  # pragma: no cover - 环境相关
        raise LocalBackendError(
            "本地 PyTorch 后端需要 torch (pip install torch)") from exc
    return torch


def require_onnxruntime() -> Any:
    """返回 onnxruntime 模块; 缺失抛错。"""
    try:
        import onnxruntime as ort
    except ImportError as exc:  # pragma: no cover - 环境相关
        raise LocalBackendError(
            "本地 ONNX 后端需要 onnxruntime (pip install onnxruntime)") from exc
    return ort


# ---------------------------------------------------------------------------
# ORT provider / session
# ---------------------------------------------------------------------------

def available_ort_providers() -> List[str]:
    """列出当前 onnxruntime 构建可用的 provider (缺 ORT 时返回空列表)。"""
    try:
        import onnxruntime as ort
    except ImportError:
        return []
    try:
        return [str(p) for p in ort.get_available_providers()]
    except Exception:  # noqa: BLE001 - 探测原语不抛
        return []


def default_ort_providers() -> List[str]:
    """选择 ORT provider 列表。

    * 环境变量 ``TUAN_ORT_PROVIDERS`` (逗号分隔) 优先;
    * 否则按 GPU > DirectML > CoreML > OpenVINO > CPU 顺序取可用项;
    * 最后兜底 CPU (CPUExecutionProvider 在标准 ORT 构建中始终存在)。
    """
    raw = os.environ.get("TUAN_ORT_PROVIDERS", "").strip()
    if raw:
        picked = [p.strip() for p in raw.split(",") if p.strip()]
        if picked:
            return picked
    available = available_ort_providers()
    picked = [p for p in _PROVIDER_ORDER if p in available]
    return picked or ["CPUExecutionProvider"]


def make_session_options(*, threads: Optional[int] = None,
                         graph_optimization: str = "all") -> Any:
    """构造 ORT SessionOptions (线程数/图优化/日志级别)。

    ``threads`` 缺省取 ``TUAN_ORT_THREADS`` 或 CPU 核数; 0 表示交给 ORT 自动。
    """
    ort = require_onnxruntime()
    opts = ort.SessionOptions()
    if threads is None:
        raw = os.environ.get("TUAN_ORT_THREADS", "").strip()
        threads = int(raw) if raw.isdigit() else 0
    if threads and threads > 0:
        opts.intra_op_num_threads = int(threads)
        opts.inter_op_num_threads = 1
    level = str(graph_optimization or "all").lower()
    mapping = {
        "disabled": ort.GraphOptimizationLevel.ORT_DISABLE_ALL,
        "basic": ort.GraphOptimizationLevel.ORT_ENABLE_BASIC,
        "extended": ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED,
        "all": ort.GraphOptimizationLevel.ORT_ENABLE_ALL,
    }
    opts.graph_optimization_level = mapping.get(level, mapping["all"])
    opts.log_severity_level = 3  # warning 以上, 避免刷屏
    return opts


# ---------------------------------------------------------------------------
# 设备 / 精度
# ---------------------------------------------------------------------------

def default_device() -> str:
    """默认计算设备: ``TUAN_LOCAL_DEVICE`` > CUDA > CPU。"""
    raw = os.environ.get("TUAN_LOCAL_DEVICE", "").strip().lower()
    if raw:
        return raw
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
    except ImportError:
        pass
    return "cpu"


def torch_dtype(name: str = "auto") -> Any:
    """把精度名映射成 ``torch.dtype``; ``auto`` 在 CUDA 用 fp16, CPU 用 fp32。"""
    torch = require_torch()
    key = str(name or "auto").strip().lower()
    if key == "auto":
        key = "fp16" if default_device().startswith("cuda") else "fp32"
    mapping = {
        "fp32": torch.float32,
        "float32": torch.float32,
        "fp16": torch.float16,
        "float16": torch.float16,
        "half": torch.float16,
        "bf16": torch.bfloat16,
        "bfloat16": torch.bfloat16,
    }
    dtype = mapping.get(key)
    if dtype is None:
        raise LocalBackendError(f"未知精度 {name!r} (可用: fp32/fp16/bf16)")
    return dtype


def default_dtype() -> Any:
    """默认精度: CPU 用 fp32, CUDA 用 fp16 (可用 ``TUAN_LOCAL_DTYPE`` 覆盖)。"""
    return torch_dtype(os.environ.get("TUAN_LOCAL_DTYPE", "auto"))


# ---------------------------------------------------------------------------
# 显存 / 状态
# ---------------------------------------------------------------------------

def _module_version(name: str) -> str:
    """用 importlib.metadata 读版本 (不导入模块, 毫秒级)。"""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return ""
    except Exception:  # noqa: BLE001 - 元数据异常不阻断
        return ""


def _fast_device() -> str:
    """快速设备判断: 不主动导入 torch (status 接口不能卡 40s)。"""
    raw = os.environ.get("TUAN_LOCAL_DEVICE", "").strip().lower()
    if raw:
        return raw
    torch = sys.modules.get("torch")
    if torch is not None:
        try:
            if torch.cuda.is_available():
                return "cuda"
        except Exception:  # noqa: BLE001
            pass
    return "cpu"


def memory_info(full: bool = False) -> Dict[str, Any]:
    """返回设备内存快照。

    ``full=False`` (默认) 不主动导入 torch, 避免状态接口被重型导入拖慢;
    ``full=True`` 时才查询 CUDA 显存 (推理侧使用)。
    """
    info: Dict[str, Any] = {"device": _fast_device(),
                            "platform": platform.platform(),
                            "python": sys.version.split()[0]}
    torch_mod = sys.modules.get("torch")
    if full and torch_mod is None:
        try:
            torch_mod = __import__("torch")
        except ImportError:
            torch_mod = None
    if torch_mod is not None:
        try:
            if torch_mod.cuda.is_available():
                free, total = torch_mod.cuda.mem_get_info()
                info.update({"cuda_total": int(total), "cuda_free": int(free),
                             "cuda_device_name": torch_mod.cuda.get_device_name(0)})
        except Exception:  # noqa: BLE001 - 内存探测不阻断
            pass
    return info


def soft_empty_cache() -> None:
    """尽力释放缓存 (CUDA cache + gc); 失败不抛。"""
    try:
        import gc

        gc.collect()
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def status() -> Dict[str, Any]:
    """本地推理栈健康状态 (供 /api/local/status 与前端显示)。

    刻意**不导入** torch/transformers: 它们首次导入可达数十秒, 会把状态接口
    拖成超时。版本走 importlib.metadata, 设备走环境变量/已加载模块。
    """
    versions: Dict[str, str] = {
        "torch": _module_version("torch"),
        "onnxruntime": _module_version("onnxruntime"),
        "numpy": _module_version("numpy"),
        "transformers": _module_version("transformers"),
        "safetensors": _module_version("safetensors"),
        "pillow": _module_version("pillow"),
    }
    device = _fast_device()
    dtype = os.environ.get("TUAN_LOCAL_DTYPE", "").strip().lower() or (
        "fp16" if device.startswith("cuda") else "fp32")
    ready = bool(versions.get("onnxruntime")) and bool(versions.get("numpy")) \
        and bool(versions.get("pillow"))
    return {
        "ready": ready,
        "device": device,
        "dtype": dtype,
        "versions": versions,
        "ort_providers": available_ort_providers(),
        "ort_providers_selected": default_ort_providers(),
        "memory": memory_info(full=False),
    }
