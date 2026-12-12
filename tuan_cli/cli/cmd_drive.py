"""drive 命令 —— 长程自主驱动 (最长 24h, 带错误循环检测 + 自动纠偏)。

与只读诊断的 ``/loop`` 是**两件事**: ``/loop`` 查询当前循环策略 (react/plan_execute);
本命令真的让模型连续干很久 —— 给一个目标, 独立 worker 进程一轮轮推进, 最长 24 小时,
LoopGuard 自动判别"正确迭代 vs 原地打转"并注入纠偏指令。

用法:
    /drive start <目标>            # 启动长程驱动 (默认上限 24h)
    /drive start --hours 8 <目标>  # 自定义时间上限
    /drive status                  # 列出全部驱动任务 + 实时进度
    /drive status <id>             # 单个任务详情
    /drive stop <id>               # 优雅取消 (worker 每轮检查, 收尾而非硬杀)

worker 是独立进程 (对齐 cron daemon / background worker), 不依赖当前 TUI 生命周期;
CLI 与 worker 全靠 ~/.tuan/drive/jobs/*.json manifest 通信。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Optional

from ._ui_singleton import console
from .parser import _register_command

import logging
log = logging.getLogger(__name__)

#: 驱动终态集合 (用于 status 渲染着色 / stop 判断是否还需取消)。
_TERMINAL = {"done", "failed", "cancelled", "escalated", "deadline", "max_turns"}


def _store(agent: Any) -> Any:
    """从 agent 取 DriveStore (落到 config.home/drive)。"""
    from ..core.drive_store import DriveStore

    config = getattr(agent, "config", None)
    home = getattr(config, "home", None)
    if home is None:
        from ..config import home_dir

        home = home_dir()
    return DriveStore(home)


def _spawn_worker(agent: Any, drive_id: str, workspace: str) -> int:
    """以独立子进程拉起驱动 worker (对齐 cmd_cron._cron_spawn_daemon)。"""
    config = getattr(agent, "config", None)
    home = getattr(config, "home", None)
    if home is None:
        from ..config import home_dir

        home = home_dir()
    env = dict(os.environ)
    env["TUAN_HOME"] = str(home)
    creationflags = 0
    if os.name == "nt":
        creationflags = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                         | getattr(subprocess, "DETACHED_PROCESS", 0))
    proc = subprocess.Popen(
        [sys.executable, "-m", "tuan_cli.core.drive_worker", drive_id, str(home)],
        cwd=workspace, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    return proc.pid


def _parse_start(arg: str) -> tuple[float, Optional[float], str]:
    """解析 `[--hours N] [--cost N] <目标>` → (max_hours, max_cost, goal)。

    max_cost 为美元成本上限 (None=不限制), 透传给驱动引擎的费用安全网。
    """
    max_hours = 24.0
    max_cost: Optional[float] = None
    tokens = arg.split()
    goal_tokens: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("--hours", "-h") and i + 1 < len(tokens):
            try:
                max_hours = float(tokens[i + 1])
            except ValueError:
                pass
            i += 2
            continue
        if tok.startswith("--hours="):
            try:
                max_hours = float(tok.split("=", 1)[1])
            except ValueError:
                pass
            i += 1
            continue
        if tok in ("--cost", "-c") and i + 1 < len(tokens):
            try:
                max_cost = float(tokens[i + 1])
            except ValueError:
                pass
            i += 2
            continue
        if tok.startswith("--cost="):
            try:
                max_cost = float(tok.split("=", 1)[1])
            except ValueError:
                pass
            i += 1
            continue
        goal_tokens.append(tok)
        i += 1
    # 安全夹紧: 最短 1 分钟, 最长 24h (产品语义上限)。
    max_hours = min(24.0, max(1.0 / 60.0, max_hours))
    if max_cost is not None:
        max_cost = max(0.01, max_cost)
    return max_hours, max_cost, " ".join(goal_tokens).strip()


# ---------------------------------------------------------------- start
def _drive_start(agent: Any, arg: str) -> None:
    max_hours, max_cost, goal = _parse_start(arg)
    if not goal:
        console.print("[yellow]用法:[/yellow] /drive start [--hours N] [--cost N] <目标描述>")
        console.print("[dim]  例: /drive start --hours 8 --cost 20 把 src/ 整体重构为分层架构[/dim]")
        console.print("[dim]  --hours: 时间上限(默认24h) · --cost: 费用上限(美元, 默认不限)[/dim]")
        return
    workspace = (getattr(getattr(agent, "ctx", None), "workspace", "") or os.getcwd())
    store = _store(agent)
    drive_id = "drive-" + os.urandom(4).hex()
    store.create(drive_id, goal, workspace, max_hours=max_hours, max_cost=max_cost)
    try:
        pid = _spawn_worker(agent, drive_id, workspace)
    except Exception as exc:  # noqa: BLE001
        store.update(drive_id, status="failed", error=f"worker 启动失败: {exc}")
        console.print(f"[red]驱动启动失败:[/red] {exc}")
        return
    store.update(drive_id, pid=pid, status="running", heartbeat=time.time())
    console.print(f"[green]长程驱动已启动:[/green] [cyan]{drive_id}[/cyan] (pid {pid})")
    console.print(f"  目标: {goal[:80]}")
    limits = f"时间上限 {max_hours:g}h"
    limits += f" · 费用上限 ${max_cost:g}" if max_cost else " · 费用不限"
    console.print(f"  {limits} · 循环守卫: 开 (自动检测并纠偏原地打转)")
    console.print("[dim]  /drive status 查进度 · /drive logs <id> 回看 · "
                  "/drive stop <id> 取消 · 中断后 /drive resume <id> 续跑[/dim]")


# ---------------------------------------------------------------- status
def _fmt_dur(sec: float) -> str:
    sec = int(sec)
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m{sec % 60:02d}s"
    return f"{sec // 3600}h{(sec % 3600) // 60:02d}m"


_STATUS_COLOR = {
    "running": "cyan", "queued": "yellow", "done": "green",
    "escalated": "magenta", "failed": "red", "cancelled": "dim",
    "deadline": "blue", "max_turns": "blue", "cancel_requested": "yellow",
}


def _fmt_cost(data: dict[str, Any]) -> str:
    """格式化成本消耗: '已花费 $X / 上限 $Y (剩 $Z)' 或 '已花费 $X' (无上限)。"""
    spent = data.get("cost_spent")
    if spent is None:
        return ""
    try:
        spent = float(spent)
    except (TypeError, ValueError):
        return ""
    cap = data.get("max_cost")
    if cap:
        try:
            cap = float(cap)
            return f"cost=${spent:.2f}/${cap:.2f} (剩 ${max(0.0, cap - spent):.2f})"
        except (TypeError, ValueError):
            pass
    return f"cost=${spent:.2f}"


def _render_row(data: dict[str, Any]) -> None:
    did = data.get("drive_id", "?")
    status = data.get("status", "unknown")
    color = _STATUS_COLOR.get(status, "white")
    goal = str(data.get("goal", ""))[:46]
    iters = int(data.get("iterations", 0))
    corr = int(data.get("corrections", 0))
    verdict = str(data.get("verdict", "") or "-")
    started = float(data.get("started_at", time.time()))
    elapsed = _fmt_dur(time.time() - started)
    cost = _fmt_cost(data)
    cost_seg = f" {cost}" if cost else ""
    console.print(
        f"  [cyan]{did}[/cyan] [{color}]{status}[/{color}] "
        f"iter={iters} corr={corr} v={verdict}{cost_seg} {elapsed}\n"
        f"    [dim]{goal}[/dim]"
    )


def _drive_status(agent: Any, arg: str) -> None:
    store = _store(agent)
    store.reconcile_stale()
    only = arg.strip()
    if only:
        data = store.get(only)
        if data is None:
            console.print(f"[red]未找到驱动任务:[/red] {only}")
            return
        console.print(f"[bold]驱动 {only}[/bold]")
        for key in ("goal", "status", "phase", "verdict", "iterations", "corrections",
                    "max_hours", "pid", "reason", "error"):
            val = data.get(key)
            if val not in (None, ""):
                console.print(f"  {key}: {val}")
        # 成本消耗 + 预算余量 (设了 --cost 时尤其有用)
        cost = _fmt_cost(data)
        if cost:
            console.print(f"  成本: {cost}")
        if data.get("evidence"):
            console.print(f"  最近证据: {data['evidence']}")
        return
    rows = store.list()
    if not rows:
        console.print("[dim]暂无驱动任务。用 /drive start <目标> 启动长程驱动。[/dim]")
        return
    console.print(f"[bold]长程驱动任务 ({len(rows)})[/bold]")
    for data in rows:
        _render_row(data)
    console.print("[dim]/drive status <id> 看详情 · /drive stop <id> 取消[/dim]")


# ---------------------------------------------------------------- stop
def _drive_stop(agent: Any, arg: str) -> None:
    drive_id = arg.strip()
    if not drive_id:
        console.print("[yellow]用法:[/yellow] /drive stop <drive_id>")
        return
    store = _store(agent)
    data = store.get(drive_id)
    if data is None:
        console.print(f"[red]未找到驱动任务:[/red] {drive_id}")
        return
    if data.get("status") in _TERMINAL:
        console.print(f"[dim]{drive_id} 已是终态 ({data.get('status')}), 无需取消。[/dim]")
        return
    store.request_cancel(drive_id)
    console.print(f"[yellow]已请求取消 {drive_id}[/yellow] "
                  "[dim](worker 会在本轮结束时优雅收尾, 而非硬杀)[/dim]")


# ---------------------------------------------------------------- resume
def _drive_resume(agent: Any, arg: str) -> None:
    """/drive resume [id] —— 续跑中断的长程驱动 (从断点接着来, 不从头)。

    无 id 时: 列出所有可续跑的中断任务 (worker 已死但进度未完成)。
    有 id 时: 校验可续跑 → 重拉 worker (LoopDriver 检测到 prior progress 会
    首轮就「接着上次继续」), 已累计的 iterations/corrections 保留不重置。
    """
    store = _store(agent)
    store.reconcile_stale()
    drive_id = arg.strip()
    if not drive_id:
        recoverable = store.recoverable()
        if not recoverable:
            console.print("[dim]没有可续跑的中断任务 (running 但 worker 已死)。[/dim]")
            return
        console.print(f"[bold]可续跑的中断任务 ({len(recoverable)})[/bold]")
        for did in recoverable:
            d = store.get(did) or {}
            console.print(f"  [cyan]{did}[/cyan] iter={d.get('iterations', 0)} "
                          f"corr={d.get('corrections', 0)} "
                          f"[dim]{str(d.get('goal', ''))[:46]}[/dim]")
        console.print("[dim]/drive resume <id> 从断点续跑[/dim]")
        return

    data = store.get(drive_id)
    if data is None:
        console.print(f"[red]未找到驱动任务:[/red] {drive_id}")
        return
    status = data.get("status")
    if status in _TERMINAL:
        console.print(f"[dim]{drive_id} 已是终态 ({status}), 无法续跑。[/dim]")
        return
    if status == "running":
        # 仍标 running: 要么 worker 活着 (别重复拉), 要么刚 stale 未被 reconcile
        pid = data.get("pid")
        from ..core.background_store import _is_process_alive

        if pid and _is_process_alive(int(pid)):
            console.print(f"[yellow]{drive_id} 的 worker 仍在运行 (pid {pid}), "
                          "无需续跑; 用 /drive status 查看。[/yellow]")
            return
    # 校验通过 → 重拉 worker 续跑 (保留已累计 iterations/corrections)
    workspace = str(data.get("workspace", "") or os.getcwd())
    try:
        pid = _spawn_worker(agent, drive_id, workspace)
    except Exception as exc:  # noqa: BLE001
        store.update(drive_id, status="failed", error=f"续跑启动失败: {exc}")
        console.print(f"[red]续跑失败:[/red] {exc}")
        return
    store.mark_recovered(drive_id, pid)
    prev = int(data.get("iterations", 0) or 0)
    console.print(f"[green]已从断点续跑:[/green] [cyan]{drive_id}[/cyan] (pid {pid})")
    console.print(f"  目标: {str(data.get('goal', ''))[:80]}")
    console.print(f"  接续上次进度: 已完成约 {prev} 轮 (worker 首轮会先确认工作区现状再继续)")
    console.print("[dim]  /drive status 查进度 · /drive logs <id> --follow 实时跟随[/dim]")


# ---------------------------------------------------------------- logs
def _render_log_event(e: dict) -> None:
    """渲染单条 drive.turn / drive.end 事件。"""
    etype = e.get("type")
    ts = time.strftime("%H:%M:%S", time.localtime(float(e.get("ts", 0))))
    if etype == "drive.end":
        console.print(f"  [blue]{ts}[/blue] [bold]结束[/bold] "
                      f"status={e.get('status')} iter={e.get('iterations')} "
                      f"corr={e.get('corrections')} — {e.get('reason', '')}")
        return
    phase = e.get("phase", "")
    verdict = e.get("verdict", "") or "-"
    color = "magenta" if phase == "correct" else "green"
    line = (f"  [dim]{ts}[/dim] iter={e.get('iterations')} "
            f"[{color}]{phase}[/{color}] v={verdict}")
    if e.get("evidence"):
        line += f"  [dim]{str(e['evidence'])[:70]}[/dim]"
    console.print(line)


def _open_session_log(data: dict):
    """从 manifest 的 session_file 打开 SessionStore; 无日志返回 None。"""
    from ..memory.sessions import SessionStore

    session_file = data.get("session_file")
    if not session_file or not Path(session_file).exists():
        return None
    store = SessionStore(Path(session_file).parent.parent)
    store.file = Path(session_file)
    return store


def _drive_logs(agent: Any, arg: str) -> None:
    """/drive logs <id> [--tail N] [--follow] —— 回看/实时跟随长程驱动事件流。

    从 worker 写的 SessionStore (drive.turn / drive.end) 读取, 展示每一轮的
    相位 (progress/correct)、判别结论 (verdict) 与证据 (evidence) —— 让你看见
    长程驱动是怎么推进的、在哪一步卡住被纠偏。``--follow`` 持续轮询增量打印新
    记录, 直到驱动进入终态 (Ctrl-C 退出)。
    """
    tokens = arg.split()
    drive_id = tokens[0] if tokens else ""
    tail = 30
    follow = "--follow" in tokens or "-f" in tokens
    if "--tail" in tokens:
        idx = tokens.index("--tail")
        if idx + 1 < len(tokens):
            try:
                tail = int(tokens[idx + 1])
            except ValueError:
                pass
    if not drive_id:
        console.print("[yellow]用法:[/yellow] /drive logs <drive_id> [--tail N] [--follow]")
        return
    store = _store(agent)
    data = store.get(drive_id)
    if data is None:
        console.print(f"[red]未找到驱动任务:[/red] {drive_id}")
        return
    sess = _open_session_log(data)
    if sess is None:
        console.print(f"[dim]{drive_id} 暂无会话日志 (worker 尚未写入或已清理)。[/dim]")
        return

    if not follow:
        events = [e for e in sess.read_all()
                  if e.get("type") in ("drive.turn", "drive.end")]
        if not events:
            console.print(f"[dim]{drive_id} 会话里暂无逐轮记录。[/dim]")
            return
        console.print(f"[bold]驱动日志 · {drive_id}[/bold] "
                      f"[dim](最近 {min(tail, len(events))}/{len(events)} 条)[/dim]")
        for e in events[-tail:]:
            _render_log_event(e)
        return

    # --- --follow: 持续轮询, 增量打印新记录, 直到终态 ---
    console.print(f"[bold]跟随驱动日志 · {drive_id}[/bold] [dim](Ctrl-C 退出)[/dim]")
    seen = 0
    try:
        while True:
            events = [e for e in sess.read_all()
                      if e.get("type") in ("drive.turn", "drive.end")]
            for e in events[seen:]:
                _render_log_event(e)
            seen = len(events)
            # 终态 → 跟随结束
            current = store.get(drive_id) or {}
            if current.get("status") in _TERMINAL and events \
                    and events[-1].get("type") == "drive.end":
                console.print("[dim]驱动已结束, 停止跟随。[/dim]")
                return
            time.sleep(2.0)
    except KeyboardInterrupt:
        console.print("\n[dim]已停止跟随 (驱动仍在后台运行, 用 /drive status 查看)。[/dim]")


# ---------------------------------------------------------------- entry
def cmd_drive(agent: Any, arg: str) -> None:
    """/drive 主入口: start / status / logs / resume / stop。"""
    arg = (arg or "").strip()
    parts = arg.split(None, 1)
    sub = parts[0].lower() if parts else "status"
    rest = parts[1] if len(parts) > 1 else ""
    if sub == "start":
        _drive_start(agent, rest)
    elif sub == "status":
        _drive_status(agent, rest)
    elif sub == "logs":
        _drive_logs(agent, rest)
    elif sub == "resume":
        _drive_resume(agent, rest)
    elif sub in ("stop", "cancel"):
        _drive_stop(agent, rest)
    else:
        # 未识别子命令 → 当作 start 的目标 (容错: /drive 修复 X = /drive start 修复 X)
        _drive_start(agent, arg)


_register_command("cmd_drive", ".cmd_drive")
