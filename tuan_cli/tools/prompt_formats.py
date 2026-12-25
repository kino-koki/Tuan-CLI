"""深度融入第五轮 - CodeArts Agent 文件格式约定 (参考 prompt-basics 扩展)。

能力参考: ``F:\\CodeArts Agent\\resources\\app\\extensions\\prompt-basics\\
{package.json, syntaxes/prompt.tmLanguage.json, language-configuration.json}``。

该扩展定义 4 种「Agent 文件格式」语言 (共享 markdown 子集语法), 并给出编辑器约定:

- ``prompt``: ``.prompt.md`` — 单次提示词文件
- ``instructions``: ``.instructions.md`` / ``copilot-instructions.md`` /
  ``**/.claude/rules/**/*.md`` — 指令/规则文件
- ``chatagent``: ``.agent.md`` / ``.chatmode.md`` / ``**/.github/agents/*.md`` /
  ``**/.claude/agents/*.md`` — Agent 定义文件
- ``skill``: ``SKILL.md`` — 技能文件

语法: markdown 子集 (scope "text.html.markdown.prompt"); 注释 "<!-- -->";
折叠 region 标记 (region/endregion 注释); tab=2。

能力面 (纯目录/分类器, 可离线):
1. **文件类型分类**: 按文件名/路径判定属于哪种 Agent 文件格式 (含大小写不敏感、
   ``**`` glob 路径匹配)。
2. **语言/编辑器约定目录**: 4 种语言的 extensions / filenamePatterns / filenames /
   configurationDefaults (tabSize / insertSpaces / autoIndent / wordWrap)。
3. **折叠 region 识别**: 给定文本, 识别 ``region``/``endregion`` 标记 (用于文档折叠)。

工具: ``prompt_format_catalog`` / ``prompt_format_classify`` / ``prompt_format_fold_regions``。
"""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import Any, Sequence, TypedDict

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

class LangSpec(TypedDict, total=False):
    """一种 Agent 文件格式的目录项 (字段可选, 但值类型固定)。

    v72: 旧写法由 mypy 推成 dict[str, Sequence[str]] 混合, ``lang["id"]``
    变成 Sequence[str] 而 ``_classify`` 声明返回 str —— 3 项 return-value
    幻影报错 + 185 行 Collection[object] 不可索引。
    """
    id: str
    aliases: Sequence[str]
    extensions: Sequence[str]
    filenames: Sequence[str]
    filenamePatterns: Sequence[str]
    scope: str


# 参考 package.json contributes.languages (4 种 Agent 文件格式)
_LANGUAGES: list[LangSpec] = [
    {"id": "prompt", "aliases": ["Prompt", "prompt"], "extensions": [".prompt.md"],
     "scope": "text.html.markdown.prompt"},
    {"id": "instructions", "aliases": ["Instructions", "instructions"],
     "extensions": [".instructions.md", "copilot-instructions.md"],
     "filenamePatterns": ["**/.claude/rules/**/*.md"], "scope": "text.html.markdown.prompt"},
    {"id": "chatagent", "aliases": ["Agent", "chat agent"],
     "extensions": [".agent.md", ".chatmode.md"],
     "filenamePatterns": ["**/.github/agents/*.md", "**/.claude/agents/*.md"],
     "scope": "text.html.markdown.prompt"},
    {"id": "skill", "aliases": ["Skill", "skill"], "filenames": ["SKILL.md"],
     "scope": "text.html.markdown.prompt"},
]

# 参考 configurationDefaults (4 种语言共享的编辑器约定)
_EDITOR_DEFAULTS = {
    "insertSpaces": True, "tabSize": 2, "autoIndent": "advanced",
    "wordWrap": "on", "wordBasedSuggestions": "off",
    "unicodeHighlight": {"ambiguousCharacters": False, "invisibleCharacters": False},
    "diffEditor": {"ignoreTrimWhitespace": False},
}

# 参考 language-configuration.json (注释/括号/折叠)
_LANG_CONFIG = {
    "comments": {"blockComment": ["<!--", "-->"]},
    "brackets": [["{", "}"], ["[", "]"], ["(", ")"]],
    "autoClosingPairs": [{"open": "{", "close": "}"}, {"open": "[", "close": "]"},
                         {"open": "(", "close": ")"},
                         {"open": "<", "close": ">", "notIn": ["string"]}],
    "folding": {"offSide": True,
                "markers": {"start": r"^\s*<!--\s*#?region\b.*-->",
                            "end": r"^\s*<!--\s*#?endregion\b.*-->"}},
}

# 参考 syntaxes/prompt.tmLanguage.json (grammar = markdown 子集)
_GRAMMAR = {
    "scopeName": "text.html.markdown.prompt",
    "patterns": [{"include": "text.html.markdown"}],
}

# 折叠 region 标记正则 (参考 language-configuration.json folding.markers)
_REGION_START_RE = re.compile(r"^\s*<!--\s*#?region\b(.*?)-->", re.IGNORECASE)
_REGION_END_RE = re.compile(r"^\s*<!--\s*#?endregion\b.*-->", re.IGNORECASE)


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """把 ``**``/``*``/``?`` glob 转成正则 (``**`` 跨目录, ``*``/``?`` 不跨)。"""
    # 显式扫描: **/ → 任意目录前缀; / ** → 任意目录后缀; 其余 * / ? 不跨 /。
    i = 0
    out: list[str] = []
    n = len(pattern)
    while i < n:
        if pattern.startswith("**/", i):
            out.append(r"(?:.*/)?")
            i += 3
        elif pattern.startswith("/**", i) and (i + 3 == n or pattern[i + 3] == "/"):
            out.append(r"(?:/.*)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(r".*")
            i += 2
        elif pattern[i] == "*":
            out.append(r"[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append(r"[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE)


def _glob_match(pattern: str, path: str) -> bool:
    """``**`` glob 路径匹配 (用于 filenamePatterns 判定)。"""
    return bool(_glob_to_regex(pattern).match(path))


def _classify(path: str) -> str:
    """按文件路径分类为 Agent 文件格式 (prompt/instructions/chatagent/skill/未知)。"""
    p = (path or "").replace("\\", "/").replace("//", "/")
    base = PurePosixPath(p).name.lower()
    for lang in _LANGUAGES:
        for fname in lang.get("filenames", []):
            if base == fname.lower():
                return lang["id"]
        for ext in lang.get("extensions", []):
            if p.lower().endswith(ext.lower()):
                return lang["id"]
        for fp in lang.get("filenamePatterns", []):
            if _glob_match(fp, p):
                return lang["id"]
    return "unknown"


def prompt_format_catalog(ctx: ToolContext) -> str:
    """CodeArts Agent 文件格式约定目录 (参考 prompt-basics: 4 语言 + 编辑器约定)。"""
    return json.dumps({
        "languages": _LANGUAGES,
        "editor_defaults": _EDITOR_DEFAULTS,
        "language_config": _LANG_CONFIG,
        "grammar": _GRAMMAR,
        "source": "prompt-basics (vscode publisher)",
    }, ensure_ascii=False, indent=2)


def prompt_format_classify(ctx: ToolContext, path: str = "") -> str:
    """按文件路径分类 Agent 文件格式 (参考 prompt-basics 语言表)。"""
    if not path:
        return "[错误] 请提供文件路径。"
    kind = _classify(path)
    if kind == "unknown":
        return json.dumps({"path": path, "format": "unknown"}, ensure_ascii=False)
    lang = next(l for l in _LANGUAGES if l["id"] == kind)
    return json.dumps({
        "path": path,
        "format": kind,
        "aliases": lang["aliases"],
        "scope": lang["scope"],
        "editor": _EDITOR_DEFAULTS,
    }, ensure_ascii=False, indent=2)


def prompt_format_fold_regions(ctx: ToolContext, text: str = "") -> str:
    """识别折叠 region 标记 (参考 folding.markers: region/endregion 注释)。"""
    if text is None:
        text = ""
    regions: list[dict[str, Any]] = []
    stack: list[dict[str, Any]] = []
    for i, line in enumerate(text.splitlines(), start=1):
        m = _REGION_START_RE.match(line)
        if m:
            stack.append({"start": i, "title": (m.group(1) or "").strip()})
            continue
        if _REGION_END_RE.match(line):
            if stack:
                r = stack.pop()
                r["end"] = i
                regions.append(r)
    for r in stack:
        r["end"] = None
        regions.append(r)
    regions.sort(key=lambda r: r["start"])
    return json.dumps({
        "region_count": len(regions),
        "regions": regions,
        "markers": _LANG_CONFIG["folding"]["markers"],
    }, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("prompt_format_catalog", prompt_format_catalog,
     "CodeArts Agent 文件格式约定目录 (参考 prompt-basics): 4 语言 (prompt/instructions/"
     "chatagent/skill) + 编辑器约定 + 折叠 region 标记。", {}),
    ("prompt_format_classify", prompt_format_classify,
     "按文件路径分类 Agent 文件格式 (参考 prompt-basics 语言表, 大小写不敏感)。",
     {"path": "文件路径"}),
    ("prompt_format_fold_regions", prompt_format_fold_regions,
     "识别折叠 region 标记 (参考 folding.markers: <!-- #region --> / <!-- #endregion -->)。",
     {"text": "文件文本内容"}),
]


class PromptFormatsPlugin(Plugin):
    """参考 CodeArts prompt-basics 文件格式约定 (Agent 文件格式分类/目录/折叠)。"""

    name = "deep_integration.prompt_formats"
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
                    "required": [],
                },
                handler=handler, group="prompt_formats",
            ))


__all__ = [
    "PromptFormatsPlugin",
    "prompt_format_catalog", "prompt_format_classify", "prompt_format_fold_regions",
]
