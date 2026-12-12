"""长程驱动 (最长 24h) 任务 manifest 存储。

与 :class:`~tuan_cli.core.background_store.BackgroundStore` 同一套约定 —— 每个任务
一个 JSON, 临时文件原子替换 (worker 崩溃不留半条状态), 心跳 + 跨平台进程存活探测。
区别在于: 驱动任务的语义是「长时间 + 带纠偏」, 故 manifest 额外记录
``goal / max_hours / corrections / verdict / phase`` 等驱动专属字段。

该模块不依赖 Kernel, CLI (`/drive status`) 和 worker 进程都可安全使用。
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, cast

from .background_store import _is_process_alive  # 复用跨平台存活探测

log = logging.getLogger(__name__)


class DriveStore:
    """管理 ``~/.tuan/drive/jobs/drive-*.json`` 长程驱动任务状态。"""

    def __init__(self, home: Path) -> None:
        self.root = home / "drive"
        self.jobs_dir = self.root / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)

    def path(self, drive_id: str) -> Path:
        return self.jobs_dir / f"{drive_id}.json"

    def create(self, drive_id: str, goal: str, workspace: str, *,
               profile: str = "default", max_hours: float = 24.0,
               max_corrections: int = 5, max_cost: Optional[float] = None) -> dict[str, Any]:
        now = time.time()
        data: dict[str, Any] = {
            "drive_id": drive_id, "goal": goal, "workspace": workspace,
            "profile": profile, "max_hours": float(max_hours),
            "max_corrections": int(max_corrections),
            "max_cost": (float(max_cost) if max_cost else None),
            "status": "queued", "pid": None,
            "started_at": now, "updated_at": now, "heartbeat": now,
            "iterations": 0, "corrections": 0, "verdict": "", "phase": "",
            "result": "", "reason": "", "error": None, "session_file": None,
        }
        self.write(data)
        return data

    def write(self, data: dict[str, Any]) -> None:
        target = self.path(str(data["drive_id"]))
        data = {**data, "updated_at": time.time()}
        fd, temp_name = tempfile.mkstemp(prefix=target.stem + ".", suffix=".tmp",
                                         dir=target.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, target)
        finally:
            try:
                Path(temp_name).unlink()
            except FileNotFoundError:
                pass

    def get(self, drive_id: str) -> Optional[dict[str, Any]]:
        try:
            return cast(dict[str, Any],
                        json.loads(self.path(drive_id).read_text(encoding="utf-8")))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None

    def list(self) -> List[dict[str, Any]]:
        result: List[dict[str, Any]] = []
        for path in self.jobs_dir.glob("drive-*.json"):
            try:
                result.append(json.loads(path.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError):
                continue
        return sorted(result, key=lambda item: item.get("started_at", 0), reverse=True)

    def update(self, drive_id: str, **changes: Any) -> Optional[dict[str, Any]]:
        data = self.get(drive_id)
        if data is None:
            return None
        data.update(changes)
        self.write(data)
        return data

    def reconcile_stale(self, timeout: float = 180.0) -> int:
        """心跳超时且进程已死的 running/cancel_requested 任务标记为 failed。

        驱动任务默认心跳超时给得更宽 (180s) —— 长程任务单轮可能跑很久 (长视频
        渲染/大重构), 不能用后台任务的 90s 一刀切。
        """
        changed = 0
        now = time.time()
        for data in self.list():
            status = data.get("status")
            if status not in ("running", "cancel_requested"):
                continue
            heartbeat = float(data.get("heartbeat", data.get("updated_at", 0)) or 0)
            pid = data.get("pid")
            alive = _is_process_alive(int(pid)) if pid else False
            if now - heartbeat > timeout and not alive:
                self.update(data["drive_id"], status="failed",
                            error=f"驱动 worker 心跳超时 (>{timeout:.0f}s)")
                changed += 1
        return changed

    def request_cancel(self, drive_id: str) -> bool:
        """请求取消: 置 cancel_requested, worker 每轮检查到即优雅退出。"""
        data = self.get(drive_id)
        if data is None:
            return False
        if data.get("status") in ("done", "failed", "cancelled", "escalated",
                                  "deadline", "max_turns"):
            return False  # 已终态, 无需取消
        self.update(drive_id, status="cancel_requested")
        return True

    # ---------------------------------------------------------------- 中断恢复

    def recoverable(self) -> List[str]:
        """返回「可续跑」的中断任务 drive_id 列表。

        判据: 状态为 running 但其 pid 进程已不存在 (worker 崩溃/机器重启), 且
        任务尚未进入终态 —— 说明活干到一半断了, 可从断点续跑。failed/escalated
        等终态不算 (需人工判断是否值得续); queued 且无 pid 的也不算 (从未开跑)。
        """
        out: list[str] = []
        for data in self.list():
            if data.get("status") != "running":
                continue
            pid = data.get("pid")
            alive = _is_process_alive(int(pid)) if pid else False
            if not alive:
                out.append(str(data["drive_id"]))
        return out

    def mark_recovered(self, drive_id: str, pid: int) -> Optional[dict[str, Any]]:
        """续跑重启: 翻回 running 并写入新 worker pid / 心跳 (保留已累计进度)。

        与 BackgroundStore.mark_recovered 不同: 这里**不重置** iterations/corrections,
        因为续跑的意义就是接着上次的进度继续; started_at 也保留 (总耗时口径一致)。
        """
        return self.update(drive_id, status="running", pid=pid,
                           heartbeat=time.time())
