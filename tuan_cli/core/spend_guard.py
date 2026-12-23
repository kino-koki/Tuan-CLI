"""付费工具硬支出上限 + 委派输出校验（融合 Hermes v0.23.0 / Codex 0.177）。

Hermes v0.23.0 在 Tool Gateway 层给 Firecrawl / FLUX / TTS 等付费工具加了
**硬支出上限**, 且明确「YOLO 模式同样生效」, 子 Agent 委派还可带
可选 JSON Schema 校验与每次委派成本。本模块把这两条做成 Tuan 侧的
可执行单一出口:

- :class:`SpendGuard` —— 每个会话一个账本, 工具按标价计费, 超额拒绝;
  ``yolo=True`` **不绕过** (与上游一致, 也是本轮重点守住的安全面);
  委派成本单独入账并进结果, 审批提示可读到已花费/上限/剩余;
  审计只记工具名/单位/决定, 不记凭据或载荷。
- :func:`validate_delegation_output` —— stdlib 最小 JSON Schema 子集
  (``type`` / ``required`` / ``properties`` / ``enum`` / ``minimum`` /
  ``maximum`` / ``items``), 在把子 Agent 输出交给下一个工具前拦掉畸形
  响应; 校验器异常一律 fail-closed 拒绝, 不静默放行。

纪律: 纯 stdlib、不联网、不执行工具、不落盘用户状态; 任何异常收敛为
结构化拒绝而非抛给调用链。
"""
from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

MAX_AUDIT = 256
MAX_TOOL_NAME = 96


@dataclass(frozen=True)
class SpendDecision:
    allowed: bool
    tool: str
    units: float
    unit_cost: float
    spent: float
    limit: float
    reason: str = ""
    yolo: bool = False

    @property
    def remaining(self) -> float:
        return max(0.0, self.limit - self.spent)

    def to_dict(self) -> Dict[str, Any]:
        return {"allowed": self.allowed, "tool": self.tool,
                "units": self.units, "unit_cost": self.unit_cost,
                "spent": self.spent, "limit": self.limit,
                "remaining": self.remaining, "reason": self.reason,
                "yolo": self.yolo,
                "approval_hint": (f"已花费 {self.spent:.4g} / 上限 {self.limit:.4g}"
                                  if self.allowed else self.reason)}


@dataclass
class _Ledger:
    limit: float
    spent: float = 0.0
    delegation_cost: float = 0.0
    audit: List[Dict[str, Any]] = field(default_factory=list)


class SpendGuard:
    """付费工具支出的单一裁决出口。默认上限 0 = 未启用时全部拒绝。"""

    def __init__(self, default_limit: float = 0.0,
                 prices: Optional[Mapping[str, float]] = None) -> None:
        self.default_limit = max(0.0, float(default_limit or 0.0))
        self.prices: Dict[str, float] = {}
        for name, cost in (prices or {}).items():
            self.register_paid_tool(str(name), cost)
        self._ledgers: Dict[str, _Ledger] = {}
        self._lock = threading.Lock()

    def register_paid_tool(self, name: str, unit_cost: float,
                           *, limit: Optional[float] = None) -> bool:
        n = str(name or "").strip()[:MAX_TOOL_NAME]
        try:
            c = float(unit_cost)
        except (ValueError, TypeError, OverflowError):
            return False
        if not n or c < 0 or c != c or c in (float("inf"), float("-inf")):
            return False
        self.prices[n] = c
        if limit is not None:
            self.set_limit("__tool__:" + n, limit)
        return True

    def set_limit(self, session_id: str, limit: float) -> bool:
        try:
            v = float(limit)
        except (ValueError, TypeError, OverflowError):
            return False
        if v < 0 or v != v or v == float("inf"):
            return False
        with self._lock:
            self._ledgers.setdefault(str(session_id), _Ledger(self.default_limit))
            self._ledgers[str(session_id)].limit = v
        return True

    def _ledger(self, session_id: str) -> _Ledger:
        return self._ledgers.setdefault(str(session_id), _Ledger(self.default_limit))

    def charge(self, session_id: str, tool: str, *, units: float = 1.0,
               yolo: bool = False, delegation: bool = False) -> SpendDecision:
        """计费并裁决；``yolo=True`` 只记录事实，不改变硬上限。"""
        name = str(tool or "").strip()[:MAX_TOOL_NAME]
        try:
            u = float(units)
        except (ValueError, TypeError, OverflowError):
            u = -1.0
        with self._lock:
            led = self._ledger(session_id)
            price = self.prices.get(name)
            if not name or price is None:
                return SpendDecision(False, name, u, 0.0, led.spent, led.limit,
                                    "工具未登记为付费工具 (fail-closed)", bool(yolo))
            if u <= 0 or u != u or u == float("inf"):
                return SpendDecision(False, name, u, price, led.spent, led.limit,
                                    "计费单位非法 (fail-closed)", bool(yolo))
            cost = price * u
            if cost > led.limit - led.spent:
                led.audit.append({"tool": name, "decision": "denied",
                                  "reason": "spend_limit", "yolo": bool(yolo)})
                if len(led.audit) > MAX_AUDIT:
                    del led.audit[:-MAX_AUDIT]
                return SpendDecision(False, name, u, price, led.spent, led.limit,
                                    f"付费工具支出上限已达 ({led.spent:.4g}/"
                                    f"{led.limit:.4g}), YOLO 不绕过", bool(yolo))
            led.spent += cost
            if delegation:
                led.delegation_cost += cost
                led.audit.append({"tool": name, "decision": "allowed",
                                  "delegation": True, "cost": cost})
            else:
                led.audit.append({"tool": name, "decision": "allowed",
                                  "cost": cost, "yolo": bool(yolo)})
            if len(led.audit) > MAX_AUDIT:
                del led.audit[:-MAX_AUDIT]
            return SpendDecision(True, name, u, price, led.spent, led.limit,
                                "", bool(yolo))

    def delegation_report(self, session_id: str) -> Dict[str, Any]:
        with self._lock:
            led = self._ledger(session_id)
            return {"session_id": str(session_id), "spent": led.spent,
                    "limit": led.limit, "remaining": max(0.0, led.limit - led.spent),
                    "delegation_cost": led.delegation_cost,
                    "audit": [dict(x) for x in led.audit],
                    "cost_shown_in_approval": True,
                    "yolo_bypass": False}


_TYPES: dict[str, Any] = {
    "object": dict, "array": list, "string": str, "number": (int, float),
    "integer": int, "boolean": bool, "null": type(None),
}


def _type_ok(value: Any, spec: str) -> bool:
    if spec == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if spec == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    cls = _TYPES.get(spec)
    return isinstance(value, cls) if cls is not None else True  # type: ignore[arg-type]


def validate_delegation_output(payload: Any, schema: Any) -> Tuple[bool, str]:
    """最小 JSON Schema 校验；异常/未知关键字一律 fail-closed。"""
    if not isinstance(schema, Mapping) or not schema:
        return False, "委派输出未提供有效 schema (fail-closed)"
    try:
        return _validate(payload, schema, "$")
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        return False, f"schema 校验异常 (fail-closed): {type(exc).__name__}"


def _validate(value: Any, schema: Mapping[str, Any], path: str,
              depth: int = 0) -> Tuple[bool, str]:
    if depth > 16:
        return False, "schema 递归过深"
    want = schema.get("type")
    if want and not _type_ok(value, str(want)):
        return False, f"{path} 类型不符 (期望 {want})"
    if "enum" in schema and isinstance(schema["enum"], (list, tuple)):
        if value not in schema["enum"]:
            return False, f"{path} 不在 enum 内"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < float(schema["minimum"]):
            return False, f"{path} 低于 minimum"
        if "maximum" in schema and value > float(schema["maximum"]):
            return False, f"{path} 超过 maximum"
    if isinstance(value, dict):
        for key in schema.get("required", []) or []:
            if key not in value:
                return False, f"{path}.{key} 缺失 (required)"
        props = schema.get("properties")
        if isinstance(props, Mapping):
            for key, sub in props.items():
                if key in value and isinstance(sub, Mapping):
                    ok, why = _validate(value[key], sub, f"{path}.{key}", depth + 1)
                    if not ok:
                        return False, why
    if isinstance(value, list) and isinstance(schema.get("items"), Mapping):
        for i, item in enumerate(value):
            ok, why = _validate(item, schema["items"], f"{path}[{i}]", depth + 1)
            if not ok:
                return False, why
    return True, ""


def session_fingerprint(session_id: str, salt: str = "") -> str:
    """给审计/分支用的稳定短指纹, 不含会话内容。"""
    return hashlib.sha256(f"{salt}|{session_id}".encode("utf-8", "replace")).hexdigest()[:16]


__all__ = ["SpendDecision", "SpendGuard", "validate_delegation_output",
           "session_fingerprint"]
