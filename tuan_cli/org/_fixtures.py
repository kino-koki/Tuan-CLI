# -*- coding: utf-8 -*-
"""最小合法 OOXML 夹具(纯标准库构造), 供组织层 doctor 与验收套件离线复现。

只含定位所需的必要部件, 不是完整 Office 文档; 用于证明「稳定区域定位」
这个机制本身可跑, 不宣称支持全部 OOXML 特性(样式/合并单元格/图表/宏等)。
"""
from __future__ import annotations

import io
import zipfile

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"


def _zip(parts: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in parts.items():
            z.writestr(name, xml.encode("utf-8"))
    return buf.getvalue()


def minimal_docx(paragraphs: list[str] | None = None) -> bytes:
    ps = paragraphs or ["标题 一", "正文第一段", "正文第二段", "结论"]
    body = "".join("<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % p for p in ps)
    return _zip({
        "[Content_Types].xml":
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        "word/document.xml":
            '<w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (W, body),
    })


def minimal_xlsx(cells: dict[str, str] | None = None) -> bytes:
    cs = cells or {"A1": "名称", "B1": "数值", "B3": "42", "C3": "备注"}
    rows: dict[int, list[str]] = {}
    for ref, val in cs.items():
        col = "".join(ch for ch in ref if ch.isalpha())
        row = int("".join(ch for ch in ref if ch.isdigit()))
        rows.setdefault(row, []).append(
            '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, val))
    sheet = "".join('<row r="%d">%s</row>' % (r, "".join(rows[r]))
                    for r in sorted(rows))
    return _zip({
        "[Content_Types].xml":
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        "xl/worksheets/sheet1.xml":
            '<worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>' % (S, sheet),
    })


def minimal_pptx(slides: list[list[str]] | None = None) -> bytes:
    ss = slides or [["封面标题", "副标题"], ["第二页要点"]]
    parts = {
        "[Content_Types].xml":
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
    }
    for i, texts in enumerate(ss, 1):
        sps = "".join(
            '<p:sp><p:txBody><a:p><a:r><a:t>%s</a:t></a:r></a:p></p:txBody></p:sp>' % t
            for t in texts)
        parts["ppt/slides/slide%d.xml" % i] = (
            '<p:sld xmlns:p="%s" xmlns:a="%s"><p:cSld><p:spTree>%s</p:spTree>'
            '</p:cSld></p:sld>' % (P, A, sps))
    return _zip(parts)


def all_fixtures() -> dict[str, bytes]:
    return {"docx": minimal_docx(), "xlsx": minimal_xlsx(), "pptx": minimal_pptx()}
