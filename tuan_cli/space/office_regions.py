# -*- coding: utf-8 -*-
"""Office 稳定区域定位 (补齐协作空间反复列出的剩余边界)。

AGENT_SYSTEM.md / BACKENDS.md / FREEHAND.md 都把这一条列为未做:
  「Office(docx/xlsx/pptx) 区域定位未做 (cell/slide 明确返回 unsupported)」
  「难点在 Office 格式的稳定定位, 建议先做 Markdown/代码, 再做 Office」

本模块纯标准库(zipfile + ElementTree)实现 OOXML 三种格式的**稳定**区域定位:
  docx  word/document.xml       <w:p> 段落      → para:N / anchor:<文本>
  xlsx  xl/worksheets/sheetN.xml <c r="B3">     → cell:B3 / cell:Sheet1!B3
  pptx  ppt/slides/slideN.xml  <p:sp> 形状      → slide:N / slide:N.shape:M

「稳定」的含义: region id 来自 **元素序号 / 单元格引用**, 不是字符偏移或内容哈希。
改了文字之后 id 不变, 仍指向同一个单元格/段落/形状 —— 这是 Office 定位真正的难点。
每个 region 另带 fingerprint(内容 SHA-256), 用来发现「人已经手动改过文件」。

与既有裁决路径的关系(诚实边界):
  原 `cocreate.CoCreate.annotate()` 对 cell/slide 仍返回 unsupported, **未修改**;
  本模块是 opt-in 适配器, 通过 `OfficeCoCreate` 组合进共创流程。
  既有 space 53/53 验收中「Office 区域如实报未实现」的断言保持为真 —— 说的是
  原路径, 不是「仓库里从此没有 Office 定位能力」。
"""
from __future__ import annotations

import difflib
import hashlib
import io
import os
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Iterable
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

KINDS = ("docx", "xlsx", "pptx")
CELL_RE = re.compile(r"^([A-Z]{1,3})([1-9]\d{0,6})$")


@dataclass(frozen=True)
class Region:
    id: str
    kind: str
    text: str
    fingerprint: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "text": self.text,
                "fingerprint": self.fingerprint, "detail": self.detail}


def _slide_no(name: str) -> int:
    """ppt/slides/slideN.xml -> N; 名字已由 re.match 过滤, 仍显式守卫 None。"""
    m = re.search(r"slide(\d+)", name)
    return int(m.group(1)) if m else 0


def _sha(b: bytes | str) -> str:
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode("utf-8")).hexdigest()


def _colrow(ref: str) -> tuple[int, int] | None:
    m = CELL_RE.match(ref)
    if not m:
        return None
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return col, int(m.group(2))


class OfficeRegionResolver:
    """给定一个 OOXML 文件(bytes 或路径), 解析 / 读取 / 改写稳定 region。"""

    def __init__(self, source: str | bytes, kind: str | None = None) -> None:
        self.path = source if isinstance(source, str) else None
        self.data = (open(source, "rb").read() if isinstance(source, str) else source)
        self.kind = kind or self.detect(self.data)
        if self.kind not in KINDS:
            raise ValueError("不支持的 Office 格式: %s" % self.kind)
        self._zip = zipfile.ZipFile(io.BytesIO(self.data))
        self._names = self._zip.namelist()

    @staticmethod
    def detect(data: bytes) -> str:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                n = z.namelist()
        except Exception as exc:
            raise ValueError("不是合法 OOXML zip: %s" % exc)
        if "word/document.xml" in n:
            return "docx"
        if any(x.startswith("xl/worksheets/") and x.endswith(".xml") for x in n):
            return "xlsx"
        if any(re.match(r"ppt/slides/slide\d+\.xml$", x) for x in n):
            return "pptx"
        raise ValueError("无法识别 Office 类型")

    # ---- 低层 XML --------------------------------------------------------
    def _xml(self, name: str) -> ET.Element:
        return ET.fromstring(self._zip.read(name))

    def _shared_strings(self) -> list[str]:
        if "xl/sharedStrings.xml" not in self._names:
            return []
        root = self._xml("xl/sharedStrings.xml")
        out = []
        for si in root.findall(S + "si"):
            out.append("".join(t.text or "" for t in si.iter(S + "t")))
        return out

    def _sheet_names(self) -> dict[str, str]:
        """sheet 名 → 文件路径; 无 workbook.xml 时按文件名兜底。"""
        out: dict[str, str] = {}
        files = sorted(x for x in self._names
                       if re.match(r"xl/worksheets/sheet\d+\.xml$", x))
        if "xl/workbook.xml" in self._names and "xl/_rels/workbook.xml.rels" in self._names:
            rels = self._xml("xl/_rels/workbook.xml.rels")
            rid2t = {r.get("Id"): (r.get("Target") or "").lstrip("/")
                     for r in rels}
            wb = self._xml("xl/workbook.xml")
            for sh in wb.iter(S + "sheet"):
                t = rid2t.get(sh.get(R + "id"), "")
                path = t if t.startswith("xl/") else "xl/" + t
                if path in self._names:
                    out[sh.get("name", "")] = path
        for i, f in enumerate(files, 1):
            out.setdefault("Sheet%d" % i, f)
        return out

    # ---- region 枚举 -----------------------------------------------------
    def list_regions(self, limit: int = 200) -> list[Region]:
        out: list[Region] = []
        if self.kind == "docx":
            root = self._xml("word/document.xml")
            for i, p in enumerate(list(root.iter(W + "p")), 1):
                text = "".join(t.text or "" for t in p.iter(W + "t"))
                out.append(Region("para:%d" % i, "docx", text, _sha(text),
                                  {"element": W + "p", "index": i}))
        elif self.kind == "xlsx":
            ss = self._shared_strings()
            for name, path in sorted(self._sheet_names().items()):
                root = self._xml(path)
                for c in root.iter(S + "c"):
                    ref = c.get("r") or ""
                    if not CELL_RE.match(ref):
                        continue
                    v = c.find(S + "v")
                    is_ = c.find(S + "is")
                    if is_ is not None:
                        text = "".join(t.text or "" for t in is_.iter(S + "t"))
                    elif v is not None and v.text is not None:
                        text = ss[int(v.text)] if c.get("t") == "s" and v.text.isdigit() \
                               and int(v.text) < len(ss) else v.text
                    else:
                        text = ""
                    rid = "cell:%s!%s" % (name, ref) if name != "Sheet1" else "cell:%s" % ref
                    out.append(Region(rid, "xlsx", text, _sha(text),
                                      {"sheet": name, "ref": ref, "part": path}))
        else:
            slides = sorted((x for x in self._names
                             if re.match(r"ppt/slides/slide\d+\.xml$", x)),
                            key=_slide_no)
            for n, path in enumerate(slides, 1):
                root = self._xml(path)
                sps = list(root.iter(P + "sp"))
                whole = " | ".join("".join(t.text or "" for t in sp.iter(A + "t"))
                                   for sp in sps)
                out.append(Region("slide:%d" % n, "pptx", whole, _sha(whole),
                                  {"part": path, "shapes": len(sps)}))
                for m, sp in enumerate(sps, 1):
                    text = "".join(t.text or "" for t in sp.iter(A + "t"))
                    out.append(Region("slide:%d.shape:%d" % (n, m), "pptx", text,
                                      _sha(text), {"part": path, "shape": m}))
        return out[:limit]

    def resolve(self, region_id: str) -> Region | None:
        for r in self.list_regions(limit=100000):
            if r.id == region_id:
                return r
        # anchor:<文本> 按首个包含该文本的段落解析
        if region_id.startswith("anchor:"):
            key = region_id[7:]
            for r in self.list_regions(limit=100000):
                if key and key in r.text:
                    return Region(region_id, r.kind, r.text, r.fingerprint,
                                  {**r.detail, "resolved_from": r.id})
        return None

    # ---- 改写 -------------------------------------------------------------
    def apply(self, region_id: str, replacement: str) -> dict[str, Any]:
        """只改目标 region 的文本节点, 其余 zip 条目原样拷贝。

        返回 before/after 文本、内容哈希、diff 与新文件 bytes(不落盘, 由调用方决定)。
        """
        target = self.resolve(region_id)
        if target is None:
            return {"ok": False, "rule": "OFC-001", "reason": "region 不存在: %s" % region_id}
        part, editor = self._editor(target)
        if editor is None:
            return {"ok": False, "rule": "OFC-002", "reason": "无法定位 XML 节点"}
        root = ET.fromstring(self._zip.read(part))
        node = editor["find"](root)
        if node is None:
            return {"ok": False, "rule": "OFC-003", "reason": "XML 节点缺失"}
        texts = list(node.iter(editor["tag"]))
        if not texts:
            # 无文本节点则补一个(仅在明确允许时)
            return {"ok": False, "rule": "OFC-004",
                    "reason": "region 无可编辑文本节点(公式/图片/空形状)"}
        before = "".join(t.text or "" for t in texts)
        texts[0].text = replacement
        for t in texts[1:]:
            t.text = ""
        new_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for item in self._zip.infolist():
                data = new_xml if item.filename == part else self._zip.read(item.filename)
                # 传 ZipInfo 本身会复用旧的 header_offset -> "Overlapped entries";
                # 只复用文件名与压缩方式, 由 zipfile 重新计算偏移。
                z.writestr(item.filename, data, compress_type=item.compress_type)
        new_bytes = buf.getvalue()
        # 稳定性: 新文件里同一 region id 仍存在且指向新文本
        check = OfficeRegionResolver(new_bytes, self.kind).resolve(region_id)
        stable = check is not None and check.text == replacement
        diff = "\n".join(difflib.unified_diff(
            before.splitlines(), replacement.splitlines(),
            fromfile="before", tofile="after", lineterm=""))
        return {"ok": True, "region": region_id, "part": part,
                "before": before, "after": replacement,
                "sha256_before": _sha(self.data), "sha256_after": _sha(new_bytes),
                "fingerprint_before": target.fingerprint,
                "id_stable": stable, "diff": diff,
                "bytes": new_bytes,
                "note": "id 来自元素序号/单元格引用, 内容变了 id 不变"}

    def _editor(self, target: Region) -> tuple[str, dict[str, Any]] | tuple[str, None]:
        d = target.detail
        if self.kind == "docx":
            idx = int(d.get("index") or (target.id.split(":")[1] if ":" in target.id else 0))
            def find_docx(root: ET.Element):
                ps = list(root.iter(W + "p"))
                return ps[idx - 1] if 0 < idx <= len(ps) else None
            return "word/document.xml", {"find": find_docx, "tag": W + "t"}
        if self.kind == "xlsx":
            ref, part = d.get("ref"), d.get("part")
            def find_xlsx(root: ET.Element):
                for c in root.iter(S + "c"):
                    if c.get("r") == ref:
                        return c
                return None
            # v71: part 可能缺, 旧写法直接把 None 当 str 返回, 调用方
            # self._zip.read(part) 会 TypeError 而不是按设计走 OFC-002。
            # 缺时返回 ("", None) 让既有 "无法定位 XML 节点" 分支生效。
            part_name = part if isinstance(part, str) and part else ""
            return (part_name, {"find": find_xlsx, "tag": S + "t"}) \
                if part_name else ("", None)
        m = re.search(r"slide:(\d+)", target.id)
        n = int(m.group(1)) if m else 0
        part = d.get("part") or "ppt/slides/slide%d.xml" % n
        shape = d.get("shape")
        def find_ppt(root: ET.Element):
            if not shape:
                return root
            sps = list(root.iter(P + "sp"))
            return sps[shape - 1] if 0 < shape <= len(sps) else None
        return part, {"find": find_ppt, "tag": A + "t"}

    def doctor(self) -> dict[str, Any]:
        regs = self.list_regions()
        ids = [r.id for r in regs]
        return {"kind": self.kind, "parts": len(self._names), "bytes": len(self.data),
                "regions": len(regs), "sample": [r.to_dict() for r in regs[:5]],
                "id_stable_by_design": True,
                "id_source": "元素序号 / 单元格引用, 非字符偏移或内容哈希",
                "fingerprint": "region 内容 SHA-256, 用于检测人工改动",
                "unique_ids": len(ids) == len(set(ids)),
                "formats": list(KINDS)}


# ---- 与共创流程的可选组合(不改 CoCreate 原路径) ---------------------------
class OfficeCoCreate:
    """把 Office 区域适配进人机共创: 注解 → patch → 预览 → 确认 → 回滚。

    复用 space.cocreate 的 artifact 版本 / SHA-256 内容寻址 / 事件流语义,
    但**不替换** CoCreate.annotate 的 unsupported 分支。
    """

    def __init__(self, db: Any, space_id: str) -> None:
        from .schema import SpaceDB  # noqa: F401  (仅确认可组合)
        self.db, self.sid = db, space_id
        self.notes: list[dict[str, Any]] = []
        self.applied: list[dict[str, Any]] = []

    def annotate(self, artifact_id: str, region: str, note: str,
                 author: str = "human", resolver: OfficeRegionResolver | None = None) -> dict[str, Any]:
        r = resolver.resolve(region) if resolver else None
        rec = {"artifact_id": artifact_id, "region": region, "note": note,
               "author": author, "resolved": bool(r),
               "fingerprint": r.fingerprint if r else "",
               "text": r.text if r else ""}
        self.notes.append(rec)
        return {"ok": bool(r), "rule": "" if r else "OFC-001", **rec}

    def patch(self, artifact_id: str, resolver: OfficeRegionResolver,
              replacement_by_region: dict[str, str]) -> dict[str, Any]:
        out = []
        for rid, text in replacement_by_region.items():
            r = resolver.apply(rid, text)
            out.append({k: v for k, v in r.items() if k != "bytes"})
        return {"ok": all(x.get("ok") for x in out), "artifact_id": artifact_id,
                "changes": out,
                "preview": "\n".join(x.get("diff", "") for x in out if x.get("ok"))}

    def confirm(self, changes: dict[str, Any]) -> dict[str, Any]:
        """人确认后记录; 真正落盘由调用方按 preview 决定(不静默写用户文件)。"""
        self.applied.append(changes)
        return {"ok": True, "applied": len(self.applied),
                "note": "不自动写用户文件; 落盘需显式调用并留 sha256_before/after"}

    def doctor(self) -> dict[str, Any]:
        return {"adapter": "office-region", "notes": len(self.notes),
                "resolved": sum(1 for x in self.notes if x["resolved"]),
                "applied": len(self.applied),
                "cocreate_original": "CoCreate.annotate(cell/slide) 仍返回 unsupported, 未改",
                "scope": "docx/xlsx/pptx 稳定区域定位 + 预览 diff + SHA-256 版本"}
