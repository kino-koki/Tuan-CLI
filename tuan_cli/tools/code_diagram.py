"""深度融入 - CodeArts 代码图生成器 (Python AST 重写)。

能力参考: F:\\CodeArts Agent\\resources\\app\\extensions\\vscode-codebot
  dist\\assets\\{architectureDiagram,classDiagram,sequenceDiagram,flowDiagram,
  blockDiagram,c4Diagram}-*.js (CodeArts 代码可视化图生成器, 输出 Mermaid)。

本模块用 Python 标准库 ast 实现真实代码图生成 (Mermaid 输出)：
  - class_diagram       : 类图 (类/方法/继承/属性)
  - sequence_diagram    : 时序图 (函数体内调用顺序)
  - architecture_diagram: 架构图 (包/模块依赖)
  - flow_diagram        : 流程图 (控制流 if/for/while)
"""
from __future__ import annotations

import ast
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

_DIAG_TYPES = ["class", "sequence", "architecture", "flow"]


# ---------------- AST 解析 ----------------

def _load_py(path: Path) -> Optional[ast.AST]:
    try:
        return ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError):
        return None


def _qual(node: ast.AST) -> str:
    """把节点转成 'Class.method' 形式。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_qual(node.value)}.{node.attr}"
    return "?"


# ---------------- 类图 ----------------

def class_diagram(source: str, path: str = "file.py") -> str:
    tree = ast.parse(source)
    lines: List[str] = ["classDiagram"]
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        cls = node.name
        bases = ", ".join(_qual(b) for b in node.bases if isinstance(b, (ast.Name, ast.Attribute)))
        if bases:
            lines.append(f"  {cls} <|-- {bases.split(',')[0].strip()}")
        lines.append(f"  class {cls} {{")
        # 属性 (self.x = ...)
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                lines.append(f"    +{item.target.id} : {ast.unparse(item.annotation) if item.annotation else 'Any'}")
            elif isinstance(item, ast.Assign):
                for t in item.targets:
                    if isinstance(t, ast.Name):
                        lines.append(f"    +{t.id} : Any")
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = ", ".join(a.arg for a in item.args.args[1:])
                ret = ast.unparse(item.returns) if item.returns else "void"
                lines.append(f"    +{item.name}({args}) {ret}")
        lines.append("  }")
    return "\n".join(lines)


# ---------------- 时序图 ----------------

def sequence_diagram(source: str, func: Optional[str] = None, path: str = "file.py") -> str:
    tree = ast.parse(source)
    functions: List[ast.FunctionDef | ast.AsyncFunctionDef] = [
        n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not functions:
        return "sequenceDiagram\n  %% 未找到函数"
    target = None
    if func:
        target = next((f for f in functions if f.name == func), None)
    fn = target or functions[0]
    lines: List[str] = ["sequenceDiagram", f"  participant M as {fn.name}"]
    seen = set()
    for call in ast.walk(fn):
        if isinstance(call, ast.Call):
            callee = _qual(call.func)
            if callee == "?" or "." not in callee:
                continue
            obj, meth = callee.rsplit(".", 1)
            if (obj, meth) not in seen:
                seen.add((obj, meth))
                lines.append(f"  M->>+{obj}: {meth}()")
    return "\n".join(lines)


# ---------------- 架构图 ----------------

def architecture_diagram(root: Path) -> str:
    """包/模块依赖架构图。"""
    mods: Dict[str, List[str]] = {}
    for p in root.rglob("*.py"):
        if "__pycache__" in str(p):
            continue
        try:
            rel = p.relative_to(root)
        except ValueError:
            continue
        pkg = ".".join(rel.parts[:-1]) if len(rel.parts) > 1 else "."
        tree = _load_py(p)
        if tree is None:
            continue
        found_deps = set()
        # v67: 下面三个循环的 n / deps 曾与后续同名变量复用 (n 先 ast.AST
        # 后 str, deps 先 set[str] 后 list[str]), 改名让形状各自独立。
        for ast_node in ast.walk(tree):
            if isinstance(ast_node, ast.Import):
                for a in ast_node.names:
                    found_deps.add(a.name.split(".")[0])
            elif isinstance(ast_node, ast.ImportFrom):
                if ast_node.module:
                    found_deps.add(ast_node.module.split(".")[0])
        mods.setdefault(pkg, [])
        mods[pkg].extend(sorted(found_deps))
    lines = ["flowchart LR"]
    nodes = {p for p in mods if p != "."} | {d for dep_list in mods.values() for d in dep_list}
    for node_name in sorted(nodes):
        lines.append(f"  {node_name.replace('.', '_')}[\"{node_name}\"]")
    for pkg, dep_list in mods.items():
        for d in dep_list:
            if d in nodes:
                src = (pkg if pkg != "." else "root").replace(".", "_")
                lines.append(f"  {src} --> {d.replace('.', '_')}")
    return "\n".join(lines)


# ---------------- 流程图 ----------------

def flow_diagram(source: str, func: Optional[str] = None) -> str:
    tree = ast.parse(source)
    fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not fns:
        return "flowchart TD\n  A[无函数]"
    fn = next((f for f in fns if f.name == func), fns[0]) if func else fns[0]
    lines: List[str] = ["flowchart TD", f"  start([{fn.name}]) --> s0"]
    idx = 0
    for n in ast.walk(fn):
        if isinstance(n, ast.If):
            lines.append(f"  s{idx}[if] --> cond{idx}{{条件}}")
            lines.append(f"  cond{idx} -- 是 --> then{idx}[then]")
            lines.append(f"  cond{idx} -- 否 --> else{idx}[else]")
            idx += 1
        elif isinstance(n, (ast.For, ast.AsyncFor)):
            lines.append(f"  s{idx}[loop: {ast.unparse(n.iter)[:30]}]")
            idx += 1
        elif isinstance(n, (ast.While,)):
            lines.append(f"  s{idx}[while]")
            idx += 1
        elif isinstance(n, ast.Call):
            callee = _qual(n.func)
            if callee != "?":
                lines.append(f"  s{idx}[call {callee}]")
                idx += 1
    lines.append(f"  s{idx} --> end([返回])")
    return "\n".join(lines)


# ---------------- 工具 ----------------

class CodeDiagramPlugin(Plugin):
    """CodeArts 代码图生成器插件。"""

    name = "deep_integration.code_diagram"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="code_diagram",
            description=("生成代码图 (Mermaid)。类型: class/sequence/architecture/flow。"
                         "参数 type/source/path/func。"),
            parameters={"type": "object", "properties": {
                "type": string_prop("图类型: class|sequence|architecture|flow"),
                "source": string_prop("源代码 (class/sequence/flow 用)"),
                "path": string_prop("目录或文件路径 (architecture 用)"),
                "func": string_prop("函数名 (sequence/flow 限定)"),
            }, "required": ["type"]},
            handler=self._handler, group="code_diagram",
        ))

    def _handler(self, ctx: ToolContext, type: str = "", source: str = "",
                 path: str = "", func: str = "", **kw) -> str:
        t = (type or "class").lower()
        if t not in _DIAG_TYPES:
            return f"错误：不支持的图类型 {t}（支持: {', '.join(_DIAG_TYPES)}）"
        try:
            if t == "architecture":
                p = Path(path) if path else Path(ctx.workspace or ".").resolve()
                if p.is_file():
                    p = p.parent
                return architecture_diagram(p)
            if not source.strip():
                # v67: 旧写法 Path|str 联合, 空串分支下 .is_file()/read_text()
                # 在 str 上不存在 (类型不诚实); 用 Optional[Path] 表达真形状。
                src_path: Optional[Path] = Path(path) if path else None
                if src_path is not None and src_path.is_file():
                    source = src_path.read_text(encoding="utf-8", errors="replace")
                else:
                    return "错误：需要 source 或 path 指向 Python 文件"
            if t == "class":
                return class_diagram(source, path)
            if t == "sequence":
                return sequence_diagram(source, func, path)
            return flow_diagram(source, func)
        except Exception as e:  # noqa: BLE001
            # v67: 本方法参数名 type 遮蔽内建 type(), 旧写法在
            # except 块里调用 type(e) 会抛 TypeError 逃出异常处理 →
            # 工具崩溃而不是返回友好错误。改用 e.__class__.__name__。
            return f"错误：{e.__class__.__name__}: {e}"


__all__ = ["CodeDiagramPlugin", "class_diagram", "sequence_diagram",
           "architecture_diagram", "flow_diagram"]
