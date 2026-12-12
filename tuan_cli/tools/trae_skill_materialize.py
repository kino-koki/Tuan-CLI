"""深度融入第五轮 - Trae 内置技能物化器 (参考 builtin-skill-materializer.js 纯 Python 移植)。

能力参考: ``F:\\Trae CN\\resources\\app\\extensions\\byted-solo.builtin-mcp\\
dist\\core\\builtin-skill-materializer.js`` (10.7KB)。

原实现 (Node):
- ``BuiltinSkillMaterializer`` (L123): kebab-case 名校验 ``^[a-z0-9]+(?:-[a-z0-9]+)*$`` (L130);
  资源路径段安全 (L133, 拒绝空/'.'/'..' 且 basename===segment)。
- ``validateSkillSource`` (L107): frontmatter ``^---\\r?\\n([\\s\\S]*?)\\r?\\n---`` 必须存在;
  frontmatter ``name`` 须等于期望名; ``description`` 必填; 源不得含 ``[TODO``。
- ``hashDirectory`` (L52): 递归 sha256, ``dir:``/``file:`` 前缀 + ``\\0`` 分隔, 按名排序。
- ``materialize`` (L158): source ``resources/…/SKILL.md`` → target
  ``{productData}/builtin/global/skills/<name>``; staging ``.<name>-staging-``;
  backup ``.<name>-previous-<uuid>``; rename staging→target; 校验
  installedHash===sourceHash 否则抛错; 失败回滚恢复 backup。

本模块为**纯 Python 移植**: 校验 + 递归哈希 + 原子安装/回滚, 不依赖 Node/Trae 运行时。

工具: ``trae_skill_materialize_catalog`` / ``trae_skill_validate_name`` /
``trae_skill_validate_source`` / ``trae_skill_hash_dir`` / ``trae_skill_install``。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

# 参考 L130: kebab-case 名校验
_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
# 参考 L107: frontmatter
_FRONTMATTER_RE = re.compile(r"^---\r?\n([\s\S]*?)\r?\n---")
# 参考 L158: 目标布局
_TARGET_REL = ("builtin", "global", "skills")

# 参考 BuiltinSkillMaterializer 元数据
_CATALOG = {
    "class": "BuiltinSkillMaterializer",
    "kebab_case_regex": _KEBAB_RE.pattern,
    "frontmatter_regex": _FRONTMATTER_RE.pattern,
    "source": "resources/…/SKILL.md",
    "target": "{productData}/builtin/global/skills/<name>",
    "staging_prefix": ".<name>-staging-",
    "backup_prefix": ".<name>-previous-<uuid>",
    "hash_algorithm": "sha256 (递归, dir:/file: 前缀 + \\0 分隔, 按名排序)",
    "guards": ["源不得含 [TODO", "frontmatter name 须等于期望名",
                "description 必填", "installedHash===sourceHash 否则抛错",
                "失败回滚恢复 backup"],
    "target_relative": "/".join(_TARGET_REL),
}


def _validate_name(name: str) -> tuple[bool, str]:
    """校验技能名 (参考 kebab-case 正则)。"""
    n = (name or "").strip()
    if not n:
        return False, "技能名不能为空"
    if not _KEBAB_RE.match(n):
        return False, f"技能名 '{n}' 不是合法 kebab-case ({_KEBAB_RE.pattern})"
    return True, ""


def _validate_resource_path(path_str: str) -> tuple[bool, str]:
    """校验资源路径段 (参考 L133: 拒绝空/./.. 且 basename===segment)。"""
    p = (path_str or "").strip().replace("\\", "/")
    if not p:
        return False, "资源路径不能为空"
    segments = p.split("/")
    for i, seg in enumerate(segments):
        if seg in ("", ".", ".."):
            return False, f"非法资源路径段 '{seg}'"
        if Path(seg).name != seg:
            return False, f"资源路径段需等于 basename: '{seg}'"
        if i == 0 and seg != p:
            return False, "资源路径不得以分隔符开头"
    return True, ""


def _parse_frontmatter(text: str) -> dict[str, str] | None:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return None
    fields: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.strip().startswith("#"):
            k, _, v = line.partition(":")
            fields[k.strip()] = v.strip().strip('"').strip("'")
    return fields


def _validate_source(text: str, expected_name: str) -> list[str]:
    """校验技能源 (参考 validateSkillSource L107)。"""
    errors: list[str] = []
    fm = _parse_frontmatter(text)
    if fm is None:
        errors.append("缺少 frontmatter (--- ... ---)")
        return errors
    if fm.get("name") != expected_name:
        errors.append(f"frontmatter name '{fm.get('name')}' != 期望 '{expected_name}'")
    if not fm.get("description"):
        errors.append("frontmatter 缺少 description")
    if "[TODO" in text:
        errors.append("源包含 [TODO 占位符")
    return errors


def _hash_directory(root: Path) -> str:
    """递归 sha256 (参考 hashDirectory L52)。"""
    entries: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root):  # noqa: F821
        dirnames.sort()
        base = Path(dirpath)
        for d in dirnames:
            entries.append((f"dir:{d}", ""))
        for f in sorted(filenames):
            data = (base / f).read_bytes()
            entries.append((f"file:{f}", hashlib.sha256(data).hexdigest()))
    payload = "".join(f"{k}\0{v}" for k, v in entries)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def trae_skill_materialize_catalog(ctx: ToolContext) -> str:
    """Trae 内置技能物化器能力面目录 (参考 BuiltinSkillMaterializer)。"""
    return json.dumps(_CATALOG, ensure_ascii=False, indent=2)


def trae_skill_validate_name(ctx: ToolContext, name: str = "") -> str:
    """校验技能名 (参考 kebab-case 正则)。"""
    ok, why = _validate_name(name)
    return json.dumps({"name": (name or "").strip(), "valid": ok,
                       "error": why, "regex": _KEBAB_RE.pattern},
                      ensure_ascii=False, indent=2)


def trae_skill_validate_source(ctx: ToolContext, text: str = "",
                               expected_name: str = "") -> str:
    """校验技能源 (参考 validateSkillSource: frontmatter/name/description/[TODO)。"""
    if not text:
        return "[错误] 请提供技能源文本。"
    if not expected_name:
        return "[错误] 请提供 expected_name。"
    name_ok, name_why = _validate_name(expected_name)
    errors = [] if name_ok else [name_why]
    errors += _validate_source(text, (expected_name or "").strip())
    return json.dumps({"expected_name": expected_name.strip(),
                       "valid": not errors, "errors": errors},
                       ensure_ascii=False, indent=2)


def trae_skill_hash_dir(ctx: ToolContext, directory: str = "") -> str:
    """递归 sha256 目录 (参考 hashDirectory L52)。"""
    if not directory:
        return "[错误] 请提供 directory。"
    p = Path(directory)
    if not p.is_dir():
        return f"[错误] 目录不存在: {directory}"
    return json.dumps({"directory": str(p),
                       "sha256": _hash_directory(p)},
                       ensure_ascii=False, indent=2)


def trae_skill_install(ctx: ToolContext, name: str = "", source_dir: str = "",
                       data_dir: str = "") -> str:
    """原子安装技能 (staging + backup + rename + 哈希校验 + 回滚)。"""
    name_ok, name_why = _validate_name(name)
    if not name_ok:
        return json.dumps({"valid": False, "error": name_why}, ensure_ascii=False, indent=2)
    src = Path(source_dir) if source_dir else None
    if src is None or not src.is_dir():
        return "[错误] 请提供存在的 source_dir。"
    if not (src / "SKILL.md").exists():
        return f"[错误] 源缺少 SKILL.md: {src}"
    product_data = Path(data_dir or (str(Path(ctx.workspace) / ".tuan" / "skills")))
    target = product_data.joinpath(*_TARGET_REL, name)
    skills_dir = target.parent
    skills_dir.mkdir(parents=True, exist_ok=True)

    staging = skills_dir / f".{name}-staging-{uuid.uuid4().hex[:8]}"
    backup: Path | None = None
    try:
        shutil.copytree(src, staging)
        source_hash = _hash_directory(staging)
        if target.exists():
            backup = skills_dir / f".{name}-previous-{uuid.uuid4().hex}"
            target.rename(backup)
        staging.rename(target)
        installed_hash = _hash_directory(target)
        if installed_hash != source_hash:
            raise RuntimeError(f"哈希校验失败: {source_hash} != {installed_hash}")
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
            backup = None
        return json.dumps({
            "installed": True, "target": str(target),
            "sha256": installed_hash, "updated": True,
        }, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(staging, ignore_errors=True)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        if backup is not None:
            backup.rename(target)
        return json.dumps({"installed": False, "rolled_back": backup is not None,
                           "error": str(exc)}, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("trae_skill_materialize_catalog", trae_skill_materialize_catalog,
     "Trae 内置技能物化器能力面目录 (参考 BuiltinSkillMaterializer: kebab-case/"
     "frontmatter/递归 sha256/原子安装)。", {}),
    ("trae_skill_validate_name", trae_skill_validate_name,
     "校验技能名 (参考 kebab-case 正则)。", {"name": "技能名"}),
    ("trae_skill_validate_source", trae_skill_validate_source,
     "校验技能源 (参考 validateSkillSource: frontmatter name/description/[TODO 守卫)。",
     {"text": "SKILL.md 文本", "expected_name": "期望技能名"}),
    ("trae_skill_hash_dir", trae_skill_hash_dir,
     "递归 sha256 目录 (参考 hashDirectory L52)。", {"directory": "目录路径"}),
    ("trae_skill_install", trae_skill_install,
     "原子安装技能 (staging + backup + rename + 哈希校验 + 回滚)。",
     {"name": "技能名", "source_dir": "源目录 (含 SKILL.md)",
      "data_dir": "产品数据目录 (可选)"}),
]


class TraeSkillMaterializePlugin(Plugin):
    """参考 Trae builtin-skill-materializer (校验 + 递归哈希 + 原子安装/回滚)。"""

    name = "deep_integration.trae_skill_materialize"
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
                handler=handler, group="trae_skill_materialize",
                dangerous=(tool_name == "trae_skill_install"),
            ))


__all__ = [
    "TraeSkillMaterializePlugin",
    "trae_skill_materialize_catalog", "trae_skill_validate_name",
    "trae_skill_validate_source", "trae_skill_hash_dir", "trae_skill_install",
]
