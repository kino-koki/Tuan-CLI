"""插件市场通道 (B7 ``plugin_marketplace`` / ``plugin_sha256_pin`` /
``plugin_owner_wildcard`` 真补齐)。

旧态: ``ecosystem/registry.py`` 只有两个**硬编码**远程仓库的 skill/craft
清单与 git/zip 安装回退; 没有 marketplace 概念、没有 sha256 内容固定、
没有 strictKnownMarketplaces / blockedMarketplaces 的 owner 通配策略。

本模块补三层:

1. **策略层** ``MarketplacePolicy``: ``blocked`` 优先于 ``strict_known``;
   ``owner/*`` 通配按 owner 段精确匹配 (v2.1.223+ 语义), 未知来源在 strict
   非空时一律拒绝 (fail-closed)。非法 pattern 显式报错, 不静默当通配。
2. **发现层** ``MarketplaceClient.discover()``: 从 marketplace 的
   ``registry.json`` 拉条目 (可注入 fetcher 便于离线测试), 通过策略过滤后
   产出 ``MarketplaceEntry``; 拉不到如实 ``degraded``, 不伪造条目。
3. **安装层** ``verify_archive_sha`` + ``extract_pinned_archive`` +
   ``MarketplaceClient.install()/update()``: HTTPS zip 字节先过 sha256 内容
   固定再解压, zip-slip / 超大包 / 无 pin 一律拒绝; 解压结果落到 plugins 目录
   并记 ``.pinned.json`` (source/version/digest), 不执行任何 install hook。
   更新走同一条固定路径并对比 digest, 一致返回 ``up_to_date``。

设计纪律: 不新开出网侧门 (传输仍由 urllib / 既有 registry 负责, 本模块的
fetcher 是注入点); 不自动批准 (与 B4 完整性索引的口径一致); 失败只留结构化
原因, 不反噬主流程。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_EXTRACTED_BYTES = 128 * 1024 * 1024
MAX_ENTRIES = 512
_OWNER_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class MarketplaceError(Exception):
    """市场策略/固定校验的结构化错误 (调用方据此给可操作提示)。"""


# ---------------------------------------------------------------- 策略 / 通配
def owner_wildcard_match(pattern: str, source: str) -> bool:
    """``owner/*`` 匹配 owner 段; ``*`` 全匹配; 其余按精确 source 匹配。

    ``source`` 形如 ``owner/repo``。pattern 非法一律抛 MarketplaceError,
    绝不把拼写错的策略当成「没命中」而悄悄放行。
    """
    p = str(pattern or "").strip()
    s = str(source or "").strip()
    if not p:
        raise MarketplaceError("空的 marketplace 策略 pattern")
    if p == "*":
        return True
    if p.endswith("/*"):
        owner = p[:-2]
        if not owner or "/" in owner or "*" in owner:
            raise MarketplaceError("非法 owner 通配: " + p)
        return s.split("/", 1)[0] == owner if "/" in s else False
    if "*" in p:
        raise MarketplaceError("仅支持 owner/* 或 *, 不支持任意位置通配: " + p)
    if "/" not in p and s:
        # 只给 owner 时按 owner 前缀匹配 (与 owner/* 等价的简写)
        return s.split("/", 1)[0] == p
    return p == s


@dataclass
class MarketplacePolicy:
    """strictKnownMarketplaces / blockedMarketplaces 的本地等价策略。"""

    strict_known: List[str] = field(default_factory=list)
    blocked: List[str] = field(default_factory=list)

    @classmethod
    def from_config(cls, config: Any) -> "MarketplacePolicy":
        try:
            strict = config.get("plugins.strictKnownMarketplaces", []) or []
            blocked = config.get("plugins.blockedMarketplaces", []) or []
        except (AttributeError, TypeError, ValueError, KeyError):
            strict, blocked = [], []
        return cls(strict_known=[str(x) for x in strict],
                   blocked=[str(x) for x in blocked])

    def _matches(self, patterns: List[str], source: str) -> Tuple[bool, str]:
        for p in patterns:
            try:
                if owner_wildcard_match(p, source):
                    return True, p
            except MarketplaceError as exc:
                return True, "invalid_pattern:" + str(exc)   # 坏策略 fail-closed
        return False, ""

    def check(self, source: str) -> Dict[str, Any]:
        s = str(source or "").strip()
        if not s or not _OWNER_RE.match(s):
            return {"allowed": False, "reason": "invalid_source",
                    "source": s, "matched": ""}
        hit, pat = self._matches(self.blocked, s)
        if hit:
            return {"allowed": False,
                    "reason": ("invalid_policy" if pat.startswith("invalid_pattern:")
                               else "blocked_marketplace"),
                    "source": s, "matched": pat}
        if self.strict_known:
            hit, pat = self._matches(self.strict_known, s)
            if pat.startswith("invalid_pattern:"):
                return {"allowed": False, "reason": "invalid_policy",
                        "source": s, "matched": pat}
            if not hit:
                return {"allowed": False, "reason": "not_in_strict_known",
                        "source": s, "matched": ""}
        return {"allowed": True, "reason": "allowed", "source": s,
                "matched": ""}

    def status(self) -> Dict[str, Any]:
        return {"strict_known": list(self.strict_known),
                "blocked": list(self.blocked),
                "wildcards_supported": "owner/*",
                "network": False}


# ---------------------------------------------------------------- 条目 / 发现
@dataclass
class MarketplaceEntry:
    name: str
    source: str                 # owner/repo
    version: str = "0.1.0"
    description: str = ""
    path: str = ""              # 仓库内相对路径
    sha256: str = ""            # 内容固定 (v2.1.224+)
    url: str = ""               # HTTPS zip archive URL

    @classmethod
    def from_dict(cls, d: Dict[str, Any], *, source: str = "") -> "MarketplaceEntry":
        src = str(d.get("source") or source or "")
        sha = str(d.get("sha256") or d.get("sha") or "")
        if sha.startswith("sha256:"):
            sha = sha[7:]
        return cls(name=str(d.get("name") or ""),
                   source=src,
                   version=str(d.get("version") or "0.1.0"),
                   description=str(d.get("description") or ""),
                   path=str(d.get("path") or ""),
                   sha256=sha.lower(),
                   url=str(d.get("url") or ""))

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "source": self.source,
                "version": self.version, "description": self.description,
                "path": self.path, "sha256": self.sha256, "url": self.url}


def _archive_url(entry: MarketplaceEntry) -> str:
    if entry.url:
        return entry.url
    return f"https://github.com/{entry.source}/archive/refs/heads/main.zip"


# ---------------------------------------------------------------- sha256 固定
def verify_archive_sha(zip_bytes: bytes, expected: str) -> str:
    """校验 HTTPS zip 字节的 sha256 固定; 无 pin / 坏 pin / 超大包一律拒绝。"""
    exp = str(expected or "").strip().lower()
    if exp.startswith("sha256:"):
        exp = exp[7:]
    if not _SHA_RE.match(exp):
        raise MarketplaceError("缺少或非法 sha256 固定 (plugin_sha256_pin 要求显式 pin)")
    if not isinstance(zip_bytes, (bytes, bytearray)) or not zip_bytes:
        raise MarketplaceError("空归档")
    if len(zip_bytes) > MAX_ARCHIVE_BYTES:
        raise MarketplaceError("归档超过大小上限")
    got = hashlib.sha256(bytes(zip_bytes)).hexdigest()
    if got != exp:
        raise MarketplaceError(f"sha256 不匹配: 期望 {exp[:12]}… 实得 {got[:12]}…")
    return got


def extract_pinned_archive(zip_bytes: bytes, expected: str,
                           dest: Path, *, subpath: str = "") -> Dict[str, Any]:
    """校验固定后安全解压 (zip-slip 防护 + 总量上限), 返回结构化结果。

    ``subpath`` 可指定只取仓库内某个子目录 (marketplace 条目 path);
    不指定时取 zip 的唯一顶层目录内容。已存在 dest 时原子替换。
    """
    digest = verify_archive_sha(zip_bytes, expected)
    dest = Path(dest)
    tmp = Path(tempfile.mkdtemp(prefix="tuan-marketplace-"))
    try:
        zp = tmp / "archive.zip"
        zp.write_bytes(bytes(zip_bytes))
        total = 0
        with zipfile.ZipFile(zp) as zf:
            members = zf.infolist()[:MAX_ENTRIES]
            if not members:
                raise MarketplaceError("空 zip 归档")
            for m in members:
                name = str(m.filename or "").replace("\\", "/")
                parts = [p for p in name.split("/") if p]
                if name.startswith("/") or ".." in parts or ":" in name.split("/")[0]:
                    raise MarketplaceError("zip-slip: 非法成员路径 " + name[:80])
                total += int(m.file_size or 0)
                if total > MAX_EXTRACTED_BYTES:
                    raise MarketplaceError("解压总量超过上限")
                target = (tmp / "out" / name).resolve()
                if not str(target).startswith(str((tmp / "out").resolve())):
                    raise MarketplaceError("zip-slip: 越界目标")
            zf.extractall(tmp / "out", members=members)
        out = tmp / "out"
        tops = [d for d in out.iterdir() if d.is_dir()]
        if len(tops) != 1:
            raise MarketplaceError("zip 顶层目录不唯一")
        src = tops[0] / subpath if subpath else tops[0]
        if not src.is_dir():
            raise MarketplaceError("指定子目录不存在: " + str(subpath))
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        return {"ok": True, "digest": digest, "path": str(dest),
                "files": sum(1 for _ in dest.rglob("*") if _.is_file())}
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError) as exc:
        raise MarketplaceError("归档解压失败: " + type(exc).__name__) from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 客户端
Fetcher = Callable[[str], Optional[bytes]]


class MarketplaceClient:
    """发现 / 安装 / 更新通道 (零额外执行链, 注入 fetcher)。"""

    def __init__(self, plugins_dir: Path, *, policy: Optional[MarketplacePolicy] = None,
                 fetcher: Optional[Fetcher] = None) -> None:
        self.plugins_dir = Path(plugins_dir)
        self.policy = policy or MarketplacePolicy()
        self._fetcher = fetcher or _default_fetcher
        self.discoveries = 0
        self.installs = 0
        self.rejected = 0
        self.last_error = ""

    def discover(self, registry_url: str, *, source: str = "") -> Dict[str, Any]:
        """拉 marketplace 清单; 策略过滤后产出条目, 离线如实 degraded。"""
        self.discoveries += 1
        verdict = self.policy.check(source or _source_of_url(registry_url))
        if not verdict["allowed"]:
            self.rejected += 1
            return {"ok": False, "status": verdict["reason"],
                    "entries": [], "policy": verdict, "degraded": False}
        try:
            raw = self._fetcher(registry_url)
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            self.last_error = type(exc).__name__
            return {"ok": True, "status": "degraded", "entries": [],
                    "policy": verdict, "degraded": True}
        if raw is None:
            return {"ok": True, "status": "degraded", "entries": [],
                    "policy": verdict, "degraded": True}
        try:
            data = json.loads(bytes(raw).decode("utf-8", "replace"))
            items = data.get("plugins", data.get("entries", [])) if isinstance(data, dict) else data
            if not isinstance(items, list):
                raise ValueError("清单不是数组")
        except (ValueError, TypeError, AttributeError, UnicodeError) as exc:
            self.last_error = type(exc).__name__
            return {"ok": False, "status": "bad_registry", "entries": [],
                    "policy": verdict, "degraded": False}
        entries: List[MarketplaceEntry] = []
        for d in items[:MAX_ENTRIES]:
            if not isinstance(d, dict):
                continue
            e = MarketplaceEntry.from_dict(d, source=verdict["source"])
            v = self.policy.check(e.source)
            if v["allowed"] and e.name:
                entries.append(e)
        return {"ok": True, "status": "ok", "entries": [e.to_dict() for e in entries],
                "policy": verdict, "degraded": False}

    def install(self, entry: MarketplaceEntry) -> Dict[str, Any]:
        """HTTPS zip + sha256 固定安装; 任何失败都不落盘、不执行 hook。"""
        v = self.policy.check(entry.source)
        if not v["allowed"]:
            self.rejected += 1
            return {"ok": False, "status": v["reason"], "name": entry.name}
        if not entry.name or not entry.sha256:
            self.rejected += 1
            return {"ok": False, "status": "missing_sha256_pin", "name": entry.name}
        try:
            raw = self._fetcher(_archive_url(entry))
            if raw is None:
                return {"ok": False, "status": "fetch_failed", "name": entry.name}
            res = extract_pinned_archive(bytes(raw), entry.sha256,
                                         self.plugins_dir / entry.name,
                                         subpath=entry.path)
        except MarketplaceError as exc:
            self.rejected += 1
            self.last_error = str(exc)
            return {"ok": False, "status": "pin_or_archive_rejected",
                    "name": entry.name, "reason": str(exc)}
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            self.last_error = type(exc).__name__
            return {"ok": False, "status": "fetch_failed", "name": entry.name}
        pin = {"source": entry.source, "version": entry.version,
               "sha256": res["digest"], "installed_at": time.time(),
               "url": _archive_url(entry)}
        (self.plugins_dir / entry.name / ".pinned.json").write_text(
            json.dumps(pin, ensure_ascii=False), encoding="utf-8")
        self.installs += 1
        return {"ok": True, "status": "installed", "name": entry.name, **res,
                "pin": pin}

    def update(self, entry: MarketplaceEntry) -> Dict[str, Any]:
        """更新走同一固定路径; digest 一致如实 up_to_date, 不假装更新。"""
        pin_file = self.plugins_dir / entry.name / ".pinned.json"
        if pin_file.is_file():
            try:
                old = json.loads(pin_file.read_text(encoding="utf-8"))
                if (old.get("sha256") == entry.sha256.lower()
                        and old.get("version") == entry.version):
                    return {"ok": True, "status": "up_to_date", "name": entry.name,
                            "sha256": entry.sha256}
            except (OSError, ValueError, TypeError, AttributeError):
                pass   # 坏 pin 不当成"已是最新", 走重装
        return self.install(entry)

    def status(self) -> Dict[str, Any]:
        pins = []
        if self.plugins_dir.is_dir():
            for f in sorted(self.plugins_dir.glob("*/.pinned.json")):
                try:
                    pins.append({"name": f.parent.name,
                                 **json.loads(f.read_text(encoding="utf-8"))})
                except (OSError, ValueError, TypeError):
                    continue
        return {"plugins_dir": str(self.plugins_dir), "policy": self.policy.status(),
                "discoveries": self.discoveries, "installs": self.installs,
                "rejected": self.rejected, "last_error": self.last_error,
                "pinned": pins,
                "install_hook": "never_executed", "auto_approve": False}


def _source_of_url(url: str) -> str:
    m = re.search(r"github\.com/([^/]+/[^/]+)", str(url or ""))
    return m.group(1).removesuffix(".git") if m else ""


def _default_fetcher(url: str) -> Optional[bytes]:
    """默认 HTTPS 取字节; 复用既有 urllib 通道, 不另起网络栈。"""
    import urllib.request
    from ..version import __version__
    if not str(url).startswith("https://"):
        raise MarketplaceError("仅允许 HTTPS 市场地址")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"tuan-cli/{__version__}"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read(MAX_ARCHIVE_BYTES + 1)
    except (OSError, ValueError, TypeError) as exc:
        log.debug("MarketplaceClient: HTTPS 读取失败已降级: %s", type(exc).__name__)
        return None


__all__ = ["MarketplaceError", "MarketplacePolicy", "MarketplaceEntry",
           "MarketplaceClient", "owner_wildcard_match", "verify_archive_sha",
           "extract_pinned_archive"]
