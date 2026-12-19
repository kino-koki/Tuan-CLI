"""SuperAgent 引擎 —— 把 Router / Worker / EventBus / Watchdog / StateStore 组装起来。

对标 DeepSeek Super-agent 的完整系统:
- 双层架构: Router (承接交互/分派) + WorkerPool (隔离并发执行);
- 事件驱动: EventBus 接收 Trigger, 程序层过滤, 模型研判, 订阅直通;
- 主动: 两级过滤 + 投机执行 (speculative execution);
- 持久: StateStore 落盘 + 重启恢复 + Watchdog 自愈;
- 面向人的交互: Panel 展示待办, 异步 ReAct (Worker 后台跑, 前台继续收消息)。

用法:
    agent = SuperAgent(home="~/.tuan", agent=main_agent)
    agent.start()
    agent.ingest(Trigger(...))       # 外部事件进入
    agent.ingest_text("群聊", "有人在群里说: 这个 bug 能修吗")  # 便捷入口
    panel = agent.panel.render()
    agent.stop()
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .events import EventBus, ProgramRule
from .models import (
    EventStatus,
    EventSource,
    Ticket,
    TicketStatus,
    Trigger,
    TriggerKind,
    TriggerSource,
    WorkMode,
)
from .panel import Panel, PanelItem
from .router import Router
from .store import StateStore
from .watchdog import Watchdog
from .worker import Worker, WorkerPool

log = logging.getLogger(__name__)


import re

# 投机价值判定: 最小实质产出长度 (低于此视为"无实质产出", 交付方放弃)。
# 3 字 "ok" / 纯标点不算交付内容; "修复方案: ..." 这类实质产出通常远超此长度。
MIN_VALUABLE_LEN = 12

# 投机执行记录保留上限: 超出后裁剪最旧的终态条目 (running 保留)。
# 长时间运行 (TUI 常驻) 下 _speculative 若无限增长会内存膨胀, 类似
# WorkerPool 的终态 Worker 裁剪; 终态 (done/failed/skipped) 不再变化,
# 裁剪只丢弃历史, 不影响投机语义。
MAX_SPECULATIVE_RECORDS = 100


def _looks_like_error(result: str) -> bool:
    """投机结果价值判定: 异常信息 (Traceback / 错误行) 视为无价值。

    「有价值再交付, 无价值直接放弃」的判别函数。改进点:
    - 扫描完整字符串 (原实现只看前 200 字), 抓 Traceback 头 + 错误类型行,
      避免"错误信息在末尾"漏判;
    - 用错误行模式 (``XxxError: msg`` / 行首 ``File "...", line N``) 而非裸
      "error" 词, 避免误伤正常文案 (如 "no error handling");
    - 独立于长度检查: 短错误信息 (如 "失败: 超时") 也应判错, 长度检查
      (MIN_VALUABLE_LEN) 由调用处负责, 只用于排除"正常但太短"的产出。
    """
    if not result:
        return False
    s = result
    # 1) Python Traceback 头 (整串扫描, 不限前 200 字)
    if "Traceback (most recent call last)" in s:
        return True
    # 2) 错误类型行: ``XxxError: msg`` / ``XxxException: msg`` (行首或缩进后)
    err_pat = re.compile(r"(?:^|\n)\s*[A-Z][A-Za-z0-9]*(?:Error|Exception)\s*:\s*\S", re.M)
    if err_pat.search(s):
        return True
    # 3) 失败/异常关键词 (仅当出现在前几行的行首, 有错误上下文)
    for ln in s.splitlines()[:5]:
        low = ln.strip().lower()
        if low.startswith(("error:", "exception:", "error(", "失败", "异常")):
            return True
    return False


class SuperAgent:
    """Super-Agent 引擎主入口。

    组装全部模块并管理生命周期 (start / stop)。
    真实模型执行通过注入 runner 工厂实现; 无注入时用默认占位 runner
    (适合测试/离线, 只验证调度与协作, 不执行真实任务)。
    """

    def __init__(
        self,
        home: str | Path = "~/.tuan",
        agent: Any = None,                     # 主 Agent (Router 模型研判用)
        work_mode: WorkMode = WorkMode.OBSERVE,
        max_workers: int = 5,
        max_speculative: int = 3,
        spec_timeout: float = 120.0,           # 投机执行超时 (秒): 超时视为无价值放弃
        workdir_root: Optional[str] = None,
        make_runner: Optional[Callable[[], Callable[[Any, Worker], str]]] = None,
        assess_fn: Optional[Callable[[Trigger], dict[str, Any]]] = None,
        watchdog_enabled: bool = True,
        persist: bool = True,
    ) -> None:
        self.home = str(Path(home).expanduser())
        self.agent = agent
        self.work_mode = work_mode
        self.max_workers = max_workers
        self.max_speculative = max_speculative
        self.spec_timeout = spec_timeout
        # 投机执行并发上限 (信号量): 超限直接放弃, 投机本就是"有价值再交付,
        # 无价值放弃", 资源紧张时放弃是正确语义, 防止无限起线程耗尽资源。
        self._spec_sem = threading.BoundedSemaphore(max_speculative)
        self.workdir_root = workdir_root or (os.getcwd())
        self.persist = persist

        # 持久化 (先建, 供各模块使用)
        self.store = StateStore(self.home) if persist else None

        # 事件总线 + 程序层规则
        self.bus = EventBus()

        # Router (研判 + 分派)
        # 投机执行接入: Router 研判到"不接单但有讨论/缺陷价值"的事件时,
        # 调用 speculate (静默复现并修复)。这里用闭包注入, 让 Router 只依赖
        # 可注入回调, 不耦合 SuperAgent 内部; 无投机需求时可传 None。
        self.router = Router(
            agent=agent,
            work_mode=work_mode,
            assess_fn=assess_fn,
            speculate_fn=lambda prompt, title: self.speculate(prompt, title=title),  # type: ignore[arg-type]
        )
        self.router._store = self.store   # 工单动作落盘 (accept/retry/reply)
        # 跨任务上下文回填: 重启后从 StateStore 恢复 recent_context() 可用。
        self.router.restore_context()

        # WorkerPool (并发隔离执行)
        # 若绑定了真实主 Agent 且未显式注入 runner, 默认用主 Agent 执行任务
        # (Super-Agent 与 Tuan-CLI 的融合: Worker 通过 agent.run() 跑真实任务)。
        if make_runner is None and agent is not None:
            make_runner = self._default_make_runner(agent)
        self.workers = WorkerPool(
            router=self.router,
            max_workers=max_workers,
            workdir_root=self.workdir_root,
            make_runner=make_runner,
            bus=self.bus,   # 订阅直通: Worker 注册到总线, Thread 后续事件直达 Worker
        )
        self.router.attach(self.workers, self.bus)
        self.bus.set_router(self.router)

        # Watchdog (外部监督)
        # 默认自愈: 停滞/超时/方向偏离的 Worker 被协作式终止 (此前 Watchdog
        # 只记录并标记 RETRYING, 却无人真正停止卡住的执行 —— 自愈缺口)。
        self.watchdog = Watchdog(
            router=self.router,
            worker_pool=self.workers,
            enabled=watchdog_enabled,
            heal_fn=self._watchdog_heal,
        )

        # Panel (人机交互)
        self.panel = Panel(self.router)

        # 状态跟踪
        self._started = False
        self._lock = threading.RLock()
        self._speculative: list[dict[str, Any]] = []   # 投机执行记录
        self._recovered = 0
        # 投机执行结果回调 (TUI 挂钩用): fn(entry_dict) —— 完成/失败时触发一次。
        self._on_speculate_result: Optional[Callable[[dict[str, Any]], None]] = None

    # ---------------------------------------------------------- 生命周期

    def start(self) -> None:
        """启动 Super-Agent (Watchdog + 恢复未完成工单)。"""
        if self._started:
            return
        self._started = True
        self.watchdog.start()
        self._recover_pending()
        log.info("superagent started: mode=%s max_workers=%d",
                 self.work_mode.value, self.max_workers)

    def stop(self) -> None:
        """停止 Super-Agent (协作式终止全部存活 Worker + 停 Watchdog)。"""
        self.watchdog.stop()
        try:
            # shutdown 内部: 请求全部 Worker 协作式终止 + join 线程 + 清空注册表。
            # 原实现仅遍历 stop() 不 join (daemon 线程随解释器强杀, 不等待退出),
            # 可能仍在写状态/回调时进程退出。
            self.workers.shutdown()
        except Exception as exc:  # noqa: BLE001
            log.warning("SuperAgent.stop(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        self._started = False

    def is_running(self) -> bool:
        return self._started

    # ---------------------------------------------------------- Watchdog 自愈

    def _watchdog_heal(self, kind: str, ticket_id: str,
                       context: Optional[dict[str, Any]] = None) -> str:
        """默认 Watchdog 自愈动作: 协作式终止卡住的执行。

        此前 Watchdog 发现停滞/超时/方向偏离后只记录 + 标记工单 RETRYING,
        却没有真正停止卡住的 Worker —— 卡死线程继续占 Worker 名额, 重试
        也无从开始。此自愈补上缺失动作:
        - timeout/stall/off_track: 请求对应 Worker 协作式终止 (stop_ticket),
          让执行真正停下, 工单进入可重试路径;
        - blocked_stale: 工单长期受阻需人工, 不终止 (非执行卡死), 仅提示。
        返回描述性 note, 供 Watchdog entry 记录。
        """
        if kind in ("timeout", "stall", "off_track"):
            stopped = self.workers.stop_ticket(ticket_id)
            if stopped:
                return (f"自愈: 已请求停止卡住的 Worker (kind={kind}), "
                        f"工单可重试; worker={context.get('worker_id') if context else '?'}")
            return f"自愈: 无存活 Worker 需停止 (kind={kind}); 工单已标记可重试"
        # blocked_stale: 不终止, 等待人工资源/决策 (非执行卡死)。
        return f"自愈: {kind} 需人工资源/决策, 保持 BLOCKED 等待处理"

    # ---------------------------------------------------------- 事件入口

    def on_event(self, trg: Trigger) -> EventStatus:
        """外部事件入口 (EventSource.emit 调用)。"""
        return self.bus.emit(trg)

    def ingest(self, trg: Trigger) -> EventStatus:
        return self.on_event(trg)

    def ingest_text(self, source: str, content: str,
                    sender: str = "", kind: TriggerKind = TriggerKind.MESSAGE) -> Trigger:
        """便捷入口: 从文本直接构造 Trigger 并投递。"""
        src = TriggerSource(source) if source in TriggerSource._value2member_map_ else TriggerSource.UNKNOWN
        trg = Trigger(kind=kind, source=src, channel=source, content=content, sender=sender)
        self.on_event(trg)
        return trg

    def observe_text(self, content: str, sender: str = "",
                     source: str = "local") -> None:
        """记录用户/外部对话为跨任务上下文 (不研判、不开单)。

        Super-Agent 与 Tuan-CLI 交互界面的融合点: 用户在前台对话区发的消息
        已由主 Agent 直接处理 (agent.run), 不能再喂给 Router 开单 (否则双份
        执行工具)。因此这里只把消息**记录为 Router 的跨任务上下文**, 让之后
        到来的外部事件 (PR/CI/群聊) 在研判时有对话背景可依。
        """
        self.router.observe(content, sender=sender, source=source)

    def recent_context(self, limit: int = 10) -> list[dict[str, Any]]:
        """最近对话上下文快照 (TUI / CLI 状态展示用)。"""
        return self.router.recent_context(limit=limit)

    # ---------------------------------------------------------- 投机执行

    @staticmethod
    def _default_make_runner(agent: Any) -> Callable[[], Callable[[Any, Worker], str]]:
        """默认 runner 工厂: 用绑定的主 Agent 执行 Worker 任务。

        真实融合点 —— Super-Agent 的 Worker 通过主 Agent 的 ``run()`` 跑任务,
        复用同一套模型/工具/安全策略, 而不再只跑占位逻辑。Worker 可调用
        ``drain_events()`` 拉取订阅直通的新事件 (异步 ReAct 的新输入)。
        """
        def _factory() -> Callable[[Any, Worker], str]:
            def _runner(ticket: Any, worker: Worker) -> str:
                prompt = ticket.prompt or ticket.title
                worker.report_progress(f"开始: {ticket.title[:40]}")

                # 异步 ReAct 输入环: 工单声明了需要用户回答的问题时,
                # Worker 先挂起等答复 (request_input), 答复到达后并入 prompt
                # 再继续执行 —— 后台跑, 前台收消息, 需要人时挂起, 回复后恢复。
                ask = ticket.meta.get("ask")
                if ask:
                    replies = worker.request_input(str(ask))
                    if replies:
                        reply_text = replies[-1].content
                        prompt = f"{prompt}\n[用户答复] {reply_text}"
                        worker.report_progress(f"已收到答复: {reply_text[:60]}")
                    elif worker.should_stop:
                        return "已取消 (Super-Agent stop)"
                    else:
                        worker.report_progress("等待输入超时, 继续按原 prompt 执行")

                _throttle = {"last": 0.0}

                def _on_token(tok: str) -> None:
                    # 每个 token 都是实质活动: 刷新 Watchdog 停滞判据的时间戳,
                    # 即使节流未命中上报, 稳定慢速流也不会被误判为停滞。
                    worker.note_activity()
                    # 流式 token 汇入 progress 并节流上报 (供 Watchdog 判断实质进展,
                    # 也把"正在生成"的进展推回 TUI 对话区, 而非只写私有缓冲)。
                    worker._progress = (worker._progress + tok)[-120:]
                    now = time.monotonic()
                    if now - _throttle["last"] >= 0.8:
                        _throttle["last"] = now
                        try:
                            worker.report_progress(f"生成中… {worker._progress[-60:]}")
                        except Exception as exc:  # noqa: BLE001 - 进度上报失败不阻断任务
                            log.warning("SuperAgent._on_token(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

                try:
                    # 协作式终止: 任务开跑前先看是否已被 stop()
                    if worker.should_stop:
                        return "已取消 (Super-Agent stop)"
                    # 会话隔离: 每个工单独立 session_id, 不污染主会话。
                    # 优先流式 (on_token 实时进度), 旧签名/失败降级为整轮返回。
                    try:
                        result = agent.run(
                            prompt, stream=True, on_token=_on_token,
                            session_id=f"superagent-{ticket.ticket_id}"
                        )
                    except TypeError:
                        result = agent.run(prompt, stream=False)
                except Exception as exc:  # noqa: BLE001
                    # 流式执行失败: 尝试整轮降级 (有些实现 stream=True 未完整支持)
                    try:
                        result = agent.run(prompt, stream=False)
                    except Exception:
                        raise exc
                result = result or ""
                # 订阅直通的新事件 (若 Worker 执行逻辑需要继续处理)
                events = worker.drain_events()
                if events:
                    extra = "\n".join(f"- {e.sender}: {e.content[:60]}" for e in events[:5])
                    result = result + (f"\n[后续事件]\n{extra}" if result else extra)
                return result
            return _runner
        return _factory

    def speculate(self, prompt: str, title: str = "",
                  context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """投机执行: 后台提前尝试, 有价值再交付, 无价值直接放弃。

        对标 DeepSeek「静默复现并修复」: 收到会议邀约先查日程冲突/搜集背景/
        准备回复草稿; 群聊讨论问题时尝试复现故障、寻找修复方案。
        """
        spec_id = f"spec-{uuid.uuid4().hex[:8]}"
        entry: dict[str, Any] = {
            "id": spec_id,
            "title": title or prompt[:50],
            "prompt": prompt,
            "status": "running",
            "context": context or {},
            "created_at": time.time(),
            "result": "",
            "valuable": False,
        }
        # 并发上限: 非阻塞获取信号量, 超限直接放弃 (投机不占关键资源,
        # 资源紧张时放弃是"无价值直接放弃"语义的自然延伸)。
        if not self._spec_sem.acquire(blocking=False):
            entry["status"] = "skipped"
            entry["result"] = f"投机并发已达上限 ({self.max_speculative}), 放弃"
            entry["valuable"] = False
            with self._lock:
                self._speculative.append(entry)
                self._prune_speculative()
            return entry
        with self._lock:
            self._speculative.append(entry)
            self._prune_speculative()

        # 信号量释放幂等: 投机可能因超时在定时器线程提前释放, 主线程 finally
        # 也可能释放 —— 用标志 + 锁保证恰好一次 (BoundedSemaphore 超上限会抛错)。
        def _release_slot_once() -> None:
            with self._lock:
                if entry.get("_sem_released"):
                    return
                entry["_sem_released"] = True
            self._spec_sem.release()

        def _deliver_once() -> None:
            # 交付闭环: 恰好一次, 失败兜底 (failed/timeout 也触发, valuable=False,
            # 供 TUI 挂钩决定"有价值再交付, 无价值直接放弃")。
            if entry.get("_delivered"):
                return
            entry["_delivered"] = True
            cb = self._on_speculate_result
            if cb is not None:
                try:
                    cb(dict(entry))
                except Exception as exc:  # noqa: BLE001 - 展示回调绝不阻断投机线程
                    log.warning("SuperAgent._run(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

        def _run() -> None:
            worker: Optional[Worker] = None
            timer: Optional[threading.Timer] = None
            try:
                runner = self.workers._make_runner()
                # 投机用临时 Ticket
                from .models import Ticket
                ticket = Ticket(title=entry["title"], prompt=prompt,
                                authorization="inferred")
                worker = Worker(worker_id=f"spec-{uuid.uuid4().hex[:6]}", ticket=ticket,
                                run_fn=runner, report_callback=lambda w_id, r: None)
                # 投机超时: 模型/工具挂起时不能无限占用信号量名额。
                # 超时触发 worker.stop() (协作式终止) 并标记 timeout 无价值放弃;
                # 若 run_fn 不检查 should_stop, 线程仍可能挂起 (daemon, 进程退出回收),
                # 但信号量已释放, 投机并发上限不被卡死。
                if self.spec_timeout > 0:
                    def _on_timeout() -> None:
                        # 竞态保护: 执行线程可能恰在定时器触发瞬间已完成并置
                        # status="done" (结果已交付)。此时超时不应再改写成
                        # timeout —— 否则已展示的"投机执行完成"会被记录覆盖成
                        # "超时放弃", 且信号量已由 finally 释放。
                        if entry.get("status") == "done":
                            return
                        try:
                            if worker is not None:
                                worker.stop()
                        except Exception as exc:  # noqa: BLE001
                            log.debug("投机执行超时清理 worker 失败: %s", exc)
                        entry["status"] = "timeout"
                        entry["result"] = f"投机执行超过 {self.spec_timeout:.0f}s, 放弃"
                        entry["valuable"] = False
                        _release_slot_once()
                        _deliver_once()
                    timer = threading.Timer(self.spec_timeout, _on_timeout)
                    timer.daemon = True
                    timer.start()
                result = runner(ticket, worker)
                # 竞态保护: 超时定时器可能已在 worker.stop() 后触发并置
                # status="timeout" (信号量已释放、交付已送达)。若执行线程此刻
                # 才返回, 不能再把终态覆盖成 "done" —— 否则 _speculative 记录
                # 与已交付的 TUI 回调矛盾 (已告知用户"超时放弃", 记录却写
                # "done/valuable"), 且迟到结果会冒充完整交付。
                if entry.get("status") == "timeout":
                    entry["result"] = result or ""
                    return
                entry["result"] = result or ""
                entry["status"] = "done"
                # 价值判定: 有实质产出 (长度达标且非错误信息) 才算有价值,
                # 空/纯垃圾/异常信息视为无价值, 交付方放弃。
                entry["valuable"] = (
                    len((entry["result"] or "").strip()) >= MIN_VALUABLE_LEN
                    and not _looks_like_error(entry["result"])
                )
            except Exception as exc:  # noqa: BLE001
                entry["status"] = "failed"
                entry["result"] = f"{type(exc).__name__}: {exc}"
                entry["valuable"] = False
            finally:
                if timer is not None:
                    timer.cancel()
                _release_slot_once()
                _deliver_once()
                # 终态已写 (done/failed/timeout), 裁剪旧记录防内存膨胀。
                # 持锁: status() 并发遍历 _speculative 时保持一致。
                with self._lock:
                    self._prune_speculative()

        t = threading.Thread(target=_run, name=f"superagent-spec-{spec_id}", daemon=True)
        t.start()
        return entry

    def _prune_speculative(self) -> None:
        """裁剪投机记录到上限 (保留最近, running 永不裁)。

        仅在持 ``self._lock`` 时调用 (speculate 入队 / _run 终态)。
        """
        if len(self._speculative) <= MAX_SPECULATIVE_RECORDS:
            return
        # 裁剪最旧的终态条目 (done/failed/skipped), running 与最新保留。
        doomed: list[int] = []
        for i, s in enumerate(self._speculative):
            if s.get("status") not in ("running",):
                doomed.append(i)
            if len(self._speculative) - len(doomed) <= MAX_SPECULATIVE_RECORDS:
                break
        for i in reversed(doomed):
            self._speculative.pop(i)

    # ---------------------------------------------------------- 恢复

    def _recover_pending(self) -> None:
        """主进程重启后, 恢复未完成工单 (按原状态区分恢复策略)。

        语义区分:
        - PENDING (从未开始执行): 保持 PENDING, 恢复 = 重新派工, 无需 RETRYING;
        - RUNNING / RETRYING / BLOCKED (中断中): 置 RETRYING, 附恢复说明,
          执行端先检查外部状态 (目录/Git/平台) 再决定如何继续, 避免重复执行。
        """
        if self.store is None:
            return
        for ticket in self.store.pending_tickets():
            if ticket.status == TicketStatus.PENDING:
                # 从未执行: 保持 PENDING, 恢复即重新派工, 不标 RETRYING。
                note = self._recovery_note(ticket)
                ticket.progress = f"已从上次运行恢复 (尚未开始): {note}"
                self.store.save_ticket(ticket)
                self._recovered += 1
                log.info("superagent re-dispatched pending ticket %s: %s", ticket.ticket_id, note)
                continue
            # 中断中 (RUNNING/RETRYING/BLOCKED): 先检查外部状态再继续, 避免重复执行。
            note = self._recovery_note(ticket)
            ticket.progress = f"已从上次运行恢复 (中断于运行中): {note}"
            ticket.status = TicketStatus.RETRYING
            self.store.save_ticket(ticket)
            self._recovered += 1
            log.info("superagent recovered ticket %s: %s", ticket.ticket_id, note)

    @staticmethod
    def _recovery_note(ticket: Any) -> str:
        """为恢复的工单生成说明 (先检查外部状态, 避免重复执行)。"""
        parts = []
        if ticket.workdir:
            parts.append(f"检查工作目录 {ticket.workdir} 的当前状态")
        parts.append("检查 Git 历史与远端平台 (如 PR 是否已推送) 再决定如何继续")
        if ticket.meta.get("external_id"):
            parts.append(f"外部对象 {ticket.meta['external_id']} 需核对幂等")
        return "; ".join(parts) if parts else "检查执行环境后继续"

    # ---------------------------------------------------------- 事件源注册

    def add_source(self, source: EventSource) -> None:
        """注册外部事件源 (IM/GitHub/文件监视等)。"""
        self.bus.add_source(source)

    def add_rule(self, rule: ProgramRule) -> None:
        """添加程序层过滤规则。"""
        self.bus.add_rule(rule)

    # ---------------------------------------------------------- 工单动作 (人机交互)

    def accept_ticket(self, ticket_id: str) -> Optional[Ticket]:
        """验收工单: REVIEW → DONE (结果已采纳)。"""
        ticket = self.router.accept_ticket(ticket_id)
        if ticket is not None:
            log.info("superagent accept: %s", ticket_id)
        return ticket

    def retry_ticket(self, ticket_id: str) -> Optional[Ticket]:
        """重试工单: FAILED/BLOCKED → 重新分派。"""
        ticket = self.router.retry_ticket(ticket_id)
        if ticket is not None:
            log.info("superagent retry: %s", ticket_id)
        return ticket

    def reply_ticket(self, ticket_id: str, reply: str) -> Optional[Ticket]:
        """回答 NEEDS_INPUT 工单 (把答复注入)。"""
        ticket = self.router.reply_ticket(ticket_id, reply)
        if ticket is not None:
            log.info("superagent reply: %s", ticket_id)
        return ticket

    # ---------------------------------------------------------- 状态查询

    def status(self) -> dict[str, Any]:
        return {
            "started": self._started,
            "work_mode": self.work_mode.value,
            "max_workers": self.max_workers,
            "router": self.router.metrics(),
            "workers": self.workers.status(),
            "active_workers": self.workers.active_count(),
            "watchdog": self.watchdog.metrics(),
            "event_bus": self.bus.status_counts(),
            "context": {
                "observed": len(self.router.recent_context(limit=1000)),
                "recent": self.router.recent_context(limit=5),
            },
            "panel": [i.to_dict() for i in self.panel.build()],
            "speculative": self._speculative_snapshot(),
            "speculative_stats": self._speculative_stats(),
            "recovered": self._recovered,
            "store": self.store.stats() if self.store else None,
        }

    def _speculative_snapshot(self) -> list[dict[str, Any]]:
        """投机记录快照 (锁内拷贝, 避免与 _run 线程改写字段并发读取撕裂)。"""
        with self._lock:
            return [dict(s) for s in self._speculative]

    def _speculative_stats(self) -> dict[str, Any]:
        """投机统计 (锁内聚合, 与 append/裁剪/终态改写互斥)。"""
        with self._lock:
            return {
                "limit": self.max_speculative,
                "running": sum(1 for s in self._speculative if s["status"] == "running"),
                "done": sum(1 for s in self._speculative if s["status"] == "done"),
                "failed": sum(1 for s in self._speculative if s["status"] == "failed"),
                "skipped": sum(1 for s in self._speculative if s["status"] == "skipped"),
                "valuable": sum(1 for s in self._speculative if s.get("valuable")),
            }

    def summary(self) -> str:
        """一行摘要 (状态栏用)。"""
        active = self.workers.active_count()
        needs = len(self.panel.needs_human())
        return f"Super-Agent: {active} worker 运行中 · {needs} 项待你处理"

    def render_panel(self) -> str:
        rendered: str = self.panel.render()
        return rendered
