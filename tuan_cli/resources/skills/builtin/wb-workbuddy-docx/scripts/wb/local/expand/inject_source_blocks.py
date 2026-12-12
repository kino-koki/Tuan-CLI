#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""内容扩写 Stage 3 原文回填：用 source_blocks 的 HTML 片段替换 HTML 占位。

doc-typeset 把 final_draft.md 的锚点行输出为占位 ``<div data-src-block="b-NNNN"></div>``
（AI 不展开原文）。本脚本把占位替换成 source_blocks.json 里对应块的 html 片段。
片段只带结构不带样式，统一套 design-token 的样式（排版由模板 CSS 管）。

  · 表格：colspan / rowspan（片段已带）
  · 公式：<span data-math-latex> 内联 LaTeX 源文本（不渲染成公式，见 expand_writing.md §2.3 已知限制①）
  · 文本框：原位置单格表格
  · 图片：source_blocks 里已是下载到本地的绝对路径
  · 脚注 / 尾注：HTML 不输出正文，只保留 <sup data-note="..."> 占位（Stage 4 后处理插入）

用法：
  python3 inject_source_blocks.py --html <in.html> --source-blocks <source_blocks.json>
          --out <out.html>

stdout 末行 JSON：{"success": bool, "replaced": int, "missing_placeholders": [...],
  "unused_blocks": [...]}
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import emit_result, read_json, read_text_detect, write_text  # noqa: E402

# 占位：<div data-src-block="b-0003"></div>（容忍属性顺序 / 自闭合 / 空白）
_PLACEHOLDER_RE = re.compile(
    r'<div\b[^>]*\bdata-src-block\s*=\s*["\'](b-\d+)["\'][^>]*>\s*</div>'
    r'|<div\b[^>]*\bdata-src-block\s*=\s*["\'](b-\d+)["\'][^>]*/>'
)


def main() -> int:
    parser = argparse.ArgumentParser(description="扩写原文回填")
    parser.add_argument("--html", required=True)
    parser.add_argument("--source-blocks", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    blocks = read_json(args.source_blocks)
    block_html = {b["id"]: b.get("html", "") for b in blocks if isinstance(b, dict) and b.get("id")}
    html = read_text_detect(args.html)

    used = set()
    stats = {"replaced": 0}

    def repl(match: "re.Match") -> str:
        bid = match.group(1) or match.group(2)
        if bid in block_html:
            used.add(bid)
            stats["replaced"] += 1
            return block_html[bid]
        return match.group(0)  # 未知占位原样留下，交给门禁报错

    out_html = _PLACEHOLDER_RE.sub(repl, html)
    write_text(args.out, out_html)

    # 残留占位（source_blocks 里没有的 id）
    remaining = sorted(set(m.group(1) or m.group(2) for m in _PLACEHOLDER_RE.finditer(out_html)))
    unused = sorted(set(block_html) - used)

    ok = not remaining and not unused
    emit_result({
        "success": ok,
        "replaced": stats["replaced"],
        "out_path": os.path.abspath(args.out),
        "missing_placeholders": remaining,
        "unused_blocks": unused,
    })
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
