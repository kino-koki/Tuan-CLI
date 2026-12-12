# -*- coding: utf-8 -*-
"""context/graph_export.py —— 图谱可交付导出层 (对标 graphify 的 graph.json + 可视化)。

graphify (Graphify-Labs/graphify) 的三大可交付: ① 版本化 ``graph.json`` schema
(机器可读、可版本演进); ② 社区/惊喜边 (surprise) 分析 —— 跨子系统的"意外"
连接, 往往暴露隐藏耦合; ③ 自包含交互式可视化 (单文件 HTML, 离线可用, 无 CDN)。

本模块在 :mod:`tuan_cli.context.knowledge_graph` 的图谱之上, 纯 stdlib 补全这三块:
  * **graph.json** —— ``to_graph_json()`` 产出带 ``schema``/``version`` 的稳定
    序列化 (非裸 dict), ``validate_graph_json()`` 校验, ``load_graph_json()`` 回读
    成 :class:`KnowledgeGraph` (round-trip 可逆);
  * **surprise** —— ``detect_surprises()`` 找出跨社区且低度数的"惊喜边"
    (两个本无关联的子系统靠一条细线相连, 即潜在意外耦合);
  * **可视化** —— ``force_layout()`` (确定性 Fruchterman–Reingold 布局, 固定种子
    保证可复现), ``to_svg()`` (自包含 SVG), ``to_html()`` (单文件交互式 HTML:
    平移/缩放/高亮邻居/点选详情/社区图例, 零外部依赖)。

设计 (与全仓一致): fail-safe (空图/无社区仍产出合法输出); 零依赖; 确定性输出
(相同输入 → 相同字节, 便于快照测试与可复现分享)。
"""

from __future__ import annotations

import json
import math
import random
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .knowledge_graph import KnowledgeGraph

__all__ = [
    "GRAPH_SCHEMA_ID",
    "GRAPH_SCHEMA_VERSION",
    "SurpriseEdge",
    "detect_surprises",
    "force_layout",
    "load_graph_json",
    "to_graph_json",
    "to_html",
    "to_svg",
    "validate_graph_json",
]

#: graph.json 的稳定 schema 标识 (版本演进时升 minor, 校验器按 major 兼容)。
GRAPH_SCHEMA_ID = "tuan.kg.graph"
GRAPH_SCHEMA_VERSION = 1

#: 社区配色盘 (确定性; 按社区 id 取模, 高对比、色盲友好)。
_PALETTE: Tuple[str, ...] = (
    "#4C72B0",  # 蓝
    "#DD8452",  # 橙
    "#55A868",  # 绿
    "#C44E52",  # 红
    "#8172B3",  # 紫
    "#937860",  # 棕
    "#DA8BC3",  # 粉
    "#8C8C8C",  # 灰
    "#CCB974",  # 金
    "#64B5CD",  # 青
)


@dataclass
class SurpriseEdge:
    """一条"惊喜边": 跨社区 + 低度数的意外耦合 (值得人审)。"""

    src: str
    dst: str
    kind: str
    src_community: int
    dst_community: int
    score: float            # 0..1, 越高越"意外"
    reason: str             # 人类可读的解释

    def to_dict(self) -> Dict[str, Any]:
        return {
            "src": self.src,
            "dst": self.dst,
            "kind": self.kind,
            "src_community": self.src_community,
            "dst_community": self.dst_community,
            "score": round(self.score, 4),
            "reason": self.reason,
        }


def to_graph_json(
    graph: KnowledgeGraph,
    *,
    layout: Optional[Dict[str, Tuple[float, float]]] = None,
    surprises: Optional[Sequence[SurpriseEdge]] = None,
) -> Dict[str, Any]:
    """图谱 → 版本化 graph.json (机器可读, 稳定 schema)。

    含 ``schema``/``version``/``generated_at``/``stats``/``nodes``/``edges``/
    ``communities``; 若提供 ``layout`` 则每个节点附带 ``pos`` (x, y),
    若提供 ``surprises`` 则附带 ``surprises`` 数组。
    """
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    nodes: List[Dict[str, Any]] = []
    for n in graph.nodes.values():
        d = n.to_dict()
        if layout and n.node_id in layout:
            x, y = layout[n.node_id]
            d["pos"] = [round(x, 2), round(y, 2)]
        nodes.append(d)
    communities = [
        {"id": cid, "members": sorted(members)}
        for cid, members in _communities_by_id(graph).items()
    ]
    data: Dict[str, Any] = {
        "schema": GRAPH_SCHEMA_ID,
        "version": GRAPH_SCHEMA_VERSION,
        "generated_at": now,
        "stats": graph.to_dict()["stats"],
        "nodes": nodes,
        "edges": [e.to_dict() for e in graph.edges],
        "communities": communities,
    }
    if surprises is not None:
        data["surprises"] = [s.to_dict() for s in surprises]
    return data


def validate_graph_json(data: Any) -> List[str]:
    """校验一份 graph.json (容忍 dict 或 JSON 字符串)。返回问题列表, 空 = 合法。

    校验: schema/version 匹配、必需键存在、节点/边引用一致性 (fail-safe,
    绝不抛异常 —— 校验器本身不崩)。
    """
    issues: List[str] = []
    if isinstance(data, (str, bytes)):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            return ["graph.json 不是合法 JSON"]
    if not isinstance(data, dict):
        return ["graph.json 必须是对象"]
    if data.get("schema") != GRAPH_SCHEMA_ID:
        issues.append(f"schema 应为 {GRAPH_SCHEMA_ID!r}")
    if data.get("version") != GRAPH_SCHEMA_VERSION:
        issues.append(f"version 应为 {GRAPH_SCHEMA_VERSION}")
    for key in ("stats", "nodes", "edges", "communities"):
        if key not in data:
            issues.append(f"缺必需键 {key!r}")
    nodes = data.get("nodes")
    edges = data.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return issues
    ids = {n.get("id") for n in nodes if isinstance(n, dict) and n.get("id")}
    for i, e in enumerate(edges):
        if not isinstance(e, dict):
            issues.append(f"edges[{i}] 不是对象")
            continue
        if e.get("src") not in ids or e.get("dst") not in ids:
            issues.append(f"edges[{i}] 端点不在节点集内")
    return issues


def load_graph_json(data: Any) -> KnowledgeGraph:
    """graph.json (dict 或 JSON 文本) → :class:`KnowledgeGraph` (round-trip)。

    仅加载结构 (节点/边/社区); 校验失败抛 ``ValueError`` (fail-closed:
    坏数据不该被静默吞掉)。
    """
    if isinstance(data, (str, bytes)):
        try:
            data = json.loads(data)
        except ValueError as exc:  # noqa: BLE001 - 统一为 ValueError
            raise ValueError(f"graph.json 不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("graph.json 必须是对象")
    issues = validate_graph_json(data)
    if issues:
        raise ValueError("graph.json 校验失败: " + "; ".join(issues))
    g = KnowledgeGraph()
    for n in data["nodes"]:
        g.add_node(
            _make_kg_node(n["id"], n.get("kind", "module"), n.get("name", n["id"]),
                          n.get("file", ""), n.get("line", 0), n.get("doc", ""))
        )
    for e in data["edges"]:
        g.add_edge(
            _make_kg_edge(e["src"], e["dst"], e.get("kind", "imports"),
                          e.get("confidence", "EXTRACTED"))
        )
    for c in data.get("communities", []):
        for member in c.get("members", []):
            g.communities[member] = int(c.get("id", 0))
    return g


def detect_surprises(
    graph: KnowledgeGraph,
    *,
    top_n: int = 12,
    min_degree: int = 1,
) -> List[SurpriseEdge]:
    """检测"惊喜边": 跨社区的低度数连接 (本无关联的子系统被细线相连)。

    评分: 跨社区边按 ``1/(deg_src*deg_dst)`` 加权并归一化到 0..1 —— 两个都低
    度数的跨社边最"意外" (高度数符号本就到处连, 不意外); 同社区边不参与。
    纯 stdlib, 确定性 (按分数降序, 平票按 src 字典序)。

    无社区划分 / 无跨社边时返回空 (fail-safe)。
    """
    if not graph.communities or not graph.edges:
        return []
    deg: Dict[str, int] = defaultdict(int)
    for e in graph.edges:
        deg[e.src] += 1
        deg[e.dst] += 1
    # 预聚合社区标签 → 人类可读子系统名 (取社区内最短符号名当代表)
    comm_name: Dict[int, str] = {}
    by_comm: Dict[int, List[str]] = defaultdict(list)
    for nid, c in graph.communities.items():
        by_comm[c].append(nid)
    for cid, members in by_comm.items():
        comm_name[cid] = min(members, key=len)
    cross: List[Tuple[float, str, str, str, int, int]] = []
    for e in graph.edges:
        ci = graph.communities.get(e.src)
        cj = graph.communities.get(e.dst)
        if ci is None or cj is None or ci == cj:
            continue  # 同社区边不构成惊喜
        ds, dd = max(min_degree, deg[e.src]), max(min_degree, deg[e.dst])
        raw = 1.0 / (ds * dd)
        cross.append((raw, e.src, e.dst, e.kind, ci, cj))
    if not cross:
        return []
    max_raw = max(r for r, *_ in cross)
    cross.sort(key=lambda t: (-t[0], t[1], t[2]))
    out: List[SurpriseEdge] = []
    for raw, s, d, kind, ci, cj in cross[:top_n]:
        score = raw / max_raw if max_raw > 0 else 0.0
        reason = (f"跨子系统 {comm_name.get(ci, ci)} ↔ {comm_name.get(cj, cj)} "
                  f"({kind}), 两端度数低 → 意外耦合")
        out.append(SurpriseEdge(s, d, kind, ci, cj, score, reason))
    return out


def force_layout(
    graph: KnowledgeGraph,
    *,
    width: float = 1000.0,
    height: float = 700.0,
    iterations: int = 180,
    seed: int = 42,
    min_dist: float = 40.0,
) -> Dict[str, Tuple[float, float]]:
    """确定性 Fruchterman–Reingold 力导向布局 (纯 stdlib, 固定种子可复现)。

    返回 ``{node_id: (x, y)}``; 空图返回 {}; 无边的散点按圆环排布 (不重叠)。
    """
    ids = list(graph.nodes)
    if not ids:
        return {}
    if len(ids) == 1:
        return {ids[0]: (width / 2.0, height / 2.0)}
    rng = random.Random(seed)
    pos: Dict[str, List[float]] = {}
    # 无社区时按圆环初排, 有社区时按社区分簇初排 (加速收敛)
    comms = graph.communities
    if comms:
        clusters: Dict[int, List[str]] = defaultdict(list)
        for nid in ids:
            clusters[comms.get(nid, -1)].append(nid)
        k = 0
        for cid, members in clusters.items():
            cx = width * (0.5 + 0.4 * math.cos(k * 2.4))
            cy = height * (0.5 + 0.4 * math.sin(k * 2.4))
            for m in members:
                pos[m] = [cx + rng.uniform(-60, 60), cy + rng.uniform(-60, 60)]
            k += 1
    else:
        r = min(width, height) * 0.38
        for i, nid in enumerate(ids):
            ang = 2.0 * math.pi * i / len(ids)
            pos[nid] = [width / 2 + r * math.cos(ang),
                        height / 2 + r * math.sin(ang)]
    # 无向邻接 (去重) 用于斥力/引力
    adj: Dict[str, Set[str]] = defaultdict(set)
    for e in graph.edges:
        if e.src in pos and e.dst in pos:
            adj[e.src].add(e.dst)
            adj[e.dst].add(e.src)
    area = width * height
    k_fr = math.sqrt(area / max(1, len(ids)))  # 理想边长
    t = width / 10.0  # 初始最大位移
    for _ in range(max(1, iterations)):
        disp: Dict[str, List[float]] = {nid: [0.0, 0.0] for nid in ids}
        # 斥力 (所有对)
        pairs = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]
        for a, b in pairs:
            dx = pos[a][0] - pos[b][0]
            dy = pos[a][1] - pos[b][1]
            dist = max(1e-6, math.hypot(dx, dy))
            force = (k_fr * k_fr) / dist
            ux, uy = dx / dist, dy / dist
            disp[a][0] += ux * force
            disp[a][1] += uy * force
            disp[b][0] -= ux * force
            disp[b][1] -= uy * force
        # 引力 (沿边)
        for a, nbs in adj.items():
            for b in nbs:
                if a >= b:  # 只处理一次
                    continue
                dx = pos[a][0] - pos[b][0]
                dy = pos[a][1] - pos[b][1]
                dist = max(1e-6, math.hypot(dx, dy))
                force = (dist * dist) / k_fr
                ux, uy = dx / dist, dy / dist
                disp[a][0] -= ux * force
                disp[a][1] -= uy * force
                disp[b][0] += ux * force
                disp[b][1] += uy * force
        # 应用位移 (带冷却), 且强制最小间距防重叠
        for nid in ids:
            dx, dy = disp[nid]
            dist = max(1e-6, math.hypot(dx, dy))
            limit = min(t, dist)
            pos[nid][0] += (dx / dist) * limit
            pos[nid][1] += (dy / dist) * limit
            pos[nid][0] = min(width - 10, max(10, pos[nid][0]))
            pos[nid][1] = min(height - 10, max(10, pos[nid][1]))
        t *= 0.95  # 冷却
    # 最后一遍: 保证任意两点间距 ≥ min_dist (确定性, 后点让位)
    placed: List[Tuple[float, float]] = []
    for nid in ids:
        x, y = pos[nid]
        for px, py in placed:
            dx, dy = x - px, y - py
            d = math.hypot(dx, dy)
            if d < min_dist and d > 1e-6:
                x = px + (dx / d) * min_dist
                y = py + (dy / d) * min_dist
        placed.append((x, y))
        pos[nid] = [x, y]
    return {nid: (float(x), float(y)) for nid, (x, y) in
            ((n, pos[n]) for n in ids)}


def to_svg(
    graph: KnowledgeGraph,
    *,
    width: int = 1000,
    height: int = 700,
    layout: Optional[Dict[str, Tuple[float, float]]] = None,
    label_min_degree: int = 3,
) -> str:
    """图谱 → 自包含 SVG 字符串 (可独立渲染/嵌入, 无外部资源)。

    节点按社区着色 (无社区则统一蓝), 边为细灰线 (跨社区边用橙色虚线高亮),
    高符号 (度数 ≥ label_min_degree) 显示名称标签。空图返回含提示的合法 SVG。
    """
    pos = layout or force_layout(graph, width=float(width), height=float(height))
    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}" '
        'font-family="system-ui,Segoe UI,Arial,sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
    ]
    if not graph.nodes:
        parts.append(f'<text x="{width / 2}" y="{height / 2}" text-anchor="middle" '
                     'fill="#888" font-size="16">(图谱为空)</text>')
        parts.append("</svg>")
        return "\n".join(parts)
    deg = _degrees(graph)
    # 边 (先画, 垫在节点下)
    for e in graph.edges:
        a, b = pos.get(e.src), pos.get(e.dst)
        if not a or not b:
            continue
        ci = graph.communities.get(e.src)
        cj = graph.communities.get(e.dst)
        cross = ci is not None and cj is not None and ci != cj
        stroke = "#E07B39" if cross else "#C9CCD4"
        dash = " stroke-dasharray=\"5,3\"" if cross else ""
        opacity = "0.85" if cross else "0.55"
        parts.append(
            f'<line data-edge="{_esc(e.src)}→{_esc(e.dst)}" '
            f'x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" '
            f'y2="{b[1]:.1f}" stroke="{stroke}" stroke-opacity="{opacity}" '
            f'stroke-width="1.2"{dash}/>'
        )
    # 节点
    for nid in graph.nodes:
        if nid not in pos:
            continue
        x, y = pos[nid]
        node = graph.nodes[nid]
        cid = graph.communities.get(nid)
        color = _PALETTE[(cid % len(_PALETTE))] if cid is not None else _PALETTE[0]
        d = deg.get(nid, 1)
        r = 4.0 + 2.6 * math.log1p(d)
        parts.append(
            f'<circle data-id="{_esc(nid)}" cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" '
            f'fill="{color}" fill-opacity="0.9" stroke="#ffffff" stroke-width="1.2"/>'
        )
        if d >= label_min_degree or len(graph.nodes) <= 12:
            label = node.name
            if len(label) > 22:
                label = label[:21] + "…"
            parts.append(
                f'<text x="{x + r + 3:.1f}" y="{y + 3:.1f}" font-size="9" '
                f'fill="#333">{_esc(label)}</text>'
            )
    parts.append("</svg>")
    return "\n".join(parts)


def to_html(
    graph: KnowledgeGraph,
    *,
    title: str = "代码库知识图谱",
    width: int = 1100,
    height: int = 720,
    layout: Optional[Dict[str, Tuple[float, float]]] = None,
    surprises: Optional[Sequence[SurpriseEdge]] = None,
) -> str:
    """图谱 → 单文件交互式 HTML (自包含, 离线可用, 无任何 CDN/外部资源)。

    交互 (纯 vanilla JS, 全部内联): 滚轮缩放 / 拖拽平移 / 悬停高亮邻居 /
    点选节点看详情 / 搜索过滤 / 社区图例开关。所有状态用 CSS 类, 无框架。
    """
    pos = layout or force_layout(graph, width=float(width), height=float(height))
    svg = to_svg(graph, width=width, height=height, layout=pos)
    community_legend = _community_legend_html(graph)
    surprise_html = _surprise_panel_html(surprises or [])
    nodes_js = _nodes_for_js(graph, pos)
    edges_js = _edges_for_js(graph)
    stats = graph.to_dict()["stats"]
    body = f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>
  body {{ margin: 0; font-family: system-ui, Segoe UI, Arial, sans-serif; background: #f6f7f9; color: #222; }}
  header {{ padding: 10px 16px; background: #fff; border-bottom: 1px solid #e3e6ea; }}
  header h1 {{ font-size: 16px; margin: 0; display: inline-block; }}
  header .meta {{ color: #777; font-size: 12px; margin-left: 12px; }}
  .wrap {{ display: flex; height: calc(100vh - 48px); }}
  .stage {{ position: relative; flex: 1; overflow: hidden; background: #fff; }}
  .stage svg {{ position: absolute; top: 0; left: 0; cursor: grab; }}
  .stage svg:active {{ cursor: grabbing; }}
  .side {{ width: 300px; background: #fff; border-left: 1px solid #e3e6ea; overflow-y: auto; padding: 12px; }}
  .side h2 {{ font-size: 13px; margin: 0 0 8px; color: #555; text-transform: uppercase; letter-spacing: .04em; }}
  .search {{ width: 100%; box-sizing: border-box; padding: 6px 8px; border: 1px solid #cfd4dc; border-radius: 6px; font-size: 13px; }}
  .legend {{ margin-top: 12px; }}
  .legend .row {{ display: flex; align-items: center; gap: 6px; font-size: 12px; margin: 3px 0; }}
  .legend .sw {{ width: 12px; height: 12px; border-radius: 50%; display: inline-block; }}
  .info {{ margin-top: 14px; font-size: 13px; line-height: 1.5; }}
  .info .k {{ color: #888; font-size: 11px; text-transform: uppercase; }}
  .info .id {{ font-family: ui-monospace, Consolas, monospace; font-size: 12px; word-break: break-all; }}
  .surprise {{ margin-top: 14px; }}
  .surprise .s-item {{ font-size: 12px; background: #fdf4ec; border-left: 3px solid #E07B39; padding: 6px 8px; margin: 6px 0; border-radius: 4px; }}
  .surprise .s-score {{ color: #E07B39; font-weight: 600; }}
  .dim {{ opacity: .12; }}
  .sel {{ stroke: #E07B39 !important; stroke-width: 3px; }}
</style>
</head>
<body>
<header>
  <h1>{_esc(title)}</h1>
  <span class="meta">{stats.get('node_count', 0)} 符号 · {stats.get('edge_count', 0)} 关系 ·
    {stats.get('community_count', 0)} 子系统 · Q={stats.get('modularity', 0)}</span>
</header>
<div class="wrap">
  <div class="stage" id="stage">{svg}</div>
  <div class="side">
    <h2>检索</h2>
    <input class="search" id="q" placeholder="按符号名/文件过滤…">
    <h2 style="margin-top:14px">子系统 (社区)</h2>
    <div class="legend" id="legend">{community_legend}</div>
    <h2 style="margin-top:14px">节点详情</h2>
    <div class="info" id="info">点选一个节点查看详情。</div>
    {surprise_html}
  </div>
</div>
<script>
(function () {{
  var NODES = {nodes_js};
  var EDGES = {edges_js};
  var stage = document.getElementById('stage');
  var svg = stage.querySelector('svg');
  var root = svg; // 变换容器即 svg 自身
  var tx = 0, ty = 0, scale = 1;
  var dragging = false, sx = 0, sy = 0;

  // 索引: node_id → 元素
  var circles = {{}};
  var lines = {{}};
  svg.querySelectorAll('circle').forEach(function (c) {{
    var id = c.getAttribute('data-id');
    if (id) circles[id] = c;
  }});
  svg.querySelectorAll('line').forEach(function (l) {{
    var id = l.getAttribute('data-edge');
    if (id) lines[id] = l;
  }});

  function apply() {{
    svg.setAttribute('transform', 'translate(' + tx + ',' + ty + ') scale(' + scale + ')');
  }}

  // 平移 (拖拽空白)
  stage.addEventListener('mousedown', function (e) {{
    if (e.target.tagName === 'circle') return;
    dragging = true; sx = e.clientX - tx; sy = e.clientY - ty;
  }});
  window.addEventListener('mousemove', function (e) {{
    if (!dragging) return;
    tx = e.clientX - sx; ty = e.clientY - sy; apply();
  }});
  window.addEventListener('mouseup', function () {{ dragging = false; }});

  // 缩放 (滚轮)
  stage.addEventListener('wheel', function (e) {{
    e.preventDefault();
    var f = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    scale = Math.min(6, Math.max(0.2, scale * f));
    apply();
  }}, {{ passive: false }});

  // 高亮邻居 + 详情
  function neighbors(id) {{
    var set = {{}}; set[id] = true;
    Object.keys(EDGES).forEach(function (k) {{
      var e = EDGES[k];
      if (e.src === id) set[e.dst] = true;
      if (e.dst === id) set[e.src] = true;
    }});
    return set;
  }}
  function highlight(id) {{
    var nb = neighbors(id);
    Object.keys(circles).forEach(function (k) {{
      circles[k].classList.toggle('dim', id !== null && !nb[k]);
    }});
    Object.keys(lines).forEach(function (k) {{
      var e = EDGES[k];
      lines[k].classList.toggle('dim', id !== null && e.src !== id && e.dst !== id);
    }});
  }}
  function showInfo(id) {{
    var n = NODES[id];
    if (!n) return;
    var nb = neighbors(id);
    var deg = Object.keys(nb).length - 1;
    var el = document.getElementById('info');
    el.innerHTML = '<div class="k">节点</div><div class="id">' + n.id + '</div>' +
      '<div class="k">类型</div><div>' + (n.kind || '') + '</div>' +
      '<div class="k">文件</div><div class="id">' + (n.file || '') + '</div>' +
      '<div class="k">度数</div><div>' + deg + ' 邻居</div>' +
      (n.doc ? '<div class="k">摘要</div><div>' + n.doc + '</div>' : '');
  }}
  Object.keys(circles).forEach(function (id) {{
    circles[id].addEventListener('mouseenter', function () {{ highlight(id); }});
    circles[id].addEventListener('mouseleave', function () {{ highlight(null); }});
    circles[id].addEventListener('click', function (e) {{
      e.stopPropagation();
      Object.keys(circles).forEach(function (k) {{ circles[k].classList.remove('sel'); }});
      circles[id].classList.add('sel');
      showInfo(id);
    }});
  }});

  // 搜索过滤
  var q = document.getElementById('q');
  q.addEventListener('input', function () {{
    var needle = q.value.trim().toLowerCase();
    Object.keys(circles).forEach(function (id) {{
      var n = NODES[id];
      var hit = !needle || (n.id.toLowerCase().indexOf(needle) >= 0) ||
                (n.name && n.name.toLowerCase().indexOf(needle) >= 0) ||
                (n.file && n.file.toLowerCase().indexOf(needle) >= 0);
      circles[id].style.display = hit ? '' : 'none';
    }});
  }});

  apply();
}})();
</script>
</body>
</html>
"""
    return body


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------

def _communities_by_id(graph: KnowledgeGraph) -> Dict[int, List[str]]:
    by_comm: Dict[int, List[str]] = defaultdict(list)
    for nid, cid in graph.communities.items():
        by_comm[cid].append(nid)
    return dict(by_comm)


def _degrees(graph: KnowledgeGraph) -> Dict[str, int]:
    deg: Dict[str, int] = defaultdict(int)
    for e in graph.edges:
        deg[e.src] += 1
        deg[e.dst] += 1
    return dict(deg)


def _community_legend_html(graph: KnowledgeGraph) -> str:
    if not graph.communities:
        return '<div class="row"><span class="sw" style="background:#4C72B0"></span>未划分社区</div>'
    by_comm = _communities_by_id(graph)
    rows: List[str] = []
    for cid in sorted(by_comm):
        members = by_comm[cid]
        color = _PALETTE[cid % len(_PALETTE)]
        rows.append(
            f'<div class="row"><span class="sw" style="background:{color}"></span>'
            f'子系统 {cid} ({len(members)})</div>'
        )
    return "\n".join(rows)


def _surprise_panel_html(surprises: Sequence[SurpriseEdge]) -> str:
    if not surprises:
        return ""
    items = []
    for s in surprises:
        items.append(
            f'<div class="s-item"><span class="s-score">{s.score:.2f}</span> '
            f'{_esc(s.src)} ↔ {_esc(s.dst)}<br><span style="color:#777">{_esc(s.reason)}</span></div>'
        )
    return ('<h2 style="margin-top:14px">惊喜边 (跨子系统意外耦合)</h2>'
            '<div class="surprise">' + "\n".join(items) + "</div>")


def _nodes_for_js(graph: KnowledgeGraph,
                  pos: Dict[str, Tuple[float, float]]) -> str:
    arr: List[Dict[str, Any]] = []
    for nid in graph.nodes:
        node = graph.nodes[nid]
        x, y = pos.get(nid, (0.0, 0.0))
        arr.append({"id": nid, "name": node.name, "kind": node.kind,
                    "file": node.file, "doc": node.doc, "x": round(x, 1),
                    "y": round(y, 1)})
    return json.dumps(arr, ensure_ascii=False, separators=(",", ":"))


def _edges_for_js(graph: KnowledgeGraph) -> str:
    """边表 (JS 侧按 ``src→dst`` 作键, 与 SVG 的 data-edge 对齐)。"""
    obj: Dict[str, Dict[str, str]] = {}
    for e in graph.edges:
        key = f"{e.src}→{e.dst}"
        if key not in obj:
            obj[key] = {"src": e.src, "dst": e.dst}
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _make_kg_node(node_id: str, kind: str, name: str, file: str,
                  lineno: int, doc: str):
    from .knowledge_graph import KGNode
    return KGNode(node_id=node_id, kind=kind, name=name, file=file,
                  lineno=int(lineno or 0), doc=doc or "")


def _make_kg_edge(src: str, dst: str, kind: str, confidence: str):
    from .knowledge_graph import KGEdge
    return KGEdge(src=src, dst=dst, kind=kind, confidence=confidence)
