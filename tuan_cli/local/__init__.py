# -*- coding: utf-8 -*-
"""Tuan 自研本地推理后端 —— ComfyUI 式节点后端的独立实现。

## 定位

ComfyUI 的核心价值不在前端画布, 而在**本地推理后端**:
  * 模型管理 (checkpoint / VAE / CLIP / LoRA / ControlNet);
  * latent 格式与缩放;
  * 采样器与 sigma 调度;
  * 条件 (conditioning) 组合;
  * 节点化执行 (KSampler / VAEDecode / CLIPTextEncode ...)。

本包用 **Python + PyTorch + ONNX Runtime** 从零实现这套后端, 不调用、不依赖
ComfyUI 的任何代码或服务。ComfyUI 是 GPL-3.0 项目, 本包是独立实现 (clean-room),
仅借鉴其公开的架构思想与节点语义。

## 分层

  * ``model_management`` —— 设备/精度/ORT provider/显存管理;
  * ``latent_formats``   —— SD1.5 / SDXL / Flux 的 latent 通道与缩放;
  * ``samplers``         —— sigma 调度 + Euler/DDIM/DPM++/LMS/Heun;
  * ``conditions``       —— conditioning 组合/平均/区域/时间步;
  * ``onnx_backend``     —— ONNX 模型清单、加载、文本编码、去噪、VAE 编解码;
  * ``nodes_local``      —— 接入数据流图的节点执行器。

所有能力 lazy import: 未安装 onnxruntime/PyTorch 时, 导入本包不报错, 调用时
fail-closed 给出安装指引。
"""

from __future__ import annotations

__all__ = [
    "LocalBackendError",
    "get_latent_format",
    "get_sigmas",
    "sampler_names",
    "sample",
    "Conditioning",
]

from .model_management import LocalBackendError  # noqa: E402
from .latent_formats import get_latent_format  # noqa: E402
from .samplers import get_sigmas, sampler_names, sample  # noqa: E402
from .conditions import Conditioning  # noqa: E402
