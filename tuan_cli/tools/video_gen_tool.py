# -*- coding: utf-8 -*-
"""video_generate 工具插件 —— Agent 工具面的"AI 生成视频"入口。

从文本 (T2V) 或图片 (I2V) 调远端扩散视频 API (together.ai Wan2.2 / Seedance /
openai sora-2), 生成 mp4 写到工作区。与自研 code_anim_render 的 video_render
形成互补: 前者是运动图形/代码动画, 后者是真实扩散视频。

安全要点:
  * out_path 走 write_boundary 校验 (防穿越);
  * long_running=True (远端生成可达数分钟), 走 heartbeat 保活;
  * API key 缺失/网络失败均返回结构化错误, 不炸 Agent 循环。
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)


def _write_boundary(workspace: Path, path: Path) -> bool:
    """轻量 write_boundary: path 必须落在 workspace 内 (防穿越)。"""
    try:
        path.resolve().relative_to(workspace.resolve())
        return True
    except (OSError, ValueError):
        return False


def video_generate(ctx: ToolContext, prompt: str = "", image_path: str = "",
                   model: str = "", provider: str = "auto",
                   duration: float = 5.0, aspect_ratio: str = "16:9",
                   out_path: str = "") -> str:
    """AI 生成视频 (远端扩散 API)。image_path 空 → T2V, 非空 → I2V。

    返回写入路径或错误。
    """
    from ..media.diffusion_client import DiffusionClient, detect_provider

    if not prompt.strip() and not image_path.strip():
        return "[video_generate] 缺少 prompt 或 image_path (至少提供一个)"

    workspace = Path(ctx.workspace or ".").resolve()

    if not out_path.strip():
        out_path = f"video-gen-{int(time.time())}.mp4"
    out = (workspace / out_path).resolve()
    if not _write_boundary(workspace, out):
        return f"[video_generate] out_path 越界: 必须在工作区 {workspace} 内"
    out.parent.mkdir(parents=True, exist_ok=True)

    prov = detect_provider(provider)
    if not prov:
        return ("[video_generate] 未检测到 provider (设置 TOGETHER_API_KEY 或 "
                "OPENAI_API_KEY 之一)")

    # 默认模型
    if not model.strip():
        if prov == "together":
            model = ("Wan-AI/Wan2.2-I2V-A14B" if image_path
                     else "Wan-AI/Wan2.2-T2V-A14B")
        elif prov == "openai":
            model = "sora-2"
        else:
            return f"[video_generate] provider {prov} 暂不支持视频生成"

    api_key_env = {"together": "TOGETHER_API_KEY",
                   "openai": "OPENAI_API_KEY"}.get(prov, "")
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        return f"[video_generate] 缺少 {api_key_env}"

    # 解析 image_path (相对工作区)
    img_full: Optional[Path] = None
    if image_path.strip():
        img_full = (workspace / image_path).resolve()
        if not img_full.is_file():
            return f"[video_generate] image_path 不存在: {img_full}"

    mode = "图生视频 (I2V)" if img_full else "文生视频 (T2V)"
    ctx.heartbeat("video_generate",
                  f"调用 {prov}/{model} {mode}... (预计 1-5 分钟)")

    client = DiffusionClient()
    if img_full:
        result = client.image_to_video(
            prov, model, str(img_full), prompt,
            duration=duration, aspect_ratio=aspect_ratio, api_key=api_key,
        )
    else:
        result = client.text_to_video(
            prov, model, prompt,
            duration=duration, aspect_ratio=aspect_ratio, api_key=api_key,
        )

    if "error" in result:
        return f"[video_generate] 生成失败: {result['error']}"

    out.write_bytes(result["data"])
    size_kb = len(result["data"]) // 1024
    return (f"[video_generate] 完成: {out}\n"
            f"大小: {size_kb} KB  |  模型: {prov}/{model}  |  时长: {duration}s  |  "
            f"模式: {mode}")


class VideoGenPlugin(Plugin):
    name = "tools.video_gen"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        config = kernel.get("config")
        if config and not config.get("tools.video_gen.enabled", True):
            return
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="video_generate",
            description=(
                "AI 生成视频 (远端扩散 API)。文生视频 (T2V, Wan2.2-T2V / "
                "Seedance / sora-2) 或图生视频 (I2V, Wan2.2-I2V / kling)。"
                "需要 TOGETHER_API_KEY 或 OPENAI_API_KEY。"
                "输出 mp4 写到工作区。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "prompt": string_prop("视频描述 (T2V 必填; I2V 可选, 作为风格引导)"),
                    "image_path": string_prop(
                        "输入图片路径 (可选, 提供则走 I2V; 相对工作区)"
                    ),
                    "model": string_prop(
                        "模型 ID (默认按 provider 自动选: "
                        "together → Wan2.2-T2V/I2V, openai → sora-2)"
                    ),
                    "provider": {
                        "type": "string",
                        "description": "后端 (默认 auto)",
                        "enum": ["auto", "together", "openai"],
                    },
                    "duration": {"type": "number",
                                 "description": "时长秒数 (默认 5.0)"},
                    "aspect_ratio": {
                        "type": "string",
                        "description": "宽高比 (默认 16:9)",
                        "enum": ["16:9", "9:16", "1:1"],
                    },
                    "out_path": string_prop("输出 mp4 文件名 (可选, 默认 video-gen-<ts>.mp4)"),
                },
                "required": [],
            },
            handler=video_generate, group="media", long_running=True,
        ))


__all__ = ["VideoGenPlugin", "video_generate"]
