"""Web 服务端的**纯辅助函数** (从 ``server.py`` 拆出, 降低上帝文件体量)。

这里只放**无副作用、不依赖请求/服务器状态**的纯函数与常量:
Markdown→HTML 渲染、会话分享页渲染、HTML 转义、本地化字符串读取、目录列举。

设计口径 (与 ``server.py`` 一致):
- 所有 ``_md_to_html`` / ``render_share_html`` 都**先转义再处理标记**, 防注入;
- ``web_strings`` 沿用与 CLI 共用的同一份 locale, 取不到时降级为空 dict;
- 列目录跳过噪声目录, 目录优先。
"""

from __future__ import annotations

import html as _html
import logging
import re
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# 预编译正则: _md_to_html 在分享页按消息/行高频调用, 预编译避免每次触发
# re 模块的 pattern cache 查找 (微优化, 也让热点路径更可读)。
_RE_INLINE_CODE = re.compile(r"`([^`]+)`")
_RE_INLINE_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_RE_INLINE_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_RE_HEADING = re.compile(r"^(#{1,4})\s+(.*)$")
_RE_BULLET = re.compile(r"^\s*[-*]\s+")
_RE_BULLET_STRIP = re.compile(r"^\s*[-*]\s+")

# 列目录时跳过的噪声目录 (与仓库 .gitignore 口径对齐的运行期子集)
_SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv",
                        ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build"})


def _html_escape(s: Any) -> str:
    return _html.escape(str(s or ""), quote=False)


def _md_to_html(text: str) -> str:
    """极简 Markdown → HTML (用于分享页的服务端渲染; 先转义再处理标记, 防注入)。"""
    def inline(s: str) -> str:
        s = _html.escape(s or "")
        s = _RE_INLINE_CODE.sub(r"<code>\1</code>", s)
        s = _RE_INLINE_BOLD.sub(r"<strong>\1</strong>", s)
        s = _RE_INLINE_LINK.sub(
            r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>', s)
        return s

    out: list[str] = []
    i = 0
    lines = (text or "").split("\n")
    while i < len(lines):
        t = lines[i].strip()
        if t.startswith("```"):
            buf = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i]); i += 1
            i += 1
            out.append("<pre><code>" + _html.escape("\n".join(buf)) + "</code></pre>")
            continue
        if not t:
            i += 1; continue
        hm = _RE_HEADING.match(t)
        if hm:
            lv = len(hm.group(1))
            out.append(f"<h{lv}>{inline(hm.group(2))}</h{lv}>"); i += 1; continue
        if t.startswith("- ") or t.startswith("* "):
            ul = []
            while i < len(lines) and _RE_BULLET.match(lines[i]):
                ul.append("<li>" + inline(_RE_BULLET_STRIP.sub("", lines[i])) + "</li>")
                i += 1
            out.append("<ul>" + "".join(ul) + "</ul>"); continue
        out.append("<p>" + inline(t) + "</p>"); i += 1
    return "\n".join(out)


_SHARE_TMPL = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · TUAN 会话分享</title>
<style>
  body{{margin:0;background:#f9fbfc;color:#111;font:15px/1.75 -apple-system,
       "Segoe UI","Microsoft YaHei",sans-serif;padding:40px 16px}}
  .wrap{{max-width:760px;margin:0 auto}}
  .hd{{border-bottom:1px solid #e3e8ee;padding-bottom:14px;margin-bottom:24px}}
  .hd h1{{font-size:20px;margin:0 0 6px}}
  .hd .meta{{font-size:12px;color:#6b7680}}
  .m{{margin:0 0 18px}}
  .m .who{{font-size:12px;font-weight:600;margin-bottom:4px}}
  .m.user .who{{color:#0b62c4}}
  .m.asst .who{{color:#1783ff}}
  .m .body{{background:#fff;border:1px solid #e3e8ee;border-radius:12px;padding:12px 16px}}
  .m.user .body{{background:#f0f4f8}}
  .m .body pre{{background:#f5f5f5;border-radius:8px;padding:10px 12px;overflow-x:auto;
                font:12px/1.6 ui-monospace,Consolas,monospace}}
  .m .body code{{background:#eef1f4;border-radius:4px;padding:1px 5px;
                 font:12px ui-monospace,Consolas,monospace}}
  .tool{{font-size:12px;color:#4a5560;background:#f7f9fb;border:1px dashed #d5dde5;
         border-radius:8px;padding:6px 10px;margin:6px 0;word-break:break-all}}
  .ft{{margin-top:32px;font-size:11px;color:#9aa4ad;text-align:center}}
  a{{color:#1783ff;text-decoration:none}}
</style></head><body><div class="wrap">
<div class="hd"><h1>{title}</h1>
<div class="meta">TUAN 会话分享 · {meta}</div></div>
{content}
<div class="ft">由 Tuan-CLI (青小团) 生成 · 本页为静态快照, 不含任何运行能力</div>
</div></body></html>"""


def render_share_html(session: dict[str, Any]) -> str:
    """把一条会话渲染成**自包含静态 HTML** (无 JS / 无外链 / 无鉴权信息)。

    用途: 会话分享 —— 保存或发给他人即可阅读, 打开不需要任何服务在跑。
    """
    title = session.get("title") or "未命名会话"
    msgs = session.get("messages") or []
    parts: list[str] = []
    for m in msgs:
        role = m.get("role")
        who = "你" if role == "user" else "TUAN"
        cls = "user" if role == "user" else "asst"
        body = _md_to_html(str(m.get("content") or ""))
        tools_html = ""
        for tc in (m.get("tools") or [])[:40]:
            tools_html += (
                f'<div class="tool">🛠 <b>{_html_escape(tc.get("name", ""))}</b> '
                f'{_html_escape(str(tc.get("args", ""))[:160])}'
                f'{(" → " + _html_escape(str(tc.get("out", ""))[:200])) if tc.get("out") else ""}</div>'
            )
        parts.append(f'<div class="m {cls}"><div class="who">{who}</div>'
                     f'{tools_html}<div class="body">{body}</div></div>')
    fork = session.get("forked_from")
    meta = f"{len(msgs)} 条消息 · 分支自 {fork}" if fork else f"{len(msgs)} 条消息"
    return _SHARE_TMPL.format(
        title=_html_escape(title), meta=_html_escape(meta),
        content="\n".join(parts),
    )


_web_strings_cache: dict[str, dict[str, str]] = {}


def web_strings() -> dict[str, str]:
    """取当前语言下所有 ``web.*`` 键, 供前端本地化 (与 CLI 共用同一份 locale)。

    按语言码做进程内缓存: 同一语言重复调用不再触发 ``importlib.import_module``
    与整张 TRANSLATIONS 的扫描。返回缓存值的**副本**, 调用方改写不会污染缓存。
    """
    try:
        from ..i18n import get_language

        code = (get_language() or "zh-CN").replace("-", "_")
    except Exception as exc:  # noqa: BLE001
        log.debug("web_strings(): 取语言失败, 返回空 (设计内降级): %s", exc)
        return {}
    cached = _web_strings_cache.get(code)
    if cached is None:
        try:
            import importlib

            mod = importlib.import_module(f"tuan_cli.i18n.locales.{code}")
            tr = getattr(mod, "TRANSLATIONS", {}) or {}
            cached = {k: v for k, v in tr.items() if k.startswith("web.")}
        except Exception as exc:  # noqa: BLE001
            log.debug("web_strings(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            cached = {}
        _web_strings_cache[code] = cached
    return dict(cached)


def _list_dir(base: Path, target: Path, limit: int = 400) -> list[dict[str, Any]]:
    """列目录 (目录优先, 跳过噪声目录), 返回 [{name,path,dir,size}]。"""
    out: list[dict[str, Any]] = []
    try:
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except (OSError, PermissionError):
        return out
    for e in entries[:limit]:
        if e.name in _SKIP_DIRS:
            continue
        try:
            is_dir = e.is_dir()
            size = 0 if is_dir else e.stat().st_size
        except (OSError, PermissionError):
            continue
        out.append({"name": e.name, "path": str(e.relative_to(base)).replace("\\", "/"),
                    "dir": is_dir, "size": size})
    return out


def _serializable(s: dict[str, Any]) -> dict[str, Any]:
    """去掉运行期字段 (agent/lock), 供持久化与列表展示。"""
    return {
        "id": s["id"],
        "title": s["title"],
        "created": s["created"],
        "messages": s["messages"],
    }
