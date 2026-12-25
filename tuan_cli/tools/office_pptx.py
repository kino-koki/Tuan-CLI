"""深度融入 - 演示文稿引擎 (参考 ZCode presentations-plugin, Python 重写)。

来源: ZCode `glm/packages/presentations-plugin/dist/server.mjs` (minified 1938KB -> 可读
2281KB, 存 `.decompiler/zcode_presentations_server.beautified.mjs`), 暴露演示 MCP 工具面:
chart / slide / slides / presentations。本模块用 Python (python-pptx) 实现演示编辑能力,
补足 tuan documents.py 仅有 create_pptx 的缺口。

能力:
  - pptx_chart    -> 向指定幻灯片添加图表 (bar/line/pie/area/radar)
  - pptx_add_table-> 向指定幻灯片添加数据表
  - pptx_edit_text-> 向指定幻灯片追加文本 (或替换标题)
  - pptx_slides   -> 列出所有幻灯片与文本概要
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)


def _pptx():
    try:
        import pptx  # noqa: F401
        return pptx
    except Exception:
        return None


def _hint() -> str:
    return '缺少依赖 python-pptx: 请运行 pip install "tuan[office]" 或 pip install python-pptx'


def _chart_enum(pptx_mod, chart_type: str):
    from pptx.enum.chart import XL_CHART_TYPE
    t = (chart_type or "bar").lower()
    return {
        "bar": XL_CHART_TYPE.BAR_CLUSTERED,
        "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
        "line": XL_CHART_TYPE.LINE,
        "pie": XL_CHART_TYPE.PIE,
        "area": XL_CHART_TYPE.AREA,
        "radar": XL_CHART_TYPE.RADAR,
    }.get(t, XL_CHART_TYPE.BAR_CLUSTERED)


# ---------------------------------------------------------------- 工具处理器

def pptx_chart(ctx: ToolContext, path: str, slide_index: str, chart_type: str,
               categories: str, series: str, title: str = "", options: str = "") -> str:
    """向指定幻灯片添加图表 (categories/series 为 JSON 数组)。参考 ZCode presentations-plugin。"""
    if not _pptx():
        return _hint()
    try:
        import json as _json
        from pptx.util import Inches, Pt
        from pptx.chart.data import CategoryChartData
        import pptx as pptx_mod

        cats = _json.loads(categories)
        sers = _json.loads(series)  # 列表的列表: [[v1,v2,...], ...] 或 {name:[...]}
        data = CategoryChartData()
        data.categories = cats
        if isinstance(sers, dict):
            ser_names = list(sers.keys())
            for name, vals in sers.items():
                data.add_series(name, vals)
        else:
            ser_names = [f"系列{i+1}" for i in range(len(sers))]
            for i, vals in enumerate(sers):
                data.add_series(ser_names[i], vals)

        prs = pptx_mod.Presentation(path)
        idx = int(slide_index) - 1
        if idx < 0 or idx >= len(prs.slides):
            return f"[错误] 幻灯片索引 {slide_index} 超出范围 (共 {len(prs.slides)} 页)。"
        slide = prs.slides[idx]
        x, y, cx, cy = Inches(0.5), Inches(1.5), Inches(8), Inches(4)
        gframe = slide.shapes.add_chart(_chart_enum(pptx_mod, chart_type), x, y, cx, cy, data)
        chart = gframe.chart
        if title:
            chart.has_title = True
            chart.chart_title.text_frame.text = title
        prs.save(path)
        return f"已在幻灯片 {slide_index} 添加 {chart_type} 图表 ({len(cats)} 类目, {len(ser_names)} 系列)。"
    except Exception as exc:
        return f"[错误] chart 失败: {exc}"


def pptx_add_table(ctx: ToolContext, path: str, slide_index: str, data: str, options: str = "") -> str:
    """向指定幻灯片添加数据表 (data 为 JSON 二维数组)。参考 ZCode presentations-plugin。"""
    if not _pptx():
        return _hint()
    try:
        import json as _json
        from pptx.util import Inches
        import pptx as pptx_mod

        rows = _json.loads(data)
        if not rows:
            return "[错误] 数据为空。"
        ncols = max(len(r) for r in rows)
        prs = pptx_mod.Presentation(path)
        idx = int(slide_index) - 1
        if idx < 0 or idx >= len(prs.slides):
            return f"[错误] 幻灯片索引 {slide_index} 超出范围。"
        slide = prs.slides[idx]
        shape = slide.shapes.add_table(len(rows), ncols, Inches(0.5), Inches(1.5),
                                       Inches(9), Inches(0.5 * len(rows)))
        tbl = shape.table
        for ri, row in enumerate(rows):
            for ci in range(ncols):
                val = row[ci] if ci < len(row) else ""
                tbl.cell(ri, ci).text = str(val)
        prs.save(path)
        return f"已在幻灯片 {slide_index} 添加 {len(rows)}x{ncols} 数据表。"
    except Exception as exc:
        return f"[错误] add_table 失败: {exc}"


def pptx_edit_text(ctx: ToolContext, path: str, slide_index: str, text: str, replace: str = "", options: str = "") -> str:
    """向指定幻灯片追加文本; replace=title 时替换标题。参考 ZCode presentations-plugin。"""
    if not _pptx():
        return _hint()
    try:
        import pptx as pptx_mod
        prs = pptx_mod.Presentation(path)
        idx = int(slide_index) - 1
        if idx < 0 or idx >= len(prs.slides):
            return f"[错误] 幻灯片索引 {slide_index} 超出范围。"
        slide = prs.slides[idx]
        if replace == "title" and slide.shapes.title is not None:
            slide.shapes.title.text = text
        else:
            tb = slide.shapes.add_textbox(0, 0, 0, 0)
            # 用空白文本框占位后放入正文框: 简化, 使用 title 外第一个 placeholder
            added = False
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape != slide.shapes.title:
                    shape.text_frame.text = text
                    added = True
                    break
            if not added:
                from pptx.util import Inches
                tb = slide.shapes.add_textbox(Inches(0.5), Inches(4), Inches(8), Inches(1))
                tb.text_frame.text = text
        prs.save(path)
        return f"已在幻灯片 {slide_index} 更新文本: {text[:60]}"
    except Exception as exc:
        return f"[错误] edit_text 失败: {exc}"


def pptx_slides(ctx: ToolContext, path: str) -> str:
    """列出所有幻灯片与文本概要。参考 ZCode presentations-plugin。"""
    if not _pptx():
        return _hint()
    try:
        import pptx as pptx_mod
        prs = pptx_mod.Presentation(path)
        out = []
        for si, slide in enumerate(prs.slides):
            texts = []
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text_frame.text.strip():
                    texts.append(shape.text_frame.text.strip()[:120])
            out.append({"slide": si + 1, "texts": texts})
        return json.dumps({"slides": out, "count": len(out)}, ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"[错误] slides 失败: {exc}"


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("pptx_chart", pptx_chart, "演示文稿图表: 向幻灯片添加 bar/line/pie/area/radar 图表。参考 ZCode presentations-plugin。",
     {"path": "目标 .pptx 路径", "slide_index": "幻灯片序号 (从 1)", "chart_type": "bar/line/pie/area/radar/column",
      "categories": "类目 JSON 数组", "series": "系列 JSON (数组或 {name:[...]})",
      "title": "可选图表标题"}),
    ("pptx_add_table", pptx_add_table, "演示文稿数据表: 向幻灯片添加表格。参考 ZCode presentations-plugin。",
     {"path": "目标 .pptx 路径", "slide_index": "幻灯片序号 (从 1)", "data": "二维数组 JSON"}),
    ("pptx_edit_text", pptx_edit_text, "演示文稿文本: 追加/替换标题文本。参考 ZCode presentations-plugin。",
     {"path": "目标 .pptx 路径", "slide_index": "幻灯片序号 (从 1)", "text": "文本内容", "replace": "可选 title"}),
    ("pptx_slides", pptx_slides, "演示文稿概览: 列出幻灯片与文本。参考 ZCode presentations-plugin。",
     {"path": "目标 .pptx 路径"}),
]


class OfficePptxPlugin(Plugin):
    """参考 ZCode presentations-plugin 演示文稿引擎 (Python 重写)。"""

    name = "deep_integration.office_pptx"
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


__all__ = ["OfficePptxPlugin", "pptx_chart", "pptx_add_table", "pptx_edit_text", "pptx_slides"]
