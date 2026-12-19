"""专用数据盘路径 + 下载物清理 + 系统盘隐私边界 (包外零依赖轻模块)。

背景 (用户诉求)
--------------
把 tuan 的**下载落点**和**默认工作区**从 C 盘挪到 D 盘专用目录:

    D:\\tuan downloads     所有下载/临时媒体产物
    D:\\tuan workspace     默认工作区

目的: 不让 tuan 在 C 盘(系统盘/用户目录)做不可逆更改或读取用户隐私。
同时提供 ``tuan storage clean`` 一键清理与 ``tuan storage auto-clean`` 自动清理。

设计纪律
--------
- **只在 Windows 且存在可写、非系统盘的 D 盘时改变默认行为**; Linux/macOS
  与无 D 盘机器保持原有 CWD 尊重, 避免"目录劫持"和跨平台破坏。
- ``TUAN_DATA_DRIVE`` 可显式覆盖数据盘 (也便于在 CI/沙盒里用模拟盘符验证)。
- 无可用数据盘时**如实标注回退** (``~/.tuan/downloads`` / ``~/.tuan/workspace``),
  不假装有 D 盘, 也不静默退回 C 盘用户目录。
- 清理只作用于 ``downloads_dir()`` 内部, 拒绝符号链接与目录逃逸;
  自动清理带 24h 节流与显式开关, 不在每次启动都扫盘。
- 隐私边界 :func:`guard_system_drive` 独立于既有写边界开关, 只在
  "Windows + 数据盘可用" 时生效, 且给 tuan 自己的状态目录留白名单。

本模块只依赖 stdlib, 不导入 config / core / models, 以免拖慢冷启动
(见 docs/perf-cold-start.md)。
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any, Iterator, Optional

log = logging.getLogger(__name__)

DOWNLOADS_DIR_NAME = "tuan downloads"
WORKSPACE_DIR_NAME = "tuan workspace"
STATE_FILENAME = "storage.json"

ENV_DATA_DRIVE = "TUAN_DATA_DRIVE"
ENV_HOME = "TUAN_HOME"
ENV_RESPECT_CWD = "TUAN_RESPECT_CWD"
ENV_ALLOW_SYSTEM_DRIVE = "TUAN_ALLOW_SYSTEM_DRIVE"
ENV_AUTO_CLEAN = "TUAN_AUTO_CLEAN"

APP_DIR_NAME = ".tuan"
DEFAULT_DRIVE = "D:\\"
_TMP_SUBDIR = ".tmp"

DEFAULT_RETENTION_DAYS = 7.0
DEFAULT_MAX_MB = 512.0
_AUTO_CLEAN_INTERVAL = 24 * 3600.0

_SENSITIVE_ROOT_NAMES = frozenset({
    "users", "windows", "program files", "program files (x86)",
    "programdata", "documents and settings",
})
_SENSITIVE_HOME_SUBDIRS = frozenset({
    "desktop", "documents", "downloads", "pictures", "music", "videos",
    "appdata", "onedrive", ".ssh", ".aws", ".config",
})
_ON_VALUES = frozenset({"1", "true", "on", "yes"})

# 姿态配置的轻量缓存: data_drive() / guard_system_drive() 会在每次路径裁决上
# 被高频调用, 不能每调用一次就读一次 JSON。写入配置后由 invalidate_setup_cache()
# 显式失效 (security_setup.apply_setup 会调)。
_SETUP_CACHE: Optional[tuple[str, dict[str, Any]]] = None
_SETUP_CACHE_LOCK = __import__("threading").Lock()


def _setup() -> dict[str, Any]:
    """读首次启动/升级向导落下的安全姿态; 读不到按**最严格**默认。

    缓存键带 ``TUAN_HOME``: 同一进程内 home 被显式切换 (测试 / 配置热重载)
    时, 不能拿上一份 home 的姿态套到新的 home 上。
    """
    global _SETUP_CACHE
    home_key = str(_fallback_root())
    if _SETUP_CACHE is not None and _SETUP_CACHE[0] == home_key:
        return _SETUP_CACHE[1]
    with _SETUP_CACHE_LOCK:
        if _SETUP_CACHE is not None and _SETUP_CACHE[0] == home_key:
            return _SETUP_CACHE[1]
        from . import security_setup as ss
        cfg = ss.read_setup()
        out = dict(cfg) if cfg else {
            "privacy_scope": ss.PRIVACY_DOCS_CREDS,
            "effective_data_drive": "",
            "os_enforcement": ss.OS_AUTO,
            "configured": False,
        }
        _SETUP_CACHE = (home_key, out)
        return out


def invalidate_setup_cache() -> None:
    """姿态写入后显式失效缓存 (下一次判定重算)。"""
    global _SETUP_CACHE
    with _SETUP_CACHE_LOCK:
        _SETUP_CACHE = None


def _env_on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _ON_VALUES


def system_drive() -> str:
    """系统盘根 (Windows: ``%SystemDrive%`` 或 C:\\; 其它平台为空串)。"""
    if os.name != "nt":
        return ""
    raw = os.environ.get("SystemDrive", "C:").strip()
    return (raw.rstrip("\\/") + "\\").upper()


def _drive_is_usable(root: Path) -> bool:
    """数据盘必须存在、可写、且不是系统盘。"""
    try:
        if not root.is_dir() or not os.access(str(root), os.W_OK):
            return False
        drv = (root.drive or "").upper()
        sysdrv = system_drive().rstrip("\\/")
        if sysdrv and drv == sysdrv.replace("\\", ""):
            return False
        return True
    except (OSError, ValueError):
        return False


def data_drive() -> Optional[Path]:
    """返回可用的数据盘根; 不可用返回 None (如实, 不伪造)。

    优先级: 首次启动向导的 ``data_location`` > ``TUAN_DATA_DRIVE`` 显式覆盖
    > Windows 默认 ``D:\\``。向导选 ``current`` 时返回 None (保持现状)。
    非 Windows 且未给覆盖时返回 None —— 本轮的路径改造是 Windows 数据盘
    诉求, 不擅自改变其它平台的默认行为。
    """
    chosen = str(_setup().get("effective_data_drive") or "")
    if chosen == "__current__":
        return None
    if chosen:
        try:
            root = Path(chosen)
            return root if _drive_is_usable(root) else None
        except (OSError, ValueError):
            return None
    override = os.environ.get(ENV_DATA_DRIVE, "").strip()
    if override:
        try:
            root = Path(override)
            if not root.is_absolute() and os.name == "nt":
                root = Path(override.rstrip("\\/") + "\\")
            return root if _drive_is_usable(root) else None
        except (OSError, ValueError):
            return None
    if os.name != "nt":
        return None
    root = Path(DEFAULT_DRIVE)
    return root if _drive_is_usable(root) else None


def using_data_drive() -> bool:
    return data_drive() is not None


def _fallback_root() -> Path:
    override = os.environ.get(ENV_HOME)
    return Path(override) if override else Path.home() / APP_DIR_NAME


def downloads_dir() -> Path:
    """下载物专用目录 (不创建)。"""
    drive = data_drive()
    if drive is not None:
        return drive / DOWNLOADS_DIR_NAME
    return _fallback_root() / "downloads"


def workspace_dir() -> Path:
    """专用工作区目录 (不创建)。"""
    drive = data_drive()
    if drive is not None:
        return drive / WORKSPACE_DIR_NAME
    return _fallback_root() / "workspace"


def temp_downloads_dir() -> Path:
    """下载过程中的临时文件目录 (位于专用下载目录内, 受同一清理策略管辖)。"""
    return downloads_dir() / _TMP_SUBDIR


def ensure_storage_roots() -> dict[str, Any]:
    """创建两个专用目录 (幂等), 返回可核验状态。失败不抛, 如实写 error。"""
    out: dict[str, Any] = {"data_drive": str(data_drive() or ""),
                           "using_data_drive": using_data_drive(),
                           "downloads": str(downloads_dir()),
                           "workspace": str(workspace_dir()),
                           "created": [], "errors": []}
    for key, path in (("downloads", downloads_dir()),
                      ("workspace", workspace_dir())):
        try:
            before = path.exists()
            path.mkdir(parents=True, exist_ok=True)
            if not path.is_dir():
                raise OSError("不是目录")
            out.setdefault("dirs", {})[key] = {
                "path": str(path), "exists": True, "created": not before}
            if not before:
                out["created"].append(str(path))
        except OSError as exc:
            out["errors"].append(f"{key}: {type(exc).__name__}: {exc}")
            out.setdefault("dirs", {})[key] = {
                "path": str(path), "exists": False, "created": False}
    try:
        temp_downloads_dir().mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        out["errors"].append(f"tmp: {type(exc).__name__}: {exc}")
    return out


# ------------------------------------------------------------------ 下载落点
def safe_download_name(name: Any) -> Optional[str]:
    """把模型/外部给的文件名收敛成单个安全文件名; 非法返回 None。"""
    if not isinstance(name, str) or not name.strip():
        return None
    s = name.strip().replace("\\", "/").split("/")[-1]
    if s in ("", ".", "..") or any(ord(c) < 32 or c in '<>:"|?*' for c in s):
        return None
    if len(s) > 180:
        stem, dot, ext = s.rpartition(".")
        s = (stem[:170] + dot + ext) if dot else s[:180]
    return s


def download_target(name: Any) -> Optional[Path]:
    """下载物的唯一落点: 专用目录 + 安全文件名 + 冲突追加 (N)。"""
    safe = safe_download_name(name)
    if safe is None:
        return None
    root = downloads_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log.warning("下载目录不可用: %s", exc)
        return None
    candidate = root / safe
    if not candidate.exists():
        return candidate
    p = Path(safe)
    for i in range(1, 1000):
        c = root / f"{p.stem} ({i}){p.suffix}"
        if not c.exists():
            return c
    return None


# ------------------------------------------------------------------ 清理
def _state_path() -> Path:
    return _fallback_root() / STATE_FILENAME


def auto_clean_config() -> dict[str, Any]:
    """读自动清理配置; 缺失/损坏一律按 **关闭** (fail-closed, 不擅自删文件)。"""
    default = {"auto_clean": False, "retention_days": DEFAULT_RETENTION_DAYS,
               "max_mb": DEFAULT_MAX_MB, "last_auto_clean": 0.0}
    try:
        p = _state_path()
        if not p.is_file():
            return default
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default
        out = dict(default)
        out["auto_clean"] = data.get("auto_clean") is True
        for key in ("retention_days", "max_mb", "last_auto_clean"):
            v = data.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
                out[key] = float(v)
        return out
    except Exception as exc:  # 宽异常兜底 (fail-closed): 配置不可信时不删任何东西
        log.debug("storage 配置读取失败 (自动清理关闭): %s", exc)
        return default


def write_auto_clean_config(*, enabled: Optional[bool] = None,
                            retention_days: Optional[float] = None,
                            max_mb: Optional[float] = None,
                            last_auto_clean: Optional[float] = None) -> dict[str, Any]:
    cur = auto_clean_config()
    if enabled is not None:
        cur["auto_clean"] = bool(enabled)
    if retention_days is not None and retention_days >= 0:
        cur["retention_days"] = float(retention_days)
    if max_mb is not None and max_mb >= 0:
        cur["max_mb"] = float(max_mb)
    if last_auto_clean is not None:
        cur["last_auto_clean"] = float(last_auto_clean)
    p = _state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, p)
    return cur


def _iter_download_entries(root: Path) -> Iterator[os.DirEntry]:
    """只遍历专用目录内一层文件 + ``.tmp`` 子层, 不跟随符号链接。"""
    try:
        entries = list(os.scandir(root))
    except (OSError, ValueError):
        return
    for e in entries:
        try:
            if e.is_symlink():
                continue
            if e.is_file(follow_symlinks=False):
                yield e
            elif e.is_dir(follow_symlinks=False) and e.name == _TMP_SUBDIR:
                try:
                    for sub in os.scandir(e.path):
                        if not sub.is_symlink() and sub.is_file(follow_symlinks=False):
                            yield sub
                except (OSError, ValueError):
                    continue
        except OSError:
            continue


def download_stats() -> dict[str, Any]:
    root = downloads_dir()
    st = {"path": str(root), "exists": root.is_dir(), "files": 0,
          "bytes": 0, "oldest_mtime": None}
    if not st["exists"]:
        return st
    now = time.time()
    oldest: Optional[float] = None
    for e in _iter_download_entries(root):
        try:
            s = e.stat(follow_symlinks=False)
        except OSError:
            continue
        st["files"] += 1
        st["bytes"] += s.st_size
        if oldest is None or s.st_mtime < oldest:
            oldest = s.st_mtime
    st["oldest_mtime"] = oldest
    st["oldest_age_days"] = round((now - oldest) / 86400.0, 2) if oldest else None
    return st


def clean_downloads(*, older_than_days: Optional[float] = None,
                    max_total_mb: Optional[float] = None,
                    dry_run: bool = False) -> dict[str, Any]:
    """清理专用下载目录, 返回统计 (只删目录内的普通文件, 绝不越界)。

    - ``older_than_days``: 只删超过该天数的文件; None = 不限年龄。
    - ``max_total_mb``: 删除到总占用低于该上限 (优先删最旧的); None = 不限。
    - ``dry_run``: 只统计不动文件。
    """
    root = downloads_dir()
    out: dict[str, Any] = {"path": str(root), "dry_run": bool(dry_run),
                           "scanned": 0, "deleted": 0, "freed_bytes": 0,
                           "skipped_entries": 0, "errors": [], "kept_bytes": 0}
    if not root.is_dir():
        out["errors"].append("下载目录不存在 (无需清理)")
        return out
    try:
        root_resolved = root.resolve()
    except OSError as exc:
        out["errors"].append(f"下载目录无法解析: {exc}")
        return out
    now = time.time()
    candidates: list[tuple[float, str, int]] = []
    total = 0
    for e in _iter_download_entries(root):
        out["scanned"] += 1
        try:
            p = Path(e.path)
            # 目录逃逸二次校验: 解析后必须仍在专用目录内
            if not str(p.resolve()).startswith(str(root_resolved) + os.sep):
                out["skipped_entries"] += 1
                continue
            s = e.stat(follow_symlinks=False)
        except (OSError, ValueError):
            out["skipped_entries"] += 1
            continue
        total += s.st_size
        age_ok = older_than_days is None or (now - s.st_mtime) >= older_than_days * 86400.0
        if age_ok:
            candidates.append((s.st_mtime, e.path, s.st_size))
    out["kept_bytes"] = total
    limit = max_total_mb * 1024 * 1024 if max_total_mb is not None else None
    # 两类策略取并集: 超龄文件 + (若超总上限) 从最旧开始补删
    to_delete: dict[str, int] = {p: sz for _, p, sz in candidates}
    if limit is not None and total > limit:
        need = total - limit
        for mtime, path, size in sorted(candidates, key=lambda x: x[0]):
            if need <= 0:
                break
            if path not in to_delete:
                to_delete[path] = size
            need -= size
    for path, size in to_delete.items():
        if dry_run:
            out["deleted"] += 1
            out["freed_bytes"] += size
            continue
        try:
            p = Path(path)
            if not str(p.resolve()).startswith(str(root_resolved) + os.sep):
                out["skipped_entries"] += 1
                continue
            p.unlink(missing_ok=True)
            out["deleted"] += 1
            out["freed_bytes"] += size
        except OSError as exc:
            out["errors"].append(f"{Path(path).name}: {type(exc).__name__}")
    out["kept_bytes"] = max(0, total - out["freed_bytes"])
    return out


def maybe_auto_clean(*, force: bool = False) -> dict[str, Any]:
    """启动时低频自动清理 (24h 节流)。未开启/被环境变量关闭时明确返回 skipped。

    ``TUAN_AUTO_CLEAN=0`` 可一次性关闭; 不影响 ``tuan storage clean`` 手动入口。
    """
    cfg = auto_clean_config()
    if not cfg["auto_clean"] or os.environ.get(ENV_AUTO_CLEAN, "").strip().lower() in ("0", "false", "off"):
        return {"skipped": "auto_clean disabled"}
    now = time.time()
    if not force and now - float(cfg["last_auto_clean"] or 0) < _AUTO_CLEAN_INTERVAL:
        return {"skipped": "throttled (24h)"}
    res = clean_downloads(older_than_days=cfg["retention_days"],
                          max_total_mb=cfg["max_mb"])
    try:
        write_auto_clean_config(last_auto_clean=now)
    except Exception as exc:  # 宽异常兜底 (fail-closed): 记账失败不改变本次清理结果
        res["errors"].append(f"last_auto_clean 写入失败: {type(exc).__name__}")
    return res


# ------------------------------------------------------------------ 系统盘隐私边界
def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def guard_system_drive(path: Any, *, write: bool = False) -> tuple[bool, str]:
    """系统盘(C:)隐私边界。返回 ``(allowed, reason)``。

    只在 "Windows + 可用数据盘" 时生效; 其它平台或显式
    ``TUAN_ALLOW_SYSTEM_DRIVE=1`` 时不介入 (如实标注, 不冒充已保护)。

    隐私范围由首次启动/升级向导选定 (``security_setup.json``), 三档:
      - ``docs+credentials``: C 盘路径全挡 (最严格)
      - ``credentials``: 只挡凭据/配置类敏感子目录 (`.ssh` / `.aws` /
        `.config` / `AppData` / `OneDrive`), 用户文档目录可读
      - ``off``: 边界关闭 (doctor 会标 DEGRADED)
    未跑向导时默认按 ``docs+credentials`` 处理 (fail-closed)。

    白名单 (必须放行, 否则 tuan 自己跑不起来):
      - tuan 状态目录 ``~/.tuan`` (含 TUAN_HOME 覆盖)
      - 本包安装目录的**只读**访问
    """
    if not using_data_drive():
        return True, "非 Windows 数据盘模式, 隐私边界不适用"
    if _env_on(ENV_ALLOW_SYSTEM_DRIVE):
        return True, "TUAN_ALLOW_SYSTEM_DRIVE=1 显式放行"
    scope = str(_setup().get("privacy_scope") or "docs+credentials")
    if scope == "off":
        return True, "隐私边界已由向导显式关闭 (doctor 标 DEGRADED)"
    try:
        resolved = Path(path).resolve()
    except (OSError, ValueError, TypeError) as exc:
        return False, f"路径无法解析 (fail-closed): {type(exc).__name__}"
    drv = (resolved.drive or "").upper().rstrip("\\/") + ":"
    sysdrv = system_drive().rstrip("\\/")
    if drv != sysdrv:
        return True, "非系统盘"
    tuan_home = _fallback_root().resolve()
    if _inside(resolved, tuan_home):
        return True, "tuan 状态目录"
    if not write:
        try:
            package_root = Path(__file__).resolve().parent
            if _inside(resolved, package_root):
                return True, "包安装目录只读"
        except OSError:
            pass
    if scope == "credentials":
        # 只挡凭据/配置类目录: 路径任一组件命中敏感子目录名即拒绝
        parts = {p.lower() for p in resolved.parts}
        cred = frozenset({".ssh", ".aws", ".config", ".gnupg", ".kube",
                          "appdata", "onedrive", "credentials", "secrets"})
        if not (parts & cred):
            return True, "credentials 档: 非凭据类 C 盘路径放行"
    op = "写入/更改" if write else "读取"
    return False, (
        f"系统盘隐私边界 ({scope} 档): 拒绝{op} C 盘路径 {resolved}。"
        f"下载与工作区已迁往 {data_drive()}; 确需访问请显式设置 "
        f"TUAN_ALLOW_SYSTEM_DRIVE=1 或重跑 `tuan security-setup`")


def storage_status() -> dict[str, Any]:
    """给 ``tuan storage status`` 的可核验姿态。"""
    roots = ensure_storage_roots()
    return {"data_drive": roots["data_drive"],
            "using_data_drive": roots["using_data_drive"],
            "downloads": download_stats(),
            "workspace": {"path": str(workspace_dir()),
                          "exists": workspace_dir().is_dir()},
            "auto_clean": auto_clean_config(),
            "privacy_guard": ("active (Windows 数据盘模式)"
                              if using_data_drive() else "inactive (非数据盘模式)"),
            "errors": roots["errors"]}


__all__ = [
    "DOWNLOADS_DIR_NAME", "WORKSPACE_DIR_NAME", "ENV_DATA_DRIVE",
    "ENV_RESPECT_CWD", "ENV_ALLOW_SYSTEM_DRIVE", "ENV_AUTO_CLEAN",
    "data_drive", "using_data_drive", "system_drive", "downloads_dir",
    "workspace_dir", "temp_downloads_dir", "ensure_storage_roots",
    "safe_download_name", "download_target", "auto_clean_config",
    "write_auto_clean_config", "download_stats", "clean_downloads",
    "maybe_auto_clean", "guard_system_drive", "storage_status",
]
