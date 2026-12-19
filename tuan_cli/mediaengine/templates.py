"""自研工作流模板库 + 通用节点图 JSON 导入导出 + 子图展开。

对标 ComfyUI 的 ``/workflow_templates``、LiteGraph 工作流序列化格式、
子图 (definitions.subgraphs) 与蓝图模板管理能力; 全部为自研实现:
  * 导出形状与常见节点图 JSON 兼容 (nodes / links / last_node_id /
    last_link_id / groups / extra / widgets_values), 便于既有画布迁移,
    但不依赖 LiteGraph.js 或任何前端代码。
  * 模板是**真实可提交**的 Workflow, 不是文档字符串。
  * 子图展开在提交前完成, 展开后仍是普通 DAG, 由既有引擎执行。
"""
from __future__ import annotations

import copy
from typing import Any, Callable, Dict, List, Optional

from .types import NodeInstance, PortType, Workflow, WorkflowError


def _n(nid: str, ntype: str, **inputs: Any) -> NodeInstance:
    return NodeInstance(nid, ntype, inputs)


def L(src: str, slot: int = 0) -> List[Any]:
    """链接引用 (与 NodeInstance.link 一致)。"""
    return [src, slot]


# ---------------------------------------------------------------- 内置模板

def tpl_text_to_image() -> Workflow:
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "text_to_image"
    wf.nodes = {
        "1": _n("1", "checkpoint_loader", ckpt_name="reference-diffusion"),
        "2": _n("2", "clip_text_encode", clip=L("1", 1), text="暖纸上一个橄榄色陶罐"),
        "3": _n("3", "clip_text_encode", clip=L("1", 1), text="模糊, 低质量"),
        "4": _n("4", "empty_latent_image", width=512, height=512, seed=7),
        "5": _n("5", "ksampler", model=L("1"), positive=L("2"), negative=L("3"),
                latent_image=L("4"), seed=7, steps=20, cfg=7.0,
                sampler_name="euler", scheduler="normal"),
        "6": _n("6", "image_sharpen", image=L("5"), sharpen_radius=1,
                sigma=1.0, alpha=0.1),
        "7": _n("7", "save_image", images=L("6"), filename_prefix="t2i"),
    }
    return wf


def tpl_text_to_video() -> Workflow:
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "text_to_video"
    wf.nodes = {
        "1": _n("1", "unet_loader", unet_name="reference-video"),
        "2": _n("2", "clip_loader", clip_name="reference-video#clip"),
        "3": _n("3", "clip_text_encode", clip=L("2"), text="缓慢横移的橄榄林"),
        "4": _n("4", "empty_video_latent", width=640, height=360, length=16, seed=3),
        "5": _n("5", "video_sampler", model=L("1"), positive=L("3"),
                video_latent=L("4"), fps=8.0, steps=20, cfg=7.0),
        "6": _n("6", "video_deflicker", frames=L("5"), strength=0.25),
        "7": _n("7", "create_video", frames=L("6"), fps=8.0),
        "8": _n("8", "save_video", video=L("7"), filename_prefix="t2v"),
    }
    return wf


def tpl_image_to_video() -> Workflow:
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "image_to_video"
    wf.nodes = {
        "1": _n("1", "load_image", image="start.png"),
        "2": _n("2", "image_to_video_latent", image=L("1"), length=16, seed=5),
        "3": _n("3", "clip_text_encode", text="镜头缓慢推近"),
        "4": _n("4", "unet_loader", unet_name="reference-video"),
        "5": _n("5", "video_sampler", model=L("4"), positive=L("3"), video_latent=L("2"),
                start_image=L("1"), fps=8.0, steps=20, cfg=7.0),
        "6": _n("6", "frame_interpolate", frames=L("5"), factor=2),
        "7": _n("7", "create_video", frames=L("6"), fps=16.0),
        "8": _n("8", "save_video", video=L("7"), filename_prefix="i2v"),
    }
    return wf


def tpl_upscale_chain() -> Workflow:
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "upscale_chain"
    wf.nodes = {
        "1": _n("1", "load_image", image="input.png"),
        "2": _n("2", "image_scale_by", image=L("1"), scale_by=1.5),
        "3": _n("3", "image_sharpen", image=L("2"), sharpen_radius=1, sigma=1.0, alpha=0.1),
        "4": _n("4", "color_transfer", image=L("3"), reference=L("1"), method="wavelet"),
        "5": _n("5", "save_image", images=L("4"), filename_prefix="upscaled"),
    }
    return wf


def tpl_video_edit_chain() -> Workflow:
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "video_edit_chain"
    wf.nodes = {
        "1": _n("1", "checkpoint_loader_simple", ckpt_name="reference-video"),
        "2": _n("2", "empty_video_latent", width=320, height=192, length=8, seed=9),
        "3": _n("3", "video_sampler", video_latent=L("2"), positive="",
                model=L("1"), fps=8.0, steps=4),
        "4": _n("4", "frame_interpolate", frames=L("3"), factor=2),
        "5": _n("5", "video_deflicker", frames=L("4"), strength=0.3),
        "6": _n("6", "create_video", frames=L("5"), fps=16.0),
        "7": _n("7", "video_pingpong", video=L("6")),
        "8": _n("8", "video_speed", video=L("7"), factor=1.25),
        "9": _n("9", "video_gif", video=L("8")),
    }
    # 空的 conditioning 会走 node 默认值, 这里显式接一个编码节点
    wf.nodes["10"] = _n("10", "clip_text_encode", text="循环镜头")
    wf.nodes["3"].inputs["positive"] = L("10")
    return wf


def tpl_conditioning_stack() -> Workflow:
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "conditioning_stack"
    wf.nodes = {
        "1": _n("1", "clip_text_encode", text="暖纸质感, 橄榄绿"),
        "2": _n("2", "clip_text_encode", text="柔光, 发丝线"),
        "3": _n("3", "conditioning_combine", conditioning_1=L("1"), conditioning_2=L("2")),
        "4": _n("4", "conditioning_set_area", conditioning=L("3"),
                width=256, height=256, x=0, y=0, strength=0.8),
        "5": _n("5", "flux_guidance", conditioning=L("4"), guidance=3.5),
        "6": _n("6", "empty_latent_image", width=256, height=256, seed=1),
        "7": _n("7", "unet_loader", unet_name="reference-diffusion"),
        "8": _n("8", "ksampler", model=L("7"), positive=L("5"), latent_image=L("6"),
                steps=8, cfg=3.5, seed=1),
        "9": _n("9", "preview_image", images=L("8")),
    }
    return wf


def tpl_controlnet_like() -> Workflow:
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "controlnet_like"
    wf.nodes = {
        "1": _n("1", "load_image", image="guide.png"),
        "2": _n("2", "controlnet_loader", control_net_name="reference-controlnet"),
        "3": _n("3", "clip_text_encode", text="保持构图"),
        "4": _n("4", "controlnet_apply", conditioning=L("3"),
                control_net=L("2"), image=L("1"), strength=0.8),
        "5": _n("5", "empty_latent_image", width=256, height=256, seed=2),
        "6": _n("6", "unet_loader", unet_name="reference-diffusion"),
        "7": _n("7", "ksampler", model=L("6"), positive=L("4"), latent_image=L("5"),
                steps=8, cfg=7.0, seed=2),
        "8": _n("8", "save_image", images=L("7"), filename_prefix="guided"),
    }
    return wf


def tpl_quantized_sampling() -> Workflow:
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "quantized_sampling"
    wf.nodes = {
        "1": _n("1", "unet_loader", unet_name="reference-diffusion"),
        "2": _n("2", "fp8_quantize", model=L("1"), format="fp8", per_node="enable"),
        "3": _n("3", "attention_backend", model=L("2"),
                backend="sparse-vendor-agnostic"),
        "4": _n("4", "model_sampling_sd3", model=L("3"), shift=3.0),
        "5": _n("5", "basic_scheduler", model=L("4"), scheduler="karras",
                steps=20, denoise=1.0),
        "6": _n("6", "clip_text_encode", text="量化链路"),
        "7": _n("7", "empty_latent_image", width=256, height=256, seed=4),
        "8": _n("8", "sampler_euler", name="euler"),
        "9": _n("9", "sampler_custom", model=L("4"), positive=L("6"),
                negative=L("6"), sampler=L("8"), sigmas=L("5"),
                latent_image=L("7"), noise_seed=4, cfg=7.0),
        "10": _n("10", "save_image", images=L("9"), filename_prefix="quant"),
    }
    return wf


def tpl_subgraph_demo() -> Workflow:
    """子图输入/输出/实例化的结构化模板 (可提交, 输出结构化资产)。"""
    wf = Workflow(client_id="template")
    wf.metadata["template"] = "subgraph_demo"
    wf.nodes = {
        "1": _n("1", "subgraph_input", name="source", type="IMAGE"),
        "2": _n("2", "subgraph_output", subgraph=L("1"), name="out"),
        "3": _n("3", "subgraph_instance", definition=L("2"), name="pipeline"),
        "4": _n("4", "workflow_template_ref", name="text_to_video"),
    }
    return wf


BUILTIN_TEMPLATES: Dict[str, Callable[[], Workflow]] = {
    "text_to_image": tpl_text_to_image,
    "text_to_video": tpl_text_to_video,
    "image_to_video": tpl_image_to_video,
    "upscale_chain": tpl_upscale_chain,
    "video_edit_chain": tpl_video_edit_chain,
    "conditioning_stack": tpl_conditioning_stack,
    "controlnet_like": tpl_controlnet_like,
    "quantized_sampling": tpl_quantized_sampling,
    "subgraph_demo": tpl_subgraph_demo,
}


class TemplateLibrary:
    """工作流模板库 (内置 + 用户注册, 真实可提交)。"""
    def __init__(self) -> None:
        self._custom: Dict[str, Workflow] = {}

    def register(self, name: str, wf: Workflow) -> None:
        if not name or not isinstance(wf, Workflow):
            raise WorkflowError("模板名/工作流非法")
        wf.metadata.setdefault("template", name)
        self._custom[name] = wf

    def names(self) -> List[str]:
        return sorted(set(BUILTIN_TEMPLATES) | set(self._custom))

    def get(self, name: str) -> Workflow:
        if name in self._custom:
            return copy.deepcopy(self._custom[name])
        fn = BUILTIN_TEMPLATES.get(name)
        if fn is None:
            raise WorkflowError("未知工作流模板: " + name)
        return fn()

    def catalog(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for n in self.names():
            wf = self.get(n)
            out.append({"name": n, "nodes": len(wf.nodes),
                        "categories": sorted({x.ntype.split("_")[0] for x in wf.nodes.values()}),
                        "node_types": sorted({x.ntype for x in wf.nodes.values()}),
                        "source": "builtin" if n in BUILTIN_TEMPLATES else "custom"})
        return out

    def validate_all(self, registry: Any) -> Dict[str, List[str]]:
        from .graph import validate_workflow
        bad: Dict[str, List[str]] = {}
        for n in self.names():
            errs = validate_workflow(self.get(n), registry)
            if errs:
                bad[n] = ["%s: %s" % (k, "; ".join(v)) for k, v in errs.items()]
        return bad


# ---------------------------------------------------------------- LiteGraph 形状导入导出

def export_workflow(wf: Workflow, registry: Any) -> Dict[str, Any]:
    """导出为常见节点图 JSON 形状 (自研实现, 不依赖前端库)。

    输出含 nodes / links / groups / last_node_id / last_link_id / extra / config,
    节点的 widgets_values 记录输入值, inputs/outputs 声明端口, 便于画布消费。
    """
    nodes: List[Dict[str, Any]] = []
    links: List[List[Any]] = []
    lid = 0
    for idx, (nid, node) in enumerate(sorted(wf.nodes.items(), key=lambda x: str(x[0]))):
        spec = registry.get(node.ntype)
        if spec is None:
            raise WorkflowError("未知节点类型: " + node.ntype)
        merged = dict(spec.defaults)
        merged.update(node.inputs)
        ins: List[Dict[str, Any]] = []
        for name, ptype in spec.inputs.items():
            v = merged.get(name)
            link_id = None
            if isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[1], int):
                lid += 1
                link_id = lid
                links.append([lid, str(v[0]), int(v[1]), nid, name, ptype])
            ins.append({"name": name, "type": ptype, "link": link_id,
                        "widget": None if link_id else {"value": v}})
        outs = [{"name": nm, "type": (spec.out_types[i] if spec.out_types else PortType.ANY),
                 "links": [], "slot_index": i}
                for i, nm in enumerate(spec.outputs)]
        nodes.append({"id": nid, "type": node.ntype, "pos": [120 + (idx % 6) * 240,
                                                             120 + (idx // 6) * 220],
                      "size": [220, 120], "flags": {}, "order": idx,
                      "mode": 0 if node.mode == "normal" else 4,
                      "inputs": ins, "outputs": outs,
                      "properties": {"precision": node.precision},
                      "widgets_values": [merged.get(k) for k in spec.inputs]})
    for l in links:
        for nd in nodes:
            if nd["id"] == l[1]:
                if l[2] < len(nd["outputs"]):
                    nd["outputs"][l[2]]["links"].append(l[0])
    return {"last_node_id": len(nodes), "last_link_id": lid,
            "nodes": nodes, "links": links, "groups": [], "config": {},
            "extra": {"ds": {"scale": 1, "offset": [0, 0]},
                      "template": wf.metadata.get("template", "")},
            "version": 0.4, "engine": "tuan-mediaengine"}


def import_workflow(data: Dict[str, Any]) -> Workflow:
    """从通用节点图 JSON 形状导入 (自研, 只读取结构化字段)。"""
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
        raise WorkflowError("不是有效的节点图 JSON")
    wf = Workflow()
    wf.metadata["template"] = str((data.get("extra") or {}).get("template", ""))
    for nd in data["nodes"]:
        if not isinstance(nd, dict) or "type" not in nd or nd.get("id") is None:
            raise WorkflowError("节点缺少 id/type")
        nid = str(nd["id"])
        inputs: Dict[str, Any] = {}
        for inp in nd.get("inputs") or []:
            if not isinstance(inp, dict):
                continue
            name = inp.get("name")
            if name is None:
                continue
            if inp.get("link") is None:
                w = inp.get("widget")
                if isinstance(w, dict):
                    inputs[str(name)] = w.get("value")
        # 从 links 数组还原链接引用 [src_id, src_slot] -> 下游输入名
        for link in data.get("links") or []:
            if isinstance(link, (list, tuple)) and len(link) >= 5 and str(link[3]) == nid:
                inputs[str(link[4])] = [str(link[1]), int(link[2])]
        wf.nodes[nid] = NodeInstance(id=nid, ntype=str(nd["type"]), inputs=inputs,
                                     mode="normal" if nd.get("mode", 0) == 0 else "bypass",
                                     precision=str((nd.get("properties") or {}).get("precision", "")))
    return wf


def roundtrip(wf: Workflow, registry: Any) -> Workflow:
    return import_workflow(export_workflow(wf, registry))


# ---------------------------------------------------------------- 子图展开

def expand_subgraphs(wf: Workflow, library: Optional[TemplateLibrary] = None) -> Workflow:
    """把 ``workflow_template_ref`` 节点展开成模板内容 (自研, 提交前调用)。

    展开策略: 模板节点以 ``<ref_id>__<nid>`` 前缀重命名, 模板内部链接同步重写;
    引用该 ref 的下游输入改指向模板的最后一个节点输出。不产生环, 不改变执行语义。
    """
    lib = library or TemplateLibrary()
    refs = [nid for nid, n in wf.nodes.items() if n.ntype == "workflow_template_ref"]
    if not refs:
        return wf
    out = copy.deepcopy(wf)
    for rid in refs:
        name = str(out.nodes[rid].inputs.get("name", ""))
        tpl = lib.get(name)
        prefix = rid + "__"
        added: Dict[str, NodeInstance] = {}
        for nid, node in tpl.nodes.items():
            new = copy.deepcopy(node)
            new.id = prefix + nid
            new.inputs = {
                k: ([prefix + v[0], v[1]]
                    if isinstance(v, (list, tuple)) and len(v) == 2
                    and isinstance(v[1], int) and str(v[0]) in tpl.nodes
                    else v)
                for k, v in new.inputs.items()
            }
            added[new.id] = new
        last = prefix + str(sorted(tpl.nodes)[-1])
        for nid, node in out.nodes.items():
            if nid == rid:
                continue
            for k, v in node.inputs.items():
                if isinstance(v, (list, tuple)) and len(v) == 2 and v[0] == rid:
                    node.inputs[k] = [last, v[1]]
        out.nodes.pop(rid, None)
        out.nodes.update(added)
    out.metadata["expanded_subgraphs"] = len(refs)
    return out
