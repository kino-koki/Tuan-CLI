"""深度融入 - 按语言 .gitignore 模板注册表 (参考 CodeArts codebot gitignore 目录)。

能力参考: ``extensions/vscode-codebot/out/tools/gitignore/{C,Cpp,Go,Java,JavaScript,
Other,Python,TypeScript}.gitignore`` (8 个标准 GitHub 模板, 已复制到
``tuan_cli/resources/gitignore/``)。

能力:
- 按语言列出/读取标准 .gitignore 模板;
- 为项目生成合并的 .gitignore (多语言模板去重拼接, 不覆盖已有条目)。

工具: ``gitignore_template_list`` / ``gitignore_template_read`` / ``gitignore_generate``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_RESOURCES = Path(__file__).resolve().parent.parent / "resources" / "gitignore"

# 模板文件名 -> 语言显示名 (参考 codebot 的 gitignore 目录命名)。
_LANG_BY_FILE = {
    "C.gitignore": "C",
    "Cpp.gitignore": "C++",
    "Go.gitignore": "Go",
    "Java.gitignore": "Java",
    "JavaScript.gitignore": "JavaScript",
    "Other.gitignore": "Other",
    "Python.gitignore": "Python",
    "TypeScript.gitignore": "TypeScript",
}


def _template_path(lang: str) -> Optional[Path]:
    """按语言定位模板文件 (大小写不敏感, 支持带/不带 .gitignore)。"""
    if not _RESOURCES.is_dir():
        return None
    for file_name, display in _LANG_BY_FILE.items():
        if file_name.lower() == lang.lower() or (file_name[:-10].lower() == lang.lower()):
            return _RESOURCES / file_name
    return None


def gitignore_template_list(ctx: ToolContext) -> str:
    """列出可用 .gitignore 模板 (参考 codebot gitignore 目录, 8 种语言)。"""
    out: list[dict[str, Any]] = []
    for file_name, display in _LANG_BY_FILE.items():
        p = _RESOURCES / file_name
        if p.exists():
            out.append({"language": display, "file": file_name,
                        "lines": len(p.read_text(encoding="utf-8").splitlines())})
    return json.dumps(out, ensure_ascii=False, indent=2)


def gitignore_template_read(ctx: ToolContext, language: str) -> str:
    """读取指定语言的 .gitignore 模板正文。"""
    p = _template_path(language)
    if not p:
        langs = ", ".join(_LANG_BY_FILE.values())
        return f"[错误] 未知语言 '{language}' (可用: {langs})。"
    try:
        return p.read_text(encoding="utf-8")
    except OSError as exc:
        return f"[错误] 读取模板失败: {exc}"


def gitignore_generate(ctx: ToolContext, languages: str, header: str = "") -> str:
    """为项目生成合并 .gitignore (多语言模板去重拼接)。

    languages: 逗号分隔的语言列表, 如 "python,javascript"。
    header: 可选自定义文件头 (默认写入生成来源说明)。
    """
    langs = [l.strip() for l in languages.split(",") if l.strip()]
    if not langs:
        return "[错误] 至少提供一种语言 (逗号分隔)。"
    seen: set[str] = set()
    blocks: list[str] = []
    unknown: list[str] = []
    for lang in langs:
        p = _template_path(lang)
        if not p:
            unknown.append(lang)
            continue
        body = p.read_text(encoding="utf-8").splitlines()
        unique: list[str] = []
        for ln in body:
            if ln not in seen:
                seen.add(ln)
                unique.append(ln)
        blocks.append(f"# ===== {lang} =====\n" + "\n".join(unique))
    if not blocks:
        return f"[错误] 无有效模板 ({', '.join(unknown)}); 可用: {', '.join(_LANG_BY_FILE.values())}。"
    head = header.strip() or ("# 由 tuan gitignore_generate 生成 "
                              f"(来源: CodeArts codebot 模板; 语言: {', '.join(langs)})")
    out = head + "\n\n" + "\n\n".join(blocks)
    if unknown:
        out += f"\n\n# [提示] 未识别的语言: {', '.join(unknown)}"
    return out


# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("gitignore_template_list", gitignore_template_list,
     "列出按语言 .gitignore 模板 (参考 CodeArts codebot gitignore 目录): 8 种语言。",
     {}),
    ("gitignore_template_read", gitignore_template_read,
     "读取指定语言的 .gitignore 模板正文 (参考 codebot, 如 python/javascript/go)。",
     {"language": "语言名 (如 python / javascript / go)"}),
    ("gitignore_generate", gitignore_generate,
     "为项目生成合并 .gitignore (多语言模板去重拼接, 不覆盖已有条目)。",
     {"languages": "逗号分隔语言列表, 如 'python,javascript'",
      "header": "可选自定义文件头"}),
]


class GitignoreTemplatesPlugin(Plugin):
    """参考 CodeArts codebot gitignore 模板注册表 (纯文本导入)。"""

    name = "deep_integration.gitignore_templates"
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
                handler=handler, group="gitignore_templates",
            ))


__all__ = [
    "GitignoreTemplatesPlugin",
    "gitignore_template_list", "gitignore_template_read", "gitignore_generate",
]
