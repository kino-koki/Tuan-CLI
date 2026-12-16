"""工作流校验、拓扑排序、输入解析、缓存键与工作流 diff。

对标 ComfyUI 执行引擎的「按图结构决定顺序, 与画布位置无关」、
「部分图重执行 / execution_cached」以及前端的工作流节点 diff 能力。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, List, Set, Tuple

from .types import NodeInstance, NodeSpec, PortType, Workflow, WorkflowError


def _is_link(value: Any) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == 2
            and isinstance(value[0], str) and isinstance(value[1], int))


def validate_workflow(wf: Workflow, registry: Any) -> Dict[str, List[str]]:
    """提交期校验。返回 {node_id: [errors...]}; 空 dict 表示可入队。"""
    errors: Dict[str, List[str]] = {}
    if not wf.nodes:
        return {"_": ["工作流没有节点"]}

    def add(nid: str, msg: str) -> None:
        errors.setdefault(nid, []).append(msg)

    for nid, node in wf.nodes.items():
        spec: NodeSpec = registry.get(node.ntype)
        if spec is None:
            add(nid, "未知节点类型: " + node.ntype)
            continue
        merged = dict(spec.defaults)
        merged.update(node.inputs)
        for name, ptype in spec.inputs.items():
            if name not in merged:
                if name in spec.optional:
                    continue
                add(nid, "缺少必填输入: " + name)
                continue
            val = merged[name]
            if _is_link(val):
                src, slot = val[0], val[1]
                if src == nid:
                    add(nid, "输入 %s 自引用" % name)
                elif src not in wf.nodes:
                    add(nid, "输入 %s 指向不存在的节点 %s" % (name, src))
                elif slot < 0:
                    add(nid, "输入 %s 的槽位为负" % name)
                else:
                    other = wf.nodes[src]
                    ospec: NodeSpec = registry.get(other.ntype)
                    if ospec is not None:
                        if slot >= len(ospec.outputs):
                            add(nid, "输入 %s 引用 %s 不存在的输出槽 %d" % (name, src, slot))
                        elif not _compatible(ospec.out_types[slot] if ospec.out_types
                                             else PortType.ANY, ptype):
                            add(nid, "输入 %s 类型不匹配: %s -> %s" % (name, src, ptype))
            elif ptype in (PortType.INT, PortType.FLOAT) and not isinstance(val, (int, float)):
                add(nid, "输入 %s 需要数值" % name)

    # 环检测（含 bypass 节点，bypass 只影响执行不参与图校验）
    order = topological_order(wf)
    if order is None:
        for nid in wf.nodes:
            add(nid, "工作流存在环或悬空链接")
    return errors


def _compatible(out_t: str, in_t: str) -> bool:
    if out_t == PortType.ANY or in_t == PortType.ANY:
        return True
    if out_t == in_t:
        return True
    # 视频 latent 可喂给通用 latent 输入；帧序列可喂给 IMAGE（取首帧语义由节点决定）
    return (out_t == PortType.VIDEO_LATENT and in_t == PortType.LATENT) or \
           (out_t == PortType.FRAMES and in_t == PortType.IMAGE)


def topological_order(wf: Workflow) -> List[str] | None:
    """Kahn 拓扑排序; 有环/悬空链接返回 None。稳定按节点 id 排序保证可复现。"""
    indeg: Dict[str, int] = {nid: 0 for nid in wf.nodes}
    edges: Dict[str, Set[str]] = {nid: set() for nid in wf.nodes}
    for nid, node in wf.nodes.items():
        for val in node.inputs.values():
            if _is_link(val):
                src = val[0]
                if src not in wf.nodes:
                    return None
                if nid not in edges[src]:
                    edges[src].add(nid)
                    indeg[nid] += 1
    ready = sorted(n for n, d in indeg.items() if d == 0)
    out: List[str] = []
    while ready:
        n = ready.pop(0)
        out.append(n)
        for m in sorted(edges[n]):
            indeg[m] -= 1
            if indeg[m] == 0:
                ready.append(m)
        ready.sort()
    return out if len(out) == len(wf.nodes) else None


def resolve_inputs(node: NodeInstance, spec: NodeSpec,
                   outputs: Dict[str, Tuple[Any, ...]]) -> Dict[str, Any]:
    """把链接引用换成上游实际输出值。"""
    merged = dict(spec.defaults)
    merged.update(node.inputs)
    resolved: Dict[str, Any] = {}
    for k, v in merged.items():
        if _is_link(v):
            src, slot = v[0], v[1]
            if src not in outputs or slot >= len(outputs[src]):
                raise WorkflowError("运行时缺失上游输出: %s[%d]" % (src, slot))
            resolved[k] = outputs[src][slot]
        else:
            resolved[k] = v
    return resolved


def cache_key(node: NodeInstance, spec: NodeSpec,
             resolved: Dict[str, Any], upstream_keys: Dict[str, str]) -> str:
    """节点级缓存键: 自身类型/参数/精度 + 上游缓存键。改一个参数只重算下游。"""
    payload = {
        "ntype": node.ntype,
        "inputs": {k: _fingerprint(v) for k, v in sorted(resolved.items())},
        "precision": node.precision,
        "upstream": upstream_keys,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                     separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _fingerprint(v: Any) -> Any:
    if isinstance(v, (str, int, float, bool, type(None))):
        return v
    if hasattr(v, "sha256") and getattr(v, "sha256"):
        return {"asset": v.sha256}
    if isinstance(v, dict):
        return {k: _fingerprint(x) for k, x in sorted(v.items())}
    if isinstance(v, (list, tuple)):
        return [_fingerprint(x) for x in v]
    return str(v)


def diff_workflows(a: Workflow, b: Workflow) -> Dict[str, Any]:
    """两份工作流的节点/参数差异 (对标前端节点 diff / 对照能力)。"""
    ids_a, ids_b = set(a.nodes), set(b.nodes)
    changed: Dict[str, Dict[str, Any]] = {}
    for nid in sorted(ids_a & ids_b):
        x, y = a.nodes[nid], b.nodes[nid]
        delta: Dict[str, Any] = {}
        if x.ntype != y.ntype:
            delta["ntype"] = [x.ntype, y.ntype]
        if x.mode != y.mode:
            delta["mode"] = [x.mode, y.mode]
        if x.precision != y.precision:
            delta["precision"] = [x.precision, y.precision]
        for k in sorted(set(x.inputs) | set(y.inputs)):
            if x.inputs.get(k) != y.inputs.get(k):
                delta.setdefault("inputs", {})[k] = [x.inputs.get(k), y.inputs.get(k)]
        if delta:
            changed[nid] = delta
    return {"added": sorted(ids_b - ids_a), "removed": sorted(ids_a - ids_b),
            "changed": changed}
