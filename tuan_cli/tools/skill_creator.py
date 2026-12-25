"""深度融入 - 技能/插件创建工具 (Python 重写 ZCode 的 skill-creator / plugin-creator)。

从 ZCode (G:\\ZCODE) 的 skill-creator-plugin 和 plugin-creator-plugin 参考提取,
用 Python 原生重写:
- SKILL.md 技能创建/编辑
- plugin.json 插件创建
- 技能目录扫描/验证
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)


def _slugify(name: str) -> str:
    """将名称转换为 slug (小写, 连字符)。"""
    s = name.lower().strip()
    s = re.sub(r"[^\w\u4e00-\u9fff-]", "-", s)
    s = re.sub(r"-+", "-", s)
    return s.strip("-") or "skill"


def create_skill(name: str, description: str,
                 body: str, output: Optional[str] = None,
                 tags: str = "") -> str:
    """创建 SKILL.md 技能文件。

    Args:
        name: 技能名称
        description: 技能描述 (用于 frontmatter)
        body: 技能正文 (Markdown)
        output: 输出目录/文件路径
        tags: 标签 (逗号分隔)
    """
    slug = _slugify(name)
    frontmatter = "---\n"
    frontmatter += f"name: {name}\n"
    if description:
        frontmatter += f'description: "{description}"\n'
    if tags:
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        frontmatter += f"tags: [{', '.join(tag_list)}]\n"
    frontmatter += "---\n\n"

    content = frontmatter + body.strip() + "\n"

    if output:
        out_path = Path(output).expanduser()
        if out_path.is_dir() or out_path.suffix.lower() not in (".md",):
            out_path = out_path / slug / "SKILL.md"
    else:
        out_path = Path(f"{slug}/SKILL.md")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")
    return f"技能已创建: {out_path} ({len(content)} bytes)"


def create_plugin(name: str, description: str,
                  skills_dir: str = "skills",
                  mcp_servers: str = "",
                  output: Optional[str] = None) -> str:
    """创建 ZCode 风格插件 (plugin.json + skills 目录)。

    Args:
        name: 插件名称
        description: 插件描述
        skills_dir: 技能目录名
        mcp_servers: MCP 服务器配置 (JSON, 可选)
        output: 输出目录
    """
    slug = _slugify(name)
    plugin = {
        "name": slug,
        "version": "0.1.0",
        "description": description,
        "author": {"name": "Tuan-CLI"},
        "license": "MIT",
        "skills": skills_dir,
    }
    if mcp_servers:
        try:
            plugin["mcpServers"] = json.loads(mcp_servers)
        except json.JSONDecodeError:
            return f"[错误] MCP 配置不是有效 JSON: {mcp_servers}"

    if output:
        out_dir = Path(output).expanduser()
    else:
        out_dir = Path(slug)

    plugin_dir = out_dir / ".zcode-plugin"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps(plugin, ensure_ascii=False, indent=2), encoding="utf-8")

    # 创建 skills 目录
    skill_dir = out_dir / skills_dir
    skill_dir.mkdir(parents=True, exist_ok=True)

    return f"插件已创建: {out_dir} (plugin.json + {skills_dir}/)"


def scan_skills(directory: str) -> str:
    """扫描目录中的技能 (SKILL.md)。"""
    base = Path(directory).expanduser()
    if not base.exists():
        return f"[错误] 目录不存在: {base}"
    skills = list(base.rglob("SKILL.md"))
    if not skills:
        return f"未找到技能 (SKILL.md) 在: {base}"
    out = []
    for s in skills:
        rel = s.relative_to(base)
        try:
            text = s.read_text(encoding="utf-8")
            name_match = re.search(r"^name:\s*(.+)$", text, re.MULTILINE)
            name = name_match.group(1).strip() if name_match else s.parent.name
            out.append(f"{rel}: {name}")
        except Exception as exc:  # noqa: BLE001
            out.append(f"{rel}: [读取失败 {exc}]")
    return "\n".join(out)


def validate_skill(input: str) -> str:
    """验证 SKILL.md 格式 (frontmatter 检查)。"""
    path = Path(input).expanduser()
    if not path.exists():
        return f"[错误] 文件不存在: {path}"
    try:
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---"):
            return f"[错误] 缺少 frontmatter: {path}"
        # 检查必填字段
        errors = []
        if not re.search(r"^name:\s*\S+", text, re.MULTILINE):
            errors.append("缺少 name")
        if not re.search(r"^description:", text, re.MULTILINE):
            errors.append("缺少 description")
        if errors:
            return f"[警告] {path}: {'; '.join(errors)}"
        return f"技能格式有效: {path}"
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 验证失败: {exc}"


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("skill_create", create_skill,
     "创建 SKILL.md 技能文件。",
     {"name": "技能名称", "description": "技能描述", "body": "技能正文",
      "output": "输出路径 (可选)", "tags": "标签 (逗号分隔, 可选)"}),
    ("plugin_create", create_plugin,
     "创建 ZCode 风格插件 (plugin.json + skills 目录)。",
     {"name": "插件名称", "description": "插件描述",
      "skills_dir": "技能目录名 (默认 skills)",
      "mcp_servers": "MCP 配置 JSON (可选)", "output": "输出目录"}),
    ("skill_scan", scan_skills,
     "扫描目录中的 SKILL.md 技能。",
     {"directory": "扫描目录"}),
    ("skill_validate", validate_skill,
     "验证 SKILL.md 格式。",
     {"input": "SKILL.md 文件路径"}),
]


class SkillCreatorPlugin(Plugin):
    """技能/插件创建插件: 从 ZCode skill-creator / plugin-creator 参考能力。"""

    name = "deep_integration.skill_creator"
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
                    "required": list(props.keys())[:2],
                },
                handler=handler, group="skill_creator",
            ))


__all__ = [
    "SkillCreatorPlugin",
    "create_skill", "create_plugin", "scan_skills", "validate_skill",
]
