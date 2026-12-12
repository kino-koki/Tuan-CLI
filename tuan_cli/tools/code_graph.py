"""代码依赖图工具：生成代码依赖关系的可视化图谱。

能力:
- 生成模块依赖图
- 生成符号依赖图
- 支持多种输出格式 (DOT, Mermaid, JSON)
- 帮助用户理解代码库架构和依赖关系
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop


def _get_python_files(ctx: ToolContext, path: str = ".") -> list[Path]:
    """获取指定路径下的所有Python文件。"""
    root = Path(ctx.workspace) / path
    if not root.exists():
        return []
    
    files: list[Path] = []
    skip_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__",
                 ".tox", ".mypy_cache", ".pytest_cache", "dist", "build"}
    
    for current, dirs, filenames in os.walk(root):
        # 跳过不需要的目录
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for fname in filenames:
            if fname.endswith(".py"):
                files.append(Path(current) / fname)
    
    return files


def _extract_imports(file_path: Path) -> list[str]:
    """从Python文件中提取导入的模块。"""
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        return []
    
    try:
        tree = ast.parse(content)
    except SyntaxError:
        # 如果语法解析失败，尝试使用正则表达式作为后备方案
        imports = []
        lines = content.splitlines()
        for line in lines:
            line = line.strip()
            if line.startswith("import ") or line.startswith("from "):
                # 简单处理import语句
                if line.startswith("import "):
                    modules = line[7:].split(",")
                    for module in modules:
                        module = module.strip().split()[0]  # 取第一部分（可能有as）
                        if module:
                            imports.append(module)
                elif line.startswith("from "):
                    parts = line.split()
                    if len(parts) >= 2 and parts[0] == "from":
                        module = parts[1]
                        if module and not module.startswith("."):
                            imports.append(module)
        return imports
    
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:  # 可能为None（如from . import something）
                imports.append(node.module)
    
    return imports


def _build_dependency_graph(files: list[Path], workspace: Path) -> dict[str, list[str]]:
    """构建依赖图。"""
    graph: dict[str, list[str]] = {}
    
    for file_path in files:
        try:
            rel_path = str(file_path.relative_to(workspace))
        except ValueError:
            # 如果文件不在工作区内，跳过
            continue
        
        imports = _extract_imports(file_path)
        # 将导入转换为相对路径或保持为模块名
        graph[rel_path] = imports
    
    return graph


def _generate_dot(graph: dict[str, list[str]]) -> str:
    """生成DOT格式的依赖图。"""
    lines = ["digraph CodeDependency {", "    rankdir=LR;", "    node [shape=box];"]
    
    # 添加节点
    for file_path in graph.keys():
        # 简化节点名称，仅保留文件名
        node_name = Path(file_path).name.replace(".py", "")
        # 转义特殊字符
        safe_name = node_name.replace("-", "_").replace(".", "_")
        lines.append(f'    "{safe_name}" [label="{node_name}"];')
    
    # 添加边
    for file_path, imports in graph.items():
        from_name = Path(file_path).name.replace(".py", "")
        from_safe = from_name.replace("-", "_").replace(".", "_")
        
        for imp in imports:
            # 尝试将导入转换为文件路径
            to_file = None
            # 检查是否是相对导入
            if imp.replace(".", "/").endswith(".py"):
                to_file = Path(imp)
            else:
                # 尝试添加.py后缀
                to_file = Path(f"{imp.replace('.', '/')}.py")
            
            # 查找匹配的文件
            found = False
            for file_path in graph.keys():
                if str(Path(file_path).name) == str(to_file.name):
                    to_name = Path(file_path).name.replace(".py", "")
                    to_safe = to_name.replace("-", "_").replace(".", "_")
                    lines.append(f'    "{from_safe}" -> "{to_safe}";')
                    found = True
                    break
            
            # 如果没有找到对应的文件，创建一个外部依赖节点
            if not found:
                imp_safe = imp.replace("-", "_").replace(".", "_")
                lines.append(f'    "{imp_safe}" [label="{imp}", shape=ellipse, style=dashed];')
                lines.append(f'    "{from_safe}" -> "{imp_safe}";')
    
    lines.append("}")
    return "\n".join(lines)


def _generate_mermaid(graph: dict[str, list[str]]) -> str:
    """生成Mermaid格式的依赖图。"""
    lines = ["graph LR"]
    
    # 添加节点和边
    for file_path, imports in graph.items():
        from_name = Path(file_path).name.replace(".py", "")
        from_safe = from_name.replace("-", "_").replace(".", "_")
        
        # 确保节点被定义
        lines.append(f'    {from_safe}["{from_name}"]')
        
        for imp in imports:
            # 尝试将导入转换为文件路径
            to_file = None
            if imp.replace(".", "/").endswith(".py"):
                to_file = Path(imp)
            else:
                to_file = Path(f"{imp.replace('.', '/')}.py")
            
            # 查找匹配的文件
            found = False
            for file_path2 in graph.keys():
                if str(Path(file_path2).name) == str(to_file.name):
                    to_name = Path(file_path2).name.replace(".py", "")
                    to_safe = to_name.replace("-", "_").replace(".", "_")
                    lines.append(f'    {from_safe} --> {to_safe}["{to_name}"]')
                    found = True
                    break
            
            # 如果没有找到对应的文件，创建一个外部依赖节点
            if not found:
                imp_safe = imp.replace("-", "_").replace(".", "_")
                lines.append(f'    {imp_safe}["{imp}"]')
                lines.append(f'    {from_safe} --> {imp_safe}')
    
    return "\n".join(lines)


def code_dependency_graph(
    ctx: ToolContext,
    path: str = ".",
    format: str = "dot",
    max_nodes: int = 50
) -> str:
    """生成代码依赖图。
    
    Args:
        ctx: 工具上下文
        path: 要分析的路径（相对于工作区），默认为工作区根目录
        format: 输出格式，可选 "dot", "mermaid", "json"
        max_nodes: 最大节点数，防止图过大
        
    Returns:
        依赖图的字符串表示
    """
    # 获取Python文件
    files = _get_python_files(ctx, path)
    
    if not files:
        return "[提示] 未找到Python文件"
    
    # 限制文件数量以防止图过大
    if len(files) > max_nodes:
        files = files[:max_nodes]
        note = f"\n[注意: 仅显示前 {max_nodes} 个文件，共找到 {len(_get_python_files(ctx, path))} 个文件]"
    else:
        note = ""
    
    # 构建依赖图
    graph = _build_dependency_graph(files, Path(ctx.workspace))
    
    # 生成指定格式的输出
    if format == "dot":
        result = _generate_dot(graph)
    elif format == "mermaid":
        result = _generate_mermaid(graph)
    elif format == "json":
        result = json.dumps(graph, indent=2, ensure_ascii=False)
    else:
        return f"[错误] 不支持的格式: {format}。支持的格式: dot, mermaid, json"
    
    return result + note


def _resolve(ctx: ToolContext, path: str) -> Path:
    workspace = Path(ctx.workspace).resolve()
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = workspace / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(workspace)
    except ValueError as exc:
        raise ValueError(f"路径必须位于工作区内: {path}") from exc
    return resolved


def _write_artifact(root: Path, name: str, body: str) -> Path:
    """安全写工作区内的导出产物 (graph.json / graph.svg / graph.html)。

    ``root`` 已由 :func:`_resolve` 保证落在工具上下文工作区内, 故这里只需
    守住"产物名是普通文件名"这一边界 (无路径分隔/空字符, 防越界), 与全仓
    fail-safe 一致: 非法名抛 ValueError 而不写盘。
    """
    if name != Path(name).name or "/" in name or "\\" in name or "\0" in name:
        raise ValueError(f"非法产物名: {name}")
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    return target


def knowledge_graph_query(
    ctx: ToolContext,
    query: str = "",
    mode: str = "search",
    target: str = "",
    path: str = ".",
) -> str:
    """知识图谱查询 (对标 graphify 的 explain/path/god_nodes, 原生实现)。

    在代码库上构建符号级知识图谱, 然后按模式查询 —— 让 agent 用"图谱遍历"
    理解代码结构 (谁调用谁 / 依赖什么 / 最核心的枢纽), 代替盲目 grep。

    Args:
        ctx: 工具上下文。
        query: 查询关键词 (mode=search/explain 时用)。
        mode: search | explain | path | god_nodes | stats
        target: path 模式的目标概念 (query → target 的最短路径)。
        path: 分析的子目录 (相对工作区, 默认全库)。

    返回: 人可读的查询结果文本。
    """
    from ..context.knowledge_graph import build_graph

    root = _resolve(ctx, path)
    kg = build_graph(str(root), max_files=800)

    if mode == "stats":
        d = kg.to_dict()["stats"]
        return (f"知识图谱: {d['node_count']} 节点 / {d['edge_count']} 边 / "
                f"{d['community_count']} 社区 / 模块度 Q={d.get('modularity', 0):.3f}")

    if mode == "god_nodes":
        rows = kg.god_nodes(15)
        if not rows:
            return "无枢纽节点 (图谱为空或边太少)"
        lines = ["枢纽符号 (god nodes, 度数 = 入边+出边):"]
        for nid, deg in rows:
            node = kg.nodes.get(nid)
            doc = f"  — {node.doc[:60]}" if node and node.doc else ""
            lines.append(f"  {deg:>3}  {nid}{doc}")
        return "\n".join(lines)

    if mode == "search":
        if not query:
            return "[错误] search 模式需 query 关键词"
        hits = kg.search(query, limit=20)
        if not hits:
            return f"未找到匹配 '{query}' 的符号"
        lines = [f"匹配 '{query}' 的符号 ({len(hits)}):"]
        for n in hits:
            lines.append(f"  [{n.kind}] {n.node_id}  (社区 {kg.communities.get(n.node_id)})")
        return "\n".join(lines)

    if mode == "explain":
        if not query:
            return "[错误] explain 模式需 query 概念"
        r = kg.explain(query)
        if not r["found"]:
            return f"未找到概念 '{query}'"
        import json as _json
        return _json.dumps(r, ensure_ascii=False, indent=2)

    if mode == "path":
        if not query or not target:
            return "[错误] path 模式需 query 和 target"
        p = kg.path(query, target)
        if p is None:
            return f"'{query}' 与 '{target}' 之间无可达路径"
        return f"最短路径 ({len(p)} 跳): " + " → ".join(p)

    if mode in ("path_conf", "path-confidence"):
        if not query or not target:
            return "[错误] path_conf 模式需 query 和 target"
        pc = kg.path_with_confidence(query, target)
        if pc is None:
            return f"'{query}' 与 '{target}' 之间无可达路径"
        import json as _json
        return _json.dumps(pc, ensure_ascii=False, indent=2)

    if mode == "surprises":
        # 跨社区低度数"惊喜边": 暴露隐藏耦合 (对标 graphify surprise 分析)。
        from ..context.graph_export import detect_surprises

        su = detect_surprises(kg)
        if not su:
            return "未发现跨社区惊喜边 (图谱无社区划分或无跨社边)"
        lines = ["跨社区惊喜边 (本无关联的子系统被细线相连, 分数越高越意外):"]
        for s in su[:20]:
            lines.append(f"  {s.score:.3f}  {s.src}  ↔  {s.dst}")
        return "\n".join(lines)

    return f"[错误] 未知模式: {mode} (可用: search/explain/path/path_conf/god_nodes/stats/surprises)"


def knowledge_graph_export(
    ctx: ToolContext,
    fmt: str = "graph.json",
    path: str = ".",
    filename: str = "",
) -> str:
    """知识图谱可交付导出 (对标 graphify 的 graph.json + 可视化, 原生实现)。

    与只读的 :func:`knowledge_graph_query` 不同, 本工具**写产物文件**到工作区,
    故标记 read_only=False (Plan 模式不放行)。三种交付:
      * ``graph.json`` —— 版本化 schema (机器可读, 含节点/边/社区/stats);
      * ``graph.svg``  —— 自包含 SVG (无外部资源, 可嵌入或独立渲染);
      * ``graph.html`` —— 单文件交互式 HTML (滚轮缩放/拖拽/高亮邻居/点选详情,
                          零 CDN, 离线可用)。

    Args:
        ctx: 工具上下文。
        fmt: 交付格式: graph.json | graph.svg | graph.html (默认 graph.json)。
        path: 分析的子目录 (相对工作区, 默认全库)。
        filename: 产物文件名 (默认取 fmt 对应默认名, 如 graph.json)。

    返回: 写入结果的人可读摘要。
    """
    from ..context.knowledge_graph import build_graph
    from ..context.graph_export import (
        detect_surprises, force_layout, to_graph_json, to_html, to_svg,
    )

    import json as _json

    root = _resolve(ctx, path)
    kg = build_graph(str(root), max_files=800)
    fmt = fmt.lower()

    if fmt in ("graph.json", "json"):
        # 渲染就绪: 带力导向布局 pos + 意外连接 surprises (对齐 graphify 导出即视图)。
        data = to_graph_json(kg, layout=force_layout(kg),
                             surprises=detect_surprises(kg))
        body = _json.dumps(data, ensure_ascii=False, indent=2)
        out = filename or "graph.json"
        _write_artifact(root, out, body)
        return (f"已导出 {data['schema']} v{data['version']}: {data['stats']['node_count']} 节点 / "
                f"{data['stats']['edge_count']} 边 (含布局+意外连接) → {root}/{out}")
    if fmt in ("graph.svg", "svg"):
        body = to_svg(kg)
        out = filename or "graph.svg"
        _write_artifact(root, out, body)
        return f"已生成自包含 SVG ({len(body):,} 字节, 无外部依赖) → {root}/{out}"
    if fmt in ("graph.html", "html"):
        body = to_html(kg, surprises=detect_surprises(kg))
        out = filename or "graph.html"
        _write_artifact(root, out, body)
        return f"已生成单文件交互式 HTML ({len(body):,} 字节, 零 CDN) → {root}/{out}"

    return f"[错误] 未知格式: {fmt} (可用: graph.json / graph.svg / graph.html)"


class CodeGraphPlugin(Plugin):
    name = "tools.code_graph"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="code_dependency_graph",
            description="生成代码依赖关系图，支持DOT、Mermaid和JSON格式",
            parameters={
                "type": "object",
                "properties": {
                    "path": string_prop("要分析的路径 (相对于工作区), 默认工作区"),
                    "format": {"type": "string", "description": "输出格式: dot, mermaid, json (默认: dot)"},
                    "max_nodes": {"type": "integer", "description": "最大节点数 (默认: 50)"},
                },
                "required": [],
            },
            handler=code_dependency_graph, group="code", read_only=True,
        ))
        registry.register(Tool(
            name="knowledge_graph_query",
            description=("查询代码库知识图谱 (符号级: 类/函数/模块 + 调用/继承/依赖边)。"
                         "模式: search 搜符号 / explain 解释概念(谁用它/它用谁) / "
                         "path 两概念间最短路径 / god_nodes 最核心枢纽 / stats 规模统计 / "
                         "surprises 跨社区惊喜边(隐藏耦合)。"
                         "用图谱遍历理解代码结构, 代替盲目 grep。"),
            parameters={
                "type": "object",
                "properties": {
                    "query": string_prop("查询关键词 (search/explain 模式)"),
                    "mode": {"type": "string",
                             "description": "search|explain|path|path_conf|god_nodes|stats|surprises (默认 search)"},
                    "target": string_prop("path 模式的目标概念 (query→target)"),
                    "path": string_prop("分析的子目录 (相对工作区, 默认全库)"),
                },
                "required": [],
            },
            handler=knowledge_graph_query, group="code", read_only=True,
        ))
        registry.register(Tool(
            name="knowledge_graph_export",
            description=("导出代码库知识图谱为可交付产物 (写文件到工作区, 非只读): "
                         "fmt=graph.json 版本化 schema (机器可读) / graph.svg 自包含 SVG / "
                         "graph.html 单文件交互式 HTML (零 CDN, 离线可用)。"
                         "对标 graphify 的 graph.json + 可视化交付。"),
            parameters={
                "type": "object",
                "properties": {
                    "fmt": {"type": "string",
                            "description": "graph.json | graph.svg | graph.html (默认 graph.json)"},
                    "path": string_prop("分析的子目录 (相对工作区, 默认全库)"),
                    "filename": string_prop("产物文件名 (默认: graph.json / graph.svg / graph.html)"),
                },
                "required": [],
            },
            handler=knowledge_graph_export, group="code", read_only=False,
        ))
