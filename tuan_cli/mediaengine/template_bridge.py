"""自研引擎模板 → Web Comfy 画布 (cfData 形状) 的真转换 + 原生类型直通。

上一轮已做"画布 → 引擎 prompt"; 本模块补上反向, 形成闭环:
    引擎 9 模板 → cfData 画布节点/连线 → 用户可改参数 → 提交回引擎真执行 → 产物

``comfy_data_to_prompt`` 对 cfData 里**已是引擎 class_type** 的节点直通 (不查
别名表), 因此模板里的 189 类节点都能原样进画布并跑通; 有语义等价 CF 类型的
优先用 CF 类型 (画布分组/端口着色更可读)。位置与 widget 值都真转换, 不摆空卡。
"""
from __future__ import annotations

from typing import Any, Dict, List

from .nodes import default_registry
from .templates import TemplateLibrary, export_workflow
from .web_bridge import (CF_TO_ENGINE, CF_WIDGET_ALIAS, CF_WIDGET_ORDER,
                         _links)

#: 引擎 class_type -> Web Comfy CF_TYPES 类型 (CF_TO_ENGINE 的确定性逆映射)。
ENGINE_TO_CF: Dict[str, str] = {}
for _cf, _eng in sorted(CF_TO_ENGINE.items()):
    ENGINE_TO_CF.setdefault(_eng, _cf)

#: 引擎类型 -> 画布端口类型 (只影响着色/标签, 不影响执行)。
_PT = {"MODEL": "model", "CLIP": "text", "VAE": "image", "CONDITIONING": "text",
       "LATENT": "image", "IMAGE": "image", "MASK": "image", "VIDEO": "video",
       "AUDIO": "audio", "ASSET": "image", "STRING": "text", "INT": "text",
       "FLOAT": "text", "CONTROL_NET": "model"}


def _ptype(name: str) -> str:
    n = str(name).upper()
    for k, v in _PT.items():
        if n == k or n.startswith(k): return v
    if n in ("WIDTH", "HEIGHT", "SEED", "STEPS", "CFG", "FPS", "SCALE",
             "FACTOR", "ALPHA", "DURATION"): return "text"
    return "any"


def template_names() -> List[str]:
    return list(TemplateLibrary().names())


def template_catalog() -> Dict[str, Any]:
    lib = TemplateLibrary()
    out = []
    for name in lib.names():
        wf = lib.get(name)
        out.append({"name": name, "nodes": len(wf.nodes),
                    "types": sorted({n.ntype for n in wf.nodes.values()})})
    return {"ok": True, "templates": out, "count": len(out)}


def template_to_cfdata(name: str) -> Dict[str, Any]:
    """把引擎模板真转成 Web Comfy 的 cfData() 形状 (nodes/edges/positions)。"""
    lib = TemplateLibrary()
    if name not in lib.names():
        raise ValueError("未知模板: %s (可用: %s)" % (name, ", ".join(lib.names())))
    wf = lib.get(name)
    reg = default_registry()
    g = export_workflow(wf, reg)
    links = _links({"links": g.get("links") or []})
    # 每个节点: 引擎 prompt inputs -> params (跳过连线引用), 端口名/类型真求
    nodes: List[Dict[str, Any]] = []
    positions: Dict[str, List[int]] = {}
    for nd in g.get("nodes") or []:
        nid = str(nd["id"])
        etype = str(nd["type"])
        cftype = ENGINE_TO_CF.get(etype, etype)     # 无等价 CF 类型则引擎原生直通
        spec = reg.get(etype)
        spec_ins = list((spec.inputs or {}).keys()) if spec else []
        spec_outs = list((spec.outputs or [])) if spec else []
        # widget 值按 spec.inputs 顺序与 widgets_values 对齐
        widgets = list(nd.get("widgets_values") or [])
        params: Dict[str, Any] = {}
        link_by_input: Dict[str, int] = {}
        for port in nd.get("inputs") or []:
            if isinstance(port, dict) and port.get("link") is not None:
                link_by_input[str(port.get("name"))] = int(port["link"])
        for i, key in enumerate(spec_ins):
            if key in link_by_input: continue
            if i < len(widgets) and not isinstance(widgets[i], list):
                params[key] = widgets[i]
        # CF 类型的 widget 键顺序与 CF_WIDGET_ORDER 对齐 (反向改名)
        if cftype in ENGINE_TO_CF.values():
            alias = CF_WIDGET_ALIAS.get(cftype, {})
            order = CF_WIDGET_ORDER.get(cftype, [])
            cfparams: Dict[str, Any] = {}
            for k in order:
                # alias: cf_key -> engine_key
                eng = alias.get(k, k)
                if eng in params: cfparams[k] = params[eng]
                elif eng not in spec_ins: cfparams[k] = ""
            params = cfparams
        ins = [{"name": k, "ptype": _ptype(k)} for k in spec_ins]
        outs = [{"name": str(o), "ptype": _ptype(str(o))} for o in spec_outs]
        if not outs: outs = [{"name": "out", "ptype": "any"}]
        nodes.append({"node_id": nid, "ntype": cftype, "params": params,
                      "inputs": ins, "outputs": outs})
        positions[nid] = [int(x) for x in (nd.get("pos") or [120, 120])[:2]]
    edges: List[Dict[str, Any]] = []
    for l in links.values():
        src = g.get("nodes") or []
        s = next((x for x in src if str(x["id"]) == l["src"]), None)
        d = next((x for x in src if str(x["id"]) == l["dst"]), None)
        if not s or not d: continue
        sspec = reg.get(str(s["type"]))
        souts = [str(o) for o in (sspec.outputs or [])] if sspec else []
        sport = souts[l["slot"]] if l["slot"] < len(souts) else "out"
        dport = str(l["dst_port"])
        edges.append({"src_node": l["src"], "src_port": sport,
                      "dst_node": l["dst"], "dst_port": dport})
    return {"name": name, "nodes": nodes, "edges": edges,
            "positions": positions, "engine_types": len(reg.catalog()),
            "native_passthrough": sum(1 for n in nodes
                                      if n["ntype"] not in ENGINE_TO_CF.values()),
            "cf_mapped": sum(1 for n in nodes
                             if n["ntype"] in ENGINE_TO_CF.values()),
            "links": len(edges)}
