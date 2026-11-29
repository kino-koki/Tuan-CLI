"""Watchdog —— 独立巡检会话, 监控进展并介入异常。

对标 DeepSeek Super-agent 的外部 Watchdog:
- 在主架构之外设置独立 Watchdog Session, 形成外部控制回路;
- 不仅监控接口报错、状态恢复失败等基础设施问题;
- 还会通过模型判断 Worker 是否取得实质进展、执行方向是否偏离目标;
- 发现异常时介入修复 (重启卡住的 Worker / 标记失败 / 触发重试)。

与 Router/Worker 不同, Watchdog 是**外部监督者**, 不参与正常任务流。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .models import TicketStatus

log = logging.getLogger(__name__)


class Watchdog:
    """周期巡检所有 Worker 与工单, 检测停滞/异常并介入。

    判据:
    - 接口错误/状态恢复失败 (infra errors);
    - Worker 长时间无实质进展 (stall);
    - 执行方向偏离目标 (由注入的 judge_fn 用模型判断, 可选);
    - 超时未完成 (max_runtime)。
    """

    def __init__(
        self,
        router: Any = None,
        worker_pool: Any = None,
        interval: float = 15.0,
        stall_seconds: float = 300.0,
        max_runtime: float = 1800.0,
        judge_fn: Optional[Callable[[Any], dict[str, Any]]] = None,
        heal_fn: Optional[Callable[[str, str], str]] = None,
        enabled: bool = True,
        intervene_cooldown: float = 600.0,
        max_log: int = 200,
    ) -> None:
        self.router = router
        self.worker_pool = worker_pool
        self.interval = interval
        self.stall_seconds = stall_seconds
        self.max_runtime = max_runtime
        self.judge_fn = judge_fn     # 模型判断方向/进展 (可选)
        self.heal_fn = heal_fn       # 修复动作 (可选)
        self.enabled = enabled
        # 介入冷却: 同一 (kind, ticket_id) 在窗口内只介入一次。
        # 否则停滞/blocked 的工单每轮巡检 (默认 15s) 都被重复介入 ——
        # interventions 计数虚高、_log 膨胀、ticket.progress 每轮被覆盖。
        self.intervene_cooldown = intervene_cooldown
        self._last_intervene: dict[tuple[str, str], float] = {}
        self._max_log = max_log
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._checks = 0
        self._interventions = 0
        self._log: list[dict[str, Any]] = []

    # ---------------------------------------------------------- 生命周期

    def start(self) -> None:
        if not self.enabled:
            return
        self._thread = threading.Thread(target=self._loop, name="superagent-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.check_once()
            except Exception:  # noqa: BLE001
                log.exception("watchdog check failed")
            self._stop.wait(self.interval)

    # ---------------------------------------------------------- 巡检

    def check_once(self) -> list[dict[str, Any]]:
        """执行一轮巡检, 返回本轮发现的问题列表。"""
        self._checks += 1
        findings: list[dict[str, Any]] = []
        if self.worker_pool is None:
            return findings
        now = time.time()
        for w in self.worker_pool.status():
            if not w["alive"]:
                continue
            ticket_id = w["ticket_id"]
            elapsed = w["elapsed"]
            progress = w["progress"]
            # 超时
            if elapsed > self.max_runtime:
                finding = self._intervene(
                    "timeout", ticket_id, f"Worker {w['worker_id']} 运行超过 {self.max_runtime:.0f}s",
                    context={"worker_id": w["worker_id"], "elapsed": elapsed,
                             "progress": progress, "progress_age": w.get("progress_age")}
                )
                findings.append(finding)
                continue
            # 停滞: 距上次实质进展超过阈值 (基于时间戳, 而非"有无 progress 字符串"——
            # 能抓住"卡在同一进度消息"的真实停滞, 也不误判刚有进展的 worker)。
            progress_age = w.get("progress_age", elapsed)
            if progress_age > self.stall_seconds:
                finding = self._intervene(
                    "stall", ticket_id,
                    f"Worker {w['worker_id']} 停滞 {progress_age:.0f}s 无实质进展",
                    context={"worker_id": w["worker_id"], "elapsed": elapsed,
                             "progress": progress, "progress_age": progress_age}
                )
                findings.append(finding)
                continue
            # 模型判断方向 (可选, 每 N 轮做一次避免开销)
            if self.judge_fn is not None and self._checks % 10 == 0:
                try:
                    verdict = self.judge_fn(w)
                    if verdict.get("off_track"):
                        finding = self._intervene(
                            "off_track", ticket_id, verdict.get("reason", "方向偏离目标"),
                            context={"worker_id": w["worker_id"], "elapsed": elapsed,
                                     "progress": progress, "progress_age": w.get("progress_age"),
                                     "verdict": verdict}
                        )
                        findings.append(finding)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Watchdog.check_once(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        # 工单层面的异常状态巡检 (BLOCKED 长时间无人处理)
        if self.router is not None:
            for t in self.router.ticket_summary():
                if t["status"] == "blocked" and (now - t["updated_at"] > self.stall_seconds):
                    finding = self._intervene(
                        "blocked_stale", t["ticket_id"], "工单长期受阻, 需要人工资源或决策"
                    )
                    findings.append(finding)
        # 冷却期内的重复介入不上报为本轮 finding (仍记录在 _log 供排查,
        # 但不计入 interventions 计数, 也不重复改工单状态)。
        return [f for f in findings if not f.get("suppressed")]

    def _intervene(self, kind: str, ticket_id: str, reason: str,
                   context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """介入: 记录 + 触发修复 (heal_fn 若提供)。

        注入 Worker 现场上下文 (worker_id/elapsed/progress_age/progress),
        使修复动作能精准定位"哪个 worker 卡住、卡了多久、卡在什么进度",
        而非仅凭 ticket_id 泛泛修复。

        冷却去重: 同一 (kind, ticket_id) 在 intervene_cooldown 秒内只
        真正介入一次。否则持续卡死的 Worker 每轮巡检 (默认 15s) 都被
        重复介入 —— interventions 计数虚高、工单 progress 每轮被覆盖、
        _log 无限膨胀。冷却期内的重复发现仅记 suppressed 日志, 不计数、
        不触发 heal、不改工单状态。
        """
        now = time.time()
        key = (kind, ticket_id)
        last = self._last_intervene.get(key, 0.0)
        suppressed = (now - last) < self.intervene_cooldown
        entry: dict[str, Any] = {
            "kind": kind,
            "ticket_id": ticket_id,
            "reason": reason,
            "time": now,
            "healed": False,
            "suppressed": suppressed,
        }
        if context:
            entry["context"] = context
        if suppressed:
            self._log.append(entry)
            self._trim_log()
            return entry

        self._last_intervene[key] = now
        self._interventions += 1
        if self.heal_fn is not None:
            try:
                # 向后兼容: 优先传三参, 若 heal_fn 只接受两参则回退 (设计内降级)。
                try:
                    note = self.heal_fn(kind, ticket_id, dict(context) if context else None)
                except TypeError:
                    note = self.heal_fn(kind, ticket_id)
                entry["healed"] = True
                entry["note"] = note
            except Exception as exc:  # noqa: BLE001
                entry["note"] = f"修复失败: {exc}"
        self._log.append(entry)
        self._trim_log()
        # 同步到 Router 工单状态
        if self.router is not None:
            ticket = self.router.tickets.get(ticket_id)
            if ticket is not None:
                if kind in ("timeout", "stall", "off_track"):
                    ticket.status = TicketStatus.RETRYING
                    ticket.progress = f"Watchdog 介入: {reason}"
                elif kind == "blocked_stale":
                    ticket.status = TicketStatus.BLOCKED
                    ticket.progress = f"Watchdog: {reason}"
                ticket.updated_at = now
        log.warning("watchdog intervene: %s ticket=%s reason=%s", kind, ticket_id, reason)
        return entry

    def _trim_log(self) -> None:
        """日志容量上限: 长跑会话中 _log 无限增长会拖慢 metrics() 的切片。"""
        if len(self._log) > self._max_log:
            del self._log[: len(self._log) - self._max_log]

    # ---------------------------------------------------------- 状态

    def metrics(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "checks": self._checks,
            "interventions": self._interventions,
            "recent": self._log[-10:],
        }
