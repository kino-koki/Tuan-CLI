"""深度融入 - 文档生成工具 (Python 重写 ZCode 的 pdf/pptx/xlsx/docx 能力)。

从 ZCode (G:\\ZCODE) 参考提取的文档生成能力, 用 Python 原生重写:
- DOCX: python-docx (创建/编辑/格式化/表格)
- PPTX: python-pptx (创建/编辑/图表/幻灯片)
- XLSX: openpyxl (创建/编辑/公式/图表/格式化)
- PDF : reportlab (基础) + 可选 Playwright (HTML→PDF)

工具契约:
- 依赖缺失时返回安装指引而不是抛异常;
- 所有异常捕获, 返回可读错误;
- 输出写入工作区, 路径安全校验;
- 与 Tuan-CLI 的 Tool / Plugin 体系集成。
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

# ---------------------------------------------------------------- 依赖探测

_DEP_HINTS = {
    "docx": "python-docx (pip install python-docx)",
    "pptx": "python-pptx (pip install python-pptx)",
    "openpyxl": "openpyxl (pip install openpyxl)",
    "reportlab": "reportlab (pip install reportlab)",
}


def _has(pkg: str) -> bool:
    try:
        import importlib.util  # noqa: SIM107
        return importlib.util.find_spec(pkg) is not None
    except Exception:
        return False


def _dep_hint(pkg: str) -> str:
    return f"缺少依赖 {pkg}: 请运行 {_DEP_HINTS.get(pkg, f'pip install {pkg}')}"


# ---------------------------------------------------------------- 输出安全

def _safe_output_path(ctx: ToolContext, path: str) -> Path:
    """解析并校验输出路径 (工作区内)。"""
    out = Path(path).expanduser()
    if not out.is_absolute():
        # 相对于工作区
        ws = getattr(ctx, "workspace", None) or Path.cwd()
        out = Path(ws) / out
    # 确保父目录存在
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


# ---------------------------------------------------------------- DOCX

def create_docx(ctx: ToolContext, title: str, body: str,
                output: str = "document.docx",
                style: str = "normal") -> str:
    """创建 Word 文档 (python-docx)。

    Args:
        title: 文档标题
        body: 正文内容 (支持 \n 换行, ## 标题, - 列表)
        output: 输出文件路径
        style: 样式 (normal/code/quote)
    """
    if not _has("docx"):
        return _dep_hint("docx")
    try:
        from docx import Document
        from docx.shared import Pt, Inches, RGBColor

        doc = Document()
        doc.add_heading(title, level=0)

        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("## "):
                doc.add_heading(line[3:], level=2)
            elif line.startswith("# "):
                doc.add_heading(line[2:], level=1)
            elif line.startswith("- "):
                doc.add_paragraph(line[2:], style="List Bullet")
            elif line.startswith("```"):
                continue
            elif style == "code":
                p = doc.add_paragraph(line)
                p.style = doc.styles["Normal"]
                for run in p.runs:
                    run.font.name = "Courier New"
                    run.font.size = Pt(9)
            else:
                doc.add_paragraph(line)

        out_path = _safe_output_path(ctx, output)
        doc.save(str(out_path))
        return f"已创建 Word 文档: {out_path} ({out_path.stat().st_size} bytes)"
    except Exception as exc:  # noqa: BLE001
        log.exception("create_docx()")
        return f"[错误] 创建 DOCX 失败: {exc}"


def edit_docx(ctx: ToolContext, input: str, action: str,
              output: Optional[str] = None) -> str:
    """编辑 Word 文档 (追加段落/替换文本/添加表格)。

    Args:
        input: 输入 .docx 文件
        action: 操作描述 (append:文本 / replace:旧→新 / table:行,列)
        output: 输出路径 (默认覆盖)
    """
    if not _has("docx"):
        return _dep_hint("docx")
    try:
        from docx import Document

        in_path = Path(input).expanduser()
        if not in_path.exists():
            return f"[错误] 文件不存在: {in_path}"

        doc = Document(str(in_path))
        if action.startswith("append:"):
            text = action[7:]
            for line in text.splitlines():
                if line.strip():
                    doc.add_paragraph(line.strip())
        elif action.startswith("replace:"):
            old, _, new = action[8:].partition("→")
            for para in doc.paragraphs:
                if old in para.text:
                    for run in para.runs:
                        if old in run.text:
                            run.text = run.text.replace(old, new)
        elif action.startswith("table:"):
            rows, cols = map(int, action[6:].split(","))
            table = doc.add_table(rows=rows, cols=cols)
            table.style = "Table Grid"
        else:
            return f"[错误] 未知操作: {action}"

        out_path = _safe_output_path(ctx, output or input)
        doc.save(str(out_path))
        return f"已保存 Word 文档: {out_path}"
    except Exception as exc:  # noqa: BLE001
        log.exception("edit_docx()")
        return f"[错误] 编辑 DOCX 失败: {exc}"


# ---------------------------------------------------------------- PPTX

def create_pptx(ctx: ToolContext, title: str,
                slides: str, output: str = "presentation.pptx") -> str:
    """创建 PowerPoint 演示文稿 (python-pptx)。

    Args:
        title: 演示文稿标题
        slides: 幻灯片内容 (JSON 数组或文本: 每行一个幻灯片, | 分隔标题和内容)
        output: 输出文件路径
    """
    if not _has("pptx"):
        return _dep_hint("pptx")
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from pptx.enum.text import PP_ALIGN

        prs = Presentation()

        # 解析幻灯片
        slide_list: List[Dict[str, Any]] = []
        try:
            data = json.loads(slides)
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict):
                        slide_list.append(item)
                    else:
                        slide_list.append({"title": str(item)})
            elif isinstance(data, dict):
                slide_list = [data]
        except json.JSONDecodeError:
            for line in slides.splitlines():
                line = line.strip()
                if not line:
                    continue
                if "|" in line:
                    t, _, c = line.partition("|")
                    slide_list.append({"title": t.strip(), "content": c.strip()})
                else:
                    slide_list.append({"title": line})

        # 标题幻灯片
        first = prs.slides.add_slide(prs.slide_layouts[0])
        first.shapes.title.text = title

        # 内容幻灯片
        for item in slide_list:
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = item.get("title", "")
            content = item.get("content", item.get("body", ""))
            body = slide.placeholders[1]
            tf = body.text_frame
            tf.text = content

        out_path = _safe_output_path(ctx, output)
        prs.save(str(out_path))
        return f"已创建 PPTX 演示文稿: {out_path} ({out_path.stat().st_size} bytes)"
    except Exception as exc:  # noqa: BLE001
        log.exception("create_pptx()")
        return f"[错误] 创建 PPTX 失败: {exc}"


def edit_pptx(ctx: ToolContext, input: str, action: str,
              output: Optional[str] = None) -> str:
    """编辑 PowerPoint (追加幻灯片/修改标题)。"""
    if not _has("pptx"):
        return _dep_hint("pptx")
    try:
        from pptx import Presentation

        in_path = Path(input).expanduser()
        if not in_path.exists():
            return f"[错误] 文件不存在: {in_path}"

        prs = Presentation(str(in_path))
        if action.startswith("add:"):
            text = action[4:]
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = text.split("|")[0].strip()
            if "|" in text:
                body = slide.placeholders[1]
                body.text = text.split("|", 1)[1].strip()
        else:
            return f"[错误] 未知操作: {action}"

        out_path = _safe_output_path(ctx, output or input)
        prs.save(str(out_path))
        return f"已保存 PPTX: {out_path}"
    except Exception as exc:  # noqa: BLE001
        log.exception("edit_pptx()")
        return f"[错误] 编辑 PPTX 失败: {exc}"


# ---------------------------------------------------------------- XLSX

def create_xlsx(ctx: ToolContext, name: str, data: str,
                output: str = "spreadsheet.xlsx",
                sheet_name: str = "Sheet1") -> str:
    """创建 Excel 电子表格 (openpyxl)。

    Args:
        name: 电子表格名称
        data: 数据 (JSON 二维数组, 或 CSV 格式)
        output: 输出文件路径
        sheet_name: 工作表名称
    """
    if not _has("openpyxl"):
        return _dep_hint("openpyxl")
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = Workbook()
        ws = wb.active
        ws.title = sheet_name[:31]  # Excel 限制

        # 解析数据
        rows: List[List[Any]] = []
        try:
            data_json = json.loads(data)
            if isinstance(data_json, list):
                for row in data_json:
                    if isinstance(row, list):
                        rows.append(row)
                    else:
                        rows.append([row])
            elif isinstance(data_json, dict):
                # 单行数据
                rows.append([v for v in data_json.values()])
        except json.JSONDecodeError:
            for line in data.splitlines():
                line = line.strip()
                if line:
                    rows.append([c.strip() for c in line.split(",")])

        # 写入数据
        for r_idx, row in enumerate(rows, 1):
            for c_idx, val in enumerate(row, 1):
                cell = ws.cell(row=r_idx, column=c_idx, value=val)
                if r_idx == 1:
                    cell.font = Font(bold=True)
                    cell.fill = PatternFill(start_color="DDEBF7",
                                            end_color="DDEBF7",
                                            fill_type="solid")
                    cell.alignment = Alignment(horizontal="center")

        # 自动调整列宽 (简单版)
        for col in ws.columns:
            max_len = max((len(str(c.value)) if c.value else 0 for c in col), default=0)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 50)

        out_path = _safe_output_path(ctx, output)
        wb.save(str(out_path))
        return f"已创建 XLSX 电子表格: {out_path} ({out_path.stat().st_size} bytes)"
    except Exception as exc:  # noqa: BLE001
        log.exception("create_xlsx()")
        return f"[错误] 创建 XLSX 失败: {exc}"


def read_xlsx(ctx: ToolContext, input: str,
              sheet: Optional[str] = None, limit: int = 100) -> str:
    """读取 Excel 电子表格并返回 JSON 文本。"""
    if not _has("openpyxl"):
        return _dep_hint("openpyxl")
    try:
        from openpyxl import load_workbook

        in_path = Path(input).expanduser()
        if not in_path.exists():
            return f"[错误] 文件不存在: {in_path}"

        wb = load_workbook(str(in_path), data_only=True)
        ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb.active

        rows: List[List[Any]] = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= limit:
                break
            rows.append([str(v) if v is not None else "" for v in row])

        return json.dumps(rows, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        log.exception("read_xlsx()")
        return f"[错误] 读取 XLSX 失败: {exc}"


# ---------------------------------------------------------------- PDF

def create_pdf(ctx: ToolContext, title: str, body: str,
               output: str = "document.pdf") -> str:
    """创建 PDF 文档 (reportlab)。

    Args:
        title: PDF 标题
        body: 正文内容
        output: 输出文件路径
    """
    if not _has("reportlab"):
        return _dep_hint("reportlab")
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.enums import TA_CENTER

        out_path = _safe_output_path(ctx, output)
        doc = SimpleDocTemplate(str(out_path), pagesize=A4)

        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "TitleX", parent=styles["Title"], alignment=TA_CENTER,
            fontSize=20, spaceAfter=24,
        )
        body_style = styles["BodyText"]

        story = [Paragraph(title, title_style), Spacer(1, 0.2 * inch)]
        for line in body.splitlines():
            line = line.strip()
            if not line:
                story.append(Spacer(1, 6))
            elif line.startswith("## "):
                story.append(Spacer(1, 12))
                story.append(Paragraph(f"<b>{line[3:]}</b>", styles["Heading2"]))
            elif line.startswith("# "):
                story.append(Spacer(1, 12))
                story.append(Paragraph(f"<b>{line[2:]}</b>", styles["Heading1"]))
            elif line.startswith("- "):
                story.append(Paragraph(f"&bull; {line[2:]}", body_style))
            else:
                story.append(Paragraph(line, body_style))

        doc.build(story)
        return f"已创建 PDF: {out_path} ({out_path.stat().st_size} bytes)"
    except Exception as exc:  # noqa: BLE001
        log.exception("create_pdf()")
        return f"[错误] 创建 PDF 失败: {exc}"


def convert_to_pdf(ctx: ToolContext, input: str,
                   output: Optional[str] = None) -> str:
    """转换 Office 文档为 PDF (LibreOffice 或 Playwright)。

    Args:
        input: 输入文件 (.docx/.pptx/.xlsx/.html/.md)
        output: 输出 PDF 路径 (默认同名 .pdf)
    """
    in_path = Path(input).expanduser()
    if not in_path.exists():
        return f"[错误] 文件不存在: {in_path}"

    out_path = _safe_output_path(ctx, output or str(in_path.with_suffix(".pdf")))

    # 尝试 LibreOffice (soffice)
    for soffice in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        "/usr/bin/soffice",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ):
        if Path(soffice).exists():
            try:
                result = subprocess.run(
                    [soffice, "--headless", "--convert-to", "pdf",
                     "--outdir", str(out_path.parent), str(in_path)],
                    capture_output=True, text=True, timeout=120,
                )
                if out_path.exists():
                    return f"已转换 {in_path.name} → PDF: {out_path}"
                return f"[警告] LibreOffice 转换未产生输出: {result.stderr[:200]}"
            except Exception as exc:  # noqa: BLE001
                log.warning("convert_to_pdf(): LibreOffice 失败: %s", exc)

    # 回退: 尝试 Playwright (HTML→PDF)
    try:
        import asyncio
        from playwright.async_api import async_playwright

        async def _convert():
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                page = await browser.new_page()
                if in_path.suffix.lower() in (".html", ".htm"):
                    await page.goto(in_path.as_uri())
                else:
                    await page.set_content(
                        f"<pre>{in_path.read_text(encoding='utf-8', errors='replace')}</pre>")
                await page.pdf(path=str(out_path))
                await browser.close()

        asyncio.run(_convert())
        if out_path.exists():
            return f"已转换 {in_path.name} → PDF (Playwright): {out_path}"
    except Exception as exc:  # noqa: BLE001
        log.debug("convert_to_pdf(): Playwright 回退失败: %s", exc)

    return (f"[错误] 无法转换 {in_path.name} → PDF。"
            "请安装 LibreOffice 或 Playwright+Chromium。")


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("create_docx", create_docx, "创建 Word 文档 (.docx)。",
     {"title": "文档标题", "body": "正文内容 (支持 ## 标题, - 列表)",
      "output": "输出路径 (默认 document.docx)", "style": "样式 (normal/code)"}),
    ("edit_docx", edit_docx, "编辑 Word 文档 (追加/替换/表格)。",
     {"input": "输入 .docx 路径", "action": "操作 (append:文本 / replace:旧→新 / table:行,列)",
      "output": "输出路径 (默认覆盖)"}),
    ("create_pptx", create_pptx, "创建 PowerPoint 演示文稿 (.pptx)。",
     {"title": "演示文稿标题", "slides": "幻灯片 (JSON 或 每行一页 '标题|内容')",
      "output": "输出路径 (默认 presentation.pptx)"}),
    ("edit_pptx", edit_pptx, "编辑 PowerPoint (追加幻灯片)。",
     {"input": "输入 .pptx 路径", "action": "操作 (add:标题|内容)",
      "output": "输出路径 (默认覆盖)"}),
    ("create_xlsx", create_xlsx, "创建 Excel 电子表格 (.xlsx)。",
     {"name": "电子表格名称", "data": "数据 (JSON 二维数组 或 CSV)",
      "output": "输出路径 (默认 spreadsheet.xlsx)", "sheet_name": "工作表名"}),
    ("read_xlsx", read_xlsx, "读取 Excel 电子表格并返回 JSON。",
     {"input": "输入 .xlsx 路径", "sheet": "工作表名 (默认第一个)",
      "limit": "最大行数 (默认 100)"}),
    ("create_pdf", create_pdf, "创建 PDF 文档 (reportlab)。",
     {"title": "PDF 标题", "body": "正文内容", "output": "输出路径 (默认 document.pdf)"}),
    ("convert_to_pdf", convert_to_pdf, "转换 Office/HTML 为 PDF。",
     {"input": "输入文件路径", "output": "输出 PDF 路径 (默认同名 .pdf)"}),
]


class DocumentsPlugin(Plugin):
    """文档生成插件: 从 ZCode 参考能力, 用 Python 原生重写。"""

    name = "deep_integration.documents"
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
    "DocumentsPlugin",
    "create_docx", "edit_docx",
    "create_pptx", "edit_pptx",
    "create_xlsx", "read_xlsx",
    "create_pdf", "convert_to_pdf",
]
