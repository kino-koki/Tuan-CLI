# -*- coding: utf-8 -*-
"""人机共创统一层 —— 多人/多 Agent 在同一份成果上「指哪改哪」。

把上两轮的缺口补上:
  * `space.CoCreate` 只支持 line/paragraph/range, 对 cell/slide 明写
    unsupported; `space.office_regions.OfficeCoCreate` 有稳定区域定位却
    「不自动写用户文件」。这里把两者统一到一个 API, 且不改它们的源码。
  * 多个 author 的注解同时挂在一份 artifact 上, 一次提交生成预览 diff,
    人确认后落地为新版本, 一键回滚, 全程留痕。

安全口径: Office 确认后**只写工作区内产物副本** `.tuan/office/out/`,
绝不覆盖用户原文件; 每次带 sha256_before/after 与 region id 稳定性复验。
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Iterable

from tuan_cli.space.cocreate import CoCreate as _TextCoCreate
from tuan_cli.space.office_regions import (OfficeCoCreate as _OfficeCoCreate,
                                           OfficeRegionResolver as _Resolver)

POLICY = "office-cocreate-p1"
SUPPORTED = ("text", "docx", "xlsx", "pptx")


class CoCreateHub:
    def __init__(self, db: Any, space_id: str, vault: Any,
                 out_dir: str | os.PathLike = ".tuan/office/out") -> None:
        self.db, self.sid, self.vault = db, space_id, vault
        self.text = _TextCoCreate(db, space_id)
        self.office = _OfficeCoCreate(db, space_id)
        self.out_dir = str(out_dir)
        self._resolvers: dict[str, _Resolver] = {}

    # ---- 打开成果 --------------------------------------------------------
    def open_text(self, artifact_id: str, path: str, content: str) -> dict[str, Any]:
        r = self.text.put_artifact(artifact_id, path, content)
        return {"ok": True, "kind": "text", **r}

    def open_office(self, artifact_id: str, path: str,
                    data: bytes) -> dict[str, Any]:
        res = _Resolver(data)
        kind = res.kind
        if kind not in SUPPORTED:
            return {"ok": False, "reason": "unsupported office kind: %s" % kind}
        regions = res.list_regions()
        self._resolvers[artifact_id] = res
        listing = "\n".join("%s\t%s" % (r.id, r.text[:200]) for r in regions)
        self.vault.add(title=os.path.basename(path), content=listing,
                       path=path, origin="generated", tags=("office", kind),
                       doc_id=artifact_id)
        with self.db.tx():
            self.db.emit(self.sid, "office.cocreate_open",
                         {"artifact": artifact_id, "kind": kind, "regions": len(regions)})
        return {"ok": True, "kind": kind, "artifact_id": artifact_id,
                "regions": len(regions), "sample": [r.to_dict() for r in regions[:5]]}

    def regions(self, artifact_id: str) -> list[dict[str, Any]]:
        r = self._resolvers.get(artifact_id)
        return [x.to_dict() for x in r.list_regions()] if r else []

    # ---- 多人多 Agent 注解 ------------------------------------------------
    def annotate(self, artifact_id: str, region: str, note: str,
                 author: str = "human", region_type: str = "paragraph") -> dict[str, Any]:
        """同一 artifact 上多个作者并行提交意见; 每条独立留痕。"""
        if artifact_id in self._resolvers:
            r = self._resolvers[artifact_id].resolve(region)
            if r is None:
                return {"ok": False, "rule": "OFC-001", "reason": "region 不存在"}
            aid = self.db.uid("ann-")
            with self.db.tx():
                self.db.c.execute(
                    "INSERT INTO of_note(id,space_id,artifact_id,region,region_type,note,"
                    "author,resolved_text,state,created) VALUES(?,?,?,?,?,?,?,?,'open',?)",
                    (aid, self.sid, artifact_id, region, "office:" + (r.kind or ""), note,
                     author, r.text[:500], time.time()))
                self.db.emit(self.sid, "office.cocreate_annotate",
                             {"id": aid, "author": author, "region": region})
            return {"ok": True, "annotation_id": aid, "kind": "office",
                    "resolved_text": r.text[:200], "fingerprint": r.fingerprint}
        out = self.text.annotate(artifact_id, region, note, author, region_type)
        if out.get("ok"):
            with self.db.tx():
                self.db.c.execute(
                    "INSERT INTO of_note(id,space_id,artifact_id,region,region_type,note,"
                    "author,resolved_text,state,created) VALUES(?,?,?,?,?,?,?,'','open',?)",
                    (out["annotation_id"], self.sid, artifact_id, region, region_type,
                     note, author, time.time()))
        return {**out, "kind": "text"}

    def annotations(self, artifact_id: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = self.db.all(
            "SELECT * FROM of_note WHERE space_id=? AND artifact_id=? "
            "AND state='open' ORDER BY created", (self.sid, artifact_id))
        return rows

    # ---- 一次提交 -> 预览 -------------------------------------------------
    def submit(self, artifact_id: str) -> dict[str, Any]:
        """多条意见一次提交, 生成预览 diff, 不落地。"""
        anns = self.annotations(artifact_id)
        pid = self.db.uid("pat-")
        if artifact_id in self._resolvers:
            res = self._resolvers[artifact_id]
            repl = {a["region"]: a["note"] for a in anns}
            out = self.office.patch(artifact_id, res, repl)
            preview = out.get("preview", "")
            payload = {"changes": [{k: v for k, v in c.items() if k != "bytes"}
                                   for c in out.get("changes", [])]}
            ok, n_conflicts = out.get("ok", False), 0
        else:
            p = self.text.build_patch(artifact_id)
            if not p.get("ok"):
                return p
            pid = p["patch_id"]
            preview, payload = p["diff"], {}
            ok, n_conflicts = True, int(p.get("has_conflict_marks", False))
            with self.db.tx():
                self.db.c.execute("UPDATE of_note SET state='patched' WHERE space_id=? "
                                  "AND artifact_id=? AND state='open'", (self.sid, artifact_id))
            return {"ok": True, "patch_id": pid, "kind": "text", "annotations": len(anns),
                    "preview": preview, "state": "preview", "conflicts": n_conflicts,
                    "note": "人确认后落地, 旧版本保留可回滚"}
        with self.db.tx():
            self.db.c.execute("INSERT INTO of_patch(id,space_id,artifact_id,kind,state,"
                              "preview,payload,created,confirmed_by)"
                              " VALUES(?,?,?,?,'preview',?,?,?,'')",
                              (pid, self.sid, artifact_id, "office", preview[:100000],
                               json.dumps(payload, ensure_ascii=False), time.time()))
            self.db.c.execute("UPDATE of_note SET state='patched' WHERE space_id=? "
                              "AND artifact_id=? AND state='open'", (self.sid, artifact_id))
            self.db.emit(self.sid, "office.cocreate_preview",
                         {"patch": pid, "annotations": len(anns), "ok": ok})
        return {"ok": ok, "patch_id": pid, "kind": "office", "annotations": len(anns),
                "preview": preview, "state": "preview", "conflicts": n_conflicts,
                "note": "只生成预览与 sha256 差分, 未写用户文件"}

    # ---- 人确认 -> 落地 -> 回滚 -------------------------------------------
    def confirm(self, patch_id: str, by: str = "human") -> dict[str, Any]:
        p = self.db.one("SELECT * FROM of_patch WHERE space_id=? AND id=?", (self.sid, patch_id))
        if p and p["kind"] == "office":
            if p["state"] != "preview":
                return {"ok": False, "reason": "patch not in preview"}
            payload = json.loads(p["payload"])
            changes = payload.get("changes", [])
            if not all(c.get("ok") for c in changes):
                return {"ok": False, "reason": "存在未成功定位的 region"}
            # OfficeCoCreate.patch 会剔除 bytes, 这里按已确认的 region 列表链式重放:
            # 每个 region 基于上一轮新 bytes 重新解析, 顺带复验 id 稳定性。
            art = p["artifact_id"]
            res = self._resolvers.get(art)
            if res is None:
                return {"ok": False, "reason": "resolver 不在本进程生命周期"}
            changes = payload.get("changes", [])
            data = res.data
            applied: list[dict[str, Any]] = []
            for c in changes:
                rr = _Resolver(data)
                one = rr.apply(c["region"], c["after"])
                if not one.get("ok"):
                    return {"ok": False, "reason": "region 复验失败: " + c["region"]}
                applied.append({k: v for k, v in one.items() if k != "bytes"})
                data = one["bytes"]
            if not applied:
                return {"ok": False, "reason": "无可落地的新文件字节"}
            os.makedirs(self.out_dir, exist_ok=True)
            name = "%s-v%d.%s" % (art, len(applied), res.kind)
            dest = os.path.join(self.out_dir, name)
            with open(dest, "wb") as fh:
                fh.write(data)
            with self.db.tx():
                self.db.c.execute("UPDATE of_patch SET state='applied',confirmed_by=? WHERE id=?",
                                  (by, patch_id))
                self.db.emit(self.sid, "office.cocreate_applied",
                             {"patch": patch_id, "by": by, "dest": name,
                              "regions": len(applied),
                              "sha256_before": applied[0].get("sha256_before", ""),
                              "sha256_after": applied[-1].get("sha256_after", "")})
            return {"ok": True, "kind": "office", "dest": dest,
                    "regions": len(applied), "id_stable": all(x.get("id_stable") for x in applied),
                    "sha256_after": applied[-1].get("sha256_after"),
                    "note": "写到工作区产物副本, 未覆盖用户原文件"}
        r = self.text.confirm(patch_id, by)
        return {**r, "kind": "text"}

    def rollback(self, path: str) -> dict[str, Any]:
        return self.text.rollback(path)

    def versions(self, path: str) -> list[dict[str, Any]]:
        return self.text.versions(path)

    def doctor(self) -> dict[str, Any]:
        return {"policy": POLICY, "supported": list(SUPPORTED),
                "open_office_artifacts": sorted(self._resolvers),
                "open_annotations": self.db.one(
                    "SELECT COUNT(*) n FROM of_note WHERE space_id=? AND state='open'",
                    (self.sid,))["n"],
                "patches": self.db.one("SELECT COUNT(*) n FROM of_patch WHERE space_id=?",
                                       (self.sid,))["n"],
                "original_unsupported_branch": "space.CoCreate.annotate(cell/slide) 未改; "
                                               "本层用 OfficeRegionResolver 补齐",
                "writes_user_files": False}


__all__ = ["CoCreateHub", "POLICY"]
