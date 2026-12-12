#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""内容扩写 Stage 2 锚点门禁：校验 final_draft.md 的原文锚点完整有序。

规则（见 expand_writing.md §3 的锚点门禁）：
  source_blocks.json 里所有正文类块的 id，都要在 final_draft.md 中以
  ``<!-- src:b-NNNN -->`` 出现，且只出现一次、顺序与原文一致；不得缺失 / 重复 / 乱序。

用法：
  python3 check_anchors.py --draft <final_draft.md> --source-blocks <source_blocks.json>

stdout 末行 JSON：{"success": bool, "missing": [...], "duplicate": [...],
  "out_of_order": bool, "unknown": [...]}  success=true 表示通过。
exit 0 通过 / 1 不通过。
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import emit_result, read_json, read_text_detect  # noqa: E402

_ANCHOR_RE = re.compile(r"<!--\s*src:(b-\d+)\s*-->")


def main() -> int:
    parser = argparse.ArgumentParser(description="扩写锚点门禁")
    parser.add_argument("--draft", required=True)
    parser.add_argument("--source-blocks", required=True)
    args = parser.parse_args()

    blocks = read_json(args.source_blocks)
    expected = [b["id"] for b in blocks if isinstance(b, dict) and b.get("id")]
    expected_set = set(expected)

    draft = read_text_detect(args.draft)
    found = _ANCHOR_RE.findall(draft)

    seen = {}
    duplicate = []
    unknown = []
    order_only = []
    for anchor in found:
        seen[anchor] = seen.get(anchor, 0) + 1
        if anchor not in expected_set:
            unknown.append(anchor)
        elif seen[anchor] == 1:
            order_only.append(anchor)
    duplicate = sorted({a for a, n in seen.items() if n > 1 and a in expected_set})
    missing = [a for a in expected if a not in seen]
    out_of_order = order_only != [a for a in expected if a in seen]

    ok = not missing and not duplicate and not unknown and not out_of_order
    emit_result({
        "success": ok,
        "expected_count": len(expected),
        "found_count": len(found),
        "missing": missing,
        "duplicate": duplicate,
        "unknown": sorted(set(unknown)),
        "out_of_order": out_of_order,
    })
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
