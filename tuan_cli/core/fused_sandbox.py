"""Claude Code × Codex 融合内核级沙箱 —— 单一策略编译点 + 双轴证据。

为什么要"融合"而不是"二选一":

    Codex CLI (Linux):  Landlock LSM + seccomp 决定 *能碰到什么*
                        SandboxPolicy = read-only / workspace-write / danger-full-access
                        网络由 seccomp 禁断 socket, network_access 显式开
    Claude Code:        bubblewrap / sandbox-exec 决定 *在哪个世界里跑*
                        permission mode = default / acceptEdits / plan / bypassPermissions
                        域名白名单走代理, 危险操作走审批

两者管的是不同轴。只抄一边会留下缺口: 只有 bwrap 没有 LSM, 工作区内可写面
靠挂载粒度; 只有 Landlock 没有命名空间, /proc、网络、进程树仍暴露。本模块把
两条轴编译进**同一个只读 plan**, 由同一个内核执行器消费, 并给出双轴自检证据。

单一事实源::

    FusedPolicy (配置)
        │  compile_policy()  ← 只收紧不放宽
        ▼
    FusedPlan  ──► GuardPlan (只读挂载进沙箱)  ──► guard entry 自检
               ──► SandboxProfile               ──► bwrap/seccomp/Landlock/rlimits
               ──► permission_decision          ──► Claude 审批轴
               ──► audit                        ──► 每次收紧都可审计

铁律:
1. 双轴取**最严值**, 任何一侧想放宽都不能覆盖另一侧。
2. ``disable_sandbox`` (Claude dangerouslyDisableSandbox 等价) 必须显式 + 带
   reason + 留审计, 且**仍不绕过 L0 硬红线**(红线在意图滤网, 不属于执行域)。
3. ``enforced`` 仍只由沙箱内逐层自检报告反推; 本层增加的是 FS 轴与权限轴证据,
   不新增任何"自称可用"的能力。
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from . import os_guard
from .sandbox_provider import HardenedBwrapSandbox, SandboxProfile, SandboxResult

log = logging.getLogger(__name__)

CODEX_FS_MODES = ("read-only", "workspace-write", "danger-full-access")
CLAUDE_PERMISSION_MODES = ("default", "acceptEdits", "plan", "bypassPermissions")

# 数值越大越严; 双轴取 max, 只收紧不放宽
_FS_RANK = {"danger-full-access": 0, "workspace-write": 1, "read-only": 2}
_RANK_FS = {v: k for k, v in _FS_RANK.items()}
_CLAUDE_FS_RANK = {"bypassPermissions": 0, "default": 1,
                   "acceptEdits": 1, "plan": 2}


@dataclass
class FusedPolicy:
    """融合策略 (配置层, 单一事实源)。

    默认对齐"最保守的可用组合": Codex workspace-write + Claude default + 禁网。
    """

    # --- Codex 轴 ---
    codex_mode: str = "workspace-write"        # read-only | workspace-write | danger-full-access
    network: bool = False                      # Codex network_access
    # --- Claude 轴 ---
    claude_permission_mode: str = "default"    # default | acceptEdits | plan | bypassPermissions
    allowed_domains: list[str] = field(default_factory=list)
    # --- 显式豁免 (Claude dangerouslyDisableSandbox 的等价, 带审计) ---
    disable_sandbox: bool = False
    disable_reason: str = ""
    # --- 内核强制配置 ---
    deny_syscalls: list[str] = field(default_factory=list)
    require_layers: list[str] = field(default_factory=list)
    blocked_paths: list[str] = field(default_factory=list)
    writable_paths: list[str] = field(default_factory=list)
    max_memory_mb: int = 0
    max_cpu_seconds: int = 0
    selftest: bool = True
    # 宿主敏感目录遮蔽: 只读根只挡写, 不挡读 ~/.ssh 等密钥
    hide_host_secrets: bool = True
    hidden_paths: list[str] = field(default_factory=list)

    @classmethod
    def from_config(cls, raw: Optional[dict[str, Any]] = None,
                    *, resource: Optional[dict[str, Any]] = None) -> "FusedPolicy":
        raw = raw or {}
        res = resource or {}
        return cls(
            codex_mode=str(raw.get("codex_mode", "workspace-write")),
            network=bool(raw.get("network", False)),
            claude_permission_mode=str(raw.get("claude_permission_mode", "default")),
            allowed_domains=list(raw.get("allowed_domains") or []),
            disable_sandbox=bool(raw.get("disable_sandbox", False)),
            disable_reason=str(raw.get("disable_reason", "")),
            deny_syscalls=list(raw.get("deny_syscalls") or []),
            require_layers=list(raw.get("require_layers") or []),
            blocked_paths=list(raw.get("blocked_paths") or []),
            writable_paths=list(raw.get("writable_paths") or []),
            max_memory_mb=int(raw.get("max_memory_mb", res.get("max_memory_mb", 0)) or 0),
            max_cpu_seconds=int(raw.get("max_cpu_seconds", 0)
                                or res.get("max_cpu_seconds", 0)
                                or res.get("max_timeout", 0) or 0),
            selftest=bool(raw.get("selftest", True)),
            hide_host_secrets=bool(raw.get("hide_host_secrets", True)),
            hidden_paths=list(raw.get("hidden_paths") or []),
        )

    def validate(self) -> list[str]:
        errs = []
        if self.codex_mode not in CODEX_FS_MODES:
            errs.append(f"未知 codex_mode: {self.codex_mode!r}")
        if self.claude_permission_mode not in CLAUDE_PERMISSION_MODES:
            errs.append(f"未知 claude_permission_mode: {self.claude_permission_mode!r}")
        if self.disable_sandbox and not self.disable_reason.strip():
            errs.append("disable_sandbox 必须提供 disable_reason (审计要求)")
        return errs


# 只读根 (--ro-bind / /) 只挡写, 不挡读: 沙箱内仍可枚举宿主密钥目录。
# 融合层默认用 tmpfs 覆盖这些路径, 并由 guard entry 复核遮蔽是否成立。
HOST_SECRET_DIRS = (
    "~/.ssh", "~/.aws", "~/.gnupg", "~/.kube", "~/.docker",
    "~/.config/gh", "~/.config/gcloud", "~/.config/op", "~/.tuan",
)


def resolve_hidden_paths(workspace: str, extra: Optional[list[str]] = None
                         ) -> list[str]:
    """挑出"宿主侧确实存在且非空"的敏感目录, 且不碰工作区本身/祖先/后代。"""
    ws = os.path.abspath(workspace)
    out, seen = [], set()
    for raw in list(HOST_SECRET_DIRS) + list(extra or []):
        try:
            p = os.path.realpath(os.path.expanduser(str(raw)))
        except (OSError, TypeError):
            continue
        if not p.startswith("/") or p in seen or not os.path.isdir(p):
            continue
        # 覆盖工作区或其祖先/后代会把防线拆掉 (可能为工具执行所必需)
        if p == ws or p.startswith(ws + "/") or ws.startswith(p + "/"):
            continue
        try:
            if len(os.listdir(p)) == 0:
                continue       # 空目录无法证明遮蔽生效, 如实不列入
        except OSError:
            continue
        seen.add(p)
        out.append(p)
    return out


@dataclass
class FusedPlan:
    """编译结果: 一份策略, 三个消费面, 全链路可审计。"""
    fs_mode: str
    network: bool
    sandbox_required: bool
    permission_decision: str                 # deny | confirm | allow
    network_posture: str                     # deny-all | domain-allowlist | full
    guard_plan: os_guard.GuardPlan
    profile: SandboxProfile
    audit: list[dict[str, Any]] = field(default_factory=list)
    claude_permission_mode: str = ""
    codex_mode: str = ""

    def summary(self) -> dict[str, Any]:
        return {"codex_mode": self.codex_mode,
                "claude_permission_mode": self.claude_permission_mode,
                "effective_fs_mode": self.fs_mode,
                "network": self.network, "network_posture": self.network_posture,
                "sandbox_required": self.sandbox_required,
                "permission_decision": self.permission_decision,
                "required_layers": list(self.guard_plan.required_layers),
                "plan_digest": self.guard_plan.plan_digest,
                "declared_deny_count": len(self.guard_plan.deny_syscall_nrs),
                "proxy_only": self.guard_plan.proxy_only,
                "proc_pids_covered": len(self.guard_plan.hidden_proc_pids),
                "audit": list(self.audit)}


def compile_policy(policy: FusedPolicy, argv: list[str], workspace: str,
                   caps: Optional[os_guard.KernelCapabilities] = None,
                   *, verdict_network: Optional[bool] = None,
                   verdict_require_layers: Optional[list[str]] = None) -> FusedPlan:
    """把双轴策略编译成唯一执行计划。**只收紧, 不放宽**。

    ``verdict_network`` 来自上层 L0-L4 滤网裁决: 它若为 False, 配置里写
    network=true 也不能开网。这是"滤网 → 内核"方向的单向收紧。
    """
    errs = policy.validate()
    if errs:
        raise ValueError("融合策略非法: " + "; ".join(errs))
    caps = caps or os_guard.probe_capabilities()
    audit: list[dict[str, Any]] = []

    # --- FS 轴: 双轴取最严 ---
    codex_rank = _FS_RANK[policy.codex_mode]
    claude_rank = _CLAUDE_FS_RANK[policy.claude_permission_mode]
    eff_rank = max(codex_rank, claude_rank)
    fs_mode = _RANK_FS[eff_rank]
    if claude_rank > codex_rank:
        audit.append({"axis": "fs", "tightened_by": "claude",
                      "from": policy.codex_mode, "to": fs_mode,
                      "reason": f"permission_mode={policy.claude_permission_mode}"})
    elif codex_rank > claude_rank:
        audit.append({"axis": "fs", "tightened_by": "codex",
                      "from": policy.claude_permission_mode, "to": fs_mode,
                      "reason": f"codex_mode={policy.codex_mode}"})

    # --- 网络轴: Codex network_access ∧ Claude 域名轴 ∧ 上层裁决 ---
    network = bool(policy.network)
    if verdict_network is False and network:
        audit.append({"axis": "network", "from": True, "to": False,
                      "reason": "上层滤网裁决禁网, 配置不得放宽"})
        network = False
    if policy.allowed_domains and network:
        posture = "domain-allowlist"
    elif network:
        posture = "full"
    else:
        posture = "deny-all"

    # --- 沙箱豁免: 只有双轴都明确要无沙箱 + 显式声明 + reason 才允许 ---
    both_unrestricted = (policy.codex_mode == "danger-full-access" and
                         policy.claude_permission_mode == "bypassPermissions")
    if policy.disable_sandbox:
        if not both_unrestricted:
            raise ValueError("disable_sandbox 要求 codex_mode=danger-full-access 且 "
                             "claude_permission_mode=bypassPermissions 同时成立")
        audit.append({"axis": "sandbox", "action": "disabled",
                      "reason": policy.disable_reason,
                      "note": "L0 硬红线仍不可绕过; 此豁免只放开执行域"})
        return FusedPlan(
            fs_mode="danger-full-access", network=network,
            sandbox_required=False, permission_decision="allow",
            network_posture=posture,
            guard_plan=os_guard.make_plan(argv, workspace, network=network,
                                          caps=caps, selftest=False,
                                          fs_mode="workspace-write"),
            profile=SandboxProfile(network=network, fs_mode="workspace-write"),
            audit=audit, claude_permission_mode=policy.claude_permission_mode,
            codex_mode=policy.codex_mode,
        )

    if fs_mode == "danger-full-access":
        # 双轴都是 unrestricted 但没显式豁免 → 拒绝, 不静默裸跑
        raise ValueError("双轴均为无限制, 但未提供显式 disable_sandbox + disable_reason")

    # --- Claude 审批轴 ---
    if policy.claude_permission_mode == "plan":
        permission_decision = "allow-read-only"
    elif policy.claude_permission_mode == "default":
        permission_decision = "confirm"
    elif policy.claude_permission_mode == "acceptEdits":
        permission_decision = "allow-edits"
    else:
        permission_decision = "allow"

    deny = list(policy.deny_syscalls or os_guard.CORE_DENY)
    req = list(policy.require_layers or [])
    if verdict_require_layers:
        req = sorted(set(req) | set(verdict_require_layers))
    kernel_proxy_only = bool(policy.allowed_domains and network)
    if kernel_proxy_only:
        # 白名单轴放行 AF_UNIX 后, fd 传递是剩下的绕过面: 把 SCM_RIGHTS 相关
        # syscall 整类并入拒绝集, 让展示计划与执行计划在同一份真值上。
        deny = sorted(set(deny) | set(os_guard.FD_PASS_DENY))
        audit.append({"axis": "kernel", "action": "scm_rights_blocked_kernel",
                      "count": len(os_guard.FD_PASS_DENY),
                      "reason": "经典 BPF 看不到 cmsg; 整类拒绝 recvmsg/sendmsg/"
                                "recvmmsg/sendmmsg 以封住 fd 传入绕过面"})
        # 域名白名单不再只是用户态约定: 内核 seccomp 条件规则拒绝
        # AF_INET/AF_INET6 socket 创建, 只放行 AF_UNIX 到本地代理。
        audit.append({"axis": "network", "action": "proxy_only_kernel",
                      "reason": "域名白名单由 egress 代理执行域名判定; "
                                "内核层以条件 seccomp 阻断一切非 AF_UNIX 直连",
                      "domains": list(policy.allowed_domains)[:20]})

    hidden = (resolve_hidden_paths(workspace, policy.hidden_paths)
              if policy.hide_host_secrets else
              list(policy.hidden_paths))
    # 不能挂独立 /proc 时, 在宿主侧取一次 pid 快照供 provider 逐个 tmpfs 覆盖;
    # 与 hidden_paths 一样由编译点单一决定, plan/profile/挂载/自检共用一份真值。
    proc_pids = (os_guard.stable_host_proc_pids()
                 if not caps.proc_mount else [])
    guard_plan = os_guard.make_plan(
        argv, workspace, network=network, caps=caps,
        max_memory_mb=policy.max_memory_mb,
        max_cpu_seconds=policy.max_cpu_seconds,
        deny_syscalls=deny or None,
        extra_required=req or None,
        selftest=policy.selftest,
        fs_mode=fs_mode,
        hidden_paths=hidden or None,
        proxy_only=kernel_proxy_only,
        hidden_proc_pids=proc_pids or None,
    )
    profile = SandboxProfile(
        network=network,
        filesystem_ro=(fs_mode == "read-only"),
        writable_paths=list(policy.writable_paths),
        blocked_paths=list(policy.blocked_paths),
        max_memory_mb=policy.max_memory_mb,
        max_cpu_seconds=policy.max_cpu_seconds,
        allowed_domains=list(policy.allowed_domains),
        deny_syscalls=deny,
        require_layers=req,
        selftest=policy.selftest,
        fs_mode=fs_mode,
        hidden_paths=list(guard_plan.hidden_paths),
        proxy_only=kernel_proxy_only,
        hidden_proc_pids=list(guard_plan.hidden_proc_pids),
    )
    if guard_plan.hidden_paths:
        audit.append({"axis": "fs", "action": "host_secrets_hidden",
                      "count": len(guard_plan.hidden_paths),
                      "reason": "只读根不挡读, 用 tmpfs 覆盖宿主非空敏感目录"})
    if guard_plan.hidden_proc_pids:
        audit.append({"axis": "kernel", "action": "host_proc_view_hidden",
                      "count": len(guard_plan.hidden_proc_pids),
                      "reason": "无独立 /proc 挂载, 用 tmpfs 覆盖宿主 pid 快照; "
                                "沙箱自身新 pid 目录仍可见(如实边界)"})
    audit.append({"axis": "kernel", "backend": "bwrap-hardened",
                  "required_layers": list(guard_plan.required_layers),
                  "landlock_abi": caps.landlock_abi,
                  "seccomp_fd": caps.seccomp_fd})
    return FusedPlan(fs_mode=fs_mode, network=network, sandbox_required=True,
                     permission_decision=permission_decision,
                     network_posture=posture, guard_plan=guard_plan,
                     profile=profile, audit=audit,
                     claude_permission_mode=policy.claude_permission_mode,
                     codex_mode=policy.codex_mode)


# ---------------------------------------------------------------- 融合执行
@dataclass
class FusedEvidence:
    """双轴证据: 不是"我们支持什么", 而是"这次实际证实了什么"。"""
    codex_axis: dict[str, Any] = field(default_factory=dict)
    claude_axis: dict[str, Any] = field(default_factory=dict)
    fusion: dict[str, Any] = field(default_factory=dict)
    confirmed: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    enforced: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FusedExecution:
    result: SandboxResult
    plan: FusedPlan
    evidence: FusedEvidence

    def to_dict(self) -> dict[str, Any]:
        return {"result": self.result.to_dict(),
                "plan": self.plan.summary() if self.plan is not None else None,
                "evidence": self.evidence.to_dict()}


class FusedKernel:
    """统一执行器: 编译 → 内核强制 → 双轴证据。

    上层 (SandboxManager) 只通过本类触达内核执行面, 不再直接拼 provider 参数,
    避免"滤网说一套、后端跑一套"。
    """

    name = "claude-codex-fused"
    backend = "bwrap-hardened"

    def __init__(self, caps: Optional[os_guard.KernelCapabilities] = None):
        self.caps = caps or os_guard.probe_capabilities()

    def compile(self, policy: FusedPolicy, command: list[str], workspace: str,
                **kwargs: Any) -> FusedPlan:
        return compile_policy(policy, command, workspace, self.caps, **kwargs)

    def execute(self, command: list[str], workspace: str, policy: FusedPolicy,
                *, env: Optional[dict[str, str]] = None, timeout: float = 60.0,
                verdict_network: Optional[bool] = None,
                verdict_require_layers: Optional[list[str]] = None) -> FusedExecution:
        ws = os.path.abspath(workspace)
        argv = list(command)
        try:
            plan = self.compile(policy, argv, ws,
                                verdict_network=verdict_network,
                                verdict_require_layers=verdict_require_layers)
        except ValueError as exc:
            return FusedExecution(
                result=SandboxResult(ok=False, enforced=False,
                                     error=f"融合策略编译拒绝 (fail-closed): {exc}",
                                     sandbox_backend=self.name),
                plan=None,  # type: ignore[arg-type]
                evidence=FusedEvidence(fusion={"compile_error": str(exc)}))

        if not plan.sandbox_required:
            # 显式豁免路径: 不进入内核执行面, 但证据如实记录"未隔离"
            return FusedExecution(
                result=SandboxResult(ok=False, enforced=False,
                                     error="沙箱被显式豁免 (disable_sandbox); "
                                           "L0 硬红线仍生效, 但本执行域无内核强制",
                                     sandbox_backend=self.name),
                plan=plan,
                evidence=FusedEvidence(
                    codex_axis={"fs_mode": "danger-full-access"},
                    claude_axis={"sandbox": "disabled", "reason": policy.disable_reason},
                    fusion={"sandbox_required": False}, enforced=False))

        provider = HardenedBwrapSandbox()
        result = provider.run(argv, ws, profile=plan.profile, env=env,
                              timeout=timeout)
        result.sandbox_backend = self.name
        ev = self._build_evidence(plan, result, policy)
        result.evidence = {**(result.evidence or {}), "fusion": ev.to_dict()}
        # 融合层不新增"自称": 内核自检 + 编译无缺口 才 enforced
        if result.enforced and not ev.enforced:
            result.enforced = False
            result.error = (result.error or "") + " / 融合双轴证据未全部证实"
        return FusedExecution(result=result, plan=plan, evidence=ev)

    def _build_evidence(self, plan: FusedPlan, result: SandboxResult,
                        policy: FusedPolicy) -> FusedEvidence:
        raw = result.evidence or {}
        confirmed = list(raw.get("confirmed") or [])
        missing = list(raw.get("missing") or [])
        failed = [f["layer"] if isinstance(f, dict) else str(f)
                  for f in (raw.get("failed") or [])]
        fs_layer = "fs_readonly" if plan.fs_mode == "read-only" else "workspace_writable"

        codex = {
            "mode": plan.codex_mode, "effective_fs_mode": plan.fs_mode,
            "fs_layer": fs_layer, "fs_layer_confirmed": fs_layer in confirmed,
            "network_access": plan.network,
            "network_posture": plan.network_posture,
            "landlock_abi": self.caps.landlock_abi,
            "landlock_active": "landlock" in confirmed,
            "seccomp_fd": self.caps.seccomp_fd,
            "seccomp_confirmed": "seccomp" in confirmed,
            "net_denied_mode": raw.get("net_denied_mode", ""),
            "secrets_hidden": "secrets_hidden" in confirmed,
            "hidden_paths_count": len(plan.guard_plan.hidden_paths),
            "deny_syscalls_verified": "deny_syscalls_verified" in confirmed,
            "declared_deny_count": len(plan.guard_plan.deny_syscall_nrs),
            "plan_integrity": "plan_integrity" in confirmed,
            "proxy_only": plan.guard_plan.proxy_only,
            "proxy_only_verified": "proxy_only_verified" in confirmed,
            "proc_view_hidden": "proc_view_hidden" in confirmed,
            "proc_pids_covered": len(plan.guard_plan.hidden_proc_pids),
            "x32_abi_blocked": "x32_abi_blocked" in confirmed,
            "scm_rights_blocked": "scm_rights_blocked" in confirmed,
            "fd_pass_denied": len(os_guard.FD_PASS_DENY) if plan.guard_plan.proxy_only else 0,
        }
        claude = {
            "permission_mode": plan.claude_permission_mode,
            "permission_decision": plan.permission_decision,
            "sandbox_required": plan.sandbox_required,
            "sandbox_backend": self.backend,
            "allowed_domains": list(policy.allowed_domains),
            "namespaces": raw.get("namespaces", {}),
            "caps_dropped": raw.get("caps", {}).get("cap_eff", ""),
        }
        fusion = {
            "single_source_of_truth": True,
            "compile_audit": list(plan.audit),
            "required_layers": list(plan.guard_plan.required_layers),
            "kernel_report_present": bool(raw.get("report_present")),
            "plan_digest_match": bool(raw.get("plan_digest_match")),
            "filter_digest_match": bool(raw.get("filter_digest_match")),
            "bpf_layout": dict(raw.get("bpf_layout") or {}),
            "probe_details": dict(raw.get("probe_details") or {}),
            "bwrap_returncode": raw.get("bwrap_returncode"),
        }
        # 双轴都成立才算融合生效
        axes_ok = (codex["fs_layer_confirmed"] and codex["seccomp_confirmed"]
                   and claude["sandbox_required"] and not missing and not failed
                   and bool(result.enforced))
        return FusedEvidence(codex_axis=codex, claude_axis=claude, fusion=fusion,
                             confirmed=confirmed, missing=missing, failed=failed,
                             enforced=bool(axes_ok))
