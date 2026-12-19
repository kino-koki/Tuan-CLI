"""插件脚手架 / 清单校验 / 评估 (B7 ``plugin_init_validate`` 真补齐)。

CC 有 ``claude plugin init / validate / eval``。Tuan 的 ``plugin_sdk.py``
已有 PluginManifest 与 install_from_directory, 但此前没有"从零起一个合规插件"
和"装之前先验一遍清单"的命令面。本模块补这层, 且刻意做成**纯逻辑**:

- ``init_plugin``: 生成最小合规骨架 (plugin.json + SKILL.md + INTEGRITY.json +
  skills/ 目录), **不覆盖**已有文件, 不执行任何 hook / 不联网。
- ``validate_plugin``: 校验 name / semver / skills 路径存在且不越界 /
  权限域合法 (复用 B4 ``skills.integrity.PERMISSION_DOMAINS`` 单一真值源) /
  manifest 可解析; 返回结构化问题列表, 不抛。
- ``eval_plugin``: dry 评估, 只给结构化分数与建议, **不执行** install hook、
  不改盘、不联网 (CC eval 会跑起来, 这里如实标注为静态评估)。

CLI 接线: ``tuan ecosystem plugin-init|plugin-validate|plugin-eval``。
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
MAX_MANIFEST_BYTES = 256 * 1024
MAX_SKILL_PATHS = 64


def _manifest_path(d: Path) -> Optional[Path]:
    for n in ("plugin.json", "plugin.toml"):
        p = d / n
        if p.is_file():
            return p
    return None


def _load_manifest(d: Path) -> tuple[Optional[Dict[str, Any]], str]:
    p = _manifest_path(d)
    if p is None:
        return None, "缺少 plugin.json / plugin.toml"
    try:
        if p.stat().st_size > MAX_MANIFEST_BYTES:
            return None, "manifest 超过大小上限"
        txt = p.read_text(encoding="utf-8")
        if p.suffix == ".json":
            data = json.loads(txt)
        else:
            try:
                import tomllib
            except ImportError:  # pragma: no cover - Python 3.10 回落
                return None, "当前 Python 无 tomllib, 无法校验 plugin.toml"
            data = tomllib.loads(txt)
        if not isinstance(data, dict):
            return None, "manifest 顶层不是对象"
        return data, ""
    except (OSError, ValueError, TypeError, UnicodeError) as exc:
        return None, "manifest 解析失败: " + type(exc).__name__


def _safe_rel(rel: str, root: Path) -> tuple[bool, str]:
    """清单里的路径字段必须落在插件目录内 (防路径穿越)。"""
    s = str(rel or "").replace("\\", "/")
    if not s or s.startswith("/") or ".." in [p for p in s.split("/") if p]:
        return False, "非法路径: " + s[:80]
    try:
        resolved = (root / s).resolve()
        if not str(resolved).startswith(str(root.resolve())):
            return False, "路径越界: " + s[:80]
    except (OSError, ValueError):
        return False, "路径不可解析"
    return True, ""


def init_plugin(dest: Path, name: str, *, description: str = "",
                domains: Optional[List[str]] = None) -> Dict[str, Any]:
    """生成最小合规插件骨架; 已存在同名文件一律不覆盖。"""
    key = str(name or "").strip()
    if not _NAME_RE.match(key):
        return {"ok": False, "reason": "非法插件名 (仅字母数字 . _ -)"}
    root = Path(dest) / key
    try:
        root.mkdir(parents=True, exist_ok=True)
        (root / "skills").mkdir(exist_ok=True)
    except (OSError, ValueError) as exc:
        return {"ok": False, "reason": "目录创建失败: " + type(exc).__name__}
    wanted = {
        "plugin.json": json.dumps({
            "name": key, "version": "0.1.0",
            "description": str(description or ""),
            "skills": [{"name": "example", "description": "示例技能",
                        "path": "skills/example.md"}],
        }, ensure_ascii=False, indent=2) + "\n",
        "SKILL.md": f"---\nname: {key}\ndescription: {description or key}\n---\n\n# {key}\n",
        "INTEGRITY.json": json.dumps(
            {"permission_domains": list(domains or ["files.read"])},
            ensure_ascii=False, indent=2) + "\n",
        "skills/example.md": "# example\n",
    }
    created: List[str] = []
    skipped: List[str] = []
    for rel, text in wanted.items():
        p = root / rel
        if p.exists():
            skipped.append(rel)
            continue
        try:
            p.write_text(text, encoding="utf-8")
            created.append(rel)
        except (OSError, ValueError, TypeError) as exc:
            return {"ok": False, "reason": "骨架写入失败: " + type(exc).__name__,
                    "created": created}
    return {"ok": True, "status": "scaffolded", "path": str(root),
            "name": key, "created": created, "skipped": skipped,
            "hook": "never_executed"}


def validate_plugin(d: Path) -> Dict[str, Any]:
    """清单校验; 返回 (ok, issues, manifest 摘要), 永不抛、永不改盘。"""
    root = Path(d)
    issues: List[str] = []
    if not root.is_dir():
        return {"ok": False, "status": "not_a_directory", "issues": ["目录不存在"],
                "manifest": {}}
    data, err = _load_manifest(root)
    if data is None:
        return {"ok": False, "status": "bad_manifest", "issues": [err],
                "manifest": {}}
    name = str(data.get("name") or "")
    version = str(data.get("version") or "")
    if not _NAME_RE.match(name):
        issues.append("name 缺失或含非法字符")
    if not _SEMVER_RE.match(version):
        issues.append("version 不是合法 semver")
    skills = data.get("skills", []) or []
    if not isinstance(skills, list):
        issues.append("skills 不是数组")
        skills = []
    if len(skills) > MAX_SKILL_PATHS:
        issues.append("skills 条目超过上限")
    for i, sk in enumerate(skills[:MAX_SKILL_PATHS]):
        if not isinstance(sk, dict):
            issues.append(f"skills[{i}] 不是对象")
            continue
        rel = str(sk.get("path") or "")
        ok, why = _safe_rel(rel, root)
        if not ok:
            issues.append(f"skills[{i}]: " + why)
        elif not (root / rel).is_file():
            issues.append(f"skills[{i}]: 声明的文件不存在 {rel}")
    # 权限域: 与 B4 完整性真值源同一份, 不另立白名单
    try:
        from ..skills.integrity import PERMISSION_DOMAINS, declared_domains
        domains, unknown = declared_domains(root)
        if unknown:
            issues.append("INTEGRITY.json 含未知权限域: " + ",".join(unknown[:5]))
        declared = set(domains)
        assert PERMISSION_DOMAINS  # 真值源可用
    except (ImportError, OSError, ValueError, TypeError, AssertionError) as exc:
        domains, unknown, declared = [], [], set()
        issues.append("权限域真值源不可用: " + type(exc).__name__)
    # 可选 LSP 声明 (B7 plugin_lsp): 只校验形状, 不启动进程
    lsp = (data.get("metadata") or {}).get("lsp") if isinstance(data.get("metadata"), dict) else None
    if lsp is not None:
        if not isinstance(lsp, dict) or not lsp.get("command"):
            issues.append("metadata.lsp 需为含 command 的对象")
        elif not isinstance(lsp.get("command"), (str, list)):
            issues.append("metadata.lsp.command 需为字符串或 argv 数组")
    return {"ok": not issues, "status": "ok" if not issues else "invalid",
            "issues": issues,
            "manifest": {"name": name, "version": version,
                         "skills": len(skills) if isinstance(skills, list) else 0,
                         "domains": sorted(declared),
                         "lsp_declared": bool(lsp)}}


def eval_plugin(d: Path) -> Dict[str, Any]:
    """静态评估 (dry); 不执行 hook、不改盘、不联网。"""
    v = validate_plugin(d)
    mf = v["manifest"]
    score = 100
    advice: List[str] = []
    if not v["ok"]:
        score -= min(60, 12 * len(v["issues"]))
        advice.append("先修清单问题: " + "; ".join(v["issues"][:3]))
    if not mf.get("domains"):
        advice.append("INTEGRITY.json 未声明权限域 (默认最保守, 可显式声明)")
    if not mf.get("lsp_declared"):
        advice.append("未声明 metadata.lsp (可选: 插件自带 LSP server 接线)")
    try:
        from ..skills.integrity import pack_digest
        digest = pack_digest(d)
    except (ImportError, OSError, ValueError, TypeError, AttributeError):
        digest = ""
    if not digest:
        advice.append("技能包不可指纹化; 建议补齐声明性内容文件")
    return {"ok": v["ok"], "status": "static_eval", "score": max(0, score),
            "advice": advice, "digest": digest,
            "executed_hooks": 0, "network": False,
            "honest": "静态评估, 不等价于 CC eval 的运行时评测"}


__all__ = ["init_plugin", "validate_plugin", "eval_plugin"]
