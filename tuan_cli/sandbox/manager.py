"""SandboxManager: 4 层滤网流水线的统一入口。

职责:
  - 按配置构建或复用一条 SandboxFilterChain (L0 意图 → L1 信任 → L2 资源 → L3 强隔离)
  - assess_tool / assess_command: 把工具或命令归一化成 Payload, 跑完整滤网, 返回裁决
  - execute_isolated: 当裁决要求隔离(isolate)时, 用选中的后端真正隔离执行
  - 全工具统一入口(在 ToolExecutor 层), 杜绝"绕道文件工具/run_tests 绕过 shell 护栏"的侧门

对 run_shell: Shell 内部已有完整的确认/红线链; 本层只做"是否需强隔离 + 隔离执行"的选路,
不重复它的确认 —— 因此 confirm 语义由调用方(Shell 或 ToolExecutor)按现有通道消费。
"""
from __future__ import annotations

import logging
import os
import subprocess
import time as _time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .verdict import Action, Payload, Verdict, SEV
from .filters import SandboxFilterChain, build_chain
from .backends import pick_backend
from .egress import EgressGuard, enforce_local_egress
from .egress_proxy import EgressProxy
from .unattended import (
    UnattendedPolicy, resolve_confirm, REASON_TEMPLATE,
    SCOPE_ALL, SCOPE_NO_CHANNEL,
)
from .egress_allowlist import (
    NetworkClaim, claim_from_args, claim_from_verdict, evaluate_claim,
    claim_to_verdict_extra, profile_domains, normalize_domain,
)
from .egress_plan import plan_egress, MODE_UNPROVABLE, MODE_DEGRADED

log = logging.getLogger(__name__)


def _safe_exc(exc: BaseException) -> str:
    """把异常安全转成日志文本, 绝不因异常对象自身的 __str__ 抛错而掀翻日志。

    设计背景: 代码里大量 ``log.debug("...: %s", exc)`` 直接传原始异常对象,
    logging 的 ``%`` 格式化会调用 ``str(exc)`` —— 若异常对象损坏 (__str__ 抛错),
    日志本身抛错, 反而掀翻「安全路径 fallback」这条本就处理损坏异常的路径
    (见 tests/test_b2se_background_side_door.py::TestSafeExceptionText)。
    统一改用 safe_exception_text: 内部已 try 包住 str() 并回退保守文本。
    """
    from ..core.security_utils import safe_exception_text
    try:
        return safe_exception_text(exc)
    except Exception:  # noqa: BLE001 — 展示原语绝不抛
        return type(exc).__name__

# 命令文本层 URL/host 启发式（不作为最终判定, 只供 egress_allowlist 做一致性断言）
_URL_RE = _re = __import__("re").compile(r"(?i)\b(?:https?|ftp|ssh|git)://([a-z0-9.-]+)", __import__("re").I)
_HOST_RE = _hr = __import__("re").compile(r"(?i)(?:--host\s*=?\s*|--server\s*=?\s*)([a-z0-9.-]+)")

def _extract_domains(command: str) -> list[str]:
    """从命令文本中提取域名 (只作为 egress_allowlist 一致性断言的辅助,
    不作为最终判定; 实际强制在出网代理 CONNECT/HTTP 主机层)。"""
    if not isinstance(command, str):
        return []
    out: list[str] = []
    for m in _URL_RE.findall(command):
        n = normalize_domain(m)
        if n and n not in out:
            out.append(n)
    for m in _HOST_RE.findall(command):
        n = normalize_domain(m)
        if n and n not in out:
            out.append(n)
    return out

DEFAULT_POLICY: dict[str, Any] = {
    "enabled": True,
    "backend": "auto",                 # auto | local | docker | landlock | seatbelt | jobobject
    "enforce_required": True,          # 无强后端时 fail-closed 拒绝; 与 config/defaults.py 一致, 禁止静默降级裸执行
    "os_boundary": {"mode": "auto", "required_layers": []},  # B2: OS 级默认执行边界
    "deny_unknown_shell": False,
    "resource": {
        "deny_network_by_default": False,
        "max_memory_mb": 0,
        "max_timeout": 0,
        "cpu_rate_pct": 50,
        "active_process_limit": 16,
        "kill_timeout_seconds": 5.0,
        "isolate_copy_threshold": "high",   # 高危以上走 copy-diff-apply
    },
    # L5 Claude Code × Codex 融合层: 双轴策略单一编译点 (core.fused_sandbox)
    "fusion": {
        "enabled": True,
        "codex_mode": "workspace-write",     # read-only / workspace-write / danger-full-access
        "claude_permission_mode": "default", # default / acceptEdits / plan / bypassPermissions
        "network": False,                    # Codex network_access (最保守: 禁网)
        "allowed_domains": [],
        "disable_sandbox": False,            # 显式豁免须配 disable_reason, 且红线仍生效
        "disable_reason": "",
        "strict_backend": False,             # True=只允许有逐层自检证据的融合后端
        "selftest": True,
    },
    # L4 内核强制层: 由 core.os_guard / core.sandbox_provider 真实装入内核并自检
    "kernel_guard": {
        "enabled": True,
        "deny_syscalls": [],       # 非空时整体替换默认危险 syscall 拒绝集 (只能更严)
        "require_layers": [],      # 额外必须被自检证实的层
        "selftest": True,
        "blocked_paths": [],       # 用 tmpfs 覆盖, 宿主内容不可见
        "writable_paths": [],      # 白名单可写 (管制目录不可放宽)
    },
    # opt-in: local 后端不再裸跑, 改走 ecs.strongbox 真子进程强隔离。
    # 默认 False = 既有裁决路径不变; 开启后核心护栏双缺时终态拒绝, 不降级裸跑。
    "strongbox_on_local": False,
}

# 工具名 → 方法类别 (供信任/计划模式滤网判断"只读")
_TOOL_METHOD = {
    "run_shell": "shell",
    "run_tests": "code", "git_status": "code", "git_diff": "code",
    "git_log": "code", "git_stash": "code", "codebase_map": "code",
    "write_file": "write", "edit_file": "write", "str_replace": "write",
    "delete_file": "write", "delete_dir": "write", "move_file": "write",
    "read_file": "read", "search_files": "read", "list_dir": "read", "glob": "read",
}

# 可执行/敏感文本字段 (从工具参数里抽出来喂意图滤网)
_EXEC_FIELDS = (
    "command", "code", "sql", "script", "query", "content", "text", "input", "url", "shell",
)


@dataclass
class SandboxExecResult:
    """隔离执行返回。enforced=False 表示实际回落到非隔离执行。

    B2: ``decided=True`` (默认 fail-closed) 表示本次执行是终态, 调用方
    必须采纳结果, 绝不能回落裸跑。唯一合法的 ``decided=False`` 是执行层
    显式声明「隔离裁决根本没触发」(``not verdict.isolate`` 分支)。
    """

    stdout: str = ""
    stderr: str = ""
    returncode: int = 0
    ignored: bool = False        # 隔离执行不可用/被跳过 → 调用方维持原执行
    backend: str = ""
    enforced: bool = False
    error: str = ""
    decided: bool = True         # B2: 是否已决断 (执行层终态)
    terminal_refusal: bool = False  # B2: 终端拒绝 (命令本身被拒, 不视为执行失败)
    # E7: copy-diff-apply 结果的可观测字段 (全部有默认值, 不破坏既有构造)
    workspace_mode: str = "direct"
    applied: bool = False
    applied_files: list[str] = field(default_factory=list)
    diff_preview: Optional[dict[str, Any]] = None
    confirm_reason: str = ""
    # L4: 内核强制层逐层自检证据 (confirmed / missing / failed / caps ...)
    evidence: dict[str, Any] = field(default_factory=dict)

    def as_shell_text(self) -> str:
        parts = []
        if self.returncode == -1:
            parts.append("exit=-1 (被终止)")
        if self.stdout:
            parts.append(self.stdout.rstrip())
        if self.stderr:
            parts.append(self.stderr.rstrip())
        return "\n".join(parts)


class SandboxManager:
    """统一 4 层滤网入口。"""

    def __init__(self, policy: Optional[dict[str, Any]] = None,
                 auditor: Any = None, bus: Any = None) -> None:
        self.policy = _merge_policy(policy or {})
        self.chain: SandboxFilterChain = build_chain(self.policy) if self.policy.get("enabled", True) else SandboxFilterChain()
        self._disabled = not self.policy.get("enabled", True)
        self._auditor = auditor       # SecurityAuditor (可选): 每条裁决直写审计
        self._bus = bus               # SecurityEventBus (可选): 沙箱事件汇入统一审计流
        # B2: 出网边界守卫 (从 sandbox.resource 策略读 egress_* 开关)
        self._egress = EgressGuard.from_policy(self.policy)
        # B2: 最近一次出网裁决 (审计可查; 只记名字与计数, 不记值)
        self._last_egress: dict[str, Any] = {
            "allowed": True, "reason": "",
            "masked_count": 0, "masked_names": [], "dropped_count": 0,
            "invalid_base": False, "block_local_applied": False,
        }
        # B2: 逐命令域名声明裁决结果 (egress_allowlist) + 最近代理审计
        self.last_allowlist: dict[str, Any] = {
            "allowed": True, "reason": "", "claim": {"source": "none"},
            "detected": [], "unmatched": [], "undetectable": False,
        }
        self.last_proxy_audit: list[dict[str, Any]] = []
        self.last_credential_posture: dict[str, Any] = {}
        # B2: 无人值守策略 (denyInsteadOfPrompting)
        self._unattended_policy: UnattendedPolicy = UnattendedPolicy.from_mapping(self.policy)
        self._unattended_log: list[dict[str, Any]] = []

    @property
    def last_egress(self) -> dict[str, Any]:
        """只读快照 (返回引用; 调用方应只读, 不持有长期缓存)。"""
        return self._last_egress

    # B2: 无人值守策略 (denyInsteadOfPrompting)
    @property
    def unattended_policy(self) -> UnattendedPolicy:
        return self._unattended_policy

    # ------------------------------------------------------------ 工具参数归一化
    @staticmethod
    def _method_for(fn_name: str) -> str:
        if fn_name.startswith("mcp__"):
            return "mcp"
        if fn_name.startswith("web_"):
            return "web"
        return _TOOL_METHOD.get(fn_name, "other")

    @staticmethod
    def _extract_text(fn_args: Any) -> list[str]:
        if isinstance(fn_args, str):
            try:
                import json as _json
                fn_args = _json.loads(fn_args) if fn_args.strip().startswith(("{", "[")) else {"command": fn_args}
            except Exception as exc:
                log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
                fn_args = {"command": fn_args}
        if not isinstance(fn_args, dict):
            return []
        out: list[str] = []
        for key, val in fn_args.items():
            if key in _EXEC_FIELDS and isinstance(val, str) and val.strip():
                out.append(val)
        # 兜底: 任意字段里递归出现的整段可执行文本
        for val in fn_args.values():
            if isinstance(val, str) and val.strip().count("\n") >= 2:
                out.append(val)
        return list(dict.fromkeys(out))

    @staticmethod
    def _command_of(fn_args: Any) -> str:
        if isinstance(fn_args, dict):
            c = fn_args.get("command")
            return c if isinstance(c, str) else ""
        return ""

    # ------------------------------------------------------------ 审计闭环
    def _emit_audit(self, verdict: Verdict, payload: Payload) -> None:
        """把沙箱裁决汇入审计流 (仅当挂了 auditor / bus 时才落, 保证可移植/无副作用)。

        DENY 全量记录; CONFIRM / ISOLATE 仅在高危以上记一条 (避免噪音)。
        任何异常都吞掉 —— 审计是补充保障, 绝不反噬沙箱主流程。
        """
        if not (self._auditor is not None or self._bus is not None):
            return
        notable = verdict.blocks or verdict.severity in ("high", "critical")
        if not notable:
            return
        command = payload.command or (payload.text[0] if payload.text else "")
        command = (command or "")[:500]
        reasons = ([verdict.reason] if verdict.reason else []) + list(verdict.suggestions)
        context = {
            "layer": verdict.layer,
            "tool": payload.tool_name,
            "method": payload.method,
            "trust_level": payload.trust_level,
            "workspace_mode": verdict.workspace_mode,
            "backend": verdict.backend,
            "network": verdict.network,
            "plan_mode": payload.plan_mode,
        }
        try:
            if self._auditor is not None:
                self._auditor.record(
                    module="sandbox", action=verdict.action.value,
                    severity=verdict.severity, input_summary=command,
                    reasons=reasons, context=context,
                )
            if self._bus is not None:
                if verdict.blocks:
                    self._bus.emit_sandbox_blocked(
                        command, verdict.layer, verdict.reason,
                        severity=verdict.severity, suggestions=list(verdict.suggestions),
                    )
                else:
                    from ..core.security_bus import SecurityEvent, SecurityEventType
                    etype = (SecurityEventType.SANDBOX_ISOLATED if verdict.isolate
                             else SecurityEventType.SANDBOX_CONFIRMED)
                    self._bus.emit(SecurityEvent(
                        event_type=etype, timestamp=_time.time(),
                        payload={"command": command, "layer": verdict.layer,
                                 "reason": verdict.reason},
                        source="sandbox", severity=verdict.severity,
                    ))
        except Exception as exc:  # noqa: BLE001 - 审计失败不影响主流程
            log.warning("沙箱管理器操作异常(设计内降级): %s", _safe_exc(exc))

    def _emit_execution_audit(self, command: str, verdict: Verdict,
                              res: SandboxExecResult) -> None:
        """执行终态审计: 双轴编译、内核自检证据、后端路径、enforced 结论落盘。

        评估期的 ``_emit_audit`` 只覆盖"裁决"; 这里覆盖"实际怎么跑、证据是否成立"。
        只记值得注意的终态 (拒绝/失败/未证实/融合路径), 避免正常执行刷噪音。
        """
        if not (self._auditor is not None or self._bus is not None):
            return
        ev = res.evidence or {}
        fused = ev.get("fused_axes") or {}
        plan = ev.get("fused_plan") or {}
        if res.backend == "claude-codex-fused":
            path = "fused"
        elif res.backend in ("bwrap-hardened", "landlock", "docker", "seatbelt"):
            path = "legacy-provider"       # 未经融合编译点, 无双轴证据
        elif res.backend == "jobobject":
            path = "syscall"
        else:
            path = "local"
        notable = (res.terminal_refusal or res.returncode < 0
                   or path == "fused" or not res.enforced)
        if not notable:
            return
        severity = ("critical" if (res.terminal_refusal or
                                   (res.returncode < 0 and not res.enforced))
                    else ("high" if path == "legacy-provider" or not res.enforced
                          else "info"))
        payload = {
            "command": (command or "")[:500],
            "backend": res.backend,
            "execution_path": path,
            "enforced": bool(res.enforced),
            "returncode": res.returncode,
            "terminal_refusal": bool(res.terminal_refusal),
            "network": bool(verdict.network),
            "workspace_mode": res.workspace_mode,
            "layer": verdict.layer,
            # 融合编译点证据 (精简, 不塞 caps/大字典)
            "effective_fs_mode": plan.get("effective_fs_mode", ""),
            "network_posture": plan.get("network_posture", ""),
            "permission_decision": plan.get("permission_decision", ""),
            "compile_audit": list(plan.get("audit") or [])[:20],
            # 把审计行与"这一次用的那份只读计划"绑定, 事后可核验计划未被替换
            "plan_digest": str(plan.get("plan_digest", "") or "")[:64],
            "declared_deny_count": int(plan.get("declared_deny_count", 0) or 0),
            "required_layers": list(plan.get("required_layers") or []),
            "confirmed": list(fused.get("confirmed") or []),
            "missing": list(fused.get("missing") or []),
            "failed": list(fused.get("failed") or []),
            "fusion_enforced": bool(fused.get("enforced")),
            "landlock_active": bool((fused.get("codex_axis") or {}).get(
                "landlock_active", False)),
            "egress_mode": (getattr(self, "_last_egress", None) or {}).get("mode", ""),
        }
        reasons = ([res.error] if res.error else []) + [
            f"path={path}", f"enforced={res.enforced}",
            f"confirmed={len(payload['confirmed'])}",
        ]
        try:
            if self._auditor is not None:
                self._auditor.record(
                    module="sandbox-exec", action="executed", severity=severity,
                    input_summary=(command or "")[:500], reasons=reasons,
                    context=payload,
                )
            if self._bus is not None:
                from ..core.security_bus import SecurityEvent, SecurityEventType
                self._bus.emit(SecurityEvent(
                    event_type=SecurityEventType.SANDBOX_EXECUTED,
                    timestamp=_time.time(), payload=payload,
                    source="sandbox-exec", severity=severity,
                ))
                # 内核自检证据是关键审计: 不等攒够 10 条 / atexit, 立即落盘
                if hasattr(self._bus, "flush"):
                    self._bus.flush()
        except Exception as exc:  # noqa: BLE001 - 审计失败不影响主流程
            log.warning("执行层审计写入降级: %s", _safe_exc(exc))

    # ------------------------------------------------------------ 主评估
    def assess(self, payload: Payload) -> Verdict:
        if self._disabled:
            return Verdict()
        try:
            verdict = self.chain.evaluate(payload)
        except Exception as exc:  # noqa: BLE001 - 滤网自身故障必须 fail-closed
            log.error("沙箱滤网异常: %s", _safe_exc(exc))
            verdict = Verdict(Action.DENY, layer="base", severity=SEV["critical"],
                              reason=f"沙箱评估内部故障, fail-closed ({type(exc).__name__})")
        self._emit_audit(verdict, payload)
        # 安全替代建议增强: 危险裁决未带建议时, 用命令感知引擎补齐
        if (verdict.blocks or verdict.action == Action.CONFIRM) and not verdict.suggestions:
            cmd = payload.command or (payload.text[0] if payload.text else "")
            if cmd:
                from ..harden.safe_alternatives import format_suggestions

                verdict.suggestions = format_suggestions(cmd)
        return verdict

    def assess_tool(self, fn_name: str, fn_args: Any, ctx: Any) -> tuple[bool, str]:
        """全工具统一入口: 返回 (denied, block_msg)。供 ToolExecutor 调用。"""
        if self._disabled:
            return False, ""
        texts = self._extract_text(fn_args)
        command = self._command_of(fn_args)
        if not texts and not command:
            return False, ""
        payload = Payload(
            tool_name=fn_name,
            text=texts,
            command=command,
            method=self._method_for(fn_name),
            workspace=getattr(ctx, "workspace", ""),
            trust_level=getattr(ctx, "workspace_trust_level", getattr(ctx, "trust_level", None)),
            plan_mode=bool(getattr(ctx, "plan_mode", False)),
            yolo=bool(getattr(ctx, "yolo", False)),
            require_confirm=not getattr(ctx, "yolo", False),
            meta={
                "severity": getattr(ctx, "safety_severity", None),
                "allowed_domains": self._allowed_domains(ctx),
            },
        )
        verdict = self.assess(payload)
        # B2: 逐命令域名声明 + 一致性断言
        claim = claim_from_args(fn_args if isinstance(fn_args, dict) else {},
                                fallback=self._allowed_domains(ctx))
        verdict.extra.update(claim_to_verdict_extra(claim))
        try:
            detected = self._detected_domains(command or "")
            decision = evaluate_claim(claim, detected)
        except Exception as exc:  # noqa: BLE001
            log.debug("沙箱管理器操作异常(设计内降级): %s", _safe_exc(exc))
            from ..core.security_utils import safe_exception_text
            return True, f"egress_allowlist fail-closed: {safe_exception_text(exc)}"
        self.last_allowlist = decision.to_audit_dict()
        if claim.strict and not decision.allowed:
            return True, f"egress_allowlist: {decision.reason}"
        if verdict.blocks:
            return True, verdict.describe()
        if verdict.action == Action.CONFIRM and not payload.yolo:
            confirm = getattr(ctx, "confirm", None)
            has_confirm_channel = confirm is not None
            # B2: denyInsteadOfPrompting — 无人值守时拒绝并继续 turn
            if self.unattended_policy.enabled:
                outcome = resolve_confirm(
                    verdict,
                    has_confirm_channel=has_confirm_channel,
                    policy=self.unattended_policy,
                )
                if outcome.applied:
                    reason = REASON_TEMPLATE.format(why=verdict.reason)
                    self._unattended_log.append({
                        "tool": fn_name,
                        "denied": True,
                        "continue_turn": outcome.continue_turn,
                        "suppressed_prompt": True,
                    })
                    return True, reason
            if confirm is None:
                return True, f"[沙箱信任滤网] 需要人工确认但没有确认通道: {verdict.reason}"
            try:
                if not confirm(f"[沙箱确认] {verdict.reason}\n请确认是否继续?"):
                    return True, f"[沙箱信任滤网] 用户拒绝: {verdict.reason}"
            except Exception as exc:
                log.debug("沙箱管理器操作异常(设计内降级): %s", _safe_exc(exc))
                return True, f"[沙箱信任滤网] 确认通道异常, fail-closed: {verdict.reason}"
        return False, ""

    def unattended_decisions(self) -> list[dict[str, Any]]:
        """返回 denyInsteadOfPrompting 决策记录 (供审计查询)。"""
        return list(self._unattended_log)

    def _detected_domains(self, command: str) -> list[str]:
        """供 patch.object 使用; 直接调用 _extract_domains。"""
        return _extract_domains(command)

    def assess_command(self, command: str, ctx: Any) -> Verdict:
        """对单条命令做完整滤网(供 run_shell 的隔离选路)。"""
        if self._disabled:
            v = Verdict()
            # B2: 即便 disabled 也要写 network_claim 到 verdict.extra
            v.extra.update(claim_to_verdict_extra(NetworkClaim()))
            return v
        fallback_domains = self._allowed_domains(ctx)
        payload = Payload(
            tool_name="run_shell",
            text=[command],
            command=command,
            method="shell",
            workspace=getattr(ctx, "workspace", ""),
            trust_level=getattr(ctx, "workspace_trust_level", getattr(ctx, "trust_level", None)),
            plan_mode=bool(getattr(ctx, "plan_mode", False)),
            yolo=bool(getattr(ctx, "yolo", False)),
            require_confirm=True,
            meta={"severity": getattr(ctx, "safety_severity", None),
                  "allowed_domains": fallback_domains},
        )
        verdict = self.assess(payload)
        # B2: 逐命令域名声明 → verdict.extra (供执行层/代理读取)
        claim = claim_from_args({"command": command}, fallback=fallback_domains)
        verdict.extra.update(claim_to_verdict_extra(claim))
        # 评估并写审计
        detected = _extract_domains(command)
        decision = evaluate_claim(claim, detected)
        self.last_allowlist = decision.to_audit_dict()
        if claim.strict and not decision.allowed:
            verdict.action = Action.DENY
            verdict.reason = f"egress_allowlist: {decision.reason}"
            # blocks 是只读派生属性 (= action==DENY), 上行已置 DENY, 无需也
            # 不能再赋值 (旧代码 setattr 会在此路径抛 AttributeError, 已修)。
            verdict.severity = "critical"
        return verdict

    # ------------------------------------------------------------ 隔离执行
    def _strongbox_enabled(self) -> bool:
        """只认显式开启的布尔 True; 读不到/异常一律按未开启 (不改默认行为)。"""
        try:
            return self.policy.get("strongbox_on_local") is True
        except Exception as _e:  # noqa: BLE001
            # 读不到策略时按未开启降级，但必须留痕，避免无声 fail-open
            logging.getLogger(__name__).debug(
                "strongbox_on_local 读取失败, 按未开启处理: %s", _e)
            return False

    def _execute_strongbox(self, command: str, verdict: Verdict, cwd: str,
                           timeout: float, backend: str) -> SandboxExecResult:
        """ISOLATE 裁决 -> strongbox 真子进程强隔离执行。

        与 strongbox 的边界对齐: 禁网裁决用 network="deny", 允许出网用
        network="allow" (此时 netns/seccomp 不作为核心护栏, 但 cow/NNP/
        rlimits 仍在)。执行结果转成 SandboxExecResult, 并把 enforced 严格
        等于 strongbox 的真护栏回执, 绝不把「跑了但没强制」包装成成功。
        """
        try:
            from ..ecs import strongbox  # noqa: WPS433
            pf = strongbox.StrongboxProfile(
                network="deny" if not verdict.network else "allow",
                timeout=float(timeout or 60.0),
            )
            box = strongbox.execute(command, cwd, profile=pf,
                                    guards=strongbox.probe_guards())
        except Exception as exc:  # noqa: BLE001
            from ..core.security_utils import safe_exception_text
            return SandboxExecResult(
                returncode=-1, backend="strongbox", enforced=False,
                terminal_refusal=True, decided=True,
                error="强隔离后端不可用 (fail-closed, 未执行): " +
                      safe_exception_text(exc))
        out = SandboxExecResult(
            stdout=box.stdout, stderr=box.stderr, returncode=box.returncode,
            backend="strongbox", enforced=bool(box.enforced), decided=True,
        )
        out.strongbox_guards = list(box.guards_applied)
        out.strongbox_unavailable = list(box.guards_unavailable)
        out.strongbox_observed = list(box.observed)
        out.strongbox_evidence = dict(box.evidence)
        if not box.executed or not box.enforced:
            out.returncode = -1
            out.enforced = False
            out.terminal_refusal = True
            out.error = ("强隔离未生效, fail-closed 拒绝裸跑: " +
                         "; ".join(box.reasons or []) or
                         "; ".join(box.guards_unavailable or []) or "核心护栏缺失")
            try:
                from ..ecs.strongbox import EvidenceLog  # noqa: WPS433
                EvidenceLog().append("sandbox_deny", {
                    "decision": "terminal_refusal", "backend": backend,
                    "reason": out.error, "command": command[:200]})
            except Exception as _e:  # noqa: BLE001
                # 审计证据写失败不能静默：拒绝本身已生效，但留痕失败需可见
                logging.getLogger(__name__).warning(
                    "sandbox_deny 证据写入失败: %s", _e)
        return out

    def should_isolate(self, verdict: Verdict) -> bool:
        return bool(verdict.isolate)

    def execute_isolated(self, command: str, verdict: Verdict, ctx: Any,
                         timeout: float = 60.0) -> SandboxExecResult:
        """当裁决要求隔离时, 用选中后端真正执行命令。

        E7: 此前 ``verdict.workspace_mode == "copy_diff_apply"`` 只被 L2 滤网写入
        verdict、进审计 context, **执行层从未消费** —— 副本模式是纯文档特性,
        高危命令实际仍在真实工作区裸跑。现在按 workspace_mode 分派, 让高危命令
        真的在隔离副本里执行, 经过 diff 预览 + 用户确认后才写回。
        """
        if not verdict.isolate:
            return SandboxExecResult(decided=False)
        cwd = getattr(ctx, "workspace", None) or "."
        if getattr(verdict, "workspace_mode", "direct") == "copy_diff_apply":
            return self._execute_copy_diff_apply(command, verdict, ctx, cwd, timeout)
        return self._execute_backend(command, verdict, cwd, timeout)

    def _execute_backend(self, command: str, verdict: Verdict, cwd: str,
                         timeout: float) -> SandboxExecResult:
        """执行层统一入口: 执行 + 终态审计 (所有分支都过这里, 含副本模式)。

        包装而不是在各 return 点补审计, 是为了让 egress fail-closed / 融合编译
        拒绝 / 后端异常 / 正常执行 / local 裸跑 都留下同一口径的终态证据。
        """
        # Internet 未开启时, **所有后端**的子进程一律禁网: local 后端没有
        # OS 级网络隔离, 强后端虽有 netns 但 network=allow 会放通出站。
        # 主进程内的其它系统由 net_gate 的 socket 钩子承担; 这里是子进程
        # 路径的单一强制点, 放在包装层保证审计看到的也是收紧后的 verdict。
        try:
            from .. import net_gate
            if not net_gate.is_enabled():
                verdict = verdict.merged(Verdict(
                    layer="net_gate", network=False,
                    reason="Internet 未开启: 子进程禁用一切出站网络 "
                           "(仅供应商地址在主进程可用); 用 `tuan Internet` 开启"))
        except Exception as exc:  # 宽异常兜底 (fail-closed): 闸门异常按最严处理
            log.debug("安全路径 fallback 降级: %s", exc)
            verdict = verdict.merged(Verdict(layer="net_gate", network=False,
                                             reason="net-gate 不可用, fail-closed 禁网"))
        res = self._execute_backend_raw(command, verdict, cwd, timeout)
        try:
            self._emit_execution_audit(command, verdict, res)
        except Exception as exc:  # noqa: BLE001 - 审计绝不反噬主流程
            log.debug("执行层审计降级: %s", _safe_exc(exc))
        return res

    def _execute_backend_raw(self, command: str, verdict: Verdict, cwd: str,
                             timeout: float) -> SandboxExecResult:
        """按选中后端在指定工作目录执行 (cwd 可以是真实工作区或隔离副本)。

        B2: 执行前统一过 EgressGuard —— 禁网请求在 local 后端上明确拒绝
        (local 没有 OS 级出网隔离能力), 强后端 (docker/landlock/...) 自带边界
        不重复判定。通过后用 broker 生成子进程 env, 敏感变量替换为 sentinel。
        """
        backend = verdict.backend or pick_backend("auto")[0]
        # opt-in 强隔离接管: backend 一旦变成 strongbox, 出网计划按「有 OS 级
        # 网络隔离能力」处理 (egress 不再以 local 无能力为由提前拒绝), 而真正的
        # 出网拒绝由 strongbox 的 netns/seccomp 内核护栏落地, 不是文本层放行。
        if self._strongbox_enabled():
            backend = "strongbox"
        # B2: 统一出网/凭据计划 (plan_egress 是所有执行分支的单一出口)
        try:
            plan = plan_egress(verdict, backend, self.policy, dict(os.environ))
        except Exception as exc:  # noqa: BLE001
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
            from ..core.security_utils import safe_exception_text
            return SandboxExecResult(
                returncode=-1, backend=backend, enforced=False,
                terminal_refusal=True,
                error=f"egress plan fail-closed: {safe_exception_text(exc)}")
        self._last_egress = plan.to_audit_dict()

        if not plan.allowed:
            # 终态安全拒绝: 不裸跑, 不进入 diff/确认
            return SandboxExecResult(
                returncode=-1, backend=backend, enforced=False,
                terminal_refusal=True, error=plan.reason)

        env = dict(plan.env)
        if plan.wants_proxy:
            ep = EgressProxy(plan.claim)
            ep.start()  # 启动本地回环代理线程 (daemon)
            env.update(ep.env_overrides)  # @property
            self._last_proxy = ep  # 供后续 stop / audit
            try:
                self.last_proxy_audit = ep.audit()
                # B2 收口: CONNECT 隧道凭据不变量的可机读姿态, 供审计/doctor 复核。
                self.last_credential_posture = ep.credential_posture()
            except Exception as exc:
                log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
                self.last_proxy_audit = []

        if backend in ("jobobject",) and os.name == "nt":
            return self._run_syscall(command, timeout, not verdict.network, cwd, backend,
                                     env=env)
        fusion_cfg = (self.policy.get("fusion") or {})
        if (fusion_cfg.get("enabled", True) and fusion_cfg.get("strict_backend", False)
                and backend in ("landlock", "docker", "seatbelt", "jobobject")):
            # 这些后端没有 guard entry 的逐层自检报告, 无法给出双轴证据。
            # 严格模式下不静默走旧路径, 明确 fail-closed (默认关以保持兼容)。
            return SandboxExecResult(
                returncode=-1, backend=backend, enforced=False,
                terminal_refusal=True,
                error="融合层 strict_backend: 该后端无内核逐层自检证据, 拒绝执行; "
                      "请改用 bwrap-hardened, 或显式关闭 strict_backend 并接受降级")
        if backend == "bwrap-hardened" and fusion_cfg.get("enabled", True):
            return self._run_fused(command, cwd, timeout, verdict, env=env,
                                   policy=self.policy)
        if backend in ("bwrap-hardened", "landlock", "docker"):
            return self._run_provider(backend, command, cwd, timeout, not verdict.network, verdict,
                                      env=env, policy=self.policy)
        # local / 其它: 默认裸跑(非 OS 级隔离), 交由上层 enforce 决定是否接受。
        # opt-in strongbox_on_local=True 时改走真子进程强隔离, 且强制失败即终态拒绝。
        if self._strongbox_enabled():
            return self._execute_strongbox(command, verdict, cwd, timeout, backend)
        try:
            from ..core.proc import run_with_tree_kill
            proc = run_with_tree_kill(
                command, shell=True, cwd=cwd,
                capture_output=True, text=True, timeout=timeout or 60.0,
                errors="replace",
                env=env,
            )
            return SandboxExecResult(stdout=proc.stdout or "", stderr=proc.stderr or "",
                                     returncode=proc.returncode or 0,
                                     backend=backend, enforced=False)
        except subprocess.TimeoutExpired:
            return SandboxExecResult(returncode=-1, backend=backend,
                                     enforced=False, error="超时")
        except Exception as exc:
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
            from ..core.security_utils import safe_exception_text
            return SandboxExecResult(returncode=-1, backend=backend,
                                     enforced=False, error=safe_exception_text(exc))

    def _execute_copy_diff_apply(self, command: str, verdict: Verdict, ctx: Any,
                                 cwd: str, timeout: float) -> SandboxExecResult:
        """副本 -> 执行 -> diff 预览 -> 确认 -> TOCTOU 复检 -> apply。"""
        from .isolation import isolate_workdir, confirm_apply, build_diff_preview

        wd = None
        try:
            wd = isolate_workdir(cwd)
            res = self._execute_backend(command, verdict, wd.path, timeout)
            res.workspace_mode = "copy_diff_apply"
            # B2/F3: enforced 与 verdict 只在真实执行时才宣称 —— backend 返回失败
            # 时不得声明隔离成功, 避免上层把"根本没跑"当成"已隔离执行"。
            if res.returncode < 0:
                # F5: 执行失败 → 不生成 diff、不确认、不写回
                res.applied = False
                res.applied_files = []
                res.diff_preview = None
                verdict.enforced = False
                return res
            verdict.enforced = True  # 执行成功才宣告隔离生效
            try:
                preview = build_diff_preview(wd)
            except Exception as exc:  # noqa: BLE001
                log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
                from ..core.security_utils import safe_exception_text
                res.returncode = -1
                res.error = (f"生成变更预览失败 (fail-closed, 不写回): "
                             f"{safe_exception_text(exc)}")
                return res
            # E7-TUI: 统一走审批覆盖层 (借鉴 Codex TUI approval_overlay)。
            # 有 ctx.confirm 时把结构化卡片交给现有 TUI 挂起式确认通道;
            # 无通道时提供 headless 默认通道 (打印卡片 + 精确确认码 + stdin),
            # 不再"直接失败", 但同样要求显式决策, 不放松 fail-closed。
            from ..ui.approval_overlay import make_confirm_callable
            card_renderer, confirm_fn = make_confirm_callable(ctx)
            outcome = confirm_apply(wd, confirm_fn, card_renderer=card_renderer)
            res.diff_preview = outcome.preview.to_dict() if outcome.preview else preview.to_dict()
            res.applied = outcome.applied
            res.applied_files = list(outcome.files)
            res.confirm_reason = outcome.reason
            preview_text = (outcome.preview or preview).to_text()

            if not outcome.applied:
                res.returncode = -1
                # 拒绝时把预览一并放进 error, 因为 shell.py 在 returncode<0 时
                # 只展示 error —— 用户必须仍能看见"本来要改什么"。
                res.error = f"{outcome.reason}\n{preview_text}"
                return res
            # 执行本身失败也不写回, 但预览/确认已完成, 如实交回上层
            if res.returncode < 0:
                res.applied = False
                res.applied_files = []
                return res
            res.stdout = (res.stdout or "") + "\n" + preview_text + \
                         f"\n[E7] 用户已确认, 已写回 {len(outcome.files)} 个文件"
            return res
        except Exception as exc:  # noqa: BLE001
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
            from ..core.security_utils import safe_exception_text
            return SandboxExecResult(
                returncode=-1, workspace_mode="copy_diff_apply", enforced=False,
                applied=False,
                error=f"副本隔离执行失败 (fail-closed, 未写回): {safe_exception_text(exc)}")
        finally:
            if wd is not None:
                wd.cleanup()

    def _run_syscall(self, command: str, timeout: float, block_net: bool,
                     cwd: str, backend: str, env: Optional[dict[str, str]] = None) -> SandboxExecResult:
        """调用 OS 原语执行, 并如实汇报是否真的拿到了强制隔离。

        E3: 旧实现把 ``enforced=True`` 写死 —— 只要 platform 层没抛异常,
        即使内部已降级为普通子进程 (libseccomp 缺失 / Job Object 挂不上),
        上层也会认为"已强隔离执行"并放行。现在以 ``SyscallResult.enforced``
        为准; ``enforce_required=True`` 时降级由 HardIsolationFilter 拒绝。

        B2: 传入 ``env`` (由 EgressGuard 生成, 含 sentinel 替换)。
        """
        try:
            from ..arch.platform import run_syscall_sandboxed
            resource = self.policy.get("resource", {}) or {}
            res = run_syscall_sandboxed(
                ["cmd", "/c", command] if os.name == "nt" else ["/bin/sh", "-c", command],
                timeout=timeout or 30.0, block_network=block_net, cwd=cwd or None,
                memory_limit_mb=int(resource.get("max_memory_mb", 0) or 512),
                cpu_rate_pct=int(resource.get("cpu_rate_pct", 50) or 50),
                active_process_limit=int(resource.get("active_process_limit", 16) or 16),
                kill_timeout_seconds=float(resource.get("kill_timeout_seconds", 5.0) or 5.0),
                env=env,
            )
            note = res.degraded_reason or res.error or ("blocked" if res.blocked else "")
            return SandboxExecResult(stdout=res.stdout or "", stderr=res.stderr or "",
                                     returncode=res.returncode, backend=res.mechanism or backend,
                                     enforced=bool(res.enforced), error=note)
        except Exception as exc:
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
            from ..core.security_utils import safe_exception_text
            return SandboxExecResult(returncode=-1, backend=backend,
                                     enforced=False, error=safe_exception_text(exc))

    @staticmethod
    def _run_fused(command: str, cwd: str, timeout: float, verdict: Verdict,
                   env: Optional[dict[str, str]] = None,
                   policy: Optional[dict[str, Any]] = None) -> SandboxExecResult:
        """经 FusedKernel 单一编译点执行, 把双轴证据回写到执行结果。

        egress 脱敏 env 由调用方 (_execute_backend / plan_egress) 生成并传入,
        融合层不再自行拼 env, 避免凭据/出网计划出现第二套真值。
        """
        from ..core import os_guard
        from ..core.fused_sandbox import FusedKernel, FusedPolicy
        from ..core.security_utils import safe_exception_text

        pol = policy or {}
        fusion_raw = dict(pol.get("fusion") or {})
        # 逐次执行的轴覆盖 (CLI --codex-mode / --permission-mode 等),
        # 只允许在编译点收紧, 不能绕开 L0-L4 滤网裁决
        overrides = (verdict.extra or {}).get("fusion_overrides") or {}
        if overrides:
            fusion_raw.update({k: v for k, v in overrides.items()
                               if k in ("codex_mode", "claude_permission_mode",
                                        "selftest", "allowed_domains")})
        fpolicy = FusedPolicy.from_config(fusion_raw,
                                          resource=pol.get("resource", {}) or {})
        kg = pol.get("kernel_guard") or {}
        if kg.get("deny_syscalls"):
            fpolicy.deny_syscalls = list(kg["deny_syscalls"])
        if kg.get("require_layers"):
            fpolicy.require_layers = sorted(set(fpolicy.require_layers) |
                                           set(kg["require_layers"]))
        if kg.get("blocked_paths"):
            fpolicy.blocked_paths = list(kg["blocked_paths"])
        if kg.get("writable_paths"):
            fpolicy.writable_paths = list(kg["writable_paths"])
        if not kg.get("selftest", True):
            fpolicy.selftest = False
        if verdict.memory_mb:
            fpolicy.max_memory_mb = verdict.memory_mb
        # 资源轴贯通: L2 裁决定下的超时上限必须变成沙箱内 CPU rlimit,
        # 不能只靠父进程 timeout (后者管不到 fork 出去的子进程)。
        if verdict.timeout:
            fpolicy.max_cpu_seconds = max(fpolicy.max_cpu_seconds,
                                          max(1, int(verdict.timeout)))
        # 域名真值统一: egress claim 是唯一权威, 融合层只吸收不放宽,
        # 避免 fusion.allowed_domains 与 sandbox.allowed_domains 两套白名单。
        try:
            claim = claim_from_verdict(verdict)
            domains = list(getattr(claim, "required_domains", []) or [])
        except Exception as exc:  # noqa: BLE001
            log.debug("claim 抽取降级: %s", _safe_exc(exc))
            domains = []
        if domains:
            fpolicy.allowed_domains = sorted(set(fpolicy.allowed_domains) | set(domains))

        argv = ["/bin/sh", "-c", command] if os.name != "nt" else ["cmd", "/c", command]
        try:
            kernel = FusedKernel(os_guard.probe_capabilities())
            ex = kernel.execute(
                argv, cwd, fpolicy, env=env, timeout=timeout or 60.0,
                verdict_network=bool(verdict.network),
                verdict_require_layers=list((verdict.extra or {}).get(
                    "require_layers", []) or []),
            )
            r = ex.result
            evidence = dict(r.evidence or {})
            evidence["fused_plan"] = ex.plan.summary() if ex.plan is not None else None
            evidence["fused_axes"] = ex.evidence.to_dict()
            return SandboxExecResult(
                stdout=r.stdout, stderr=r.stderr, returncode=r.returncode,
                backend=r.sandbox_backend or "claude-codex-fused",
                enforced=bool(r.enforced),
                error=r.error, evidence=evidence)
        except Exception as exc:  # noqa: BLE001
            log.debug("融合内核异常 (fail-closed): %s", _safe_exc(exc))
            return SandboxExecResult(returncode=-1, backend="claude-codex-fused",
                                     enforced=False,
                                     error=f"融合内核异常: {safe_exception_text(exc)}")

    @staticmethod
    def _run_provider(backend: str, command: str, cwd: str, timeout: float,
                      block_net: bool, verdict: Verdict,
                      env: Optional[dict[str, str]] = None,
                      policy: Optional[dict[str, Any]] = None) -> SandboxExecResult:
        from ..core.security_utils import safe_exception_text
        try:
            from ..core.sandbox_provider import SandboxProvider, SandboxProfile
            provider = SandboxProvider.create(backend)
            claim = claim_from_verdict(verdict)
            kg = ((policy or {}).get("kernel_guard", {}) or {})
            # 禁网由 verdict 决定, 不由配置放宽: 取两者最严值
            network = bool(verdict.network) and bool(kg.get("network", True))
            profile = SandboxProfile(
                network=network,
                max_memory_mb=verdict.memory_mb,
                allowed_domains=list(claim.required_domains),
                deny_syscalls=list(kg.get("deny_syscalls") or []),
                require_layers=list(kg.get("require_layers") or []),
                selftest=bool(kg.get("selftest", True)),
                blocked_paths=list(kg.get("blocked_paths") or []),
                writable_paths=list(kg.get("writable_paths") or []),
                max_cpu_seconds=int(((policy or {}).get("resource", {}) or {}).get(
                    "max_cpu_seconds", 0) or 0),
            )
            result = provider.run(["/bin/sh", "-c", command] if os.name != "nt" else ["cmd", "/c", command],
                                  workspace=cwd, profile=profile, timeout=timeout or 60.0,
                                  env=env)
            return SandboxExecResult(stdout=result.stdout, stderr=result.stderr,
                                     returncode=result.returncode,
                                     backend=backend, enforced=result.enforced,
                                     error=result.error,
                                     evidence=dict(getattr(result, "evidence", {}) or {}))
        except Exception as exc:
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
            return SandboxExecResult(returncode=-1, backend=backend,
                                     enforced=False, error=safe_exception_text(exc))

    # ------------------------------------------------------------ 配置
    def _allowed_domains(self, ctx: Any) -> Optional[list[str]]:
        # 优先取沙箱策略自带白名单 (sandbox.allowed_domains), 保证无 kernel 也可用、可测;
        # 否则回落 kernel 配置 (permissions.network.allow_domains 优先, sandbox.allowed_domains 兜底)。
        p_ad = self.policy.get("allowed_domains")
        if p_ad:
            return list(p_ad)
        try:
            cfg = ctx.kernel.get("config")
            if cfg is not None:
                ad = cfg.get("permissions.network.allow_domains", [])
                if ad:
                    return list(ad)
                sd = cfg.get("sandbox.allowed_domains", [])
                if sd:
                    return list(sd)
        except Exception as exc:  # pragma: no cover
            log.warning("沙箱管理器操作异常(设计内降级): %s", _safe_exc(exc))
        return None

    @classmethod
    def from_kernel(cls, kernel: Any) -> SandboxManager:
        cfg = None
        auditor = None
        try:
            cfg = kernel.get("config")
        except Exception as exc:  # pragma: no cover
            log.warning("沙箱管理器操作异常(设计内降级): %s", _safe_exc(exc))
        try:
            auditor = kernel.get("security_auditor")
        except Exception as exc:  # pragma: no cover
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
            auditor = None
        policy = cfg.get("sandbox", {}) if cfg is not None else {}
        bus = None
        try:
            from ..core.security_bus import get_security_bus
            bus = get_security_bus()
        except Exception as exc:  # pragma: no cover
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
            bus = None
        return cls(policy, auditor=auditor, bus=bus)


def _merge_policy(raw: dict[str, Any]) -> dict[str, Any]:
    merged = json_deep_merge(DEFAULT_POLICY, raw)
    return merged


def json_deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    import copy
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = json_deep_merge(out[k], v)
        else:
            out[k] = v
    return out
