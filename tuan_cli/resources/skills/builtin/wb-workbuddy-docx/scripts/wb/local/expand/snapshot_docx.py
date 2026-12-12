#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""内容扩写 Stage 1：按原路径打开 docx 拉快照（不复制副本、不改原文件）。

读取规则（见 expand_writing.md §2.2，硬约束 1：全程只读）：
  1. 查 pool：已有该路径实例 → 复用其 file_id，**读完不关闭**（通常是用户正在
     侧边栏打开的文档，close 默认 force=True 会强关、丢未保存改动）；
  2. pool 没有 → open_file 打开，记"本次自己打开"；
  3. get_document_content(include_properties, include_cell_paragraphs) 拉快照 →
     写 <out>；大文档 localapi 会落到 content_json_path，doc_snapshot 已内联读回；
  4. 谁打开谁关闭：仅第 2 步自己打开的实例才 close_file。

用法：
  python3 snapshot_docx.py --file <docx 绝对路径> --out <snapshot.json 路径>
         [--timeout 300]

stdout 末行 JSON：
  {"success": true, "file_id": "...", "snapshot_path": "...",
   "opened_by_us": bool, "closed": bool,
   "top_keys": [...], "block_count": int, "footnote_count": int,
   "endnote_count": int, "header_count": int, "footer_count": int}
失败：{"success": false, "error": "..."}（exit 1）
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import emit_result, ensure_local_on_path, write_json  # noqa: E402

ensure_local_on_path()
from doc_snapshot import get_document_content  # noqa: E402
from editor_open import (  # noqa: E402
    close_file_doc,
    norm_path,
    open_file_doc,
    pooled_file_id,
)


def _count(obj, *keys):
    cur = obj
    for key in keys:
        if not isinstance(cur, dict):
            return 0
        cur = cur.get(key)
    return len(cur) if isinstance(cur, list) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="按原路径拉 docx 快照（只读，不复制副本）")
    parser.add_argument("--file", required=True, help="docx 绝对路径（用户原文件）")
    parser.add_argument("--out", required=True, help="快照落盘路径 sources/<名>.snapshot.json")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    file_path = norm_path(args.file)
    if not os.path.isfile(file_path):
        emit_result({"success": False, "error": f"文件不存在: {file_path}"})
        return 1

    opened_by_us = False
    file_id = ""
    try:
        # 1 / 2：pool 有则复用（读完不关），没有则自己打开（读完要关）
        file_id = pooled_file_id(file_path)
        if file_id:
            opened_by_us = False
        else:
            file_id = open_file_doc(file_path)
            opened_by_us = True

        # 3：拉快照
        snapshot = get_document_content(
            file_id,
            include_properties=True,
            include_cell_paragraphs=True,
            timeout=args.timeout,
        )
        if not isinstance(snapshot, dict) or "content" not in snapshot:
            raise RuntimeError("快照缺少 content 字段")
        if not snapshot.get("file_id"):
            snapshot = dict(snapshot)
            snapshot["file_id"] = file_id
        write_json(args.out, snapshot)
    except Exception as exc:  # noqa: BLE001
        # 自己打开的要兜底关掉，避免 pool 里堆实例
        if opened_by_us and file_id:
            close_file_doc(file_id, file_path=file_path)
        emit_result({"success": False, "error": str(exc)})
        return 1

    # 4：只关自己打开的
    closed = False
    if opened_by_us and file_id:
        close_file_doc(file_id, file_path=file_path)
        closed = True

    content = snapshot.get("content") if isinstance(snapshot.get("content"), dict) else {}
    hf = snapshot.get("header_footer") if isinstance(snapshot.get("header_footer"), dict) else {}
    emit_result({
        "success": True,
        "file_id": file_id,
        "snapshot_path": os.path.abspath(args.out),
        "opened_by_us": opened_by_us,
        "closed": closed,
        "top_keys": sorted(snapshot.keys()),
        "block_count": len(content.get("blocks") or []),
        "footnote_count": _count(snapshot, "footnotes"),
        "endnote_count": _count(snapshot, "endnotes"),
        "header_count": len(hf.get("headers") or []),
        "footer_count": len(hf.get("footers") or []),
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())
