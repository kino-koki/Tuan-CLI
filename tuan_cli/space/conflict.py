# -*- coding: utf-8 -*-
"""真冲突处理(方案 E): 三方合并, 合并失败才升级为人工仲裁。

仓库 core/collaboration_protocol.resolve_conflict 是「planner 挑一个值,
只比 str(value), 另一个版本事实上被丢弃」。这里改成:

    base + a + b  ->  ext_merge3 语义的三方行合并
    成功: conflict.state=merged, 写回 kb, 双方修改都保留
    失败: conflict.state=arbitration, 进仲裁队列, a/b 两版原样保留(不丢)
    人裁决: resolve(conflict_id, winner|merged_text, decided_by)

合并器是可替换的: 仓库已有 ext_merge3/ext_diff/ext_patch, 生产接线时把
_merge3_lines 换成对应工具即可, 队列语义不变。
"""
from __future__ import annotations

import difflib
import time
from typing import Any

from .schema import SpaceDB
from .protocol import SpaceProtocol


def _merge3_lines(base: str, a: str, b: str) -> tuple[bool, str]:
    """三方行合并。两侧改同一区域且不同 -> 失败, 交人工。"""
    bl, al, bl2 = base.splitlines(True), a.splitlines(True), b.splitlines(True)
    if a == b:
        return True, a
    if a == base:
        return True, b
    if b == base:
        return True, a
    sm = difflib.SequenceMatcher(None, bl, al, autojunk=False)
    op_a = sm.get_opcodes()
    sm2 = difflib.SequenceMatcher(None, bl, bl2, autojunk=False)
    op_b = sm2.get_opcodes()
    # 按 base 行区间分组, 同一区间两侧都改且结果不同 -> 冲突
    edits_a = {(i1, i2): (j1, j2) for tag, i1, i2, j1, j2 in op_a if tag != "equal"}
    edits_b = {(i1, i2): (j1, j2) for tag, i1, i2, j1, j2 in op_b if tag != "equal"}
    clashes = []
    for (i1, i2), ja in edits_a.items():
        jb = edits_b.get((i1, i2))
        if jb is None:
            continue
        va = "".join(al[ja[0]:ja[1]])
        vb = "".join(bl2[jb[0]:jb[1]])
        if va != vb:
            clashes.append(((i1, i2), va, vb))
    if clashes:
        out = list(bl)
        for (i1, i2), va, vb in clashes:
            out[i1:i2] = ["<<<<<<< a\n", va, "=======\n", vb, ">>>>>>> b\n"]
        return False, "".join(out)
    # 无重叠: 按 base 位置倒序应用两侧编辑, 避免位移
    edits = [(i1, i2, al[j1:j2]) for tag, i1, i2, j1, j2 in op_a if tag != "equal"]
    edits += [(i1, i2, bl2[j1:j2]) for tag, i1, i2, j1, j2 in op_b if tag != "equal"]
    out = list(bl)
    for i1, i2, repl in sorted(edits, key=lambda x: x[0], reverse=True):
        out[i1:i2] = list(repl)
    return True, "".join(out)


class ConflictResolver:
    def __init__(self, db: SpaceDB, space_id: str, proto: SpaceProtocol) -> None:
        self.db, self.sid, self.proto = db, space_id, proto

    def detect(self, key: str, base_value: str, value_a: str, value_b: str,
               sender_a: str, sender_b: str) -> dict[str, Any]:
        """登记冲突并立即尝试三方合并; 不「选边」。"""
        cid = self.db.uid("cf-")
        ok, merged = _merge3_lines(base_value or "", value_a, value_b)
        state = "merged" if ok else "arbitration"
        with self.db.tx():
            self.db.c.execute(
                "INSERT INTO conflict(id,space_id,key,base_value,value_a,value_b,"
                "sender_a,sender_b,state,merge_result,resolver,created) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, self.sid, key, base_value, value_a, value_b, sender_a, sender_b,
                 state, merged, "3way" if ok else None, time.time()))
            if ok:
                # 双方修改都进入 kb; 版本自增
                cur = self.db.one("SELECT version FROM kb WHERE space_id=? AND key=?", (self.sid, key))
                ver = (cur["version"] + 1) if cur else 1
                self.db.c.execute(
                    "INSERT INTO kb(space_id,key,value,version,updated_by,updated_at) "
                    "VALUES(?,?,?,?,?,?) ON CONFLICT(space_id,key) DO UPDATE SET "
                    "value=excluded.value,version=excluded.version,updated_by=excluded.updated_by,"
                    "updated_at=excluded.updated_at",
                    (self.sid, key, merged, ver, "merge3", time.time()))
            else:
                aid = self.db.uid("arb-")
                self.db.c.execute(
                    "INSERT INTO arbitration(id,space_id,conflict_id,state,candidates,created) "
                    "VALUES(?,?,?,'pending',?,?)",
                    (aid, self.sid, cid, __import__("json").dumps(
                        {"a": value_a, "b": value_b}, ensure_ascii=False), time.time()))
            self.db.emit(self.sid, "conflict.detected",
                         {"id": cid, "key": key, "state": state})
        return {"conflict_id": cid, "state": state, "merged": merged,
                "arbitration": self.db.one(
                    "SELECT * FROM arbitration WHERE conflict_id=?", (cid,)) if not ok else None}

    def queue(self) -> list[dict[str, Any]]:
        return self.db.all(
            "SELECT a.*,c.key,c.value_a,c.value_b,c.base_value "
            "FROM arbitration a JOIN conflict c ON c.id=a.conflict_id "
            "WHERE a.space_id=? AND a.state='pending' ORDER BY a.created", (self.sid,))

    def resolve(self, conflict_id: str, winner: str | None = None,
                merged_text: str | None = None, decided_by: str = "human") -> dict[str, Any]:
        """人工仲裁: 选一版或给合并稿; 两版原始内容永久留在 conflict 表。"""
        cf = self.db.one("SELECT * FROM conflict WHERE id=?", (conflict_id,))
        if not cf:
            return {"ok": False, "reason": "conflict not found"}
        val = merged_text if merged_text is not None else (
            cf["value_a"] if winner == "a" else cf["value_b"])
        if val is None:
            return {"ok": False, "reason": "need winner=a|b or merged_text"}
        with self.db.tx():
            self.db.c.execute(
                "UPDATE arbitration SET state='resolved',winner=?,decided_by=? "
                "WHERE conflict_id=?", (merged_text or winner, decided_by, conflict_id))
            self.db.c.execute(
                "UPDATE conflict SET state='resolved',merge_result=?,resolver=? WHERE id=?",
                (val, decided_by, conflict_id))
            cur = self.db.one("SELECT version FROM kb WHERE space_id=? AND key=?", (self.sid, cf["key"]))
            self.db.c.execute(
                "INSERT INTO kb(space_id,key,value,version,updated_by,updated_at) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(space_id,key) DO UPDATE SET "
                "value=excluded.value,version=excluded.version,updated_by=excluded.updated_by",
                (self.sid, cf["key"], val, (cur["version"] + 1) if cur else 1,
                 decided_by, time.time()))
            self.db.emit(self.sid, "conflict.resolved",
                         {"id": conflict_id, "by": decided_by})
        return {"ok": True, "conflict_id": conflict_id, "by": decided_by,
                "preserved": ["value_a", "value_b", "base_value"]}

    def conflicts(self) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM conflict WHERE space_id=? ORDER BY created", (self.sid,))
