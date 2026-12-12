#!/usr/bin/env python3
"""Unified parser for .docx / .doc / .pptx / .ppt / .xlsx / .xls / .csv / .pdf / .md files.

Extracts, in a single pass:
  - plain text + a structural outline (headings / slide titles / sheet names)
  - every embedded image, saved to a local assets directory
  - a manifest JSON that maps each image to *where it came from* in the document

Legacy .ppt files are auto-converted to .pptx via LibreOffice headless before
parsing. LibreOffice (libreoffice-impress) must be installed for .ppt support.
Legacy .doc files are auto-converted to .docx via LibreOffice headless before
parsing. LibreOffice must be installed for .doc support.
Legacy .xls files are auto-converted to .xlsx via LibreOffice headless before
parsing. LibreOffice must be installed for .xls support.

It deliberately does NOT analyze image content. Image understanding is handled
by the agent after extraction. Each image entry in the manifest starts with
"analyzed": false and an empty "description", so the agent can fill the
description back in after analyzing.

Usage:
    python extract.py <file> [--out-dir DIR]
    python extract.py <file> --stream [--out-dir DIR] [--section-level N]

Streaming mode (--stream) yields sections progressively as JSON Lines,
one logical section per line, without loading the whole file into memory.

Default out-dir is ".codeartsdoer/document_explorer/<source_file_stem>" under the project root
(auto-detected by walking upward from CWD for a .git directory, falls back to CWD),
so each file gets its own sub-directory and multi-file parses won't overwrite
each other's manifest.
Writes (batch mode):
    <out-dir>/manifest.json          # the structured result the agent reads
    <out-dir>/images/<id>.<ext>      # extracted images, one file per image

Writes (streaming mode):
    <out-dir>/manifest.jsonl         # one JSON object per section/image
    <out-dir>/images/<id>.<ext>      # extracted images, one file per image
"""

import argparse
import base64
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

# --------------------------------------------------------------------------- #
# Dependency auto-install
# --------------------------------------------------------------------------- #
# Map: file_type -> list of (pip_package_name, python_import_name)
_DEPS = {
    "docx": [("python-docx", "docx"), ("Pillow", "PIL")],
    "doc":  [("python-docx", "docx"), ("Pillow", "PIL")],
    "pptx": [("python-pptx", "pptx"), ("Pillow", "PIL")],
    "ppt":  [("python-pptx", "pptx"), ("Pillow", "PIL")],
    "xlsx": [("openpyxl", "openpyxl"), ("formulas", "formulas"), ("Pillow", "PIL")],
    "xls":  [("xlrd", "xlrd"), ("openpyxl", "openpyxl"), ("Pillow", "PIL")],
    "csv":  [],
    "pdf":  [("pdfplumber", "pdfplumber"), ("pypdf", "pypdf"), ("Pillow", "PIL")],
    "md":   [("Pillow", "PIL")],
}


def _find_libreoffice() -> str | None:
    """Find LibreOffice executable across platforms.

    On Linux/macOS: looks for 'libreoffice' on PATH.
    On Windows: searches common install paths (Program Files, Program Files (x86))
    and also checks PATH for 'soffice'.
    Returns the executable path if found, None otherwise."""
    is_win = sys.platform == "win32"

    if not is_win:
        lo = shutil.which("libreoffice")
        if lo:
            return lo

    if is_win:
        candidates = [
            Path("C:/Program Files/LibreOffice/program/soffice.exe"),
            Path("C:/Program Files (x86)/LibreOffice/program/soffice.exe"),
        ]
        env_pf = os.environ.get("PROGRAMFILES", "")
        env_pf86 = os.environ.get("PROGRAMFILES(X86)", "")
        if env_pf:
            candidates.append(Path(env_pf) / "LibreOffice" / "program" / "soffice.exe")
        if env_pf86:
            candidates.append(Path(env_pf86) / "LibreOffice" / "program" / "soffice.exe")
        for c in candidates:
            if c.exists():
                return str(c)
        soffice = shutil.which("soffice")
        if soffice:
            return soffice
        soffice_exe = shutil.which("soffice.exe")
        if soffice_exe:
            return soffice_exe

    return None


def _install_libreoffice(component: str) -> None:
    """Attempt to install LibreOffice automatically.

    On Linux: uses apt-get.
    On Windows: provides a helpful message with download URL (no silent install).
    On macOS: provides a helpful message with brew command."""
    is_win = sys.platform == "win32"
    is_mac = sys.platform == "darwin"

    if is_win:
        raise RuntimeError(
            "LibreOffice is required to parse legacy Office files (.doc/.ppt/.xls) "
            "but was not found on this Windows system. Please install it manually:\n"
            "  1. Download from https://www.libreoffice.org/download/\n"
            "  2. Install to the default location (Program Files\\LibreOffice)\n"
            "  3. The script will auto-detect soffice.exe in standard paths\n"
            "Alternatively, use the modern format (.docx/.pptx/.xlsx) instead."
        )

    if is_mac:
        raise RuntimeError(
            "LibreOffice is required to parse legacy Office files (.doc/.ppt/.xls) "
            "but was not found on this macOS system. Install it with:\n"
            "  brew install --cask libreoffice\n"
            "Alternatively, use the modern format (.docx/.pptx/.xlsx) instead."
        )

    print(f"[extract] LibreOffice not found, attempting apt install ({component}) ...",
          file=sys.stderr)
    try:
        subprocess.check_call(
            ["apt-get", "update", "-qq"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        subprocess.check_call(
            ["apt-get", "install", "-y", "-qq", component],
            stdout=subprocess.stderr, stderr=subprocess.stderr,
        )
    except Exception as e:
        raise RuntimeError(
            "LibreOffice is required to parse legacy Office files but could not be "
            f"installed automatically ({e}). Install it manually with: "
            f"apt-get install {component}"
        ) from e


def _ensure_deps(ftype: str) -> None:
    """Check that every Python package required for *ftype* is importable.
    Auto-install via pip if anything is missing. For legacy formats (.doc/.ppt/.xls),
    also verify LibreOffice is available and attempt platform-appropriate install."""

    needed = _DEPS.get(ftype, [])
    missing: list[str] = []
    for pip_name, import_name in needed:
        try:
            importlib.import_module(import_name)
        except ImportError:
            missing.append(pip_name)

    if missing:
        print(f"[extract] Installing missing packages: {', '.join(missing)} ...",
              file=sys.stderr)
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--break-system-packages",
             "-q", *missing],
            stdout=sys.stderr,
        )
        for pip_name, import_name in needed:
            if pip_name in missing:
                importlib.import_module(import_name)

    libreoffice_types = {"ppt": "libreoffice-impress", "doc": "libreoffice-writer"}
    if ftype in libreoffice_types and not _find_libreoffice():
        _install_libreoffice(libreoffice_types[ftype])

IMG_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff",
            ".webp", ".emf", ".wmf", ".svg"}

# XLSX/XLS row extraction policy: small sheets are extracted in full so that
# data-definition documents (field/enum definitions, small lookup tables) are
# not truncated; large sheets keep a leading sample to bound manifest size.
XLS_FULL_ROW_THRESHOLD = 30    # sheets with <= this many rows are extracted in full
XLS_LARGE_SAMPLE_LIMIT = 30    # larger sheets keep this many leading rows as a sample
# OOXML stores media under these zip prefixes regardless of how it's referenced.
MEDIA_PREFIXES = {"docx": "word/media/", "pptx": "ppt/media/", "xlsx": "xl/media/"}


# --------------------------------------------------------------------------- #
# Image collection (shared by every parser)
# --------------------------------------------------------------------------- #
class ImageCollector:
    """Saves image bytes once (deduped by content hash) and records context."""

    def __init__(self, images_dir: Path):
        self.images_dir = images_dir
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self._by_hash: dict[str, dict] = {}
        self._order: list[dict] = []

    def add(self, data: bytes, ext: str, source: str, nearby_text: str = "") -> dict:
        if not data:
            return {}
        h = hashlib.sha1(data).hexdigest()
        ext = ("." + ext.lstrip(".").lower()) if ext else ".bin"
        if ext == ".jpeg":
            ext = ".jpg"
        if h in self._by_hash:
            # Already saved (e.g. same picture reused on several slides). Keep the
            # first, richer context but note the extra location.
            entry = self._by_hash[h]
            if source and source not in entry["source"]:
                entry["source"] += f"; {source}"
            return entry
        idx = len(self._order) + 1
        img_id = f"img-{idx:03d}"
        out_path = self.images_dir / f"{img_id}{ext}"
        out_path.write_bytes(data)
        w, h_px = _dimensions(data)
        entry = {
            "id": img_id,
            "path": str(out_path),
            "format": ext.lstrip("."),
            "width_px": w,
            "height_px": h_px,
            "source": source or "location not determined",
            "nearby_text": _clip(nearby_text, 280),
            "analyzed": False,   # set True by the agent after analyzeImage
            "description": None,  # filled in by the agent to cache the analysis
        }
        self._by_hash[h] = entry
        self._order.append(entry)
        return entry

    @property
    def images(self) -> list[dict]:
        return self._order


def _dimensions(data: bytes):
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            return im.width, im.height
    except Exception:
        return None, None


def _clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    return text if len(text) <= n else text[: n - 1] + "\u2026"


def _zip_media_sweep(path: Path, file_type: str, collector: ImageCollector):
    """Catch every image in the archive, including ones the library walk misses
    (headers/footers, slide backgrounds, masters). Deduped, so it never doubles
    up with images already added with richer context."""
    prefix = MEDIA_PREFIXES.get(file_type)
    if not prefix:
        return
    try:
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if not name.startswith(prefix):
                    continue
                ext = Path(name).suffix.lower()
                if ext not in IMG_EXTS:
                    continue
                collector.add(zf.read(name), ext, source="", nearby_text="")
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# DOCX
# --------------------------------------------------------------------------- #
def parse_docx(path: Path, collector: ImageCollector) -> dict:
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(str(path))
    text_parts, outline = [], []

    # Build element -> paragraph mapping for format-based heading detection
    _elem_to_para = {p._element: p for p in doc.paragraphs}

    # Map every image relationship to its zip part name so we can attach context.
    rid_to_part = {}
    for rid, rel in doc.part.rels.items():
        try:
            if "image" in rel.reltype:
                rid_to_part[rid] = rel.target_part.partname.lstrip("/")
        except Exception:
            pass

    current_heading = ""
    last_text = ""  # most recent non-empty paragraph, used when an image sits alone
    contexts: dict[str, tuple[str, str]] = {}  # partname -> (source, nearby_text)

    for block in doc.element.body.iterchildren():
        if block.tag == qn("w:p"):
            para_text = "".join(t.text or "" for t in block.iter(qn("w:t")))
            style = block.find(qn("w:pPr"))
            style_name = ""
            if style is not None:
                ps = style.find(qn("w:pStyle"))
                if ps is not None:
                    style_name = ps.get(qn("w:val"), "")
            is_heading = style_name.lower().startswith("heading") or style_name.lower() == "title"
            if not is_heading and style_name.lower() in ("normal", ""):
                p = _elem_to_para.get(block)
                if p:
                    is_heading, _ = _is_docx_heading_by_format(p)
            if is_heading:
                current_heading = para_text.strip()
                if current_heading:
                    outline.append(current_heading)
            if para_text.strip():
                text_parts.append(para_text)
            for blip in block.iter(qn("a:blip")):
                rid = blip.get(qn("r:embed")) or blip.get(qn("r:link"))
                part = rid_to_part.get(rid)
                if part:
                    where = f"after heading '{current_heading}'" if current_heading else "body"
                    contexts[part] = (where, para_text.strip() or last_text)
            if para_text.strip():
                last_text = para_text.strip()
        elif block.tag == qn("w:tbl"):
            rows = []
            for tr in block.iter(qn("w:tr")):
                cells = ["".join(t.text or "" for t in tc.iter(qn("w:t")))
                         for tc in tr.iter(qn("w:tc"))]
                rows.append(" | ".join(cells))
            if rows:
                text_parts.append("[table]\n" + "\n".join(rows))

    # Extract images with the context we gathered, then sweep for any stragglers.
    try:
        with zipfile.ZipFile(str(path)) as zf:
            for part, (where, near) in contexts.items():
                try:
                    data = zf.read(part)
                except KeyError:
                    continue
                collector.add(data, Path(part).suffix, where, near)
    except Exception:
        pass
    _zip_media_sweep(path, "docx", collector)

    text = "\n\n".join(text_parts)
    return {
        "outline": outline,
        "text": text,
        "stats": {"paragraphs": len(text_parts), "headings": len(outline),
                  "words": len(text.split())},
    }


# --------------------------------------------------------------------------- #
# DOCX streaming
# --------------------------------------------------------------------------- #
def parse_docx_streaming(path: Path, images_dir: Path, section_level: int = 1):
    """Yield one dict per logical section (heading at section_level), containing:
    {"type": "section", "section_id", "heading", "level", "text", "images", "stats"}
    On completion yields {"type": "done", "outline": [...], "total_images": N}."""
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(str(path))
    rid_to_part = {}
    for rid, rel in doc.part.rels.items():
        try:
            if "image" in rel.reltype:
                rid_to_part[rid] = rel.target_part.partname.lstrip("/")
        except Exception:
            pass

    # Build element -> paragraph mapping for format-based heading detection
    _elem_to_para = {p._element: p for p in doc.paragraphs}

    collector = ImageCollector(images_dir)
    current = {"heading": "", "level": 0, "text_parts": [], "image_ids": []}
    section_idx = 0

    def _flush():
        nonlocal section_idx, collector
        if not current["text_parts"] and not current["image_ids"]:
            return None
        section_idx += 1
        sid = f"sec-{section_idx:03d}"
        text = "\n\n".join(current["text_parts"])
        images = collector.images
        result = {
            "type": "section",
            "section_id": sid,
            "heading": current["heading"] or f"(untitled section {section_idx})",
            "level": current["level"],
            "text": text,
            "images": images,
            "stats": {"paragraphs": len(current["text_parts"]), "words": len(text.split()),
                      "images": len(images)},
        }
        collector = ImageCollector(images_dir)
        current["text_parts"] = []
        current["image_ids"] = []
        return result

    for block in doc.element.body.iterchildren():
        if block.tag == qn("w:p"):
            para_text = "".join(t.text or "" for t in block.iter(qn("w:t")))
            style = block.find(qn("w:pPr"))
            style_name = ""
            if style is not None:
                ps = style.find(qn("w:pStyle"))
                if ps is not None:
                    style_name = ps.get(qn("w:val"), "")
            is_heading = style_name.lower().startswith("heading") or style_name.lower() == "title"
            heading_level = 0
            if style_name.lower().startswith("heading"):
                try:
                    heading_level = int(re.search(r'\d+', style_name.lower()).group())
                except Exception:
                    heading_level = section_level
            elif style_name.lower() == "title":
                heading_level = 1
            elif style_name.lower() in ("normal", ""):
                p = _elem_to_para.get(block)
                if p:
                    fmt_heading, fmt_level = _is_docx_heading_by_format(p)
                    if fmt_heading:
                        is_heading = True
                        heading_level = fmt_level if fmt_level > 0 else 1

            if is_heading and heading_level == section_level:
                flushed = _flush()
                if flushed:
                    yield flushed
                current["heading"] = para_text.strip()
                current["level"] = heading_level
            else:
                for blip in block.iter(qn("a:blip")):
                    rid = blip.get(qn("r:embed")) or blip.get(qn("r:link"))
                    part = rid_to_part.get(rid)
                    if part:
                        where = f"after heading '{current['heading']}'" if current["heading"] else "body"
                        try:
                            with zipfile.ZipFile(str(path)) as zf:
                                data = zf.read(part)
                            collector.add(data, Path(part).suffix, where, para_text.strip())
                        except Exception:
                            pass
                if para_text.strip():
                    current["text_parts"].append(para_text)
        elif block.tag == qn("w:tbl"):
            rows = []
            for tr in block.iter(qn("w:tr")):
                cells = ["".join(t.text or "" for t in tc.iter(qn("w:t")))
                         for tc in tr.iter(qn("w:tc"))]
                rows.append(" | ".join(cells))
            if rows:
                current["text_parts"].append("[table]\n" + "\n".join(rows))

    flushed = _flush()
    if flushed:
        yield flushed

    _zip_media_sweep(path, "docx", collector)
    yield {"type": "done", "total_images": len(collector.images)}


# --------------------------------------------------------------------------- #
# PPTX
# --------------------------------------------------------------------------- #
def _pptx_table_to_rows(table) -> list[list[str]]:
    """Extract a python-pptx table into a list of rows (each a list of cell strings)."""
    rows_out: list[list[str]] = []
    for row in table.rows:
        cells: list[str] = []
        for cell in row.cells:
            try:
                cells.append(cell.text.strip())
            except Exception:
                cells.append("")
        rows_out.append(cells)
    return rows_out


def parse_pptx(path: Path, collector: ImageCollector) -> dict:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    prs = Presentation(str(path))
    slides_out, outline, text_parts = [], [], []

    for i, slide in enumerate(prs.slides, 1):
        title = ""
        try:
            if slide.shapes.title and slide.shapes.title.text.strip():
                title = slide.shapes.title.text.strip()
        except Exception:
            pass
        outline.append(f"Slide {i}: {title}" if title else f"Slide {i}")

        slide_text, pictures, tables = [], [], []
        fallback_title = ""

        def walk(shapes):
            nonlocal fallback_title
            for shape in shapes:
                if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                    walk(shape.shapes)
                    continue
                if shape.has_table:
                    rows = _pptx_table_to_rows(shape.table)
                    if rows:
                        tables.append(rows)
                        slide_text.append("[table]\n" + "\n".join(" | ".join(r) for r in rows))
                    continue
                if shape.has_text_frame and shape.text_frame.text.strip():
                    txt = shape.text_frame.text.strip()
                    if not fallback_title:
                        fallback_title = txt.split("\n")[0].strip()
                    slide_text.append(txt)
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    pictures.append(shape)

        walk(slide.shapes)

        if not title and fallback_title:
            title = fallback_title
        outline[-1] = f"Slide {i}: {title}" if title else f"Slide {i}"

        notes = ""
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip()
        except Exception:
            pass

        near = " ".join(slide_text)
        for shape in pictures:
            try:
                img = shape.image
                src = f"Slide {i}" + (f": {title}" if title else "")
                collector.add(img.blob, img.ext, src, near)
            except Exception:
                pass

        body = "\n".join(slide_text)
        block = f"## Slide {i}" + (f" — {title}" if title else "")
        if body:
            block += "\n" + body
        if notes:
            block += f"\n[speaker notes] {notes}"
        text_parts.append(block)
        slide_entry = {"index": i, "title": title,
                       "text": body, "notes": notes,
                       "image_count": len(pictures)}
        if tables:
            slide_entry["tables"] = tables
        slides_out.append(slide_entry)

    _zip_media_sweep(path, "pptx", collector)

    return {
        "outline": outline,
        "text": "\n\n".join(text_parts),
        "slides": slides_out,
        "stats": {"slides": len(slides_out)},
    }


# --------------------------------------------------------------------------- #
# PPTX streaming — yields one slide per section
# --------------------------------------------------------------------------- #
def parse_pptx_streaming(path: Path, images_dir: Path, section_level: int = 1):
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    prs = Presentation(str(path))
    collector = ImageCollector(images_dir)
    total = len(list(prs.slides))

    for i, slide in enumerate(prs.slides, 1):
        title = ""
        try:
            if slide.shapes.title and slide.shapes.title.text.strip():
                title = slide.shapes.title.text.strip()
        except Exception:
            pass

        slide_text, pictures, tables = [], [], []
        fallback_title = ""

        def walk(shapes):
            nonlocal fallback_title
            for shape in shapes:
                if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                    walk(shape.shapes)
                    continue
                if shape.has_table:
                    rows = _pptx_table_to_rows(shape.table)
                    if rows:
                        tables.append(rows)
                        slide_text.append("[table]\n" + "\n".join(" | ".join(r) for r in rows))
                    continue
                if shape.has_text_frame and shape.text_frame.text.strip():
                    txt = shape.text_frame.text.strip()
                    if not fallback_title:
                        fallback_title = txt.split("\n")[0].strip()
                    slide_text.append(txt)
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    pictures.append(shape)

        walk(slide.shapes)

        if not title and fallback_title:
            title = fallback_title

        notes = ""
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip()
        except Exception:
            pass

        near = " ".join(slide_text)
        for shape in pictures:
            try:
                img = shape.image
                src = f"Slide {i}" + (f": {title}" if title else "")
                collector.add(img.blob, img.ext, src, near)
            except Exception:
                pass

        body = "\n".join(slide_text)
        block = f"## Slide {i}" + (f" — {title}" if title else "")
        if body:
            block += "\n" + body
        if notes:
            block += f"\n[speaker notes] {notes}"

        section_images = list(collector.images)
        yield {
            "type": "section",
            "section_id": f"slide-{i:03d}",
            "heading": title or f"Slide {i}",
            "level": 1,
            "text": block,
            "images": section_images,
            "tables": tables,
            "stats": {"slide": i, "total_slides": total, "images": len(pictures)},
        }
        collector = ImageCollector(images_dir)

    _zip_media_sweep(path, "pptx", collector)
    yield {"type": "done", "total_images": len(collector.images)}


def _libreoffice_convert(src_path: Path, target_format: str, out_dir: str) -> Path:
    """Convert a legacy Office file via LibreOffice headless.

    Uses _find_libreoffice() to locate the executable across platforms.
    Returns the path to the converted file.
    Raises RuntimeError if LibreOffice is not found or conversion fails."""
    lo_exe = _find_libreoffice()
    if not lo_exe:
        raise RuntimeError(
            "LibreOffice is required to convert legacy Office files but was not found. "
            "Please install LibreOffice or use the modern format (.docx/.pptx/.xlsx) instead."
        )
    proc = subprocess.run(
        [lo_exe, "--headless", "--convert-to", target_format,
         str(src_path), "--outdir", out_dir],
        capture_output=True, timeout=180,
    )
    converted = Path(out_dir) / (src_path.stem + "." + target_format)
    if not converted.exists():
        stderr = proc.stderr.decode(errors="replace").strip()
        raise RuntimeError(
            f"LibreOffice conversion to .{target_format} failed. stderr: {stderr}"
        )
    return converted


# --------------------------------------------------------------------------- #
# DOC (legacy binary format → convert to DOCX via LibreOffice, then parse)
# --------------------------------------------------------------------------- #
def parse_doc(path: Path, collector: ImageCollector) -> dict:
    """Convert a legacy .doc file to .docx using LibreOffice headless, then
    delegate to parse_docx."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        docx_path = _libreoffice_convert(path, "docx", td)
        result = parse_docx(docx_path, collector)
        result["converted_from"] = "doc"
        result.setdefault("note", "")
        if result["note"]:
            result["note"] += " "
        result["note"] += (
            "This file was originally in legacy .doc format and was "
            "auto-converted to .docx for parsing."
        )
        return result


def parse_doc_streaming(path: Path, images_dir: Path, section_level: int = 1):
    """Convert .doc to .docx via LibreOffice, then delegate to parse_docx_streaming."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        docx_path = _libreoffice_convert(path, "docx", td)
        for chunk in parse_docx_streaming(docx_path, images_dir, section_level):
            if chunk["type"] == "done":
                chunk["converted_from"] = "doc"
            yield chunk


# --------------------------------------------------------------------------- #
# PPT (legacy binary format → convert to PPTX via LibreOffice, then parse)
# --------------------------------------------------------------------------- #
def parse_ppt(path: Path, collector: ImageCollector) -> dict:
    """Convert a legacy .ppt file to .pptx using LibreOffice headless, then
    delegate to parse_pptx."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        pptx_path = _libreoffice_convert(path, "pptx", td)
        result = parse_pptx(pptx_path, collector)
        result["converted_from"] = "ppt"
        result.setdefault("note", "")
        if result["note"]:
            result["note"] += " "
        result["note"] += (
            "This file was originally in legacy .ppt format and was "
            "auto-converted to .pptx for parsing."
        )
        return result


def parse_ppt_streaming(path: Path, images_dir: Path, section_level: int = 1):
    """Convert .ppt to .pptx via LibreOffice, then delegate to parse_pptx_streaming."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        pptx_path = _libreoffice_convert(path, "pptx", td)
        for chunk in parse_pptx_streaming(pptx_path, images_dir, section_level):
            if chunk["type"] == "done":
                chunk["converted_from"] = "ppt"
            yield chunk


# --------------------------------------------------------------------------- #
# XLSX
# --------------------------------------------------------------------------- #
def _cell_ref(col0: int, row0: int) -> str:
    col, c = "", col0 + 1
    while c:
        c, rem = divmod(c - 1, 26)
        col = chr(65 + rem) + col
    return f"{col}{row0 + 1}"


def _to_python_native(val):
    """Convert numpy/array types to JSON-serializable Python native types."""
    try:
        import numpy as np
        if isinstance(val, np.ndarray):
            val = val.item() if val.size == 1 else val.tolist()
        if isinstance(val, (np.integer,)):
            val = int(val)
        if isinstance(val, (np.floating,)):
            val = float(val)
        if isinstance(val, (np.bool_,)):
            val = bool(val)
    except ImportError:
        pass
    if isinstance(val, (list, tuple)) and len(val) == 1:
        if isinstance(val[0], (list, tuple)) and len(val[0]) == 1:
            return _to_python_native(val[0][0])
        return _to_python_native(val[0])
    return val


def _parse_cell_ref(ref: str) -> tuple[int, int] | None:
    """Parse Excel cell reference like 'B3' into (col0_index, row0_index)."""
    m = re.match(r"^([A-Z]+)(\d+)$", ref.upper().strip())
    if not m:
        return None
    col_str, row_str = m.group(1), m.group(2)
    col0 = 0
    for ch in col_str:
        col0 = col0 * 26 + (ord(ch) - ord("A") + 1)
    col0 -= 1
    row0 = int(row_str) - 1
    return (col0, row0)


def _scan_formula_cells(wb_data_only, wb_formulas, sample_range: int = 6):
    """Scan formula cells across sheets. Returns a dict keyed by (sheet_name, cell_ref)
    with {formula, cached_value, computed_value, col0, row0}.
    Only scans up to sample_range rows per sheet for efficiency."""
    formula_cells = {}
    total_formula_count = 0

    for ws in wb_formulas.worksheets:
        max_row = ws.max_row or 0
        max_col = ws.max_column or 0
        scan_row_limit = min(max_row, sample_range)

        ws_data = wb_data_only[ws.title]
        for row in ws.iter_rows(min_row=1, max_row=scan_row_limit,
                                  min_col=1, max_col=max_col):
            for cell in row:
                if cell.value and isinstance(cell.value, str) and cell.value.startswith("="):
                    total_formula_count += 1
                    ref = cell.coordinate
                    col0, row0 = cell.column - 1, cell.row - 1
                    cached = ws_data[cell.coordinate].value
                    formula_cells[(ws.title, ref)] = {
                        "formula": cell.value,
                        "cached_value": cached,
                        "computed_value": None,
                        "col0": col0,
                        "row0": row0,
                    }

    return formula_cells, total_formula_count


def _resolve_with_formulas_lib(path: Path, formula_cells: dict, timeout_s: int = 60) -> int:
    """Level 2: Use formulas library to compute missing formula values.
    Returns the number of cells resolved. Logs progress to stderr."""
    import signal
    import platform

    resolved = 0
    missing_cells = {k: v for k, v in formula_cells.items()
                     if v["cached_value"] is None}
    if not missing_cells:
        return 0

    print(f"[extract][formula] Level 2: attempting formulas lib, "
          f"{len(missing_cells)} cells with missing cached values", file=sys.stderr)

    try:
        import formulas
    except ImportError:
        print("[extract][formula] formulas lib not available, skipping level 2",
              file=sys.stderr)
        return 0

    try:
        if platform.system() != "Windows":
            def _timeout_handler(signum, frame):
                raise TimeoutError("formulas lib evaluation timed out")
            old_handler = signal.signal(signal.SIGALRM, _timeout_handler)
            signal.alarm(timeout_s)

        try:
            print(f"[extract][formula] Loading model from {path}...", file=sys.stderr)
            xl_model = formulas.ExcelModel().loads(str(path)).finish()
            sol = xl_model.calculate()

            filename_upper = path.name.upper()
            for key, info in missing_cells.items():
                sheet_name, cell_ref = key
                search_key = f"'[{filename_upper}]{sheet_name.upper()}'!{cell_ref}"
                alt_key = f"'[{path.name}]{sheet_name}'!{cell_ref}"

                found = False
                for sol_key in sol:
                    if sol_key.upper() == search_key.upper() or \
                       sol_key == alt_key:
                        rng = sol[sol_key]
                        try:
                            val = rng.value
                            computed = _to_python_native(val)
                            formula_cells[key]["computed_value"] = computed
                            resolved += 1
                            found = True
                        except Exception as e:
                            print(f"[extract][formula] Failed to extract value for "
                                  f"{cell_ref} in sheet '{sheet_name}': {e}",
                                  file=sys.stderr)
                        break
                if not found:
                    print(f"[extract][formula] Could not resolve {cell_ref} "
                          f"in sheet '{sheet_name}' via formulas lib", file=sys.stderr)

            print(f"[extract][formula] Level 2 resolved {resolved}/{len(missing_cells)} cells",
                  file=sys.stderr)

        finally:
            if platform.system() != "Windows":
                signal.alarm(0)
                signal.signal(signal.SIGALRM, old_handler)

    except TimeoutError:
        print("[extract][formula] Level 2 timed out, falling back to level 3",
              file=sys.stderr)
    except Exception as e:
        print(f"[extract][formula] Level 2 failed: {e}, falling back to level 3",
              file=sys.stderr)

    return resolved


def _resolve_with_libreoffice_csv(path: Path, formula_cells: dict,
                                    sample_range: int = 6) -> int:
    """Level 3: Use LibreOffice CSV export to compute formula values.
    Returns the number of cells resolved. Logs progress to stderr."""
    import tempfile

    resolved = 0
    missing_cells = {k: v for k, v in formula_cells.items()
                     if v["cached_value"] is None and v["computed_value"] is None}
    if not missing_cells:
        return 0

    lo_exe = _find_libreoffice()
    if not lo_exe:
        print("[extract][formula] Level 3: LibreOffice not found, cannot resolve",
              file=sys.stderr)
        return 0

    print(f"[extract][formula] Level 3: attempting LibreOffice CSV export, "
          f"{len(missing_cells)} unresolved cells", file=sys.stderr)

    sheet_names = set(k[0] for k in missing_cells)
    csv_data = {}

    with tempfile.TemporaryDirectory() as td:
        for sname in sheet_names:
            try:
                proc = subprocess.run(
                    [lo_exe, "--headless", "--convert-to",
                     f"csv:{sname}", str(path), "--outdir", td],
                    capture_output=True, timeout=120,
                )
                csv_file = Path(td) / (path.stem + ".csv")
                if csv_file.exists():
                    csv_content = csv_file.read_text(encoding="utf-8", errors="replace")
                    rows = list(csv_mod.reader(io.StringIO(csv_content)))
                    csv_data[sname] = rows
                    print(f"[extract][formula] LibreOffice exported sheet '{sname}', "
                          f"{len(rows)} rows", file=sys.stderr)
            except Exception as e:
                print(f"[extract][formula] LibreOffice CSV export failed for "
                      f"sheet '{sname}': {e}", file=sys.stderr)

    for key, info in missing_cells.items():
        sheet_name, cell_ref = key
        col0, row0 = info["col0"], info["row0"]
        rows = csv_data.get(sheet_name)
        if rows and row0 < len(rows) and col0 < len(rows[row0]):
            val = rows[row0][col0]
            formula_cells[key]["computed_value"] = val
            resolved += 1
        else:
            print(f"[extract][formula] Level 3 could not locate {cell_ref} "
                  f"in sheet '{sheet_name}' CSV", file=sys.stderr)

    print(f"[extract][formula] Level 3 resolved {resolved}/{len(missing_cells)} cells",
          file=sys.stderr)
    return resolved


def _resolve_formula_values(path: Path, wb_data_only, wb_formulas,
                              sample_range: int = 6) -> dict:
    """Three-level cascade to resolve formula cell values.
    Returns {formula_cells, formula_resolution} dict."""
    formula_cells, total_count = _scan_formula_cells(wb_data_only, wb_formulas,
                                                       sample_range)

    if not formula_cells:
        return {
            "formula_cells": {},
            "formula_resolution": {
                "method": "none",
                "total_formula_cells": 0,
                "resolved_count": 0,
                "unresolved_count": 0,
            },
        }

    missing_cached = sum(1 for v in formula_cells.values()
                         if v["cached_value"] is None)

    if missing_cached == 0:
        print(f"[extract][formula] All {total_count} formula cells have cached values "
              f"(Level 1 sufficient)", file=sys.stderr)
        return {
            "formula_cells": formula_cells,
            "formula_resolution": {
                "method": "cached_only",
                "total_formula_cells": total_count,
                "resolved_count": total_count,
                "unresolved_count": 0,
            },
        }

    print(f"[extract][formula] {missing_cached}/{total_count} formula cells "
          f"lack cached values, starting cascade resolution", file=sys.stderr)

    l2_resolved = _resolve_with_formulas_lib(path, formula_cells)
    l3_resolved = _resolve_with_libreoffice_csv(path, formula_cells, sample_range)

    total_resolved = total_count - missing_cached + l2_resolved + l3_resolved
    unresolved = total_count - total_resolved

    if l3_resolved > 0:
        method = "libreoffice_csv"
    elif l2_resolved > 0:
        method = "formulas_lib"
    else:
        method = "partial"

    if unresolved > 0 and method != "partial":
        method = "partial"

    print(f"[extract][formula] Resolution complete: method={method}, "
          f"resolved={total_resolved}/{total_count}, unresolved={unresolved}",
          file=sys.stderr)

    return {
        "formula_cells": formula_cells,
        "formula_resolution": {
            "method": method,
            "total_formula_cells": total_count,
            "resolved_count": total_resolved,
            "unresolved_count": unresolved,
        },
    }


# --------------------------------------------------------------------------- #
# XLSX dimension & image helpers (zip-based, no full openpyxl load required)
# --------------------------------------------------------------------------- #
def _parse_dimension_ref(ref: str) -> tuple[int, int]:
    """Parse an Excel dimension reference like 'A1:J160001' into (max_row, max_col).
    Returns (0, 0) if parsing fails."""
    if ":" in ref:
        _, end = ref.split(":", 1)
    else:
        end = ref
    m = re.match(r"^([A-Z]+)(\d+)$", end.upper().strip())
    if not m:
        return 0, 0
    col_str, row_str = m.group(1), m.group(2)
    col0 = 0
    for ch in col_str:
        col0 = col0 * 26 + (ord(ch) - ord("A") + 1)
    return int(row_str), col0


def _xlsx_sheet_dimensions(path: Path) -> dict[str, tuple[int, int]]:
    """Extract sheet dimensions from xlsx zip without loading openpyxl.
    Reads the <dimension> element from each sheet XML by scanning only the
    first few KB (the dimension element appears before <sheetData>).
    Returns {sheet_name: (max_row, max_col)}.
    For files without a <dimension> element, returns (0, 0) — the caller
    should infer dimensions during row iteration."""
    result: dict[str, tuple[int, int]] = {}
    try:
        with zipfile.ZipFile(str(path)) as zf:
            try:
                wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
                wb_rels_xml = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8")
            except KeyError:
                return result

            # rId -> target file (attributes may appear in any order)
            rid_map: dict[str, str] = {}
            for m in re.finditer(r'<Relationship\b[^>]*/>', wb_rels_xml):
                tag = m.group(0)
                id_m = re.search(r'Id="(rId\d+)"', tag)
                target_m = re.search(r'Target="([^"]*)"', tag)
                if id_m and target_m:
                    rid_map[id_m.group(1)] = target_m.group(1)

            # sheet name -> target file
            sheets: list[tuple[str, str]] = []
            for m in re.finditer(r'<sheet\b[^>]*>', wb_xml):
                tag = m.group(0)
                name_m = re.search(r'name="([^"]*)"', tag)
                rid_m = re.search(r'(?:r:id|rid)="(rId\d+)"', tag, re.I)
                if name_m and rid_m:
                    name = name_m.group(1)
                    target = rid_map.get(rid_m.group(1), "")
                    sheets.append((name, target))

            # Parse dimension from each sheet XML — only read the first 4KB
            # where the <dimension> element appears (before <sheetData>).
            for name, target in sheets:
                if not target:
                    result[name] = (0, 0)
                    continue
                t = target.lstrip("/")
                sheet_path = t if t.startswith("xl/") else f"xl/{t}"
                max_row, max_col = 0, 0
                try:
                    with zf.open(sheet_path) as f:
                        head = f.read(4096).decode("utf-8", errors="replace")
                    # Look for <dimension ref="A1:XX"/> in the header
                    dim_m = re.search(r'<dimension[^>]*\bref="([^"]+)"', head)
                    if dim_m:
                        max_row, max_col = _parse_dimension_ref(dim_m.group(1))
                except (KeyError, Exception):
                    pass
                result[name] = (max_row, max_col)
    except Exception:
        pass
    return result


def _xlsx_image_to_sheet_map(path: Path) -> dict[str, str]:
    """Map image filenames to sheet names by parsing xlsx drawing relationships.
    Walks: workbook.xml -> sheet rels -> drawing rels -> media filenames.
    Returns {image_filename: sheet_name}."""
    result: dict[str, str] = {}
    try:
        with zipfile.ZipFile(str(path)) as zf:
            try:
                wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
                wb_rels_xml = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8")
            except KeyError:
                return result

            rid_map: dict[str, str] = {}
            for m in re.finditer(r'<Relationship\b[^>]*/>', wb_rels_xml):
                tag = m.group(0)
                id_m = re.search(r'Id="(rId\d+)"', tag)
                target_m = re.search(r'Target="([^"]*)"', tag)
                if id_m and target_m:
                    rid_map[id_m.group(1)] = target_m.group(1)

            sheets: list[tuple[str, str]] = []
            for m in re.finditer(r'<sheet\b[^>]*>', wb_xml):
                tag = m.group(0)
                name_m = re.search(r'name="([^"]*)"', tag)
                rid_m = re.search(r'(?:r:id|rid)="(rId\d+)"', tag, re.I)
                if name_m and rid_m:
                    name = name_m.group(1)
                    target = rid_map.get(rid_m.group(1), "")
                    sheets.append((name, target))

            for sheet_name, target in sheets:
                if not target:
                    continue
                # Normalize: strip leading /
                t = target.lstrip("/")
                sheet_dir = str(Path(t).parent)
                sheet_stem = Path(target).stem
                rels_path = f"xl/{sheet_dir}/_rels/{sheet_stem}.xml.rels"

                try:
                    rels_xml = zf.read(rels_path).decode("utf-8")
                except KeyError:
                    continue

                drawing_targets: list[str] = []
                for m in re.finditer(r'Target="([^"]*[Dd]rawing[^"]*)"', rels_xml):
                    drawing_targets.append(m.group(1))

                for draw_target in drawing_targets:
                    draw_path = os.path.normpath(
                        os.path.join(f"xl/{sheet_dir}", draw_target)
                    ).replace("\\", "/")
                    draw_dir = str(Path(draw_path).parent)
                    draw_stem = Path(draw_path).stem
                    draw_rels_path = f"{draw_dir}/_rels/{draw_stem}.xml.rels"

                    try:
                        draw_rels_xml = zf.read(draw_rels_path).decode("utf-8")
                    except KeyError:
                        continue

                    for m in re.finditer(r'Target="([^"]*[Mm]edia[^"]*)"', draw_rels_xml):
                        img_path = m.group(1)
                        img_name = Path(img_path).name
                        result[img_name] = sheet_name
    except Exception:
        pass
    return result


def _xlsx_enhanced_media_sweep(path: Path, collector: ImageCollector):
    """Extract images from xlsx zip with sheet-name attribution via drawing
    relationships.  Falls back to basic _zip_media_sweep on any error."""
    prefix = MEDIA_PREFIXES.get("xlsx")
    if not prefix:
        return

    image_sheet_map = _xlsx_image_to_sheet_map(path)

    try:
        with zipfile.ZipFile(str(path)) as zf:
            for name in zf.namelist():
                if not name.startswith(prefix):
                    continue
                ext = Path(name).suffix.lower()
                if ext not in IMG_EXTS:
                    continue
                image_name = Path(name).name
                sheet_name = image_sheet_map.get(image_name, "")
                src = f"Sheet '{sheet_name}'" if sheet_name else ""
                collector.add(zf.read(name), ext, src, "")
    except Exception:
        _zip_media_sweep(path, "xlsx", collector)


def parse_xlsx(path: Path, collector: ImageCollector) -> dict:
    from openpyxl import load_workbook

    # --- Optimization 1 & 2: read_only mode + conditional formula loading ---
    # read_only avoids loading the entire workbook into memory (~5s vs ~22s).
    # Formula resolution uses full load only when formulas are actually present.
    sheet_dims = _xlsx_sheet_dimensions(path)

    wb_data_only = load_workbook(str(path), read_only=True, data_only=True)

    # Formula detection is deferred: we first iterate in data_only=True mode,
    # and only load data_only=False if we encounter None values that might be
    # unresolved formulas. This saves ~6s for the common no-formula case.
    formula_cells: dict = {}
    formula_resolution = {
        "method": "none",
        "total_formula_cells": 0,
        "resolved_count": 0,
        "unresolved_count": 0,
    }
    needs_formula_check = False  # set True if None values found

    sheets_out, outline = [], []

    for ws in wb_data_only.worksheets:
        outline.append(f"Sheet: {ws.title}")
        dims = sheet_dims.get(ws.title, (0, 0))
        max_row, max_col = dims
        headers, sample = [], []
        sheet_formula_list = []
        dim_known = max_row > 0
        use_full = max_row <= XLS_FULL_ROW_THRESHOLD if dim_known else True
        # Optimization 3: limit iter_rows with max_row to avoid decompressing
        # rows beyond what we need. When dimension is unknown, we iterate
        # up to XLS_FULL_ROW_THRESHOLD + 1 to determine if the sheet is
        # small (extract all) or large (sample only).
        row_limit = max_row if use_full else XLS_LARGE_SAMPLE_LIMIT
        if row_limit < 1:
            row_limit = XLS_FULL_ROW_THRESHOLD + 1  # probe to determine size
        for r, row in enumerate(ws.iter_rows(values_only=True, max_row=row_limit)):
            vals = []
            for c, v in enumerate(row):
                if v is None:
                    needs_formula_check = True  # might be an unresolved formula
                    key = (ws.title, _cell_ref(c, r))
                    fc = formula_cells.get(key)
                    if fc and fc["computed_value"] is not None:
                        vals.append(str(fc["computed_value"]))
                        sheet_formula_list.append({
                            "cell": key[1],
                            "formula": fc.get("formula", ""),
                            "cached_value": fc["cached_value"],
                            "computed_value": fc["computed_value"],
                        })
                    else:
                        vals.append("")
                else:
                    vals.append(str(v))
            if r == 0:
                headers = vals
                if max_col == 0:
                    max_col = len(vals)
            sample.append(vals)
            if r + 1 >= row_limit:
                break
        # If dimension was unknown, infer from what we actually read
        if not dim_known:
            actual_rows_read = len(sample)
            if actual_rows_read <= XLS_FULL_ROW_THRESHOLD:
                max_row = actual_rows_read
            else:
                # Large sheet — keep only sample rows
                max_row = actual_rows_read  # we only know there are >= this many
                sample = sample[:XLS_LARGE_SAMPLE_LIMIT]

        # In read_only mode ws._images is not available;
        # images are extracted via _xlsx_enhanced_media_sweep below.

        has_unresolved = any(
            fc_key[0] == ws.title and
            formula_cells[fc_key]["cached_value"] is None and
            formula_cells[fc_key]["computed_value"] is None
            for fc_key in formula_cells
        )

        sheets_out.append({
            "name": ws.title,
            "rows": max_row, "cols": max_col,
            "headers": headers,
            "sample_rows": sample,
            "formula_cells": sheet_formula_list,
            "has_unresolved_formulas": has_unresolved,
        })

    # Deferred formula resolution: only load formula workbook if we saw None
    # values that might be unresolved formulas during data iteration above.
    if needs_formula_check and not formula_cells:
        wb_formulas_ro = load_workbook(str(path), read_only=True, data_only=False)
        has_formulas = False
        for ws_f in wb_formulas_ro.worksheets:
            dims = sheet_dims.get(ws_f.title, (0, 0))
            scan_max_col = dims[1] if dims[1] else 10
            for row in ws_f.iter_rows(max_row=6, max_col=scan_max_col):
                for cell in row:
                    try:
                        val = cell.value
                        if val and isinstance(val, str) and val.startswith("="):
                            has_formulas = True
                            break
                    except Exception:
                        pass
                if has_formulas:
                    break
            if has_formulas:
                break
        wb_formulas_ro.close()

        if has_formulas:
            wb_data_full = load_workbook(str(path), data_only=True)
            wb_formulas_full = load_workbook(str(path), data_only=False)
            formula_info = _resolve_formula_values(path, wb_data_full, wb_formulas_full)
            formula_cells = formula_info["formula_cells"]
            formula_resolution = formula_info["formula_resolution"]
            wb_data_full.close()
            wb_formulas_full.close()

            # Re-process None values with resolved formulas
            for s in sheets_out:
                sheet_formula_list = []
                for r_idx, row_vals in enumerate(s["sample_rows"]):
                    for c_idx, v in enumerate(row_vals):
                        if v == "":
                            key = (s["name"], _cell_ref(c_idx, r_idx))
                            fc = formula_cells.get(key)
                            if fc and fc["computed_value"] is not None:
                                row_vals[c_idx] = str(fc["computed_value"])
                                sheet_formula_list.append({
                                    "cell": key[1],
                                    "formula": fc.get("formula", ""),
                                    "cached_value": fc["cached_value"],
                                    "computed_value": fc["computed_value"],
                                })
                s["formula_cells"] = sheet_formula_list
                s["has_unresolved_formulas"] = any(
                    fc_key[0] == s["name"] and
                    formula_cells[fc_key]["cached_value"] is None and
                    formula_cells[fc_key]["computed_value"] is None
                    for fc_key in formula_cells
                )

    wb_data_only.close()

    _xlsx_enhanced_media_sweep(path, collector)

    lines = []
    for s in sheets_out:
        lines.append(f"## Sheet: {s['name']} ({s['rows']} rows x {s['cols']} cols)")
        if s["headers"]:
            lines.append("Columns: " + ", ".join(h for h in s["headers"] if h))
        for row in s["sample_rows"][1:]:
            lines.append(" | ".join(row))

    note_parts = [
        f"Sheets with <= {XLS_FULL_ROW_THRESHOLD} rows are extracted in full; "
        f"larger sheets keep the first {XLS_LARGE_SAMPLE_LIMIT} rows as a sample. "
        "Query the full data with pandas.read_excel when needed.",
    ]
    unresolved = formula_resolution["unresolved_count"]
    if unresolved > 0:
        note_parts.append(
            f"{unresolved} formula cell(s) could not be resolved. "
            "Use pandas.read_excel with an Excel engine to get calculated values."
        )

    return {
        "outline": outline,
        "text": "\n".join(lines),
        "sheets": sheets_out,
        "formula_resolution": formula_resolution,
        "stats": {"sheets": len(sheets_out)},
        "note": " ".join(note_parts),
    }


# --------------------------------------------------------------------------- #
# XLSX streaming — yields one sheet per section
# --------------------------------------------------------------------------- #
def parse_xlsx_streaming(path: Path, images_dir: Path, section_level: int = 1):
    from openpyxl import load_workbook

    # Same optimizations as parse_xlsx: read_only mode + deferred formula loading
    sheet_dims = _xlsx_sheet_dimensions(path)

    wb_data_only = load_workbook(str(path), read_only=True, data_only=True)

    formula_cells: dict = {}
    formula_resolution = {
        "method": "none",
        "total_formula_cells": 0,
        "resolved_count": 0,
        "unresolved_count": 0,
    }
    needs_formula_check = False

    # Pre-extract images with sheet attribution for streaming distribution
    collector = ImageCollector(images_dir)
    _xlsx_enhanced_media_sweep(path, collector)

    # Build sheet -> images mapping from collector
    images_by_sheet: dict[str, list[dict]] = {}
    for img in collector.images:
        src = img.get("source", "")
        sn_match = re.match(r"^Sheet '([^']*)'", src)
        sheet_name = sn_match.group(1) if sn_match else ""
        images_by_sheet.setdefault(sheet_name, []).append(img)

    for ws in wb_data_only.worksheets:
        dims = sheet_dims.get(ws.title, (0, 0))
        max_row, max_col = dims
        headers, sample = [], []
        sheet_formula_list = []
        dim_known = max_row > 0
        use_full = max_row <= XLS_FULL_ROW_THRESHOLD if dim_known else True
        row_limit = max_row if use_full else XLS_LARGE_SAMPLE_LIMIT
        if row_limit < 1:
            row_limit = XLS_FULL_ROW_THRESHOLD + 1
        for r, row in enumerate(ws.iter_rows(values_only=True, max_row=row_limit)):
            vals = []
            for c, v in enumerate(row):
                if v is None:
                    needs_formula_check = True
                    key = (ws.title, _cell_ref(c, r))
                    fc = formula_cells.get(key)
                    if fc and fc["computed_value"] is not None:
                        vals.append(str(fc["computed_value"]))
                        sheet_formula_list.append({
                            "cell": key[1],
                            "formula": fc.get("formula", ""),
                            "cached_value": fc["cached_value"],
                            "computed_value": fc["computed_value"],
                        })
                    else:
                        vals.append("")
                else:
                    vals.append(str(v))
            if r == 0:
                headers = vals
                if max_col == 0:
                    max_col = len(vals)
            sample.append(vals)
            if r + 1 >= row_limit:
                break
        if not dim_known:
            actual_rows_read = len(sample)
            if actual_rows_read <= XLS_FULL_ROW_THRESHOLD:
                max_row = actual_rows_read
            else:
                max_row = actual_rows_read
                sample = sample[:XLS_LARGE_SAMPLE_LIMIT]

        has_unresolved = any(
            fc_key[0] == ws.title and formula_cells[fc_key]["cached_value"] is None and formula_cells[fc_key]["computed_value"] is None
            for fc_key in formula_cells
        )

        sheet_images = images_by_sheet.get(ws.title, [])

        lines = []
        lines.append(f"## Sheet: {ws.title} ({max_row} rows x {max_col} cols)")
        if headers:
            lines.append("Columns: " + ", ".join(h for h in headers if h))
        for row in sample[1:]:
            lines.append(" | ".join(row))

        yield {
            "type": "section",
            "section_id": f"sheet-{ws.title}",
            "heading": f"Sheet: {ws.title}",
            "level": 1,
            "text": "\n".join(lines),
            "images": sheet_images,
            "formula_cells": sheet_formula_list,
            "has_unresolved_formulas": has_unresolved,
            "stats": {"name": ws.title, "rows": max_row, "cols": max_col,
                      "images": len(sheet_images)},
        }

    wb_data_only.close()

    yield {"type": "done", "total_images": len(collector.images),
           "formula_resolution": formula_resolution}


# --------------------------------------------------------------------------- #
# XLS native parser (xlrd) — no LibreOffice dependency
# --------------------------------------------------------------------------- #
def _parse_xls_native(path: Path, collector: ImageCollector) -> dict:
    """Parse a legacy .xls file natively using xlrd (no LibreOffice required).
    Produces the same output structure as parse_xlsx."""
    import xlrd

    wb = xlrd.open_workbook(str(path))
    sheets_out, outline, lines = [], [], []

    for s in wb.sheet_names():
        sh = wb.sheet_by_name(s)
        outline.append(f"Sheet: {s}")
        max_row, max_col = sh.nrows, sh.ncols
        headers, sample = [], []
        use_full = max_row <= XLS_FULL_ROW_THRESHOLD
        row_limit = max_row if use_full else XLS_LARGE_SAMPLE_LIMIT
        if row_limit < 1:
            row_limit = 1
        for r in range(row_limit):
            vals = []
            for c in range(max_col):
                cell = sh.cell(r, c)
                val = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        val = xlrd.xldate_as_datetime(val, wb.datemode).strftime("%Y-%m-%d")
                    except Exception:
                        val = str(val)
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    val = "TRUE" if val else "FALSE"
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    val = xlrd.error_text_from_code.get(val, f"ERROR_{val}")
                elif cell.ctype == xlrd.XL_CELL_EMPTY:
                    val = ""
                else:
                    val = str(val)
                vals.append(val)
            if r == 0:
                headers = vals
            sample.append(vals)

        for img_idx in range(len(sh.merged_cells) if hasattr(sh, 'merged_cells') else 0):
            pass

        sheets_out.append({
            "name": s,
            "rows": max_row, "cols": max_col,
            "headers": headers,
            "sample_rows": sample,
        })

        lines.append(f"## Sheet: {s} ({max_row} rows x {max_col} cols)")
        if headers:
            lines.append("Columns: " + ", ".join(h for h in headers if h))
        for row in sample[1:]:
            lines.append(" | ".join(row))

    result = {
        "outline": outline,
        "text": "\n".join(lines),
        "sheets": sheets_out,
        "stats": {"sheets": len(sheets_out)},
        "note": "Parsed natively via xlrd (legacy .xls format). "
                f"Sheets with <= {XLS_FULL_ROW_THRESHOLD} rows are extracted in full; "
                f"larger sheets keep the first {XLS_LARGE_SAMPLE_LIMIT} rows as a sample. "
                "Query the full data with pandas.read_excel when needed.",
        "parsed_with": "xlrd",
    }
    return result


def _parse_xls_native_streaming(path: Path, images_dir: Path, section_level: int = 1):
    """Stream-parse a legacy .xls file natively using xlrd (no LibreOffice required).
    Yields one sheet per section."""
    import xlrd

    wb = xlrd.open_workbook(str(path))
    collector = ImageCollector(images_dir)

    for s in wb.sheet_names():
        sh = wb.sheet_by_name(s)
        sheet_collector = ImageCollector(images_dir)
        max_row, max_col = sh.nrows, sh.ncols
        headers, sample = [], []
        use_full = max_row <= XLS_FULL_ROW_THRESHOLD
        row_limit = max_row if use_full else XLS_LARGE_SAMPLE_LIMIT
        if row_limit < 1:
            row_limit = 1
        for r in range(row_limit):
            vals = []
            for c in range(max_col):
                cell = sh.cell(r, c)
                val = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        val = xlrd.xldate_as_datetime(val, wb.datemode).strftime("%Y-%m-%d")
                    except Exception:
                        val = str(val)
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    val = "TRUE" if val else "FALSE"
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    val = xlrd.error_text_from_code.get(val, f"ERROR_{val}")
                elif cell.ctype == xlrd.XL_CELL_EMPTY:
                    val = ""
                else:
                    val = str(val)
                vals.append(val)
            if r == 0:
                headers = vals
            sample.append(vals)

        lines = []
        lines.append(f"## Sheet: {s} ({max_row} rows x {max_col} cols)")
        if headers:
            lines.append("Columns: " + ", ".join(h for h in headers if h))
        for row in sample[1:]:
            lines.append(" | ".join(row))

        yield {
            "type": "section",
            "section_id": f"sheet-{s}",
            "heading": f"Sheet: {s}",
            "level": 1,
            "text": "\n".join(lines),
            "images": list(sheet_collector.images),
            "stats": {"name": s, "rows": max_row, "cols": max_col,
                      "images": len(sheet_collector.images)},
            "parsed_with": "xlrd",
        }

    yield {"type": "done", "total_images": 0, "parsed_with": "xlrd"}


# --------------------------------------------------------------------------- #
# XLS (legacy binary format — native xlrd first, LibreOffice as fallback)
# --------------------------------------------------------------------------- #
def parse_xls(path: Path, collector: ImageCollector) -> dict:
    """Parse a legacy .xls file. Prefers native xlrd parsing (no external
    dependency). Falls back to LibreOffice conversion if xlrd fails, e.g.
    for files with embedded images/charts that xlrd cannot extract."""
    try:
        return _parse_xls_native(path, collector)
    except Exception as e:
        import tempfile
        lo_exe = _find_libreoffice()
        if lo_exe:
            print(f"[extract] xlrd failed ({e}), falling back to LibreOffice conversion...",
                  file=sys.stderr)
            with tempfile.TemporaryDirectory() as td:
                xlsx_path = _libreoffice_convert(path, "xlsx", td)
                result = parse_xlsx(xlsx_path, collector)
                result["converted_from"] = "xls"
                result.setdefault("note", "")
                if result["note"]:
                    result["note"] += " "
                result["note"] += (
                    "This file was originally in legacy .xls format. "
                    "xlrd parsing failed, so it was auto-converted to .xlsx "
                    f"via LibreOffice (xlrd error: {e})."
                )
                return result
        raise RuntimeError(
            f"xlrd parsing failed for .xls file ({e}) and LibreOffice is not "
            "available as a fallback. Install LibreOffice or use .xlsx format."
        )


def parse_xls_streaming(path: Path, images_dir: Path, section_level: int = 1):
    """Stream-parse a legacy .xls file. Prefers native xlrd (no external
    dependency). Falls back to LibreOffice conversion if xlrd fails."""
    try:
        for chunk in _parse_xls_native_streaming(path, images_dir, section_level):
            yield chunk
    except Exception as e:
        import tempfile
        lo_exe = _find_libreoffice()
        if lo_exe:
            print(f"[extract] xlrd streaming failed ({e}), falling back to LibreOffice...",
                  file=sys.stderr)
            with tempfile.TemporaryDirectory() as td:
                xlsx_path = _libreoffice_convert(path, "xlsx", td)
                for chunk in parse_xlsx_streaming(xlsx_path, images_dir, section_level):
                    if chunk["type"] == "done":
                        chunk["converted_from"] = "xls"
                    yield chunk
        else:
            raise RuntimeError(
                f"xlrd parsing failed for .xls file ({e}) and LibreOffice is not "
                "available as a fallback. Install LibreOffice or use .xlsx format."
            )


# --------------------------------------------------------------------------- #
# CSV
# --------------------------------------------------------------------------- #
import csv as csv_mod


def parse_csv(path: Path, collector: ImageCollector) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    rows = list(csv_mod.reader(io.StringIO(text)))
    headers = rows[0] if rows else []
    sample = rows[:6]
    lines = []
    lines.append(f"## CSV ({len(rows)} rows x {len(headers)} cols)")
    if headers:
        lines.append("Columns: " + ", ".join(headers))
    for row in sample[1:]:
        lines.append(" | ".join(row))
    outline = [f"CSV: {len(rows)} rows"]
    return {
        "outline": outline,
        "text": "\n".join(lines),
        "sheets": [{
            "name": "CSV",
            "rows": len(rows),
            "cols": len(headers),
            "headers": headers,
            "sample_rows": sample,
        }],
        "stats": {"sheets": 1, "rows": len(rows), "cols": len(headers)},
        "note": "Only headers + a small sample are included. "
                "Query the full data with pandas.read_csv when needed.",
    }


def parse_csv_streaming(path: Path, images_dir: Path, section_level: int = 1):
    text = path.read_text(encoding="utf-8", errors="replace")
    rows = list(csv_mod.reader(io.StringIO(text)))
    headers = rows[0] if rows else []
    sample = rows[:6]
    lines = []
    lines.append(f"## CSV ({len(rows)} rows x {len(headers)} cols)")
    if headers:
        lines.append("Columns: " + ", ".join(headers))
    for row in sample[1:]:
        lines.append(" | ".join(row))
    collector = ImageCollector(images_dir)
    yield {
        "type": "section",
        "section_id": "csv-001",
        "heading": f"CSV: {path.name}",
        "level": 1,
        "text": "\n".join(lines),
        "images": [],
        "stats": {"rows": len(rows), "cols": len(headers), "images": 0},
    }
    yield {"type": "done", "total_images": 0}


# --------------------------------------------------------------------------- #
# Markdown
# --------------------------------------------------------------------------- #
MD_IMG_MD = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)>\s]+)>?(?:\s+\"[^\"]*\")?\s*\)")
MD_IMG_HTML = re.compile(r"<img[^>]*\bsrc=[\"']([^\"']+)[\"'][^>]*>", re.I)
MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def parse_md(path: Path, collector: ImageCollector) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    base = path.parent
    lines = text.splitlines()
    outline = []
    for ln in lines:
        m = MD_HEADING.match(ln)
        if m:
            outline.append(("#" * len(m.group(1))) + " " + m.group(2).strip())

    def nearest_heading(pos_line: int) -> str:
        for j in range(pos_line, -1, -1):
            m = MD_HEADING.match(lines[j])
            if m:
                return m.group(2).strip()
        return ""

    def line_of(offset: int) -> int:
        return text.count("\n", 0, offset)

    def handle(src: str, alt: str, line_idx: int):
        src_clean = src.strip()
        where = f"section '{nearest_heading(line_idx)}'" if nearest_heading(line_idx) else "document"
        near = (alt + " " + (lines[line_idx] if line_idx < len(lines) else "")).strip()
        if src_clean.startswith("data:image"):
            try:
                meta, b64 = src_clean.split(",", 1)
                ext = meta.split("/")[1].split(";")[0]
                collector.add(base64.b64decode(b64), ext, where, near)
            except Exception:
                pass
            return
        if re.match(r"^https?://", src_clean, re.I):
            collector.images.append({
                "id": f"img-remote-{len(collector.images)+1:03d}",
                "path": None, "url": src_clean, "remote": True,
                "format": Path(src_clean).suffix.lstrip(".") or "unknown",
                "width_px": None, "height_px": None,
                "source": where, "nearby_text": _clip(near, 280),
                "analyzed": False, "description": None,
            })
            return
        local = (base / src_clean).resolve()
        if local.exists() and local.suffix.lower() in IMG_EXTS:
            collector.add(local.read_bytes(), local.suffix, where, near)

    for m in MD_IMG_MD.finditer(text):
        handle(m.group(2), m.group(1), line_of(m.start()))
    for m in MD_IMG_HTML.finditer(text):
        handle(m.group(1), "", line_of(m.start()))

    return {
        "outline": outline,
        "text": text,
        "stats": {"headings": len(outline), "words": len(text.split()),
                  "lines": len(lines)},
    }


# --------------------------------------------------------------------------- #
# Markdown streaming — yields one heading section per chunk
# --------------------------------------------------------------------------- #
def parse_md_streaming(path: Path, images_dir: Path, section_level: int = 1):
    text = path.read_text(encoding="utf-8", errors="replace")
    base = path.parent
    lines = text.splitlines()

    MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
    MD_IMG_MD = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)>\s]+)>?(?:\s+\"[^\"]*\")?\s*\)")
    MD_IMG_HTML = re.compile(r"<img[^>]*\bsrc=[\"']([^\"']+)[\"'][^>]*>", re.I)

    def nearest_heading(pos_line: int) -> str:
        for j in range(pos_line, -1, -1):
            if j < len(lines):
                m = MD_HEADING.match(lines[j])
                if m:
                    return m.group(2).strip()
        return ""

    def line_of(offset: int) -> int:
        return text.count("\n", 0, offset)

    # Pre-scan image positions
    all_images = []
    for m in MD_IMG_MD.finditer(text):
        all_images.append((line_of(m.start()), "md", m.group(1), m.group(2)))
    for m in MD_IMG_HTML.finditer(text):
        all_images.append((line_of(m.start()), "html", "", m.group(1)))
    all_images.sort(key=lambda x: x[0])

    collector = ImageCollector(images_dir)
    current = {"heading": "", "level": 0, "text_parts": []}
    section_idx = 0
    next_img_idx = 0
    prev_image_ids = set()  # track IDs already assigned to prior sections

    def flush():
        nonlocal section_idx, collector, prev_image_ids
        if not current["text_parts"]:
            return None
        section_idx += 1
        sid = f"sec-{section_idx:03d}"
        body_text = "\n".join(current["text_parts"])
        # Only include images added since last flush (not previously assigned)
        imgs = [img for img in collector.images if img["id"] not in prev_image_ids]
        for img in imgs:
            prev_image_ids.add(img["id"])
        result = {
            "type": "section",
            "section_id": sid,
            "heading": current["heading"] or f"(untitled section {section_idx})",
            "level": current["level"],
            "text": body_text,
            "images": imgs,
            "stats": {"words": len(body_text.split()), "images": len(imgs)},
        }
        current["text_parts"] = []
        return result

    for ln_idx, ln in enumerate(lines):
        m = MD_HEADING.match(ln)
        if m:
            level = len(m.group(1))
            if level == section_level:
                flushed = flush()
                if flushed:
                    yield flushed
                current["heading"] = m.group(2).strip()
                current["level"] = level
        else:
            current["text_parts"].append(ln)

        while next_img_idx < len(all_images) and all_images[next_img_idx][0] == ln_idx:
            _, img_type, alt, src = all_images[next_img_idx]
            src_clean = src.strip()
            where = f"section '{current['heading']}'" if current["heading"] else "document"
            near = (alt + " " + ln).strip()
            if src_clean.startswith("data:image"):
                try:
                    meta, b64 = src_clean.split(",", 1)
                    ext = meta.split("/")[1].split(";")[0]
                    collector.add(base64.b64decode(b64), ext, where, near)
                except Exception:
                    pass
            elif re.match(r"^https?://", src_clean, re.I):
                collector.images.append({
                    "id": f"img-remote-{len(collector.images)+1:03d}",
                    "path": None, "url": src_clean, "remote": True,
                    "format": Path(src_clean).suffix.lstrip(".") or "unknown",
                    "width_px": None, "height_px": None,
                    "source": where, "nearby_text": _clip(near, 280),
                    "analyzed": False, "description": None,
                })
            else:
                local = (base / src_clean).resolve()
                if local.exists() and local.suffix.lower() in IMG_EXTS:
                    collector.add(local.read_bytes(), local.suffix, where, near)
            next_img_idx += 1

    flushed = flush()
    if flushed:
        yield flushed

    yield {"type": "done", "total_images": len(collector.images)}


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def _flatten_pdf_outline(outline, depth: int = 0) -> list:
    items = []
    for o in (outline or []):
        if isinstance(o, list):
            items += _flatten_pdf_outline(o, depth + 1)
        else:
            title = getattr(o, "title", None)
            if title:
                items.append(("  " * depth) + title.strip())
    return items


def _pdf_image_sweep(path: Path, collector: ImageCollector):
    """Last-resort image extraction via poppler's `pdfimages`, used only when the
    pypdf per-page pass fails entirely. Best-effort page attribution."""
    import subprocess
    import tempfile
    try:
        with tempfile.TemporaryDirectory() as td:
            root = str(Path(td) / "img")
            subprocess.run(["pdfimages", "-png", str(path), root],
                           capture_output=True, timeout=180)
            page_of = {}
            try:
                listing = subprocess.run(["pdfimages", "-list", str(path)],
                                         capture_output=True, text=True, timeout=60).stdout
                for line in listing.splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                        page_of[int(parts[1])] = int(parts[0])  # img-num -> page
            except Exception:
                pass
            for f in sorted(Path(td).glob("img-*")):
                if f.suffix.lower() not in IMG_EXTS:
                    continue
                m = re.search(r"-(\d+)\.", f.name)
                pg = page_of.get(int(m.group(1))) if m else None
                src = f"page {pg}" if pg else "PDF (page not determined)"
                collector.add(f.read_bytes(), f.suffix, src, "")
    except Exception:
        pass


def _infer_pdf_outline_from_fonts(pdf) -> list[str]:
    """Infer heading outline from font size analysis when PDF has no bookmarks."""
    from collections import Counter, defaultdict

    line_entries = []
    size_counter = Counter()

    for page_idx, page in enumerate(pdf.pages):
        chars = page.chars
        if not chars:
            continue
        lines = defaultdict(list)
        for c in chars:
            lines[round(c['top'], 0)].append(c)

        for y in sorted(lines.keys()):
            row_chars = sorted(lines[y], key=lambda c: c['x0'])
            text = ''.join(c['text'] for c in row_chars).strip()
            if not text or len(text) > 80:
                continue
            if text.replace('|', '').replace('-', '').replace(' ', '').strip() == '':
                continue
            sizes = [c['size'] for c in row_chars if c['text'].strip()]
            if not sizes:
                continue
            avg_size = sum(sizes) / len(sizes)
            size_counter[round(avg_size, 1)] += 1
            line_entries.append((page_idx + 1, avg_size, text))

    if not size_counter:
        return []

    body_size = size_counter.most_common(1)[0][0]

    heading_sizes = sorted(
        [s for s, cnt in size_counter.items() if s > body_size and cnt <= 50],
        reverse=True
    )

    if not heading_sizes:
        return []

    size_to_level = {}
    for idx, s in enumerate(heading_sizes):
        if idx == 0:
            size_to_level[s] = 0
        elif idx == 1:
            size_to_level[s] = 1
        elif idx == 2:
            size_to_level[s] = 2
        else:
            size_to_level[s] = min(idx, 4)

    outline = []
    for page_num, avg_size, text in line_entries:
        rounded = round(avg_size, 1)
        if rounded in size_to_level:
            level = size_to_level[rounded]
            indent = "  " * level
            outline.append(f"{indent}{text}")

    return outline


def _is_docx_heading_by_format(para) -> tuple[bool, int]:
    """Detect heading by font formatting when style is Normal.

    Returns (is_heading, level) where level follows:
      0 = document title, 1 = H1, 2 = H2, etc.
    """
    text = para.text.strip()
    if not text or len(text) > 80:
        return False, 0

    runs = para.runs
    if not runs:
        return False, 0

    font_sizes = []
    is_bold = False
    for run in runs:
        if run.font.size:
            font_sizes.append(run.font.size.pt)
        if run.font.bold:
            is_bold = True

    if not font_sizes or not is_bold:
        return False, 0

    max_size = max(font_sizes)

    if max_size >= 24:
        return True, 0
    elif max_size >= 16:
        return True, 1
    elif max_size >= 13:
        return True, 2
    elif len(text) <= 30 and is_bold and max_size >= 11:
        return True, 3

    return False, 0


def parse_pdf(path: Path, collector: ImageCollector) -> dict:
    import pdfplumber
    from pypdf import PdfReader

    pages_out, text_parts, page_texts = [], [], []
    with pdfplumber.open(str(path)) as pdf:
        for i, page in enumerate(pdf.pages, 1):
            ptext = page.extract_text() or ""
            page_texts.append(ptext)
            block = f"## Page {i}"
            if ptext.strip():
                block += "\n" + ptext
            try:
                for tbl in page.extract_tables() or []:
                    rows = [" | ".join("" if c is None else str(c) for c in row)
                            for row in tbl]
                    if rows:
                        block += "\n[table]\n" + "\n".join(rows)
            except Exception:
                pass
            text_parts.append(block)
            pages_out.append({"index": i, "chars": len(ptext.strip())})

    outline, images_per_page = [], {}
    pdf_for_fonts = None
    try:
        reader = PdfReader(str(path))
        outline = _flatten_pdf_outline(reader.outline)
        for i, p in enumerate(reader.pages, 1):
            try:
                for im in p.images:
                    near = page_texts[i - 1] if i - 1 < len(page_texts) else ""
                    collector.add(im.data, Path(im.name).suffix or ".png",
                                  f"page {i}", near)
                    images_per_page[i] = images_per_page.get(i, 0) + 1
            except Exception:
                pass
    except Exception:
        pass

    if not collector.images:  # pypdf pass produced nothing -> CLI fallback
        _pdf_image_sweep(path, collector)

    for pg in pages_out:
        pg["image_count"] = images_per_page.get(pg["index"], 0)

    full_text = "\n\n".join(text_parts)
    n_pages = len(pages_out)
    avg_chars = (len("".join(page_texts).strip()) / n_pages) if n_pages else 0

    if not outline:
        try:
            with pdfplumber.open(str(path)) as pdf_fb:
                outline = _infer_pdf_outline_from_fonts(pdf_fb)
        except Exception:
            pass

    result = {
        "outline": outline or [f"Page {p['index']}" for p in pages_out],
        "text": full_text,
        "pages": pages_out,
        "stats": {"pages": n_pages, "words": len(full_text.split())},
    }
    if n_pages and avg_chars < 50:
        result["likely_scanned"] = True
        result["note"] = (
            "Little or no embedded text was found — this PDF is likely scanned / "
            "image-only. To read its content, either OCR it (pytesseract + "
            "pdf2image) or use analyzeImage on the extracted page images."
        )
    return result


# --------------------------------------------------------------------------- #
# PDF streaming — yields one page per section (grouped by outline when available)
# --------------------------------------------------------------------------- #
def parse_pdf_streaming(path: Path, images_dir: Path, section_level: int = 1):
    """Yield one section per page (or per outline section if outline exists).
    Uses the outline/bookmarks to determine logical sections; falls back to
    page-by-page when no outline is present."""
    import pdfplumber
    from pypdf import PdfReader

    collector = ImageCollector(images_dir)
    prev_image_ids = set()

    # Try to build section boundaries from outline
    try:
        reader = PdfReader(str(path))
        outline_items = _flatten_pdf_outline(reader.outline)
    except Exception:
        outline_items = []

    if not outline_items:
        try:
            with pdfplumber.open(str(path)) as pdf_fb:
                outline_items = _infer_pdf_outline_from_fonts(pdf_fb)
        except Exception:
            pass

    outline_pages = {}  # heading -> start page
    for item in outline_items:
        try:
            dest = reader.named_destinations[item.strip()]
            page_idx = reader.pages.index(dest.page)
            outline_pages[item.strip()] = page_idx + 1
        except Exception:
            pass

    with pdfplumber.open(str(path)) as pdf:
        total_pages = len(pdf.pages)
        page_texts = {}
        for i, page in enumerate(pdf.pages, 1):
            page_texts[i] = page.extract_text() or ""

    # Try to get per-page images from pypdf
    page_images = {}
    try:
        reader = PdfReader(str(path))
        for i, p in enumerate(reader.pages, 1):
            try:
                for im in p.images:
                    if i not in page_images:
                        page_images[i] = []
                    page_images[i].append((im.data, Path(im.name).suffix or ".png"))
            except Exception:
                pass
    except Exception:
        pass

    if outline_items and outline_pages:
        # Yield by outline section
        sorted_outline = sorted(outline_pages.items(), key=lambda x: x[1])
        for sec_idx, (heading, start_page) in enumerate(sorted_outline):
            end_page = sorted_outline[sec_idx + 1][1] if sec_idx + 1 < len(sorted_outline) else total_pages + 1
            text_parts = []
            sec_images = []
            for pg in range(start_page, end_page):
                if pg <= total_pages:
                    ptext = page_texts.get(pg, "")
                    if ptext.strip():
                        text_parts.append(f"## Page {pg}\n{ptext}")
                    if pg in page_images:
                        near = page_texts.get(pg, "")
                        for img_data, ext in page_images[pg]:
                            entry = collector.add(img_data, ext, f"page {pg}", near)
                            if entry:
                                sec_images.append(entry)
            if text_parts:
                yield {
                    "type": "section",
                    "section_id": f"sec-{sec_idx + 1:03d}",
                    "heading": heading,
                    "level": 1,
                    "text": "\n\n".join(text_parts),
                    "images": sec_images,
                    "stats": {"pages": end_page - start_page, "images": len(sec_images)},
                }
    else:
        # No outline — yield page by page
        for i in range(1, total_pages + 1):
            ptext = page_texts.get(i, "")
            block = f"## Page {i}"
            if ptext.strip():
                block += "\n" + ptext
            sec_images = []
            if i in page_images:
                near = ptext
                for img_data, ext in page_images[i]:
                    entry = collector.add(img_data, ext, f"page {i}", near)
                    if entry:
                        sec_images.append(entry)
            yield {
                "type": "section",
                "section_id": f"page-{i:03d}",
                "heading": f"Page {i}",
                "level": 1,
                "text": block,
                "images": sec_images,
                "stats": {"page": i, "total_pages": total_pages, "images": len(sec_images)},
            }

    if not collector.images:
        _pdf_image_sweep(path, collector)

    yield {"type": "done", "total_images": len(collector.images)}


# --------------------------------------------------------------------------- #
# Driver
# --------------------------------------------------------------------------- #
PARSERS = {"docx": parse_docx, "doc": parse_doc, "pptx": parse_pptx, "ppt": parse_ppt,
           "xlsx": parse_xlsx, "xls": parse_xls, "csv": parse_csv, "md": parse_md, "pdf": parse_pdf}

# Streaming parsers (generators, yield sections progressively)
STREAMING_PARSERS = {"docx": parse_docx_streaming, "doc": parse_doc_streaming,
                     "pptx": parse_pptx_streaming, "ppt": parse_ppt_streaming,
                     "xlsx": parse_xlsx_streaming, "xls": parse_xls_streaming,
                     "csv": parse_csv_streaming,
                     "md": parse_md_streaming, "pdf": parse_pdf_streaming}


def _project_root(src_path: Path, explicit_root: str | None) -> Path:
    """Determine the project root directory.

    Priority:
    1. If --project-root is given, use it directly (no guesswork).
    2. Walk upward from src_path looking for a .git directory.
    3. Fall back to CWD."""
    if explicit_root:
        return Path(explicit_root)
    for p in [src_path.resolve().parent] + list(src_path.resolve().parent.parents):
        if (p / ".git").exists():
            return p
    return Path.cwd()


def detect_type(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    if ext in ("markdown", "mdown", "mkd"):
        return "md"
    return ext


def main() -> int:
    ap = argparse.ArgumentParser(description="Parse docx/doc/pptx/ppt/xlsx/xls/csv/pdf/md into text + outline + images + manifest.")
    ap.add_argument("file")
    ap.add_argument("--project-root", default=None,
                    help="Explicit project root directory. When given, the .codeartsdoer/document_explorer "
                         "output folder is placed here instead of auto-detecting via .git.")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--stream", action="store_true",
                    help="Enable streaming mode: yield sections progressively as JSON Lines, "
                         "without loading the whole file into memory.")
    ap.add_argument("--section-level", type=int, default=1,
                    help="Heading level to treat as a section boundary (streaming mode only). "
                         "Default: 1 (Heading 1 in docx/md, top-level outline in pdf).")
    args = ap.parse_args()

    src = Path(args.file)
    if not src.exists():
        print(json.dumps({"error": f"file not found: {src}"}))
        return 1

    ftype = detect_type(src)
    if ftype not in PARSERS:
        print(json.dumps({"error": f"unsupported type '.{ftype}'. Supported: docx, doc, pptx, ppt, xlsx, xls, csv, pdf, md"}))
        return 1

    # Auto-install any missing Python packages (and LibreOffice for .ppt)
    try:
        _ensure_deps(ftype)
    except Exception as e:
        print(json.dumps({"error": f"dependency install failed: {e}"}))
        return 1

    out_dir = Path(args.out_dir) if args.out_dir else _project_root(src, args.project_root) / ".codeartsdoer" / "document_explorer" / src.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "images").mkdir(parents=True, exist_ok=True)

    # ── Streaming mode ──────────────────────────────────────────────────────
    if args.stream:
        jsonl_path = out_dir / "manifest.jsonl"
        with jsonl_path.open("w", encoding="utf-8") as jl:
            try:
                parser = STREAMING_PARSERS[ftype]
                gen = parser(src, out_dir / "images", section_level=args.section_level)
                for chunk in gen:
                    line = json.dumps(chunk, ensure_ascii=False)
                    jl.write(line + "\n")
                    jl.flush()
                    # Print to stdout so the caller (agent) receives it
                    print(line)
            except Exception as e:
                err = json.dumps({"type": "error", "message": f"{type(e).__name__}: {e}"})
                jl.write(err + "\n")
                print(err)
                return 1
        return 0

    # ── Batch mode (default) ────────────────────────────────────────────────
    collector = ImageCollector(out_dir / "images")

    try:
        result = PARSERS[ftype](src, collector)
    except Exception as e:
        # Even if structured parsing fails, still try to rescue the images.
        if ftype == "pdf":
            _pdf_image_sweep(src, collector)
        else:
            _zip_media_sweep(src, ftype, collector)
        result = {"outline": [], "text": "", "stats": {},
                  "parse_error": f"{type(e).__name__}: {e}"}

    manifest = {
        "file": str(src),
        "file_type": ftype,
        "assets_dir": str(out_dir),
        "outline": result.get("outline", []),
        "stats": {**result.get("stats", {}), "images": len(collector.images)},
        "text": result.get("text", ""),
        "images": collector.images,
    }
    for k in ("slides", "sheets", "pages", "note", "likely_scanned", "parse_error",
              "converted_from", "formula_resolution"):
        if k in result:
            manifest[k] = result[k]

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Concise summary to stdout so the agent can confirm without opening the file.
    print(json.dumps({
        "manifest": str(manifest_path),
        "file_type": ftype,
        "stats": manifest["stats"],
        "outline_preview": manifest["outline"][:12],
        "images": [{"id": im["id"], "source": im.get("source"),
                    "path": im.get("path") or im.get("url")}
                   for im in collector.images],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
