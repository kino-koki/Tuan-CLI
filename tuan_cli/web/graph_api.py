# -*- coding: utf-8 -*-
"""数据流图 Web API 后端 —— 把 DataFlowGraph 接线进 /web 工作台。

对齐最新开源卖点 (ComfyUI 式多模型自动化视频工作台) 的 Web 层闭环:

* ``GraphStore`` —— 图定义持久化 (workspace/.tuan/graphs/*.json, 可跨会话保存/加载)。
* ``suite_exec_fn`` —— 视频套件感知的执行器: 除内置 text/identity/concat 外,
  还支持 ``llm_call`` (经 ModelGateway 直调多模型) 与 ``codeanim`` (调用
  code_anim_render 出单帧/整片), 让"文本模型调用 → 自动化视频"在图上成环。
* ``run_graph`` —— 构建 GraphRunner 并执行, 返回节点结果 + 状态快照 (前端轮询)。

全链路 fail-closed: 未知节点类型抛错、LLM 解析失败抛错、非法项目拒绝。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .dataflow_graph import DataFlowGraph, FlowNode, GraphRunner, builtin_exec_fn

# codeanim project_json 的 JSON schema —— llm_call(intent='video_gen') 自动注入,
# 让模型输出结构化 project 可直接喂给 codeanim 生成动画视频 (一句话→视频)。
VIDEO_GEN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "width": {"type": "integer", "minimum": 1},
        "height": {"type": "integer", "minimum": 1},
        "fps": {"type": "integer", "minimum": 1},
        "duration": {"type": "number", "exclusiveMinimum": 0},
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "props": {"type": "object"},
                },
                "required": ["type", "start", "end"],
            },
        },
    },
    "required": ["width", "height", "fps", "duration", "nodes"],
}

GRAPHS_SUBDIR = ".tuan/graphs"
MAX_GRAPHS = 200


# ---------------------------------------------------------------------------
# 图持久化
# ---------------------------------------------------------------------------

class GraphStore:
    """图定义持久化 (JSON 文件, 原子写)。"""

    def __init__(self, workspace: Optional[str]) -> None:
        self.root = Path(workspace or ".") / GRAPHS_SUBDIR

    def _ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def list_graphs(self) -> list[dict[str, Any]]:
        if not self.root.exists():
            return []
        items = []
        for fp in self.root.glob("*.json"):
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                items.append({
                    "id": fp.stem,
                    "name": data.get("name", fp.stem),
                    "updated": data.get("updated", 0),
                    "nodes": len(data.get("data", {}).get("nodes", [])),
                    "edges": len(data.get("data", {}).get("edges", [])),
                })
            except (OSError, ValueError):
                continue
        # 同一秒内连续保存 (UI 自动保存很常见) 会让旧写法的时间戳完全相等,
        # 再按稳定排序就变成"先写的那份在前" —— 列表说"最新在前"却给了最旧的。
        # 用浮点时间戳 + 名称兜底, 保证全序, 且与旧档案 (整数) 兼容。
        items.sort(key=lambda x: (float(x["updated"] or 0), str(x["id"])), reverse=True)
        return items[:MAX_GRAPHS]

    def load(self, graph_id: str) -> Optional[dict[str, Any]]:
        if not self._safe_id(graph_id):
            return None
        fp = self.root / f"{graph_id}.json"
        if not fp.exists():
            return None
        try:
            loaded: dict[str, Any] = json.loads(fp.read_text(encoding="utf-8"))
            return loaded
        except (OSError, ValueError):
            return None

    def save(self, graph_id: str, data: dict[str, Any]) -> dict[str, Any]:
        if not self._safe_id(graph_id):
            raise ValueError("graph_id 含非法字符 (fail-closed)")
        self._ensure()
        record = {
            "id": graph_id,
            "name": str(data.get("name") or graph_id),
            "updated": self._next_stamp(),
            "data": data.get("data") or data,
        }
        fp = self.root / f"{graph_id}.json"
        tmp = self.root / f"{graph_id}.tmp"
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        tmp.replace(fp)
        return record

    def _next_stamp(self) -> float:
        """给这次保存一个**严格大于**此前所有记录的时间戳。

        两次保存可能落在同一毫秒 (UI 自动保存、脚本批量生成都是如此);
        只按时间戳排序时相等就退化成"谁先被 glob 到谁在前", 列表说着
        "最新在前"实际给出最旧的。这里在毫秒粒度上做单调递增。
        """
        stamp = round(time.time(), 3)
        try:
            for fp in self.root.glob("*.json"):
                try:
                    prev = float(json.loads(fp.read_text(encoding="utf-8")).get("updated") or 0)
                except (OSError, ValueError, TypeError):
                    continue
                if prev >= stamp:
                    stamp = round(prev + 0.001, 3)
        except OSError:
            pass
        return stamp

    @staticmethod
    def _safe_id(graph_id: str) -> bool:
        return bool(graph_id) and "/" not in graph_id and "\\" not in graph_id \
            and ".." not in graph_id


RUNS_SUBDIR = ".tuan/runs"
MAX_RUNS = 100


class RunLog:
    """数据流图运行历史持久化 (workspace/.tuan/runs/*.json, 原子写)。

    每次 /api/graph/run 成功或失败后记录一条: 时间戳、图 id/名称、结果摘要、
    媒体产物路径、图数据快照 (供「载入该次运行」复用)。上限 MAX_RUNS, 超出清理最旧。
    """

    def __init__(self, workspace: Optional[str]) -> None:
        self.root = Path(workspace or ".") / RUNS_SUBDIR

    def _ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def _next_stamp(self) -> int:
        """严格单调的毫秒戳: 同一毫秒连跑两次不会互相覆盖 (覆盖会丢历史)。"""
        now = int(time.time() * 1000)
        stamps = []
        for fp in self.root.glob("run_*.json"):
            try:
                stamps.append(int(fp.stem.split("_", 1)[1]))
            except (IndexError, ValueError):
                continue
        return max([now] + [s + 1 for s in stamps if s >= now])

    def record(self, graph_id: str, name: str, ok: bool,
               error: Optional[str], summary: dict[str, Any],
               data: dict[str, Any]) -> dict[str, Any]:
        self._ensure()
        stamp = self._next_stamp()
        run_id = f"run_{stamp}"
        rec = {
            "run_id": run_id,
            "graph_id": str(graph_id or ""),
            "name": str(name or graph_id or "未命名"),
            "ts": stamp,
            "ok": bool(ok),
            "error": error,
            "summary": summary,
            "data": data,
        }
        fp = self.root / f"{run_id}.json"
        tmp = self.root / f"{run_id}.tmp"
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        tmp.replace(fp)
        self._prune()
        return rec

    def list_runs(self) -> list[dict[str, Any]]:
        if not self.root.exists():
            return []
        items = []
        for fp in self.root.glob("run_*.json"):
            try:
                d = json.loads(fp.read_text(encoding="utf-8"))
                items.append({
                    "run_id": d.get("run_id", fp.stem),
                    "graph_id": d.get("graph_id", ""),
                    "name": d.get("name", fp.stem),
                    "ts": d.get("ts", 0),
                    "ok": d.get("ok", False),
                    "error": d.get("error"),
                    "summary": d.get("summary", {}),
                })
            except (OSError, ValueError):
                continue
        items.sort(key=lambda x: x["ts"], reverse=True)
        return items[:MAX_RUNS]

    def load(self, run_id: str) -> Optional[dict[str, Any]]:
        if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
            return None
        fp = self.root / f"{run_id}.json"
        if not fp.exists():
            return None
        try:
            loaded: dict[str, Any] = json.loads(fp.read_text(encoding="utf-8"))
            return loaded
        except (OSError, ValueError):
            return None

    def _prune(self) -> None:
        """保留最近 MAX_RUNS 条, 清理最旧。

        实证缺陷: 排序键 ``p.stat().st_mtime`` 无保护 —— 若存在悬空符号链接
        或不可读的 ``run_*.json`` (坏条目), ``stat()`` 抛 ``OSError``, 而
        紧随其后的 ``unlink()`` 反而有 try/except, 两者不对称: 坏条目会让
        ``record()`` 直接抛异常, 把一次**成功的图运行**的历史记录连同整条
        运行一起丢掉 (run 端点 500)。这里对统计失败的条目跳过 (fail-closed,
        只清理能统计的), 绝不因坏条目中断记录。
        """
        if not self.root.exists():
            return
        runs: list[Path] = []
        for fp in self.root.glob("run_*.json"):
            try:
                fp.stat()
            except OSError:
                continue  # 悬空链接/不可读: 跳过, 不让坏条目中断 record()
            runs.append(fp)
        runs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for fp in runs[MAX_RUNS:]:
            try:
                fp.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# 视频套件感知执行器
# ---------------------------------------------------------------------------

def suite_exec_fn(node: FlowNode, inputs: dict[str, Any],
                  ctx: dict[str, Any]) -> Any:
    """视频套件执行器: builtin + llm_call + codeanim + 扩散/音频/编码节点。"""
    ntype = node.ntype
    # 先走内置基础节点
    if ntype in ("text", "identity", "concat"):
        return builtin_exec_fn(node, inputs, ctx)
    if ntype == "llm_call":
        return _exec_llm_call(node, inputs)
    if ntype == "codeanim":
        return _exec_codeanim(node, inputs, ctx)
    if ntype == "diffusion_image":
        return _exec_diffusion_image(node, inputs, ctx)
    if ntype == "diffusion_video":
        return _exec_diffusion_video(node, inputs, ctx)
    if ntype == "audio_tts":
        return _exec_audio_tts(node, inputs, ctx)
    if ntype == "audio_music":
        return _exec_audio_music(node, inputs, ctx)
    if ntype == "video_encode":
        return _exec_video_encode(node, inputs, ctx)
    if ntype == "media_save":
        return _exec_media_save(node, inputs, ctx)
    # 自研本地推理节点 (ONNX/PyTorch, 不依赖 ComfyUI):
    # model_scan/checkpoint_loader/clip_encode/empty_latent/ksampler/vae/t2i/i2i
    from ..local.nodes_image import IMAGE_NODE_TYPES, exec_image_node
    from ..local.nodes_local import LOCAL_NODE_TYPES, exec_local_node

    if ntype in IMAGE_NODE_TYPES:
        return exec_image_node(node, inputs, ctx)
    if ntype in LOCAL_NODE_TYPES:
        return exec_local_node(node, inputs, ctx)
    # ComfyUI 式核心节点族 (能力对齐 ComfyUI 最新版本): checkpoint/clip/latent/
    # ksampler/vae/upscale/blend/mask/preview。统一委托 comfy_nodes 分发。
    from .comfy_nodes import COMFY_NODE_TYPES, exec_comfy_node

    if ntype in COMFY_NODE_TYPES:
        return exec_comfy_node(node, inputs, ctx)
    raise ValueError(f"未知节点类型: {ntype} (suite_exec_fn 不支持, fail-closed)")


def _exec_llm_call(node: FlowNode, inputs: dict[str, Any]) -> dict[str, Any]:
    """llm_call 节点: 经 ModelGateway 直调模型, 返回 {text, json, project_json, provider_id, model}。
    ``project_json`` 为结构化 json 输出 (供下游 codeanim 作为 project_json 输入), 无则 None。
    intent='video_gen' 且未显式给 json_schema 时, 自动注入 codeanim 的 project_json schema,
    让模型输出可直接喂给 codeanim (一句话→动画视频)。"""
    from ..runtime.gateway import ModelGateway

    p = node.params
    prompt = str(p.get("prompt") or inputs.get("prompt") or "")
    if not prompt:
        raise ValueError("llm_call 节点缺 prompt (fail-closed)")
    gw = ModelGateway()
    schema = p.get("json_schema") if isinstance(p.get("json_schema"), dict) else None
    if schema is None and p.get("intent") == "video_gen":
        schema = VIDEO_GEN_SCHEMA
    result = gw.generate(
        prompt,
        system_prompt=p.get("system_prompt") or inputs.get("system_prompt"),
        intent=p.get("intent"),
        provider_id=p.get("provider_id"),
        json_schema=schema,
        max_tokens=int(p["max_tokens"]) if p.get("max_tokens") else None,
        temperature=float(p["temperature"]) if p.get("temperature") is not None else None,
    )
    result["project_json"] = result.get("json")
    return result


def _coerce_project(value: Any) -> Optional[dict[str, Any]]:
    """从上游输出 / 节点参数中提取 project_json dict; 无法提取返回 None。

    上游若是 llm_call 输出 dict (含 project_json/json 键), 取其结构化字段;
    裸 dict 直接返回 (是否合法由 validate_project 裁决, 不在这里放宽)。
    """
    if isinstance(value, dict) and ("project_json" in value or "json" in value):
        value = value.get("project_json") or value.get("json")
    return value if isinstance(value, dict) else None


def _exec_codeanim(node: FlowNode, inputs: dict[str, Any],
                   ctx: dict[str, Any]) -> dict[str, Any]:
    """codeanim 节点: 调 code_anim_render 出单帧 (默认) 或整片。"""
    from . import code_anim_render as car

    p = node.params
    # 阶段 16: 用「端口是否被连边」而非「参数是否为空」决定输入来源。
    # GraphRunner 只为**已连边**的输入端口填充 inputs, 故键存在 ⟺ 上游已连边。
    # 这修掉了原实现的遮蔽 bug: codeanim 默认 params 自带非空 project_json,
    # 旧逻辑会让"已连边的上游输出"被节点默认项目静默覆盖。
    if "project_json" in inputs:
        pj = _coerce_project(inputs.get("project_json"))
        if pj is None:
            raise ValueError("codeanim 的 project_json 端口已连上游, 但上游未给出"
                             "可用的 project_json (fail-closed)")
    else:
        pj = _coerce_project(p.get("project_json"))
        if pj is None:
            raise ValueError("codeanim 节点缺 project_json (fail-closed)")
    err = car.validate_project(pj)
    if err:
        raise ValueError(f"codeanim project_json 非法: {err} (fail-closed)")
    mode = str(p.get("mode") or "frame")
    if mode == "render":
        workspace = (ctx.get("graph", None) and getattr(ctx["graph"], "workspace", None)) or None
        out = _codeanim_out_path(workspace or ".")
        fps = int(p.get("fps") or pj.get("fps") or 30)
        result = car.render_video(pj, out, fps=fps,
                                  workspace=workspace)
        # media_rel: 相对 workspace/media/ 的路径, 供前端拼 /api/media?path=
        media_rel = _media_rel(workspace or ".", out)
        return {"out_path": out, "media_rel": media_rel, **result}
    # 默认: 单帧
    t = float(p.get("t") or 0.0)
    img = car.draw_frame(pj, t)
    import base64
    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return {
        "width": img.width,
        "height": img.height,
        "t": t,
        "png_data_url": f"data:image/png;base64,{b64}",
    }


def _codeanim_out_path(workspace: str) -> str:
    import time as _t
    base = Path(workspace) / "media"
    base.mkdir(parents=True, exist_ok=True)
    return str(base / f"graph_{int(_t.time() * 1000)}.mp4")


# ---------------------------------------------------------------------------
# 扩散 / 音频 / 编码 节点 (ComfyUI 式媒体工作流核心)
# ---------------------------------------------------------------------------

def _workspace_of(ctx: dict[str, Any]) -> str:
    g = ctx.get("graph")
    return getattr(g, "workspace", None) or "."


def _media_out_path(workspace: str, suffix: str, prefix: str = "media") -> str:
    import time as _t
    base = Path(workspace) / "media"
    base.mkdir(parents=True, exist_ok=True)
    return str(base / f"{prefix}_{int(_t.time() * 1000)}{suffix}")


def _save_bytes(data: bytes, path: str) -> None:
    Path(path).write_bytes(data)


def _image_path_from(value: Any, workspace: str) -> str:
    """从上游输出 / 节点参数提取图片路径。

    支持: 上游 diffusion_image / media_save 返回的 dict (out_path/image/path),
    或直接的字符串路径。相对路径按 workspace 解析。
    """
    if isinstance(value, dict):
        value = value.get("out_path") or value.get("image") or value.get("path")
    if not isinstance(value, str) or not value.strip():
        return ""
    p = Path(value)
    if not p.is_absolute():
        p = Path(workspace) / value
    return str(p)


def _exec_diffusion_image(node: FlowNode, inputs: dict[str, Any],
                          ctx: dict[str, Any]) -> dict[str, Any]:
    """diffusion_image: 调 DiffusionClient.text_to_image, 落盘 PNG, 返回路径。"""
    from ..media.diffusion_client import DiffusionClient, detect_provider, IMAGE_MODELS

    p = node.params
    prompt = str(p.get("prompt") or inputs.get("prompt") or "")
    if not prompt:
        raise ValueError("diffusion_image 缺 prompt (fail-closed)")
    provider = str(p.get("provider") or "auto")
    prov = detect_provider(provider)
    if not prov:
        raise ValueError("diffusion_image: 未检测到 provider "
                         "(设置 TOGETHER_API_KEY / STABILITY_API_KEY / OPENAI_API_KEY)")
    model = str(p.get("model") or "")
    if not model:
        # 按 provider 取默认模型
        defaults = {
            "together": "black-forest-labs/FLUX.1-schnell",
            "stability": "stable-diffusion-xl-1024-v1-0",
            "openai": "gpt-image-1",
        }
        model = defaults.get(prov, "")
    # 支持 "model1,model2" 形式 (graph preset 可能列多个)
    model = model.split(",")[0].strip()

    api_key_env = {"together": "TOGETHER_API_KEY",
                   "stability": "STABILITY_API_KEY",
                   "openai": "OPENAI_API_KEY"}.get(prov, "")
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        raise ValueError(f"diffusion_image: 缺少 {api_key_env}")

    width = int(p.get("width") or 1024)
    height = int(p.get("height") or 1024)
    steps = int(p.get("steps") or 30)

    client = DiffusionClient()
    result = client.text_to_image(prov, model, prompt, width=width, height=height,
                                  steps=steps, api_key=api_key)
    if "error" in result:
        raise ValueError(f"diffusion_image 失败: {result['error']}")

    out = _media_out_path(_workspace_of(ctx), ".png", "diffusion_img")
    _save_bytes(result["data"], out)
    workspace = _workspace_of(ctx)
    return {"out_path": out, "image": out,
            "media_rel": _media_rel(workspace, out),
            "provider": prov, "model": model, "width": width, "height": height}


def _exec_diffusion_video(node: FlowNode, inputs: dict[str, Any],
                          ctx: dict[str, Any]) -> dict[str, Any]:
    """diffusion_video: T2V (无 image 输入) 或 I2V (有 image 输入)。"""
    from ..media.diffusion_client import DiffusionClient, detect_provider

    p = node.params
    prompt = str(p.get("prompt") or inputs.get("prompt") or "")
    workspace = _workspace_of(ctx)

    # image 输入可选: 上游 diffusion_image / media_save 都能接
    image_path = ""
    if "image" in inputs:
        image_path = _image_path_from(inputs.get("image"), workspace)
    elif p.get("image_path"):
        image_path = _image_path_from(p.get("image_path"), workspace)

    provider = str(p.get("provider") or "auto")
    prov = detect_provider(provider)
    if not prov:
        raise ValueError("diffusion_video: 未检测到 provider")
    model = str(p.get("model") or "")
    if not model:
        defaults_t2v = {"together": "Wan-AI/Wan2.2-T2V-A14B", "openai": "sora-2"}
        defaults_i2v = {"together": "Wan-AI/Wan2.2-I2V-A14B", "openai": "sora-2"}
        defaults = defaults_i2v if image_path else defaults_t2v
        model = defaults.get(prov, "")
    model = model.split(",")[0].strip()

    api_key_env = {"together": "TOGETHER_API_KEY",
                   "openai": "OPENAI_API_KEY"}.get(prov, "")
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        raise ValueError(f"diffusion_video: 缺少 {api_key_env}")

    duration = float(p.get("duration") or 5.0)
    aspect_ratio = str(p.get("aspect_ratio") or "16:9")

    client = DiffusionClient()
    if image_path:
        result = client.image_to_video(prov, model, image_path, prompt,
                                       duration=duration, aspect_ratio=aspect_ratio,
                                       api_key=api_key)
    else:
        if not prompt:
            raise ValueError("diffusion_video T2V 缺 prompt (fail-closed)")
        result = client.text_to_video(prov, model, prompt,
                                      duration=duration, aspect_ratio=aspect_ratio,
                                      api_key=api_key)
    if "error" in result:
        raise ValueError(f"diffusion_video 失败: {result['error']}")

    out = _media_out_path(workspace, ".mp4", "diffusion_vid")
    _save_bytes(result["data"], out)
    return {"out_path": out, "video": out,
            "media_rel": _media_rel(workspace, out),
            "provider": prov, "model": model,
            "mode": "i2v" if image_path else "t2v"}


def _exec_audio_tts(node: FlowNode, inputs: dict[str, Any],
                    ctx: dict[str, Any]) -> dict[str, Any]:
    """audio_tts: 调 narration_tts 生成 wav 音频。"""
    from .narration_tts import synthesize_narration

    p = node.params
    text = str(p.get("text") or inputs.get("text") or "")
    if not text:
        raise ValueError("audio_tts 缺 text (fail-closed)")
    voice = str(p.get("voice") or "")
    lang = str(p.get("lang") or "zh")
    engine = str(p.get("engine") or "auto")
    workspace = _workspace_of(ctx)
    out = _media_out_path(workspace, ".wav", "tts")
    try:
        result = synthesize_narration(text, out, voice=voice, lang=lang, engine=engine)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"audio_tts 失败: {exc}") from exc
    if isinstance(result, dict) and result.get("error"):
        raise ValueError(f"audio_tts: {result['error']}")
    return {"out_path": out, "audio": out, "duration": result.get("duration", 0),
            "engine": result.get("engine", ""),
            "media_rel": _media_rel(workspace, out),
            "text": text}


def _exec_audio_music(node: FlowNode, inputs: dict[str, Any],
                      ctx: dict[str, Any]) -> dict[str, Any]:
    """audio_music: 用 ffmpeg 合成简单和弦/环境音 (无外部 API)。"""
    from .code_anim_render import find_ffmpeg
    import subprocess

    p = node.params
    duration = float(p.get("duration") or 5.0)
    freq = int(p.get("freq") or 220)  # A3
    waveform = str(p.get("waveform") or "sine")  # sine/square/triangle
    volume = float(p.get("volume") or 0.3)
    workspace = _workspace_of(ctx)

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ValueError("audio_music: ffmpeg 不可用")

    out = _media_out_path(workspace, ".wav", "music")
    # ffmpeg 用 lavfi 的 sine/aevalsrc 生成音调
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi",
        "-i", f"{waveform}=frequency={freq}:duration={duration}",
        "-af", f"volume={volume}",
        "-c:a", "pcm_s16le",
        str(out),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg 合成失败: {proc.stderr.decode('utf-8', 'replace')[:300]}")
    except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
        raise ValueError(f"audio_music: {exc}") from exc

    return {"out_path": out, "audio": out,
            "media_rel": _media_rel(workspace, out),
            "duration": duration, "freq": freq, "waveform": waveform}


def _exec_video_encode(node: FlowNode, inputs: dict[str, Any],
                       ctx: dict[str, Any]) -> dict[str, Any]:
    """video_encode: 用 ffmpeg 把图像序列 + 可选音频编码成 mp4。

    接受: inputs.image (单张或列表) + inputs.audio (可选)
    """
    from .code_anim_render import find_ffmpeg
    import subprocess

    p = node.params
    fps = int(p.get("fps") or 30)
    duration = float(p.get("duration") or 5.0)
    workspace = _workspace_of(ctx)

    # 收集图像列表
    images: list[str] = []
    if "image" in inputs:
        val = inputs["image"]
        if isinstance(val, list):
            images = [_image_path_from(v, workspace) for v in val]
        else:
            images = [_image_path_from(val, workspace)]
    elif p.get("images"):
        imgs = p["images"]
        images = [_image_path_from(v, workspace) for v in (imgs if isinstance(imgs, list) else [imgs])]
    images = [im for im in images if im]
    if not images:
        raise ValueError("video_encode: 无图像输入 (fail-closed)")

    audio_path = ""
    if "audio" in inputs:
        audio_path = _image_path_from(inputs["audio"], workspace)

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ValueError("video_encode: ffmpeg 不可用")

    out = _media_out_path(workspace, ".mp4", "encode")

    # 单张图 → loop 视频; 多张图 → concat demuxer
    # concat 列表文件必须在 ffmpeg **读完它之后**才能删除 —— 之前把它在
    # subprocess.run 之前 unlink, ffmpeg 打开的是已被删除的路径, 多图路径
    # 必然失败 (fail-closed 报"编码失败"), 属真实缺陷。用 try/finally 保证
    # 无论成败都清理, 且不早于 ffmpeg 使用它。
    list_file: Optional[Path] = None
    if len(images) == 1:
        cmd = [
            ffmpeg, "-y",
            "-loop", "1", "-i", images[0],
            "-t", str(duration), "-r", str(fps),
        ]
    else:
        # 写 concat 列表
        list_file = Path(workspace) / "media" / f".concat_{int(time.time() * 1000)}.txt"
        with open(list_file, "w", encoding="utf-8") as fh:
            for im in images:
                fh.write(f"file '{im}'\n")
        cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file)]

    if audio_path:
        cmd += ["-i", audio_path, "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps), str(out)]

    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:300])
    except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
        raise ValueError(f"video_encode: {exc}") from exc
    finally:
        # ffmpeg 已结束, 此刻删除 concat 列表才安全 (无论成败)。
        if list_file is not None:
            try:
                list_file.unlink(missing_ok=True)
            except OSError:
                pass

    return {"out_path": out, "video": out,
            "media_rel": _media_rel(workspace, out),
            "fps": fps, "duration": duration, "images": len(images),
            "has_audio": bool(audio_path)}


def _exec_media_save(node: FlowNode, inputs: dict[str, Any],
                     ctx: dict[str, Any]) -> dict[str, Any]:
    """media_save: 把上游输出 (image/video/audio) 复制到 workspace 公开目录, 返回相对路径。

    端口 image / video / audio 任一接入均可; 上游若是 dict 含 out_path 直接复用。
    """
    workspace = _workspace_of(ctx)
    # 找到第一个非空的媒体端口
    for key in ("image", "video", "audio"):
        if key in inputs:
            val = inputs[key]
            if isinstance(val, dict) and val.get("out_path"):
                src = Path(val["out_path"])
            elif isinstance(val, str):
                src = Path(workspace) / val if not Path(val).is_absolute() else Path(val)
            else:
                continue
            if not src.is_file():
                raise ValueError(f"media_save: {key} 源文件不存在: {src}")
            # 已经在 workspace/media 下就直接返回
            media_base = (Path(workspace) / "media").resolve()
            try:
                rel = src.resolve().relative_to(media_base)
                return {"out_path": str(src), "path": str(rel).replace("\\", "/"),
                        "kind": key, "media_rel": str(rel).replace("\\", "/")}
            except (ValueError, OSError):
                pass
            # 复制到 media/
            dst_dir = Path(workspace) / "media"
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = dst_dir / src.name
            dst.write_bytes(src.read_bytes())
            return {"out_path": str(dst), "path": src.name, "kind": key,
                    "media_rel": src.name}
    raise ValueError("media_save: 无媒体输入 (image/video/audio 端口任一)")


def _media_rel(workspace: str, out_path: str) -> str:
    """把绝对输出路径映射为相对 workspace/media/ 的子路径 (供前端 /api/media)。"""
    try:
        base = (Path(workspace) / "media").resolve()
        target = Path(out_path).resolve()
        return str(target.relative_to(base))
    except (ValueError, OSError):
        return Path(out_path).name


# ---------------------------------------------------------------------------
# 执行封装
# ---------------------------------------------------------------------------

def build_runner(data: dict[str, Any], exec_fn: Optional[Callable[..., Any]] = None,
                 cache: Optional[dict[str, Any]] = None,
                 force: bool = False, workspace: Optional[str] = None,
                 progress_cb: Optional[Callable[[str, int, int], None]] = None,
                 progress_key: str = "") -> GraphRunner:
    """从序列化图数据构建 GraphRunner (默认用 suite_exec_fn)。"""
    fn = exec_fn or suite_exec_fn
    return _from_dict_with_cache(data, fn, cache, force, workspace=workspace,
                                 progress_cb=progress_cb, progress_key=progress_key)


def _from_dict_with_cache(data: dict[str, Any], exec_fn: Callable[..., Any],
                          cache: Optional[dict[str, Any]],
                          force: bool, workspace: Optional[str] = None,
                          progress_cb: Optional[Callable[[str, int, int], None]] = None,
                          progress_key: str = "") -> GraphRunner:
    """重建 runner (带持久化缓存注入)。"""
    g = DataFlowGraph(workspace=workspace)
    for n in data.get("nodes", []):
        # 兼容前端 id / 后端 node_id 两种序列化键
        nid = n.get("node_id") or n.get("id")
        if not nid:
            raise ValueError(f"节点缺 node_id/id (fail-closed): {n}")
        g.add_node(
            nid, n.get("ntype") or n.get("type"), n.get("params", {}),
            inputs=[(p["name"], p.get("ptype", "any")) for p in n.get("inputs", [])],
            outputs=[(p["name"], p.get("ptype", "any")) for p in n.get("outputs", [])],
        )
    for e in data.get("edges", []):
        g.connect(e["src_node"], e["src_port"], e["dst_node"], e["dst_port"])
    return GraphRunner(g, exec_fn, cache=cache if cache is not None else {},
                       force=force, progress_cb=progress_cb,
                       progress_key=progress_key)


def run_graph(data: dict[str, Any], *,
              exec_fn: Optional[Callable[..., Any]] = None,
              cache: Optional[dict[str, Any]] = None,
              force: bool = False, workspace: Optional[str] = None,
              targets: Optional[list[str]] = None,
              progress_cb: Optional[Callable[[str, int, int], None]] = None,
              progress_key: str = "") -> dict[str, Any]:
    """执行图并返回 {results, logs, nodes}。

    ``targets`` 非空时只跑目标节点及其全部上游 (ComfyUI "运行到此节点")。

    fail-closed 契约:
    * 拓扑含环 / 缺执行器 / targets 引用未知节点 → GraphRunner.run() 抛 ValueError。
    * 任一节点执行失败 → 此处聚合首个失败节点并抛 ValueError
      (避免"静默跳过"吞掉错误, 前端应显示而非假装成功)。
    """
    runner = build_runner(data, exec_fn=exec_fn, cache=cache, force=force,
                          workspace=workspace, progress_cb=progress_cb,
                          progress_key=progress_key)
    results = runner.run(targets=targets)
    # 聚合失败: 只要有一个节点 failed, 整图视为失败 (fail-closed)
    failed = [lg for lg in runner.logs if lg.status == "failed"]
    if failed:
        first = failed[0]
        raise ValueError(f"节点 {first.node_id} ({first.ntype}) 失败: "
                         f"{first.error or '未知错误'} (fail-closed)")
    return {
        "results": results,
        "logs": [lg.to_dict() for lg in runner.logs],
        "nodes": {nid: n.to_dict() for nid, n in runner.graph.nodes.items()},
    }


__all__ = [
    "GraphStore", "RunLog", "suite_exec_fn", "build_runner", "run_graph",
    "GRAPHS_SUBDIR", "RUNS_SUBDIR",
]
