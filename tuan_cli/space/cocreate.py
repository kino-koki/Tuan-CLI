# -*- coding: utf-8 -*-
"""人机共创(方案 D): 在产物上改, 而不是重说一遍。

流程: region 注解(段落/单元格/幻灯片/代码行) -> 一次提交多条意见 ->
生成 patch -> 三方合并(复用 conflict._merge3_lines) -> 预览 diff -> 人确认落地 ->
一键回滚(artifact 版本 + SHA-256 内容寻址)。

**范围如实说明**: 先做 Markdown / 代码(按行 region), Office(docx/xlsx/pptx)的
稳定区域定位未实现 —— 文档也说「难点在 Office 格式的稳定定位, 建议先做
Markdown/代码, 再做 Office」。region_type 接受 cell/slide 但会返回 unsupported,
不假装能改 Office 文件。
"""
from __future__ import annotations

import difflib
import hashlib
import json
import time
from typing import Any

from .conflict import _merge3_lines
from .schema import SpaceDB

SUPPORTED_REGIONS = ("line", "paragraph", "range")
UNSUPPORTED_REGIONS = ("cell", "slide")


class CoCreate:
    def __init__(self, db: SpaceDB, space_id: str) -> None:
        self.db, self.sid = db, space_id

    def put_artifact(self, artifact_id: str, path: str, content: str,
                     kind: str = "markdown") -> dict[str, Any]:
        h = hashlib.sha256(content.encode("utf-8")).hexdigest()
        with self.db.tx():
            old = self.db.one(
                "SELECT version FROM artifact WHERE space_id=? AND path=? "
                "ORDER BY version DESC LIMIT 1", (self.sid, path))
            ver = (old["version"] + 1) if old else 1
            self.db.c.execute(
                "INSERT OR REPLACE INTO artifact(space_id,id,path,kind,version,"
                "content_hash,content,parent_id,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (self.sid, artifact_id, path, kind, ver, h, content,
                 (old or {}).get("id") if isinstance(old, dict) else None, time.time()))
            self.db.emit(self.sid, "artifact.put",
                         {"id": artifact_id, "path": path, "version": ver, "sha256": h[:16]})
        return {"artifact_id": artifact_id, "version": ver, "sha256": h}

    def annotate(self, artifact_id: str, region: str, note: str,
                 author: str = "human", region_type: str = "paragraph") -> dict[str, Any]:
        if region_type in UNSUPPORTED_REGIONS:
            return {"ok": False, "unsupported": region_type,
                    "reason": "Office 区域定位未实现; 先做 Markdown/代码"}
        if region_type not in SUPPORTED_REGIONS:
            return {"ok": False, "reason": "unknown region_type"}
        aid = self.db.uid("ann-")
        self.db.c.execute(
            "INSERT INTO annotation(id,space_id,artifact_id,region,region_type,note,"
            "author,state,created) VALUES(?,?,?,?,?,?,?,'open',?)",
            (aid, self.sid, artifact_id, region, region_type, note, author, time.time()))
        return {"ok": True, "annotation_id": aid}

    def _apply_note(self, lines: list[str], region: str, note: str) -> list[str]:
        """region 形如 '3' / '3-5' / 'para:2' / 'anchor:<文本>'。"""
        out = list(lines)
        def idx(s: str, default: int) -> int:
            try:
                return max(0, min(len(out), int(s) - 1))
            except Exception:
                return default
        if region.startswith("anchor:"):
            key = region[7:]
            for i, l in enumerate(out):
                if key in l:
                    out[i] = note.rstrip("\n") + "\n"
                    return out
            return out
        if region.startswith("para:"):
            i = idx(region[5:], 0)
            out[i] = note.rstrip("\n") + "\n"
            return out
        if "-" in region:
            a, b = region.split("-", 1)
            i, j = idx(a, 0), idx(b, 0)
            out[i:j + 1] = [note.rstrip("\n") + "\n"]
            return out
        i = idx(region, 0)
        out[i] = note.rstrip("\n") + "\n"
        return out

    def build_patch(self, artifact_id: str) -> dict[str, Any]:
        """多条意见一次提交 -> patch -> 三方合并 -> 预览 diff(不落地)。"""
        art = self.db.one("SELECT * FROM artifact WHERE space_id=? AND id=?", (self.sid, artifact_id))
        if not art:
            return {"ok": False, "reason": "artifact not found"}
        anns = self.db.all(
            "SELECT * FROM annotation WHERE space_id=? AND artifact_id=? AND state='open' "
            "ORDER BY created", (self.sid, artifact_id))
        base = art["content"] or ""
        # 每条意见独立成一版, 再做逐版三方合并; 合并失败保留冲突标记交人看
        merged = base
        for a in anns:
            candidate = "".join(self._apply_note(merged.splitlines(True), a["region"], a["note"]))
            ok, m = _merge3_lines(merged, candidate, merged)
            merged = m if ok else m   # 冲突标记进入预览, 由人确认时决定
        diff = "".join(difflib.unified_diff(
            base.splitlines(True), merged.splitlines(True),
            fromfile="base/" + art["path"], tofile="proposed/" + art["path"]))
        pid = self.db.uid("pat-")
        with self.db.tx():
            self.db.c.execute(
                "INSERT INTO patch(id,space_id,artifact_id,base_hash,diff,merged,state,created) "
                "VALUES(?,?,?,?,?,?,'preview',?)",
                (pid, self.sid, artifact_id, art["content_hash"], diff, merged, time.time()))
            self.db.c.execute("UPDATE annotation SET state='patched' WHERE space_id=? AND artifact_id=? AND state='open'",
                              (self.sid, artifact_id))
            self.db.emit(self.sid, "cocreate.patch_preview",
                         {"patch": pid, "annotations": len(anns), "diff_lines": diff.count("\n")})
        return {"ok": True, "patch_id": pid, "annotations": len(anns),
                "diff": diff, "proposed": merged, "state": "preview",
                "has_conflict_marks": "<<<<<<<" in merged}

    def confirm(self, patch_id: str, by: str = "human") -> dict[str, Any]:
        """人确认后落地为新 artifact 版本; 旧版本保留, 可一键回滚。"""
        p = self.db.one("SELECT * FROM patch WHERE id=?", (patch_id,))
        if not p or p["state"] != "preview":
            return {"ok": False, "reason": "patch not in preview"}
        art = self.db.one("SELECT * FROM artifact WHERE space_id=? AND id=?",
                          (self.sid, p["artifact_id"]))
        # v74: patch 存在但 artifact 已被删/跨 space 时, art 为 None,
        # 下面 art["path"] 会真 TypeError; 如实判红而不是崩。
        if not art:
            return {"ok": False, "reason": "artifact not found for patch"}
        new = self.put_artifact(self.db.uid("art-"), art["path"], p["merged"], art["kind"])
        with self.db.tx():
            self.db.c.execute("UPDATE patch SET state='applied' WHERE id=?", (patch_id,))
            self.db.emit(self.sid, "cocreate.applied",
                         {"patch": patch_id, "by": by, "version": new["version"]})
        return {"ok": True, "version": new["version"], "sha256": new["sha256"],
                "artifact_id": new["artifact_id"]}

    def rollback(self, path: str) -> dict[str, Any]:
        """一键回滚到上一版本(内容寻址 + 版本表, 不依赖 git)。"""
        rows = self.db.all(
            "SELECT * FROM artifact WHERE space_id=? AND path=? ORDER BY version DESC LIMIT 2",
            (self.sid, path))
        if len(rows) < 2:
            return {"ok": False, "reason": "no previous version"}
        prev = rows[1]
        new = self.put_artifact(self.db.uid("art-"), path, prev["content"] or "", prev["kind"])
        self.db.emit(self.sid, "cocreate.rollback", {"path": path, "to": prev["version"]})
        return {"ok": True, "rolled_back_to": prev["version"], "version": new["version"]}

    def versions(self, path: str) -> list[dict[str, Any]]:
        return [{k: r[k] for k in ("id", "version", "content_hash", "created")}
                for r in self.db.all(
                    "SELECT * FROM artifact WHERE space_id=? AND path=? ORDER BY version",
                    (self.sid, path))]
