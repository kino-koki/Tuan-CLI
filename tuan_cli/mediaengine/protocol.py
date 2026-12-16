"""自研引擎的完整服务协议面 (HTTP/WS 形状, 无 ComfyUI 进程/端口依赖)。

路由形状对齐通用节点图服务的常见端点, 便于现有前端与自动化脚本复用;
**实现完全自有**: 不连接 /ws 外部引擎、不监听 8188、不做桥接。

覆盖:
  GET  /features /object_info /models /models/{folder} /embeddings /extensions
       /workflow_templates /users /queue /history /history/{id} /events /view
  POST /prompt /interrupt /upload/image /upload/mask /userdata/{file}
       /queue/batch /workflow/diff /workflow/validate /template/{name}/submit
  DEL  /userdata/{file}
  WS   /ws  -> ``ws_frames()`` 输出离线帧序列 (事件名/字段与执行事件一致)

队列批量操作对齐前端「一次暂停/清空/重跑一组任务」: clear_pending / interrupt_all /
rerun / clear_history; 全部只操作本引擎自己的 Job 表。
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from .api import MediaEngineAPI
from .graph import validate_workflow
from .templates import TemplateLibrary, expand_subgraphs, export_workflow, import_workflow
from .extensions import ExtensionManager
from .viz import write_showreel
from .canvas import canvas_catalog, render_canvas, write_canvas
from .ops import (OP_REGISTRY, OperatorGraph, demo_graph, op_catalog, op_families)
from .onnx_proto import (run_onnx, onnx_coverage)
from pathlib import Path
from .types import BackendError, Workflow, WorkflowError


class EngineResponse(Exception):
    """协议层错误 (携带 HTTP 状态码)。"""
    def __init__(self, status: int, payload: Dict[str, Any]) -> None:
        super().__init__(str(payload))
        self.status, self.payload = status, payload


class MediaEngineProtocol:
    """把 MediaEngineAPI 包装成可路由的服务对象。"""
    def __init__(self, api: Optional[MediaEngineAPI] = None,
                 templates: Optional[TemplateLibrary] = None) -> None:
        self.api = api or MediaEngineAPI()
        self.templates = templates or TemplateLibrary()
        self.engine = self.api.engine
        self._userdata: Dict[str, bytes] = {}
        self._uploads: Dict[str, Dict[str, Any]] = {}
        self.extensions = ExtensionManager(
            registry=self.engine.registry, templates=self.templates,
            partners=self.engine.models.partners)
        self._extensions = [{"name": "tuan-mediaengine",
                             "web_directory": "mediaengine/web",
                             "version": "1.0"}]

    # ------------------------------------------------------------ 路由

    def dispatch(self, method: str, path: str, *, body: Optional[Dict[str, Any]] = None,
                 query: Optional[Dict[str, str]] = None) -> Tuple[int, Dict[str, Any]]:
        m = method.upper()
        q = query or {}
        b = body or {}
        try:
            if m == "GET":
                return 200, self._get(path, q)
            if m == "POST":
                return 200, self._post(path, b, q)
            if m == "DELETE":
                return 200, self._delete(path)
            return 405, {"error": "不支持的方法: " + m}
        except EngineResponse as e:
            return e.status, e.payload
        except (BackendError, WorkflowError, ValueError, KeyError, OSError) as e:
            return 400, {"error": "%s: %s" % (type(e).__name__, e)}

    def _get(self, path: str, q: Dict[str, str]) -> Dict[str, Any]:
        if path == "/features":
            return {**self.api.features(), "templates": len(self.templates.names()),
                    "node_types": len(self.engine.registry.catalog()),
                    "engine_version": "1.0"}
        if path == "/object_info":
            return {"nodes": {c["class_type"]: c for c in self.api.object_info()}}
        if path == "/models":
            return {"folders": self.model_folders()}
        if path.startswith("/models/"):
            folder = path[len("/models/"):]
            if folder not in self.model_folders():
                raise EngineResponse(404, {"error": "未知模型目录"})
            return {"folder": folder, "models": self.api.models(kind=folder)}
        if path == "/embeddings":
            return {"embeddings": []}
        if path == "/extensions":
            return {"extensions": self._extensions + self.extensions.list(),
                    "stats": self.extensions.stats(),
                    "self_check": self.extensions.self_check()}
        if path == "/stats":
            return {**self.engine.stats(), "routes": len(self.routes()),
                    "templates": len(self.templates.names()),
                    "extensions": self.extensions.stats()}
        if path == "/partners":
            return {"backends": self.engine.models.partners.list(),
                    "stats": self.engine.models.partners.stats()}
        if path == "/cache":
            return self.engine.cache.stats()
        if path == "/tensor":
            return {"node_types": [c["class_type"] for c in self.api.object_info()
                                   if c["category"] == "runtime"],
                    "weights": self.engine.models.weights.stats(),
                    "operators": ["matmul", "gelu", "layernorm", "linear",
                                  "conv2d", "scaled_dot_attention"]}
        if path == "/memory":
            return {"stats": {"device": "cpu-process-memory (not GPU VRAM)"},
                    "weights": self.engine.models.weights.stats(),
                    "execution_cache": self.engine.cache.stats()}
        if path == "/canvas":
            return {"type": "html", "catalog": len(canvas_catalog(self.engine.registry)),
                    "html": render_canvas(self.engine.registry)}
        if path == "/ops":
            return {"runtime": "tuan-mediaengine-ops", "operators": len(OP_REGISTRY),
                    "families": op_families(), "catalog": op_catalog(),
                    "demo_graph": demo_graph()}
        if path == "/native":
            reg = self.engine.models.native
            return {"backends": reg.list(), "stats": reg.stats(),
                    "contracts": reg.check_all(),
                    "contract_shape": ["load_manifest", "supported_ops", "run_graph",
                                       "device_info", "memory_budget", "unload"]}
        if path == "/mux":
            return {"formats": ["AVI/DIB + PCM16 双流", "YUV4MPEG2 I420", "WAV PCM16"],
                    "audio_track": "true mux (strh auds + WAVEFORMATEX + 01wb + idx1)",
                    "node_types": [c["class_type"] for c in self.api.object_info()
                                   if c["class_type"] in ("av_mux", "video_container_save")],
                    "note": "未压缩帧容器, 非 HEVC 压缩"}
        if path == "/onnx/coverage":
            return onnx_coverage()
        if path == "/showcase":
            from .showcase import SCENES, SCENE_SEC, _facts
            return {"html": "write_showcase()", "scenes": SCENES,
                    "seconds": len(SCENES) * SCENE_SEC,
                    "tokens": "Web 同源 (web_tokens.full_css)",
                    "facts": _facts()}
        if path == "/onnx":
            from .web_bridge import get_bridge
            return get_bridge().onnx_selfcheck()
        if path == "/web":
            from .web_bridge import cf_alias_map
            return {"tokens": "docs/preview/工作台_优化设计.html :root (同源)",
                    "workbench": "Comfy 全屏画布",
                    "server_endpoints": ["/api/mediaengine/status",
                                         "/api/mediaengine/submit",
                                         "/api/mediaengine/events"],
                    "alias_map": cf_alias_map(),
                    "canvas_html": "write_canvas()", "showreel_html": "write_showreel()"}
        if path == "/capabilities_md":
            from .capability import capability_markdown
            return {"type": "markdown", "text": capability_markdown()}
        if path == "/workflow_templates":
            return {"templates": self.templates.catalog(),
                    "mapping": {"tuan-mediaengine": self.templates.names()}}
        if path == "/users":
            return {"users": {"local": {"name": "local", "offline": True}}}
        if path == "/queue":
            return self.api.queue()
        if path == "/history":
            return self.api.history()
        if path.startswith("/history/"):
            return self.api.history(path[len("/history/"):])
        if path == "/events":
            return {"events": self.api.events(q.get("prompt_id") or None)}
        if path == "/ws":
            return {"type": "ws_frames", "frames": self.ws_frames(q.get("prompt_id") or None)}
        if path == "/view":
            return self.api.view(q.get("filename", ""))
        if path == "/status":
            return self.api.status()
        if path == "/capabilities":
            from .capability import capability_matrix
            return capability_matrix()
        raise EngineResponse(404, {"error": "未知路由: " + path})

    def _post(self, path: str, b: Dict[str, Any], q: Dict[str, str]) -> Dict[str, Any]:
        if path == "/prompt":
            return self.api.submit(b)
        if path == "/interrupt":
            return self.api.interrupt(b.get("prompt_id"))
        if path == "/upload/image" or path == "/upload/mask":
            name = str(b.get("name") or "upload")
            data = b.get("data") or ""
            rec = {"name": name, "type": "mask" if path.endswith("mask") else "input",
                   "subfolder": "", "size": len(data), "sha256": _sha_str(data),
                   "uploaded_at": time.time()}
            self._uploads[name] = rec
            return {"name": name, "type": rec["type"], "subfolder": "", **rec}
        if path.startswith("/userdata/"):
            name = path[len("/userdata/"):]
            self._userdata[name] = str(b.get("content", "")).encode("utf-8")
            return {"path": name, "size": len(self._userdata[name]), "written": True}
        if path == "/queue/batch":
            return self.queue_batch(b)
        if path == "/cache/save":
            return self.engine.save_cache()
        if path == "/visualize":
            pid = str(b.get("prompt_id") or "")
            j = self.engine.get(pid)
            if j is None:
                raise EngineResponse(404, {"error": "未知 prompt_id: " + pid})
            return write_showreel(self.engine.workdir / "visualize" / pid,
                                  j.wf, self.api.events(pid))
        if path == "/ops/onnx":
            src = str(b.get("path") or "")
            if src:
                return run_onnx(Path(src).read_bytes())
            from .web_bridge import get_bridge
            return get_bridge().onnx_selfcheck()
        if path == "/ops/graph":
            doc = b.get("graph") or demo_graph()
            return OperatorGraph(doc).run()
        if path == "/native/check":
            name = str(b.get("backend") or "")
            reg = self.engine.models.native
            backend = reg.get(name) if name else reg.current()
            if backend is None:
                raise EngineResponse(404, {"error": "未注册后端: " + name})
            return reg.contract.check(backend).to_dict()
        if path == "/canvas/export":
            out = write_canvas(self.engine.workdir / "canvas" / "index.html",
                               self.engine.registry)
            return {"path": out["path"], "bytes": out["bytes"],
                    "catalog": out["catalog"], "sha256": out["sha256"]}
        if path.startswith("/extensions/register"):
            return {"error": "扩展注册仅允许进程内 API", "status": "by-design"}
        if path == "/workflow/diff":
            return self.api.diff(b.get("a") or {}, b.get("b") or {})
        if path == "/workflow/validate":
            return self.validate(b)
        if path == "/workflow/export":
            wf = Workflow.from_dict(b)
            return export_workflow(wf, self.engine.registry)
        if path == "/workflow/import":
            wf = import_workflow(b)
            return {"prompt": wf.to_dict()["prompt"],
                    "errors": validate_workflow(wf, self.engine.registry)}
        if path.startswith("/template/") and path.endswith("/submit"):
            name = path[len("/template/"):-len("/submit")]
            wf = self.templates.get(name)
            wf = expand_subgraphs(wf, self.templates)
            return self.api.submit(wf.to_dict())
        raise EngineResponse(404, {"error": "未知路由: " + path})

    def _delete(self, path: str) -> Dict[str, Any]:
        if path.startswith("/userdata/"):
            name = path[len("/userdata/"):]
            had = name in self._userdata
            self._userdata.pop(name, None)
            return {"path": name, "deleted": had}
        raise EngineResponse(404, {"error": "未知路由: " + path})

    # ------------------------------------------------------------ 能力细节

    def model_folders(self) -> List[str]:
        return ["diffusion", "vae", "clip", "clip_vision", "upscale",
                "lora", "controlnet", "style_model"]

    def queue_batch(self, b: Dict[str, Any]) -> Dict[str, Any]:
        """批量队列操作; 只动本引擎 Job 表, 返回真实受影响数。"""
        op = str(b.get("op", ""))
        ids = [str(x) for x in (b.get("ids") or [])]
        if op == "interrupt_all":
            return {"op": op, "affected": self.engine.interrupt()}
        if op == "clear_pending":
            return {"op": op, "affected": self.engine.clear_pending()}
        if op == "clear_history":
            return {"op": op, "affected": self.engine.clear_history()}
        if op == "rerun":
            out: List[str] = []
            for pid in ids:
                j = self.engine.get(pid)
                if j is not None:
                    nw = Workflow.from_dict(j.wf.to_dict())
                    nw.prompt_id = ""
                    out.append(self.engine.submit(nw).id)
            return {"op": op, "submitted": out, "affected": len(out)}
        if op == "interrupt":
            n = sum(self.engine.interrupt(pid) for pid in ids)
            return {"op": op, "affected": n}
        raise EngineResponse(400, {"error": "未知批量操作: " + op})

    def validate(self, b: Dict[str, Any]) -> Dict[str, Any]:
        wf = Workflow.from_dict(b)
        errs = validate_workflow(wf, self.engine.registry)
        return {"valid": not errs, "node_errors": errs,
                "nodes": len(wf.nodes),
                "order": __import__("tuan_cli.mediaengine.graph", fromlist=["topological_order"])
                         .topological_order(wf)}

    def ws_frames(self, prompt_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """把 ExecutionEvent 序列化成 WebSocket 帧形状 {type, data}。"""
        out: List[Dict[str, Any]] = []
        for e in self.api.events(prompt_id):
            d = dict(e.get("data") or {})
            d["prompt_id"] = e.get("prompt_id", "")
            if "node" in e:
                d["node"] = e["node"]
            if "node_type" in e:
                d["node_type"] = e["node_type"]
            out.append({"type": e["event"], "data": d,
                        "timestamp": e.get("timestamp", 0)})
        return out

    def routes(self) -> List[Dict[str, str]]:
        return [
            {"method": "GET", "path": "/features"}, {"method": "GET", "path": "/object_info"},
            {"method": "GET", "path": "/models"}, {"method": "GET", "path": "/models/{folder}"},
            {"method": "GET", "path": "/embeddings"}, {"method": "GET", "path": "/extensions"},
            {"method": "GET", "path": "/workflow_templates"}, {"method": "GET", "path": "/users"},
            {"method": "GET", "path": "/queue"}, {"method": "GET", "path": "/history"},
            {"method": "GET", "path": "/history/{id}"}, {"method": "GET", "path": "/events"},
            {"method": "GET", "path": "/view"}, {"method": "GET", "path": "/ws"},
            {"method": "GET", "path": "/status"}, {"method": "GET", "path": "/capabilities"},
            {"method": "POST", "path": "/prompt"}, {"method": "POST", "path": "/interrupt"},
            {"method": "POST", "path": "/upload/image"}, {"method": "POST", "path": "/upload/mask"},
            {"method": "POST", "path": "/userdata/{file}"},
            {"method": "DELETE", "path": "/userdata/{file}"},
            {"method": "POST", "path": "/queue/batch"},
            {"method": "POST", "path": "/workflow/diff"},
            {"method": "POST", "path": "/workflow/validate"},
            {"method": "POST", "path": "/workflow/export"},
            {"method": "POST", "path": "/workflow/import"},
            {"method": "POST", "path": "/template/{name}/submit"},
            {"method": "GET", "path": "/stats"}, {"method": "GET", "path": "/partners"},
            {"method": "GET", "path": "/cache"}, {"method": "POST", "path": "/cache/save"},
            {"method": "POST", "path": "/visualize"},
            {"method": "GET", "path": "/tensor"}, {"method": "GET", "path": "/memory"},
            {"method": "GET", "path": "/canvas"}, {"method": "POST", "path": "/canvas/export"},
            {"method": "GET", "path": "/capabilities_md"},
            {"method": "GET", "path": "/ops"}, {"method": "POST", "path": "/ops/graph"},
            {"method": "GET", "path": "/native"}, {"method": "POST", "path": "/native/check"},
            {"method": "GET", "path": "/mux"}, {"method": "GET", "path": "/web"},
            {"method": "GET", "path": "/onnx"}, {"method": "POST", "path": "/ops/onnx"},
            {"method": "GET", "path": "/showcase"},
            {"method": "GET", "path": "/onnx/coverage"},
        ]


def _sha_str(s: str) -> str:
    import hashlib
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:16]
