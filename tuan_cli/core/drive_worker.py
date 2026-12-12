"""长程驱动 worker 入口 (独立进程, 由 `/drive start` 拉起, 最长 24h)。

命令: ``python -m tuan_cli.core.drive_worker <drive_id> <home>``。

设计 (对齐 :mod:`tuan_cli.core.background_worker` 的进程模型):
  * 从 :class:`~tuan_cli.core.drive_store.DriveStore` 读取任务 → 状态/心跳落 manifest;
  * 用 :class:`~tuan_cli.core.loop_driver.LoopDriver` 驱动 Agent 连续推进目标,
    LoopGuard 自动检测并纠偏错误循环;
  * 每轮回写 manifest (iterations/corrections/verdict/heartbeat), 供 `/drive status`
    轮询 —— worker 与 CLI 是两个进程, 全靠 manifest 通信;
  * 每轮检查 cancel_requested → 优雅退出 (优雅收尾而非硬杀);
  * 任何异常都折叠为 failed 状态, worker 绝不静默消失 (防 manifest 卡 running)。
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

from .drive_store import DriveStore
from .loop_driver import LoopDriver
from ..config.loader import load_dotenv
from ..memory.sessions import SessionStore
from ..app import build_kernel, create_agent

log = logging.getLogger("tuan_cli.core.drive_worker")

#: 心跳看门狗刷新间隔 (秒)。单个 agent.run() 可能跑几分钟 (视频渲染/大重构),
#: 期间 LoopDriver 的 _emit 不触发, 心跳会停在上一轮 —— 看门狗线程负责在长回合
#: 期间周期刷新心跳, 让 /drive status 看到新鲜数据, 并能及时响应取消请求。
_HEARTBEAT_INTERVAL = 15.0


def run(drive_id: str, home: Path) -> int:
    store = DriveStore(home)
    job = store.get(drive_id)
    if job is None:
        return 2
    if job.get("status") == "cancel_requested":
        store.update(drive_id, status="cancelled", reason="启动前已被取消")
        return 0

    store.update(drive_id, status="running", pid=os.getpid(), heartbeat=time.time())
    goal = str(job.get("goal", ""))
    workspace = str(job.get("workspace", "."))
    max_hours = float(job.get("max_hours", 24.0))
    max_corrections = int(job.get("max_corrections", 5))
    # 成本上限 (美元): manifest 可选字段; None/0 = 不限制 (复用 router.budget_limit 语义)。
    _raw_cost = job.get("max_cost")
    max_cost = float(_raw_cost) if _raw_cost else None

    try:
        load_dotenv(home)
        kernel = build_kernel(profile=job.get("profile", "default"))
        config = kernel.require("config")
        config.home = home
        # 长程驱动默认放行常规操作 (否则 24h 任务每步都要人确认, 形同虚设);
        # 硬红线仍由安全引擎强制 (YOLO 不绕红线, 与全仓安全语义一致)。
        agent = create_agent(kernel, workspace, confirm=lambda _p: True)
    except Exception as exc:  # noqa: BLE001
        error = f"驱动 worker 初始化失败: {type(exc).__name__}: {exc}"
        traceback.print_exc()
        store.update(drive_id, status="failed", error=error, heartbeat=time.time())
        return 1

    # 会话日志: 逐轮 append 到 SessionStore (供 /drive logs 回看长程驱动做了什么)。
    session = SessionStore(home)
    store.update(drive_id, session_file=str(session.file))
    session.append("session.meta", {"kind": "drive", "drive_id": drive_id,
                                    "goal": goal, "started_at": job.get("started_at")})
    session.append("drive.start", {"drive_id": drive_id, "goal": goal,
                                   "max_hours": max_hours, "workspace": workspace})

    # 心跳看门狗: 后台线程周期刷新心跳 + 响应取消, 直到驱动结束 (见 _stop_event)。
    _stop_event = threading.Event()

    def _heartbeat_watchdog() -> None:
        while not _stop_event.wait(_HEARTBEAT_INTERVAL):
            try:
                current = store.get(drive_id)
                if current and current.get("status") == "cancel_requested":
                    # 长回合中收到取消 → 置位 cancel_event, 驱动器本轮结束即优雅退出。
                    try:
                        agent.cancel()
                    except Exception:  # noqa: BLE001
                        pass
                store.update(drive_id, heartbeat=time.time())
            except Exception as exc:  # noqa: BLE001
                log.debug("心跳看门狗刷新异常已忽略: %s", exc)

    watchdog = threading.Thread(target=_heartbeat_watchdog, name="drive-heartbeat",
                                daemon=True)
    watchdog.start()

    def _on_state(fields: dict) -> None:
        """每轮把驱动状态落 manifest + 会话日志 (供 /drive status 轮询 / logs 回看)。"""
        phase = fields.get("phase", "")
        iterations = int(fields.get("iterations", 0))
        corrections = int(fields.get("corrections", 0))
        verdict = str(fields.get("verdict", ""))
        evidence = str(fields.get("evidence", ""))
        update: dict = {
            "heartbeat": time.time(),
            "iterations": iterations,
            "corrections": corrections,
            "phase": phase,
            "verdict": verdict,
        }
        if evidence:
            update["evidence"] = evidence
        # 成本消耗 (供 /drive status 显示已花费 + 剩余额度); 字段缺省则不改。
        if "cost_spent" in fields:
            try:
                update["cost_spent"] = round(float(fields["cost_spent"] or 0.0), 4)
            except (TypeError, ValueError):
                pass
        # 优雅取消: 驱动器检查 agent.cancel_event; 这里把 cancel_requested
        # 翻译成 cancel_event 置位 (worker 与驱动器解耦)。
        current = store.get(drive_id)
        if current and current.get("status") == "cancel_requested":
            try:
                agent.cancel()
            except Exception:  # noqa: BLE001
                pass
        store.update(drive_id, **update)
        # 逐轮会话日志: 记录每轮的相位/判别结论/证据, 供 /drive logs 回看
        # 长程驱动到底是怎么推进 / 在哪一步卡住被纠偏的。
        try:
            session.append("drive.turn", {
                "drive_id": drive_id, "iterations": iterations,
                "corrections": corrections, "phase": phase, "verdict": verdict,
                "evidence": evidence,
            })
        except Exception as exc:  # noqa: BLE001
            log.debug("逐轮会话日志写入异常已忽略: %s", exc)

    try:
        # 中断续跑: 若 manifest 已有 prior progress (iterations>0), 说明是上次中断后
        # 重启 —— 传 resume_from 让驱动器首轮就「接着上次继续」而非从头开始。
        prior_iter = int(job.get("iterations", 0) or 0)
        resume_from: Optional[dict] = None
        if prior_iter > 0:
            resume_from = {"iterations": prior_iter,
                           "corrections": int(job.get("corrections", 0) or 0)}
            try:
                session.append("drive.resume", {
                    "drive_id": drive_id, "resumed_from_iterations": prior_iter,
                })
            except Exception as exc:  # noqa: BLE001
                log.debug("续跑会话日志写入异常已忽略: %s", exc)
        driver = LoopDriver(
            agent, goal, workspace=workspace, max_hours=max_hours,
            max_corrections=max_corrections, max_cost=max_cost,
            state_cb=_on_state, stream=False, resume_from=resume_from,
        )
        result = driver.run()
        store.update(drive_id, status=result.status,
                     iterations=result.iterations, corrections=result.corrections,
                     result=result.last_output[:8000], reason=result.reason,
                     heartbeat=time.time())
        try:
            session.append("drive.end", {
                "drive_id": drive_id, "status": result.status,
                "iterations": result.iterations, "corrections": result.corrections,
                "reason": result.reason,
            })
        except Exception as exc:  # noqa: BLE001
            log.debug("收尾会话日志写入异常已忽略: %s", exc)
        return 0 if result.status in ("done", "deadline", "max_turns",
                                       "cancelled", "over_budget") else 1
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
        store.update(drive_id, status="failed", error=error, heartbeat=time.time())
        return 1
    finally:
        # 无论正常结束还是异常, 都停掉心跳看门狗线程 (daemon 线程, 进程退出也会带掉,
        # 但显式 set 让它在长回合中也能及时退出)。
        _stop_event.set()


def main() -> int:
    if len(sys.argv) != 3:
        return 2
    return run(sys.argv[1], Path(sys.argv[2]))


if __name__ == "__main__":
    raise SystemExit(main())
