"""运行姿态 —— 把三条容易被误解的出厂默认值讲清楚（只读观测，不改裁决）。

* 后端名复用运行时真正的选择函数 ``tuan_cli.sandbox.backends.pick_backend``；
* 出网开关读 ``Config``（合并默认值）；
* 审计失败数读 ``core.security_auditor`` 的进程内计数器。
所有函数 fail-soft：探测失败返回 unknown 并带原因，绝不抛到 doctor。
"""
from __future__ import annotations
from typing import Any


def _config() -> Any | None:
    try:
        from ..config.loader import Config
        return Config()
    except Exception:
        return None


def effective_isolation_backend(cfg: Any | None = None) -> tuple[str, bool, str]:
    cfg = cfg if cfg is not None else _config()
    prefer = "auto"
    try:
        if cfg is not None:
            prefer = str((cfg.get("sandbox", {}) or {}).get("backend", "auto") or "auto")
        from ..sandbox.backends import pick_backend
        name, available = pick_backend(prefer)
        return str(name), bool(available), prefer
    except Exception as exc:
        return "unknown", False, f"{prefer} (探测异常: {type(exc).__name__})"


def network_deny_enabled(cfg: Any | None = None) -> bool:
    cfg = cfg if cfg is not None else _config()
    try:
        if cfg is None: return False
        sb = cfg.get("sandbox", {}) or {}
        return bool((sb.get("resource", {}) or {}).get("deny_network_by_default", False))
    except Exception:
        return False


def audit_failures() -> int:
    try:
        from .security_auditor import audit_failure_count
        return int(audit_failure_count())
    except Exception:
        return 0


def posture(cfg: Any | None = None) -> dict[str, Any]:
    backend, available, prefer = effective_isolation_backend(cfg)
    return {"isolation_backend": backend, "isolation_available": available,
            "isolation_prefer": prefer,
            "network_deny_default": network_deny_enabled(cfg),
            "audit_failures": audit_failures()}


def summary_lines(cfg: Any | None = None) -> list[str]:
    p = posture(cfg)
    backend = p["isolation_backend"]
    note = "" if p["isolation_available"] else " (不可用 → 上层 fail-closed 拒绝)"
    warn = " WARN: local 无 OS 级隔离, 仅静态滤网兜底" if backend == "local" else ""
    return [
        f"isolation backend: {backend}{note} | configured: {p['isolation_prefer']}{warn}",
        "network default: " + ("deny (deny_network_by_default=true)" if p["network_deny_default"]
                               else "allow (deny_network_by_default=false)"),
        f"audit failures: {p['audit_failures']}"
        + (" WARN: 审计行有静默丢失" if p["audit_failures"] > 0 else ""),
    ]
