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
        from .._policy_defaults import DEFAULT_DENY_NETWORK_BY_DEFAULT
        return bool((sb.get("resource", {}) or {}).get(
            "deny_network_by_default", DEFAULT_DENY_NETWORK_BY_DEFAULT))
    except Exception:
        return False


def audit_failures() -> int:
    try:
        from .security_auditor import audit_failure_count
        return int(audit_failure_count())
    except Exception:
        return 0


def audit_replayed() -> int:
    try:
        from .security_auditor import audit_replayed_count
        return int(audit_replayed_count())
    except Exception:
        return 0


def audit_dropped() -> int:
    try:
        from .security_auditor import audit_dropped_count
        return int(audit_dropped_count())
    except Exception:
        return 0


def fusion_posture(cfg: Any | None = None) -> dict[str, Any]:
    """融合编译点 + 内核强制层的有效姿态 (只读, 探测失败一律 unknown)。

    与 effective_isolation_backend 的区别: 那里回答"选了哪个后端",
    这里回答"实际执行面是不是融合内核、内核能力缺了哪一层"。
    doctor 若只报 isolation backend 不报这层, 用户会以为自己看到的后端名
    就是执行面 —— 而融合启用时执行面是 claude-codex-fused。
    """
    cfg = cfg if cfg is not None else _config()
    out: dict[str, Any] = {
        "fused_enabled": False, "execution_backend": "unknown",
        "kernel_guard_enabled": False, "strict_backend": False,
        "hide_host_secrets": True, "kernel_available": False,
        "landlock_abi": 0, "missing_kernel_layers": [],
        "arch_supported": False, "arch_detail": "", "audit_arch": "0x0",
    }
    try:
        sb = ((cfg.get("sandbox", {}) or {}) if cfg is not None else {}) or {}
        fu = sb.get("fusion") or {}
        kg = sb.get("kernel_guard") or {}
        out["fused_enabled"] = bool(fu.get("enabled", True))
        out["kernel_guard_enabled"] = bool(kg.get("enabled", True))
        out["strict_backend"] = bool(fu.get("strict_backend", False))
        out["hide_host_secrets"] = bool(fu.get("hide_host_secrets", True))
        backend, available, _ = effective_isolation_backend(cfg)
        out["execution_backend"] = (
            "claude-codex-fused" if (out["fused_enabled"] and
                                     backend == "bwrap-hardened" and available)
            else backend)
        from . import os_guard
        caps = os_guard.probe_capabilities()
        out["kernel_available"] = bool(caps.available)
        out["landlock_abi"] = int(caps.landlock_abi)
        out["arch_supported"] = bool(caps.arch_supported)
        out["arch_detail"] = str(caps.arch_detail)
        out["audit_arch"] = f"0x{caps.audit_arch:X}"
        s = os_guard.hardening_summary(caps, network=False)
        # 能力矩阵里标 unavailable 的层如实列出, 不冒充已生效
        out["missing_kernel_layers"] = [
            l["layer"] for l in s["layers"] if l["state"] == "unavailable"]
    except Exception as exc:  # noqa: BLE001 - fail-soft, 绝不抛到 doctor
        out["execution_backend"] = f"unknown (探测异常: {type(exc).__name__})"
    return out


def posture(cfg: Any | None = None) -> dict[str, Any]:
    backend, available, prefer = effective_isolation_backend(cfg)
    fp = fusion_posture(cfg)
    return {"isolation_backend": backend, "isolation_available": available,
            "isolation_prefer": prefer,
            "network_deny_default": network_deny_enabled(cfg),
            "audit_failures": audit_failures(),
            "audit_replayed": audit_replayed(),
            "audit_dropped": audit_dropped(),
            "execution_backend": fp["execution_backend"],
            "fusion": fp}


def summary_lines(cfg: Any | None = None) -> list[str]:
    """三条核心行, 固定的 grep-friendly 口径 (既有契约, 不随功能增加行数)。

    `tuan doctor --compact | grep -i isolation/network/audit` 依赖这三条;
    融合层的附加行由 :func:`fusion_lines` 单独提供, 不挤进这里。
    """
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


def internet_lines() -> list[str]:
    """Internet 出网总闸姿态 (纯文本无 ANSI, 供 doctor --compact)。"""
    try:
        from .. import net_gate
        st = net_gate.status()
        on = bool(st["enabled"])
        s = st.get("stats") or {}
        return [
            "internet gate: " + ("ON (允许供应商以外地址)" if on else
                                 "OFF (仅供应商地址 + 本机回环)")
            + f" | source={st.get('source')} | provider_hosts={st.get('provider_host_count')}"
            + f" | hook={'installed' if st.get('installed') else 'NOT INSTALLED'}",
            f"internet denials: {s.get('denied', 0)} (本进程被总闸拒绝的出站连接数)",
        ]
    except Exception as exc:  # 宽异常兜底 (fail-closed): 姿态读取失败如实标注
        return [f"internet gate: UNKNOWN ({type(exc).__name__}, 按 OFF 处理)"]


def setup_lines() -> list[str]:
    """首次启动/升级姿态 + 全平台 OS 强制能力 (doctor --compact 纯文本)。"""
    try:
        from .. import child_guard, platform_guard, security_setup as ss
        return [*ss.posture_lines(), *platform_guard.posture_lines(),
                *child_guard.status_lines()]
    except Exception as exc:  # 宽异常兜底 (fail-closed): 姿态读取失败如实标注
        return [f"security setup: UNKNOWN ({type(exc).__name__}, 按最严格处理)"]


def fusion_lines(cfg: Any | None = None) -> list[str]:
    """融合执行面 / 内核缺层的附加行 (同样纯文本无 ANSI, 供 doctor --compact)。"""
    fp = fusion_posture(cfg)
    lines = [
        f"execution backend: {fp['execution_backend']} | "
        f"fused={'on' if fp['fused_enabled'] else 'off'} "
        f"| kernel_guard={'on' if fp['kernel_guard_enabled'] else 'off'}",
    ]
    miss = fp["missing_kernel_layers"]
    if miss:
        lines.append(
            f"kernel layers unavailable: {', '.join(miss)} "
            f"(landlock_abi={fp['landlock_abi']}; 如实标注, 不冒充已生效)")
    else:
        lines.append("kernel layers unavailable: none")
    if not fp["arch_supported"]:
        lines.append(f"kernel arch unsupported: {fp['audit_arch']} "
                     f"({fp['arch_detail']}; 内核强制后端 fail-closed)")
    if not fp["hide_host_secrets"]:
        lines.append("WARN: host secret hiding disabled (只读根不挡读)")
    return lines


def os_boundary_lines(*, probe: Any = None) -> list[str]:
    """B2: OS 级默认执行边界的附加行 (doctor --compact 纯文本, 不改三行契约)。"""
    try:
        from ..sandbox.os_boundary import boundary_lines
        return boundary_lines(probe=probe)
    except (ImportError, OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:  # fail-soft, 绝不抛到 doctor
        # 闭合边界: 观测异常同样按 fail-closed 表述, 不再说 auto 降级。
        return [f"os boundary: UNKNOWN ({type(exc).__name__}, 按 fail-closed 处理)"]


def whole_process_lines() -> list[str]:
    """整进程 OS 边界 (whole_process_sandbox) 的 doctor --compact 姿态行。"""
    try:
        from ..whole_process_sandbox import posture_lines
        return posture_lines()
    except (ImportError, OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:  # fail-soft
        return [f"whole-process sandbox: UNKNOWN ({type(exc).__name__}, 按未进入处理)"]


def managed_dropin_lines(*, home: Any = None) -> list[str]:
    """B7: 组织级下发的附加行 (doctor --compact 纯文本, 不改三行契约)。"""
    try:
        from ..config.managed_dropins import dropin_lines
        return dropin_lines(home)
    except (OSError, ValueError, TypeError, AttributeError, ImportError) as exc:
        return [f"managed dropins: UNKNOWN ({type(exc).__name__}, 按不下发处理)"]
