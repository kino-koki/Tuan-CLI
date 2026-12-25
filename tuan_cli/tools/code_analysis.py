"""深度融入 - 代码分析工具 (Python 重写 Coze tree-sitter + CodeArts 代码分析能力)。

从 Coze (H:\\Coze) 的 tree-sitter WASM 和 CodeArts Agent 的代码分析技能参考提取,
用 Python 原生重写:
- 代码结构分析 (函数/类/导入/依赖)
- 语法检查 (基于正则 AST, 无需 tree-sitter)
- 语言检测
- 代码复杂度分析 (简化版)
- 符号提取 (imports/functions/classes)
"""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

# 语言文件扩展名映射
_LANG_EXT = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript",
    ".java": "java", ".go": "go", ".cpp": "cpp", ".c": "c",
    ".h": "c", ".hpp": "cpp", ".rs": "rust", ".rb": "ruby",
    ".php": "php", ".cs": "csharp", ".swift": "swift",
    ".kt": "kotlin", ".html": "html", ".css": "css",
    ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".sh": "bash", ".sql": "sql",
}


def detect_language(path: str) -> str:
    """检测文件的语言类型。"""
    ext = Path(path).suffix.lower()
    return _LANG_EXT.get(ext, "unknown")


def analyze_code(path: str, include_imports: bool = True,
                 include_functions: bool = True,
                 include_classes: bool = True) -> str:
    """分析代码文件: 函数/类/导入/复杂度。

    Args:
        path: 代码文件路径
        include_imports: 是否分析导入
        include_functions: 是否分析函数
        include_classes: 是否分析类
    """
    file_path = Path(path).expanduser()
    if not file_path.exists():
        return f"[错误] 文件不存在: {file_path}"

    lang = detect_language(str(file_path))
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"[错误] 读取失败: {exc}"

    result: Dict[str, Any] = {
        "file": str(file_path),
        "language": lang,
        "lines": len(text.splitlines()),
        "chars": len(text),
    }

    # Python 使用 AST
    if lang == "python":
        try:
            tree = ast.parse(text)
            if include_imports:
                imports: list[str] = []
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        imports.extend(a.name for a in node.names)
                    elif isinstance(node, ast.ImportFrom):
                        imports.append(f"{node.module or ''} (from)")
                result["imports"] = sorted(set(imports))
            if include_functions:
                funcs = []
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        funcs.append({
                            "name": node.name,
                            "lines": node.end_lineno - node.lineno + 1 if node.end_lineno else 1,
                            "args": len(node.args.args),
                        })
                result["functions"] = funcs
            if include_classes:
                classes = []
                for node in ast.walk(tree):
                    if isinstance(node, ast.ClassDef):
                        classes.append({
                            "name": node.name,
                            "lines": node.end_lineno - node.lineno + 1 if node.end_lineno else 1,
                            "methods": len([n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]),
                        })
                result["classes"] = classes
        except SyntaxError as exc:
            result["parse_error"] = str(exc)

    # 其他语言: 正则提取
    else:
        if include_imports:
            patterns = {
                "javascript": r"(?:import|require)\s*\(?\s*['\"]([^'\"]+)['\"]",
                "typescript": r"(?:import|require)\s*\(?\s*['\"]([^'\"]+)['\"]",
                "java": r"import\s+([\w.]+)",
                "go": r'"(?:[\w./-]+)"',
                "c": r"#include\s*[<\"]([\w./-]+)",
                "cpp": r"#include\s*[<\"]([\w./-]+)",
                "rust": r"use\s+([\w:]+)",
            }
            pattern = patterns.get(lang)
            if pattern:
                imports = re.findall(pattern, text)
                result["imports"] = sorted(set(imports))
        if include_functions:
            patterns = {
                "javascript": r"(?:function\s+(\w+)|const\s+(\w+)\s*=\s*(?:async\s*)?\()",
                "typescript": r"(?:function\s+(\w+)|const\s+(\w+)\s*=\s*(?:async\s*)?\()",
                "java": r"(?:public|private|protected)?\s*(?:static\s+)?[\w<>\[\]]+\s+(\w+)\s*\(",
                "go": r"func\s+(?:\([^)]*\)\s*)?(\w+)\s*\(",
                "c": r"\w+\s+(\w+)\s*\(",
                "cpp": r"\w+\s+(\w+)\s*\(",
                "rust": r"fn\s+(\w+)",
            }
            pattern = patterns.get(lang)
            if pattern:
                funcs = re.findall(pattern, text)
                result["functions"] = [f for f in funcs if f]

    # 复杂度: 简单估算 (分支数/行数)
    branches = text.count("if ") + text.count("for ") + text.count("while ") + text.count("case ")
    result["complexity_estimate"] = branches

    return json.dumps(result, ensure_ascii=False, indent=2)


def analyze_project(directory: str, extensions: Optional[str] = None) -> str:
    """分析项目结构: 文件统计/语言分布/代码行数。"""
    base = Path(directory).expanduser()
    if not base.exists():
        return f"[错误] 目录不存在: {base}"

    ext_filter = set()
    if extensions:
        ext_filter = {e.strip() if e.strip().startswith(".") else "." + e.strip()
                      for e in extensions.split(",") if e.strip()}

    files = []
    for p in base.rglob("*"):
        if p.is_file() and p.suffix in _LANG_EXT:
            if ext_filter and p.suffix not in ext_filter:
                continue
            files.append(p)

    if not files:
        return f"未找到代码文件在: {base}"

    lang_count = Counter(_LANG_EXT[p.suffix] for p in files)
    total_lines = 0
    for p in files:
        try:
            total_lines += len(p.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            continue

    result = {
        "directory": str(base),
        "total_files": len(files),
        "total_lines": total_lines,
        "languages": dict(lang_count),
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


def extract_symbols(path: str, symbol_type: str = "all") -> str:
    """提取代码符号 (imports/functions/classes/variables)。

    Args:
        path: 代码文件路径
        symbol_type: all/imports/functions/classes
    """
    result = analyze_code(path,
                          include_imports=symbol_type in ("all", "imports"),
                          include_functions=symbol_type in ("all", "functions"),
                          include_classes=symbol_type in ("all", "classes"))
    try:
        data = json.loads(result)
        symbols: Dict[str, Any] = {}
        if "imports" in data:
            symbols["imports"] = data["imports"]
        if "functions" in data:
            if isinstance(data["functions"], list) and data["functions"] and isinstance(data["functions"][0], dict):
                symbols["functions"] = [f["name"] for f in data["functions"]]
            else:
                symbols["functions"] = data["functions"]
        if "classes" in data:
            symbols["classes"] = [c["name"] for c in data["classes"]]
        return json.dumps(symbols, ensure_ascii=False, indent=2)
    except (json.JSONDecodeError, KeyError, TypeError):
        return result


# ---------------------------------------------------------------- 工具注册

def syntax_tree(path: str, max_depth: int = 6) -> str:
    """生成代码语法树 (Python AST, Coze tree-sitter 等价)。返回嵌套 JSON 树。

    Args:
        path: Python 代码文件路径或源码字符串
        max_depth: 树最大深度
    """
    text = path
    if not path.lstrip().startswith(("import ", "def ", "class ", "@", "#", "from ")):
        try:
            p = Path(path)
            if p.exists():
                text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return json.dumps({"error": f"语法错误: {exc}", "lineno": exc.lineno,
                           "offset": exc.offset}, ensure_ascii=False)
    root = {"type": "Module", "children": _ast_children(tree, 0, max_depth)}
    return json.dumps(root, ensure_ascii=False, indent=2)


def _ast_children(node: ast.AST, depth: int, max_depth: int) -> list:
    if depth > max_depth:
        return []
    children = []
    for child in ast.iter_child_nodes(node):
        # v72: d 的值混合 str / list[dict], 显式写真实形状。
        d: dict[str, Any] = {"type": type(child).__name__}
        if isinstance(child, ast.Name):
            d["name"] = child.id
        elif isinstance(child, ast.FunctionDef):
            d["name"] = child.name
        elif isinstance(child, ast.ClassDef):
            d["name"] = child.name
        elif isinstance(child, ast.arg):
            d["name"] = child.arg
        elif isinstance(child, ast.Constant):
            d["value"] = repr(child.value)[:60]
        sub = _ast_children(child, depth + 1, max_depth)
        if sub:
            d["children"] = sub
        children.append(d)
    return children


# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("code_analyze", analyze_code,
     "分析代码文件 (函数/类/导入/复杂度)。",
     {"path": "代码文件路径", "include_imports": "分析导入 (true/false)",
      "include_functions": "分析函数 (true/false)",
      "include_classes": "分析类 (true/false)"}),
    ("code_project", analyze_project,
     "分析项目结构 (文件统计/语言分布)。",
     {"directory": "项目目录", "extensions": "扩展名过滤 (逗号分隔, 可选)"}),
    ("code_symbols", extract_symbols,
     "提取代码符号 (imports/functions/classes)。",
     {"path": "代码文件路径", "symbol_type": "符号类型 (all/imports/functions/classes)"}),
    ("code_syntax_tree", syntax_tree,
     "生成代码语法树 (Python AST, tree-sitter 等价)。",
     {"path": "代码文件路径或源码", "max_depth": "最大深度 (默认6)"}),
    ("code_detect_language", detect_language,
     "检测文件语言类型。",
     {"path": "文件路径"}),
]


class CodeAnalysisPlugin(Plugin):
    """代码分析插件: 从 Coze tree-sitter + CodeArts 代码分析能力, Python 原生重写。"""

    name = "deep_integration.code_analysis"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": list(props.keys())[:1],
                },
                handler=handler, group="code_analysis",
            ))


__all__ = [
    "CodeAnalysisPlugin",
    "detect_language", "analyze_code", "analyze_project", "extract_symbols",
    "syntax_tree",
]
