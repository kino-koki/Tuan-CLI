# -*- coding: utf-8 -*-
"""数据流图预置示例 (阶段 16) —— 一键载入即可运行的示例图。

定位: 让 /web/graph 三栏工作台打开即有可运行的起点, 不必从零拖节点/连边:

* ``PRESETS`` —— 预置示例图常量表 (纯数据, 无副作用, 跨会话稳定)。
* ``preset_graph(preset_id)`` —— 取一份深拷贝 (调用方可自由修改后保存)。
* ``list_presets()`` —— 前端「载入示例」下拉的目录。

每张预置图都遵守与 ``GraphStore`` 落盘图相同的序列化契约
(``{nodes:[{node_id,ntype,params,inputs,outputs}], edges:[{src_node,src_port,
dst_node,dst_port}]}``), 因此既可直接 POST 到 ``/api/graph/run``,
也可经 ``/api/graph/save`` 持久化后复用。

fail-closed 契约: 未知 preset_id 抛 ValueError (不静默返回空图)。
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List


def _ports(names: list[str]) -> list[dict[str, str]]:
    """把端口名列表转成序列化的端口描述 [{name, ptype}]。"""
    return [{"name": n, "ptype": "any"} for n in names]


def _code_demo_project() -> dict[str, Any]:
    """代码动画示例 project_json: 语法高亮逐行揭示 + 标题 + 粒子点缀。"""
    code = (
        "def render(project, t):\n"
        "    frame = project.frame_at(t)\n"
        "    for node in frame.nodes:\n"
        "        node.draw(frame.canvas)\n"
        "    return frame.to_image()\n"
    )
    return {
        "width": 640, "height": 360, "fps": 24, "duration": 3.0,
        "nodes": [
            {"type": "bg", "start": 0, "end": 3, "props": {"type": "solid"}},
            {"type": "title", "start": 0.2, "end": 3, "props": {
                "text": "代码 → 动画 → 视频", "font_size": 28, "y": 24,
                "slide": True}},
            {"type": "code", "start": 0.8, "end": 2.6, "props": {
                "code": code, "title": "code_anim_render.py", "language": "python",
                "reveal": "lines", "font_size": 13, "line_height": 20,
                "x": 40, "y": 76, "w": 420, "h": 210}},
            {"type": "particles", "start": 2.4, "end": 3, "props": {
                "count": 60, "origin": "center", "spread": 180, "life": 1.2,
                "color": "#4FC3F7"}},
        ],
    }


#: 预置示例图 (id → {name, desc, data})。
PRESETS: dict[str, dict[str, Any]] = {
    "code_demo": {
        "name": "代码动画演示",
        "desc": "codeanim 单节点出整片 mp4 (语法高亮逐行揭示 + 标题 + 粒子), 零外部依赖",
        "data": {
            "nodes": [
                {"node_id": "anim", "ntype": "codeanim",
                 "params": {"mode": "render", "fps": 30,
                            "project_json": _code_demo_project()},
                 "inputs": _ports(["project_json"]),
                 "outputs": _ports(["out"])},
            ],
            "edges": [],
        },
    },
    "text_pipeline": {
        "name": "文本流水线",
        "desc": "text → identity → concat 内置节点链路 (数据流注入与缓存的最小闭环)",
        "data": {
            "nodes": [
                {"node_id": "a", "ntype": "text",
                 "params": {"content": "青小团"}, "inputs": [],
                 "outputs": _ports(["out"])},
                {"node_id": "b", "ntype": "identity", "params": {},
                 "inputs": _ports(["in"]), "outputs": _ports(["out"])},
                {"node_id": "c", "ntype": "text", "params": {"content": "数据流图"},
                 "inputs": [], "outputs": _ports(["out"])},
                {"node_id": "d", "ntype": "concat", "params": {"separator": " · "},
                 "inputs": _ports(["a", "b"]), "outputs": _ports(["out"])},
            ],
            "edges": [
                {"src_node": "a", "src_port": "out", "dst_node": "b", "dst_port": "in"},
                {"src_node": "b", "src_port": "out", "dst_node": "d", "dst_port": "a"},
                {"src_node": "c", "src_port": "out", "dst_node": "d", "dst_port": "b"},
            ],
        },
    },
    "video_gen": {
        "name": "一句话→动画视频",
        "desc": "llm_call(intent=video_gen, 自动注入 project schema) → codeanim 出整片; "
               "端口已连边时上游未给出 project 会 fail-closed, 不静默用默认项目",
        "data": {
            "nodes": [
                {"node_id": "llm", "ntype": "llm_call",
                 "params": {
                     "prompt": "做一个 640x360、3 秒、30fps 的代码动画: 深色背景, "
                               "标题 'Hello Code', 一段 5 行左右的 python 代码逐行揭示, "
                               "结尾粒子爆发。",
                     "intent": "video_gen", "max_tokens": 900},
                 "inputs": [], "outputs": _ports(["out", "project_json"])},
                {"node_id": "anim", "ntype": "codeanim",
                 "params": {"mode": "render", "fps": 30},
                 "inputs": _ports(["project_json"]),
                 "outputs": _ports(["out"])},
            ],
            "edges": [
                {"src_node": "llm", "src_port": "project_json",
                 "dst_node": "anim", "dst_port": "project_json"},
            ],
        },
    },
    "comfy_video_chain": {
        "name": "Comfy 式视频处理链",
        "desc": "video_load → video_to_video(超分×2+锐化) → video_noise(胶片颗粒) → "
               "video_gif; 纯 ffmpeg 单遍落地, 零外部依赖/API key, 改 video_load 的 "
               "video_path 即可跑",
        "data": {
            "nodes": [
                {"node_id": "load", "ntype": "video_load",
                 "params": {"video_path": ""},
                 "inputs": [], "outputs": _ports(["video"])},
                {"node_id": "v2v", "ntype": "video_to_video",
                 "params": {"factor": 2, "target_width": 0, "target_height": 0,
                            "unsharp": 5, "noise": 0, "fps": 0, "speed": 1.0},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
                {"node_id": "grain", "ntype": "video_noise",
                 "params": {"amount": 8, "type": "grain"},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
                {"node_id": "gif", "ntype": "video_gif",
                 "params": {"fps": 12, "width": 480},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
            ],
            "edges": [
                {"src_node": "load", "src_port": "video",
                 "dst_node": "v2v", "dst_port": "video"},
                {"src_node": "v2v", "src_port": "video",
                 "dst_node": "grain", "dst_port": "video"},
                {"src_node": "grain", "src_port": "video",
                 "dst_node": "gif", "dst_port": "video"},
            ],
        },
    },
    "video_pro_chain": {
        "name": "视频专业处理链",
        "desc": "video_load → 9:16 居中裁剪 → 调色 → 淡入淡出 → video_save; "
               "纯 ffmpeg 真实落地, 改 video_load 的 video_path 即可跑",
        "data": {
            "nodes": [
                {"node_id": "load", "ntype": "video_load",
                 "params": {"video_path": ""},
                 "inputs": [], "outputs": _ports(["video"])},
                {"node_id": "crop", "ntype": "video_crop",
                 "params": {"mode": "crop", "aspect_ratio": "9:16"},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
                {"node_id": "color", "ntype": "video_color",
                 "params": {"brightness": 0.02, "contrast": 1.05, "saturation": 1.1},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
                {"node_id": "fade", "ntype": "video_fade",
                 "params": {"fade_in": 0.3, "fade_out": 0.3},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
                {"node_id": "save", "ntype": "video_save",
                 "params": {"filename_prefix": "final"},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
            ],
            "edges": [
                {"src_node": "load", "src_port": "video",
                 "dst_node": "crop", "dst_port": "video"},
                {"src_node": "crop", "src_port": "video",
                 "dst_node": "color", "dst_port": "video"},
                {"src_node": "color", "src_port": "video",
                 "dst_node": "fade", "dst_port": "video"},
                {"src_node": "fade", "src_port": "video",
                 "dst_node": "save", "dst_port": "video"},
            ],
        },
    },
    "video_frame_roundtrip": {
        "name": "抽帧 → 回灌成片",
        "desc": "video_load → video_frames(2fps) → video_from_frames(2fps) → video_save; "
               "演示逐帧处理管线 (中间可插入 diffusion/upscale 节点), 改 video_path 即可跑",
        "data": {
            "nodes": [
                {"node_id": "load", "ntype": "video_load",
                 "params": {"video_path": ""},
                 "inputs": [], "outputs": _ports(["video"])},
                {"node_id": "frames", "ntype": "video_frames",
                 "params": {"fps": 2},
                 "inputs": _ports(["video"]), "outputs": _ports(["frames"])},
                {"node_id": "from", "ntype": "video_from_frames",
                 "params": {"fps": 2},
                 "inputs": _ports(["frames", "audio"]), "outputs": _ports(["video"])},
                {"node_id": "save", "ntype": "video_save",
                 "params": {"filename_prefix": "roundtrip"},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
            ],
            "edges": [
                {"src_node": "load", "src_port": "video",
                 "dst_node": "frames", "dst_port": "video"},
                {"src_node": "frames", "src_port": "frames",
                 "dst_node": "from", "dst_port": "frames"},
                {"src_node": "from", "src_port": "video",
                 "dst_node": "save", "dst_port": "video"},
            ],
        },
    },
    "local_comfyui": {
        "name": "本地 ComfyUI 后端",
        "desc": "comfyui_run 直接驱动本机 ComfyUI (示例为 SD1.5 文生图 workflow); "
               "换成 Wan2.2 / AnimateDiff / SVD 的 API 格式 workflow 即可出视频。"
               "需先启动 ComfyUI (默认 127.0.0.1:8188), 或用 TUAN_COMFYUI_URL 指定",
        "data": {
            "nodes": [
                {"node_id": "comfy", "ntype": "comfyui_run",
                 "params": {
                     "server": "", "timeout": 1800, "poll_interval": 1.0,
                     "filename_prefix": "comfy",
                     "workflow": {
                         "4": {"class_type": "CheckpointLoaderSimple",
                               "inputs": {"ckpt_name": "v1-5-pruned-emaonly.safetensors"}},
                         "5": {"class_type": "EmptyLatentImage",
                               "inputs": {"width": 512, "height": 512, "batch_size": 1}},
                         "6": {"class_type": "CLIPTextEncode",
                               "inputs": {"text": "a cinematic mountain sunset, 8k",
                                          "clip": ["4", 1]}},
                         "7": {"class_type": "CLIPTextEncode",
                               "inputs": {"text": "blurry, low quality", "clip": ["4", 1]}},
                         "3": {"class_type": "KSampler",
                               "inputs": {"seed": 42, "steps": 20, "cfg": 7.0,
                                          "sampler_name": "euler", "scheduler": "normal",
                                          "denoise": 1.0, "model": ["4", 0],
                                          "positive": ["6", 0], "negative": ["7", 0],
                                          "latent_image": ["5", 0]}},
                         "8": {"class_type": "VAEDecode",
                               "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
                         "9": {"class_type": "SaveImage",
                               "inputs": {"filename_prefix": "tuan", "images": ["8", 0]}},
                     },
                 },
                 "inputs": _ports(["workflow", "image"]),
                 "outputs": _ports(["video", "image", "out_path"])},
            ],
            "edges": [],
        },
    },
    "local_onnx_t2i": {
        "name": "自研本地文生图 (ONNX)",
        "desc": "local_checkpoint_loader → local_t2i: 用本机 ONNX 扩散模型一步出图, "
               "不依赖 ComfyUI; 把 local_checkpoint_loader 的 model_path 指向 "
               "tuan_model.json 或标准三件套目录即可",
        "data": {
            "nodes": [
                {"node_id": "loader", "ntype": "local_checkpoint_loader",
                 "params": {"model_path": ""},
                 "inputs": [], "outputs": _ports(["model"])},
                {"node_id": "t2i", "ntype": "local_t2i",
                 "params": {"prompt": "a cinematic photo of a mountain lake",
                            "negative": "blurry, low quality",
                            "width": 512, "height": 512, "steps": 20,
                            "cfg": 7.0, "seed": 42, "sampler": "euler",
                            "scheduler": "normal"},
                 "inputs": _ports(["model"]), "outputs": _ports(["image"])},
            ],
            "edges": [
                {"src_node": "loader", "src_port": "model",
                 "dst_node": "t2i", "dst_port": "model"},
            ],
        },
    },
    "local_sd_chain": {
        "name": "自研本地采样链 (ONNX)",
        "desc": "loader → CLIP 编码 → 空 latent → KSampler → VAE 解码; "
               "完整复刻 ComfyUI 核心建图拓扑, 全部由 Tuan 自研节点执行",
        "data": {
            "nodes": [
                {"node_id": "loader", "ntype": "local_checkpoint_loader",
                 "params": {"model_path": ""},
                 "inputs": [], "outputs": _ports(["model"])},
                {"node_id": "clip", "ntype": "local_clip_encode",
                 "params": {"text": "a cinematic photo of a mountain lake",
                            "negative": "blurry, low quality"},
                 "inputs": _ports(["model"]),
                 "outputs": _ports(["conditioning"])},
                {"node_id": "latent", "ntype": "local_empty_latent",
                 "params": {"width": 512, "height": 512, "batch_size": 1},
                 "inputs": [], "outputs": _ports(["latent"])},
                {"node_id": "sample", "ntype": "local_ksampler",
                 "params": {"steps": 20, "cfg": 7.0, "seed": 42,
                            "sampler": "euler", "scheduler": "normal",
                            "denoise": 1.0},
                 "inputs": _ports(["model", "positive", "latent"]),
                 "outputs": _ports(["latent"])},
                {"node_id": "decode", "ntype": "local_vae_decode", "params": {},
                 "inputs": _ports(["model", "latent"]),
                 "outputs": _ports(["image"])},
            ],
            "edges": [
                {"src_node": "loader", "src_port": "model",
                 "dst_node": "clip", "dst_port": "model"},
                {"src_node": "loader", "src_port": "model",
                 "dst_node": "sample", "dst_port": "model"},
                {"src_node": "clip", "src_port": "conditioning",
                 "dst_node": "sample", "dst_port": "positive"},
                {"src_node": "latent", "src_port": "latent",
                 "dst_node": "sample", "dst_port": "latent"},
                {"src_node": "loader", "src_port": "model",
                 "dst_node": "decode", "dst_port": "model"},
                {"src_node": "sample", "src_port": "latent",
                 "dst_node": "decode", "dst_port": "latent"},
            ],
        },
    },
    "local_t2v_frames": {
        "name": "自研文生视频 (逐帧)",
        "desc": "local_frames_t2i 按提示词逐帧出图 → video_from_frames 合成 → video_save; "
               "纯本地 ONNX 扩散 + ffmpeg, 无需视频模型; 设置 model_path 即可跑",
        "data": {
            "nodes": [
                {"node_id": "loader", "ntype": "local_checkpoint_loader",
                 "params": {"model_path": ""},
                 "inputs": [], "outputs": _ports(["model"])},
                {"node_id": "frames", "ntype": "local_frames_t2i",
                 "params": {"prompts": "a calm mountain lake at sunrise\n"
                                       "sunlight spreading over the lake\n"
                                       "birds flying across the water",
                            "negative": "blurry, low quality",
                            "width": 512, "height": 512, "steps": 20,
                            "cfg": 7.0, "seed": 42, "sampler": "euler",
                            "scheduler": "normal", "fps": 8},
                 "inputs": _ports(["model"]), "outputs": _ports(["frames"])},
                {"node_id": "video", "ntype": "video_from_frames",
                 "params": {"fps": 8},
                 "inputs": _ports(["frames", "audio"]), "outputs": _ports(["video"])},
                {"node_id": "save", "ntype": "video_save",
                 "params": {"filename_prefix": "local_t2v"},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
            ],
            "edges": [
                {"src_node": "loader", "src_port": "model",
                 "dst_node": "frames", "dst_port": "model"},
                {"src_node": "frames", "src_port": "frames",
                 "dst_node": "video", "dst_port": "frames"},
                {"src_node": "video", "src_port": "video",
                 "dst_node": "save", "dst_port": "video"},
            ],
        },
    },
    "local_v2v_frames": {
        "name": "自研视频逐帧重绘",
        "desc": "video_load → video_frames 抽帧 → local_frames_i2i 本地重绘 → "
               "video_from_frames 合成 → video_save; 纯本地 ONNX 视频转绘链路",
        "data": {
            "nodes": [
                {"node_id": "loader", "ntype": "local_checkpoint_loader",
                 "params": {"model_path": ""},
                 "inputs": [], "outputs": _ports(["model"])},
                {"node_id": "load", "ntype": "video_load",
                 "params": {"video_path": ""},
                 "inputs": [], "outputs": _ports(["video"])},
                {"node_id": "frames", "ntype": "video_frames",
                 "params": {"fps": 2},
                 "inputs": _ports(["video"]), "outputs": _ports(["frames"])},
                {"node_id": "restyle", "ntype": "local_frames_i2i",
                 "params": {"prompt": "anime style, vibrant colors",
                            "negative": "blurry", "steps": 20, "cfg": 7.0,
                            "denoise": 0.5, "seed": 1, "sampler": "euler",
                            "scheduler": "normal", "fps": 2},
                 "inputs": _ports(["model", "frames"]),
                 "outputs": _ports(["frames"])},
                {"node_id": "video", "ntype": "video_from_frames",
                 "params": {"fps": 2},
                 "inputs": _ports(["frames", "audio"]), "outputs": _ports(["video"])},
                {"node_id": "save", "ntype": "video_save",
                 "params": {"filename_prefix": "local_v2v"},
                 "inputs": _ports(["video"]), "outputs": _ports(["video"])},
            ],
            "edges": [
                {"src_node": "loader", "src_port": "model",
                 "dst_node": "restyle", "dst_port": "model"},
                {"src_node": "load", "src_port": "video",
                 "dst_node": "frames", "dst_port": "video"},
                {"src_node": "frames", "src_port": "frames",
                 "dst_node": "restyle", "dst_port": "frames"},
                {"src_node": "restyle", "src_port": "frames",
                 "dst_node": "video", "dst_port": "frames"},
                {"src_node": "video", "src_port": "video",
                 "dst_node": "save", "dst_port": "video"},
            ],
        },
    },
    "local_inpaint_chain": {
        "name": "自研局部重绘 (inpaint)",
        "desc": "local_image_load(原图) + local_image_load(遮罩) → local_inpaint "
               "(VAE 编码→局部去噪→按遮罩合成) → image_save; 纯本地 ONNX/TorchScript",
        "data": {
            "nodes": [
                {"node_id": "loader", "ntype": "local_checkpoint_loader",
                 "params": {"model_path": ""},
                 "inputs": [], "outputs": _ports(["model"])},
                {"node_id": "img", "ntype": "local_image_load",
                 "params": {"image_path": ""},
                 "inputs": [], "outputs": _ports(["image"])},
                {"node_id": "mask", "ntype": "local_image_load",
                 "params": {"image_path": ""},
                 "inputs": [], "outputs": _ports(["image"])},
                {"node_id": "inpaint", "ntype": "local_inpaint",
                 "params": {"prompt": "a red flower", "negative": "blurry",
                            "steps": 20, "cfg": 7.0, "denoise": 0.75,
                            "seed": 42, "sampler": "euler",
                            "scheduler": "normal"},
                 "inputs": _ports(["model", "image", "mask"]),
                 "outputs": _ports(["image"])},
                {"node_id": "save", "ntype": "image_save",
                 "params": {"filename_prefix": "inpaint"},
                 "inputs": _ports(["image"]), "outputs": _ports(["out"])},
            ],
            "edges": [
                {"src_node": "loader", "src_port": "model",
                 "dst_node": "inpaint", "dst_port": "model"},
                {"src_node": "img", "src_port": "image",
                 "dst_node": "inpaint", "dst_port": "image"},
                {"src_node": "mask", "src_port": "image",
                 "dst_node": "inpaint", "dst_port": "mask"},
                {"src_node": "inpaint", "src_port": "image",
                 "dst_node": "save", "dst_port": "image"},
            ],
        },
    },
    "team_tasks": {
        "name": "团队协作任务链",
        "desc": "team_task_create → team_task_assign: 建共享任务板任务 (标题/指派/优先级) "
               "并分配给成员; 需 workspace 共享板 + 已添加成员, 缺成员时 assign 节点 "
               "fail-closed 报缺成员 (不静默跳过)",
        "data": {
            "nodes": [
                {"node_id": "create", "ntype": "team_task_create",
                 "params": {"title": "接入 OpenMotion 运动曲线编辑",
                            "desc": "对齐 OpenMotion 的曲线编辑体验, 支持关键帧插值",
                            "assignee": "", "priority": "high"},
                 "inputs": [], "outputs": _ports(["task"])},
                {"node_id": "assign", "ntype": "team_task_assign",
                 "params": {"assignee": "", "title": "接入 OpenMotion 运动曲线编辑",
                            "priority": "high"},
                 "inputs": _ports(["task"]), "outputs": _ports(["task"])},
            ],
            "edges": [
                {"src_node": "create", "src_port": "task",
                 "dst_node": "assign", "dst_port": "task"},
            ],
        },
    },
}


def list_presets() -> list[dict[str, Any]]:
    """预置图目录 (前端「载入示例」下拉): [{id, name, desc, nodes, edges}]。"""
    items = []
    for pid, pre in PRESETS.items():
        data = pre.get("data") or {}
        items.append({
            "id": pid,
            "name": pre.get("name") or pid,
            "desc": pre.get("desc") or "",
            "nodes": len(data.get("nodes") or []),
            "edges": len(data.get("edges") or []),
        })
    return items


def preset_graph(preset_id: str) -> dict[str, Any]:
    """取一份预置图的深拷贝 (含 name/data); 未知 id 抛 ValueError (fail-closed)。"""
    pre = PRESETS.get(preset_id)
    if pre is None:
        raise ValueError(f"未知预置示例: {preset_id} (可选: {sorted(PRESETS)}) "
                         f"(fail-closed)")
    return copy.deepcopy(pre)


def get_preset_data(preset_id: str) -> dict[str, Any]:
    """取预置图的序列化图数据 (可直接 run/save); 未知 id 抛 ValueError。"""
    data: dict[str, Any] = preset_graph(preset_id)["data"]
    return data


__all__ = [
    "PRESETS", "list_presets", "preset_graph", "get_preset_data",
]
