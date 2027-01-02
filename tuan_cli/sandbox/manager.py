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
    # OS 级边界姿态; 与 config/defaults.py 的 sandbox.os_boundary 同为 auto,
    # 由 OsBoundary.from_policy 消费 (单一真源口径, 不另写第二份默认值)。
    "os_boundary": {"mode": "auto", "required_layers": []},
    # opt-in: local 后端不再裸跑, 改走 ecs.strongbox 真子进程强隔离。
    # 默认 False = 既有裁决路径不变; 开启后核心护栏双缺时终态拒绝, 不降级裸跑。
    "strongbox_on_local": False,
}

# 走 core.sandbox_provider (真实 OS 级隔离实现) 的后端。
# F4: seatbelt / token-acl 此前不在这里 —— 它们是强后端且有真实的
# sandbox-exec / 受限令牌实现, 却掉进 local 裸跑分支, 宣称隔离但 enforced=False。
# docker 保留在集合中是既有行为 (SandboxProvider.create("docker") 对 docker
# 抛 ValueError, 由 _run_provider 收敛成 fail-closed 结果), 不改变现状。
_PROVIDER_BACKENDS = frozenset({
    # P0-87: pick_backend('auto') 在本机返回的正是 bwrap-hardened, 但它不在
    # 集合里 —— os_boundary 宣称 enforced, 执行却掉进 local 裸跑 (res.enforced=False)。
    # 真接线: 让 OS 边界裁决真的走 HardenedBwrapSandbox 的 namespace/seccomp 强制层。
    "bwrap-hardened", "landlock", "docker", "seatbelt", "token-acl",
    # 官方可选插件: 必须在此接住, 否则 manager 的 "非 local 且无执行分支"
    # 保护会把它 fail-closed 拒绝 (安全但接不上); provider 内部仍有 doctor
    # 全项自检 + enforced=False 收敛, 不会因为注册就宣称隔离生效。
    "nanogate",
})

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
    # §5.5: 强后端的作用域证据 (全部有默认值, 不破坏既有构造).
    # _run_provider 此前只拷 stdout/stderr/rc/enforced/error, 把 provider
    # 的 evidence 整包丢掉 —— 插件里分开报告的 egress_enforced 到这一层
    # 就消失了, 上层无从得知 enforced=True 并不等于"出网经过代理".
    evidence: dict[str, Any] = field(default_factory=dict)

    def as_shell_text(self) -> str:
        parts = []
        if self.returncode == -1:
            parts.append("exit=-1 (被终止)")
        if self.stdout:
            parts.append(self.stdout.rstrip())
        if self.stderr:
            parts.append(self.stderr.rstrip())
        # §5.5 / §6.6: 让"域隔离已生效, 但发布级 L2 与域内出网路径均未
        # 证实"在终端可见, 而不是只躺在 evidence 里没人读 (第二十五处
        # 结构性假绿: l2_verified 整包传到了这里, 却没有任何消费者).
        # 仅在 evidence 存在且至少一项未证实时追加; 不拒绝执行、不改
        # enforced、不把 L2 变绿 —— 只是如实标注作用域.
        ev = self.evidence or {}
        egress_unproven = ("egress_enforced" in ev and
                           ev.get("egress_enforced") is not True)
        l2_unproven = ("l2_verified" in ev and
                       ev.get("l2_verified") is not True)
        if egress_unproven or l2_unproven:
            notes = []
            if l2_unproven:
                notes.append(
                    "发布级 L2 内核门禁尚未验证 (L2_VERIFIED=False): "
                    "enforced 不等于 verifier/attach/E01-E26 通过")
            if egress_unproven:
                note = "域内出网路径未接线: enforced 不等于命令出网经过代理"
                if ev.get("egress_path_blockers"):
                    note += "; 阻断: " + ", ".join(
                        map(str, ev["egress_path_blockers"]))
                notes.append(note)
            parts.append("[nanogate] 域隔离已生效 (enforced=True), 但 " +
                         " | ".join(notes))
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
        # B2: 当前正在运行的出网代理 (执行期间非 None, 结束后停止并置空)
        self._last_proxy: Optional[EgressProxy] = None
        # v51: catalog 明确声明的 SandboxManager.last_credential_posture 真接线
        # 此前只在注释/测试里存在, 代码没写过 -> doctor/审计拿不到凭据姿态。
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

    def close(self) -> None:
        """停止仍在运行的出网代理 (幂等, 供长生命周期调用方清理)。

        正常情况下 :meth:`_execute_backend` 的 ``finally`` 已保证每次执行结束后
        立即停止代理; 本方法给外部兜底 —— 即使有异常路径绕过了 ``finally``,
        长生命周期进程也不会残留监听套接字与 daemon 线程。
        """
        ep = self._last_proxy
        if ep is None:
            return
        self._last_proxy = None
        try:
            ep.stop()
        except Exception as exc:
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))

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
        # 评估并写审计; 与 assess_tool 同口径 fail-closed (评估异常时拒绝执行)
        try:
            detected = _extract_domains(command)
            decision = evaluate_claim(claim, detected)
        except Exception as exc:  # noqa: BLE001
            log.debug("沙箱管理器操作异常(设计内降级): %s", _safe_exc(exc))
            from ..core.security_utils import safe_exception_text
            verdict.action = Action.DENY
            verdict.severity = "critical"
            verdict.reason = f"egress_allowlist fail-closed: {safe_exception_text(exc)}"
            self.last_allowlist = {
                "allowed": False, "reason": "evaluate_claim 异常, fail-closed",
                "claim": {"source": "none"}, "detected": [], "unmatched": [],
                "undetectable": False,
            }
            return verdict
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
        """执行入口: 先按进程级出网总闸收紧 verdict.network, 再进真实执行。

        v49 纵深防御: ``net_gate`` 在 socket 层是最终强制点, 但 ``verdict``
        的 network 位还会影响 ``plan_egress``、子进程 env、``_run_syscall``
        的 deny_network 参数与审计。Internet 出厂 OFF 时若 verdict 仍自报
        network=True, 这些下游会按"已允许联网"处理 —— 与「没开启就一定连
        不出去」的宣称不一致。这里在执行入口统一收紧(fail-closed: 读不到
        闸门姿态也按 OFF 处理), 再用 raw 方法做原样后端执行。
        """
        if bool(getattr(verdict, "network", False)):
            import copy as _copy
            enabled = False
            try:
                from .. import net_gate as _ng
                enabled = bool(_ng.is_enabled())
            except Exception as exc:  # noqa: BLE001
                log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
            if not enabled:
                verdict = _copy.copy(verdict)
                verdict.network = False
                self._last_internet_tighten = True
            else:
                self._last_internet_tighten = False
        result = self._execute_backend_raw(command, verdict, cwd, timeout)
        # 代理跑过之后才有真实 CONNECT / 明文 HTTP 流量, 刷新一次审计与
        # 凭据姿态, 让 doctor / 审计读到的是执行后的真值而非启动空表。
        try:
            ep = getattr(self, "_last_proxy", None)
            if ep is not None:
                self.last_proxy_audit = ep.audit()
                self.last_credential_posture = ep.credential_posture()
        except Exception as exc:  # noqa: BLE001
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
        try:
            self._emit_execution_audit(command, verdict, result)
        except Exception as exc:  # noqa: BLE001 - 审计绝不反噬主流程
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
        return result

    def _emit_execution_audit(self, command: str, verdict: Verdict,
                              result: SandboxExecResult) -> None:
        """执行面审计 (v49 补全): 裁决审计只记「要不要放」, 这里记「跑了什么/结果」。

        与 _emit_audit 同风格: 仅在挂了 auditor / bus 时才落, 无副作用默认;
        任何异常由调用方吞掉, 审计不反噬沙箱主流程。
        """
        if not (self._auditor is not None or self._bus is not None):
            return
        ctx = {"backend": getattr(result, "backend", ""),
               "returncode": getattr(result, "returncode", None),
               "enforced": getattr(result, "enforced", None),
               "terminal_refusal": getattr(result, "terminal_refusal", False),
               "network": getattr(verdict, "network", False),
               "internet_tightened": bool(getattr(self, "_last_internet_tighten", False))}
        try:
            if self._auditor is not None:
                self._auditor.record(
                    module="sandbox.execution", action="execute",
                    severity=getattr(verdict, "severity", "low"),
                    input_summary=(command or "")[:500],
                    reasons=[getattr(result, "error", "") or ""],
                    context=ctx,
                )
        except Exception as exc:  # noqa: BLE001
            log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))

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
        ep: Optional[EgressProxy] = None
        if plan.wants_proxy:
            ep = EgressProxy(plan.claim)
            ep.start()  # 启动本地回环代理线程 (daemon)
            env.update(ep.env_overrides)  # @property
            self._last_proxy = ep  # 供后续 stop / audit
            try:
                self.last_proxy_audit = ep.audit()
                self.last_credential_posture = ep.credential_posture()
            except Exception as exc:
                log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
                self.last_proxy_audit = []
                self.last_credential_posture = {}

        try:
            if backend in ("jobobject",) and os.name == "nt":
                return self._run_syscall(command, timeout, not verdict.network, cwd, backend,
                                         env=env)
            # F4: seatbelt(token-acl) 是强后端, core.sandbox_provider 里有真实的
            # OS 级隔离实现 (macOS sandbox-exec / Windows 受限令牌)。旧实现只路由
            # jobobject 与 landlock/docker, seatbelt/token-acl 直接掉进下面的 local
            # 裸跑分支 —— auto 探测到 seatbelt 后被宣称隔离、实际 enforced=False,
            # 是比"没有隔离"更危险的 fail-open。现在一律走强后端 provider。
            if backend in _PROVIDER_BACKENDS:
                return self._run_provider(backend, command, cwd, timeout, not verdict.network, verdict,
                                          env=env,
                                          allow_domain_degrade=(plan.mode == MODE_DEGRADED))
            # opt-in strongbox_on_local=True 时改走真子进程强隔离, 且强制失败即终态拒绝。
            if self._strongbox_enabled():
                return self._execute_strongbox(command, verdict, cwd, timeout, backend)
            # P0-90/97: 凡不是 local 的后端名, 走到这里说明没有任何 OS 级
            # 执行分支接住 (jobobject / _PROVIDER_BACKENDS / strongbox 都在
            # 上面已分派)。旧实现枚举 7 个名字, 大小写变体/下划线变体/
            # 未知名字全落 local 裸跑。闭合后一律 fail-closed 拒绝。
            if backend != "local":
                return SandboxExecResult(returncode=-1, backend=backend,
                                         enforced=False, terminal_refusal=True,
                                         error=f"后端 {backend} 无可用 OS 级执行分支, "
                                               "fail-closed 拒绝 (不回落裸跑)")
            # local / 其它: 裸跑(非 OS 级隔离), 交由上层 enforce 决定是否接受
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
        finally:
            # B2 资源泄漏修复: EgressProxy 起的是 daemon 线程 + serve_forever +
            # 监听套接字, 旧实现从不停止它 —— 每次带逐命令域名声明的执行都泄漏
            # 一个监听端口与线程, 进程内无限累积。这里在子进程执行结束后 (含
            # 超时 / 异常 / 提前返回) 一律 stop, 并在停止前把最终审计取回。
            if ep is not None:
                try:
                    self.last_proxy_audit = ep.audit()
                except Exception as exc:
                    log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
                try:
                    ep.stop()
                except Exception as exc:
                    log.debug("安全路径 fallback 降级: %s", _safe_exc(exc))
                if getattr(self, "_last_proxy", None) is ep:
                    self._last_proxy = None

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
    def _run_provider(backend: str, command: str, cwd: str, timeout: float,
                      block_net: bool, verdict: Verdict,
                      env: Optional[dict[str, str]] = None,
                      allow_domain_degrade: bool = False) -> SandboxExecResult:
        from ..core.security_utils import safe_exception_text
        try:
            from ..core.sandbox_provider import SandboxProvider, SandboxProfile
            provider = SandboxProvider.create(backend)
            claim = claim_from_verdict(verdict)
            # F4: SandboxProfile.allowed_domains 此前是**死字段** —— 没有任何
            # 强后端消费它 (OS 层后端无域名级过滤能力, 那是出网代理的职责)。
            # 真正逐命令域名声明 (source=tool_args) + 强后端时, 若未显式降级,
            # 强后端只能全开/全关网络, 无法证明"只连声明内主机" —— 必须
            # fail-closed: 强制断网, 拒绝一切出网, 而不是全开网络让它绕过
            # 文本层。MODE_DEGRADED (显式降级逃生口) 时放行并留痕。
            strict_domains = bool(claim.strict and claim.source == "tool_args"
                                  and not allow_domain_degrade)
            effective_net = verdict.network and not strict_domains
            profile = SandboxProfile(network=effective_net,
                                     max_memory_mb=verdict.memory_mb,
                                     allowed_domains=list(claim.required_domains))
            result = provider.run(["/bin/sh", "-c", command] if os.name != "nt" else ["cmd", "/c", command],
                                  workspace=cwd, profile=profile, timeout=timeout or 60.0,
                                  env=env)
            if strict_domains and verdict.network:
                # 如实标记: 本次"出网"被强后端断网, 而非被域名级过滤放行。
                note = ("逐命令域名声明在无域名级过滤的强后端下 fail-closed 断网 "
                        "(拒绝一切出网); 域名级过滤需出网代理")
                result.stderr = (result.stderr or "") + ("\n" if result.stderr else "") + note
            # P0-98: provider 自报 enforced=False (docker 未装 / seatbelt 仅
            # macOS / token-acl 无内核保证) 时不得把 rc=0 的裸跑结果当成功。
            # §5.5: 整包传递 provider evidence (含 egress_enforced /
            # egress_path_blockers), 失败分支也保留诊断, 不再丢弃.
            ev = dict(result.evidence or {})
            if not bool(result.enforced):
                return SandboxExecResult(returncode=-1, backend=backend,
                                         enforced=False, terminal_refusal=True,
                                         error=f"强后端 {backend} 未逐层证实内核强制层: "
                                               f"{str(result.error or '')[:200]}",
                                         evidence=ev)
            return SandboxExecResult(stdout=result.stdout, stderr=result.stderr,
                                     returncode=result.returncode,
                                     backend=backend, enforced=result.enforced,
                                     error=result.error, evidence=ev)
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
