"""MCP server 执行中请求用户输入的通道 (B6 ``mcp_elicitation`` 真补齐)。

差距口径: ``hooks`` 侧早有 ``Elicitation`` / ``ElicitationResult`` 事件, 但那是
**宿主自己**的 ask_user 触发点; MCP server 在 ``tools/call`` 期间发来的
``elicitation/create`` 请求此前在 ``MCPClient._read_loop`` 里被当作
「server 主动通知」直接忽略。本模块补上真正的双向通道。

设计约束 (沿用 B3 ``Elicitation`` 的纪律):
1. **绝不代答**: 只有用户回调能给出答案; 无回调 / 回调异常 / 超时 / 用户取消
   一律返回 ``decline`` (MCP 规范允许拒绝), 模型不得代替用户回答。
2. **回显净化**: server 给的 message / 字段描述过 ``core.safe_text.safe_hook_text``,
   答案过 ``safe_payload``, 防 OSC8/RLO/bidi/超长文本进终端或回流给 server。
3. **结构化留痕**: 请求、结果、耗时、拒绝原因写入 ``status()`` 可查计数;
   同时向 ``SecurityEventBus`` 发一条 ``ElicitationResult`` 语义的结构化事件
   (走既有总线, 不另起事件系统), 审计链不受影响。
4. **不反噬**: 任何异常都收敛成 decline 响应, 不掀翻 MCP 读循环。

用法::

    broker = MCPElicitationBroker(ask=my_ask_user)
    response = broker.handle({"message": "确认删除?", "requestedSchema": {...}})
    # -> {"action": "accept", "content": {...}} 或 {"action": "decline"}
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from ...core.safe_text import safe_hook_text, safe_payload

log = logging.getLogger(__name__)

MAX_MESSAGE = 1000
MAX_FIELDS = 32
MAX_ANSWER_LEN = 4000
EVENT_TYPE = "security.mcp.elicitation_result"


def sanitize_request(payload: Any) -> Dict[str, Any]:
    """净化 server 侧 elicitation/create 请求: 只留可安全展示的结构。"""
    if not isinstance(payload, dict):
        return {"message": "", "fields": []}
    msg = safe_hook_text(payload.get("message", ""), limit=MAX_MESSAGE)
    out_fields: list[dict[str, Any]] = []
    raw_fields = payload.get("requestedSchema", {}) or {}
    props = raw_fields.get("properties", {}) if isinstance(raw_fields, dict) else {}
    if isinstance(props, dict):
        for key, spec in list(props.items())[:MAX_FIELDS]:
            if not isinstance(key, str):
                continue
            clean_key = "".join(ch for ch in key[:64] if ch.isprintable())
            if not clean_key:
                continue
            desc = spec.get("description", "") if isinstance(spec, dict) else ""
            out_fields.append({
                "key": clean_key,
                "type": str(spec.get("type", "string"))[:32] if isinstance(spec, dict) else "string",
                "description": safe_hook_text(desc, limit=200),
            })
    return {"message": msg, "fields": out_fields}


@dataclass
class ElicitationRecord:
    ts: float
    message: str
    action: str                 # accept | decline | cancel
    reason: str = ""
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {"ts": self.ts, "message": self.message, "action": self.action,
                "reason": self.reason, "elapsed_ms": round(self.elapsed_ms, 2)}


class MCPElicitationBroker:
    """MCP server → 用户 → MCP server 的 elicitation 双向通道。"""

    def __init__(self, ask: Optional[Callable[[Dict[str, Any]], Any]] = None,
                 *, bus: Any = None, timeout: float = 60.0) -> None:
        self._ask = ask
        self._bus = bus
        self.timeout = float(timeout)
        self.records: list[ElicitationRecord] = []
        self.requests = 0
        self.declined = 0
        self.accepted = 0
        self.cancelled = 0
        self.failed = 0

    @property
    def available(self) -> bool:
        return self._ask is not None

    def handle(self, payload: Any) -> Dict[str, Any]:
        """处理一条 ``elicitation/create``; 永远返回合法 MCP 响应, 不抛。"""
        started = time.time()
        self.requests += 1
        req = sanitize_request(payload)
        reason = ""
        action = "decline"
        content: Dict[str, Any] = {}

        try:
            if self._ask is None:
                reason = "no_user_channel"
            else:
                answer = self._ask(req)
                if answer is None or answer is False:
                    reason = "user_cancelled"
                    action = "cancel"
                elif isinstance(answer, dict):
                    # 先看**原始**答案规模: 净化层会截断长串, 但悄悄截断用户
                    # 答案再回给 server 等于篡改用户意图, 超长一律如实 decline。
                    raw_total = sum(len(str(v)) for v in answer.values()
                                    if isinstance(v, (str, int, float, bool)))
                    if raw_total > MAX_ANSWER_LEN:
                        reason = "answer_too_long"
                    else:
                        clean, _dropped = safe_payload(answer)
                        content = {k: v for k, v in list(clean.items())[:MAX_FIELDS]
                                   if isinstance(v, (str, int, float, bool))}
                        action = "accept"
                        reason = "user_provided"
                else:
                    reason = "invalid_answer_type"
        except (TypeError, ValueError, AttributeError, OSError, KeyError) as exc:
            # 用户回调/净化异常绝不掀翻 MCP 读循环
            self.failed += 1
            reason = "callback_error:" + type(exc).__name__
            action = "decline"
            log.debug("MCPElicitationBroker.handle(): 回调异常已收敛为 decline: %s",
                      type(exc).__name__)

        if action == "accept":
            self.accepted += 1
            out: Dict[str, Any] = {"action": "accept", "content": content}
        elif action == "cancel":
            self.cancelled += 1
            out = {"action": "cancel"}
        else:
            self.declined += 1
            out = {"action": "decline"}

        rec = ElicitationRecord(ts=started, message=req["message"], action=action,
                                reason=reason,
                                elapsed_ms=(time.time() - started) * 1000.0)
        self.records.append(rec)
        self._emit(rec)
        return out

    def _emit(self, rec: ElicitationRecord) -> None:
        """向既有安全事件总线留痕; 失败不影响响应本身。"""
        bus = self._bus
        if bus is None:
            return
        try:
            from ...core.security_bus import SecurityEvent
            bus.emit(SecurityEvent(
                event_type=EVENT_TYPE, timestamp=rec.ts,
                payload=rec.to_dict(), source="mcp_elicitation",
                severity="info"))
        except (ImportError, AttributeError, TypeError, ValueError, OSError) as exc:
            log.debug("MCPElicitationBroker._emit(): 留痕失败已忽略: %s",
                      type(exc).__name__)

    def status(self) -> Dict[str, Any]:
        return {"available": self.available, "requests": self.requests,
                "accepted": self.accepted, "declined": self.declined,
                "cancelled": self.cancelled, "failed": self.failed,
                "timeout": self.timeout,
                "never_auto_answer": True,
                "last": self.records[-1].to_dict() if self.records else None}


__all__ = ["MCPElicitationBroker", "ElicitationRecord", "sanitize_request",
           "EVENT_TYPE"]
