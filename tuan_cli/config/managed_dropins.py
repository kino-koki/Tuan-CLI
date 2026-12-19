"""组织级自动下发 Managed Drop-ins (B7 ``managed_dropins`` 真补齐)。

CC 2.1.83 的 Managed Drop-ins: 组织把 skills / commands / plugins / settings
下发到受控目录, 客户端启动时自动装载; 用户不能覆盖或禁用组织强制项。

``config/managed.py`` 已有 5 层设置级联与 ``_locked_fields``, 但**没有**
「下发内容本身」的发现、完整性校验、装载与吊销通道。本模块补这一层:

- 下发源: ``TUAN_MANAGED_DROPINS`` / ``/etc/tuan_cli/dropins`` /
  ``/etc/xdg/tuan_cli/dropins`` (Windows: ``%PROGRAMDATA%/tuan_cli/dropins``);
  每个条目是 ``<org>/<name>/dropin.json`` + 内容文件;
- 清单: ``name / version / kind / issuer / files[{path,sha256}] / required /
  revoked``。校验 sha256 内容固定、路径不越界、种类白名单、体积/条目上限;
  坏清单**整条拒绝**并留结构化原因 (fail-closed), 不静默跳过;
- 装载: 校验通过后复制到 ``<home>/dropins/<org>/<name>/``, 只写托管区、
  不碰用户自有资产、不执行任何 install hook、不自动批准、不联网;
  ``revoked=true`` 移除对应托管副本; ``required=true`` 记录不可被用户禁用;
- ``status()`` 给 doctor / CLI 可机读报告, 与 managed settings 的 locked 语义
  同源 (``user_disable_allowed`` 直接由 ``required`` 推出, 不另立真值)。

纪律: 纯 stdlib, 不新开子进程出口; 下发内容只当数据看, 绝不执行。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

MANIFEST_NAME = "dropin.json"
VALID_KINDS = frozenset({"skill", "command", "plugin", "settings"})
MAX_MANIFEST_BYTES = 64 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILES = 64
MAX_DROPINS = 128
_SHA_RE = __import__("re").compile(r"^[0-9a-f]{64}$")


@dataclass
class DropinRecord:
    org: str
    name: str
    kind: str = ""
    version: str = ""
    issuer: str = ""
    required: bool = False
    revoked: bool = False
    files: List[Dict[str, str]] = field(default_factory=list)
    source: str = ""
    status: str = "rejected"     # verified | applied | revoked | rejected
    reason: str = ""
    digest: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"org": self.org, "name": self.name, "kind": self.kind,
                "version": self.version, "issuer": self.issuer,
                "required": self.required, "revoked": self.revoked,
                "files": len(self.files), "source": self.source,
                "status": self.status, "reason": self.reason,
                "digest": self.digest,
                "user_disable_allowed": not self.required}


def source_dirs() -> List[Path]:
    """组织级下发目录 (优先级从高到低), 只读探测不创建。"""
    env = os.environ.get("TUAN_MANAGED_DROPINS")
    if env:
        return [Path(env)]
    if platform.system() == "Windows":
        return [Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) /
                "tuan_cli" / "dropins"]
    return [Path("/etc/tuan_cli/dropins"), Path("/etc/xdg/tuan_cli/dropins")]


def _safe_rel(raw: str) -> Tuple[bool, str]:
    s = str(raw or "").replace("\\", "/")
    if not s or s.startswith("/") or ":" in s.split("/")[0]:
        return False, "非法路径"
    parts = [p for p in s.split("/") if p]
    if ".." in parts or any(p in (".git", ".ssh") for p in parts):
        return False, "路径越界或落在保留目录"
    return True, "/".join(parts)


def _file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_manifest(path: Path, *, org: str) -> DropinRecord:
    """解析 + 校验单条清单; 任何疑点返回 status=rejected 的记录 (不抛)。"""
    rec = DropinRecord(org=org, name=path.parent.name, source=str(path))
    try:
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            rec.reason = "清单过大"
            return rec
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            rec.reason = "清单顶层不是对象"
            return rec
    except (OSError, ValueError, UnicodeError, TypeError) as exc:
        rec.reason = "清单不可读: " + type(exc).__name__
        return rec
    rec.name = str(data.get("name") or rec.name)
    rec.kind = str(data.get("kind") or "")
    rec.version = str(data.get("version") or "")
    rec.issuer = str(data.get("issuer") or "")
    rec.required = bool(data.get("required", False))
    rec.revoked = bool(data.get("revoked", False))
    if rec.kind not in VALID_KINDS:
        rec.reason = "非法 kind: " + rec.kind
        return rec
    if not rec.name or not rec.name.replace(".", "").replace("-", "").replace("_", "").isalnum():
        rec.reason = "非法 name"
        return rec
    files = data.get("files")
    if not isinstance(files, list) or len(files) > MAX_FILES:
        rec.reason = "files 不是数组或超过上限"
        return rec
    root = path.parent
    for item in files:
        if not isinstance(item, dict):
            rec.reason = "files 元素不是对象"
            return rec
        ok, rel = _safe_rel(str(item.get("path") or ""))
        if not ok:
            rec.reason = "files.path " + rel
            return rec
        sha = str(item.get("sha256") or "").lower()
        if sha.startswith("sha256:"):
            sha = sha[7:]
        if not _SHA_RE.match(sha):
            rec.reason = "缺少或非法 sha256 固定: " + rel
            return rec
        target = root / rel
        try:
            if target.is_symlink() or not target.is_file():
                rec.reason = "文件缺失或为符号链接: " + rel
                return rec
            if target.stat().st_size > MAX_FILE_BYTES:
                rec.reason = "文件过大: " + rel
                return rec
            if _file_digest(target) != sha:
                rec.reason = "sha256 不匹配: " + rel
                return rec
        except (OSError, ValueError) as exc:
            rec.reason = "文件校验失败: " + type(exc).__name__
            return rec
        rec.files.append({"path": rel, "sha256": sha})
    rec.status = "verified"
    rec.digest = hashlib.sha256(
        json.dumps({"name": rec.name, "version": rec.version,
                    "files": rec.files}, sort_keys=True).encode()).hexdigest()
    return rec


class ManagedDropins:
    """发现 / 校验 / 装载 / 吊销组织下发的唯一入口。"""

    def __init__(self, home: Path, *, sources: Optional[List[Path]] = None) -> None:
        self.home = Path(home)
        self.sources = [Path(p) for p in (sources if sources is not None else source_dirs())]
        self.records: List[DropinRecord] = []
        self.applied = 0
        self.revoked = 0
        self.rejected = 0
        self.last_error = ""

    def _dest(self, rec: DropinRecord) -> Path:
        return self.home / "dropins" / rec.org / rec.name

    def discover(self) -> List[DropinRecord]:
        """扫描下发目录; 坏清单整条拒绝并留痕, 不掀翻扫描。"""
        self.records = []
        for src in self.sources[:4]:
            if not src.is_dir():
                continue
            # 布局: <source>/<org>/<name>/dropin.json
            for mf in sorted(src.glob(f"*/*/{MANIFEST_NAME}"))[:MAX_DROPINS]:
                try:
                    rec = parse_manifest(mf, org=mf.parent.parent.name)
                except (OSError, ValueError, TypeError, AttributeError) as exc:
                    self.last_error = type(exc).__name__
                    rec = DropinRecord(org=mf.parent.parent.name, name=mf.parent.name,
                                       source=str(mf), reason="清单解析异常")
                self.records.append(rec)
        self.rejected = sum(1 for r in self.records if r.status == "rejected")
        return list(self.records)

    def apply(self) -> Dict[str, Any]:
        """校验通过后装载到托管区; 不执行 hook、不自动批准、不联网。"""
        if not self.records:
            self.discover()
        self.applied = self.revoked = 0
        for rec in self.records:
            if rec.status == "rejected":
                continue
            dest = self._dest(rec)
            if rec.revoked:
                try:
                    if dest.is_dir():
                        shutil.rmtree(dest)
                    rec.status = "revoked"
                    self.revoked += 1
                except (OSError, ValueError) as exc:
                    rec.status = "rejected"
                    rec.reason = "吊销失败: " + type(exc).__name__
                continue
            # TOCTOU 复检: discover 校验之后、装载之前内容可能被改。
            # 逐文件重算 sha256, 漂移即整条拒绝, 不把旧证据当新证据用。
            drift = False
            for item in rec.files:
                try:
                    if _file_digest(Path(rec.source).parent / item["path"]) != item["sha256"]:
                        drift = True
                        break
                except (OSError, ValueError):
                    drift = True
                    break
            if drift:
                rec.status = "rejected"
                rec.reason = "装载前 sha256 漂移, fail-closed 拒绝"
                continue
            tmp = Path(tempfile.mkdtemp(prefix="tuan-dropin-"))
            try:
                stage = tmp / "stage"
                stage.mkdir()
                for item in rec.files:
                    rel = item["path"]
                    target = stage / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(Path(rec.source).parent / rel, target)
                (stage / MANIFEST_NAME).write_text(
                    json.dumps({"name": rec.name, "version": rec.version,
                                "kind": rec.kind, "issuer": rec.issuer,
                                "required": rec.required, "digest": rec.digest},
                               ensure_ascii=False), encoding="utf-8")
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.copytree(stage, dest)
                rec.status = "applied"
                self.applied += 1
            except (OSError, ValueError, TypeError) as exc:
                rec.status = "rejected"
                rec.reason = "装载失败: " + type(exc).__name__
                self.last_error = rec.reason
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        self.rejected = sum(1 for r in self.records if r.status == "rejected")
        return {"ok": self.rejected == 0, "applied": self.applied,
                "revoked": self.revoked, "rejected": self.rejected,
                "records": [r.to_dict() for r in self.records]}

    def status(self) -> Dict[str, Any]:
        if not self.records:
            self.discover()
        return {"sources": [str(p) for p in self.sources],
                "home": str(self.home), "dropins": len(self.records),
                "applied": self.applied, "revoked": self.revoked,
                "rejected": self.rejected, "last_error": self.last_error,
                "locked": [r.name for r in self.records if r.required],
                "auto_approve": False, "install_hook": "never_executed",
                "network": False,
                "records": [r.to_dict() for r in self.records]}


def dropin_lines(home: Optional[Path] = None) -> List[str]:
    """doctor --compact 附加行 (纯文本无 ANSI)。"""
    try:
        from ..config.loader import home_dir
        h = Path(home) if home is not None else Path(home_dir())
        st = ManagedDropins(h).status()
        return [f"managed dropins: sources={len(st['sources'])} | "
                f"discovered={st['dropins']} | rejected={st['rejected']} | "
                f"locked={len(st['locked'])} | auto_approve=false"]
    except (OSError, ValueError, TypeError, AttributeError, ImportError) as exc:
        return [f"managed dropins: UNKNOWN ({type(exc).__name__}, 按不下发处理)"]


__all__ = ["ManagedDropins", "DropinRecord", "parse_manifest", "source_dirs",
           "dropin_lines"]
