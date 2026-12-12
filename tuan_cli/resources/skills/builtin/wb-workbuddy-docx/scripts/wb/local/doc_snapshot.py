#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""内容扩写本地通道用的文档快照拉取（精简库，无 CLI）。

从 paper/scripts/doc_snapshot.py 抽出 expand 实际用到的 get_document_content，去掉 paper
专用的 profile / role 逻辑（不依赖 paper_role_notes / paper_role_runs）。其余接口请用 wb/local 下的
editor_open / localapi_http。
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from localapi_http import localapi_post  # noqa: E402


def get_document_content(
    file_id: str,
    *,
    include_properties: bool = True,
    include_cell_paragraphs: bool = False,
    timeout: int = 300,
) -> dict[str, Any]:
    """经 localapi 拉全文快照；大文档可能落在 content_json_path。

    include_cell_paragraphs：表格 cells[] 额外带格内逐段 paragraphs[]（range / runs）。
    """
    data = localapi_post(
        "doc/get_document_content",
        {
            "file_id": file_id,
            "include_properties": include_properties,
            "include_cell_paragraphs": include_cell_paragraphs,
        },
        timeout=timeout,
        label="doc/get_document_content",
    )
    if not isinstance(data, dict):
        raise RuntimeError(f"get_document_content 返回异常: {type(data)}")
    path = data.get("content_json_path")
    if isinstance(path, str) and path and os.path.isfile(path):
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle)
        if isinstance(loaded, dict):
            if "version" not in loaded and "version" in data:
                loaded = dict(loaded)
                saved = data["version"]
                loaded["version"] = saved
            return loaded
    if "content" in data:
        return data
    raise RuntimeError(f"get_document_content 缺少 content: keys={list(data)[:20]}")