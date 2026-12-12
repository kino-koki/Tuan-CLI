#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""探查 / 按需提取本地资料里的**真实嵌入图片**，供 expand_writing 写稿配图。

配图是**锦上添花**，不是交付物必要组成。因此本脚本的设计目标是省 token、不占耗时：
**提不出来就不提，绝不重试、不装依赖、不降级兜底。**

两阶段设计 —— 读资料时决定哪些图是关键信息图，再只提那几张：

  --probe    扫出候选清单（含短线索），**不落盘图片字节**。
             实测 8.4MB / 40 页 pptx 耗时 0.26s、摘要约 190 token。
             Stage 1 一进来就能跑，与读资料并发。
  --select   读完资料、判定出关键信息图后，按**序号**（或 id）只提那几张。
  --all      全量提取。仅用户明确要求"把资料里的图都用上"时才用。

省 token 的具体手段（改动前请先想清楚代价）：
  - 候选上限 `MAX_CANDIDATES_DEFAULT`，超出按 `_cand_rank` 取舍：
    有内容线索的 > 章节标题的 > 无线索的，同级按占版面比降序。
    **不要改成单纯按占版面比排序** —— 实测那样会让章节封面的装饰背景图
    胜过正文里的产业链示意图，把真正有价值的挤掉。
  - 线索截到 `CAPTION_MAX_CHARS`（36 字），够判断主题即止。
  - 摘要只打序号 + 页码 + 线索；不打 id / 像素尺寸（选图用不上）。
  - 被阈值滤掉的明细默认不打印，只给汇总计数（`--verbose` 才详细）。

为什么要 probe 而不是直接全提：实测一份 40 页 PPT 全提是 42 张 / 9MB，而写稿实际
只会插几张；研报 PDF 里混着二维码、品牌 logo、满屏水印的机构图，全提等于把不会用的
图都解码落盘，再逐张 read_image 去筛 —— 开销全浪费在一开始就不该提的图上。

**邻近文字线索（nearby_text）是 probe 的关键产出**：它让模型在**不看图**的情况下就能
判断价值 —— 实测研报 PDF 里，公众号二维码的邻近文字是"系列文章推荐"（一眼可判非关键图），
而数据图的邻近文字是"2024 年中国即时零售交易额达 7282 亿元"这类具体结论。
pdf 取图片矩形邻近的文字块（下方优先，图注惯例在图下），pptx 取同页位置最近的文字框、
取不到则退回该页标题。

⚠️ `nearby_text` 是**判断线索，不是图注**：实测取到的常是整段正文（图上下就是正文时），
直接拿去当 `![图注](path)` 的图注会塞进一大段无关文字。图注要由写稿阶段自己写。

只提真实嵌入图 —— 容器里原样存着的图片字节流：

  pdf      页面引用的图像 XObject（pymupdf）
  pptx     PICTURE 形状的 image.blob（python-pptx）
  xlsx     worksheet 内嵌图片（openpyxl）
  docx     document.xml.rels 里 reltype=image 的 part（python-docx）
  图片文件  原地登记，不复制、不转码

**不做整页渲染**：把 pdf 页 / 幻灯片渲成位图，得到的是版面快照而非插图素材 ——
正文文字会被连带画进图里，插进文档即重复排版。整页图是另一档能力，本脚本不提供，
也不作为"提不出嵌入图"时的兜底。

过滤阈值与 workbuddy-pptx/skills/workbuddy-pptx/scripts/doc_image_extractor.py 同源
（短边 / 长边 / 面积 / 体积），并补两道该脚本没有的：
  1. 能拿到版面信息的格式（pdf / pptx）另按**显示尺寸**过滤 —— 被缩成角标用的图
     （32x32pt 的小图标、1% 版面的装饰）像素可能很大，只有显示尺寸能拦；
  2. pdf 按 xref 去重 —— 同一张图跨页引用（页眉页脚装饰）只登记一次，
     且跨页重复本身即判为装饰跳过。

**阈值只做粗筛，不判断语义价值**：尺寸体积都达标但没有插图价值的图（公众号二维码、
大尺寸品牌 logo、宣传横幅）会进候选清单。实测样例：
1280x1280 的二维码缩到 120pt 贴在页脚，像素 / 体积 / 显示尺寸 / 占版面(2.9%) 全部达标。
这正是要靠 probe 的 nearby_text + 阅读上下文来筛的那一档。
（带第三方水印的研报图不在剔除之列 —— 它本身有信息价值，可以引用，
由写稿侧在图注与交付说明里标明水印来源与风险。）

依赖按格式按需导入；**缺依赖直接跳过该格式**（记入 skipped 继续其余），
**不自动安装**，无网 / 最小化环境不会卡住写作主流程。

用法：
  # 1) 探查（与读资料并发）
  python3 extract_embedded_images.py --materials a.pdf b.pptx --out-dir <dir> --probe

  # 2) 按需提取（序号来自 --probe 摘要；也接受完整 id）
  python3 extract_embedded_images.py --out-dir <dir> --select 3 7 11

  # 3) 全量（仅用户明确要求全部配图时）
  python3 extract_embedded_images.py --materials a.pdf --out-dir <dir> --all

产物：
  <out_dir>/images_probe.json     候选清单（脚本间传递用，序号 = 数组下标 + 1）
  <out_dir>/images/               图片落盘（select / all 产出）
  <out_dir>/images_manifest.json  已提取图登记（按 dest 合并去重）
  <out_dir>/images_done.json      每张图就绪状态（ok=true 才可被引用）

本地嵌入图没有 url，用 `source` 记来源资料路径；docx 快照路径（fetch_images.py）
产出的条目带 `url`。两者按 `dest` 合并共存，下游只认 `dest` + `ok`。

stdout 末行 JSON。退出码：0 正常（含部分跳过）；2 运行错误。
"""
from __future__ import annotations

import argparse
import os
import re
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import emit_result, file_stem, read_json, write_json  # noqa: E402

# ---------------------------------------------------------------------------
# 过滤阈值（与 workbuddy-pptx 的 doc_image_extractor.py 同源）
# ---------------------------------------------------------------------------

MIN_IMAGE_SIZE = 10 * 1024      # 体积下限（字节）
MIN_IMAGE_WIDTH = 320
MIN_IMAGE_HEIGHT = 180
MIN_IMAGE_AREA = 80_000
MIN_IMAGE_LONG_EDGE = 480
MIN_IMAGE_SHORT_EDGE = 64

# 版面显示过滤（仅 pdf / pptx 等能拿到排版尺寸的格式）。
# 像素阈值管不了"高分辨率小显示"：一张 587x326 的图被缩到 32x32pt 当角标用，
# 像素达标但显然不是插图。阈值按"正文插图至少占这么大版面"反推，
# 拦的是图标与装饰，不负责识别二维码 / logo 这类有尺寸没价值的图。
MIN_DISPLAY_PT = 60.0           # 显示边长下限（pt，约 2.1cm）
MIN_DISPLAY_RATIO = 0.01        # 占版面面积下限（1%）

# 邻近文字线索：**必须短**。它只用来判断"这张图讲什么"，不是图注。
# 实测取到的常是整段正文，而那些正文模型读资料时已经读过 —— 重复进上下文纯浪费 token。
CAPTION_MAX_CHARS = 36          # 够判断主题即止
CAPTION_MAX_DIST_PT = 120.0     # 超过此距离的文字不算这张图的线索

# 候选数上限：选图只需要少数几张，候选越多越费 token。
# 实测一份 40 页 PPT 有 42 个候选（约 1100 token），远超"辅助配图"该花的预算。
# 超出时按占版面比降序保留（大图更可能是主图），摘要里如实告知被截断。
MAX_CANDIDATES_DEFAULT = 16

_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".tif"}
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]")


# ---------------------------------------------------------------------------
# 像素宽高：纯 stdlib 解析，不引 Pillow（最小化环境也能跑）
# ---------------------------------------------------------------------------


def get_image_dimensions(data: bytes) -> Tuple[Optional[int], Optional[int]]:
    """从图片二进制读出像素宽高；无法识别时返回 (None, None)。"""
    if len(data) < 24:
        return None, None
    try:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            w, h = struct.unpack(">II", data[16:24])
            return w, h

        if data.startswith(b"\xff\xd8"):  # JPEG：扫 SOF 段
            idx = 2
            sof = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                   0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
            standalone = {0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9}
            while idx < len(data) - 1:
                while idx < len(data) and data[idx] == 0xFF:
                    idx += 1
                if idx >= len(data):
                    break
                marker = data[idx]
                idx += 1
                if marker in standalone:
                    continue
                if idx + 2 > len(data):
                    break
                seg = struct.unpack(">H", data[idx:idx + 2])[0]
                if seg < 2 or idx + seg > len(data):
                    break
                if marker in sof and seg >= 7:
                    h, w = struct.unpack(">HH", data[idx + 3:idx + 7])
                    return w, h
                idx += seg

        if data[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", data[6:10])
            return w, h

        if data.startswith(b"BM") and len(data) >= 26:
            w, h = struct.unpack("<ii", data[18:26])
            return abs(w), abs(h)

        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            if data[12:16] == b"VP8X" and len(data) >= 30:
                w = int.from_bytes(data[24:27], "little") + 1
                h = int.from_bytes(data[27:30], "little") + 1
                return w, h
            if data[12:16] == b"VP8 " and len(data) >= 30:
                w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
                h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
                return w, h
    except Exception:  # noqa: BLE001 — 解析失败退回体积阈值，不因此丢图
        pass
    return None, None


def should_extract_image(
    data_or_size: Any,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> bool:
    """按体积 + 像素宽高判断是否值得提取（图标 / 装饰小图过滤）。

    `data_or_size` 可传字节串或字节数 —— probe 阶段常只知道体积（避免为了过滤
    就把整张图解码出来）。宽高读不出时退回纯体积阈值。
    """
    if isinstance(data_or_size, (bytes, bytearray)):
        size = len(data_or_size)
        if width is None or height is None:
            width, height = get_image_dimensions(bytes(data_or_size))
    else:
        size = int(data_or_size or 0)

    if not width or not height or width <= 0 or height <= 0:
        return size >= MIN_IMAGE_SIZE

    short_edge, long_edge = min(width, height), max(width, height)
    if short_edge < MIN_IMAGE_SHORT_EDGE:
        return False
    if size >= MIN_IMAGE_SIZE and long_edge >= MIN_IMAGE_LONG_EDGE:
        return True
    return (width >= MIN_IMAGE_WIDTH and height >= MIN_IMAGE_HEIGHT) or (
        width * height >= MIN_IMAGE_AREA and long_edge >= MIN_IMAGE_LONG_EDGE
    )


def display_ok(disp_w: float, disp_h: float, page_w: float, page_h: float) -> Tuple[bool, str]:
    """版面显示过滤：返回 (是否保留, 跳过原因)。尺寸单位 pt。"""
    if not disp_w or not disp_h or not page_w or not page_h:
        return True, ""
    if min(disp_w, disp_h) < MIN_DISPLAY_PT:
        # 亚 pt 级的图真实存在（实测 pptx 里有 0.065pt 的残留图元）；
        # 用 %g 保留有效位，避免日志把 0.065 显示成 0 而看着像取值失败。
        fmt = "%.0f" if min(disp_w, disp_h) >= 1 else "%g"
        return False, ("显示过小 " + fmt + "x" + fmt + "pt（图标/角标）") % (disp_w, disp_h)
    ratio = (disp_w * disp_h) / (page_w * page_h)
    if ratio < MIN_DISPLAY_RATIO:
        return False, "占版面仅 %.1f%%（装饰）" % (ratio * 100)
    return True, ""


def _clean_caption(text: str) -> str:
    text = " ".join((text or "").split())
    # 纯数字是页码/编号噪声（实测 PPT 里取到过 "29"），当无线索处理
    if text.isdigit():
        return ""
    return text[:CAPTION_MAX_CHARS]


# 章节分隔页的标题形如 "01 建设背景" / "03 商业模式"：它们的图多是占满版面的装饰
# 背景图。实测按占版面比截断时，这类图把真正有价值的产业链示意图挤掉了，故降权。
_SECTION_LABEL_RE = re.compile(r"^\d{1,2}\s*[、.．·]?\s*\S{0,12}$")


def _cand_rank(cand: Dict[str, Any]) -> Tuple[int, float]:
    """候选优先级：有内容线索的 > 章节标题的 > 无线索的；同级按占版面比降序。

    不用单纯的占版面比排序 —— 实测会让章节封面装饰图胜过正文里的数据图表。
    无线索的排最后：模型看到 "(无线索)" 也无从判断价值，列出来等于白花 token。
    """
    text = cand.get("nearby_text") or ""
    ratio = float(cand.get("page_ratio") or 0)
    if not text:
        tier = 2
    elif _SECTION_LABEL_RE.match(text):
        tier = 1
    else:
        tier = 0
    return tier, -ratio


def _safe_name(stem: str, tag: str, seq: int, ext: str) -> str:
    stem = _SAFE_NAME_RE.sub("_", stem)[:40].strip("_") or "material"
    tag = _SAFE_NAME_RE.sub("_", tag)[:24].strip("_")
    ext = (ext or "png").lstrip(".").lower()
    if ext == "jpeg":
        ext = "jpg"
    parts = [stem]
    if tag:
        parts.append(tag)
    parts.append("%02d" % seq)
    return "%s.%s" % ("_".join(parts), ext)


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def _import_pymupdf():
    try:
        import pymupdf  # type: ignore
        return pymupdf
    except ImportError:
        try:
            import fitz  # type: ignore
            return fitz
        except ImportError:
            return None


def _pdf_caption(page, rect) -> str:
    """取图片矩形邻近的文字块作为图注线索：下方优先（图注惯例在图下），再上方。"""
    try:
        blocks = page.get_text("blocks") or []
    except Exception:  # noqa: BLE001
        return ""
    below: List[Tuple[float, str]] = []
    above: List[Tuple[float, str]] = []
    for b in blocks:
        if len(b) < 5:
            continue
        text = _clean_caption(str(b[4] or ""))
        if not text:
            continue
        bx0, by0, bx1, by1 = b[0], b[1], b[2], b[3]
        # 水平方向必须与图有交集，否则是并排的另一栏文字
        if bx1 < rect.x0 - 20 or bx0 > rect.x1 + 20:
            continue
        if by0 >= rect.y1:
            below.append((by0 - rect.y1, text))
        elif by1 <= rect.y0:
            above.append((rect.y0 - by1, text))
    for pool in (below, above):
        if pool:
            pool.sort(key=lambda item: item[0])
            dist, text = pool[0]
            if dist <= CAPTION_MAX_DIST_PT:
                return text
    return ""


def _probe_pdf(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    mod = _import_pymupdf()
    if mod is None:
        return [], ["%s: 缺 pymupdf，跳过（pip install pymupdf）" % os.path.basename(path)]

    base = os.path.basename(path)
    cands: List[Dict[str, Any]] = []
    skipped: List[str] = []

    with mod.open(path) as doc:
        # 先按 xref 归并：同一张图跨页引用（页眉页脚装饰）只处理一次。
        refs: Dict[int, Dict[str, Any]] = {}
        for pno in range(doc.page_count):
            for info in doc[pno].get_images(full=True):
                xref = info[0]
                slot = refs.setdefault(xref, {"pages": [], "w": info[2], "h": info[3]})
                slot["pages"].append(pno + 1)

        for xref, slot in sorted(refs.items()):
            pages = slot["pages"]
            if len(pages) > 1:
                skipped.append("%s xref%d: 跨 %d 页重复（页眉/水印）" % (base, xref, len(pages)))
                continue

            page = doc[pages[0] - 1]
            rects = page.get_image_rects(xref)
            disp_w = disp_h = ratio = 0.0
            caption = ""
            if rects:
                r = rects[0]
                keep, why = display_ok(r.width, r.height, page.rect.width, page.rect.height)
                if not keep:
                    skipped.append("%s xref%d: %s" % (base, xref, why))
                    continue
                disp_w, disp_h = r.width, r.height
                ratio = (r.width * r.height) / (page.rect.width * page.rect.height)
                caption = _pdf_caption(page, r)

            # 体积要解码才知道，probe 阶段先用像素过一道；真正的体积校验留到提取时。
            if not should_extract_image(MIN_IMAGE_SIZE, slot["w"], slot["h"]):
                skipped.append("%s xref%d: 未过尺寸阈值 %sx%s"
                               % (base, xref, slot["w"], slot["h"]))
                continue

            cands.append({
                "id": "%s#xref%d" % (base, xref),
                "source": os.path.abspath(path), "kind": "pdf",
                "locator": {"xref": xref},
                "page": pages[0], "w": slot["w"], "h": slot["h"],
                "disp_pt": [round(disp_w, 1), round(disp_h, 1)],
                "page_ratio": round(ratio, 4),
                "nearby_text": caption,
            })

    return cands, skipped


def _fetch_pdf(cand: Dict[str, Any], images_dir: str, seq: int) -> Tuple[Optional[Dict[str, Any]], str]:
    mod = _import_pymupdf()
    if mod is None:
        return None, "%s: 缺 pymupdf" % cand["id"]
    xref = int(cand["locator"]["xref"])
    with mod.open(cand["source"]) as doc:
        try:
            img = doc.extract_image(xref)
        except Exception as exc:  # noqa: BLE001
            return None, "%s: 解码失败 %s" % (cand["id"], exc)
        data, ext = img["image"], img.get("ext", "png")
        if not should_extract_image(data, cand.get("w"), cand.get("h")):
            return None, "%s: 未过尺寸/体积阈值" % cand["id"]
        dest = os.path.join(images_dir,
                            _safe_name(file_stem(cand["source"]),
                                       "p%s" % cand.get("page", 0), seq, ext))
        with open(dest, "wb") as handle:
            handle.write(data)
    return {"source": cand["source"], "dest": os.path.abspath(dest),
            "page": cand.get("page"), "w": cand.get("w"), "h": cand.get("h"),
            "nearby_text": cand.get("nearby_text", ""), "ok": True}, ""


# ---------------------------------------------------------------------------
# PPTX
# ---------------------------------------------------------------------------

_EMU_PER_PT = 12700.0


def _pptx_walk_pictures(slide, mso_group, mso_picture):
    """按形状树顺序产出 (索引, 形状)；索引用于稳定 id，组合内的图不漏。"""
    out = []
    stack = list(slide.shapes)
    idx = 0
    while stack:
        shape = stack.pop(0)
        if shape.shape_type == mso_group:
            stack[0:0] = list(shape.shapes)
            continue
        if shape.shape_type == mso_picture:
            out.append((idx, shape))
            idx += 1
    return out


def _pptx_slide_title(slide, mso_group) -> str:
    """取该页标题作为线索兜底：优先 placeholder title，再退回最上方的文字框。

    PPT 的图常独占版面、与文字框没有位置近邻关系（实测 42 张里 22 张按位置找不到
    近邻文字），但页面标题几乎总在，且恰好概括了这页在讲什么 —— 对"这张图是不是
    关键信息图"的判断够用。
    """
    try:
        title = slide.shapes.title
        if title is not None and getattr(title, "has_text_frame", False):
            text = _clean_caption(title.text_frame.text)
            if text:
                return text
    except Exception:  # noqa: BLE001 — 没有 title placeholder 很常见
        pass

    topmost: Optional[Tuple[float, str]] = None
    stack = list(slide.shapes)
    while stack:
        cur = stack.pop(0)
        if cur.shape_type == mso_group:
            stack[0:0] = list(cur.shapes)
            continue
        if not getattr(cur, "has_text_frame", False):
            continue
        text = _clean_caption(cur.text_frame.text)
        if not text:
            continue
        try:
            top = (cur.top or 0) / _EMU_PER_PT
        except Exception:  # noqa: BLE001
            top = 1e9
        if topmost is None or top < topmost[0]:
            topmost = (top, text)
    return topmost[1] if topmost else ""


def _pptx_caption(slide, shape, mso_group, mso_picture) -> str:
    """取同一页里位置最接近图片的文字框（下方优先）作为线索，找不到则退回页面标题。"""
    try:
        sh_top = (shape.top or 0) / _EMU_PER_PT
        sh_bottom = sh_top + (shape.height or 0) / _EMU_PER_PT
        sh_left = (shape.left or 0) / _EMU_PER_PT
        sh_right = sh_left + (shape.width or 0) / _EMU_PER_PT
    except Exception:  # noqa: BLE001
        return _pptx_slide_title(slide, mso_group)

    below: List[Tuple[float, str]] = []
    above: List[Tuple[float, str]] = []
    stack = list(slide.shapes)
    while stack:
        cur = stack.pop(0)
        if cur.shape_type == mso_group:
            stack[0:0] = list(cur.shapes)
            continue
        if cur.shape_type == mso_picture or not getattr(cur, "has_text_frame", False):
            continue
        text = _clean_caption(cur.text_frame.text)
        if not text:
            continue
        try:
            c_top = (cur.top or 0) / _EMU_PER_PT
            c_bottom = c_top + (cur.height or 0) / _EMU_PER_PT
            c_left = (cur.left or 0) / _EMU_PER_PT
            c_right = c_left + (cur.width or 0) / _EMU_PER_PT
        except Exception:  # noqa: BLE001
            continue
        if c_right < sh_left - 20 or c_left > sh_right + 20:
            continue  # 并排的另一栏文字，不算这张图的线索
        if c_top >= sh_bottom:
            below.append((c_top - sh_bottom, text))
        elif c_bottom <= sh_top:
            above.append((sh_top - c_bottom, text))

    for pool in (below, above):
        if pool:
            pool.sort(key=lambda item: item[0])
            dist, text = pool[0]
            if dist <= CAPTION_MAX_DIST_PT:
                return text
    return _pptx_slide_title(slide, mso_group)


def _probe_pptx(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    try:
        from pptx import Presentation  # type: ignore
        from pptx.enum.shapes import MSO_SHAPE_TYPE  # type: ignore
    except ImportError:
        return [], ["%s: 缺 python-pptx，跳过（pip install python-pptx）" % os.path.basename(path)]

    base = os.path.basename(path)
    cands: List[Dict[str, Any]] = []
    skipped: List[str] = []
    prs = Presentation(path)
    page_w = (prs.slide_width or 0) / _EMU_PER_PT
    page_h = (prs.slide_height or 0) / _EMU_PER_PT

    for sno, slide in enumerate(prs.slides, 1):
        for idx, shape in _pptx_walk_pictures(slide, MSO_SHAPE_TYPE.GROUP,
                                              MSO_SHAPE_TYPE.PICTURE):
            try:
                disp_w = (shape.width or 0) / _EMU_PER_PT
                disp_h = (shape.height or 0) / _EMU_PER_PT
                keep, why = display_ok(disp_w, disp_h, page_w, page_h)
                if not keep:
                    skipped.append("%s slide%d: %s" % (base, sno, why))
                    continue
                img = shape.image
                px = getattr(img, "size", (None, None)) or (None, None)
                if not should_extract_image(len(img.blob), px[0], px[1]):
                    skipped.append("%s slide%d: 未过尺寸/体积阈值" % (base, sno))
                    continue
                ratio = (disp_w * disp_h) / (page_w * page_h) if page_w and page_h else 0.0
                cands.append({
                    "id": "%s#s%di%d" % (base, sno, idx),
                    "source": os.path.abspath(path), "kind": "pptx",
                    "locator": {"slide": sno, "index": idx},
                    "page": sno, "w": px[0], "h": px[1],
                    "disp_pt": [round(disp_w, 1), round(disp_h, 1)],
                    "page_ratio": round(ratio, 4),
                    "nearby_text": _pptx_caption(slide, shape, MSO_SHAPE_TYPE.GROUP,
                                             MSO_SHAPE_TYPE.PICTURE),
                })
            except Exception as exc:  # noqa: BLE001
                skipped.append("%s slide%d: %s" % (base, sno, exc))

    return cands, skipped


def _fetch_pptx(cand: Dict[str, Any], images_dir: str, seq: int) -> Tuple[Optional[Dict[str, Any]], str]:
    try:
        from pptx import Presentation  # type: ignore
        from pptx.enum.shapes import MSO_SHAPE_TYPE  # type: ignore
    except ImportError:
        return None, "%s: 缺 python-pptx" % cand["id"]

    sno = int(cand["locator"]["slide"])
    want = int(cand["locator"]["index"])
    prs = Presentation(cand["source"])
    slides = list(prs.slides)
    if not 1 <= sno <= len(slides):
        return None, "%s: slide %d 不存在" % (cand["id"], sno)

    for idx, shape in _pptx_walk_pictures(slides[sno - 1], MSO_SHAPE_TYPE.GROUP,
                                          MSO_SHAPE_TYPE.PICTURE):
        if idx != want:
            continue
        img = shape.image
        data = img.blob
        px = getattr(img, "size", (None, None)) or (None, None)
        if not should_extract_image(data, px[0], px[1]):
            return None, "%s: 未过尺寸/体积阈值" % cand["id"]
        dest = os.path.join(images_dir, _safe_name(file_stem(cand["source"]),
                                                   "s%d" % sno, seq, img.ext or "png"))
        with open(dest, "wb") as handle:
            handle.write(data)
        return {"source": cand["source"], "dest": os.path.abspath(dest),
                "page": sno, "w": px[0], "h": px[1],
                "nearby_text": cand.get("nearby_text", ""), "ok": True}, ""
    return None, "%s: 形状索引 %d 未找到（文件已变动？）" % (cand["id"], want)


# ---------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------


def _probe_xlsx(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    try:
        from openpyxl import load_workbook  # type: ignore
    except ImportError:
        return [], ["%s: 缺 openpyxl，跳过（pip install openpyxl）" % os.path.basename(path)]

    base = os.path.basename(path)
    cands: List[Dict[str, Any]] = []
    skipped: List[str] = []
    # read_only=True 不加载 _images，这里必须常规打开；全程只读不保存。
    wb = load_workbook(path)
    try:
        for sheet_name in wb.sheetnames:
            sheet = wb[sheet_name]
            for idx, img in enumerate(getattr(sheet, "_images", []) or []):
                try:
                    data = img._data()  # noqa: SLF001 — openpyxl 无公开取字节接口
                    if not should_extract_image(data):
                        skipped.append("%s[%s]: 未过尺寸/体积阈值" % (base, sheet_name))
                        continue
                    w, h = get_image_dimensions(data)
                    cands.append({
                        "id": "%s#%s_%d" % (base, sheet_name, idx),
                        "source": os.path.abspath(path), "kind": "xlsx",
                        "locator": {"sheet": sheet_name, "index": idx},
                        "page": sheet_name, "w": w, "h": h,
                        "disp_pt": [], "page_ratio": 0.0,
                        "nearby_text": "工作表 %s" % sheet_name,
                    })
                except Exception as exc:  # noqa: BLE001
                    skipped.append("%s[%s]: %s" % (base, sheet_name, exc))
    finally:
        wb.close()
    return cands, skipped


def _fetch_xlsx(cand: Dict[str, Any], images_dir: str, seq: int) -> Tuple[Optional[Dict[str, Any]], str]:
    try:
        from openpyxl import load_workbook  # type: ignore
    except ImportError:
        return None, "%s: 缺 openpyxl" % cand["id"]

    sheet_name = cand["locator"]["sheet"]
    want = int(cand["locator"]["index"])
    wb = load_workbook(cand["source"])
    try:
        if sheet_name not in wb.sheetnames:
            return None, "%s: 工作表 %s 不存在" % (cand["id"], sheet_name)
        images = getattr(wb[sheet_name], "_images", []) or []
        if want >= len(images):
            return None, "%s: 图索引 %d 越界" % (cand["id"], want)
        img = images[want]
        data = img._data()  # noqa: SLF001
        if not should_extract_image(data):
            return None, "%s: 未过尺寸/体积阈值" % cand["id"]
        ext = getattr(img, "format", None) or "png"
        dest = os.path.join(images_dir, _safe_name(file_stem(cand["source"]),
                                                   str(sheet_name), seq, ext))
        with open(dest, "wb") as handle:
            handle.write(data)
        w, h = get_image_dimensions(data)
    finally:
        wb.close()
    return {"source": cand["source"], "dest": os.path.abspath(dest),
            "page": sheet_name, "w": w, "h": h,
            "nearby_text": cand.get("nearby_text", ""), "ok": True}, ""


# ---------------------------------------------------------------------------
# DOCX（兜底）
# ---------------------------------------------------------------------------


def _probe_docx(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """docx 兜底路径。

    首选仍是既有快照链路（build_source_blocks.py --defer-images + fetch_images.py），
    它能把图按原文块定位、支持 expand_existing 原文回填。本函数只在快照不可用
    （无编辑器 / localapi 不通）时兜底：直接读 rels，拿得到字节但拿不到块位置，
    因此也给不出基于位置的图注线索。
    """
    try:
        from docx import Document  # type: ignore
    except ImportError:
        return [], ["%s: 缺 python-docx，跳过（pip install python-docx）" % os.path.basename(path)]

    base = os.path.basename(path)
    cands: List[Dict[str, Any]] = []
    skipped: List[str] = []
    doc = Document(path)
    for rel_id, rel in doc.part.rels.items():
        if "image" not in rel.reltype:
            continue
        try:
            data = rel.target_part.blob
            if not should_extract_image(data):
                skipped.append("%s: 未过尺寸/体积阈值（%s）" % (base, rel_id))
                continue
            w, h = get_image_dimensions(data)
            cands.append({
                "id": "%s#%s" % (base, rel_id),
                "source": os.path.abspath(path), "kind": "docx",
                "locator": {"rel_id": rel_id},
                "page": None, "w": w, "h": h,
                "disp_pt": [], "page_ratio": 0.0,
                "nearby_text": "",
            })
        except Exception as exc:  # noqa: BLE001
            skipped.append("%s: %s" % (base, exc))
    return cands, skipped


def _fetch_docx(cand: Dict[str, Any], images_dir: str, seq: int) -> Tuple[Optional[Dict[str, Any]], str]:
    try:
        from docx import Document  # type: ignore
    except ImportError:
        return None, "%s: 缺 python-docx" % cand["id"]
    rel_id = cand["locator"]["rel_id"]
    doc = Document(cand["source"])
    rel = doc.part.rels.get(rel_id)
    if rel is None or "image" not in rel.reltype:
        return None, "%s: rel %s 不存在" % (cand["id"], rel_id)
    part = rel.target_part
    data = part.blob
    if not should_extract_image(data):
        return None, "%s: 未过尺寸/体积阈值" % cand["id"]
    ctype = getattr(part, "content_type", "image/png")
    ext = ctype.split("/")[-1] if "/" in ctype else "png"
    dest = os.path.join(images_dir, _safe_name(file_stem(cand["source"]), "", seq, ext))
    with open(dest, "wb") as handle:
        handle.write(data)
    w, h = get_image_dimensions(data)
    return {"source": cand["source"], "dest": os.path.abspath(dest),
            "w": w, "h": h, "nearby_text": cand.get("nearby_text", ""), "ok": True}, ""


# ---------------------------------------------------------------------------
# 图片文件：原地登记，不复制、不转码
# ---------------------------------------------------------------------------


def _probe_image_file(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    base = os.path.basename(path)
    try:
        with open(path, "rb") as handle:
            head = handle.read(64 * 1024)
        w, h = get_image_dimensions(head)
        size = os.path.getsize(path)
    except OSError as exc:
        return [], ["%s: 读取失败 %s" % (base, exc)]

    # 用户显式提供的图片按意图保留：只拦极小的图标，不套资料内嵌图那套阈值。
    if w and h and min(w, h) < MIN_IMAGE_SHORT_EDGE:
        return [], ["%s: 显示过小 %sx%s（图标）" % (base, w, h)]

    return [{
        "id": base, "source": os.path.abspath(path), "kind": "image",
        "locator": {}, "page": None, "w": w, "h": h,
        "disp_pt": [], "page_ratio": 0.0,
        "nearby_text": os.path.splitext(base)[0],   # 文件名常是唯一线索
        "bytes": size,
    }], []


def _fetch_image_file(cand: Dict[str, Any], _images_dir: str, _seq: int) -> Tuple[Optional[Dict[str, Any]], str]:
    path = cand["source"]
    if not os.path.isfile(path):
        return None, "%s: 文件不存在" % cand["id"]
    return {"source": path, "dest": os.path.abspath(path),
            "w": cand.get("w"), "h": cand.get("h"),
            "nearby_text": cand.get("nearby_text", ""), "ok": True}, ""


# ---------------------------------------------------------------------------
# 调度
# ---------------------------------------------------------------------------

_PROBERS = {
    ".pdf": _probe_pdf,
    ".pptx": _probe_pptx,
    ".xlsx": _probe_xlsx,
    ".xlsm": _probe_xlsx,
    ".docx": _probe_docx,
}

_FETCHERS = {
    "pdf": _fetch_pdf,
    "pptx": _fetch_pptx,
    "xlsx": _fetch_xlsx,
    "docx": _fetch_docx,
    "image": _fetch_image_file,
}


def probe_one(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    if not os.path.isfile(path):
        return [], ["%s: 文件不存在" % path]
    suffix = os.path.splitext(path)[1].lower()
    if suffix in _IMAGE_SUFFIXES:
        return _probe_image_file(path)
    prober = _PROBERS.get(suffix)
    if prober is None:
        return [], ["%s: 不支持从 %s 提嵌入图，跳过" % (os.path.basename(path), suffix or "无扩展名")]
    try:
        return prober(path)
    except Exception as exc:  # noqa: BLE001 — 单份资料失败不拖垮其余
        return [], ["%s: 解析失败 %s" % (os.path.basename(path), exc)]


def fetch_many(cands: List[Dict[str, Any]], images_dir: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    entries: List[Dict[str, Any]] = []
    failed: List[str] = []
    for seq, cand in enumerate(cands, 1):
        fetcher = _FETCHERS.get(cand.get("kind", ""))
        if fetcher is None:
            failed.append("%s: 未知类型 %s" % (cand.get("id"), cand.get("kind")))
            continue
        try:
            entry, why = fetcher(cand, images_dir, seq)
        except Exception as exc:  # noqa: BLE001
            failed.append("%s: 提取失败 %s" % (cand.get("id"), exc))
            continue
        if entry is None:
            failed.append(why or "%s: 未提取" % cand.get("id"))
        else:
            entry["id"] = cand.get("id")
            entries.append(entry)
    return entries, failed


def merge_entries(existing: Any, fresh: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按 dest 去重合并；已 ok=true 的条目不被覆盖（幂等，且不与 docx 链路互踩）。"""
    merged: Dict[str, Dict[str, Any]] = {}
    for item in existing if isinstance(existing, list) else []:
        if isinstance(item, dict) and item.get("dest"):
            merged[item["dest"]] = item
    for item in fresh:
        old = merged.get(item["dest"])
        if old and old.get("ok"):
            continue
        merged[item["dest"]] = item
    return list(merged.values())


def _write_manifests(out_dir: str, entries: List[Dict[str, Any]]) -> Tuple[str, str]:
    manifest_path = os.path.join(out_dir, "images_manifest.json")
    done_path = os.path.join(out_dir, "images_done.json")
    for target in (manifest_path, done_path):
        try:
            existing = read_json(target) if os.path.exists(target) else []
        except Exception:  # noqa: BLE001 — 清单损坏时重建，不因此丢本次提取
            existing = []
        write_json(target, merge_entries(existing, entries))
    return manifest_path, done_path


def _cap_candidates(cands: List[Dict[str, Any]], limit: int) -> Tuple[List[Dict[str, Any]], int]:
    """按 `_cand_rank` 保留前 limit 个，再排回页序输出。

    候选越多越费 token，而选图只需要少数几张。返回时排回原顺序（页序），
    摘要读起来才顺。
    """
    if limit <= 0 or len(cands) <= limit:
        return cands, 0
    indexed = list(enumerate(cands))
    indexed.sort(key=lambda pair: _cand_rank(pair[1]))
    keep = sorted(indexed[:limit], key=lambda pair: pair[0])
    return [c for _, c in keep], len(cands) - limit


def _print_probe_summary(cands: List[Dict[str, Any]], dropped: int, skipped_n: int) -> None:
    """只打选图必需的信息：序号 + 页码 + 短线索。

    不打 id（长且可用序号代替）、不打像素/显示尺寸（阈值已筛过，选图用不上）、
    不逐条打 skip 明细（模型不需要知道哪张图因为 30x27pt 被滤掉）。
    """
    for i, c in enumerate(cands, 1):
        page = c.get("page")
        page_tag = ("p%s" % page) if page not in (None, "") else "-"
        print("  [%d] %-5s %s" % (i, page_tag, c.get("nearby_text") or "(无线索)"),
              file=sys.stderr)
    tail = []
    if dropped:
        tail.append("另有 %d 张候选未列出（超上限，已优先保留有内容线索的）" % dropped)
    if skipped_n:
        tail.append("%d 张被阈值滤掉（图标/装饰/跨页重复）" % skipped_n)
    if tail:
        print("  (%s)" % "；".join(tail), file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="探查 / 按需提取本地资料里的真实嵌入图片")
    parser.add_argument("--materials", nargs="+", default=[],
                        help="资料文件绝对路径（--probe / --all 需要）")
    parser.add_argument("--out-dir", required=True, help="sources 目录；图片落 <out-dir>/images/")
    parser.add_argument("--max-workers", type=int, default=4, help="资料间并发数（默认 4）")
    parser.add_argument("--max-candidates", type=int, default=MAX_CANDIDATES_DEFAULT,
                        help="probe 候选数上限（默认 %d，0 = 不限）" % MAX_CANDIDATES_DEFAULT)
    parser.add_argument("--verbose", action="store_true",
                        help="打印每张图被跳过的明细（默认只给汇总计数，省 token）")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true",
                      help="只扫候选清单（含邻近文字线索），不落盘图片")
    mode.add_argument("--select", nargs="+", metavar="N_OR_ID",
                      help="按 probe 摘要里的序号（或完整 id）只提取选中的图")
    mode.add_argument("--all", action="store_true",
                      help="全量提取（仅用户明确要求全部配图时用）")
    args = parser.parse_args()

    out_dir = os.path.abspath(os.path.expanduser(args.out_dir))
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as exc:
        emit_result({"success": False, "error": "无法创建 %s: %s" % (out_dir, exc)})
        return 2
    probe_path = os.path.join(out_dir, "images_probe.json")

    # ---- select：从 probe 清单按序号 / id 取回定位信息，只提这几张 ----
    if args.select:
        if not os.path.exists(probe_path):
            emit_result({"success": False,
                         "error": "缺 %s，请先跑 --probe" % probe_path})
            return 2
        try:
            pool = read_json(probe_path)
        except Exception as exc:  # noqa: BLE001
            emit_result({"success": False, "error": "读取 %s 失败: %s" % (probe_path, exc)})
            return 2
        if not isinstance(pool, list):
            emit_result({"success": False, "error": "%s 必须是数组" % probe_path})
            return 2

        by_id = {c.get("id"): c for c in pool if isinstance(c, dict)}
        picked, unknown = [], []
        for wanted in args.select:
            token = str(wanted).lstrip("[").rstrip("]")  # 容忍直接粘 "[3]"
            if token.isdigit():
                idx = int(token) - 1
                if 0 <= idx < len(pool):
                    picked.append(pool[idx])
                else:
                    unknown.append(wanted)
            elif token in by_id:
                picked.append(by_id[token])
            else:
                unknown.append(wanted)

        images_dir = os.path.join(out_dir, "images")
        if picked:
            os.makedirs(images_dir, exist_ok=True)
        entries, failed = fetch_many(picked, images_dir)
        manifest_path, done_path = _write_manifests(out_dir, entries)

        for line in failed + ["未知选项: %s" % u for u in unknown]:
            print("[extract-embedded] skip: %s" % line, file=sys.stderr)
        emit_result({"success": not unknown, "mode": "select",
                     "requested": len(args.select), "extracted": len(entries),
                     "failed": failed, "unknown": unknown,
                     "images_dir": images_dir,
                     "manifest_path": manifest_path, "done_path": done_path})
        return 0

    # ---- probe / all：都要先扫候选 ----
    if not args.materials:
        emit_result({"success": False, "error": "--probe / --all 需要 --materials"})
        return 2

    materials = [os.path.abspath(os.path.expanduser(m)) for m in args.materials]
    workers = max(1, min(args.max_workers, len(materials)))
    with ThreadPoolExecutor(max_workers=workers) as pool_ex:
        results = list(pool_ex.map(probe_one, materials))

    cands: List[Dict[str, Any]] = []
    skipped: List[str] = []
    for got, missed in results:
        cands.extend(got)
        skipped.extend(missed)

    # skip 明细默认不进上下文：模型不需要知道"slide21 的图 30x27pt 被滤掉"。
    if args.verbose:
        for line in skipped:
            print("[extract-embedded] skip: %s" % line, file=sys.stderr)

    if args.probe:
        kept, dropped = _cap_candidates(cands, args.max_candidates)
        write_json(probe_path, kept)   # 序号 = 本文件下标 + 1，与摘要一致
        _print_probe_summary(kept, dropped, len(skipped))
        emit_result({"success": True, "mode": "probe", "candidates": len(kept),
                     "dropped_over_limit": dropped, "skipped_count": len(skipped),
                     "probe_path": probe_path})
        return 0

    # --all：不截断（用户明确要全部）
    images_dir = os.path.join(out_dir, "images")
    if cands:
        os.makedirs(images_dir, exist_ok=True)
    write_json(probe_path, cands)
    entries, failed = fetch_many(cands, images_dir)
    manifest_path, done_path = _write_manifests(out_dir, entries)
    if args.verbose:
        for line in failed:
            print("[extract-embedded] skip: %s" % line, file=sys.stderr)
    emit_result({"success": True, "mode": "all", "extracted": len(entries),
                 "skipped_count": len(skipped) + len(failed), "images_dir": images_dir,
                 "probe_path": probe_path,
                 "manifest_path": manifest_path, "done_path": done_path})
    return 0


if __name__ == "__main__":
    sys.exit(main())
