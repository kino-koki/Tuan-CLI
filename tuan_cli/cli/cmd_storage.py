"""storage 命令 —— 持久化数据占用可观测性 (第 100 个独特功能)。

只读扫描 <home>/.tuan 下各子系统的磁盘占用: 会话 / 检查点 / 快照 / 审计 /
完整性监控 / 后台作业 / 日志 / 缓存 / 协作黑板 / 记忆 / 遥测等, 按体积
降序列出, 并可下钻到单个子目录 (递归列出最大的文件)。

差异化价值: Claude Code 只把数据存在 ~/.claude 下, 用户对「哪些子系统
吃了多少磁盘」没有可查询入口, 也没有「最大文件在哪」的定位能力。本命令
把 Tuan-CLI 的持久化层 (20+ 个子系统) 的磁盘占用暴露为只读报表, 运维可
据此做清理决策 (如 sessions/ 膨胀、checkpoints/ 积压)。

overview / top / tree / downloads 为只读: 只用 os.walk / Path.iterdir 统计。
``clean`` 与 ``auto-clean on/off`` 会写文件, 但作用范围严格限于专用下载目录
``D:\\tuan downloads`` 与自动清理配置 ``~/.tuan/storage.json`` (见 storage_paths.py)。

  tuan storage [--home H] [--json]              # 各子系统占用概览
  tuan storage top [--n N] [--home H] [--json]  # 全局最大的 N 个文件
  tuan storage tree <子系统> [--home H]         # 下钻: 子系统内最大文件
  tuan storage downloads [--json]               # 专用下载/工作区目录姿态
  tuan storage clean [--all] [--dry-run]        # 一键清理下载物
  tuan storage auto-clean [on|off|status|now]   # 自动清理开关 / 立即跑一次
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ._ui_singleton import console
from .parser import _register_command


# ---------------------------------------------------------------- 辅助

def _get_home(home_raw: Optional[str]) -> Path:
    if home_raw:
        return Path(home_raw).expanduser().resolve()
    from ..config.loader import home_dir
    return Path(home_dir())


def _fmt_size(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _dir_size(d: Path) -> tuple[int, int]:
    """返回 (总字节, 文件数)。跳过损坏的符号链接。"""
    total = 0
    count = 0
    for root, dirs, files in os.walk(d):
        for f in files:
            try:
                fp = Path(root) / f
                if fp.is_symlink():
                    continue
                total += fp.stat().st_size
                count += 1
            except OSError:
                continue
    return total, count


def _subsystem_scan(home: Path) -> list[dict[str, Any]]:
    """扫 .tuan 下每个子系统目录, 返回占用列表。"""
    rows: list[dict[str, Any]] = []
    if not home.is_dir():
        return rows
    for child in sorted(home.iterdir()):
        if not child.is_dir():
            continue
        size, count = _dir_size(child)
        rows.append({
            "subsystem": child.name,
            "bytes": size,
            "files": count,
            "human": _fmt_size(size),
        })
    rows.sort(key=lambda r: r["bytes"], reverse=True)
    return rows


# ---------------------------------------------------------------- 子命令

def _cmd_storage_overview(args: Any) -> int:
    """子系统占用概览。"""
    try:
        home = _get_home(getattr(args, "home", None))
        rows = _subsystem_scan(home)
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]存储扫描失败: {exc}[/red]")
        return 1

    total_bytes = sum(r["bytes"] for r in rows)
    total_files = sum(r["files"] for r in rows)

    if getattr(args, "json", False):
        print(json.dumps({
            "home": str(home),
            "total_bytes": total_bytes,
            "total_files": total_files,
            "subsystems": rows,
        }, ensure_ascii=False, indent=2))
        return 0

    if not rows:
        console.print(f"[dim]{home} 不存在或无子系统目录[/dim]")
        return 0

    console.print(f"[bold]Tuan 持久化占用 · {home}[/bold]\n")
    console.print(f"  总计: {_fmt_size(total_bytes)} / {total_files} 个文件 "
                  f"({len(rows)} 个子系统)\n")
    for r in rows:
        if r["bytes"] == 0:
            continue
        bar_len = max(1, int(40 * r["bytes"] / max(total_bytes, 1)))
        console.print(f"  {r['subsystem']:<16} {r['human']:>9} "
                      f"[{'#' * bar_len}] ({r['files']} 文件)")
    console.print("\n[dim]子命令: top (全局最大文件) / tree <子系统> (下钻)[/dim]")
    return 0


def _cmd_storage_top(args: Any) -> int:
    """全局最大的 N 个文件。"""
    try:
        home = _get_home(getattr(args, "home", None))
        n = int(getattr(args, "n", 20) or 20)
        rows: list[dict[str, Any]] = []
        for root, dirs, files in os.walk(home):
            for f in files:
                try:
                    fp = Path(root) / f
                    if fp.is_symlink():
                        continue
                    st = fp.stat()
                    rel = str(fp.relative_to(home))
                    rows.append({
                        "path": rel, "bytes": st.st_size,
                        "human": _fmt_size(st.st_size),
                    })
                except OSError:
                    continue
        rows.sort(key=lambda r: r["bytes"], reverse=True)
        rows = rows[:n]
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]扫描失败: {exc}[/red]")
        return 1

    if getattr(args, "json", False):
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    if not rows:
        console.print(f"[dim]{home} 不存在或为空[/dim]")
        return 0
    console.print(f"[bold]全局最大的 {len(rows)} 个文件[/bold]\n")
    for r in rows:
        console.print(f"  {r['human']:>9}  {r['path']}")
    return 0


def _cmd_storage_tree(args: Any) -> int:
    """下钻: 子系统内最大的文件。"""
    subsystem = getattr(args, "subsystem", None)
    if not subsystem:
        console.print("[red]用法: tuan storage tree <子系统>[/red]")
        return 1
    try:
        home = _get_home(getattr(args, "home", None))
        target = home / subsystem
        if not target.is_dir():
            console.print(f"[red]子系统不存在: {subsystem}[/red]")
            return 1
        size, count = _dir_size(target)
        rows: list[dict[str, Any]] = []
        for root, dirs, files in os.walk(target):
            for f in files:
                try:
                    fp = Path(root) / f
                    if fp.is_symlink():
                        continue
                    st = fp.stat()
                    rows.append({
                        "path": str(fp.relative_to(target)),
                        "bytes": st.st_size,
                        "human": _fmt_size(st.st_size),
                    })
                except OSError:
                    continue
        rows.sort(key=lambda r: r["bytes"], reverse=True)
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]下钻失败: {exc}[/red]")
        return 1

    console.print(f"[bold]{subsystem}/ · 共 {_fmt_size(size)} / {count} 个文件[/bold]\n")
    if not rows:
        console.print("[dim]空目录[/dim]")
        return 0
    for r in rows[:30]:
        console.print(f"  {r['human']:>9}  {r['path']}")
    if len(rows) > 30:
        console.print(f"  [dim]... 另有 {len(rows) - 30} 个文件[/dim]")
    return 0


# ---------------------------------------------------------------- 分发入口

def _emit_json(obj: Any) -> None:
    """机器可读输出: 直接 print, 不经 rich console (长 JSON 会被自动换行,
    破坏 ``json.loads`` 的可解析性; 实测 storage downloads --json 踩过)。"""
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _print_storage_status(st: dict[str, Any]) -> None:
    from ..storage_paths import DOWNLOADS_DIR_NAME, WORKSPACE_DIR_NAME

    drive = st["data_drive"] or "(无数据盘, 回退 ~/.tuan)"
    console.print(f"[bold]专用数据目录[/bold]  数据盘: {drive}")
    d = st["downloads"]
    console.print(f"  {DOWNLOADS_DIR_NAME}: {d['path']}")
    console.print(f"    文件 {d['files']} 个 / {_fmt_size(d['bytes'])} "
                  f"/ 最旧 {d.get('oldest_age_days')} 天")
    w = st["workspace"]
    console.print(f"  {WORKSPACE_DIR_NAME}: {w['path']} "
                  f"({'已创建' if w['exists'] else '未创建'})")
    ac = st["auto_clean"]
    console.print(f"  自动清理: {'ON' if ac['auto_clean'] else 'OFF'} "
                  f"(保留 {ac['retention_days']} 天 / 上限 {ac['max_mb']} MB, 24h 节流)")
    console.print(f"  隐私边界: {st['privacy_guard']}")
    for e in st["errors"]:
        console.print(f"  [yellow]警告: {e}[/yellow]")


def _cmd_storage_downloads(args: Any) -> int:
    from .. import storage_paths
    st = storage_paths.storage_status()
    if getattr(args, "json", False):
        _emit_json(st)
    else:
        _print_storage_status(st)
    return 0


def _cmd_storage_clean(args: Any) -> int:
    from .. import storage_paths
    cfg = storage_paths.auto_clean_config()
    all_files = bool(getattr(args, "all", False))
    older = (None if all_files else
             (getattr(args, "older_than", None) if getattr(args, "older_than", None) is not None
              else cfg["retention_days"]))
    limit = (None if all_files else
             (getattr(args, "max_mb", None) if getattr(args, "max_mb", None) is not None
              else cfg["max_mb"]))
    res = storage_paths.clean_downloads(
        older_than_days=older, max_total_mb=limit,
        dry_run=bool(getattr(args, "dry_run", False)))
    if getattr(args, "json", False):
        _emit_json({"options": {"older_than_days": older,
                                "max_total_mb": limit,
                                "dry_run": res["dry_run"]}, **res})
    else:
        tag = "预览 (dry-run)" if res["dry_run"] else "清理完成"
        console.print(f"[green]{tag}[/green]: 扫描 {res['scanned']} 个文件, "
                      f"删除 {res['deleted']} 个, 释放 {_fmt_size(res['freed_bytes'])}, "
                      f"剩余 {_fmt_size(res['kept_bytes'])}")
        console.print(f"  目录: {res['path']}  (只处理该目录内的文件)")
        for e in res["errors"]:
            console.print(f"  [yellow]{e}[/yellow]")
    return 1 if res["errors"] else 0


def _cmd_storage_auto_clean(args: Any) -> int:
    from .. import storage_paths
    action = (getattr(args, "action", None) or "status").strip().lower()
    cfg = storage_paths.auto_clean_config()
    if action == "now":
        res = storage_paths.maybe_auto_clean(force=True)
        if getattr(args, "json", False):
            _emit_json(res)
        else:
            console.print("立即自动清理: " + json.dumps(
                {k: res.get(k) for k in ("skipped", "scanned", "deleted", "freed_bytes")},
                ensure_ascii=False))
        return 0
    if action in ("on", "off"):
        cfg = storage_paths.write_auto_clean_config(
            enabled=(action == "on"),
            retention_days=getattr(args, "retention_days", None),
            max_mb=getattr(args, "max_mb", None))
    # v74: 值混合 str / config dict / status dict, 显式写真实形状。
    st: dict[str, Any] = {"action": action, "config": cfg,
                          "status": storage_paths.storage_status()}
    if getattr(args, "json", False):
        _emit_json(st)
    else:
        console.print("[green]自动清理已开启[/green]" if action == "on" else
                      "[yellow]自动清理已关闭[/yellow]" if action == "off" else
                      f"自动清理: {'ON' if cfg['auto_clean'] else 'OFF'}")
        console.print(f"  保留 {cfg['retention_days']} 天 / 上限 {cfg['max_mb']} MB "
                      f"/ 启动后 24h 节流 / TUAN_AUTO_CLEAN=0 可一次性关闭")
        status: dict[str, Any] = st["status"]
        _print_storage_status(status)
    return 0


def cmd_storage(args: Any) -> int:
    """持久化数据占用 + 专用下载目录清理总入口。"""
    sub = getattr(args, "storage_cmd", None) or "overview"

    if sub == "top":
        return _cmd_storage_top(args)
    elif sub == "tree":
        return _cmd_storage_tree(args)
    elif sub in ("overview", ""):
        return _cmd_storage_overview(args)
    elif sub == "downloads":
        return _cmd_storage_downloads(args)
    elif sub == "clean":
        return _cmd_storage_clean(args)
    elif sub == "auto-clean":
        return _cmd_storage_auto_clean(args)
    else:
        console.print(f"[red]未知子命令: {sub}[/red]")
        console.print("可用: overview / top / tree / downloads / clean / auto-clean")
        return 1


_register_command("cmd_storage", ".cmd_storage")
