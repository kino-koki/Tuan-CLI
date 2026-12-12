#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""Common base for the expand_writing workflow scripts (library, no CLI).

Responsibilities:
- Put scripts/wb/local on sys.path so expand scripts can import the local shared
  base (editor_open / doc_snapshot / localapi_http). The expand scripts live in
  scripts/wb/local/expand; the shared base sits one level up. They do NOT depend
  on the paper skill.
- Text normalization (whitespace fold + full/half-width) for the source-kept gate.
- JSON / text IO, encoding sniffing (GBK / GB18030 for Chinese txt / csv).

Snapshots can be large: expand scripts walk the snapshot once; never pipe back.
"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Any, Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
_WB_LOCAL_DIR = os.path.abspath(os.path.join(_HERE, ".."))


def ensure_local_on_path() -> str:
    """Put scripts/wb/local on sys.path (localapi_http/editor_open/doc_snapshot)."""
    if _WB_LOCAL_DIR not in sys.path:
        sys.path.insert(0, _WB_LOCAL_DIR)
    return _WB_LOCAL_DIR


def to_halfwidth(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if code == 0x3000:
            out.append(" ")
        elif 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        else:
            out.append(ch)
    return "".join(out)


_WS_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Fold whitespace + half/full normalize + strip. For the source-kept gate."""
    if not text:
        return ""
    return _WS_RE.sub("", to_halfwidth(text)).strip()


_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "gbk", "big5")


def read_text_detect(path: str) -> str:
    with open(path, "rb") as handle:
        raw = handle.read()
    for enc in _ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: str, payload: Any) -> None:
    ensure_dir(path)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_text(path: str, text: str) -> None:
    ensure_dir(path)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def ensure_dir(path: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def emit_result(payload: dict) -> None:
    """Machine-readable result on the last stdout line for the orchestrator."""
    print(json.dumps(payload, ensure_ascii=False))


def file_stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


def escape_html(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def escape_attr(text: str) -> str:
    return escape_html(text).replace("'", "&#39;")
