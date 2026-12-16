"""本会话早些时候 (Earlier in this session) 持久化索引 (B5 真补齐)。

CC v2.1.319 的 `/tasks` 有 "Earlier in this session" 行: 已结束的子代理离开
活跃列表, 但**重启后仍可重开并继续发消息**。Tuan 此前只有
``SessionStore.list_sessions()`` 扫磁盘 jsonl 的活跃视图, 没有一份跨重启的
"曾结束过什么、到哪去接着发消息" 的索引。本模块补这层。

设计约束:
1. **只做索引, 不复制会话正文**: 记录 sid / 标题 / 类型 / 消息数 / 最后摘要 /
   会话文件路径 / 结束时间; 正文仍以 SessionStore 的 jsonl 为唯一真值。
2. **跨重启可读**: 落盘 ``~/.tuan/sessions/earlier_index.json`` (0600 + 原子替换),
   重启后 `list_earlier()` 能列出, `reopen()` 能定位到仍存在的 jsonl。
3. **可重开发消息**: `reopen()` 返回 `{'ok', 'path', 'session_id', 'resume_hint'}`,
   调用方拿 path 走既有 `tuan session resume`; 文件已不在则如实 `missing`,
   绝不伪造一个空会话冒充可继续。
4. **失败闭合**: 坏索引回落空状态并留可查计数; 越界标题/摘要截断净化
   (防 OSC8/bidi 控制字符进面板)。
5. **不反噬**: 记录失败只记日志, 不影响结束会话的主流程。

用法::

    idx = EarlierSessionIndex(home)
    idx.record("abc123", title="整理周报", kind="background", message_count=8)
    idx.list_earlier()                 # 重启后仍在
    idx.reopen("abc123")              # -> 可继续发消息的目标
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .safe_text import safe_hook_text

log = logging.getLogger(__name__)

INDEX_NAME = "earlier_index.json"
FILE_MODE = 0o600
MAX_ENTRIES = 500
MAX_TITLE = 120
MAX_SUMMARY = 200


def _index_path(home: Optional[Path]) -> Path:
    if home is None:
        try:
            from ..config.loader import home_dir
            return Path(home_dir()) / "sessions" / INDEX_NAME
        except (ImportError, AttributeError, TypeError, ValueError, OSError):
            return Path.home() / ".tuan" / "sessions" / INDEX_NAME
    return Path(home) / "sessions" / INDEX_NAME


class EarlierSessionIndex:
    """已结束会话索引 (跨重启, 0600, 纯本地)。"""

    def __init__(self, home: Optional[Path] = None) -> None:
        self.path = _index_path(home)
        self.sessions_dir = self.path.parent
        self.entries: List[Dict[str, Any]] = []
        self.failed_loads = 0
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
                raise ValueError("索引不是合法对象")
            for e in raw["items"]:
                if (isinstance(e, dict) and isinstance(e.get("session_id"), str)
                        and e["session_id"]):
                    self.entries.append(e)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            self.failed_loads += 1
            self.entries = []
            log.warning("EarlierSessionIndex: 索引不可读, 已回落空状态: %s",
                        type(exc).__name__)

    def _save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"items": self.entries[-MAX_ENTRIES:]},
                                      ensure_ascii=False), encoding="utf-8")
            os.chmod(tmp, FILE_MODE)
            os.replace(tmp, self.path)
            os.chmod(self.path, FILE_MODE)
            self.entries = self.entries[-MAX_ENTRIES:]
            return True
        except (OSError, ValueError, TypeError) as exc:
            log.warning("EarlierSessionIndex: 索引落盘失败 (不反噬主流程): %s",
                        type(exc).__name__)
            return False

    def record(self, session_id: str, *, title: str = "", kind: str = "interactive",
               message_count: int = 0, last_summary: str = "",
               ended_at: Optional[float] = None) -> bool:
        """登记一条已结束会话; 同 sid 再次登记覆盖为最新 (不重复堆行)。"""
        sid = str(session_id or "").strip()
        if not sid:
            return False
        row = {
            "session_id": sid,
            "title": safe_hook_text(title, limit=MAX_TITLE),
            "kind": str(kind)[:32],
            "message_count": max(0, int(message_count or 0)),
            "last_summary": safe_hook_text(last_summary, limit=MAX_SUMMARY),
            "ended_at": float(ended_at if ended_at is not None else time.time()),
        }
        self.entries = [e for e in self.entries if e.get("session_id") != sid]
        self.entries.append(row)
        return self._save()

    def list_earlier(self, limit: int = 50) -> List[Dict[str, Any]]:
        """按结束时间倒序列出 (跨重启仍在); 只返回净化后的索引字段。"""
        rows = sorted(self.entries, key=lambda e: float(e.get("ended_at") or 0),
                      reverse=True)[:max(0, int(limit))]
        out: List[Dict[str, Any]] = []
        for e in rows:
            sid = str(e.get("session_id") or "")
            out.append({
                "session_id": sid,
                "short_id": sid[:12],
                "title": str(e.get("title") or ""),
                "kind": str(e.get("kind") or ""),
                "message_count": int(e.get("message_count") or 0),
                "last_summary": str(e.get("last_summary") or ""),
                "ended_at": float(e.get("ended_at") or 0),
                "row_label": "Earlier in this session",
                "path": str(self.sessions_dir / f"{sid}.jsonl"),
                "available": (self.sessions_dir / f"{sid}.jsonl").is_file(),
            })
        return out

    def reopen(self, session_id: str) -> Dict[str, Any]:
        """定位可继续发消息的目标; 文件已不在则如实 missing, 不伪造空会话。"""
        sid = str(session_id or "").strip()
        row = next((e for e in self.entries if e.get("session_id") == sid), None)
        if row is None:
            return {"ok": False, "status": "not_indexed", "session_id": sid}
        p = self.sessions_dir / f"{sid}.jsonl"
        if not p.is_file():
            return {"ok": False, "status": "missing", "session_id": sid,
                    "reason": "会话文件已不存在, 不伪造空会话"}
        return {"ok": True, "status": "resumable", "session_id": sid,
                "path": str(p), "title": row.get("title", ""),
                "message_count": row.get("message_count", 0),
                "resume_hint": f"tuan session resume {sid}"}

    def forget(self, session_id: str) -> bool:
        sid = str(session_id or "")
        before = len(self.entries)
        self.entries = [e for e in self.entries if e.get("session_id") != sid]
        return len(self.entries) != before and self._save()

    def status(self) -> Dict[str, Any]:
        return {"path": str(self.path), "total": len(self.entries),
                "resumable": sum(1 for r in self.list_earlier(len(self.entries))
                                 if r["available"]),
                "failed_loads": self.failed_loads,
                "max_entries": MAX_ENTRIES, "network": False}


def collect_earlier_rows(home: Optional[Path] = None,
                         limit: int = 50) -> List[Dict[str, Any]]:
    """``cmd_agents_view`` 的接线口: 转成与 collect_sessions 同形的表格行。"""
    out: List[Dict[str, Any]] = []
    for r in EarlierSessionIndex(home).list_earlier(limit):
        out.append({
            "sid": r["session_id"], "short_id": r["short_id"],
            "kind": "earlier", "status": "done" if r["available"] else "missing",
            "summary": r["title"] or r["last_summary"] or "(无摘要)",
            "created_at": r["ended_at"], "elapsed": 0.0,
            "mtime": r["ended_at"], "path": Path(r["path"]),
            "row_label": r["row_label"],
        })
    return out


__all__ = ["EarlierSessionIndex", "collect_earlier_rows"]
