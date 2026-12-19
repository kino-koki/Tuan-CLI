"""结构化安全事件的 OTel 导出 (B9 ``safety_event_otel`` 真补齐)。

背景 / 差距口径 (catalog B9):
  Claude Code 暴露 ``claude_code.safety_event`` / ``tool_decision`` 结构化
  OTel 事件; Tuan 此前有 ``core/telemetry.py`` 的 span/metric 与
  ``ports/telemetry/otel.py`` 的 OTLP transport, 但 ``SecurityEventBus``
  的安全裁决事件**没有**标准 schema 的导出通道 —— SIEM 拿不到
  「哪一层以什么理由拦了什么」的可机读事件。本项目以本地零遥测为出厂
  默认 (``zero_telemetry`` 是 ahead 维度), 所以本能力必须**显式开启**,
  不能偷偷外发。

设计约束 (逐条对应项目既有纪律):
1. **默认 OFF**: 只有 ``TUAN_SAFETY_EVENT_EXPORT=1`` 或配置
   ``observability.safety_event_export.enabled=true`` 才生效; 环境变量
   不能覆盖显式配置关闭 (配置优先, 防误开)。
2. **零遥测语义不变**: 关闭时完全不构造 payload、不碰 transport、不落盘。
3. **二次脱敏**: 不信任上游, 导出前统一过 ``core.safe_text.safe_payload``
   (与 hooks lifecycle / manager 出站净化同一函数对象) + ``redact_nested``;
   真实凭据 / OSC8 / RLO / bidi 控制字符不进 span attributes。
4. **不反噬裁决**: 导出是 emit 末尾的尽力而为旁路, 任何异常只计数、
   不抛、不改事件、不碰审计哈希链 (与「审计写入失败不反噬主流程」同口径)。
5. **可核验**: 导出记录保留 ``chain.seq`` / ``chain.digest`` / ``plan_digest``
   锚点, 外部 SIEM 能把 OTel span 与本地 ``security-audit.jsonl`` 哈希链对上;
   ``status()`` 给出开关、计数、最后错误与 schema 版本, 供 doctor 查询。
6. **零依赖**: 不 import opentelemetry-sdk; 产出 OTLP/HTTP proto-json
   ``resourceSpans`` 形状 (与 ``ports/telemetry/otel.py`` 同构), 由调用方
   决定投递或本地归档, 本模块不发起网络连接。

用法::

    from tuan_cli.core.safety_event_otel import SafetyEventExporter
    exp = SafetyEventExporter(config=cfg)          # 默认关闭
    exp.maybe_export(event)                        # emit 末尾调用
    exp.status()                                   # doctor / 自检
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .safe_text import safe_payload
from .security_utils import redact_nested

log = logging.getLogger(__name__)

SCHEMA_VERSION = "tuan.safety_event/1.0"
SERVICE_NAME = "tuan-cli"

# 结构化事件名 (对齐 CC 的 claude_code.safety_event / tool_decision 语义分层)。
# 「决策类」= 有明确放行/拦截结论; 「状态类」= 执行终态/统计/告警。
EVENT_DECISION = "claude_code.tool_decision"
EVENT_SAFETY = "claude_code.safety_event"

_DECISION_TYPES = frozenset({
    "security.command.blocked", "security.command.allowed",
    "security.command.confirmed", "security.redline.hit",
    "security.redline.hard_hit", "security.network.blocked",
    "security.network.confirmed", "security.classifier.deny",
    "security.classifier.confirm", "security.sandbox.blocked",
    "security.sandbox.confirmed",
})

# 允许进 span attributes 的固定键; 其余 payload 只以**脱敏后**的扁平键进入,
# 且键名同样净化, 防止用键名夹带控制字符/超长串污染 SIEM。
_FIXED_ATTRS = ("event.name", "event.type", "event.severity", "event.source",
                "event.decision", "schema.version", "service.name",
                "chain.seq", "chain.digest", "chain.prev_digest",
                "plan.digest", "export.ts", "export.count")
_MAX_ATTR_VALUE = 512
_MAX_PAYLOAD_KEYS = 32


def _attr(key: str, value: Any) -> dict[str, Any]:
    """OTLP proto-json AnyValue; 值一律转净化后的短字符串 (不泄露类型结构)。"""
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": bool(value)}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": float(value)}}
    return {"key": key, "value": {"stringValue": str(value)[:_MAX_ATTR_VALUE]}}


def decision_of(event_type: str) -> str:
    """从事件类型推出结构化 decision 字段 (不知道就如实 unknown)。"""
    t = str(event_type or "")
    if any(w in t for w in ("blocked", "deny", "hard_hit", "injection")):
        return "deny"
    if any(w in t for w in ("confirmed", "allowed", "isolated", "executed")):
        return "allow"
    return "unknown"


def event_name_of(event_type: str) -> str:
    return EVENT_DECISION if str(event_type) in _DECISION_TYPES else EVENT_SAFETY


def build_safety_event_payload(event: Any) -> dict[str, Any]:
    """把一条 ``SecurityEvent`` 转成 OTLP/HTTP proto-json ``resourceSpans``。

    纯函数、不联网、不抛 (脏事件回落最小 payload)。链字段与摘要锚点保留,
    payload 过同一份 ``safe_payload`` + ``redact_nested`` 二次脱敏。
    """
    try:
        etype = str(getattr(event, "event_type", "") or "")
        ts = float(getattr(event, "timestamp", 0) or 0) or time.time()
        sev = str(getattr(event, "severity", "info") or "info")
        src = str(getattr(event, "source", "") or "")
        raw = getattr(event, "payload", None)
        if not isinstance(raw, dict):
            raw = {}
        clean, _dropped = safe_payload(raw)
        clean = redact_nested(clean)
        if not isinstance(clean, dict):
            clean = {}

        attrs: list[dict[str, Any]] = [
            _attr("schema.version", SCHEMA_VERSION),
            _attr("service.name", SERVICE_NAME),
            _attr("event.name", event_name_of(etype)),
            _attr("event.type", etype),
            _attr("event.severity", sev),
            _attr("event.source", src),
            _attr("event.decision", decision_of(etype)),
        ]
        for key, fieldname in (("seq", "chain.seq"), ("digest", "chain.digest"),
                               ("prev_digest", "chain.prev_digest")):
            v = getattr(event, key, 0) or 0
            if v:
                attrs.append(_attr(fieldname, v))
        for k in ("plan_digest",):
            v = clean.get(k) or clean.get(k.replace("_", "."))
            if isinstance(v, (str, int)) and v:
                attrs.append(_attr("plan.digest", v))
        # 业务 payload 只放行净化后的标量, 且总量有界 (防 SIEM 被灌爆)
        for k, v in list(clean.items())[:_MAX_PAYLOAD_KEYS]:
            if k in ("plan_digest",) or not isinstance(k, str):
                continue
            if isinstance(v, (str, int, float, bool)) and v is not None:
                # 键名同样是外部可控输入: 过滤控制字符/Unicode bidi 后再出口
                safe_key = "".join(ch for ch in k[:64]
                                   if ch.isprintable() and ord(ch) > 0x1F)
                if safe_key:
                    attrs.append(_attr("payload." + safe_key, v))
        attrs.append(_attr("export.ts", int(time.time() * 1000)))

        # OTLP proto-json: 纳秒级 unix 时间用字符串
        start_ns = str(int(ts * 1_000_000_000))
        span = {
            "traceId": _hex32(str(getattr(event, "digest", "") or etype)),
            "spanId": _hex16(f"{etype}:{getattr(event, 'seq', 0)}"),
            "name": event_name_of(etype),
            "kind": 1,                     # SPAN_KIND_INTERNAL
            "startTimeUnixNano": start_ns,
            "endTimeUnixNano": str(int(ts * 1_000_000_000) + 1),
            "attributes": [a for a in attrs if a["key"] in _FIXED_ATTRS
                           or a["key"].startswith("payload.")],
            "status": {"code": 1 if sev in ("high", "critical") else 0},
        }
        return {
            "resourceSpans": [{
                "resource": {"attributes": [
                    {"key": "service.name", "value": {"stringValue": SERVICE_NAME}},
                    {"key": "telemetry.sdk.language", "value": {"stringValue": "python"}},
                ]},
                "scopeSpans": [{"scope": {"name": SCHEMA_VERSION}, "spans": [span]}],
            }]
        }
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        # 脏事件绝不掀翻 emit; 回落成一条可诊断的最小 span
        log.debug("build_safety_event_payload(): 脏事件回落最小 payload: %s", exc)
        return _minimal_payload()


def _minimal_payload() -> dict[str, Any]:
    return {"resourceSpans": [{"resource": {"attributes": [
        {"key": "service.name", "value": {"stringValue": SERVICE_NAME}}]},
        "scopeSpans": [{"scope": {"name": SCHEMA_VERSION}, "spans": [{
            "traceId": "0" * 32, "spanId": "0" * 16,
            "name": EVENT_SAFETY, "kind": 1,
            "startTimeUnixNano": str(int(time.time() * 1e9)),
            "endTimeUnixNano": str(int(time.time() * 1e9) + 1),
            "attributes": [_attr("schema.version", SCHEMA_VERSION),
                           _attr("event.decision", "unknown")],
            "status": {"code": 0},
        }]}]}]}


def _hex32(seed: str) -> str:
    import hashlib
    return hashlib.sha256(str(seed).encode("utf-8", "replace")).hexdigest()[:32]


def _hex16(seed: str) -> str:
    return _hex32(seed)[:16]


@dataclass
class SafetyEventExporter:
    """显式开启的安全事件导出器 (默认关闭, 零外发)。

    ``archive_path`` 给定时把 OTLP payload 以 JSONL 追加到本地归档 (仍是
    本地、可控); 不提供 transport, 本模块**不发起任何网络连接** —— 外发由
    调用方拿 ``build_safety_event_payload`` 的产物显式投递, 与项目
    「零遥测是出厂默认」的口径一致。
    """

    config: Any = None
    archive_path: Optional[Path] = None
    enabled: bool = False
    exported: int = 0
    failed: int = 0
    last_error: str = ""
    _force: Optional[bool] = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.enabled = self.should_enable()

    def should_enable(self) -> bool:
        """配置优先, 环境变量次之; 两者都没写 = 关闭 (出厂零遥测)。"""
        if self._force is not None:
            return bool(self._force)
        cfg_val: Any = None
        if self.config is not None:
            try:
                cfg_val = self.config.get(
                    "observability.safety_event_export.enabled", None)
            except (AttributeError, TypeError, ValueError, KeyError):
                cfg_val = None
        if cfg_val is not None:
            return bool(cfg_val)
        env = os.environ.get("TUAN_SAFETY_EVENT_EXPORT", "")
        return env.strip().lower() in ("1", "true", "yes", "on")

    def maybe_export(self, event: Any) -> Optional[dict[str, Any]]:
        """emit 末尾的尽力而为旁路; 关闭时返回 None 且不构造 payload。"""
        if not self.enabled:
            return None
        try:
            payload = build_safety_event_payload(event)
            if self.archive_path is not None:
                p = Path(self.archive_path)
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self.exported += 1
            return payload
        except (OSError, TypeError, ValueError, AttributeError) as exc:
            # 导出失败绝不反噬安全裁决 / 审计链; 只计数并留可查原因
            self.failed += 1
            self.last_error = type(exc).__name__
            log.debug("SafetyEventExporter.maybe_export(): 导出失败已忽略: %s",
                      self.last_error)
            return None

    def status(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "schema": SCHEMA_VERSION,
                "exported": self.exported, "failed": self.failed,
                "last_error": self.last_error,
                "archive": str(self.archive_path) if self.archive_path else "",
                "network": False}


__all__ = ["SCHEMA_VERSION", "EVENT_DECISION", "EVENT_SAFETY",
           "SafetyEventExporter", "build_safety_event_payload",
           "decision_of", "event_name_of"]
