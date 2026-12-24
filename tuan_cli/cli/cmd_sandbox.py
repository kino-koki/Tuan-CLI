"""tuan sandbox —— 进程隔离沙箱可观测性 (差异化能力)。

Claude Code 使用 Docker 沙箱 (--sandbox docker), 但**没有**第一等的沙箱
裁决/策略可观测命令 —— 用户无法回答「我的沙箱到底拦截了什么、用什么后端、
副本模式是否生效」。Tuan-CLI 的 :mod:`tuan_cli.sandbox` 是核心差异化能力
(4 层滤网 L0 意图 → L1 信任 → L2 资源 → L3 强隔离 + copy-diff-apply 副本),
本模块把这条流水线暴露为可审计命令:

    tuan sandbox assess "<command>"      完整 4 层滤网裁决 (差异化)
    tuan sandbox policy                  当前沙箱策略 + 可用后端 (差异化)
    tuan sandbox backends                探测本机可用隔离后端 (差异化)
    tuan sandbox trace --last N          最近沙箱裁决 (若已接审计/总线)
    tuan sandbox kernel                  L4 内核强制能力矩阵 + 逐层自检
    tuan sandbox exec "<cmd>"            在真实内核沙箱中执行一条命令

与 ``safe risk`` (六维风险向量, 纯风险构成) 不同: ``sandbox assess`` 是
**真实执行层裁决** (谁在 L0-L3 哪层拦截、建议哪个执行域、是否强隔离),
两者互补 —— risk 解释「为什么危险」, sandbox 解释「实际怎么裁决」。
"""

from __future__ import annotations

import logging
import json
import os
import sys
from typing import Any, Dict, List

from ..config import Config
from ..config.loader import home_dir
from ._ui_singleton import console



log = logging.getLogger(__name__)
def _build_sandbox() -> Any:
    """按配置构建 SandboxManager (生产工厂, 含审计/总线接线)。"""
    from ..sandbox.manager import SandboxManager

    cfg = Config()
    policy = cfg.get("sandbox", {}) or {}
    auditor = None
    bus = None
    try:
        from ..core.security_auditor import SecurityAuditor

        auditor = SecurityAuditor(home=home_dir())
    except Exception as exc:  # noqa: BLE001 - 审计不可用不阻塞
        log.debug("安全路径 fallback 降级: %s", exc)
        auditor = None
    try:
        from ..core.security_bus import get_security_bus

        bus = get_security_bus()
    except Exception as exc:  # noqa: BLE001
        log.debug("安全路径 fallback 降级: %s", exc)
        bus = None
    return SandboxManager(policy, auditor=auditor, bus=bus)


def _payload_for(command: str, workspace: str, yolo: bool) -> Any:
    """构造命令 Payload (与 assess_command 同构)。"""
    from ..sandbox.verdict import Payload

    return Payload(
        tool_name="run_shell",
        text=[command],
        command=command,
        method="shell",
        workspace=workspace,
        trust_level=None,
        plan_mode=False,
        yolo=yolo,
        require_confirm=not yolo,
        meta={},
    )


def cmd_sandbox(args: Any) -> int:
    """tuan sandbox 入口: 沙箱可观测性。"""
    sub = getattr(args, "sandbox_cmd", None) or "policy"

    if sub == "assess":
        return _sandbox_assess(args)
    if sub == "policy":
        return _sandbox_policy(args)
    if sub == "backends":
        return _sandbox_backends(args)
    if sub == "trace":
        return _sandbox_trace(args)
    if sub == "kernel":
        return _sandbox_kernel(args)
    if sub == "exec":
        return _sandbox_exec(args)
    if sub == "fused":
        return _sandbox_fused(args)
    if sub == "escape-test":
        return _sandbox_escape_test(args)
    if sub == "egress-test":
        return _sandbox_egress_test(args)
    console.print("未知子命令。可用: assess / policy / backends / trace / kernel / exec / fused / escape-test / egress-test")
    return 1


def _sandbox_assess(args: Any) -> int:
    """对单条命令跑完整 4 层滤网, 展示真实裁决 (第 37 个独特功能)。

      tuan sandbox assess "rm -rf /"
      tuan sandbox assess "git push" --workspace e:\\proj --yolo --json
    """
    command = getattr(args, "command", "")
    workspace = getattr(args, "workspace", None) or os.getcwd()
    yolo = bool(getattr(args, "yolo", False))
    json_mode = bool(getattr(args, "json", False))
    if not command:
        console.print("[red]用法: tuan sandbox assess \"<命令>\" [--workspace DIR] [--yolo] [--json][/red]")
        return 1

    mgr = _build_sandbox()
    payload = _payload_for(command, workspace, yolo)
    verdict = mgr.assess(payload)

    if json_mode:
        sys.stdout.write(json.dumps({
            "command": command,
            "workspace": workspace,
            "yolo": yolo,
            "action": verdict.action.value,
            "layer": verdict.layer,
            "severity": verdict.severity,
            "reason": verdict.reason,
            "suggestions": list(verdict.suggestions),
            "blocks": verdict.blocks,
            "isolate": verdict.isolate,
            "network_allowed": verdict.network,
            "backend": verdict.backend,
            "workspace_mode": verdict.workspace_mode,
            "memory_mb": verdict.memory_mb,
        }, ensure_ascii=False, indent=2) + "\n")
        return 0

    act_color = {"allow": "green", "confirm": "yellow",
                 "isolate": "orange", "deny": "red"}
    sev_color = {"info": "dim", "low": "cyan", "medium": "yellow",
                 "high": "orange", "critical": "red"}
    color = act_color.get(verdict.action.value, "dim")
    sev = sev_color.get(verdict.severity, "dim")

    console.print("\n[bold]=== 沙箱 4 层滤网裁决 ===[/bold]\n")
    console.print(f"  命令: [dim]{command[:90]}{'…' if len(command) > 90 else ''}[/dim]")
    console.print(f"  工作区: [dim]{workspace}[/dim]"
                  + ("  [dim](yolo 模式)[/dim]" if yolo else ""))
    console.print(f"\n  [bold]裁决[/bold]: [{color}]{verdict.action.value.upper()}[/{color}]"
                  f"  ([{sev}]{verdict.severity}[/{sev}])")
    console.print(f"  [bold]命中层[/bold]: {verdict.layer} "
                  f"(L0 意图 / L1 信任 / L2 资源 / L3 强隔离)")
    if verdict.reason:
        console.print(f"  [bold]理由[/bold]: {verdict.reason}")
    if verdict.suggestions:
        console.print("  [bold]建议[/bold]:")
        for s in verdict.suggestions:
            console.print(f"    [dim]· {s}[/dim]")

    console.print("\n  [bold]执行域[/bold]")
    console.print(f"    隔离: {'[yellow]需要[/yellow]' if verdict.isolate else '[green]不需要[/green]'}")
    console.print(f"    后端: {verdict.backend or 'auto'}")
    console.print(f"    工作区模式: {verdict.workspace_mode} "
                  "(direct=真工作区 / copy_diff_apply=隔离副本)")
    console.print(f"    网络: {'[green]允许[/green]' if verdict.network else '[yellow]阻断[/yellow]'}")
    if verdict.memory_mb:
        console.print(f"    内存上限: {verdict.memory_mb} MB")

    if verdict.blocks:
        console.print("\n[red]→ 该命令会被沙箱拦截 (fail-closed)[/red]")
    elif verdict.isolate:
        console.print("\n[orange]→ 该命令将隔离执行 (副本或强后端)[/orange]")
    else:
        console.print("\n[green]→ 该命令允许直跑 (宿主)[/green]")

    console.print("\n[dim]提示: safe risk 看六维风险构成; sandbox policy 看策略; "
                  "sandbox trace 看历史裁决[/dim]")
    return 0


def _sandbox_policy(args: Any) -> int:
    """当前沙箱策略 (合并默认值) + 启用状态 (第 37 个独特功能)。

    Claude Code 的 --sandbox docker 是一个开关, 无策略透明度; 这里展示
    resource 限制 / 后端选择 / 副本阈值 / 域名白名单, 让用户知道沙箱到底
    承诺了什么约束 —— 避免「以为隔离了其实没隔离」。
    """
    json_mode = bool(getattr(args, "json", False))
    try:
        cfg = Config()
        raw_policy = cfg.get("sandbox", {}) or {}
    except Exception as exc:  # noqa: BLE001
        log.debug("安全路径 fallback 降级: %s", exc)
        console.print(f"[red]读取配置失败: {exc}[/red]")
        return 1

    from ..sandbox.manager import DEFAULT_POLICY, json_deep_merge

    merged = json_deep_merge(DEFAULT_POLICY, raw_policy)
    resource = merged.get("resource", {}) or {}
    # v51: 融合层「未配置即默认启用」(见 core.runtime_posture.fusion_posture,
    # fu.get("enabled", True)), 但 DEFAULT_POLICY 没有 fusion 段 —— 此前
    # --json 输出 fusion={}、文本显示「✗ 未启用」, 与运行姿态的
    # fused_enabled=True 双向矛盾。这里从同一真源补出 enabled, 不另写默认值。
    from ..core.runtime_posture import fusion_posture
    fusion_view = dict(merged.get("fusion", {}) or {})
    try:
        fusion_view["enabled"] = bool(fusion_posture(cfg)["fused_enabled"])
    except Exception as exc:  # noqa: BLE001 - 探测异常时退回显式配置, 不伪造真值
        log.debug("fusion_posture 读取失败 (用显式配置): %s", exc)
        fusion_view.setdefault("enabled", bool(fusion_view.get("enabled", True)))

    if json_mode:
        sys.stdout.write(json.dumps({
            "enabled": bool(merged.get("enabled", True)),
            "backend": merged.get("backend", "auto"),
            "enforce_required": bool(merged.get("enforce_required", True)),
            "deny_unknown_shell": bool(merged.get("deny_unknown_shell", False)),
            "resource": resource,
            "kernel_guard": merged.get("kernel_guard", {}) or {},
            "fusion": fusion_view,
            "allowed_domains": list(merged.get("allowed_domains", []) or []),
            "configured_overrides": list(raw_policy.keys()),
        }, ensure_ascii=False, indent=2) + "\n")
        return 0

    enabled = bool(merged.get("enabled", True))
    console.print("\n[bold]=== 沙箱策略 ===[/bold]\n")
    console.print(f"  启用: {'[green]✓ 开启[/green]' if enabled else '[red]✗ 关闭[/red]'}")
    console.print(f"  后端: {merged.get('backend', 'auto')} "
                  f"(auto=强度降序 bwrap-hardened→docker→seatbelt→jobobject→local)")
    console.print(f"  无强后端时 fail-closed: "
                  f"{'[green]✓ 拒绝[/green]' if merged.get('enforce_required', True) else '[red]✗ 静默降级[/red]'}")
    console.print(f"  未知 shell 拒绝: {merged.get('deny_unknown_shell', False)}")

    console.print("\n  [bold]资源限制[/bold]")
    for key, label in (("max_memory_mb", "内存上限 MB"),
                       ("max_timeout", "超时秒"),
                       ("cpu_rate_pct", "CPU 速率 %"),
                       ("active_process_limit", "活跃进程上限"),
                       ("kill_timeout_seconds", "终止宽限秒"),
                       ("isolate_copy_threshold", "副本隔离阈值")):
        val = resource.get(key, 0)
        if key == "isolate_copy_threshold":
            console.print(f"    {label}: {val} (高危以上走 copy-diff-apply)")
        elif val:
            console.print(f"    {label}: {val}")
        else:
            console.print(f"    {label}: [dim]不限[/dim]")

    domains = merged.get("allowed_domains", []) or []
    console.print(f"  域名白名单: {', '.join(domains) if domains else '[dim]未设置 (默认阻断网络)[/dim]'}")

    fu = fusion_view
    console.print("\n  [bold]L5 融合编译点 (Claude × Codex)[/bold]")
    console.print(f"    启用: {'[green]✓[/green]' if fu.get('enabled') else '[red]✗[/red]'}  "
                  f"Codex 轴: {fu.get('codex_mode', 'workspace-write')}  "
                  f"Claude 轴: {fu.get('claude_permission_mode', 'default')}")
    console.print(f"    网络: {'allow' if fu.get('network') else 'deny'}  "
                  f"宿主密钥遮蔽: {'[green]✓[/green]' if fu.get('hide_host_secrets', True) else '[red]✗ 降级[/red]'}  "
                  f"严格后端: {fu.get('strict_backend', False)}")
    if fu.get("disable_sandbox"):
        console.print(f"    [red]显式豁免: {fu.get('disable_reason', '(无 reason)')} "
                      f"— 执行域无内核强制, L0 硬红线仍生效[/red]")

    kg = merged.get("kernel_guard", {}) or {}
    console.print("\n  [bold]L4 内核强制层[/bold]")
    console.print(f"    启用: {'[green]✓[/green]' if kg.get('enabled') else '[red]✗[/red]'}  "
                  f"能力缺失时 fail-closed: {'[green]✓[/green]' if kg.get('enforce_required', True) else '[red]✗[/red]'}  "
                  f"逐层自检: {'[green]✓[/green]' if kg.get('selftest', True) else '[red]✗[/red]'}")
    if kg.get("require_layers"):
        console.print(f"    额外必需层: {', '.join(kg['require_layers'])}")
    if kg.get("blocked_paths"):
        console.print(f"    覆盖路径: {', '.join(kg['blocked_paths'])}")
    if kg.get("writable_paths"):
        console.print(f"    额外可写: {', '.join(kg['writable_paths'])}")

    console.print("\n[dim]说明: copy_diff_apply=高危命令在隔离副本执行, diff 预览+确认后才写回; "
                  "sandbox backends 看本机后端, sandbox kernel 看内核逐层自检证据[/dim]")
    return 0


def _sandbox_backends(args: Any) -> int:
    """探测本机可用隔离后端 (第 37 个独特功能)。

    Claude Code 沙箱后端是黑箱 (docker 存在才可用); 这里逐后端探测,
    如实汇报「能真正强制隔离」还是「降级裸跑」—— 防止选了不可用后端
    却在 enforce_required 关闭时静默裸执行。
    """
    json_mode = bool(getattr(args, "json", False))
    from ..sandbox.backends import pick_backend, detect_backends

    try:
        backend_list = detect_backends()
    except Exception as exc:  # noqa: BLE001
        log.debug("安全路径 fallback 降级: %s", exc)
        console.print(f"[red]后端探测失败: {exc}[/red]")
        return 1
    available = [b["name"] for b in backend_list if b.get("available")]

    chosen, ok = pick_backend("auto")
    chosen_reason = "可用强后端" if ok else "仅本地降级"
    # 选中的后端名不一定是真正执行面: 融合启用时由 FusedKernel 接管
    try:
        from ..core.runtime_posture import fusion_posture
        fp = fusion_posture()
        execution_backend = str(fp["execution_backend"])
        fused = bool(fp["fused_enabled"])
    except Exception as exc:  # noqa: BLE001 - 观测项不反噬命令
        log.debug("融合姿态探测降级: %s", exc)
        execution_backend, fused = chosen, False

    if json_mode:
        sys.stdout.write(json.dumps({
            "available": available,
            "all_backends": backend_list,
            "chosen": chosen,
            "chosen_ok": ok,
            "chosen_reason": chosen_reason,
            "execution_backend": execution_backend,
            "fused": fused,
            "execution_note": (
                "bwrap-hardened 经融合编译点执行, 双轴证据见 tuan sandbox fused"
                if fused and execution_backend == "claude-codex-fused" else
                "执行面与选中后端一致 (未走融合编译点)"),
        }, ensure_ascii=False, indent=2) + "\n")
        return 0

    console.print("\n[bold]=== 沙箱隔离后端探测 ===[/bold]\n")
    if not available:
        console.print("[red]无可用强隔离后端[/red]")
        console.print("  若 enforce_required=true, 高危命令将被 fail-closed 拒绝")
        console.print("  (而非静默降级裸跑) —— 这是设计意图, 不是缺陷。")
        return 0
    for b in available:
        console.print(f"  [green]✓[/green] {b}")
    console.print(f"\n  自动选中: [bold]{chosen}[/bold]")
    if chosen_reason:
        console.print(f"  [dim]{chosen_reason}[/dim]")
    console.print(f"  实际执行面: [bold]{execution_backend}[/bold]"
                  f"{' [dim](融合编译点接管, 含双轴证据)[/dim]' if fused and execution_backend == 'claude-codex-fused' else ''}")
    console.print("\n[dim]说明: local=裸跑非 OS 级隔离; bwrap-hardened=内核强制; "
                  "docker/landlock/seatbelt/jobobject=无逐层自检证据的旧强后端; "
                  "若自动选中 local 且 enforce_required, 高危命令会 fail-closed[/dim]")
    return 0


def _sandbox_trace(args: Any) -> int:
    """最近沙箱裁决 (从审计/总线回读, 第 37 个独特功能)。

    若沙箱接入了 SecurityAuditor (内存缓冲) 或 SecurityEventBus (持久 JSONL),
    这里回读最近 N 条 DENY/ISOLATE 裁决, 形成「沙箱拦截史」—— 回答
    「这段时间沙箱拦了什么」, 是审计闭环的可观测面。
    """
    json_mode = bool(getattr(args, "json", False))
    limit = int(getattr(args, "limit", 20) or 20)

    records: list[dict[str, Any]] = []
    chain: dict[str, Any] = {"ok": True, "has_chain": False,
                             "reason": "总线不可用", "lines": 0}
    # 优先持久总线 (~/.tuan/security-audit.jsonl)
    try:
        from ..core.security_bus import get_security_bus, verify_audit_chain

        bus = get_security_bus()
        # 离线核验整条持久化审计链 (改行/删行/重排/序号跳变都会显形)
        try:
            p = getattr(bus, "_persist_path", None) or (home_dir() / "security-audit.jsonl")
            chain = verify_audit_chain(p)
        except Exception as exc:  # noqa: BLE001 - 校验失败不反噬回读
            chain = {"ok": False, "has_chain": False, "reason": f"校验异常: {type(exc).__name__}"}
        events = bus.get_events(limit=limit)
        for ev in events:
            payload = ev.to_dict().get("payload", {}) or {}
            records.append({
                "ts": ev.timestamp,
                "type": ev.event_type,
                "source": getattr(ev, "source", "sandbox") or "sandbox",
                "severity": ev.severity,
                "command": (payload.get("command", "") or "")[:120],
                "layer": payload.get("layer", ""),
                "reason": payload.get("reason", ""),
                "event_type": ev.event_type,
                "execution_path": payload.get("execution_path", ""),
                "enforced": payload.get("enforced"),
                "confirmed_count": len(payload.get("confirmed") or []),
                "effective_fs_mode": payload.get("effective_fs_mode", ""),
                "network_posture": payload.get("network_posture", ""),
                "plan_digest": str(payload.get("plan_digest", "") or "")[:16],
                "terminal_refusal": payload.get("terminal_refusal", False),
            })
    except Exception as _fb_exc:  # noqa: BLE001 - 总线不可用回退审计
        log.debug("安全路径 fallback 降级: %s", _fb_exc)
        try:
            from ..core.security_auditor import SecurityAuditor

            auditor = SecurityAuditor(home=home_dir())
            for rec in auditor.recent_alerts(limit):
                records.append({
                    "ts": rec.get("timestamp", 0),
                    "type": rec.get("module", "sandbox"),
                    "source": rec.get("module", "sandbox"),
                    "severity": rec.get("severity", "?"),
                    "command": (rec.get("input_summary", "") or "")[:120],
                    "layer": (rec.get("context", {}) or {}).get("layer", ""),
                    "reason": (rec.get("reasons") or [""])[0] if rec.get("reasons") else "",
                })
        except Exception as exc:  # noqa: BLE001
            log.debug("安全路径 fallback 降级: %s", exc)
            console.print(f"[red]读取沙箱裁决历史失败: {exc}[/red]")
            return 1

    if json_mode:
        sys.stdout.write(json.dumps({
            "records": records,
            "count": len(records),
            "chain": chain,
        }, ensure_ascii=False, indent=2) + "\n")
        return 0

    console.print("\n[bold]=== 最近沙箱裁决 ===[/bold]\n")
    if not records:
        console.print("[dim]暂无沙箱裁决记录 (运行 tuan sandbox assess 产生, 或开启审计后跑会话)[/dim]")
        return 0
    sev_color = {"info": "dim", "low": "cyan", "medium": "yellow",
                 "high": "orange", "critical": "red"}
    for r in records:
        ts = r.get("ts", 0)
        try:
            import time as _t
            tstr = _t.strftime("%m-%d %H:%M", _t.localtime(ts)) if ts else "-"
        except (TypeError, ValueError, OSError):
            tstr = "-"
        sev = r.get("severity", "?")
        color = sev_color.get(sev, "dim")
        console.print(f"  {tstr}  [{color}]{sev:<8}[/{color}] "
                      f"{r.get('type', '?')}  {r.get('command', '')}")
        if r.get("reason"):
            console.print(f"      [dim]{r['reason'][:80]}[/dim]")
        if r.get("event_type") == "security.sandbox.executed":
            mark = "[green]✓[/green]" if r.get("enforced") else "[red]✗[/red]"
            console.print(
                f"      [dim]执行面 {r.get('execution_path', '?')} "
                f"强制={mark} 证实 {r.get('confirmed_count', 0)} 层 "
                f"fs={r.get('effective_fs_mode') or '-'} "
                f"net={r.get('network_posture') or '-'} "
                f"plan={r.get('plan_digest') or '-'}"
                f"{' [red]终态拒绝[/red]' if r.get('terminal_refusal') else ''}[/dim]")

    mark = "[green]✓[/green]" if chain.get("ok") else "[red]✗[/red]"
    console.print(f"\n  审计链: {mark} {chain.get('lines', 0)} 行"
                  f"{'  head=' + str(chain.get('head', ''))[:12] if chain.get('has_chain') else ''}"
                  + (f"  [red]{chain.get('reason', '')}[/red]" if chain.get("reason") else ""))
    console.print("\n[dim]说明: 记录来自 SecurityEventBus (持久) 或 SecurityAuditor (内存); "
                  "sandbox assess 主动触发裁决, 实际执行终态由 sandbox.executed 事件给出; "
                  "审计链离线核验改行/删行/重排[/dim]")
    return 0


def _sandbox_kernel(args: Any) -> int:
    """L4 内核强制能力矩阵: 本机真实内核支持什么、逐层自检证实了什么。

    与 ``sandbox backends`` 的区别: backends 回答"选了哪个后端", kernel 回答
    "内核原语到底有没有生效" —— 逐层列出 namespace / seccomp-bpf / landlock /
    capabilities / rlimits / mount, 并给出一次真实自检的证据, 不拿名字冒充能力。
    """
    json_mode = bool(getattr(args, "json", False))
    from ..core import os_guard
    from ..core.sandbox_provider import HardenedBwrapSandbox

    caps = os_guard.probe_capabilities()
    summary = os_guard.hardening_summary(caps, network=False)
    hc = HardenedBwrapSandbox().healthcheck() if caps.available else {
        "available": False, "detail": "内核强制后端不可用", "evidence": {}}
    payload = {"capabilities": caps.to_dict(), "layers": summary["layers"],
               "arch": summary["arch"],
               "required_layers": summary["required_layers"],
               "healthcheck": {k: v for k, v in hc.items() if k != "caps"},
               "enforced": bool(hc.get("available"))}
    if json_mode:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0

    console.print("\n[bold]=== L4 内核强制能力矩阵 ===[/bold]\n")
    console.print(f"  内核: {caps.kernel} / {caps.arch}  |  bwrap: {caps.bwrap_version or '无'}")
    console.print(f"  seccomp 架构: {'[green]✓[/green]' if caps.arch_supported else '[red]✗[/red]'} "
                  f"0x{caps.audit_arch:X}  [dim]{caps.arch_detail}[/dim]")
    console.print(f"  Landlock: {caps.landlock_detail}")
    for l in summary["layers"]:
        mark = "[green]✓[/green]" if l["state"].startswith("available") else "[red]✗[/red]"
        detail = f"  [dim]{l.get('detail', '')}[/dim]" if l.get("detail") else ""
        console.print(f"  {mark} {l['layer']:<20} {l['name']}{detail}")
    console.print("\n  [bold]逐层自检[/bold]")
    # v65: hc 是 healthcheck 结果与本地字典的联合, 推断值类型为 Any|object;
    # 显式校验列表形状再拼接, 不靠 # type: ignore 铺过去。
    evidence = hc.get("evidence")
    evidence = evidence if isinstance(evidence, dict) else {}
    confirmed = evidence.get("confirmed", []) or hc.get("confirmed", [])
    confirmed = list(confirmed) if isinstance(confirmed, (list, tuple)) else []
    console.print(f"    已证实: {', '.join(str(x) for x in confirmed) if confirmed else '[dim]无[/dim]'}")
    console.print(f"    结论: {'[green]内核强制生效[/green]' if hc.get('available') else '[red]未生效 (fail-closed)[/red]'}")
    console.print("\n[dim]说明: enforced 只在 guard entry 于沙箱内实测每层后给出; "
                  "拿不到的原语如实标注, 不会宣称可用[/dim]")
    return 0 if hc.get("available") else 2


def _sandbox_exec(args: Any) -> int:
    """在真实内核沙箱中执行一条命令, 并展示逐层自检证据。"""
    json_mode = bool(getattr(args, "json", False))
    command = getattr(args, "command", "")
    if not command:
        console.print("[red]用法: tuan sandbox exec \"<命令>\" [--network] [--workspace DIR][/red]")
        return 1
    from types import SimpleNamespace
    from ..core import os_guard
    from ..sandbox.verdict import Action, Verdict

    caps = os_guard.probe_capabilities()
    if not caps.available:
        console.print(f"[red]本机无可用内核强制后端: "
                      f"{caps.arch_detail or caps.landlock_detail}[/red]")
        return 2
    ws = getattr(args, "workspace", None) or os.getcwd()
    network = bool(getattr(args, "network", False))
    timeout = float(getattr(args, "timeout", 60) or 60)

    # 走统一管线: 先过完整 L0-L4 滤网裁决, 再由 SandboxManager 经 plan_egress
    # 生成脱敏 env / 出网计划, 最后落到内核强制后端。绝不直接调 provider.run
    # (那会绕过 egress guard、审计与 fail-closed 路由)。
    mgr = _build_sandbox()
    verdict = mgr.assess(_payload_for(command, ws, False))
    if verdict.blocks:
        msg = f"滤网拒绝执行: [{verdict.layer}] {verdict.reason}"
        sys.stdout.write(json.dumps({"denied": True, "verdict": verdict.describe()},
                                    ensure_ascii=False, indent=2) + "\n") if json_mode \
            else console.print(f"[red]{msg}[/red]")
        return 2

    overrides = {}
    if getattr(args, "codex_mode", None):
        overrides["codex_mode"] = args.codex_mode
    if getattr(args, "permission_mode", None):
        overrides["claude_permission_mode"] = args.permission_mode
    domains = list(getattr(args, "allowed_domains", None) or [])
    if domains:
        overrides["allowed_domains"] = domains
        # 白名单只在"放行网络"时才有意义; 仍受 verdict.network (滤网裁决) 约束
        network = True
    forced = Verdict(Action.ISOLATE, layer="kernel-cli", isolate=True,
                     network=network and verdict.network,
                     backend="bwrap-hardened", enforced=True,
                     backend_available=True,
                     extra={"fusion_overrides": overrides})
    ctx = SimpleNamespace(workspace=ws, kernel=None, config=None)
    result = mgr.execute_isolated(command, forced, ctx, timeout=timeout)
    data = {"stdout": result.stdout, "stderr": result.stderr,
            "returncode": result.returncode, "backend": result.backend,
            "enforced": result.enforced, "error": result.error,
            "evidence": result.evidence, "verdict": verdict.describe(),
            "decided": result.decided}
    if json_mode:
        sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        return 0 if result.returncode == 0 and result.enforced else 1

    console.print("\n[bold]=== 内核强制执行 ===[/bold]\n")
    console.print(f"  滤网裁决: {verdict.describe()}")
    console.print(f"  后端: {result.backend}  "
                  f"强制: {'[green]✓ 已逐层证实[/green]' if result.enforced else '[red]✗ 未证实[/red]'}")
    ev = result.evidence or {}
    if ev.get("confirmed"):
        console.print(f"  证实层: {', '.join(ev['confirmed'])}")
    if ev.get("missing"):
        console.print(f"  [red]缺失层: {', '.join(ev['missing'])}[/red]")
    if ev.get("net_denied_mode"):
        console.print(f"  禁网方式: {ev['net_denied_mode']}")
    if result.stdout:
        console.print("\n[dim]--- stdout ---[/dim]")
        console.print(result.stdout.rstrip())
    if result.stderr:
        console.print("\n[dim]--- stderr ---[/dim]")
        console.print(result.stderr.rstrip()[:2000])
    if result.error:
        console.print(f"\n[red]{result.error}[/red]")
    return 0 if result.returncode == 0 and result.enforced else 1


def _sandbox_fused(args: Any) -> int:
    """Claude Code × Codex 融合层: 双轴策略 + 编译结果 + 真实双轴证据。"""
    json_mode = bool(getattr(args, "json", False))
    from types import SimpleNamespace
    from ..core import os_guard
    from ..core.fused_sandbox import FusedKernel, FusedPolicy

    mgr = _build_sandbox()
    caps = os_guard.probe_capabilities()
    raw = dict(mgr.policy.get("fusion") or {})
    domains = list(getattr(args, "allowed_domains", None) or [])
    if domains:
        raw["allowed_domains"] = domains
        # 显式 CLI 意图: 测白名单路径必须放行网络 (默认仍为禁网)
        raw["network"] = True
    fpolicy = FusedPolicy.from_config(raw, resource=mgr.policy.get("resource", {}))
    kernel = FusedKernel(caps)
    ws = os.getcwd()
    # v65: 两个分支的 dict join 若不注解会退化为 dict[str, object], 使下面
    # 10 处 p[...] / ev[...] / arch.get(...) 全成误报。显式 Any 描摹动态 JSON 形状。
    data: dict[str, Any]
    try:
        plan = kernel.compile(fpolicy, ["/bin/true"], ws)
        ex = kernel.execute(["/bin/true"], ws, fpolicy, timeout=20.0)
        data = {"policy": asdict_safe(fpolicy), "plan": plan.summary()
                if plan is not None else None,
                "execution": ex.to_dict(), "capabilities": caps.to_dict(),
                "enforced": bool(ex.evidence.enforced)}
    except Exception as exc:  # noqa: BLE001
        data = {"error": f"融合策略编译失败: {exc}",
                "policy": asdict_safe(fpolicy), "capabilities": caps.to_dict(),
                "enforced": False}
    if json_mode:
        sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        return 0 if data.get("enforced") else 2

    console.print("\n[bold]=== Claude Code × Codex 融合内核沙箱 ===[/bold]\n")
    console.print(f"  Codex 轴: {fpolicy.codex_mode}  |  "
                  f"Claude 轴: {fpolicy.claude_permission_mode}")
    if data.get("error"):
        console.print(f"[red]{data['error']}[/red]")
        return 2
    p = data["plan"]
    if not isinstance(p, dict):
        console.print("[red]融合计划不可用 (plan 编译为 None), 无法展示细节[/red]")
        return 2
    console.print(f"  有效 FS 模式: {p['effective_fs_mode']}  "
                  f"网络: {p['network_posture']}  审批: {p['permission_decision']}")
    console.print(f"  必需自检层 ({len(p['required_layers'])}): "
                  f"{', '.join(p['required_layers'])}")
    ev = data["execution"]["evidence"]
    console.print("\n  [bold]双轴证据[/bold]")
    console.print(f"    Codex : fs={ev['codex_axis']['effective_fs_mode']} "
                  f"fs证实={ev['codex_axis']['fs_layer_confirmed']} "
                  f"seccomp证实={ev['codex_axis']['seccomp_confirmed']} "
                  f"landlock_abi={ev['codex_axis']['landlock_abi']} "
                  f"net={ev['codex_axis'].get('net_denied_mode') or '-'} "
                  f"proxy_only证实={ev['codex_axis'].get('proxy_only_verified', False)}")
    console.print(f"    Claude: sandbox={ev['claude_axis']['sandbox_backend']} "
                  f"必需={ev['claude_axis']['sandbox_required']} "
                  f"ns数={len(ev['claude_axis']['namespaces'])}")
    arch = data["capabilities"]
    console.print(f"    计划: digest={str(p.get('plan_digest', ''))[:16]} "
                  f"完整性={'✓' if (ev.get('fusion') or {}).get('plan_digest_match') else '✗'} "
                  f"拒绝集={p.get('declared_deny_count', 0)}  "
                  f"arch={arch.get('arch', '?')}"
                  f"{'' if arch.get('arch_supported') else ' [red]不支持(fail-closed)[/red]'}")
    _fu = ev.get("fusion") or {}
    _bl = _fu.get("bpf_layout") or {}
    console.print(f"    Filter: 跨源={'✓' if _fu.get('filter_digest_match') else '✗'} "
                  f"x32规则={_bl.get('x32_jge', 0)} "
                  f"指令数={_bl.get('instructions', 0)} "
                  f"sha={str(_bl.get('sha256', ''))[:12]}")
    _kp = ((_fu.get("probe_details") or {})
           .get("clone_ns_blocked", {}).get("kernel_probe") or {})
    if _kp and not _kp.get("skipped"):
        console.print(f"    JSET 探针: errno={_kp.get('errno')} "
                      f"{'[green]✓ 归因 seccomp[/green]' if _kp.get('blocked') else '[red]✗ 未证实[/red]'}"
                      f"  (期望 EACCES; child_stack=0 不创建子进程)")
    _ed = (_fu.get("probe_details") or {}).get("exec_domain_verified") or {}
    if _ed:
        console.print(f"    Exec 域: fork+exec 后 "
                      f"Seccomp={_ed.get('seccomp_mode')} "
                      f"NNP={_ed.get('no_new_privs')} "
                      f"对抗={'✓' if _ed.get('ok') else '✗'} "
                      f"({','.join(k for k, v in (_ed.get('probes') or {}).items() if v)})")
    _sr = (_fu.get("probe_details") or {}).get("no_self_relaxation") or {}
    if _sr:
        _sc = _sr.get("checks") or {}
        console.print(f"    不可放宽: "
                      f"{'[green]✓[/green]' if _sr.get('ok') else '[red]✗[/red]'} "
                      f"({sum(1 for v in _sc.values() if v.get('blocked'))}"
                      f"/{len(_sc)} 项内核拒绝: "
                      f"ALLOW_ALL叠加后ptrace仍拒 / NNP不可逆 / caps不可自加)")
    console.print(f"    结论: {'[green]✓ 融合内核强制生效[/green]' if data['enforced'] else '[red]✗ 未证实[/red]'}"
                  f"  ({len(ev['confirmed'])} 层证实)")
    console.print("\n[dim]说明: 双轴取最严值; 豁免需显式 disable_sandbox+reason 且红线仍生效; "
                  "sandbox exec --codex-mode read-only 可逐次切换 FS 轴[/dim]")
    return 0 if data["enforced"] else 2


def _sandbox_escape_test(args: Any) -> int:
    """真实内核沙箱逃逸对抗矩阵: 一次启动, 全部对抗共享同一套内核约束。"""
    json_mode = bool(getattr(args, "json", False))
    output = getattr(args, "output", None)
    from ..core.escape_matrix import run_escape_matrix
    from ..core.fused_sandbox import FusedPolicy

    domains = list(getattr(args, "allowed_domains", None) or [])
    policy = (FusedPolicy(network=True, allowed_domains=domains)
              if domains else None)
    r = run_escape_matrix(policy=policy,
                          timeout=float(getattr(args, "timeout", 90) or 90))
    if output:
        try:
            with open(output, "w", encoding="utf-8") as f:
                json.dump(r, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            console.print(f"[red]写入对抗报告失败: {exc}[/red]")
            return 1
    if json_mode:
        sys.stdout.write(json.dumps(r, ensure_ascii=False, indent=2) + "\n")
        return 0 if r["passed"] else 2

    console.print("\n[bold]=== 内核沙箱逃逸对抗矩阵 ===[/bold]\n")
    k = r["kernel"]
    console.print(f"  后端: {k['backend']}  内核强制: "
                  f"{'[green]✓[/green]' if k['enforced'] else '[red]✗[/red]'}  "
                  f"融合证实: {len(k['confirmed'])} 层")
    console.print(f"  网络姿态: [bold]{r.get('mode', 'deny-all')}[/bold]  "
                  f"netmode={k['net_denied_mode'] or '-'}")
    console.print(f"  强制项: [bold]{r['enforced_blocked']}/{r['enforced_total']}[/bold] 被内核阻断  "
                  f"信息项: {len(r['informational'])}")
    if r["failed"]:
        console.print(f"  [red]逃逸成功 ({len(r['failed'])}): {', '.join(r['failed'])}[/red]")
        for c in r["cases"]:
            if c["id"] in r["failed"]:
                console.print(f"    [dim]{c['title']}: {json.dumps(c['evidence'], ensure_ascii=False)}[/dim]")
    if r["missing_cases"]:
        console.print(f"  [red]缺测项: {', '.join(r['missing_cases'][:10])}[/red]")
    if r["error"]:
        console.print(f"  [red]{r['error']}[/red]")
    console.print(f"\n  结论: {'[green]✓ 无逃逸, 全部强制项成立[/green]' if r['passed'] else '[red]✗ 存在逃逸/证据缺口[/red]'}")
    console.print("\n[dim]判定只认内核返回值 (errno / CapEff / ns inode / env 脱敏); "
                  "informational 项如实记录已知边界, 不计入通过[/dim]")
    return 0 if r["passed"] else 2


def _sandbox_egress_test(args: Any) -> int:
    """出网域名白名单端到端对抗: 真实起回环代理, 只认 socket 响应与审计。"""
    json_mode = bool(getattr(args, "json", False))
    output = getattr(args, "output", None)
    from ..core.egress_matrix import run_egress_matrix

    domains = list(getattr(args, "allowed_domains", None) or [])
    r = run_egress_matrix(domains=domains or None,
                          timeout=float(getattr(args, "timeout", 5) or 5))
    if output:
        try:
            with open(output, "w", encoding="utf-8") as f:
                json.dump(r, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            console.print(f"[red]写入对抗报告失败: {exc}[/red]")
            return 1
    if json_mode:
        sys.stdout.write(json.dumps(r, ensure_ascii=False, indent=2) + "\n")
        return 0 if r["passed"] else 2

    console.print("\n[bold]=== 出网域名白名单对抗矩阵 (用户态回环代理) ===[/bold]\n")
    console.print(f"  代理: [dim]{r['proxy_url'] or '-'}[/dim]  "
                  f"声明: {', '.join(r['claim']['required_domains']) or '(空)'}"
                  f"  strict={r['claim']['strict']}")
    console.print(f"  强制项: [bold]{r['enforced_blocked']}/{r['enforced_total']}[/bold] 通过  "
                  f"信息项: {len(r['informational'])}")
    for c in r["cases"]:
        mark = "[green]✓[/green]" if c["verdict"] == "PASS" else "[red]✗[/red]"
        console.print(f"  {mark} {c['title']}")
        if c["verdict"] != "PASS":
            console.print(f"    [dim]{json.dumps(c['evidence'], ensure_ascii=False)}[/dim]")
    if r["failed"]:
        console.print(f"  [red]失败项: {', '.join(r['failed'])}[/red]")
    if r["missing_cases"]:
        console.print(f"  [red]缺测项: {', '.join(r['missing_cases'])}[/red]")
    if r["error"]:
        console.print(f"  [red]{r['error']}[/red]")
    console.print(f"\n  结论: {'[green]✓ 声明外一律 403, env/审计闭环[/green]' if r['passed'] else '[red]✗ 存在判定或证据缺口[/red]'}")
    console.print("\n[dim]这是用户态出网代理, 不是内核 LSM; 沙箱内非 AF_UNIX "
                  "直连由条件 seccomp 另行阻断。HTTPS 隧道内无法注入凭据。[/dim]")
    return 0 if r["passed"] else 2


def asdict_safe(obj: Any) -> dict[str, Any]:
    """dataclass → dict, 非 dataclass 时返回空字典 (CLI 展示用, 不抛异常)。"""
    try:
        import dataclasses
        # v65: is_dataclass(cls) 对类对象同样为真, 但 asdict 只接受实例;
        # 显式排除 type, 避免把类对象交给 asdict 抛 TypeError 后被吞成 {}。
        return dataclasses.asdict(obj) if (dataclasses.is_dataclass(obj)
                                           and not isinstance(obj, type)) else {}
    except Exception:  # noqa: BLE001
        return {}
