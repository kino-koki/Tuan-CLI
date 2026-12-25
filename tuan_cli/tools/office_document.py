"""深度融入 - 文档读取/搜索/校验引擎 (参考 ZCode documents-plugin, Python 重写)。

来源: ZCode `glm/packages/documents-plugin/dist/server.mjs` (minified 1937KB -> 可读
2281KB, 存 `.decompiler/zcode_documents_server.beautified.mjs`), 暴露文档 MCP 工具:
load_document / read_document / search_document / check_document / list_documents /
open_document (docx/pptx)。本模块用 Python (python-docx / python-pptx) 实现同名读取、
搜索、结构校验能力, 补足 tuan documents.py 仅有 create_* 的缺口。

能力:
  - doc_read   -> 读取 docx/pptx 全部文本内容 (段落/表格/形状/文本帧)
  - doc_search -> 在 docx/pptx 内容中搜索关键字, 返回命中位置
  - doc_check  -> 校验 docx/pptx 结构 (可打开, 段落/表格/幻灯片数, 空文档告警)
  - doc_read_docx / doc_read_pptx -> 分格式明细读取
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)


# ---------------------------------------------------------------- 依赖探测

def _docx():
    try:
        import docx  # noqa: F401
        return docx
    except Exception:
        return None


def _pptx():
    try:
        import pptx  # noqa: F401
        return pptx
    except Exception:
        return None


def _dep_hint(kind: str) -> str:
    return (f"缺少依赖 {kind}: 请运行 pip install \"tuan[office]\" 或 pip install "
            + ("python-docx" if kind == "python-docx" else "python-pptx"))


# ---------------------------------------------------------------- DOCX 读取

def _read_docx(path: str) -> Dict[str, Any]:
    docx = _docx()
    d = docx.Document(path)
    paras = [p.text for p in d.paragraphs if p.text.strip()]
    tables = []
    for ti, t in enumerate(d.tables):
        rows = [[c.text for c in r.cells] for r in t.rows]
        tables.append({"table": ti, "rows": len(rows), "cols": len(rows[0]) if rows else 0,
                       "content": rows})
    return {"kind": "docx", "path": str(Path(path).resolve()),
            "paragraphs": paras, "paragraph_count": len(paras),
            "tables": tables, "table_count": len(tables)}


# ---------------------------------------------------------------- PPTX 读取

def _read_pptx(path: str) -> Dict[str, Any]:
    pptx = _pptx()
    prs = pptx.Presentation(path)
    slides = []
    for si, slide in enumerate(prs.slides):
        texts, tables = [], []
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    t = "".join(r.text for r in para.runs)
                    if t.strip():
                        texts.append(t)
            if getattr(shape, "has_table", False) and shape.has_table:
                rows = [[c.text for c in row.cells] for row in shape.table.rows]
                tables.append(rows)
        slides.append({"slide": si + 1, "texts": texts, "tables": tables})
    return {"kind": "pptx", "path": str(Path(path).resolve()),
            "slides": slides, "slide_count": len(slides)}


def _read(path: str) -> Dict[str, Any]:
    low = path.lower()
    if low.endswith(".docx"):
        return _read_docx(path)
    if low.endswith(".pptx"):
        return _read_pptx(path)
    return {"kind": "unknown", "path": path, "error": "仅支持 .docx / .pptx"}


def _all_text(data: Dict[str, Any]) -> List[Dict[str, str]]:
    """展平为 [{where, text}] 便于搜索/输出。"""
    out: List[Dict[str, str]] = []
    if data.get("kind") == "docx":
        for i, p in enumerate(data.get("paragraphs", [])):
            out.append({"where": f"para[{i}]", "text": p})
        for t in data.get("tables", []):
            for ri, row in enumerate(t.get("content", [])):
                for ci, cell in enumerate(row):
                    if cell.strip():
                        out.append({"where": f"table[{t['table']}].cell[{ri},{ci}]", "text": cell})
    elif data.get("kind") == "pptx":
        for s in data.get("slides", []):
            for i, t in enumerate(s.get("texts", [])):
                out.append({"where": f"slide[{s['slide']}].text[{i}]", "text": t})
            for ti, tbl in enumerate(s.get("tables", [])):
                for ri, row in enumerate(tbl):
                    for ci, cell in enumerate(row):
                        if cell.strip():
                            out.append({"where": f"slide[{s['slide']}].table[{ti}].cell[{ri},{ci}]", "text": cell})
    return out


# ---------------------------------------------------------------- 工具处理器

def doc_read(ctx: ToolContext, path: str) -> str:
    """读取 docx/pptx 全部文本内容 (段落/表格/形状/幻灯片)。参考 ZCode documents-plugin。"""
    if not _docx() and path.lower().endswith(".docx"):
        return _dep_hint("python-docx")
    if not _pptx() and path.lower().endswith(".pptx"):
        return _dep_hint("python-pptx")
    try:
        return json.dumps(_read(path), ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"[错误] 读取失败: {exc}"


def doc_search(ctx: ToolContext, path: str, query: str) -> str:
    """在 docx/pptx 内容中搜索关键字, 返回命中位置 (单元格/段落/幻灯片)。参考 ZCode documents-plugin。"""
    if not _docx() and path.lower().endswith(".docx"):
        return _dep_hint("python-docx")
    if not _pptx() and path.lower().endswith(".pptx"):
        return _dep_hint("python-pptx")
    try:
        data = _read(path)
        q = query.lower()
        hits = [h for h in _all_text(data) if q in h["text"].lower()]
        return json.dumps({"query": query, "hits": hits, "count": len(hits)},
                          ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"[错误] 搜索失败: {exc}"


def doc_check(ctx: ToolContext, path: str) -> str:
    """校验 docx/pptx 结构: 可打开/段落/表格/幻灯片数/空文档告警。参考 ZCode documents-plugin。"""
    try:
        data = _read(path)
        if data.get("error"):
            return json.dumps(data, ensure_ascii=False, indent=2)
        if data["kind"] == "docx":
            issues = []
            if data["paragraph_count"] == 0:
                issues.append("文档无段落 (可能为空)")
            if data["table_count"] == 0:
                issues.append("无表格 (信息性)")
            return json.dumps({
                "status": "FAIL" if issues and "无段落" in issues[0] else "PASS",
                "kind": "docx", "paragraphs": data["paragraph_count"],
                "tables": data["table_count"], "issues": issues}, ensure_ascii=False, indent=2)
        if data["kind"] == "pptx":
            issues = []
            if data["slide_count"] == 0:
                issues.append("演示文稿无幻灯片")
            return json.dumps({
                "status": "FAIL" if issues else "PASS",
                "kind": "pptx", "slides": data["slide_count"],
                "issues": issues}, ensure_ascii=False, indent=2)
        return json.dumps(data, ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"[错误] 校验失败: {exc}"


def doc_read_docx(ctx: ToolContext, path: str) -> str:
    """读取 Word 文档明细 (段落 + 表格)。"""
    if not _docx():
        return _dep_hint("python-docx")
    try:
        return json.dumps(_read_docx(path), ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"[错误] 读取 docx 失败: {exc}"


def doc_read_pptx(ctx: ToolContext, path: str) -> str:
    """读取 PPT 演示明细 (每页文本 + 表格)。"""
    if not _pptx():
        return _dep_hint("python-pptx")
    try:
        return json.dumps(_read_pptx(path), ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"[错误] 读取 pptx 失败: {exc}"


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("doc_read", doc_read, "文档读取: docx/pptx 全部文本内容。参考 ZCode documents-plugin。",
     {"path": "目标 .docx / .pptx 路径"}),
    ("doc_search", doc_search, "文档搜索: 在 docx/pptx 中搜索关键字。参考 ZCode documents-plugin。",
     {"path": "目标 .docx / .pptx 路径", "query": "搜索关键字"}),
    ("doc_check", doc_check, "文档校验: docx/pptx 结构检查 (空文档/缺表格告警)。参考 ZCode documents-plugin。",
     {"path": "目标 .docx / .pptx 路径"}),
    ("doc_read_docx", doc_read_docx, "Word 明细读取 (段落 + 表格)。参考 ZCode documents-plugin。",
     {"path": "目标 .docx 路径"}),
    ("doc_read_pptx", doc_read_pptx, "PPT 明细读取 (每页文本 + 表格)。参考 ZCode documents-plugin。",
     {"path": "目标 .pptx 路径"}),
]


class OfficeDocumentPlugin(Plugin):
    """参考 ZCode documents-plugin 文档读取/搜索/校验引擎 (Python 重写)。"""

    name = "deep_integration.office_document"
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
                    "required": list(props.keys())[:2],
                },
                handler=handler, group="documents",
            ))


__all__ = [
    "OfficeDocumentPlugin",
    "doc_read", "doc_search", "doc_check", "doc_read_docx", "doc_read_pptx",
]
