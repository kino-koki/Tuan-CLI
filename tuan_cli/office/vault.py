# -*- coding: utf-8 -*-
"""资料空间 —— 收录 / 查看 / 搜索 / 分享 / 多选发起对话 / 版本历史。

对齐千问办公 2.0「资料空间」的本地等价能力:
  - AI 生成产物与用户上传文件统一收录 (of_doc + artifact 版本表)
  - 查看 / 全文搜索 / 标签 / 分享清单
  - 选中多份资料直接发起新对话 (of_thread -> of_session)
  - 版本历史复用 space.CoCreate.versions (SHA-256 内容寻址)

不含云端网盘/跨设备同步: 全部落在同一个本地 SQLite 空间里。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Iterable, List

POLICY = "office-vault-p1"


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", errors="replace")).hexdigest()


class Vault:
    def __init__(self, db: Any, space_id: str) -> None:
        self.db, self.sid = db, space_id

    # ---- 收录 ------------------------------------------------------------
    def add(self, title: str, content: str = "", path: str = "",
            origin: str = "upload", tags: Iterable[str] = (),
            doc_id: str = "") -> dict[str, Any]:
        """upload = 用户上传; generated = AI 产物。path 给定时连带登记 artifact 版本。"""
        if not content and path and os.path.isfile(path):
            content = open(path, "rb").read().decode("utf-8", errors="replace")
        if not content:
            return {"ok": False, "reason": "empty content"}
        did = doc_id or self.db.uid("doc-")
        h = _sha(content)
        with self.db.tx():
            self.db.c.execute(
                "INSERT INTO of_doc(id,space_id,source_id,path,kind,title,content,"
                "content_hash,version,tags,created,updated) VALUES(?,?,?,?,?,?,?,?,1,?,?,?)",
                (did, self.sid, origin, path, path.rsplit(".", 1)[-1] if "." in path else "text",
                 title or os.path.basename(path) or did, content[:200000], h,
                 json.dumps(sorted(set(tags)), ensure_ascii=False), time.time(), time.time()))
            if path:
                self.db.c.execute(
                    "INSERT OR REPLACE INTO artifact(space_id,id,path,kind,version,"
                    "content_hash,content,parent_id,created) VALUES(?,?,?,?,?,?,?,NULL,?)",
                    (self.sid, self.db.uid("art-"), path, "vault", 1, h, content[:200000], time.time()))
            self.db.emit(self.sid, "office.vault_add",
                         {"id": did, "origin": origin, "title": title, "sha256": h[:16]})
        return {"ok": True, "doc_id": did, "sha256": h, "bytes": len(content.encode("utf-8"))}

    def get(self, doc_id: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM of_doc WHERE space_id=? AND id=?", (self.sid, doc_id))
        if not r:
            return None
        return {**r, "tags": self._tags(r["tags"])}

    @staticmethod
    def _tags(x: Any) -> list[str]:
        try:
            return json.loads(x) if isinstance(x, str) else list(x or [])
        except (ValueError, TypeError):
            return []

    def list(self, origin: str = "", limit: int = 200) -> List[dict[str, Any]]:
        sql = "SELECT id,title,path,kind,version,content_hash,created,tags,source_id FROM of_doc WHERE space_id=?"
        args: list[Any] = [self.sid]
        if origin:
            sql += " AND source_id=?"
            args.append(origin)
        sql += " ORDER BY created DESC LIMIT ?"
        args.append(limit)
        return [{**r, "tags": self._tags(r["tags"])} for r in self.db.all(sql, args)]

    def tag(self, doc_id: str, tags: Iterable[str]) -> bool:
        r = self.get(doc_id)
        if not r:
            return False
        merged = sorted(set(r["tags"]) | set(tags))
        with self.db.tx():
            self.db.c.execute("UPDATE of_doc SET tags=? WHERE space_id=? AND id=?",
                              (json.dumps(merged, ensure_ascii=False), self.sid, doc_id))
        return True

    def search(self, q: str, limit: int = 30) -> List[dict[str, Any]]:
        """本地全文检索: 标题/正文/路径/标签子串, 命中数降序。不依赖 FTS 扩展。"""
        q = (q or "").strip().lower()
        if not q:
            return self.list(limit=limit)
        out: list[dict[str, Any]] = []
        for r in self.db.all("SELECT * FROM of_doc WHERE space_id=?", (self.sid,)):
            hay = " ".join([r["title"] or "", r["content"] or "",
                            r["path"] or "", str(r["tags"] or "")]).lower()
            if q in hay:
                out.append({"id": r["id"], "title": r["title"], "path": r["path"],
                            "version": r["version"], "tags": self._tags(r["tags"]),
                            "score": hay.count(q),
                            "snippet": self._snippet(r["content"] or "", q)})
        out.sort(key=lambda x: (-x["score"], x["title"]))
        return out[:limit]

    @staticmethod
    def _snippet(content: str, q: str, width: int = 120) -> str:
        i = content.lower().find(q)
        if i < 0:
            return content[:width]
        return content[max(0, i - width // 3):i + width]

    # ---- 分享 / 多选发起对话 ----------------------------------------------
    def share(self, doc_ids: Iterable[str], by: str = "human") -> dict[str, Any]:
        """本地等价的「分享」: 生成可导出清单与 share id, 不产生公网链接。"""
        ids = [x for x in dict.fromkeys(doc_ids) if self.get(x)]
        if not ids:
            return {"ok": False, "reason": "no valid docs"}
        sid_ = self.db.uid("shr-")
        with self.db.tx():
            self.db.c.execute("INSERT INTO of_share(id,space_id,doc_ids,by,created,revoked)"
                              " VALUES(?,?,?,?,?,0)",
                              (sid_, self.sid, json.dumps(ids), by, time.time()))
            self.db.emit(self.sid, "office.vault_share", {"id": sid_, "by": by, "docs": len(ids)})
        return {"ok": True, "share_id": sid_, "docs": ids,
                "manifest": [{"id": d, "title": (self.get(d) or {}).get("title", "")} for d in ids],
                "note": "本地分享清单, 无公网链接 / 无跨设备同步"}

    def shares(self, by: str = "") -> List[dict[str, Any]]:
        rows = self.db.all("SELECT * FROM of_share WHERE space_id=? ORDER BY created", (self.sid,))
        return [{**r, "doc_ids": json.loads(r["doc_ids"])} for r in rows
                if not by or r["by"] == by]

    def start_thread(self, topic: str, doc_ids: Iterable[str] = (),
                     owner: str = "human") -> dict[str, Any]:
        """选中多份资料直接发起新对话; 同时登记一个并行 session。"""
        ids = [x for x in dict.fromkeys(doc_ids) if self.get(x)]
        tid = self.db.uid("thr-")
        sess = self.db.uid("ses-")
        with self.db.tx():
            self.db.c.execute("INSERT INTO of_thread(id,space_id,topic,doc_ids,created,state)"
                              " VALUES(?,?,?,?,?,'open')",
                              (tid, self.sid, topic, json.dumps(ids), time.time()))
            self.db.c.execute("INSERT INTO of_session(id,space_id,thread_id,owner,state,created)"
                              " VALUES(?,?,?,?,'open',?)", (sess, self.sid, tid, owner, time.time()))
            self.db.emit(self.sid, "office.thread_started",
                         {"thread": tid, "session": sess, "topic": topic, "docs": len(ids)})
        ctx = "\n".join("[%s] %s" % (d["title"], (self.get(d["id"]) or {}).get("content", "")[:500])
                        for d in [{"id": x, "title": (self.get(x) or {}).get("title", "")} for x in ids])
        return {"ok": True, "thread_id": tid, "session_id": sess,
                "topic": topic, "docs": ids, "context": ctx[:4000],
                "note": "资料作为对话上下文注入, 不复制文件"}

    def sessions(self) -> List[dict[str, Any]]:
        # v71: db.all 未标注 (Any), 显式收窄到本方法的声明契约。
        rows: List[dict[str, Any]] = self.db.all(
            "SELECT * FROM of_session WHERE space_id=? ORDER BY created", (self.sid,))
        return rows

    def versions(self, path: str) -> List[dict[str, Any]]:
        """复用 space 的 artifact 版本表(SHA-256 内容寻址)。"""
        return [{k: r[k] for k in ("id", "version", "content_hash", "created")}
                for r in self.db.all("SELECT * FROM artifact WHERE space_id=? AND path=? "
                                     "ORDER BY version", (self.sid, path))]

    def doctor(self) -> dict[str, Any]:
        rows = self.list(limit=100000)
        return {"policy": POLICY, "docs": len(rows),
                "generated": sum(1 for r in rows if r.get("source_id") == "generated"),
                "uploaded": sum(1 for r in rows if r.get("source_id") == "upload"),
                "shares": len(self.shares()), "threads": self.db.one(
                    "SELECT COUNT(*) n FROM of_thread WHERE space_id=?", (self.sid,))["n"],
                "sessions": len(self.sessions()),
                "cloud_sync": "excluded (see CLOUD_EXCLUDED)"}


__all__ = ["Vault", "POLICY"]
