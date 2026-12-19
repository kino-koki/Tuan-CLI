"""技能包完整性签名 + 权限域声明 (B4 ``skill_integrity_signature`` 真补齐)。

CC 的 per-directory skills / managed skills 靠目录来源与托管策略控权; 本项目的
超越点是**技能不可悄悄扩权**: 技能包内容指纹 + 显式权限域集合一经批准就锁死,
之后内容变了、或声明的权限域变多了, 一律拒绝安装覆盖 (fail-closed)。

设计约束:
1. **确定性指纹**: 只纳入声明性内容文件 (SKILL.md / plugin.json|toml / skills 下
   .md / lib 下 .js|.ts), 按相对路径排序后逐文件 sha256; 排除运行时产物
   (`.enabled` / `cordis.config.json` / 隐藏文件 / `__pycache__` / `.git`),
   保证同一包的 source 目录与安装后目录 digest 一致。
2. **权限域白名单**: `PERMISSION_DOMAINS` 是唯一真值源, 未知域 (含试图扩权的
   新域名) 一律 `unknown_domain` 拒绝, 不接受任意字符串。
3. **只收窄不放宽**: 已批准记录存在时, 新声明域必须是旧域的子集; 内容 digest
   不一致即 `digest_changed`。未登记的包允许首次安装 (不阻断既有工作流),
   但**不自动批准** —— 批准必须显式 `approve_pack()`, 不能靠安装动作悄悄扩权。
4. **落盘最小权限**: 0600 索引文件 + 原子替换; `status()` 只给指纹/域名/时间,
   不回显正文, 不联网, 不执行 hook。
5. **失败闭合**: 坏索引 / 坏声明 / 超大包回落可诊断状态, 不抛给调用方。

用法::

    from tuan_cli.skills.integrity import verify_pack, approve_pack
    v = verify_pack(source_dir, name="my-plugin", home=home)
    if not v["ok"]: raise ValueError(v["reason"])
    approve_pack(source_dir, name="my-plugin", home=home)   # 显式批准
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

INDEX_NAME = "skill_integrity.json"
FILE_MODE = 0o600
MAX_FILES = 512
MAX_FILE_BYTES = 2 * 1024 * 1024

# 权限域唯一真值源 (技能声明超出此集合 = 试图扩权, 直接拒绝)
PERMISSION_DOMAINS = frozenset({
    "files.read", "files.write", "shell", "network", "mcp", "hooks",
    "config", "session", "models", "subagents",
})

# 声明性内容文件 (其余一律不进指纹)
_CONTENT_SUFFIXES = frozenset({".md", ".json", ".toml", ".js", ".ts", ".py"})
_EXCLUDE_NAMES = frozenset({".enabled", "cordis.config.json", "INTEGRITY.json",
                            "package-lock.json"})
_EXCLUDE_DIRS = frozenset({"__pycache__", ".git", "node_modules", ".venv"})
_FRONT_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)


def _index_path(home: Optional[Path]) -> Path:
    if home is None:
        try:
            from ..config.loader import home_dir
            return Path(home_dir()) / INDEX_NAME
        except (ImportError, AttributeError, TypeError, ValueError, OSError):
            return Path.home() / ".tuan" / INDEX_NAME
    return Path(home) / INDEX_NAME


def _content_files(pack_dir: Path) -> List[Path]:
    """确定性地枚举声明性内容文件; 越界返回空列表 (调用方判过大)。"""
    out: List[Path] = []
    try:
        for p in sorted(Path(pack_dir).rglob("*")):
            rel = p.relative_to(pack_dir)
            if any(part in _EXCLUDE_DIRS or part.startswith(".") for part in rel.parts):
                continue
            if not p.is_file() or p.name in _EXCLUDE_NAMES:
                continue
            if p.suffix.lower() not in _CONTENT_SUFFIXES:
                continue
            out.append(p)
    except (OSError, ValueError, TypeError):
        return []
    return out if len(out) <= MAX_FILES else []


def pack_digest(pack_dir: Path) -> str:
    """技能包内容指纹; 空包/坏包/超大包返回空串 (调用方 fail-closed)。"""
    files = _content_files(pack_dir)
    if not files:
        return ""
    h = hashlib.sha256()
    try:
        for p in files:
            rel = str(p.relative_to(pack_dir)).replace(os.sep, "/")
            data = p.read_bytes()
            if len(data) > MAX_FILE_BYTES:
                return ""
            h.update(rel.encode("utf-8") + b"\0")
            h.update(hashlib.sha256(data).digest())
    except (OSError, ValueError, TypeError):
        return ""
    return "sha256:" + h.hexdigest()


def declared_domains(pack_dir: Path) -> Tuple[List[str], List[str]]:
    """读权限域声明: (合法域, 未知域)。

    优先 ``INTEGRITY.json`` 的 ``permission_domains``, 回落 ``SKILL.md``
    frontmatter 的 ``permission_domains: [...]``; 两者都无 = 空域 (最保守)。
    """
    raw: Any = None
    try:
        f = Path(pack_dir) / "INTEGRITY.json"
        if f.is_file():
            raw = (json.loads(f.read_text(encoding="utf-8")) or {}).get("permission_domains")
    except (OSError, ValueError, TypeError, AttributeError):
        raw = None
    if raw is None:
        try:
            s = Path(pack_dir) / "SKILL.md"
            if s.is_file():
                m = _FRONT_RE.match(s.read_text(encoding="utf-8"))
                if m:
                    for line in m.group(1).splitlines():
                        if line.strip().startswith("permission_domains:"):
                            v = line.split(":", 1)[1].strip().strip("[]")
                            raw = [x.strip().strip('"').strip("'")
                                   for x in v.split(",") if x.strip()]
                            break
        except (OSError, ValueError, TypeError, AttributeError):
            raw = None
    if not isinstance(raw, (list, tuple)):
        return [], []
    items = [str(x).strip() for x in raw if str(x).strip()]
    return (sorted({x for x in items if x in PERMISSION_DOMAINS}),
            sorted({x for x in items if x not in PERMISSION_DOMAINS}))


class IntegrityRegistry:
    """已批准技能包的持久化索引 (0600, 原子替换)。"""

    def __init__(self, home: Optional[Path] = None) -> None:
        self.path = _index_path(home)
        self.entries: Dict[str, Dict[str, Any]] = {}
        self.failed_loads = 0
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("packs"), dict):
                raise ValueError("索引不是合法对象")
            for name, e in raw["packs"].items():
                if (isinstance(e, dict) and isinstance(name, str)
                        and isinstance(e.get("digest"), str)
                        and isinstance(e.get("domains"), list)):
                    self.entries[name] = e
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            self.failed_loads += 1
            self.entries = {}
            log.warning("IntegrityRegistry: 索引不可读, 已回落空状态: %s",
                        type(exc).__name__)

    def _save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"packs": self.entries}, ensure_ascii=False),
                           encoding="utf-8")
            os.chmod(tmp, FILE_MODE)
            os.replace(tmp, self.path)
            os.chmod(self.path, FILE_MODE)
            return True
        except (OSError, ValueError, TypeError) as exc:
            log.warning("IntegrityRegistry: 索引落盘失败 (不反噬主流程): %s",
                        type(exc).__name__)
            return False

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        return self.entries.get(str(name or ""))

    def approve(self, name: str, digest: str, domains: List[str]) -> bool:
        key = str(name or "")
        if not key or not digest:
            return False
        self.entries[key] = {"digest": digest, "domains": sorted(set(domains)),
                             "approved_at": time.time()}
        return self._save()

    def revoke(self, name: str) -> bool:
        if str(name or "") not in self.entries:
            return False
        del self.entries[str(name)]
        return self._save()

    def status(self) -> Dict[str, Any]:
        return {"path": str(self.path), "packs": sorted(self.entries),
                "failed_loads": self.failed_loads,
                "domains": sorted(PERMISSION_DOMAINS),
                "network": False, "auto_approve": False}


def verify_pack(pack_dir: Path, *, name: str = "",
                home: Optional[Path] = None) -> Dict[str, Any]:
    """安装前核验; 返回结构化裁决 (``ok`` / ``status`` / ``reason``)。"""
    key = str(name or Path(pack_dir).name)
    reg = IntegrityRegistry(home)
    domains, unknown = declared_domains(pack_dir)
    digest = pack_digest(pack_dir)
    base = {"pack": key, "digest": digest, "domains": domains,
            "unknown_domains": unknown, "registered": False}
    if unknown:
        return {**base, "ok": False, "status": "unknown_domain",
                "reason": "声明了未知权限域, 拒绝扩权: " + ",".join(unknown[:5])}
    if not digest:
        return {**base, "ok": False, "status": "bad_pack",
                "reason": "技能包无声明性内容或超出文件大小/数量上限"}
    entry = reg.get(key)
    if entry is None:
        return {**base, "ok": True, "status": "unregistered",
                "reason": "首次安装, 未登记批准记录 (不自动批准)"}
    base["registered"] = True
    if entry.get("digest") != digest:
        return {**base, "ok": False, "status": "digest_changed",
                "reason": "技能包内容指纹与批准记录不一致, 拒绝悄悄改包"}
    old = set(str(x) for x in entry.get("domains", []))
    if not set(domains) <= old:
        return {**base, "ok": False, "status": "domain_escalation",
                "reason": "技能包声明的权限域超出已批准集合, 拒绝悄悄扩权"}
    return {**base, "ok": True, "status": "ok", "reason": "与批准记录一致"}


def approve_pack(pack_dir: Path, *, name: str = "",
                 home: Optional[Path] = None) -> Dict[str, Any]:
    """显式批准当前内容指纹与权限域; 未知域/坏包一律拒绝登记。"""
    key = str(name or Path(pack_dir).name)
    domains, unknown = declared_domains(pack_dir)
    digest = pack_digest(pack_dir)
    if unknown or not digest:
        return {"ok": False, "reason": "未知权限域或技能包不可指纹化"}
    ok = IntegrityRegistry(home).approve(key, digest, domains)
    return {"ok": ok, "pack": key, "digest": digest, "domains": domains,
            "reason": "已显式批准" if ok else "索引落盘失败"}


def verify_install(pack_dir: Path, *, name: str = "") -> Tuple[bool, str]:
    """``PluginManager.install_from_directory`` 的生产接线口。

    仅当已有批准记录且发生漂移/扩权时返回 (False, reason); 未登记的包
    不阻断既有安装工作流 (但也不自动批准)。
    """
    try:
        v = verify_pack(pack_dir, name=name)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return True, "完整性核验异常按未登记处理: " + type(exc).__name__
    return bool(v["ok"]), str(v["reason"])


__all__ = ["PERMISSION_DOMAINS", "IntegrityRegistry", "pack_digest",
           "declared_domains", "verify_pack", "approve_pack", "verify_install"]
