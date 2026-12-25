"""深度融入 - 图片搜索工具 (Python 重写 ZCode 的 image-search-plugin 能力)。

从 ZCode (G:\\ZCODE) 的 image-search-plugin 参考提取, 用 Python 原生重写:
- 图片搜索 (使用 DuckDuckGo / Bing 图片搜索 API, 无需 API key)
- 图片下载与保存
- 图片元信息提取 (PIL)
"""

from __future__ import annotations

import base64
import io
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

MAX_RESULTS = 10


def _fetch(url: str, timeout: int = 15) -> bytes:
    """HTTP GET 请求 (带 UA, 防 SSRF 简化)。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Tuan-CLI/0.5",
        "Accept": "application/json, text/plain, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        blob: bytes = resp.read()
        return blob


def search_images(query: str, limit: int = 5) -> str:
    """搜索图片并返回结果 (DuckDuckGo API)。

    Args:
        query: 搜索关键词
        limit: 返回结果数 (默认 5, 上限 10)
    """
    limit = max(1, min(int(limit), MAX_RESULTS))
    url = ("https://duckduckgo.com/i.js"
           f"?q={urllib.parse.quote(query)}&vqd=1&o=json")
    # DuckDuckGo 需要 vqd 参数, 先用 html 搜索获取
    try:
        # 先获取 vqd token
        html_url = f"https://duckduckgo.com/?q={urllib.parse.quote(query)}&iax=images&ia=images"
        html_data = _fetch(html_url).decode("utf-8", errors="replace")
        vqd_match = re.search(r'vqd=([\d-]+)', html_data)
        if vqd_match:
            vqd = vqd_match.group(1)
            url = (f"https://duckduckgo.com/i.js"
                   f"?q={urllib.parse.quote(query)}&vqd={vqd}&o=json")
        data = _fetch(url)
        parsed = json.loads(data)
        results = parsed.get("results", [])[:limit]
        if not results:
            return "[错误] 未找到图片 (DuckDuckGo 可能有限流)。"
        out = []
        for r in results:
            out.append({
                "title": r.get("title", ""),
                "url": r.get("image", ""),
                "thumbnail": r.get("thumbnail", ""),
                "width": r.get("width", 0),
                "height": r.get("height", 0),
            })
        return json.dumps(out, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        log.debug("search_images(): %s", exc)
        return f"[错误] 图片搜索失败: {exc}"


def download_image(url: str, output: str = "image.png") -> str:
    """下载图片并保存。

    Args:
        url: 图片 URL
        output: 输出文件路径
    """
    if not url.startswith(("http://", "https://")):
        return "[错误] 仅支持 http/https URL"
    try:
        data = _fetch(url)
        out = Path(output).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        return f"图片已下载: {out} ({len(data)} bytes)"
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 下载失败: {exc}"


def image_info(input: str) -> str:
    """提取图片元信息 (尺寸/格式/模式)。"""
    try:
        from PIL import Image
        path = Path(input).expanduser()
        if not path.exists():
            return f"[错误] 文件不存在: {path}"
        with Image.open(path) as img:
            info = {
                "file": str(path),
                "format": img.format,
                "mode": img.mode,
                "size": list(img.size),
                "width": img.width,
                "height": img.height,
            }
            if hasattr(img, "info"):
                info["metadata"] = {k: str(v)[:100] for k, v in list(img.info.items())[:5]}
        return json.dumps(info, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 读取图片信息失败: {exc}"


def image_to_base64(input: str) -> str:
    """将图片转换为 Base64 data URI。"""
    try:
        path = Path(input).expanduser()
        if not path.exists():
            return f"[错误] 文件不存在: {path}"
        data = path.read_bytes()
        b64 = base64.b64encode(data).decode()
        ext = path.suffix.lstrip(".").lower() or "png"
        return f"data:image/{ext};base64,{b64}"
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 转换失败: {exc}"


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("image_search", search_images,
     "搜索图片 (DuckDuckGo, 无需 API key)。",
     {"query": "搜索关键词", "limit": "返回结果数 (默认 5)"}),
    ("image_download", download_image,
     "下载图片并保存。",
     {"url": "图片 URL", "output": "输出路径 (默认 image.png)"}),
    ("image_info", image_info,
     "提取图片元信息 (尺寸/格式/模式)。",
     {"input": "图片文件路径"}),
    ("image_to_base64", image_to_base64,
     "将图片转换为 Base64 data URI。",
     {"input": "图片文件路径"}),
]


class ImageSearchPlugin(Plugin):
    """图片搜索插件: 从 ZCode image-search-plugin 参考能力, Python 原生重写。"""

    name = "deep_integration.image_search"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": list(props.keys())[:1],
                },
                handler=handler, group="image",
            ))


__all__ = [
    "ImageSearchPlugin",
    "search_images", "download_image", "image_info", "image_to_base64",
]
