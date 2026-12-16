"""Web 工作台 Comfy 全屏画布 ↔ 自研媒体引擎的桥接层 (真转换, 不伪造成功)。

接入方式:
  * Web 的 Comfy 画布用 LiteGraph 形状 (``nodes`` / ``links`` / ``widgets_values``)
    保存工作流, 现有 ``/api/graph/run`` 走 dataflow_graph 后端。
  * 本模块把同一份 cfData() 图**真转换**成自研引擎的 prompt 形状
    (``class_type`` + ``inputs``), 交给 ``MediaEngine.submit()`` 执行;
    节点类型通过显式别名表映射, 未映射的类型如实报错, 不静默丢弃。
  * ``MediaEngineWebBridge`` 是 server.py 端点背后的单一引擎实例 (懒加载、
    线程安全), 提供 status / object_info / ops / native / capabilities / submit /
    job / events / queue / history。

诚实边界: 这是**画布图形状到引擎 prompt 形状的转换 + 同一进程内执行**,
不启动 ComfyUI 进程、不监听 8188、不桥接任何外部节点引擎。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional

from . import ops
import pathlib
from .api import MediaEngineAPI
from .capability import capability_markdown
from .engine import MediaEngine
from .graph import validate_workflow
from .nodes import default_registry
from .types import Workflow, WorkflowError

#: Web Comfy CF_TYPES -> 自研引擎 class_type 的显式别名表。
#: 只登记引擎里真实存在的类型; 未登记的一律拒绝 (fail-closed), 不假执行。
CF_TO_ENGINE: Dict[str, str] = {
    # Comfy 管线 (画布同名或近义)
    "checkpoint_loader": "checkpoint_loader",
    "clip_text_encode": "clip_text_encode",
    "latent_empty": "empty_latent_image",
    "ksampler": "ksampler",
    "vae_decode": "vae_decode",
    "vae_encode": "vae_encode",
    "controlnet": "controlnet_loader",
    "upscale": "image_upscale",
    # 图像操作 / 输出
    "image_blend": "image_blend",
    "image_mask": "image_mask",
    "preview_image": "preview_image",
    "image_save": "save_image",
    # 视频编辑
    "video_load": "video_load",
    "video_concat": "video_concat",
    "video_trim": "video_trim",
    "video_speed": "video_speed",
    "video_reverse": "video_reverse",
    "video_pingpong": "video_pingpong",
    "video_fps": "video_fps",
    "video_gif": "video_gif",
    # 媒体生成 (画布语义 -> 自研合作节点 / 结构化节点)
    "diffusion_image": "api_text_to_image",
    "diffusion_video": "api_text_to_video",
    "audio_tts": "text_to_audio",
    "audio_music": "text_to_audio",
    "video_encode": "video_combine",
    "media_save": "save_video",
    "llm_call": "api_llm_text",
    "text": "string_literal",
    "identity": "string_primitive",
    "concat": "string_concat",
}

#: Web Comfy CF_TYPES 的 widget 键顺序 (从权威画布定义抽取, 与 widgets_values 对齐)。
CF_WIDGET_ORDER: Dict[str, List[str]] = {'text': ['content'], 'identity': [], 'concat': ['separator'], 'llm_call': ['prompt'], 'codeanim': ['mode', 'fps', 'project_json'], 'diffusion_image': ['prompt', 'width', 'height'], 'diffusion_video': ['prompt'], 'audio_tts': ['text'], 'audio_music': ['prompt'], 'video_encode': ['fps'], 'media_save': ['name'], 'checkpoint_loader': ['provider', 'model'], 'clip_text_encode': ['positive', 'negative'], 'latent_empty': ['width', 'height', 'batch'], 'ksampler': ['steps', 'cfg', 'seed'], 'vae_decode': [], 'vae_encode': [], 'controlnet': [], 'upscale': ['scale'], 'image_blend': ['alpha'], 'image_mask': [], 'preview_image': [], 'image_save': ['name'], 'video_load': ['path'], 'video_frames': ['fps'], 'video_concat': [], 'video_trim': ['start', 'end'], 'video_speed': ['factor'], 'video_reverse': [], 'video_pingpong': [], 'video_fps': ['fps'], 'video_gif': ['fps']}

#: 画布 widget 名 -> 引擎输入名的显式改名 (其余同名直传)。
CF_WIDGET_ALIAS: Dict[str, Dict[str, str]] = {
    "latent_empty": {"width": "width", "height": "height", "batch": "batch_size"},
    "diffusion_image": {"prompt": "prompt", "width": "size", "height": "size"},
    "diffusion_video": {"prompt": "prompt"},
    "audio_tts": {"text": "text"},
    "audio_music": {"prompt": "text"},
    "llm_call": {"prompt": "prompt"},
    "image_save": {"name": "filename_prefix"},
    "media_save": {"name": "filename_prefix"},
    "clip_text_encode": {"positive": "text", "negative": "negative"},
    "checkpoint_loader": {"model": "ckpt_name"},
    "text": {"content": "value"},
    "identity": {"content": "value"},
    "controlnet": {"model": "control_net_name"},
    "video_encode": {"fps": "fps"},
}


def cf_alias_map() -> Dict[str, Any]:
    """给前端的可核验映射表 (含引擎真实类型存在性检查)。"""
    reg = default_registry()
    known = {c["class_type"] for c in reg.catalog()}
    return {"mappings": dict(sorted(CF_TO_ENGINE.items())),
            "count": len(CF_TO_ENGINE),
            "unresolved": sorted(v for v in set(CF_TO_ENGINE.values()) if v not in known),
            "engine_types": len(known)}


def _links(data: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}
    for l in (data.get("links") or []):
        if isinstance(l, (list, tuple)) and len(l) >= 5:
            out[int(l[0])] = {"lid": int(l[0]), "src": str(l[1]),
                              "slot": int(l[2]), "dst": str(l[3]),
                              "dst_port": str(l[4])}
    return out


def comfy_data_to_prompt(data: Dict[str, Any]) -> Dict[str, Any]:
    """把 Web Comfy ``cfData()`` (dataflow_graph 形状) 真转换成引擎 prompt。

    形状: ``{nodes:[{node_id,ntype,params,inputs,outputs}],
    edges:[{src_node,src_port,dst_node,dst_port}]}``。
    连线转成 ``[src_node, output_slot]``; 输出槽位由源节点 outputs 顺序真求。
    """
    if not isinstance(data, dict):
        raise ValueError("工作流数据必须是对象")
    nodes = data.get("nodes") or []
    edges = data.get("edges") or []
    if not isinstance(nodes, list):
        raise ValueError("nodes 必须是数组")
    reg = default_registry()
    known = {c["class_type"] for c in reg.catalog()}
    catalog = {c["class_type"]: c for c in reg.catalog()}
    byid: Dict[str, Dict[str, Any]] = {str(n.get("node_id", "")): n
                                       for n in nodes if isinstance(n, dict)}
    eprompt: Dict[str, Any] = {}
    cprompt: Dict[str, Any] = {}
    mapped: Dict[str, str] = {}
    warnings: List[str] = []
    dropped: List[str] = []
    for nid, nd in byid.items():
        ctype = str(nd.get("ntype", ""))
        if ctype in known:
            # 引擎原生节点直通 (模板 -> 画布反向桥接用), 不做别名改名
            etype = ctype
        elif ctype in CF_TO_ENGINE:
            etype = CF_TO_ENGINE[ctype]
            if etype not in known:
                raise ValueError("别名 %s -> %s 不存在于引擎注册表" % (ctype, etype))
        else:
            raise ValueError("画布节点 #%s (%s) 未登记到自研引擎别名表" % (nid, ctype))
        mapped[nid] = etype
        spec_inputs = list((catalog[etype].get("inputs") or {}).keys())
        alias = CF_WIDGET_ALIAS.get(ctype, {})
        inp: Dict[str, Any] = {}
        params = nd.get("params") or {}
        if isinstance(params, dict):
            for k, v in params.items():
                target = alias.get(str(k), str(k))
                if target in spec_inputs and target not in inp:
                    inp[target] = v
                elif target not in spec_inputs and target not in dropped:
                    dropped.append(target)
        eprompt[nid] = {"class_type": etype, "inputs": inp, "mode": "normal"}
        cprompt[nid] = {"class_type": etype, **inp}
    for e in edges:
        if not isinstance(e, dict):
            continue
        dst, src = str(e.get("dst_node", "")), str(e.get("src_node", ""))
        if dst not in eprompt or src not in byid:
            warnings.append("悬空连线 %s -> %s 已忽略" % (src, dst))
            continue
        dst_node, src_node = byid[dst], byid[src]
        ctype = str(dst_node.get("ntype", ""))
        etype = eprompt[dst]["class_type"]
        spec_inputs = list((catalog[etype].get("inputs") or {}).keys())
        alias = CF_WIDGET_ALIAS.get(ctype, {}) if ctype in CF_TO_ENGINE else {}
        target = alias.get(str(e.get("dst_port", "")),
                           str(e.get("dst_port", "")))
        outs = [str(o.get("name", "")) if isinstance(o, dict) else str(o)
                for o in (src_node.get("outputs") or [])]
        sport = str(e.get("src_port", ""))
        slot = outs.index(sport) if sport in outs else 0
        if target in spec_inputs:
            eprompt[dst]["inputs"][target] = [src, slot]
            cprompt[dst][target] = [src, slot]
        elif target not in dropped:
            dropped.append(target)
    if not eprompt:
        raise ValueError("画布为空, 无可提交节点")
    if dropped:
        warnings.append("输入按引擎注册表收敛, 未采用: " + ", ".join(sorted(set(dropped))))
    return {"prompt": {"prompt": eprompt, "client_id": "comfy-web"},
            "comfy_prompt": cprompt, "warnings": warnings, "mapped": mapped,
            "links_used": len(edges), "engine_types": len(known)}


def litegraph_to_prompt(data: Dict[str, Any]) -> Dict[str, Any]:
    """把 Web Comfy 的 cfData() 真转换成引擎 ``Workflow.to_dict()`` 形状。

    返回 ``{"prompt": {"prompt": {nid:{class_type,inputs}}}, "comfy_prompt": ..., 
    "warnings": [...], "mapped": {...}}``; 未映射节点抛 ValueError (列出具体节点)。
    """
    if not isinstance(data, dict):
        raise ValueError("工作流数据必须是对象")
    if "edges" in data:
        return comfy_data_to_prompt(data)
    nodes = data.get("nodes") or []
    if not isinstance(nodes, list):
        raise ValueError("nodes 必须是数组")
    lk = _links(data)
    reg = default_registry()
    known = {c["class_type"] for c in reg.catalog()}
    catalog = {c["class_type"]: c for c in reg.catalog()}
    eprompt: Dict[str, Any] = {}
    cprompt: Dict[str, Any] = {}
    mapped: Dict[str, str] = {}
    warnings: List[str] = []
    dropped: List[str] = []
    for nd in nodes:
        if not isinstance(nd, dict):
            continue
        nid = str(nd.get("id", ""))
        ctype = str(nd.get("type", ""))
        if ctype not in CF_TO_ENGINE:
            raise ValueError("画布节点 #%s (%s) 未登记到自研引擎别名表" % (nid, ctype))
        etype = CF_TO_ENGINE[ctype]
        if etype not in known:
            raise ValueError("别名 %s -> %s 不存在于引擎注册表" % (ctype, etype))
        mapped[nid] = etype
        spec = catalog[etype]
        spec_inputs = list((spec.get("inputs") or {}).keys())
        widgets = list(nd.get("widgets_values") or [])
        keys = CF_WIDGET_ORDER.get(ctype, [])
        vals = {k: widgets[i] for i, k in enumerate(keys) if i < len(widgets)}
        alias = CF_WIDGET_ALIAS.get(ctype, {})
        inp: Dict[str, Any] = {}
        for k, v in vals.items():
            target = alias.get(k, k)
            if target in spec_inputs and target not in inp:
                inp[target] = v
            elif target not in spec_inputs and target not in dropped:
                dropped.append(target)
        for port in (nd.get("inputs") or []):
            if not isinstance(port, dict):
                continue
            name = str(port.get("name", ""))
            lid = port.get("link")
            l = lk.get(int(lid)) if lid is not None and str(lid).lstrip("-").isdigit() else None
            if l is None:
                continue
            target = alias.get(name, name)
            if target in spec_inputs:
                inp[target] = [l["src"], l["slot"]]
            elif target not in dropped:
                dropped.append(target)
        eprompt[nid] = {"class_type": etype, "inputs": inp,
                        "mode": str(nd.get("mode") or 0) and "normal"}
        cprompt[nid] = {"class_type": etype, **inp}
    if not eprompt:
        raise ValueError("画布为空, 无可提交节点")
    if dropped:
        warnings.append("输入按引擎注册表收敛, 未采用: " + ", ".join(sorted(set(dropped))))
    return {"prompt": {"prompt": eprompt, "client_id": "comfy-web"},
            "comfy_prompt": cprompt, "warnings": warnings, "mapped": mapped,
            "links_used": len(lk), "engine_types": len(known)}


class MediaEngineWebBridge:
    """server.py 端点背后的单一自研引擎实例 (懒加载, 线程安全)。"""
    def __init__(self, *, workdir: Optional[str] = None,
                 max_workers: int = 2) -> None:
        self._workdir = workdir
        self._max_workers = max_workers
        self._engine: Optional[MediaEngine] = None
        self._api: Optional[MediaEngineAPI] = None
        self._lock = threading.RLock()
        self.submits = 0
        self.started_at = time.time()
        self._last: Dict[str, Dict[str, Any]] = {}

    def _ensure(self) -> MediaEngineAPI:
        with self._lock:
            if self._api is None:
                e = MediaEngine(workdir=self._workdir, max_workers=self._max_workers)
                self._engine = e
                self._api = MediaEngineAPI(e)
            return self._api

    @property
    def engine(self) -> MediaEngine:
        self._ensure()
        assert self._engine is not None
        return self._engine

    def status(self) -> Dict[str, Any]:
        a = self._ensure()
        return {"ok": True, "engine": "tuan-mediaengine",
                "self_developed": True, "comfy_bridge": False,
                "external_process": False,
                "node_types": len(self.engine.registry.catalog()),
                "operators": len(ops.OP_REGISTRY),
                "routes": len(__import__(
                    "tuan_cli.mediaengine.protocol", fromlist=["MediaEngineProtocol"])
                    .MediaEngineProtocol().routes()),
                "aliases": cf_alias_map()["count"],
                "onnx_proto": True, "av_sync": True, "showcase": True,
                "template_bridge": True, "onnx_coverage": True,
                "submits": self.submits,
                "features": a.features(),
                "backend": self.engine.backend.capabilities()}

    def object_info(self) -> Dict[str, Any]:
        c = self.engine.registry.catalog()
        return {"ok": True, "node_types": len(c), "catalog": c,
                "categories": sorted({x["category"] for x in c})}

    def ops(self) -> Dict[str, Any]:
        return {"ok": True, "operators": len(ops.OP_REGISTRY),
                "families": ops.op_families(), "catalog": ops.op_catalog(),
                "demo_graph": ops.demo_graph()}

    def native(self) -> Dict[str, Any]:
        r = self.engine.models.native
        return {"ok": True, "backends": r.list(), "stats": r.stats(),
                "contracts": r.check_all()}

    def capabilities(self) -> Dict[str, Any]:
        return {"ok": True, "markdown": capability_markdown(),
                "alias_map": cf_alias_map()}

    def mux(self) -> Dict[str, Any]:
        return {"ok": True, "formats": ["AVI/DIB + PCM16 双流", "YUV4MPEG2 I420", "WAV"],
                "audio_track": "true mux (strh auds + WAVEFORMATEX + 01wb + idx1)"}

    def submit(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """接收 ``{prompt:...}`` 或 Comfy ``{data: cfData()}``, 真提交。"""
        if not isinstance(payload, dict):
            raise ValueError("请求体必须是对象")
        if "data" in payload:
            conv = litegraph_to_prompt(payload["data"])
            raw = conv["prompt"]
            source = "comfy-litegraph"
        else:
            raw = payload if "prompt" in payload else {"prompt": payload}
            conv = {"mapped": {}, "warnings": [], "links_used": 0}
            source = "prompt"
        try:
            wf = Workflow.from_dict(raw)
        except (WorkflowError, ValueError, TypeError) as e:
            raise ValueError("工作流解析失败: %s" % e)
        errs = validate_workflow(wf, self.engine.registry)
        if errs:
            raise ValueError("工作流校验失败: %r" % errs)
        job = self.engine.submit(wf)
        with self._lock:
            self.submits += 1
            self._last[job.id] = payload
        return {"ok": True, "prompt_id": job.id, "number": job.number,
                "source": source, "mapped": conv["mapped"],
                "warnings": conv["warnings"],
                "nodes": len(wf.nodes), "node_errors": {}}

    def job(self, prompt_id: str) -> Dict[str, Any]:
        j = self.engine.get(prompt_id)
        if j is None:
            return {"ok": False, "error": "job not found"}
        return {"ok": True, "job": j.to_dict()}

    def events(self, prompt_id: str = "") -> Dict[str, Any]:
        return {"ok": True, "events": self._ensure().events(prompt_id or None)}

    def queue(self) -> Dict[str, Any]:
        return {"ok": True, **self.engine.queue_status(),
                "stats": self.engine.stats()}

    def history(self) -> Dict[str, Any]:
        return {"ok": True, "history": self._ensure().history()}

    def ops_graph(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        return {"ok": True, **ops.OperatorGraph(doc or ops.demo_graph()).run()}

    def interrupt(self, prompt_id: str = "") -> Dict[str, Any]:
        n = self.engine.interrupt(prompt_id or None)
        return {"ok": True, "interrupted": n,
                "events": self._ensure().events(prompt_id or None)[-8:]}

    def rerun(self, prompt_id: str = "") -> Dict[str, Any]:
        with self._lock:
            payload = self._last.get(prompt_id) if prompt_id else (
                next(reversed(self._last), None) if self._last else None)
        if payload is None:
            raise ValueError("没有可重跑的提交记录")
        return self.submit(payload)

    def assets(self, prompt_id: str = "") -> Dict[str, Any]:
        j = self.engine.get(prompt_id) if prompt_id else None
        if j is None:
            return {"ok": True, "assets": [], "prompt_id": prompt_id}
        r = j.result or {}
        out = []
        for a in (r.get("assets") or []):
            if isinstance(a, dict):
                out.append({"path": a.get("path", ""), "kind": a.get("kind", ""),
                            "sha256": a.get("sha256", ""),
                            "preview": "/api/media?path=" + str(a.get("path", ""))})
        return {"ok": True, "prompt_id": prompt_id, "status": j.status,
                "assets": out, "nodes": len(j.wf.nodes)}

    def onnx_selfcheck(self) -> Dict[str, Any]:
        """真生成一份 .onnx 二进制 → 真解析 → 真跑, 作为接入能力证明。"""
        import tempfile
        from .onnx_proto import parse_onnx, run_onnx, write_tiny_onnx
        with tempfile.TemporaryDirectory() as d:
            path = write_tiny_onnx(pathlib.Path(d) / "t.onnx")
            raw = pathlib.Path(path).read_bytes()
        doc = parse_onnx(raw)
        r = run_onnx(raw)
        return {"ok": True, "bytes": len(raw), "ir_version": doc["ir_version"],
                "producer": doc["producer"], "graph": doc["graph"]["name"],
                "opsets": doc["opsets"], "initializers": len(doc["graph"]["initializers"]),
                "nodes": len(doc["graph"]["nodes"]), "validation": r["nodes_executed"],
                "outputs": r["outputs"], "signature": r["signature"],
                "note": "自研 protobuf 子集解析 + 自研 CPU 算子图执行, 非 onnxruntime"}

    def templates(self) -> Dict[str, Any]:
        from .template_bridge import template_catalog
        return template_catalog()

    def template(self, name: str) -> Dict[str, Any]:
        from .template_bridge import template_to_cfdata
        return {"ok": True, **template_to_cfdata(name)}

    def onnx_coverage(self) -> Dict[str, Any]:
        from .onnx_proto import onnx_coverage
        return onnx_coverage()

    def describe(self) -> Dict[str, Any]:
        return {"ok": True, "submits": self.submits,
                "uptime": round(time.time() - self.started_at, 2),
                "workdir": str(self.engine.workdir)}


_BRIDGE: Optional[MediaEngineWebBridge] = None
_BRIDGE_LOCK = threading.RLock()


def get_bridge() -> MediaEngineWebBridge:
    """进程内单例 (server.py 与测试共用)。"""
    global _BRIDGE
    with _BRIDGE_LOCK:
        if _BRIDGE is None:
            _BRIDGE = MediaEngineWebBridge()
        return _BRIDGE
