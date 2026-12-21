# -*- coding: utf-8 -*-
"""context/knowledge_graph.py —— 代码库知识图谱 (对标 graphify, 纯 Python 原生实现)。

背景: graphify (Graphify-Labs/graphify) 把代码库转成**可查询的知识图谱** ——
符号级节点 (类/函数/模块) + 类型化边 (imports/calls/inherits), 支持社区检测
(Leiden) 与 god node 分析, 让 AI agent 用"图谱遍历"代替 grep 理解代码结构。

本模块是这套思路的**纯 stdlib 原生重实现** (用 Python ``ast``, 不引入 tree-sitter
依赖, 对齐 Tuan 的「核心能力自带」哲学)。聚焦 Python 代码库 (Tuan 自身生态),
提供 graphify 的核心可交付:
  * **符号级图谱** —— 节点 = 模块/类/函数; 边 = imports / calls / inherits / contains;
  * **跨文件解析** —— import 的模块名解析回本地文件 (EXTRACTED vs INFERRED 边区分);
  * **社区检测** —— 标签传播 (label propagation) 近似 Leiden, 给子系统打标签;
  * **god node** —— 度数最高的枢纽符号 (最核心/最耦合的抽象);
  * **查询** —— explain(概念) / path(A,B) / search(关键词), 面向 agent 的图谱问答;
  * **导出** —— graph.json (机器可读) + to_dot / to_mermaid (可视化)。

设计 (与全仓一致): fail-safe (单文件解析失败跳过, 绝不整体崩); 零依赖; 只读。
"""

from __future__ import annotations

import ast
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

__all__ = ["KnowledgeGraph", "build_graph", "KGNode", "KGEdge"]

#: 跳过的目录 (缓存/依赖/构建产物)。
_SKIP_DIRS = {
    "__pycache__", ".git", ".svn", ".hg", "node_modules", ".venv", "venv",
    ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build",
    ".idea", ".vscode", ".tuan", ".cache", ".opencode",
}

#: 边类型 (graphify 用 EXTRACTED/INFERRED 区分显式 vs 推断)。
EDGE_IMPORTS = "imports"    # 模块 import 关系 (EXTRACTED)
EDGE_CALLS = "calls"        # 函数/方法调用 (INFERRED, 名字解析)
EDGE_INHERITS = "inherits"  # 类继承 (EXTRACTED)
EDGE_CONTAINS = "contains"  # 模块包含符号 / 类包含方法 (结构)


@dataclass
class KGNode:
    """知识图谱节点: 模块 / 类 / 函数。"""

    node_id: str                    # 全局唯一 (如 "tuan_cli.core.agent.Agent.run")
    kind: str                       # module / class / function / method
    name: str                       # 短名
    file: str = ""                  # 相对路径
    lineno: int = 0
    doc: str = ""                   # 首行 docstring (摘要)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.node_id, "kind": self.kind, "name": self.name,
                "file": self.file, "line": self.lineno, "doc": self.doc}


@dataclass
class KGEdge:
    """知识图谱边: 有向、带类型、带置信度标签 (EXTRACTED/INFERRED)。"""

    src: str
    dst: str
    kind: str
    confidence: str = "EXTRACTED"   # EXTRACTED (显式) / INFERRED (推断)

    def to_dict(self) -> dict[str, Any]:
        return {"src": self.src, "dst": self.dst, "kind": self.kind,
                "confidence": self.confidence}


class KnowledgeGraph:
    """符号级代码知识图谱 (构建 + 查询 + 社区检测)。"""

    def __init__(self) -> None:
        self.nodes: Dict[str, KGNode] = {}
        self.edges: List[KGEdge] = []
        self._out_adj: Dict[str, List[KGEdge]] = defaultdict(list)
        self._in_adj: Dict[str, List[KGEdge]] = defaultdict(list)
        self.communities: Dict[str, int] = {}  # node_id -> 社区号

    # -- 构建 --

    def add_node(self, node: KGNode) -> None:
        if node.node_id not in self.nodes:
            self.nodes[node.node_id] = node

    def add_edge(self, edge: KGEdge) -> None:
        if edge.src in self.nodes and edge.dst in self.nodes and edge.src != edge.dst:
            self.edges.append(edge)
            self._out_adj[edge.src].append(edge)
            self._in_adj[edge.dst].append(edge)

    # -- 统计 / 查询 --

    def degree(self, node_id: str) -> int:
        return len(self._out_adj.get(node_id, [])) + len(self._in_adj.get(node_id, []))

    def god_nodes(self, top: int = 10) -> List[Tuple[str, int]]:
        """度数最高的枢纽符号 (最核心/最耦合的抽象)。"""
        ranked = sorted(self.nodes, key=lambda n: self.degree(n), reverse=True)
        return [(n, self.degree(n)) for n in ranked[:top] if self.degree(n) > 0]

    def search(self, keyword: str, limit: int = 20) -> List[KGNode]:
        """按关键词搜索节点 (名称/docstring 匹配)。"""
        kw = (keyword or "").strip().lower()
        if not kw:
            return []
        hits = [n for n in self.nodes.values()
                if kw in n.name.lower() or kw in n.doc.lower()
                or kw in n.node_id.lower()]
        return hits[:limit]

    def explain(self, concept: str) -> dict[str, Any]:
        """解释一个概念: 命中节点 + 其入/出边 (谁用它 / 它用谁)。"""
        matches = self.search(concept, limit=5)
        if not matches:
            return {"concept": concept, "found": False, "nodes": []}
        out = []
        for node in matches:
            out.append({
                "node": node.to_dict(),
                "uses": [{"to": e.dst, "kind": e.kind}
                         for e in self._out_adj.get(node.node_id, [])][:10],
                "used_by": [{"from": e.src, "kind": e.kind}
                            for e in self._in_adj.get(node.node_id, [])][:10],
                "community": self.communities.get(node.node_id),
            })
        return {"concept": concept, "found": True, "nodes": out}

    def path(self, src_concept: str, dst_concept: str) -> Optional[List[str]]:
        """在图上找两个概念间的最短路径 (BFS), 返回 node_id 序列或 None。"""
        srcs = [n.node_id for n in self.search(src_concept, limit=1)]
        dsts = {n.node_id for n in self.search(dst_concept, limit=3)}
        if not srcs or not dsts:
            return None
        start = srcs[0]
        # BFS (无向: 出边+入边都走, 便于发现关联)
        visited = {start}
        queue: deque = deque([[start]])
        while queue:
            current = queue.popleft()
            tail = current[-1]
            if tail in dsts:
                return list(current)
            neighbors = [e.dst for e in self._out_adj.get(tail, [])] + \
                        [e.src for e in self._in_adj.get(tail, [])]
            for nb in neighbors:
                if nb not in visited:
                    visited.add(nb)
                    queue.append(current + [nb])
        return None

    # -- 社区检测 (标签传播, 近似 Leiden) --

    def path_with_confidence(self, src_concept: str, dst_concept: str) -> Optional[dict]:
        """带置信度的最短路径 (对标 graphify: path confidence = 最弱一跳)。

        返回 {path: [node_id...], confidence: EXTRACTED|INFERRED, weakest_hop: {...}}。
        路径置信度 = 沿途所有边里最弱的那条 (只要有 INFERRED 边, 整体即 INFERRED)。
        这比"有无路径"更诚实: 跨文件调用推断出的边会拉低整条路径的可信度。
        """
        p = self.path(src_concept, dst_concept)
        if p is None:
            return None
        # 收集路径上每条边的置信度 (取任一方向)
        hops = []
        for a, b in zip(p, p[1:]):
            edge = next((e for e in self._out_adj.get(a, []) if e.dst == b), None) or \
                   next((e for e in self._in_adj.get(b, []) if e.src == a), None)
            conf = edge.confidence if edge else "INFERRED"
            kind = edge.kind if edge else "?"
            hops.append({"from": a, "to": b, "kind": kind, "confidence": conf})
        # 最弱一跳: INFERRED 优先于 EXTRACTED
        weakest = next((h for h in hops if h["confidence"] == "INFERRED"),
                       hops[0] if hops else {})
        overall = "INFERRED" if any(h["confidence"] == "INFERRED" for h in hops) \
            else "EXTRACTED"
        return {"path": p, "confidence": overall, "weakest_hop": weakest, "hops": hops}

    def modularity(self) -> float:
        """计算当前社区划分的模块度 Q (越大越好, 对标 Leiden 质量指标)。

        Q = (1/2m) Σ_ij [A_ij - k_i*k_j/(2m)] δ(c_i, c_j)
        纯 stdlib, 无向图; 无社区/无边返回 0。
        """
        m2 = 2.0 * len(self.edges)  # 2m
        if m2 <= 0 or not self.communities:
            return 0.0
        # 无向度数
        deg: Dict[str, int] = defaultdict(int)
        for e in self.edges:
            deg[e.src] += 1
            deg[e.dst] += 1
        q = 0.0
        for e in self.edges:
            ci, cj = self.communities.get(e.src), self.communities.get(e.dst)
            if ci is not None and ci == cj:
                q += 2.0 * (1.0 - (deg[e.src] * deg[e.dst]) / m2)
        return q / m2

    def detect_communities(self, iterations: int = 10) -> int:
        """标签传播社区检测: 每节点初始自成一社, 迭代把自己改成邻居最多的标签。

        纯 stdlib, 近似 graphify 的 Leiden 社区划分 (无需外部图算法库)。
        返回社区数量。
        """
        label = {n: n for n in self.nodes}
        # 预构建无向邻接 (出+入)
        adj: Dict[str, Set[str]] = defaultdict(set)
        for e in self.edges:
            adj[e.src].add(e.dst)
            adj[e.dst].add(e.src)
        for _ in range(max(1, iterations)):
            changed = False
            for node in self.nodes:
                neighbors = adj.get(node)
                if not neighbors:
                    continue
                counts = Counter(label[nb] for nb in neighbors)
                # 取邻居中最常见的标签 (平票保留当前)
                best_label, best_count = label[node], counts.get(label[node], 0)
                for lbl, cnt in counts.items():
                    if cnt > best_count:
                        best_label, best_count = lbl, cnt
                if best_label != label[node]:
                    label[node] = best_label
                    changed = True
            if not changed:
                break
        # 规范化社区号 (0..k-1)
        remap: Dict[str, int] = {}
        for node in self.nodes:
            lbl = label[node]
            if lbl not in remap:
                remap[lbl] = len(remap)
            self.communities[node] = remap[lbl]
        return len(remap)

    def community_members(self, community_id: int) -> List[str]:
        return [n for n, c in self.communities.items() if c == community_id]

    # -- 导出 --

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [n.to_dict() for n in self.nodes.values()],
            "edges": [e.to_dict() for e in self.edges],
            "communities": dict(self.communities),
            "stats": {
                "node_count": len(self.nodes),
                "edge_count": len(self.edges),
                "community_count": len(set(self.communities.values())),
                "modularity": round(self.modularity(), 4),
            },
        }

    def to_dot(self) -> str:
        lines = ["digraph KG {", "    rankdir=LR;", "    node [shape=box,fontsize=10];"]
        for n in self.nodes.values():
            lines.append(f'    "{n.node_id}" [label="{n.name}"];')
        for e in self.edges:
            lines.append(f'    "{e.src}" -> "{e.dst}" [label="{e.kind}"];')
        lines.append("}")
        return "\n".join(lines)

    def to_mermaid(self) -> str:
        lines = ["graph LR"]
        for e in self.edges[:200]:  # 限制规模
            s = self.nodes[e.src].name.replace('"', "'")
            d = self.nodes[e.dst].name.replace('"', "'")
            lines.append(f'    {s} -->|{e.kind}| {d}')
        return "\n".join(lines)

    def summarize_for_agents(self, *, max_god: int = 10, max_chars: int = 1600) -> str:
        """生成面向 AI agent 的紧凑代码地图 (供团队协作共享上下文)。

        输出: 规模统计 + 最核心枢纽符号 (god nodes) + 社区分布概览。控制在
        max_chars 内, 可直接塞进 agent 的 prompt / 共享黑板, 让多个 agent 对
        代码库有一致理解 (替代各自盲目 grep)。
        """
        if not self.nodes:
            return "(代码库为空, 无可共享的图谱)"
        stats = (f"代码库知识图谱: {len(self.nodes)} 符号 / {len(self.edges)} 关系 / "
                 f"{len(set(self.communities.values()))} 子系统")
        lines = [stats, "", "核心枢纽 (最常被依赖/调用的符号):"]
        for nid, deg in self.god_nodes(max_god):
            node = self.nodes.get(nid)
            doc = f" — {node.doc[:50]}" if node and node.doc else ""
            lines.append(f"  · {nid} (度数 {deg}){doc}")
        # 社区概览 (每个子系统取代表符号)
        if self.communities:
            lines.append("")
            lines.append("子系统 (社区) 概览:")
            by_comm: Dict[int, List[str]] = defaultdict(list)
            for nid, c in self.communities.items():
                by_comm[c].append(nid)
            for cid in sorted(by_comm)[:8]:
                members = by_comm[cid]
                sample = ", ".join(sorted(members, key=len)[:4])
                lines.append(f"  子系统 {cid} ({len(members)} 符号): {sample}")
        text = "\n".join(lines)
        return text[:max_chars]


# ---------------------------------------------------------------------------
# 构建: 遍历 Python 文件, 用 ast 抽取符号与关系
# ---------------------------------------------------------------------------

def _module_id(rel_path: str) -> str:
    """文件相对路径 → 模块 node_id (tuan/cli/x.py → tuan.cli.x)。"""
    p = rel_path.replace("\\", "/")
    if p.endswith(".py"):
        p = p[:-3]
    if p.endswith("/__init__"):
        p = p[: -len("/__init__")]
    return p.replace("/", ".")


def _first_doc_line(node: Any) -> str:
    doc = ast.get_docstring(node) or ""
    return doc.strip().splitlines()[0][:100] if doc.strip() else ""


def _collect_symbols(tree: ast.Module, module_id: str, rel_path: str) -> Tuple[List[KGNode], List[KGEdge], List[Tuple[str, str]]]:
    """从一个模块 AST 抽取类/函数节点 + contains 边 + inherits 候选。

    inherits 返回为 (类node_id, 基类短名) 列表 —— 需在第二遍用全局 short_index
    解析成跨文件 node_id (跨文件继承的基类此刻可能尚未加入图中)。
    """
    nodes: List[KGNode] = []
    edges: List[KGEdge] = []
    pending_inherits: List[Tuple[str, str]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            cid = f"{module_id}.{node.name}"
            nodes.append(KGNode(cid, "class", node.name, rel_path, node.lineno,
                                _first_doc_line(node)))
            edges.append(KGEdge(module_id, cid, EDGE_CONTAINS))
            # 继承 (延后解析, 见 build_graph 第二遍)
            for base in node.bases:
                bname = _name_of(base)
                if bname:
                    pending_inherits.append((cid, bname))
            # 方法
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    mid = f"{cid}.{item.name}"
                    nodes.append(KGNode(mid, "method", item.name, rel_path,
                                        item.lineno, _first_doc_line(item)))
                    edges.append(KGEdge(cid, mid, EDGE_CONTAINS))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fid = f"{module_id}.{node.name}"
            nodes.append(KGNode(fid, "function", node.name, rel_path,
                                node.lineno, _first_doc_line(node)))
            edges.append(KGEdge(module_id, fid, EDGE_CONTAINS))
    return nodes, edges, pending_inherits


def _name_of(expr: ast.AST) -> str:
    """从 AST 表达式取简单名字 (Name / Attribute 末段)。"""
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return expr.attr
    return ""


def _collect_imports(tree: ast.AST, module_id: str) -> List[KGEdge]:
    """抽取 import 边 (模块 → 被导入模块)。"""
    edges: List[KGEdge] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                edges.append(KGEdge(module_id, alias.name, EDGE_IMPORTS))
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                edges.append(KGEdge(module_id, node.module, EDGE_IMPORTS))
    return edges


def _import_bindings(tree: ast.Module) -> Dict[str, str]:
    """模块级 import 绑定: 名字 → 被绑定到的模块/符号 (用于精确解析限定符)。

    返回形如 {"util": "util", "Base": "base.Base", "np": "numpy"} 的映射:
      * ``import util``            → "util" → "util"
      * ``from base import Base``  → "Base" → "base.Base"
      * ``from base import Base as B`` → "B" → "base.Base"
    仅处理模块顶层 import (覆盖绝大多数真实代码; 函数内 import 罕见, 跳过)。
    """
    bindings: Dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                # import a.b.c → 顶层绑定 "a" → "a.b.c"
                top = alias.name.split(".")[0]
                bindings[top] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                if alias.name == "*":
                    continue
                # from pkg.mod import Name → Name → pkg.mod.Name
                bindings[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bindings


def _collect_calls(tree: ast.AST, module_id: str) -> List[Tuple[str, str]]:
    """抽取调用目标候选 (src_node_id, 目标限定符)。

    返回 (源 node_id, 目标限定符) 列表, 源 node_id 是**包含该调用的最近函数/
    方法** (顶层/模块级调用则退回模块), 限定符是"尽量精确"的目标描述:
      * ``util.helper()`` (Attribute, Name 基) → 限定符 "util.helper";
      * ``helper()`` (Name) → 限定符 "helper", 待第二遍按作用域/短名解析;
      * ``self.foo()`` / ``cls.foo()`` → 方法调用, 无法静态解析所属类, 跳过;
      * ``obj.bar()`` (obj 非模块名) → 无法确定 obj 类型, 跳过, 不造假边。

    与旧版 (只取末段短名、且源一律为模块) 不同, 这里保留完整限定符并在
    第二遍结合 import 绑定精确解析, 避免跨模块同名函数被错误连接到第一个
    定义; 同时把边挂在真正的调用者 (函数/方法) 上, 而非笼统挂模块。

    实现用带作用域栈的递归遍历 (O(n)), 比 ast.walk + 祖先查找更准确也更高效。
    """
    edges: List[Tuple[str, str]] = []

    def visit(node: ast.AST, scope: str) -> None:
        """递归遍历, ``scope`` 是最近外层函数/类的 node_id (空串=模块级)。"""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Call):
                qualifier = _call_qualifier(child)
                if qualifier:
                    edges.append((scope or module_id, qualifier))
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nxt = f"{scope}.{child.name}" if scope else f"{module_id}.{child.name}"
                visit(child, nxt)
            elif isinstance(child, ast.ClassDef):
                nxt = f"{scope}.{child.name}" if scope else f"{module_id}.{child.name}"
                visit(child, nxt)
            else:
                visit(child, scope)

    visit(tree, "")
    return edges


def _call_qualifier(call: ast.Call) -> str:
    """从一个 Call 取"尽量精确"的目标限定符; 无法静态确定则返回 ""。"""
    func = call.func
    if isinstance(func, ast.Attribute):
        base = func.value
        if not isinstance(base, ast.Name):
            return ""
        base_name = base.id
        if base_name in ("self", "cls"):
            return ""
        qualifier = f"{base_name}.{func.attr}"
        return qualifier if len(qualifier) > 2 else ""
    if isinstance(func, ast.Name):
        return func.id if len(func.id) > 2 else ""
    return ""


def _resolve_qualified(qualifier: str, bindings: Dict[str, str], module_id: str,
                       nodes: Dict[str, KGNode]) -> str:
    """把调用限定符解析成 node_id, 解析不出返回 ""。

    解析优先级 (精确优先, 避免跨模块同名函数被连到第一个定义):
      1. 带 ``.`` 的限定符 (如 ``util.helper``): 头部名走 import 绑定解析。
         ``import util`` / ``import util.mod`` 都绑定 ``util`` → 基础模块
         ``util``, 候选 ``util.helper`` 查节点; 绑定未命中时按模块路径直查。
         解析不出即放弃, **不回落短名** —— 旧实现此处落到全局 short_index,
         把调用连到同名函数的第一个定义, 产生虚假 calls 边, 误导 agent 问答。
      2. 裸名字 (如 ``helper``): 优先解析为本模块成员 (``<module>.helper``);
         其次查 import 绑定 (``from util import helper`` → ``util.helper``);
         都不是则不建边 —— 无法静态确定的调用宁可缺失, 也不造假边。
    """
    if "." in qualifier:
        head, _, tail = qualifier.partition(".")
        bound = bindings.get(head)
        if bound:
            # import util 与 import util.mod 都把 "util" 绑到基础包; 调用
            # util.helper 引用的是包 util 的属性, 与 import 的深度无关。
            base = bound.split(".")[0]
            candidate = f"{base}.{tail}"
            if candidate in nodes:
                return candidate
        else:
            # 无绑定信息: 按模块路径直查 (调用方模块与目标模块同名情形)
            if qualifier in nodes:
                return qualifier
        return ""
    # 裸名字: 本模块成员优先
    local = f"{module_id}.{qualifier}"
    if local in nodes:
        return local
    # 经 import 绑定解析 (from util import helper → 直接命中 util.helper)
    bound = bindings.get(qualifier)
    if bound and bound in nodes:
        return bound
    return ""


def build_graph(workspace: str, *, max_files: int = 500,
                include_calls: bool = True) -> KnowledgeGraph:
    """从工作区构建知识图谱。单文件解析失败跳过 (fail-safe)。"""
    kg = KnowledgeGraph()
    root = Path(workspace)
    if not root.exists():
        return kg

    # 先收集全部候选再截断: rglob 的遍历顺序依赖底层文件系统实现, 若中途
    # break, 被选中的子集会随遍历顺序漂移 —— 同一工作区两次构建会得到不同
    # 图谱, 破坏多 agent 协作所依赖的"图谱一致性"。排序后截断使结果确定可复现。
    py_files: List[Path] = []
    for p in root.rglob("*.py"):
        if any(part in _SKIP_DIRS for part in p.parts):
            continue
        py_files.append(p)
    py_files = sorted(py_files)[:max_files]

    # 第一遍: 模块 + 符号节点 + contains 边 (inherits/calls 候选延后解析)
    pending_calls: List[Tuple[ast.Module, str, Dict[str, str]]] = []
    pending_inherits: List[Tuple[str, str]] = []
    # v53: imports 边必须延后到第二遍 —— 第一遍时 rglob 顺序不保证被导入
    # 模块已注册为节点, add_edge 会静默丢弃目标未就绪的边 (跨文件 import
    # 关系凭文件遍历顺序时有时无)。与 inherits/calls 同口径统一解析。
    pending_imports: List[Tuple[ast.Module, str]] = []
    for path in py_files:
        try:
            rel = str(path.relative_to(root)).replace("\\", "/")
            src = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        module_id = _module_id(rel)
        kg.add_node(KGNode(module_id, "module", module_id.split(".")[-1], rel, 1))
        sym_nodes, sym_edges, sym_inherits = _collect_symbols(tree, module_id, rel)
        for n in sym_nodes:
            kg.add_node(n)
        for e in sym_edges:
            kg.add_edge(e)
        pending_imports.append((tree, module_id))
        pending_inherits.extend(sym_inherits)
        if include_calls:
            pending_calls.append((tree, module_id, _import_bindings(tree)))

    # 第二遍: 建 短名 → node_id 索引, 解析 inherits + calls (需所有节点就绪)
    short_index: Dict[str, str] = {}
    for n in kg.nodes.values():
        short_index.setdefault(n.name, n.node_id)
    # inherits 边 (跨文件基类经短名解析)
    for cls_id, base_name in pending_inherits:
        target = short_index.get(base_name)
        if target:
            kg.add_edge(KGEdge(cls_id, target, EDGE_INHERITS, "INFERRED"))
    # imports 边 (EXTRACTED, 显式; 所有模块节点就绪后再挂, 不依赖遍历顺序)
    for tree, module_id in pending_imports:
        for e in _collect_imports(tree, module_id):
            if e.dst in kg.nodes:
                kg.add_edge(e)
    # calls 边: 结合 import 绑定精确解析限定符, 避免跨模块同名函数误连。
    if include_calls:
        for tree, module_id, bindings in pending_calls:
            for src, qualifier in _collect_calls(tree, module_id):
                target = _resolve_qualified(qualifier, bindings, module_id, kg.nodes)
                if target:
                    kg.add_edge(KGEdge(src, target, EDGE_CALLS, "INFERRED"))

    kg.detect_communities()
    return kg
