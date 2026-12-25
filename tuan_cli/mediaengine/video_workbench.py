"""自研原生视频工作台: 声明式编辑链 → 真建图 → 真执行 → 真核验。

定位 (与套壳划清界限):
  * 本模块**只调用自研 mediaengine** 的节点族 / 图引擎 / 容器 / 画布 / 能力矩阵,
    不启动 ComfyUI 进程、不监听 8188、不 import 任何外部节点引擎、不转发 /prompt。
  * 视频生成/编辑链的每一步都是 ``NodeInstance`` + ``NodeInstance.link`` 组成的
    自研 DAG, 由 ``MediaEngine.submit()`` 在本进程内真执行, 产物是真落盘文件。
  * ``run_edit_chain()`` 返回的每个资产都现场重算 sha256、真解析容器头,
    不是"报个成功就算数"。

对齐 ComfyUI 最新版本视频工作流的六个能力面 (见 VIDEO_FACES), 每项有可核验
实现位置; 需真实权重/编码器的面在 capability_matrix() 里如实登记为 slot,
不靠改字符串刷成 aligned。

诚实边界:
  * 帧内容由自研确定性像素/数学算子生成, 不是训练权重推理出的画面;
  * AVI/Y4M 是未压缩帧容器, 10-bit HEVC/HLG 压缩流仍是 slot;
  * 外部权重 / GPU 显存调度 / 商业模型生态不在自研范围。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import canvas, container
from .capability import capability_matrix
from .engine import MediaEngine
from .graph import validate_workflow
from .templates import BUILTIN_TEMPLATES
from .types import NodeInstance, Workflow

__all__ = [
    "EditSpec", "VIDEO_FACES", "build_edit_workflow", "run_edit_chain",
    "rewind_edit_chain", "workbench_status", "export_canvas", "verify_assets",
]

L = NodeInstance.link

#: 六个能力面: (面, [(条目, 自研实现位置)...])。机器可核验, 不手写百分比。
VIDEO_FACES: Dict[str, List[Tuple[str, str]]] = {
    "generate": [
        ("empty_video_latent (宽/高/帧数/seed)", "nodes.py:empty_video_latent"),
        ("image_to_video_latent / video_sampler", "nodes.py:video_sampler"),
        ("clip_text_encode 条件 + CFG", "nodes.py:clip_text_encode"),
        ("Karras/normal/exponential sigma 调度", "diffusion.py:sigma_schedule"),
        ("模型/prefetch/prompt cache/逐节点精度", "engine.py:MediaEngine"),
    ],
    "transform": [
        ("video_trim / video_concat", "nodes.py:video_trim"),
        ("video_speed / video_reverse / video_pingpong", "nodes.py:video_speed"),
        ("video_fps 重定时", "nodes.py:video_fps"),
        ("video_load 载入已有片段", "nodes.py:video_load"),
        ("编辑链真接线: trim / reverse / fps / concat", "video_workbench.py:build_edit_workflow"),
        ("reuse_manifest 二次编辑 (逐帧精确重建)", "video_workbench.py:build_edit_workflow"),
        ("真容器回读 AVI/Y4M/清单 → 再剪辑", "container.py:load_video_container"),
    ],
    "enhance": [
        ("frame_interpolate 帧插值", "nodes.py:frame_interpolate"),
        ("video_deflicker 时间一致性去闪烁", "nodes.py:video_deflicker"),
        ("image_upscale / tiled_vae_decode", "nodes.py:tiled_vae_decode"),
        ("HDR 元数据 sidecar", "hdr.py"),
    ],
    "output": [
        ("create_video / save_video / video_gif", "nodes.py:create_video"),
        ("真 AVI (RGB DIB) 与真 Y4M 写出", "container.py:write_avi"),
        ("AVI 双流 mux + 音视频同步逐块对账", "container.py:encode_avi_av"),
        ("容器头与帧数解析校验", "container.py:validate_avi"),
    ],
    "orchestration": [
        ("DAG 提交期 node_errors / 拓扑排序", "graph.py:validate_workflow"),
        ("节点级缓存与部分重执行", "engine.py:MediaEngine._run"),
        ("多工作流并发 / 协作式中断", "engine.py:MediaEngine.submit"),
        ("事件流 / 队列 / 历史 / 工作流 diff", "engine.py:MediaEngine.events"),
        ("ONNX 风格算子图真执行", "ops.py:OperatorGraph"),
    ],
    "interop": [
        ("9 个内建工作流模板 + 导入导出", "templates.py:BUILTIN_TEMPLATES"),
        ("自研可编辑节点图画布 (离线 HTML)", "canvas.py:render_canvas"),
        ("Web cfData 画布 → 引擎 prompt 真转换", "web_bridge.py"),
        ("server.py /api/mediaengine/* 端点", "api.py:MediaEngineAPI"),
        ("CLI 一等视频工作台", "cli/cmd_video.py"),
    ],
}


@dataclass
class EditSpec:
    """一份声明式视频编辑规格。

    seed / prompt / 几何 / 插值 / 去闪烁 / 回环 / 变速 / fps 真实参与帧内容或
    帧数, 改一个产物 sha256 就变。``steps`` / ``cfg`` 按节点语义真传给后端,
    但内置参考后端不做权重推理、不消费这两个量, 因此不改变帧内容 —— 这条
    如实登记在 ``workbench_status()["workbench_caveats"]``, 不冒充画质参数。
    """
    width: int = 96
    height: int = 64
    length: int = 6
    seed: int = 7
    steps: int = 4
    cfg: float = 7.5
    fps: float = 8.0
    prompt: str = "循环镜头"
    interpolate: int = 2
    deflicker: float = 0.3
    pingpong: bool = True
    speed: float = 1.25
    output_fps: float = 16.0
    filename_prefix: str = "tuan-edit"
    emit_container: bool = True
    # ---- 非线性编辑 (默认全关, 不改变既有 DAG 形状) ----
    reuse_manifest: str = ""        # 载入既有 save_video 的 .json 清单, 跳过生成段
    reuse_container: str = ""       # 载入自研 .avi / .y4m / .container.json, 真解码回帧
    concat_manifest: str = ""       # 再载入一段拼接到尾部 (要求同尺寸)
    trim_start: int = 0
    trim_end: int = 0               # 0 = 到末尾
    reverse: bool = False
    retime_fps: float = 0.0         # 0 = 不重定时

    def __post_init__(self) -> None:
        for k in ("width", "height", "length", "steps", "interpolate"):
            v = int(getattr(self, k))
            if v < 1:
                raise ValueError(f"{k} 必须 >= 1")
        if self.width > 2048 or self.height > 2048 or self.length > 240:
            raise ValueError("超出自研后端上限 (max_side=2048 / max_frames=240)")
        for k in ("speed", "fps", "output_fps"):
            if float(getattr(self, k)) <= 0:
                raise ValueError("%s 必须 > 0" % k)
        if self.interpolate > 8:
            raise ValueError("插值倍率上限 8")
        if self.trim_start < 0 or self.trim_end < 0:
            raise ValueError("trim 边界不能为负")
        if self.trim_end and self.trim_end <= self.trim_start:
            raise ValueError("trim_end 必须大于 trim_start")
        if self.retime_fps < 0:
            raise ValueError("retime_fps 不能为负")
        if self.reuse_manifest and self.reuse_container:
            raise ValueError("reuse_manifest 与 reuse_container 互斥")
        if self.concat_manifest and not (self.reuse_manifest or self.reuse_container):
            raise ValueError("concat_manifest 需配合 reuse_manifest / reuse_container 使用")

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "EditSpec":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        unknown = sorted(set(d) - known)
        if unknown:
            raise ValueError("未知规格字段: " + ", ".join(unknown))
        return cls(**d)


def build_edit_workflow(spec: EditSpec) -> Workflow:
    """把声明式规格真编成自研 DAG (不调用任何外部节点引擎)。

    标准链: clip 编码 → 空视频潜空间 → 视频采样 → 帧插值 → 去闪烁
            → [pingpong] → [变速] → GIF → 保存视频容器
    非线性编辑链 (``reuse_manifest`` 或任一 cut/retime 参数启用):
            video_load [+ video_load → video_concat] → video_trim
            → video_reverse → video_fps → 后续同上

    ``tail_is_video`` 显式跟踪端口类型: 新增 transform 节点吃 VIDEO,
    原始生成段尾部是 FRAMES, 两者不能靠猜编号混接。
    """
    wf = Workflow(client_id="video-workbench")
    wf.metadata["template"] = "video_workbench_edit"
    wf.metadata["spec"] = asdict(spec)
    n = wf.nodes
    tail = "6"
    tail_is_video = False

    if spec.reuse_manifest or spec.reuse_container:
        # 再编辑起点: PNG 帧清单或自研真容器 (AVI/Y4M/容器清单), 都真解码回帧
        src = spec.reuse_container or spec.reuse_manifest
        loader = "video_container_load" if spec.reuse_container else "video_load"
        n["1"] = NodeInstance("1", loader, {"path": src})
        tail, tail_is_video = "1", True
        wf.metadata["mode"] = ("nonlinear_container_reedit" if spec.reuse_container
                               else "nonlinear_reedit")
        if spec.concat_manifest:
            n["2"] = NodeInstance("2", "video_load", {"path": spec.concat_manifest})
            n["19"] = NodeInstance("19", "video_concat",
                                   {"video1": L("1"), "video2": L("2")})
            tail = "19"
    else:
        n["1"] = NodeInstance("1", "clip_text_encode", {"text": spec.prompt})
        n["2"] = NodeInstance("2", "checkpoint_loader_simple",
                              {"ckpt_name": "reference-video"})
        n["3"] = NodeInstance("3", "empty_video_latent",
                              {"width": spec.width, "height": spec.height,
                               "length": spec.length, "seed": spec.seed})
        n["4"] = NodeInstance("4", "video_sampler",
                              {"model": L("2"), "positive": L("1"), "video_latent": L("3"),
                               "seed": spec.seed, "steps": spec.steps, "cfg": spec.cfg,
                               "fps": spec.fps})
        n["5"] = NodeInstance("5", "frame_interpolate",
                              {"frames": L("4"), "factor": spec.interpolate})
        n["6"] = NodeInstance("6", "video_deflicker",
                              {"frames": L("5"), "strength": spec.deflicker})
        wf.metadata["mode"] = "generate"

    cuts = (bool(spec.trim_start or spec.trim_end) or spec.reverse
            or spec.retime_fps > 0)
    if cuts and not tail_is_video:
        n["20"] = NodeInstance("20", "create_video",
                               {"frames": L(tail), "fps": spec.fps})
        tail, tail_is_video = "20", True
    if spec.trim_start or spec.trim_end:
        n["21"] = NodeInstance("21", "video_trim",
                               {"video": L(tail), "start": spec.trim_start,
                                "end": spec.trim_end})
        tail = "21"
    if spec.reverse:
        n["22"] = NodeInstance("22", "video_reverse", {"video": L(tail)})
        tail = "22"
    if spec.retime_fps > 0:
        n["23"] = NodeInstance("23", "video_fps",
                               {"video": L(tail), "fps": spec.retime_fps})
        tail = "23"

    if spec.pingpong:
        if not tail_is_video:
            # pingpong 吃 VIDEO, 先把 FRAMES 收成片段再回环
            n["7"] = NodeInstance("7", "create_video",
                                  {"frames": L(tail), "fps": spec.fps})
            tail, tail_is_video = "7", True
        n["8"] = NodeInstance("8", "video_pingpong", {"video": L(tail)})
        tail = "8"
    if abs(spec.speed - 1.0) > 1e-9:
        n["9"] = NodeInstance("9", "video_speed",
                              {"video": L(tail), "factor": spec.speed})
        tail, tail_is_video = "9", True
    if not tail_is_video:
        n["10"] = NodeInstance("10", "create_video",
                               {"frames": L(tail), "fps": spec.output_fps})
        tail = "10"
    n["11"] = NodeInstance("11", "video_gif", {"video": L(tail)})
    n["12"] = NodeInstance("12", "save_video",
                           {"video": L(tail), "filename_prefix": spec.filename_prefix})
    if spec.emit_container:
        n["13"] = NodeInstance("13", "video_container_save",
                              {"video": L(tail), "filename_prefix": spec.filename_prefix,
                               "fps": spec.output_fps})
    return wf


def verify_assets(assets: List[Dict[str, Any]]) -> Dict[str, Any]:
    """现场重算 sha256 + 真解析容器头; 缺文件/哈希漂移/坏容器一律判红。"""
    out: Dict[str, Any] = {"verified": 0, "failed": [], "containers": []}
    for a in assets:
        p = Path(str(a.get("path", "")))
        if not p.is_file():
            out["failed"].append({"path": str(p), "reason": "missing"})
            continue
        raw = p.read_bytes()
        got = hashlib.sha256(raw).hexdigest()
        want = str(a.get("sha256", ""))
        if want and got != want:
            out["failed"].append({"path": str(p), "reason": "sha256_drift"})
            continue
        rec: Dict[str, Any] = {"path": str(p), "bytes": len(raw), "sha256": got}
        # 容器清单: 逐项真解析 AVI / Y4M 头并比对落盘 sha256
        if p.name.endswith(".container.json"):
            try:
                man = json.loads(raw.decode("utf-8"))
                checks: Dict[str, Any] = {}
                for fmt, key, validator in (
                        ("avi", "avi_sha256", container.validate_avi),
                        ("y4m", "y4m_sha256", container.validate_y4m)):
                    cp = Path(man[fmt]["path"])
                    if not cp.is_file():
                        raise ValueError(fmt + " 容器文件缺失")
                    got_c = hashlib.sha256(cp.read_bytes()).hexdigest()
                    want_c = man[fmt].get("sha256") or man.get(key, "")
                    if want_c and got_c != want_c:
                        raise ValueError(fmt + " sha256 漂移")
                    checks[fmt] = validator(cp)
                    out["containers"].append(checks[fmt])
                rec["manifest"] = {"frames": man["frames"], "fps": man["fps"],
                                   "checks": {k: {"frames": v.get("frames"),
                                                  "sha256": v.get("sha256")}
                                              for k, v in checks.items()}}
            except Exception as e:
                out["failed"].append({"path": str(p),
                                     "reason": "container_manifest_invalid:" + str(e)[:100]})
                continue
        suffix = p.suffix.lower()
        if suffix == ".avi":
            try:
                rec["avi"] = container.validate_avi(p)
                out["containers"].append(rec["avi"])
            except Exception as e:
                out["failed"].append({"path": str(p), "reason": "avi_invalid:" + str(e)[:80]})
                continue
        elif suffix in (".y4m", ".yuv4mpeg2"):
            try:
                rec["y4m"] = container.validate_y4m(p)
                out["containers"].append(rec["y4m"])
            except Exception as e:
                out["failed"].append({"path": str(p), "reason": "y4m_invalid:" + str(e)[:80]})
                continue
        out["verified"] += 1
    out["ok"] = not out["failed"]
    return out


def _snapshot_scope(workdir: Optional[str], snapshot_workspace: Optional[str]
                    ) -> Tuple[Any, str, Path]:
    """把产物目录映射到后悔药纳管根内的相对路径; 越界直接拒绝, 不假成功。"""
    from ..core.regret import RegretPill
    ws = Path(snapshot_workspace).resolve() if snapshot_workspace else Path.cwd().resolve()
    out = Path(workdir).resolve() if workdir else (ws / ".tuan" / "mediaengine")
    try:
        rel = out.relative_to(ws).as_posix()
    except ValueError as e:
        raise ValueError("产物目录不在后悔药纳管根内: %s" % out) from e
    if rel in ("", "."):
        raise ValueError("纳管根本身不可作为产物目录")
    return RegretPill(ws), rel, out


def run_edit_chain(spec: Optional[EditSpec] = None, *, workdir: Optional[str] = None,
                   timeout: float = 120.0, container_check: bool = True,
                   snapshot: bool = False,
                   snapshot_workspace: Optional[str] = None) -> Dict[str, Any]:
    """真提交、真等待、真核验。失败也返回结构化结果, 绝不假成功。

    ``snapshot=True`` 时接自研后悔药: 执行前对产物目录拍前像 (限定 paths,
    不遍历整个工作区), 执行后把它登记成一条带 provenance 的线性链记录;
    之后可用 ``rewind_edit_chain()`` 原子还原到执行前。
    """
    spec = spec or EditSpec()
    eng: Optional[MediaEngine] = None
    cp: Any = None
    pill: Any = None
    result: Dict[str, Any] = {"ok": False, "engine": "tuan-mediaengine",
                              "self_developed": True, "external_process": False,
                              "spec": asdict(spec), "snapshot": bool(snapshot)}
    try:
        wf = build_edit_workflow(spec)
        if snapshot:
            pill, rel, out_dir = _snapshot_scope(workdir, snapshot_workspace)
            # 目录先建: capture 才能走 is_dir 分支枚举已有产物, 而不是把整个
            # 目录记成一条空前像 (那样执行后新增的文件不会进 post, 撤不掉)。
            out_dir.mkdir(parents=True, exist_ok=True)
            cp = pill.capture("tuan video run (edit chain)",
                              provenance="video_workbench", turn_id="video_edit_chain",
                              paths=[rel])
            result["snapshot_scope"] = rel
            result["snapshot_checkpoint"] = cp.id
            result["snapshot_pre_files"] = len(cp.files)
        eng = MediaEngine(workdir=workdir) if workdir else MediaEngine()
        errors = validate_workflow(wf, eng.registry)
        result["node_errors"] = errors
        if errors:
            result["error"] = "workflow_validation_failed"
            return result
        result["node_count"] = len(wf.nodes)
        result["node_types"] = sorted({v.ntype for v in wf.nodes.values()})
        t0 = time.time()
        job = eng.submit(wf)
        result["prompt_id"] = job.id
        job.future.result(timeout=timeout)  # type: ignore[union-attr]
        result["status"] = job.status
        result["elapsed"] = round(time.time() - t0, 4)
        result["error"] = job.error
        result["events"] = [e.event for e in job.events]
        result["execution_events"] = len(job.events)
        result["executed"] = [e for e in result["events"] if e in ("executing", "execution_cached")]
        assets = list(job.result.get("assets", []))
        result["assets"] = assets
        result["cached_nodes"] = job.result.get("cached_nodes", [])
        if container_check:
            result["verification"] = verify_assets(assets)
        else:
            result["verification"] = {"skipped": True}
        if cp is not None and pill is not None:
            # 后悔药的 post 只遍历 cp.files, 所以把本次新落盘的产物逐文件
            # 登记为「命令前不存在」(空前像), 撤销时才会真删新增文件。
            for p in out_dir.rglob("*"):
                if not p.is_file() or p.is_symlink():
                    continue
                try:
                    r = p.resolve().relative_to(pill.workspace).as_posix()
                except ValueError:
                    continue
                if r not in cp.files:
                    cp.files[r] = ""
            rec = pill.commit(cp, result="edit_chain:" + str(job.status))
            result["snapshot_record"] = rec.get("id")
            result["snapshot_post_files"] = len(rec.get("post", {}))
            result["snapshot_new_files"] = sum(1 for k, v in rec.get("post", {}).items()
                                               if v and not rec.get("pre", {}).get(k))
        result["ok"] = (job.status == "done" and not job.error and bool(assets)
                        and result["verification"].get("ok", True))
        return result
    except Exception as e:
        result["error"] = "%s: %s" % (type(e).__name__, str(e)[:300])
        if snapshot and "snapshot_error" not in result:
            result["snapshot_error"] = result["error"]
        return result
    finally:
        if eng is not None:
            eng.shutdown(wait=True)


def rewind_edit_chain(*, snapshot_workspace: Optional[str] = None, n: int = 1,
                      force: bool = False) -> Dict[str, Any]:
    """把视频工作台这一来源的操作原子还原 (provenance 隔离, 不误撤别的命令)。

    只撤销 ``provenance=video_workbench`` 的记录; 漂移检测默认 fail-closed。
    """
    from ..core.regret import RegretError
    try:
        pill, rel, _ = _snapshot_scope(None, snapshot_workspace)
        out: dict[str, Any] = pill.undo(n, provenance="video_workbench", force=force)
        out["scope"] = rel
        out["status"] = pill.status()
        return out
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:300]),
                "note": "漂移检测默认 fail-closed; force=True 才覆盖" if
                        isinstance(e, RegretError) else ""}


def export_canvas(path: str) -> Dict[str, Any]:
    """导出离线自研可编辑节点图画布 (纯 stdlib HTML, 零网络请求)。"""
    out: Dict[str, Any] = dict(canvas.write_canvas(path))
    return out


def workbench_status() -> Dict[str, Any]:
    """工作台真值汇总: 所有数字现场读, 不硬编码。"""
    m = capability_matrix()
    faces = {k: len(v) for k, v in VIDEO_FACES.items()}
    slots = [it["item"] for items in m["layers"].values() for it in items
             if it["status"] == "slot"]
    eng = MediaEngine()
    try:
        node_types = len(eng.registry.catalog())
        backend = eng.backend.capabilities()
        workers = eng.queue_status()["max_workers"]
    finally:
        eng.shutdown()
    return {
        "engine": "tuan-mediaengine",
        "baseline": m["baseline"],
        "self_developed": True,
        "comfy_bridge": False,
        "external_process": False,
        "capability_counts": m["counts"],
        "capability_items": sum(len(v) for v in m["layers"].values()),
        "architecture_coverage_pct": m["architecture_coverage_pct"],
        "video_faces": faces,
        "video_face_items": sum(faces.values()),
        "node_types": node_types,
        "templates": len(BUILTIN_TEMPLATES),
        "max_workers": workers,
        "backend": backend,
        "open_slots": slots,
        "honest_caveats": m.get("honest_caveats", []),
        "workbench_caveats": [
            "steps / cfg 真传给后端, 参考后端不做权重推理故不改变帧内容",
            "帧内容由自研确定性像素算子生成, 不是训练权重推理出的画面",
            "AVI / Y4M 为未压缩帧容器, 10-bit HEVC/HLG 压缩流仍是 slot",
            "工作台不启动、不连接、不桥接任何 ComfyUI 进程或端口",
        ],
    }


def status_json() -> str:
    return json.dumps(workbench_status(), ensure_ascii=False, indent=2)
