# -*- coding: utf-8 -*-
"""关联信息源 —— 千问办公 2.0「协作空间实时关联多个群聊/文档/表格」的本地等价物。

**只接本地可挂载/可导出的信息源，不接 IM 实时连接**（钉钉/飞书/企微的
在线订阅需要云端常驻与账号体系，见 office.CLOUD_EXCLUDED）。

支持形状:
    file          单个本地文件 (md/txt/py/json/csv/...)
    dir           本地目录 (按扩展名稀疏扫描, 有上限)
    chat_export   群聊导出 .jsonl (每行 {"sender","text","ts"}) 或 .txt
    csv           AI 表格导出 (首行表头)
    web_snapshot  已保存的网页快照 (.html/.md)

每条源入库带 SHA-256 指纹; 重复 sync 命中指纹即跳过(幂等), 内容变化才
生成新 doc 版本并写 kb 键作为空间上下文。素材全部落 SQLite, 不联网。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Iterable

POLICY = "office-source-p1"
KINDS = ("file", "dir", "chat_export", "csv", "web_snapshot")
TEXT_EXT = {".md", ".txt", ".py", ".json", ".jsonl", ".csv", ".html",
            ".htm", ".yaml", ".yml", ".toml", ".rst", ".log"}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _chat_summary(raw: str, path: str) -> tuple[str, int]:
    """群聊导出 -> 带来源标注的确定性摘要(不调模型, 不臆造结论)。"""
    lines, n = [], 0
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        n += 1
        try:
            d = json.loads(line)
            sender = str(d.get("sender") or d.get("from") or "?")
            text = str(d.get("text") or d.get("content") or "")
            ts = str(d.get("ts") or d.get("time") or "")
            lines.append("%s [%s] %s: %s" % (ts, os.path.basename(path), sender, text))
        except (ValueError, TypeError):
            lines.append("[%s] %s" % (os.path.basename(path), line))
    head = "群聊导出 %s · %d 条消息 · 来源标注保留" % (os.path.basename(path), n)
    return head + "\n" + "\n".join(lines[:400]), n


def _csv_summary(raw: str, path: str) -> tuple[str, int]:
    rows = [r for r in raw.splitlines() if r.strip()]
    header = rows[0] if rows else ""
    return ("表格导出 %s · %d 行 · 表头: %s\n" %
            (os.path.basename(path), max(0, len(rows) - 1), header[:300]) +
            "\n".join(rows[:400]), max(0, len(rows) - 1))


class SourceHub:
    """信息源注册与增量同步。所有状态在 SpaceDB 的附加表里。"""

    def __init__(self, db: Any, space_id: str) -> None:
        self.db, self.sid = db, space_id

    def attach(self, source_id: str, kind: str, uri: str,
               label: str = "") -> dict[str, Any]:
        if kind not in KINDS:
            return {"ok": False, "reason": "unknown source kind: %s" % kind}
        if not os.path.exists(uri):
            return {"ok": False, "reason": "本地信息源不存在: %s" % uri}
        with self.db.tx():
            self.db.c.execute(
                "INSERT OR REPLACE INTO of_source"
                "(id,space_id,kind,uri,label,fingerprint,state,synced,created)"
                " VALUES(?,?,?,?,?,'','active',0,?)",
                (source_id, self.sid, kind, uri, label or os.path.basename(uri), time.time()))
            self.db.emit(self.sid, "office.source_attached",
                         {"id": source_id, "kind": kind, "uri": os.path.basename(uri)})
        return {"ok": True, "source_id": source_id, "kind": kind}

    def list_sources(self) -> list[dict[str, Any]]:
        return list(self.db.all("SELECT * FROM of_source WHERE space_id=? ORDER BY created", (self.sid,)))

    def disable(self, source_id: str) -> bool:
        with self.db.tx():
            r = self.db.c.execute("UPDATE of_source SET state='disabled' "
                                  "WHERE space_id=? AND id=?", (self.sid, source_id))
            self.db.emit(self.sid, "office.source_disabled", {"id": source_id})
        return bool(r.rowcount > 0)

    def sync(self, source_id: str, max_files: int = 60) -> dict[str, Any]:
        """增量摄取: 指纹未变跳过; 变化生成新 doc 版本 + 写空间上下文 kb。"""
        s = self.db.one("SELECT * FROM of_source WHERE space_id=? AND id=?",
                        (self.sid, source_id))
        if not s or s["state"] != "active":
            return {"ok": False, "reason": "source missing/disabled"}
        files = self._files(s, max_files)
        added, skipped = [], 0
        for path in files:
            try:
                raw = open(path, "rb").read()
            except OSError:
                continue
            h = _sha(raw)
            old = self.db.one("SELECT content_hash FROM of_doc WHERE space_id=? AND path=? "
                              "ORDER BY version DESC LIMIT 1", (self.sid, path))
            if old and old["content_hash"] == h:
                skipped += 1
                continue
            text = raw.decode("utf-8", errors="replace")
            kind, count = s["kind"], 1
            if kind == "chat_export":
                text, count = _chat_summary(text, path)
            elif kind == "csv":
                text, count = _csv_summary(text, path)
            did = self.db.uid("doc-")
            with self.db.tx():
                prev = self.db.one("SELECT MAX(version) v FROM of_doc WHERE space_id=? AND path=?",
                                   (self.sid, path))
                ver = int(prev["v"] or 0) + 1
                self.db.c.execute(
                    "INSERT INTO of_doc(id,space_id,source_id,path,kind,title,content,"
                    "content_hash,version,tags,created,updated) VALUES(?,?,?,?,?,?,?,?,?,'',?,?)",
                    (did, self.sid, source_id, path, s["kind"], os.path.basename(path),
                     text[:200000], h, ver, time.time(), time.time()))
                self.db.emit(self.sid, "office.doc_ingested",
                             {"id": did, "path": os.path.basename(path),
                              "version": ver, "sha256": h[:16], "items": count})
            # 空间上下文: 让房间内的数字员工能读到这份材料
            self.db.c.execute("INSERT INTO kb(space_id,key,value,version,updated_by,updated_at)"
                              " VALUES(?,?,?,1,?,?) ON CONFLICT(space_id,key) DO UPDATE SET "
                              "value=excluded.value,version=kb.version+1,updated_by=excluded.updated_by,"
                              "updated_at=excluded.updated_at",
                              (self.sid, "src:" + did, text[:4000], "source:" + source_id, time.time()))
            added.append({"doc_id": did, "path": path, "version": ver, "items": count})
        with self.db.tx():
            self.db.c.execute("UPDATE of_source SET fingerprint=?,synced=? "
                              "WHERE space_id=? AND id=?",
                              (_sha(json.dumps(sorted(files)).encode()), time.time(),
                               self.sid, source_id))
        return {"ok": True, "source_id": source_id, "added": added,
                "skipped_unchanged": skipped, "total_files": len(files)}

    def _files(self, s: dict[str, Any], max_files: int) -> list[str]:
        uri = s["uri"]
        if s["kind"] == "dir":
            out: list[str] = []
            for base, dirs, fs in os.walk(uri):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
                for f in sorted(fs):
                    if os.path.splitext(f)[1].lower() in TEXT_EXT:
                        out.append(os.path.join(base, f))
                    if len(out) >= max_files:
                        return out
            return out
        return [uri]

    def context_block(self, limit: int = 4000) -> str:
        """房间上下文: 关联资料 + 黑板, 供任务分派时注入。"""
        rows = self.db.all("SELECT key,value FROM kb WHERE space_id=? ORDER BY key LIMIT 40",
                           (self.sid,))
        return "\n".join("[%s] %s" % (r["key"], r["value"][:400]) for r in rows)[:limit]

    def doctor(self) -> dict[str, Any]:
        return {"policy": POLICY, "kinds": list(KINDS),
                "sources": len(self.list_sources()),
                "active": sum(1 for x in self.list_sources() if x["state"] == "active"),
                "docs": self.db.one("SELECT COUNT(*) n FROM of_doc WHERE space_id=?",
                                    (self.sid,))["n"],
                "im_realtime": "excluded (requires cloud, see CLOUD_EXCLUDED)",
                "idempotent": "sha256 fingerprint + version"}


__all__ = ["SourceHub", "KINDS", "POLICY"]
