#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""内容扩写 Stage 3 文字覆盖门禁：原文每段文字都必须出现在最终 HTML 中。

规则（见 expand_writing.md §4 的 ②.6）：
  source_blocks / source_header_footer 里每一段文字（空白、全半角归一后）都必须
  出现在最终 HTML 的可见文字里；脚注 / 尾注文字留到 Stage 4 后处理之后再查
  （本脚本不查 source_notes）。不通过 → 硬失败，列出缺失块，不进入 Stage 4。

用法：
  python3 check_source_kept.py --html <final.html> --source-blocks <source_blocks.json>
          [--source-header-footer <source_header_footer.json>]
          [--min-len 2]

stdout 末行 JSON：{"success": bool, "missing": [{id,text}...]}
exit 0 通过 / 1 不通过。
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import emit_result, normalize_text, read_json, read_text_detect  # noqa: E402

_TAG_RE = re.compile(r"<[^>]+>")
_STYLE_SCRIPT_RE = re.compile(r"<(style|script)\b[^>]*>.*?</\1>", re.DOTALL | re.IGNORECASE)


def _unescape(html: str) -> str:
    return (html.replace("&nbsp;", " ").replace("&amp;", "&")
            .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'"))


def visible_text(html: str) -> str:
    """正文可见文字：剥掉 style/script 与标签。"""
    html = _STYLE_SCRIPT_RE.sub(" ", html)
    html = _TAG_RE.sub(" ", html)
    return normalize_text(_unescape(html))


def text_with_style(html: str) -> str:
    """保留 <style> 内文本（页眉页脚写在 @page margin-box 的 content: "..." 里）。"""
    html = _TAG_RE.sub(" ", html)
    return normalize_text(_unescape(html))


def iter_block_texts(blocks):
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "image":
            continue  # 图片无文字
        text = b.get("text") or ""
        for seg in re.split(r"[\n]+", text):
            seg = seg.strip()
            if seg:
                yield b.get("id", "?"), seg


def main() -> int:
    parser = argparse.ArgumentParser(description="扩写文字覆盖门禁")
    parser.add_argument("--html", required=True)
    parser.add_argument("--source-blocks", required=True)
    parser.add_argument("--source-header-footer", default="")
    parser.add_argument("--min-len", type=int, default=2,
                        help="短于该长度的片段不单独校验（避免单字噪声）")
    args = parser.parse_args()

    raw = read_text_detect(args.html)
    haystack = visible_text(raw)
    blocks = read_json(args.source_blocks)

    missing = []
    for bid, seg in iter_block_texts(blocks):
        norm = normalize_text(seg)
        if len(norm) < args.min_len:
            continue
        if norm not in haystack:
            missing.append({"id": bid, "text": seg[:60]})

    if args.source_header_footer and os.path.isfile(args.source_header_footer):
        # 页眉页脚文字写在 <style> @page 的 content 串里，用保留 style 的 haystack 比对
        haystack_hf = text_with_style(raw)
        hf = read_json(args.source_header_footer)
        for key in ("headers", "footers"):
            for item in hf.get(key) or []:
                seg = (item.get("text") or "").strip()
                norm = normalize_text(seg)
                if len(norm) < args.min_len:
                    continue
                if norm not in haystack_hf:
                    missing.append({"id": "%s[sec%s]" % (key, item.get("section_index")), "text": seg[:60]})

    ok = not missing
    emit_result({"success": ok, "missing_count": len(missing), "missing": missing})
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
