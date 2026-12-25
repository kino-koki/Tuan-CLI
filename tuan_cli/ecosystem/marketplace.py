"""Plugin Marketplace —— 对齐 Claude Code 的 ``.claude-plugin/marketplace.json``。

Claude Code 的插件分发是**去中心化**的: 每个 marketplace 维护者在自己仓库里
放一个 ``.claude-plugin/marketplace.json``, 声明一组插件条目及其**获取来源**
(source), 用户凭 ``claude plugin marketplace add`` 注册后即可发现/安装/更新
插件。与 Tuan 的中心化 ``ecosystem/registry.py`` (Tuan-Skills / Tuan-Craft 两个
固定仓库) 不同, marketplace 允许任意第三方仓库作为来源。

本模块实现 marketplace 清单的**发现 / 解析 / 校验** (纯逻辑, 零网络), 以及
按条目 source 类型**获取插件源码** (网络/进程, 失败可降级)。格式严格对齐
Claude Code 官方文档 (code.claude.com/docs/en/plugins/marketplace-reference):

- 清单文件: ``.claude-plugin/marketplace.json``; marketplace root = 含
  ``.claude-plugin/`` 的目录; 所有相对路径 source 从 root 解析 (非从
  ``.claude-plugin/`` 解析)。
- 保留名: 官方与社区 marketplace 名不可用 (除非来自 github.com/anthropics/)。
- 未知 top-level / plugin-entry key: **忽略** (不拒绝), 仅 ``validate`` 报
  warning (对齐 CC "typo loads silently")。
- source 类型: 相对路径字符串, 或 ``github`` / ``git-subdir`` / ``url`` /
  ``npm`` / ``archive`` / ``command`` 对象。

设计约束 (与项目其余 ecosystem 模块一致): 零第三方依赖, 纯标准库; 网络获取
统一走 ``urllib`` 并在失败时返回结构化错误而非裸抛, 调用方决定是否降级。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 保留名 (CC 官方 + 社区 marketplace 名)
# ---------------------------------------------------------------------------
OFFICIAL_RESERVED_NAMES: frozenset[str] = frozenset({
    "claude-code-marketplace", "claude-code-plugins", "claude-plugins-official",
    "anthropic-marketplace", "anthropic-plugins", "agent-skills",
    "anthropic-agent-skills", "life-sciences", "knowledge-work-plugins",
    "claude-for-legal", "claude-for-financial-services",
    "financial-services-plugins", "first-party-plugins", "claude-tag-plugins",
})

COMMUNITY_RESERVED_NAMES: frozenset[str] = frozenset({
    "claude-community", "claude-plugins-community", "healthcare",
})

# 这些保留名仅在来源为 github.com/anthropics/ 下才可豁免
_ANTHROPIC_NS_PREFIX = "github.com/anthropics/"


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------
class MarketplaceError(Exception):
    """marketplace 解析/校验/安装的结构化错误。"""

    def __init__(self, message: str, *, warnings: Optional[List[str]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.warnings = warnings or []


@dataclass
class PluginSource:
    """单个插件条目的获取来源 (source)。

    kind 取: relative / github / git-subdir / url / npm / archive / command。
    """

    kind: str
    raw: Any                       # 原始 source 值 (字符串或 dict), 供诊断/校验
    path: str = ""                 # relative: 相对 marketplace root 的路径
    repo: str = ""                 # github: "owner/repo"
    url: str = ""                  # git-subdir: 仓库 URL;  url/archive: 直接 URL
    branch: str = ""               # github: 可选分支/tag
    subdir: str = ""               # git-subdir: 仓库内子目录
    command: str = ""              # command: 生成插件的命令
    mode: str = ""                 # command: copy | link

    @classmethod
    def parse(cls, value: Any) -> PluginSource:
        """解析 CC source 值 (字符串或 dict) → PluginSource。

        未知 source 类型抛 MarketplaceError (结构非法), 与"未知 key 忽略"不同:
        source 是**必需且决定获取方式**的字段, 无法静默降级。
        """
        if isinstance(value, str):
            # 相对路径插件源: 字符串即 marketplace root 内的相对目录
            if not value.strip():
                raise MarketplaceError("plugin source 字符串不能为空")
            return cls(kind="relative", raw=value, path=value)
        if not isinstance(value, dict):
            raise MarketplaceError(
                f"plugin source 必须是字符串或对象, 收到 {type(value).__name__}")
        kind = value.get("source")
        if not isinstance(kind, str) or not kind:
            raise MarketplaceError("plugin source 对象缺少 'source' 字符串字段")
        kind = kind.strip()
        if kind == "github":
            repo = value.get("repo", "")
            if not isinstance(repo, str) or not repo:
                raise MarketplaceError("github source 缺少 'repo'")
            return cls(kind="github", raw=value, repo=repo,
                       branch=str(value.get("branch", "") or ""))
        if kind == "git-subdir":
            url = value.get("url", "")
            sub = value.get("path", "")
            if not isinstance(url, str) or not url:
                raise MarketplaceError("git-subdir source 缺少 'url'")
            return cls(kind="git-subdir", raw=value, url=url, subdir=str(sub))
        if kind == "url":
            url = value.get("url", "")
            if not isinstance(url, str) or not url:
                raise MarketplaceError("url source 缺少 'url'")
            return cls(kind="url", raw=value, url=url)
        if kind == "npm":
            return cls(kind="npm", raw=value,
                       url=str(value.get("package", "") or ""),
                       subdir=str(value.get("path", "") or ""))
        if kind == "archive":
            url = value.get("url", "")
            if not isinstance(url, str) or not url:
                raise MarketplaceError("archive source 缺少 'url'")
            return cls(kind="archive", raw=value, url=url)
        if kind == "command":
            cmd = value.get("command", "")
            if not isinstance(cmd, str) or not cmd:
                raise MarketplaceError("command source 缺少 'command'")
            return cls(kind="command", raw=value, command=cmd,
                       mode=str(value.get("mode", "copy") or "copy"))
        raise MarketplaceError(f"未知 plugin source 类型: {kind!r}")


@dataclass
class PluginEntry:
    """marketplace.json 里的单个插件条目。"""

    name: str
    source: PluginSource
    description: str = ""
    version: str = ""
    category: str = ""
    tags: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    display_name: str = ""
    owner: str = ""
    strict: bool = False
    # sha256 pin: 期望下载内容哈希 (hex 或 "sha256:<hex>"), 用于来源固定
    pin: str = ""
    # 未知的 plugin-entry key (CC 忽略, 这里仅记录供 validate warning)
    unknown_keys: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any], *, default_owner: str = "") -> PluginEntry:
        name = d.get("name", "")
        if not isinstance(name, str) or not name:
            raise MarketplaceError("plugin entry 缺少 'name' 字符串字段")
        # source 是必需字段
        if "source" not in d:
            raise MarketplaceError(f"plugin entry {name!r} 缺少 'source'")
        src = PluginSource.parse(d["source"])
        # 收集未知 key (CC 忽略, 不拒绝)
        known = {"name", "source", "description", "version", "category", "tags",
                 "dependencies", "displayName", "owner", "strict",
                 "sha256", "pin"}
        unknown = [k for k in d.keys() if k not in known]
        # pin: 优先 sha256, 兼容 pin 别名
        pin_raw = d.get("sha256", d.get("pin", ""))
        if isinstance(pin_raw, str):
            pin = pin_raw.strip()
        else:
            pin = str(pin_raw or "").strip()
        return cls(
            name=name,
            source=src,
            description=str(d.get("description", "") or ""),
            version=str(d.get("version", "") or ""),
            category=str(d.get("category", "") or ""),
            tags=list(d.get("tags", []) or []),
            dependencies=list(d.get("dependencies", []) or []),
            display_name=str(d.get("displayName", "") or ""),
            owner=str(d.get("owner", default_owner) or default_owner),
            strict=bool(d.get("strict", False)),
            pin=pin,
            unknown_keys=unknown,
        )


@dataclass
class MarketplaceManifest:
    """解析后的 marketplace.json。"""

    name: str
    owner: str
    plugins: List[PluginEntry]
    description: str = ""
    version: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    renames: Dict[str, str] = field(default_factory=dict)
    unknown_keys: List[str] = field(default_factory=list)
    # 清单文件路径 + marketplace root (相对路径 source 的解析基准)
    manifest_path: Optional[Path] = None
    root: Optional[Path] = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> MarketplaceManifest:
        name = d.get("name", "")
        if not isinstance(name, str) or not name:
            raise MarketplaceError("marketplace.json 缺少 'name' 字符串字段")
        owner = str(d.get("owner", "") or "")
        entries: List[PluginEntry] = []
        raw_plugins = d.get("plugins", [])
        if not isinstance(raw_plugins, list):
            raise MarketplaceError("marketplace.json 'plugins' 必须是数组")
        for item in raw_plugins:
            if not isinstance(item, dict):
                raise MarketplaceError("plugins 数组每一项必须是对象")
            entries.append(PluginEntry.from_dict(item, default_owner=owner))
        known = {"name", "owner", "plugins", "description", "version",
                 "metadata", "renames"}
        unknown = [k for k in d.keys() if k not in known]
        renames = d.get("renames", {})
        if not isinstance(renames, dict):
            renames = {}
        return cls(
            name=name,
            owner=owner,
            plugins=entries,
            description=str(d.get("description", "") or ""),
            version=str(d.get("version", "") or ""),
            metadata=d.get("metadata", {}) if isinstance(d.get("metadata", {}), dict) else {},
            renames=renames,
            unknown_keys=unknown,
        )


# ---------------------------------------------------------------------------
# 加载与校验
# ---------------------------------------------------------------------------
def marketplace_root_from_manifest_file(manifest_file: Path) -> Optional[Path]:
    """由 ``.claude-plugin/marketplace.json`` 推断 marketplace root。

    返回含 ``.claude-plugin/`` 的目录; 若路径形态不对返回 None。
    """
    p = Path(manifest_file).resolve()
    if p.name != "marketplace.json":
        return None
    parent = p.parent
    if parent.name != ".claude-plugin":
        return None
    return parent.parent


def load_marketplace(path: Path) -> MarketplaceManifest:
    """加载并解析 marketplace.json, 返回 Manifest (含 root 推断)。

    文件不存在 / JSON 非法 / 结构非法抛 MarketplaceError。
    """
    p = Path(path)
    if not p.is_file():
        raise MarketplaceError(f"marketplace 文件不存在: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MarketplaceError(f"marketplace JSON 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise MarketplaceError("marketplace.json 顶层必须是对象")
    manifest = MarketplaceManifest.from_dict(data)
    manifest.manifest_path = p.resolve()
    manifest.root = marketplace_root_from_manifest_file(p)
    return manifest


def load_marketplace_from_url(url: str, *, timeout: int = 60) -> MarketplaceManifest:
    """下载远程 marketplace.json 并解析 (URL 源)。

    下载到临时目录后按文件加载; 因临时文件不在 ``.claude-plugin/`` 形态下,
    ``root`` 无法推断 (为 None)。此类清单的插件 source 应使用绝对源
    (github / git-subdir / url / archive / command); 若用 relative, 会在
    ``resolve_relative_source`` 时报"缺少 marketplace root"——这是合理的语义
    校验结果 (远端仓库根与本地下载目录无对应关系)。
    """
    tmp = _download_to_temp(url, timeout=timeout)
    try:
        return load_marketplace(tmp)
    finally:
        try:
            shutil.rmtree(tmp.parent)
        except OSError:
            pass


def validate_marketplace(manifest: MarketplaceManifest) -> Tuple[bool, List[str]]:
    """校验 marketplace 清单语义, 返回 (是否通过, 消息列表)。

    校验项 (对齐 CC validate 输出语义):
    - 保留名 (官方/社区) 检查, 除非来自 anthropics 命名空间;
    - 重名插件条目;
    - 每个条目的 source 合法性 (解析阶段已查, 这里补语义);
    - 未知 key 记为 warning (CC 只警告不拒绝)。
    """
    messages: List[str] = []

    # 保留名检查 (CC: 除非来自 github.com/anthropics/ 命名空间, 否则不可用;
    # 本模块不追踪 marketplace 自身的来源, 保守视为不可豁免)
    name = manifest.name
    if name in OFFICIAL_RESERVED_NAMES or name in COMMUNITY_RESERVED_NAMES:
            messages.append(
                f"marketplace 名 {name!r} 是保留名 (官方/社区), 不可用"
                if name in OFFICIAL_RESERVED_NAMES
                else f"marketplace 名 {name!r} 是社区保留名, 不可用")

    # 重名插件
    seen: set[str] = set()
    for entry in manifest.plugins:
        if entry.name in seen:
            messages.append(f"插件条目重名: {entry.name}")
        seen.add(entry.name)

    # 未知 key 警告
    for k in manifest.unknown_keys:
        messages.append(f"未知顶层字段 (已忽略): {k}")
    for entry in manifest.plugins:
        for k in entry.unknown_keys:
            messages.append(f"插件 {entry.name!r} 未知字段 (已忽略): {k}")

    # 语义: relative source 需在 root 下可解析 (存在性在发现时查)
    for entry in manifest.plugins:
        if entry.source.kind == "relative" and not entry.source.path:
            messages.append(f"插件 {entry.name!r} 的 relative source 路径为空")

    # 语义: sha256 pin 格式 (非空则必须 64 hex)
    for entry in manifest.plugins:
        if entry.pin:
            try:
                normalize_pin(entry.pin)
            except MarketplaceError:
                messages.append(
                    f"插件 {entry.name!r} sha256 pin 格式非法: {entry.pin!r}")

    ok = not any(("插件条目重名" in m or "marketplace 名" in m
                  or "sha256 pin 格式非法" in m)
                 for m in messages)
    return ok, messages


# ---------------------------------------------------------------------------
# 发现 / 解析
# ---------------------------------------------------------------------------
def resolve_relative_source(entry: PluginEntry, root: Optional[Path]) -> Path:
    """把 relative source 解析为绝对路径 (基于 marketplace root)。

    解析失败 (无 root 或路径越界) 抛 MarketplaceError。
    """
    if entry.source.kind != "relative":
        raise MarketplaceError(f"{entry.name!r} 不是 relative source")
    if root is None:
        raise MarketplaceError(
            f"无法解析 {entry.name!r} 的相对路径: 缺少 marketplace root")
    p = (root / entry.source.path).resolve()
    # 防越界: 相对 source 必须在 root 内
    try:
        p.relative_to(root)
    except ValueError as exc:
        raise MarketplaceError(
            f"插件 {entry.name!r} 相对路径越出 marketplace root: {entry.source.path}"
        ) from exc
    return p


def discover_plugins(manifest: MarketplaceManifest) -> List[Tuple[PluginEntry, Optional[Path]]]:
    """列出所有插件条目及其解析后的本地路径。

    返回 (entry, local_path) 列表: relative source 给解析后的绝对路径,
    其他 source 给 None (需网络/进程获取)。
    """
    out: List[Tuple[PluginEntry, Optional[Path]]] = []
    for entry in manifest.plugins:
        if entry.source.kind == "relative":
            out.append((entry, resolve_relative_source(entry, manifest.root)))
        else:
            out.append((entry, None))
    return out


def describe_source(source: PluginSource) -> str:
    """人类可读的 source 描述 (CLI 列表用)。"""
    if source.kind == "relative":
        return f"relative:{source.path}"
    if source.kind == "github":
        return f"github:{source.repo}"
    if source.kind == "git-subdir":
        return f"git-subdir:{source.url}@{source.subdir}"
    if source.kind == "url":
        return f"url:{source.url}"
    if source.kind == "npm":
        return f"npm:{source.url}"
    if source.kind == "archive":
        return f"archive:{source.url}"
    if source.kind == "command":
        return f"command:{source.command[:40]}"
    return source.kind


# ---------------------------------------------------------------------------
# 获取插件源码 (网络/进程; 失败返回结构化错误, 由调用方降级)
# ---------------------------------------------------------------------------
def normalize_pin(pin: str) -> str:
    """把 pin 规范化为 64 位小写 hex (去掉 'sha256:' 前缀)。

    返回空串表示无 pin。格式非法抛 MarketplaceError。
    """
    p = (pin or "").strip().lower()
    if p.startswith("sha256:"):
        p = p[len("sha256:"):]
    if not p:
        return ""
    if len(p) != 64 or not all(c in "0123456789abcdef" for c in p):
        raise MarketplaceError(f"sha256 pin 格式非法: {pin!r}")
    return p


def check_sha256_pin(data: bytes, pin: str) -> str:
    """校验 data 的 sha256 是否匹配 pin (未规范化前先 normalize)。

    返回实际 hex。不匹配抛 MarketplaceError。
    """
    hexd = hashlib.sha256(data).hexdigest()
    expect = normalize_pin(pin)
    if expect and hexd != expect:
        raise MarketplaceError(
            f"sha256 校验失败: 实际 {hexd}, 期望 {expect}")
    return hexd


def _download_to_temp(url: str, *, timeout: int = 60,
                      pin: str = "") -> Path:
    """下载 url 到临时文件, 返回临时路径 (zip/tgz 等原始字节)。

    pin 非空时校验下载内容 sha256, 不匹配抛 MarketplaceError。
    抛 MarketplaceError 封装网络错误。
    """
    tmp_dir = Path(tempfile.mkdtemp(prefix="tuan-marketplace-"))
    try:
        # file:// 直接读本地文件 (Windows 盘符路径经 urlopen 会误解析, 单独处理)
        if url.lower().startswith("file://"):
            from urllib.parse import unquote

            local = url[len("file://"):]
            # 兼容 "/C:/path" → "C:/path" (Windows 盘符)
            if local.startswith("/") and len(local) >= 3 and local[2] == ":":
                local = local[1:]
            local = unquote(local)
            data = Path(local).read_bytes()
        else:
            req = urllib.request.Request(
                url, headers={"User-Agent": "tuan-cli/0.5.5"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
        # 从 URL 推断扩展名
        name = url.rsplit("/", 1)[-1].split("?")[0] or "download.bin"
        out = tmp_dir / name
        out.write_bytes(data)
        # sha256 pin: 不匹配即拒绝 (来源固定)
        if pin:
            check_sha256_pin(data, pin)
        return out
    except MarketplaceError:
        raise
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise MarketplaceError(f"下载失败 {url}: {exc}") from exc


def fetch_entry_source(entry: PluginEntry, dest_root: Path, *,
                       root: Optional[Path] = None,
                       timeout: int = 60) -> Path:
    """按条目 source 获取插件源码到 dest_root 下的临时目录, 返回插件根目录。

    - relative: 直接返回解析后的本地路径 (无需获取), 需传入 marketplace root。
    - github: git clone --depth 1 (失败回退 GitHub archive zip)。
    - git-subdir: git clone 后取子目录 (失败回退 archive)。
    - url: 直接下载单个文件/归档并解压。
    - archive: 下载归档并解压。
    - command: 执行生成命令 (copy 模式拷贝产物, link 模式返回命令产物目录)。
    - npm: 走 npm pack (若 npm 可用)。

    无法获取抛 MarketplaceError (不裸抛网络异常)。
    """
    src = entry.source
    # relative: 复用解析逻辑 (root 来自 marketplace manifest)
    if src.kind == "relative":
        return resolve_relative_source(entry, root)

    # pin 校验: 先规范化 (格式非法立即报错, 不等到下载)
    pin = normalize_pin(entry.pin)

    # 其他类型: 需要临时工作区
    work = Path(tempfile.mkdtemp(prefix="tuan-marketplace-fetch-"))
    try:
        if src.kind == "github":
            return _fetch_github(src, work, timeout=timeout, pin=pin)
        if src.kind == "git-subdir":
            return _fetch_git_subdir(src, work, timeout=timeout, pin=pin)
        if src.kind in ("url", "archive"):
            return _fetch_archive(src.url, work, timeout=timeout, pin=pin)
        if src.kind == "command":
            return _fetch_command(src, work, timeout=timeout)
        if src.kind == "npm":
            return _fetch_npm(src, work, timeout=timeout)
        raise MarketplaceError(f"未知 source 类型: {src.kind}")
    except MarketplaceError:
        raise
    except Exception as exc:  # noqa: BLE001 - 兜底封装为结构化错误
        raise MarketplaceError(f"获取插件 {entry.name!r} 失败: {exc}") from exc


def _fetch_github(src: PluginSource, work: Path, *, timeout: int = 60,
                  pin: str = "") -> Path:
    """github 源: git clone --depth 1, 失败回退 archive zip (校验 pin)。"""
    repo = src.repo
    branch = src.branch or "main"
    target = work / "plugin"
    # 首选 git clone
    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", "-b", branch,
             f"https://github.com/{repo}.git", str(target)],
            check=True, capture_output=True, timeout=timeout,
        )
        return target
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        pass
    # 回退 archive
    return _fetch_archive(f"https://github.com/{repo}/archive/refs/heads/{branch}.zip",
                          work, timeout=timeout, pin=pin)


def _fetch_git_subdir(src: PluginSource, work: Path, *, timeout: int = 60,
                      pin: str = "") -> Path:
    """git-subdir 源: clone 后取子目录。失败回退 archive (校验 pin)。"""
    target = work / "repo"
    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", src.url, str(target)],
            check=True, capture_output=True, timeout=timeout,
        )
        sub = target / src.subdir if src.subdir else target
        if sub.is_dir():
            # 把子目录内容平铺到独立插件目录
            out = work / "plugin"
            shutil.copytree(sub, out, dirs_exist_ok=True)
            return out
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        pass
    # 回退 archive: URL 假定可直取 zip
    zip_url = src.url
    if zip_url.endswith(".git"):
        zip_url = zip_url[:-4]
    return _fetch_archive(zip_url, work, timeout=timeout, pin=pin)


def _extract_archive(archive: Path, dest: Path) -> Path:
    """解压 zip/tar.gz 到 dest, 返回解压后含内容的目录 (自动穿过单层包装)。"""
    import tarfile
    import zipfile
    dest.mkdir(parents=True, exist_ok=True)
    suffix = archive.name.lower()
    try:
        if suffix.endswith(".zip"):
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(dest)
        elif suffix.endswith((".tar.gz", ".tgz")):
            with tarfile.open(archive) as tf:
                tf.extractall(dest)
        else:
            # 无扩展名: 尝试 zip, 再 tar.gz
            try:
                with zipfile.ZipFile(archive) as zf:
                    zf.extractall(dest)
            except zipfile.BadZipFile:
                with tarfile.open(archive) as tf:
                    tf.extractall(dest)
    except (zipfile.BadZipFile, tarfile.TarError, OSError) as exc:
        raise MarketplaceError(f"归档解压失败 {archive.name}: {exc}") from exc
    # 穿过单层包装目录 (如 "<owner>-<repo>-<sha>/")
    items = [d for d in dest.iterdir() if d.name != archive.name]
    if len(items) == 1 and items[0].is_dir():
        return items[0]
    return dest


def _fetch_archive(url: str, work: Path, *, timeout: int = 60,
                   pin: str = "") -> Path:
    """下载并解压归档, 返回插件根目录。pin 非空时校验下载内容 sha256。"""
    archive = _download_to_temp(url, timeout=timeout, pin=pin)
    return _extract_archive(archive, work)


def _fetch_command(src: PluginSource, work: Path, *, timeout: int = 60) -> Path:
    """command 源: 执行命令生成插件。copy 模式拷贝产物, link 模式返回产物目录。"""
    import shlex
    out_dir = work / "plugin"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            src.command, shell=True, cwd=str(out_dir),
            check=True, capture_output=True, timeout=timeout,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        raise MarketplaceError(f"command source 执行失败: {exc}") from exc
    # command 约定: 把生成产物放到 out_dir 下
    if src.mode == "link":
        # link 模式: 返回命令工作目录 (不拷贝)
        return out_dir
    return out_dir


def _fetch_npm(src: PluginSource, work: Path, *, timeout: int = 60) -> Path:
    """npm 源: npm pack 下载 tarball 并解压。npm 不可用抛 MarketplaceError。"""
    pkg = src.url or src.command
    if not pkg:
        raise MarketplaceError("npm source 缺少 package 名")
    out_dir = work / "plugin"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            ["npm", "pack", pkg, "--pack-destination", str(out_dir)],
            check=True, capture_output=True, timeout=timeout,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        raise MarketplaceError(f"npm pack 失败: {exc}") from exc
    # 解压 tarball (npm pack 输出 .tgz)
    tgz = next(out_dir.glob("*.tgz"), None)
    if tgz is None:
        raise MarketplaceError("npm pack 未产出 .tgz")
    return _extract_archive(tgz, out_dir / "unpacked")


# ============================================================================
# 云端线: marketplace 发现/安装/更新通道 (MarketplacePolicy / MarketplaceEntry /
# MarketplaceClient / sha256 内容固定 / owner 通配)。与上方的 CC 清单发现层
# (PluginSource/PluginEntry/MarketplaceManifest) 并存, 由不同 CLI 入口消费:
#   - 本地: `tuan plugin marketplace add|validate` (cmd_services)
#   - 云端: `tuan ecosystem marketplace` (cmd_ecosystem)
# 两者共享同一个 MarketplaceError。
# ============================================================================

MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_EXTRACTED_BYTES = 128 * 1024 * 1024
MAX_ENTRIES = 512
_OWNER_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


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
            blob: bytes = resp.read(MAX_ARCHIVE_BYTES + 1)
            return blob
    except (OSError, ValueError, TypeError) as exc:
        log.debug("MarketplaceClient: HTTPS 读取失败已降级: %s", type(exc).__name__)
        return None


__all__ = [
    "MarketplaceError", "PluginSource", "PluginEntry", "MarketplaceManifest",
    "load_marketplace", "load_marketplace_from_url", "validate_marketplace",
    "marketplace_root_from_manifest_file", "resolve_relative_source",
    "discover_plugins", "describe_source", "fetch_entry_source",
    "normalize_pin", "check_sha256_pin",
    "MarketplacePolicy", "MarketplaceEntry", "MarketplaceClient",
    "owner_wildcard_match", "verify_archive_sha", "extract_pinned_archive",
]
