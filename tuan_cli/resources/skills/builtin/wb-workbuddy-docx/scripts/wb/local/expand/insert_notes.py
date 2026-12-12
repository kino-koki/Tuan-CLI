#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""内容扩写 Stage 4 脚注 / 尾注后处理：只改本次生成的 docx，不碰用户原文件。

转换引擎转不出原生脚注（实测 HTML 4 种脚注写法都失败），故 HTML 里脚注正文不输出、
只在引用处留 ``<sup data-note="fn-x">`` 占位；转换完成后在新 docx 上用
``doc_insert_footnote`` 逐条补回（type=0 脚注 / 1 尾注）。

定位策略：每条脚注属于 source_blocks 里某个带 notes 的块；在新 docx 上用 doc_find
查该块文字的末尾一段，取匹配 end-1 作为插入位置（doc_insert_footnote 要求 idx =
目标文本最后一个字符位置）。插入后 save → 重拉快照核对 footnotes/endnotes 条数，
不一致则硬失败、不交付。

⚠️ 本脚本打开 / 保存 / 关闭的是**本次新生成的 output_docx_path**（干净的生成物），
与"不改用户原文件"不冲突。

用法：
  python3 insert_notes.py --docx <output.docx> --source-blocks <source_blocks.json>
          --source-notes <source_notes.json> [--timeout 300]

stdout 末行 JSON：{"success": bool, "inserted": int, "expected": int, "errors": [...]}
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import emit_result, ensure_local_on_path, read_json  # noqa: E402

ensure_local_on_path()
from doc_snapshot import get_document_content  # noqa: E402
from editor_open import (  # noqa: E402
    close_file_doc,
    mcp,
    norm_path,
    open_file_doc,
    unwrap_mcp_result,
)


def _find_last_end(file_id: str, needle: str):
    """doc_find 查文字，返回最后一个匹配的 end 索引；查不到返回 None。"""
    if not needle:
        return None
    res = mcp("doc_find", {"file_id": file_id, "text": needle})
    matches = res if isinstance(res, list) else (res.get("matches") if isinstance(res, dict) else None)
    if not isinstance(matches, list) or not matches:
        return None
    last = matches[-1]
    if isinstance(last, dict):
        for key in ("end", "end_index"):
            if isinstance(last.get(key), int):
                return last[key]
        rng = last.get("range")
        if isinstance(rng, dict) and isinstance(rng.get("end"), int):
            return rng["end"]
    return None


def _tail(text: str, n: int = 16) -> str:
    text = (text or "").strip()
    # 取末尾一段作为定位锚（避免整段过长、含换行）；去掉换行只取最后一行尾部
    last_line = text.replace("\r", "").split("\n")[-1].strip()
    return last_line[-n:] if len(last_line) > n else last_line


def main() -> int:
    parser = argparse.ArgumentParser(description="扩写脚注 / 尾注后处理（只改新生成的 docx）")
    parser.add_argument("--docx", required=True)
    parser.add_argument("--source-blocks", required=True)
    parser.add_argument("--source-notes", required=True)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    notes: Dict[str, Dict[str, str]] = read_json(args.source_notes)
    if not notes:
        emit_result({"success": True, "inserted": 0, "expected": 0, "errors": [], "note": "无脚注/尾注，跳过"})
        return 0
    blocks: List[Dict[str, Any]] = read_json(args.source_blocks)

    docx = norm_path(args.docx)
    if not os.path.isfile(docx):
        emit_result({"success": False, "error": "docx 不存在: %s" % docx})
        return 1

    file_id = ""
    errors: List[str] = []
    inserted = 0
    try:
        file_id = open_file_doc(docx)
        # 按原文顺序插入：先出现的块先插（保持编号顺序）
        for block in blocks:
            for anchor in block.get("notes") or []:
                note = notes.get(anchor)
                if not note:
                    errors.append("note %s 在 source_notes 中缺失" % anchor)
                    continue
                end = _find_last_end(file_id, _tail(block.get("text", "")))
                if end is None:
                    errors.append("定位失败 %s（块 %s）" % (anchor, block.get("id")))
                    continue
                note_type = 1 if note.get("kind") == "endnote" else 0
                mcp("doc_insert_footnote", {
                    "file_id": file_id,
                    "idx": max(end - 1, 0),
                    "content": note.get("text", ""),
                    "type": note_type,
                })
                inserted += 1
        mcp("save_file", {"file_id": file_id})
        # 核对
        snap = get_document_content(file_id, include_properties=False, timeout=args.timeout)
        fn = len([n for n in (snap.get("footnotes") or []) if (n.get("text") or "").strip()])
        en = len([n for n in (snap.get("endnotes") or []) if (n.get("text") or "").strip()])
    except Exception as exc:  # noqa: BLE001
        if file_id:
            close_file_doc(file_id, file_path=docx)
        emit_result({"success": False, "error": str(exc), "inserted": inserted})
        return 1

    close_file_doc(file_id, file_path=docx)
    expected = len(notes)
    ok = not errors and (fn + en) >= expected
    emit_result({
        "success": ok, "inserted": inserted, "expected": expected,
        "footnotes_in_doc": fn, "endnotes_in_doc": en, "errors": errors,
    })
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
