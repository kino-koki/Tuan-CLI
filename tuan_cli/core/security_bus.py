"""安全事件总线 (Security Event Bus) —— 统一安全审计流。

将安全引擎、网络守卫、MCP 安全加固器、分类器的所有决策汇聚到一个事件流,
实现:
1. **统一审计**: 所有安全决策都通过事件总线记录, 便于事后审计;
2. **实时告警**: 对 critical/high 级安全事件实时通知 UI;
3. **统计分析**: 聚合安全事件做趋势分析 (哪些命令最常被拦截);
4. **事件溯源**: 每个安全决策都有完整链路 (哪个层做了什么决策);
5. **可扩展**: 未来可接入外部 SIEM/监控系统。
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import queue
import threading
import time
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .security_utils import redact_nested

log = logging.getLogger(__name__)


# ============================================================ 事件类型

class SecurityEventType:
    """安全事件类型常量。"""

    # 命令级事件
    COMMAND_BLOCKED = "security.command.blocked"
    COMMAND_ALLOWED = "security.command.allowed"
    COMMAND_CONFIRMED = "security.command.confirmed"

    # 红线事件
    REDLINE_HIT = "security.redline.hit"
    HARD_REDLINE_HIT = "security.redline.hard_hit"

    # 网络事件
    NETWORK_BLOCKED = "security.network.blocked"
    NETWORK_CONFIRMED = "security.network.confirmed"

    # MCP 事件
    MCP_INJECTION_DETECTED = "security.mcp.injection"
    MCP_TOOL_REGISTERED = "security.mcp.tool_registered"

    # 分类器事件
    CLASSIFIER_DENY = "security.classifier.deny"
    CLASSIFIER_CONFIRM = "security.classifier.confirm"

    # 沙箱 (4 层滤网) 事件 —— 统一把沙箱裁决汇入审计流
    SANDBOX_BLOCKED = "security.sandbox.blocked"
    SANDBOX_ISOLATED = "security.sandbox.isolated"
    SANDBOX_CONFIRMED = "security.sandbox.confirmed"
    # 执行层终态 (融合编译/内核自检/后端证据落盘), 与评估期裁决事件分开
    SANDBOX_EXECUTED = "security.sandbox.executed"

    # 系统事件
    SECURITY_SUMMARY = "security.summary"


# ============================================================ 事件

@dataclass
class SecurityEvent:
    """一条安全事件。"""

    event_type: str
    timestamp: float
    payload: dict[str, Any]
    source: str = ""  # 来源模块 (safety_engine / network_guard / mcp_guard / classifier)
    severity: str = "info"  # info / low / medium / high / critical
    # 审计哈希链 (仅由 SecurityEventBus.emit 填充; 手工构造的事件保持旧结构,
    # 避免破坏既有 to_dict 键集合契约)。落盘后才带这三个字段。
    seq: int = 0
    prev_digest: str = ""
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = {
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "source": self.source,
            "severity": self.severity,
            "payload": self.payload,
        }
        if self.digest:
            d["seq"] = self.seq
            d["prev_digest"] = self.prev_digest
            d["digest"] = self.digest
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, default=str)


# ============================================================ 审计哈希链
GENESIS = "0" * 64


def canonical_for_chain(d: dict[str, Any]) -> str:
    """规范化事件表示: 排序键 + 紧凑分隔符, 排除链字段自身。"""
    body = {k: v for k, v in d.items()
            if k not in ("seq", "prev_digest", "digest")}
    return json.dumps(body, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)


def chain_digest(event_body: dict[str, Any], prev: str, seq: int) -> str:
    """digest = sha256(prev | seq | 规范化事件体)。

    把 prev 与序号纳入, 使删行 / 改行 / 重排 / 截断都能被离线核验发现,
    而不只是单条内容防篡改。
    """
    import hashlib
    blob = f"{prev}|{seq}|{canonical_for_chain(event_body)}"
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def verify_audit_chain(path: Path) -> dict[str, Any]:
    """离线核验持久化审计链, 返回结构化结论 (不抛异常)。

    能发现: 单条内容被改、prev_digest 不接上一行、序号跳变、中间整行被删、
    顺序被重排、尾部被截断(仅当留有上一行记录时由 seq 连续性间接体现)。
    """
    out: dict[str, Any] = {"ok": True, "lines": 0, "genesis": GENESIS,
                           "head": GENESIS, "first_bad_line": None,
                           "reason": "", "has_chain": False}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        # 还没产生过审计事件 ≠ 链断裂, 不误报安全失败
        out.update(reason="审计文件尚不存在, 无链可核验")
        return out
    except OSError as exc:
        out.update(ok=False, reason=f"无法读取: {type(exc).__name__}")
        return out
    prev, expected_seq = GENESIS, 1
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            out.update(ok=False, first_bad_line=i, reason="非法 JSON 行")
            return out
        if not isinstance(d, dict):
            out.update(ok=False, first_bad_line=i, reason="行不是对象")
            return out
        # 无链字段的旧格式行: 不参与链, 如实标注 (不冒充已核验)
        if "digest" not in d:
            out["has_chain"] = False
            continue
        out["has_chain"] = True
        seq, claimed_prev, claimed = int(d.get("seq", 0)), str(
            d.get("prev_digest", "") or ""), str(d.get("digest", "") or "")
        recomputed = chain_digest(d, prev, expected_seq)
        if claimed_prev != prev or seq != expected_seq or claimed != recomputed:
            out.update(ok=False, first_bad_line=i,
                       reason=(f"链断裂: seq={seq}(期望 {expected_seq}), "
                               f"prev={'吻合' if claimed_prev == prev else '不接上一行'}, "
                               f"digest={'吻合' if claimed == recomputed else '不匹配'}"))
            return out
        prev, expected_seq = claimed, expected_seq + 1
        out["lines"] += 1
    out["head"] = prev
    if not out["has_chain"]:
        out["reason"] = "文件中无链字段 (旧格式或空文件), 未核验任何行"
    return out


# ============================================================ 事件总线

class SecurityEventBus:
    """安全事件总线。

    用法:
        bus = SecurityEventBus()
        bus.on("security.command.blocked", lambda e: print(f"拦截: {e.payload}"))
        bus.emit(SecurityEvent(
            event_type=SecurityEventType.COMMAND_BLOCKED,
            timestamp=time.time(),
            payload={"command": "rm -rf /", "reason": "hard_redline"},
            source="safety_engine",
            severity="critical",
        ))
    """

    def __init__(
        self,
        persist_path: Optional[Path] = None,
        async_alerter: bool = False,
    ) -> None:
        self._handlers: dict[str, list[Callable[[SecurityEvent], None]]] = {}
        # 通配 handler 用弱引用: auditor 等订阅方的生命周期由所属对象管理,
        # 强引用会让上百个测试创建的 auditor 永远挂在全局总线上, 每个安全
        # 事件扇出到所有历史 auditor (实测把全量套件拖过超时线)。弱引用让
        # 失去宿主的 handler 自动失效。普通函数/lambda (测试内联订阅) 用
        # 强引用保活 (weakref.ref + keepalive), 否则内联 lambda 会被回收。
        self._wildcard_handlers: list[weakref.ref] = []
        self._wildcard_keepalive: list[Callable[[SecurityEvent], None]] = []
        self._events: list[SecurityEvent] = []
        self._lock = threading.Lock()
        self._persist_path = persist_path
        # 实时告警回调: 对 critical/high 级安全事件实时通知 (桌面通知/蜂鸣等)。
        # 默认 None (不告警); 由交互式会话在启动时为总线注册一个 alerter。
        self._alerter: Optional[Callable[[SecurityEvent], None]] = None
        # 异步告警派发: async_alerter=True 时告警回调走队列+守护线程,
        # 不阻塞安全决策热路径 (桌面通知底层同步 spawn powershell 可能阻塞 ~10s)。
        # 默认 False 保持同步, 向后兼容。
        self._async_alerter = async_alerter
        self._alert_queue: Optional[queue.Queue[SecurityEvent]] = None
        self._alert_worker: Optional[threading.Thread] = None
        self._alert_worker_started = threading.Lock()
        self._alert_pending = 0
        self._alert_cv = threading.Condition()
        # 统计计数器
        self._counts: dict[str, int] = {}
        self._severity_counts: dict[str, int] = {}
        # 结构化安全事件 OTel 导出 (B9): 出厂关闭、显式开启, 由 emit 末尾
        # 尽力而为旁路消费, 不反噬裁决与审计链。首次构造零额外 import 热路径。
        self._otel_exporter: Any = None
        try:
            from .safety_event_otel import SafetyEventExporter
            self._otel_exporter = SafetyEventExporter(
                archive_path=(persist_path.parent / "safety_events_otlp.jsonl")
                if persist_path is not None else None)
        except (ImportError, OSError, TypeError, ValueError, AttributeError) as exc:
            log.debug("SecurityEventBus: OTel 导出器不可用, 已忽略: %s",
                      type(exc).__name__)
        # 审计哈希链: 从已有持久化文件的最后一条链事件恢复, 进程重启链不断。
        # 这里只取 head, 不做全量校验 (校验是显式的 verify_audit_chain)。
        self._chain_seq = 0
        self._chain_head = GENESIS
        if persist_path is not None:
            try:
                for line in persist_path.read_text(
                        encoding="utf-8", errors="replace").splitlines()[-200:]:
                    if not line.strip():
                        continue
                    d = json.loads(line)
                    if isinstance(d, dict) and d.get("digest"):
                        self._chain_seq = int(d.get("seq", 0))
                        self._chain_head = str(d.get("digest", ""))
            except (OSError, ValueError, TypeError):
                pass
        # 批量写入优化: 减少磁盘 I/O。
        # 用 RLock: 审计器的 _publish_correlation_alerts 会**同线程重入** bus.emit
        # (security.correlation 事件), 重入 emit 在落盘段 (self._write_lock) 再次
        # 获取该锁。普通 Lock 同线程重入会自死锁 (全套件高负载下
        # test_shell_safety_guard 实测挂死超时)。RLock 允许同线程重入, 消除该死锁。
        self._write_lock = threading.RLock()
        self._pending_writes: list[str] = []
        self._last_flush: float = time.time()
        # fsync 节流: 高/critical 事件每条都触发 flush; 慢盘上逐条 fsync
        # 会把审计密集的测试/会话拖过超时线。落盘 (write) 本身已满足
        # 「进程退出前已落盘」的设计目标; fsync 降频为周期性 + 关键点强制。
        self._last_fsync: float = 0.0

    def on(self, event_type: str, handler: Callable[[SecurityEvent], None]) -> None:
        """订阅安全事件。event_type 为 "*" 时匹配所有事件。"""
        with self._lock:
            if event_type == "*":
                try:
                    self._wildcard_handlers.append(weakref.WeakMethod(handler))
                except TypeError:
                    # 普通函数/lambda 不是 bound method: 强引用保活
                    self._wildcard_handlers.append(weakref.ref(handler))
                    self._wildcard_keepalive.append(handler)
            else:
                self._handlers.setdefault(event_type, []).append(handler)

    def off(self, event_type: str, handler: Callable[[SecurityEvent], None]) -> bool:
        """解除订阅 (防止长生命周期进程 handler 累积泄漏)。返回是否移除成功。"""
        with self._lock:
            if event_type == "*":
                for i, ref in enumerate(self._wildcard_handlers):
                    if ref() == handler:
                        del self._wildcard_handlers[i]
                        return True
                return False
            lst = self._handlers.get(event_type)
            if not lst:
                return False
            try:
                lst.remove(handler)
            except ValueError:
                return False
            if not lst:
                del self._handlers[event_type]
            return True

    def set_alerter(self, alerter: Optional[Callable[[SecurityEvent], None]]) -> None:
        """注册实时告警回调 (桌面通知/蜂鸣等)。

        由交互式会话在启动时调用; 传入 None 可关闭告警。告警回调自身需保证
        线程安全且永不抛异常 (emit 会在锁外调用它并吞掉异常)。
        """
        self._alerter = alerter

    # ---------------------------------------------------------- 异步告警派发

    def _ensure_alert_worker(self) -> None:
        """懒启动告警队列与守护线程 (首次真需要异步派发时才建线程)。"""
        with self._alert_worker_started:
            if self._alert_queue is not None:
                return
            self._alert_queue = queue.Queue(maxsize=64)
            self._alert_worker = threading.Thread(
                target=self._alert_worker_loop,
                daemon=True,
                name="SecurityEventBus-alert-worker",
            )
            self._alert_worker.start()

    def _alert_worker_loop(self) -> None:
        """守护线程主循环: FIFO 消费告警队列, 调用 alerter 并吞异常。"""
        while True:
            event = self._alert_queue.get()  # type: ignore[union-attr]
            try:
                alerter = self._alerter
                if alerter is not None:
                    alerter(event)
            except Exception as exc:  # noqa: BLE001
                log.debug("异步安全告警回调异常: %s", exc)
            finally:
                self._alert_queue.task_done()  # type: ignore[union-attr]
                with self._alert_cv:
                    self._alert_pending -= 1
                    self._alert_cv.notify_all()

    def flush_alerts(self, timeout: float = 5.0) -> None:
        """阻塞等待告警队列清空 (供测试 / 收尾等待, 避免遗留未派发的告警)。

        async_alerter 为 False 或 worker 从未启动时立即返回。
        """
        if not self._async_alerter or self._alert_queue is None:
            return
        with self._alert_cv:
            deadline = time.monotonic() + timeout
            while self._alert_pending > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._alert_cv.wait(timeout=remaining)

    # 触发实时告警的事件类型 (只告警真正的安全决策, 避免噪音)
    _ALERT_EVENT_TYPES = frozenset({
        SecurityEventType.COMMAND_BLOCKED,
        SecurityEventType.COMMAND_ALLOWED,
        SecurityEventType.REDLINE_HIT,
        SecurityEventType.HARD_REDLINE_HIT,
        SecurityEventType.NETWORK_BLOCKED,
        SecurityEventType.MCP_INJECTION_DETECTED,
        SecurityEventType.CLASSIFIER_DENY,
        SecurityEventType.SANDBOX_BLOCKED,
    })

    def emit(self, event: SecurityEvent) -> None:
        """发射安全事件。"""
        # 统一敏感脱敏: 所有派发/落盘/导出的事件 payload 先抹掉真实密钥, 防止审计链泄露
        try:
            event.payload = redact_nested(event.payload)
        except Exception as exc:  # noqa: BLE001 - 脱敏失败不阻断审计
            log.warning("审计事件脱敏失败 (event=%s): %s", event.event_type, exc)
        with self._lock:
            self._events.append(event)
            # 保留最近 5000 条
            if len(self._events) > 5000:
                self._events = self._events[-2500:]

            # 更新统计
            self._counts[event.event_type] = self._counts.get(event.event_type, 0) + 1
            self._severity_counts[event.severity] = (
                self._severity_counts.get(event.severity, 0) + 1
            )

            # 快照 handler 列表 (锁内快照+清理失效引用, 锁外派发)
            handlers = list(self._handlers.get(event.event_type, []))
            wildcards: list[Callable[[SecurityEvent], None]] = []
            alive: list[weakref.ref] = []
            for ref in self._wildcard_handlers:
                h = ref()
                if h is None:
                    continue
                alive.append(ref)
                wildcards.append(h)
            if len(alive) != len(self._wildcard_handlers):
                self._wildcard_handlers = alive

        # 锁外派发
        for handler in handlers:
            try:
                handler(event)
            except Exception as exc:  # noqa: BLE001
                log.debug("安全事件处理器异常: %s", exc)
        for handler in wildcards:
            try:
                handler(event)
            except Exception as exc:  # noqa: BLE001
                log.debug("安全事件通配处理器异常: %s", exc)

        # 实时告警: 对 critical/high 级安全决策实时通知 UI/桌面 (锁外派发, 吞异常)
        if (self._alerter is not None
                and event.event_type in self._ALERT_EVENT_TYPES
                and event.severity in ("critical", "high")):
            if self._async_alerter:
                # 异步模式: 入队, 由守护线程派发, 不阻塞安全决策热路径
                self._ensure_alert_worker()
                with self._alert_cv:
                    self._alert_pending += 1
                try:
                    if self._alert_queue is not None:
                        self._alert_queue.put_nowait(event)
                    else:
                        with self._alert_cv:
                            self._alert_pending -= 1
                            self._alert_cv.notify_all()
                except queue.Full:
                    with self._alert_cv:
                        self._alert_pending -= 1
                        self._alert_cv.notify_all()
                    log.warning("安全告警队列已满 (maxsize=64), 丢弃告警: %s", event.event_type)
            else:
                try:
                    self._alerter(event)
                except Exception as exc:  # noqa: BLE001
                    log.debug("安全告警回调异常: %s", exc)

        # 落盘 (如果配置了持久化路径)
        # 安全审计是产品核心承诺, 落盘必须保证完整性和失败可见。
        # 批量写入: 收集待写事件, 定期刷盘, 减少磁盘 I/O。
        # 但对 high/critical 级安全决策 (真正的红线拦截/破坏性操作) 立即刷盘,
        # 确保最关键的审计事件进程退出前已落盘, 避免依赖 atexit 或攒够条数。
        if self._persist_path is not None:
            try:
                self._persist_path.parent.mkdir(parents=True, exist_ok=True)
                # 使用独立的写锁避免阻塞事件派发
                with self._write_lock:
                    # 链字段与入队同处一个临界区: 摘要顺序 == 落盘顺序,
                    # 并发 emit 不会出现"序号分叉但文件行序相反"的假断裂。
                    self._chain_seq += 1
                    event.seq = self._chain_seq
                    event.prev_digest = self._chain_head
                    event.digest = chain_digest(
                        event.to_dict(), self._chain_head, self._chain_seq)
                    self._chain_head = event.digest
                    self._pending_writes.append(event.to_json())
                    now = time.time()
                    batch_ready = (
                        len(self._pending_writes) >= 10
                        or now - self._last_flush > 1.0
                    )
                    if batch_ready or event.severity in ("high", "critical"):
                        self._flush_to_disk()
            except Exception as exc:  # noqa: BLE001
                log.warning("安全审计落盘失败 (path=%s): %s", self._persist_path, exc)

        # 结构化安全事件 OTel 导出 (B9): 落盘之后、emit 末尾的尽力而为旁路。
        # 关闭时不构造 payload; 开启时任何失败都只计数, 不改事件/不碰哈希链/
        # 不反噬安全裁决 (与「审计写入失败不反噬主流程」同一纪律)。
        exp = self._otel_exporter
        if exp is not None:
            try:
                exp.maybe_export(event)
            except (OSError, TypeError, ValueError, AttributeError) as exc:
                log.debug("SecurityEventBus.emit(): 安全事件导出旁路异常已忽略: %s",
                          type(exc).__name__)

    def emit_command_blocked(
        self, command: str, reason: str, source: str = "safety_engine"
    ) -> None:
        """快捷方法: 发射命令拦截事件。"""
        self.emit(SecurityEvent(
            event_type=SecurityEventType.COMMAND_BLOCKED,
            timestamp=time.time(),
            payload={"command": command[:500], "reason": reason},
            source=source,
            severity="high",
        ))

    def emit_command_allowed(
        self, command: str, source: str = "safety_engine"
    ) -> None:
        """快捷方法: 发射命令放行事件。"""
        self.emit(SecurityEvent(
            event_type=SecurityEventType.COMMAND_ALLOWED,
            timestamp=time.time(),
            payload={"command": command[:500]},
            source=source,
            severity="info",
        ))

    def emit_network_blocked(
        self, command: str, reasons: list[str]
    ) -> None:
        """快捷方法: 发射网络拦截事件。"""
        self.emit(SecurityEvent(
            event_type=SecurityEventType.NETWORK_BLOCKED,
            timestamp=time.time(),
            payload={"command": command[:500], "reasons": reasons},
            source="network_guard",
            severity="high",
        ))

    def emit_sandbox_blocked(
        self, command: str, layer: str, reason: str,
        severity: str = "critical", suggestions: Optional[list[str]] = None,
    ) -> None:
        """快捷方法: 发射沙箱滤网拦截事件 (L0-L3 任一滤网 deny)。"""
        self.emit(SecurityEvent(
            event_type=SecurityEventType.SANDBOX_BLOCKED,
            timestamp=time.time(),
            payload={
                "command": command[:500],
                "layer": layer,
                "reason": reason,
                "suggestions": suggestions or [],
            },
            source="sandbox",
            severity=severity,
        ))

    def emit_mcp_injection(
        self, tool_name: str, threats: list[dict[str, str]], server: str = ""
    ) -> None:
        """快捷方法: 发射 MCP 注入检测事件。"""
        self.emit(SecurityEvent(
            event_type=SecurityEventType.MCP_INJECTION_DETECTED,
            timestamp=time.time(),
            payload={
                "tool_name": tool_name,
                "server": server,
                "threats": [t.get("description", "") for t in threats],
            },
            source="mcp_guard",
            severity="critical",
        ))

    # ---------------------------------------------------------- 查询

    def get_events(
        self,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        limit: int = 100,
    ) -> list[SecurityEvent]:
        """查询安全事件。"""
        with self._lock:
            events = self._events
            if event_type:
                events = [e for e in events if e.event_type == event_type]
            if severity:
                events = [e for e in events if e.severity == severity]
            return list(reversed(events[-limit:]))

    def get_stats(self) -> dict[str, Any]:
        """返回安全事件统计。"""
        with self._lock:
            return {
                "total_events": len(self._events),
                "by_type": dict(self._counts),
                "by_severity": dict(self._severity_counts),
                "recent_critical": sum(
                    1 for e in self._events[-100:]
                    if e.severity == "critical"
                ),
            }

    def summary(self, last_n: int = 100) -> str:
        """生成安全事件摘要。"""
        stats = self.get_stats()
        lines = [
            f"# 安全事件摘要 (最近 {min(last_n, len(self._events))} 条)",
            "",
            f"- 总事件数: {stats['total_events']}",
            f"- 按类型: {json.dumps(stats['by_type'], ensure_ascii=False)}",
            f"- 按严重度: {json.dumps(stats['by_severity'], ensure_ascii=False)}",
            f"- 最近 critical: {stats['recent_critical']}",
            "",
        ]
        # 最近的 critical/high 事件
        recent = self.get_events(severity="critical", limit=10)
        if recent:
            lines.append("## 最近 Critical 事件")
            for e in recent:
                lines.append(f"- [{e.source}] {e.event_type}: {e.payload.get('command', '')[:100]}")
        return "\n".join(lines)

    def flush(self) -> None:
        """强制刷盘: 把缓冲区中的事件写入磁盘。

        在会话结束或关键安全操作后调用, 确保审计日志完整落盘。
        """
        if self._persist_path is not None:
            with self._write_lock:
                self._flush_to_disk(force=True)

    def shutdown(self) -> None:
        """关闭总线: 刷盘 + 清理资源。

        在进程退出前调用, 确保所有审计事件完整落盘。
        """
        self.flush()
        # 异步告警队列也要排空, 否则进程退出时未派发的告警会静默丢弃。
        # flush_alerts() 在同步模式下是立即返回的空操作。
        self.flush_alerts()

    def _flush_to_disk(self, force: bool = False) -> None:
        """内部方法: 把缓冲区写入磁盘。调用方需持有 _write_lock。

        安全审计完整性优先: 整行拼接单次写入, 崩溃最多丢尾行,
        不产生半行交错 (读取方对尾部残缺行应容忍跳过)。
        fsync 降频: write+flush 已满足「进程退出前已落盘」; 逐条 fsync
        在慢盘上会把审计密集场景拖过超时线, 故仅周期性 (5s) 或强制时落盘。
        """
        if not self._pending_writes or self._persist_path is None:
            return
        try:
            with open(self._persist_path, "a", encoding="utf-8") as f:
                f.write("\n".join(self._pending_writes) + "\n")
                f.flush()
                now = time.time()
                if force or now - self._last_fsync > 5.0:
                    os.fsync(f.fileno())
                    self._last_fsync = now
            self._pending_writes.clear()
            self._last_flush = time.time()
        except Exception as exc:  # noqa: BLE001
            log.warning("安全审计批量落盘失败 (path=%s): %s", self._persist_path, exc)
            # 单条失败不影响其他事件的后续写入

    def clear(self) -> None:
        """清空事件历史。"""
        with self._lock:
            self._events.clear()
            self._counts.clear()
            self._severity_counts.clear()


# ============================================================ 全局实例

_global_bus: Optional[SecurityEventBus] = None


def get_security_bus(
    persist_path: Optional[Path] = None,
    async_alerter: bool = False,
) -> SecurityEventBus:
    """获取全局安全事件总线单例。

    默认开启落盘: 未显式传入 persist_path 时, 自动持久化到
    ``~/.tuan/security-audit.jsonl``, 使任何会话 (含非交互式 / 构建内核)
    的安全事件都落盘可追溯, 而不是只存在于内存。

    若已存在单例但未设置持久化路径, 传入 persist_path 会补设 (方便调用方在创建后
    仍可开启审计落盘); 已有路径时不会被覆盖。

    async_alerter=True 时启用异步告警派发 (队列 + 守护线程), 避免桌面通知
    的同步阻塞拖慢安全决策热路径。
    """
    global _global_bus
    if _global_bus is None:
        if persist_path is None:
            try:
                from ..config.loader import home_dir
                persist_path = Path(home_dir()) / "security-audit.jsonl"
            except Exception as exc:  # noqa: BLE001
                log.debug("安全路径 fallback 降级: %s", exc)
                persist_path = None
        _global_bus = SecurityEventBus(persist_path=persist_path, async_alerter=async_alerter)
        # 进程退出时自动刷盘, 确保审计日志完整
        atexit.register(_global_bus.shutdown)
    elif persist_path is not None and _global_bus._persist_path is None:
        _global_bus._persist_path = persist_path
    # 单例已存在时, async_alerter 同样要能后补: 告警 worker 是首次异步
    # 派发才懒启动的, 所以这里翻转标志位是安全的。不补的话, 任何早于
    # _setup_security_alerts() 的 get_security_bus() 调用 (默认分支就会
    # 创建带落盘路径的单例) 都会把告警永久钉在同步路径, 桌面通知的
    # 阻塞又会回到安全决策热路径上。
    if async_alerter and not _global_bus._async_alerter:
        _global_bus._async_alerter = True
    return _global_bus
