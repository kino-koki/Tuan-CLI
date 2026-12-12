# -*- coding: utf-8 -*-
"""安全事件 OTel 导出 —— ``claude_code.safety_event`` / ``tool_decision`` 标准 schema。

对标 Claude Code 的 OTel 安全事件 (catalog ``safety_event_otel``, B9):
CC 把每条安全决策 (allow/confirm/deny) 与聚合安全信号记录为结构化 OTel 事件,
供外部 OTLP collector 消费。Tuan 的审计链 (``AuditRecord`` AEAD 链) 与
跨会话关联告警 (``CorrelationAlert``) 已经比 CC 更完整 (见 catalog
``audit_chain_aead`` / ``audit_correlation`` 均 AHEAD), 但**缺一个可导出的标准
OTel schema** —— 即把这两种安全信号序列化为外部可消费的标准事件。

设计约束 (与 ``audit_correlation.py`` 保持一致, 纯观测不反作用于裁决):
- **默认零导出**: 未配置 transport 时 ``export()`` 为 no-op, 保证本地零遥测
  优先不因本模块被破坏。只有显式接入 ``TelemetryTransport`` 才真正发送。
- **纯序列化**: 输入是 ``CorrelationAlert`` / ``AuditRecord`` 或有同名属性的
  对象, 不依赖磁盘格式, 从 AEAD 日志重放的历史记录同样可喂。
- **有界缓冲**: 待导出事件用 deque 有上限, 长驻进程不会无限增长。
- **失败静默**: 任何导出异常都被吞掉并记 debug, 绝不因导出器坏了影响主链路。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Optional, Sequence

from .types import EnrichedTelemetryEvent, TelemetryProperties

log = logging.getLogger(__name__)

# CC 风格的 OTel 事件名 (与 catalog cc_ref 一致)。
EVENT_SAFETY = "claude_code.safety_event"
EVENT_TOOL_DECISION = "tool_decision"

# 待导出事件缓冲上限 (长驻进程有界)。
_MAX_BUFFER = 500

# 输入摘要的截断长度 (与 security_auditor.AuditRecord 一致)。
_INPUT_SUMMARY_LIMIT = 500

# 默认零导出 (本地零遥测优先)。显式置真才把审计信号送到 OTLP transport。
_ENV_ENABLED = "TUAN_SAFETY_OTEL"
_config_enabled: Optional[bool] = None
_global_lock = threading.Lock()
_global_exporter: Optional[SafetyEventExporter] = None


@dataclass
class SafetyEventExporter:
    """把安全信号序列化为标准 OTel 事件并按需导出。

    用法::

        exporter = SafetyEventExporter()
        exporter.record_alert(alert)            # CorrelationAlert -> safety_event
        exporter.record_tool_decision(record)   # AuditRecord -> tool_decision
        n = exporter.export(transport)          # 显式接入 transport 才发送
        n = exporter.export()                   # 无 transport -> no-op (零遥测)

    ``transport`` 需提供 ``async send(events)`` (见 ``ports.telemetry.otel.
    OtlpTransport`` / ``TelemetryTransport``)。默认无 transport 时 ``export()``
    返回 0 且不发送 —— 本地零遥测优先。
    """

    transport: Optional[Any] = None
    max_buffer: int = _MAX_BUFFER
    _pending: Deque[EnrichedTelemetryEvent] = field(default_factory=deque)
    _sent_total: int = 0
    _dropped_total: int = 0

    # ------------------------------------------------------------ 记录

    def record_alert(self, alert: Any) -> Optional[EnrichedTelemetryEvent]:
        """把一条聚合告警 (``CorrelationAlert``) 转成 ``claude_code.safety_event``。

        非 ``CorrelationAlert`` 的对象只要具备同名属性 (kind/fingerprint/module/
        action/severity/count/sessions/message/first_ts/last_ts) 也可喂入 ——
        与关联器「不依赖磁盘格式」的约束一致。
        """
        return self._record(self._alert_to_event(alert))

    def record_tool_decision(self, record: Any) -> Optional[EnrichedTelemetryEvent]:
        """把一条审计决策 (``AuditRecord``) 转成 ``tool_decision`` 事件。

        同样接受具备同名属性的任意对象 (module/action/severity/input_summary/
        reasons/session_id/ts), 便于从 AEAD 重放的历史记录直接导出。
        """
        return self._record(self._record_to_event(record))

    def _record(self, ev: Optional[EnrichedTelemetryEvent]) -> Optional[EnrichedTelemetryEvent]:
        if ev is None:
            return None
        self._pending.append(ev)
        if len(self._pending) > self.max_buffer:
            self._pending.popleft()
            self._dropped_total += 1
        return ev

    # ------------------------------------------------------------ 导出

    def export(self, transport: Optional[Any] = None) -> int:
        """把缓冲的安全事件导出到 ``transport`` (缺省用构造时传入的)。

        无可用 transport 时返回 0 且不发送 (零遥测默认)。transport 发送失败时
        返回 0 且**保留缓冲** (不丢数据, 下次导出重试), 异常绝不抛给调用方。
        """
        t = transport if transport is not None else self.transport
        if t is None or not self._pending:
            return 0
        events = list(self._pending)
        try:
            ok = self._send(t, events)
        except Exception as exc:  # noqa: BLE001 - 导出失败绝不掀翻主链路
            log.debug("SafetyEventExporter.export(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return 0
        if not ok:
            # 发送失败: 保留缓冲 (不丢数据), 供下次导出重试。
            return 0
        self._pending.clear()
        self._sent_total += len(events)
        return len(events)

    def _send(self, transport: Any, events: Sequence[EnrichedTelemetryEvent]) -> bool:
        """尽力发送; 返回是否成功。兼容 async 与同步两种 transport 契约。"""
        send = getattr(transport, "send", None)
        if not callable(send):
            # 兼容仅提供 save_to_disk 的 transport (同步落盘)
            disk = getattr(transport, "save_to_disk", None)
            if callable(disk):
                disk(events)
                return True
            return False
        try:
            import asyncio
            import inspect

            if inspect.iscoroutinefunction(send):
                try:
                    asyncio.get_running_loop()
                except RuntimeError:
                    asyncio.run(send(events))
                else:
                    # 已有运行中 loop: 放后台线程, 避免阻塞主循环
                    import threading
                    threading.Thread(target=lambda: asyncio.run(send(events)),
                                     daemon=True).start()
            else:
                send(events)
            return True
        except Exception as exc:  # noqa: BLE001
            log.debug("SafetyEventExporter._send(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return False

    # ------------------------------------------------------------ 查询

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    @property
    def sent_total(self) -> int:
        return self._sent_total

    @property
    def dropped_total(self) -> int:
        return self._dropped_total

    def clear(self) -> None:
        """清空缓冲 (测试隔离 / 导出后复位)。"""
        self._pending.clear()

    def pending_events(self) -> list[EnrichedTelemetryEvent]:
        return list(self._pending)

    # ------------------------------------------------------------ 序列化

    def _alert_to_event(self, alert: Any) -> Optional[EnrichedTelemetryEvent]:
        """``CorrelationAlert`` -> ``claude_code.safety_event`` OTel 事件。

        仅当对象确实携带 ``kind`` (非空) 时才序列化 —— 裸 ``object()`` 或缺
        ``kind`` 的对象返回 None, 避免把任意对象误当告警导出。
        """
        kind = _attr(alert, "kind", "")
        if not kind:
            return None
        props: TelemetryProperties = {
            "event_type": "safety_event",
            "alert_kind": str(kind),
            "fingerprint": _attr(alert, "fingerprint", ""),
            "module": _attr(alert, "module", ""),
            "action": _attr(alert, "action", ""),
            "severity": _attr(alert, "severity", "high"),
            "count": int(_attr(alert, "count", 0) or 0),
            "sessions_count": int(_attr(alert, "sessions", ()) and len(_attr(alert, "sessions", ())) or 0),
            "sessions": ",".join(_attr(alert, "sessions", ()) or ()),
            "message": str(_attr(alert, "message", ""))[:_INPUT_SUMMARY_LIMIT],
        }
        ts = float(_attr(alert, "first_ts", 0) or 0) or time.time()
        return EnrichedTelemetryEvent(
            event=EVENT_SAFETY, timestamp=ts, properties=props,
            context={"signal": "safety_event"},
        )

    def _record_to_event(self, record: Any) -> Optional[EnrichedTelemetryEvent]:
        """``AuditRecord`` -> ``tool_decision`` OTel 事件。"""
        module = _attr(record, "module", "")
        action = _attr(record, "action", "")
        if not module and not action:
            return None
        props: TelemetryProperties = {
            "event_type": "tool_decision",
            "module": str(module),
            "action": str(action),
            "severity": _attr(record, "severity", "none"),
            "input_summary": str(_attr(record, "input_summary", ""))[:_INPUT_SUMMARY_LIMIT],
            "reasons": ",".join(_attr(record, "reasons", ()) or ()),
            "seq": int(_attr(record, "seq", 0) or 0),
            "record_hash": str(_attr(record, "record_hash", ""))[:64],
        }
        ctx: dict[str, Any] = {"signal": "tool_decision"}
        sid = str(_attr(record, "session_id", "") or "")
        if sid:
            ctx["session_id"] = sid
        ts = float(_attr(record, "ts", 0) or 0) or time.time()
        return EnrichedTelemetryEvent(
            event=EVENT_TOOL_DECISION, timestamp=ts, properties=props, context=ctx,
        )


def _attr(obj: Any, name: str, default: Any = "") -> Any:
    """安全读取对象属性 (容忍缺属性 / 属性访问抛错, 与关联器一致)。"""
    try:
        val = getattr(obj, name, default)
    except Exception as exc:  # noqa: BLE001
        log.debug("safety_events._attr(%s): 非致命异常已忽略(设计内降级, 不改控制流): %s", name, exc)
        return default
    return default if val is None else val


# --------------------------------------------------------------- 全局单例
# 审计链 (SecurityAuditor) 与安全事件总线在导入期就存在, 需要一个**惰性、线程
# 安全、零副作用**的全局导出器: 默认未启用 (零遥测), 只有显式 init 才真正收集。

def _parse_enabled(v: Any) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on", "enabled"):
        return True
    if s in ("0", "false", "no", "off", "disabled", ""):
        return False
    return None


def is_export_enabled() -> bool:
    """当前是否允许收集/导出安全事件 (默认 False, 本地零遥测优先)。"""
    global _config_enabled
    if _config_enabled is not None:
        return _config_enabled
    env = os.environ.get(_ENV_ENABLED)
    if env is not None:
        parsed = _parse_enabled(env)
        if parsed is not None:
            return parsed
    return False


def init_global_exporter(
    transport: Optional[Any] = None,
    *,
    enabled: Optional[bool] = None,
    max_buffer: int = _MAX_BUFFER,
) -> SafetyEventExporter:
    """初始化/返回全局安全事件导出器 (线程安全, 幂等)。

    ``transport`` 提供 ``async send(events)`` / ``send(events)`` /
    ``save_to_disk(events)``。不传 transport 时导出器仍可 :meth:`SafetyEventExporter
    .pending_events` 供离线断言, 但 :meth:`SafetyEventExporter.export` 为 no-op。
    """
    global _global_exporter, _config_enabled
    with _global_lock:
        if _config_enabled is None and enabled is not None:
            _config_enabled = bool(enabled)
        if _global_exporter is None:
            _global_exporter = SafetyEventExporter(transport=transport,
                                                    max_buffer=max_buffer)
        elif transport is not None and _global_exporter.transport is None:
            _global_exporter.transport = transport
        return _global_exporter


def global_exporter() -> SafetyEventExporter:
    """取全局导出器 (惰性创建, 绝不主动发网)。"""
    return init_global_exporter()


def reset_global_exporter_for_tests() -> None:
    """测试隔离: 清空全局导出器与显式开关 (不影响环境变量)。"""
    global _global_exporter, _config_enabled
    with _global_lock:
        _global_exporter = None
        _config_enabled = None


def record_alert_globally(alert: Any) -> Optional[EnrichedTelemetryEvent]:
    """审计链回调入口: 未启用时立即返回 None (零遥测, 不缓冲)。"""
    if not is_export_enabled():
        return None
    return global_exporter().record_alert(alert)


def record_tool_decision_globally(record: Any) -> Optional[EnrichedTelemetryEvent]:
    """审计链回调入口: 未启用时立即返回 None (零遥测, 不缓冲)。"""
    if not is_export_enabled():
        return None
    return global_exporter().record_tool_decision(record)


__all__ = [
    "EVENT_SAFETY",
    "EVENT_TOOL_DECISION",
    "SafetyEventExporter",
    "init_global_exporter",
    "global_exporter",
    "reset_global_exporter_for_tests",
    "record_alert_globally",
    "record_tool_decision_globally",
    "is_export_enabled",
]
