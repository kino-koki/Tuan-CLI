"""E8: 安全相关配置的强校验 (schema + fail-closed 可观测性)。

为什么单独一个模块:
`config/validate.py` 只校验模型 / agent / context 等数值与枚举, 完全不覆盖
`sandbox` / `permissions` —— 而这两段恰恰决定「安全流水线是否生效」。
最危险的不是配错值, 是**静默配错**: `PermissionPolicy.match_rule()` 对非 dict
规则 / 未知 action 一律 `continue` 跳过, `sandbox.enabled=false` 直接短路整条
滤网 (见 tests/test_sandbox_system.py::test_disabled_shortcircuits)。写错一个键,
看起来规则还在, 实际已经不设防。

本模块把这类「静默失效」变成 `tuan config validate` 的显式错误, 并在
`tuan harden status` 里输出, 让降级项可见。校验只读配置、不联网、不打印密钥。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple
import logging
import os

log = logging.getLogger(__name__)

_BACKENDS = ("auto", "bwrap-hardened", "local", "docker", "landlock",
             "seatbelt", "jobobject", "token-acl",
             # 官方可选插件 tuan-nanogate: 未安装/能力自检不过时后端不可用,
             # 由 pick_backend 与 manager 的 fail-closed 路径处理 (不回落 local)。
             "nanogate")
_CODEX_FS_MODES = ("read-only", "workspace-write", "danger-full-access")
_CLAUDE_MODES = ("default", "acceptEdits", "plan", "bypassPermissions")
# 未知 syscall 名会被 names_to_numbers 静默过滤 —— 配错等于没配, 必须提前拦住
def _known_syscalls() -> set[str]:
    try:
        from ..core.os_guard import SYSCALL
        return set(SYSCALL)
    except Exception:  # noqa: BLE001 - 内核模块不可用时不阻断配置校验
        return set()
_THRESHOLDS = ("low", "medium", "high", "critical")
_ACTIONS = ("allow", "deny", "ask")
_RULE_KEYS = {"tool", "pattern", "action", "param", "value", "exclude"}
_RULE_STR_KEYS = ("tool", "pattern", "param", "value", "exclude")


def _bool_field(errors: list[str], section: str, val: Any, *,
                dangerous_when_false: str | None = None,
                dangerous_when_true: str | None = None) -> None:
    if val is None:
        return
    if not isinstance(val, bool):
        errors.append(f"类型错误: {section} 应为 bool, 实际为 {type(val).__name__}")
        return
    if dangerous_when_false and val is False:
        errors.append(f"安全降级: {section}=false ({dangerous_when_false})")
    if dangerous_when_true and val is True:
        errors.append(f"行为变更: {section}=true ({dangerous_when_true})")


def _str_list(errors: list[str], section: str, val: Any) -> None:
    if val is None:
        return
    if not isinstance(val, (list, tuple)):
        errors.append(f"类型错误: {section} 应为字符串列表, 实际为 {type(val).__name__}")
        return
    bad = [i for i, x in enumerate(val) if not isinstance(x, str)]
    if bad:
        errors.append(f"类型错误: {section} 含非字符串元素 (索引 {bad[:5]})")


def _validate_rules(errors: list[str], warnings: list[str], rules: Any) -> None:
    if rules is None:
        return
    if not isinstance(rules, (list, tuple)):
        errors.append(
            f"类型错误: permissions.rules 应为规则列表, 实际为 {type(rules).__name__} "
            f"(整表将被静默忽略)")
        return
    for i, rule in enumerate(rules):
        tag = f"permissions.rules[{i}]"
        if not isinstance(rule, dict):
            errors.append(f"{tag} 不是 dict, 该规则会被静默跳过")
            continue
        action = rule.get("action")
        if action is None:
            errors.append(f"{tag} 缺少 action, 该规则会被静默跳过")
        elif str(action).strip().lower() not in _ACTIONS:
            errors.append(
                f"{tag}.action={action!r} 非法 (应为 {_ACTIONS}), 该规则会被静默跳过")
        for key in _RULE_STR_KEYS:
            if key in rule and rule[key] is not None and not isinstance(rule[key], str):
                errors.append(f"{tag}.{key} 应为字符串, 实际为 {type(rule[key]).__name__}")
        unknown = set(rule) - _RULE_KEYS
        if unknown:
            warnings.append(
                f"{tag} 含未知键 {sorted(unknown)} —— 拼写错误会让规则不生效")
        pat = str(rule.get("pattern", "")).strip()
        if pat.startswith("!") and not pat[1:].strip():
            errors.append(f"{tag}.pattern='!' 空排除模式, 该规则语义异常")
        # deny 规则带 exclude 不生效 (见 PermissionPolicy.match_rule), 明确提示避免误解
        if "exclude" in rule and str(rule.get("action", "")).strip().lower() == "deny":
            warnings.append(
                f"{tag} 是 deny 规则, exclude 会被忽略 (fail-closed, 拒绝规则不允许被放宽)")


def _validate_kernel_guard(errors: list[str], warnings: list[str],
                           kg: Any) -> None:
    """L4 内核强制层: 把"静默配错"变成 config validate 的显式错误。"""
    if kg is None:
        return
    if not isinstance(kg, dict):
        errors.append(f"类型错误: sandbox.kernel_guard 应为配置字典, "
                      f"实际为 {type(kg).__name__} (整段将被忽略)")
        return
    _bool_field(errors, "sandbox.kernel_guard.enabled", kg.get("enabled"),
                dangerous_when_false="L4 内核强制滤网不装配, 只剩 L0-L3 文本/路由层")
    _bool_field(errors, "sandbox.kernel_guard.enforce_required",
                kg.get("enforce_required"),
                dangerous_when_false="内核能力不足时不再 fail-closed 拒绝")
    _bool_field(errors, "sandbox.kernel_guard.selftest", kg.get("selftest"),
                dangerous_when_false="逐层自检关闭, enforced 证据不再可靠")
    for key in ("deny_syscalls", "require_layers", "writable_paths",
                "blocked_paths"):
        _str_list(errors, f"sandbox.kernel_guard.{key}", kg.get(key))
    deny = kg.get("deny_syscalls")
    if isinstance(deny, (list, tuple)):
        known = _known_syscalls()
        if known:
            unknown = sorted({str(x) for x in deny
                              if isinstance(x, str) and x not in known})
            if unknown:
                errors.append(
                    f"非法枚举: sandbox.kernel_guard.deny_syscalls 含未知 syscall "
                    f"{unknown[:8]}, 会被 names_to_numbers 静默过滤 (配错等于没配)")
    # 管制目录不能作为额外可写路径 (执行层会拒绝, 提前报错更清楚)
    for p in (kg.get("writable_paths") or []):
        if not isinstance(p, str):
            continue
        from ..core.sandbox_provider import HardenedBwrapSandbox
        if HardenedBwrapSandbox._is_forbidden(os.path.realpath(os.path.expanduser(p))):
            errors.append(
                f"取值非法: sandbox.kernel_guard.writable_paths 含管制目录 {p!r}, "
                f"防线自身不可被策略放宽")


def _validate_fusion(errors: list[str], warnings: list[str], fu: Any) -> None:
    """L5 融合编译点: 双轴枚举 + 豁免审计要求 + 危险降级可见。"""
    if fu is None:
        return
    if not isinstance(fu, dict):
        errors.append(f"类型错误: sandbox.fusion 应为配置字典, "
                      f"实际为 {type(fu).__name__} (整段将被忽略)")
        return
    _bool_field(errors, "sandbox.fusion.enabled", fu.get("enabled"),
                dangerous_when_false="融合编译点关闭, bwrap-hardened 退回旧 provider 路径, 无双轴证据")
    for key in ("network", "selftest", "disable_sandbox", "strict_backend",
                "hide_host_secrets"):
        _bool_field(errors, f"sandbox.fusion.{key}", fu.get(key))
    for key, allowed in (("codex_mode", _CODEX_FS_MODES),
                         ("claude_permission_mode", _CLAUDE_MODES)):
        val = fu.get(key)
        if val is not None and (not isinstance(val, str) or val not in allowed):
            errors.append(
                f"非法枚举: sandbox.fusion.{key}={val!r} 不在 {allowed} 中")
    _str_list(errors, "sandbox.fusion.allowed_domains", fu.get("allowed_domains"))
    _str_list(errors, "sandbox.fusion.hidden_paths", fu.get("hidden_paths"))
    if fu.get("hide_host_secrets") is False:
        warnings.append(
            "安全降级: sandbox.fusion.hide_host_secrets=false 时只读根不挡读, "
            "沙箱内可枚举宿主 ~/.ssh / ~/.tuan 等敏感目录")
    if fu.get("strict_backend") is True:
        warnings.append(
            "行为变更: sandbox.fusion.strict_backend=true 时无逐层自检证据的强后端"
            " (docker/seatbelt/jobobject/landlock) 直接 fail-closed 拒绝")
    if fu.get("disable_sandbox") is True:
        reason = fu.get("disable_reason")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(
                "安全降级: sandbox.fusion.disable_sandbox=true 必须提供非空 "
                "disable_reason (审计要求), 否则运行时编译直接 fail-closed 拒绝")
        if fu.get("codex_mode") != "danger-full-access" \
                or fu.get("claude_permission_mode") != "bypassPermissions":
            errors.append(
                "安全降级: sandbox.fusion.disable_sandbox=true 要求 codex_mode="
                "danger-full-access 且 claude_permission_mode=bypassPermissions "
                "同时成立 (双轴都无限制才允许显式豁免)")
        else:
            warnings.append(
                "安全降级: sandbox.fusion.disable_sandbox=true, 执行域无内核强制; "
                "L0 硬红线仍生效但结果会如实 enforced=false")


def validate_security_config(config: Any) -> tuple[list[str], list[str]]:
    """校验 sandbox / permissions / 安全相关开关。

    返回 (errors, warnings)。**缺失字段不报错** —— 由 DEFAULT_CONFIG 兜底;
    只有显式写出且类型/取值非法、或显式关闭关键防线时才报。
    """
    errors: list[str] = []
    warnings: list[str] = []

    def get(key: str) -> Any:
        try:
            return config.get(key)
        except Exception as exc:  # noqa: BLE001
            log.debug("安全配置 schema 校验降级: %s", exc)
            return None

    sb = get("sandbox")
    if sb is not None and not isinstance(sb, dict):
        errors.append(f"类型错误: sandbox 应为配置字典, 实际为 {type(sb).__name__}")
        sb = None
    if isinstance(sb, dict):
        _bool_field(errors, "sandbox.enabled", sb.get("enabled"),
                    dangerous_when_false="4 层沙箱滤网整体短路, 所有工具裸执行")
        _bool_field(errors, "sandbox.enforce_required", sb.get("enforce_required"),
                    dangerous_when_false="无强隔离后端时静默降级为裸执行")
        _bool_field(errors, "sandbox.deny_unknown_shell", sb.get("deny_unknown_shell"))
        backend = sb.get("backend")
        if backend is not None and (not isinstance(backend, str) or backend not in _BACKENDS):
            errors.append(f"非法枚举: sandbox.backend={backend!r} 不在 {_BACKENDS} 中")
        _str_list(errors, "sandbox.allowed_domains", sb.get("allowed_domains"))
        res = sb.get("resource")
        if res is not None and not isinstance(res, dict):
            errors.append(f"类型错误: sandbox.resource 应为配置字典, 实际为 {type(res).__name__}")
            res = None
        if isinstance(res, dict):
            _bool_field(errors, "sandbox.resource.deny_network_by_default",
                        res.get("deny_network_by_default"))
            if res.get("deny_network_by_default") is False:
                warnings.append(
                    "sandbox.resource.deny_network_by_default=false (显式降级为默认允许出网, "
                    "出厂默认为 true; 见 SECURITY_BASELINE.md §3.2)")
            for key in ("max_memory_mb", "max_timeout"):
                val = res.get(key)
                if val is None:
                    continue
                if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                    errors.append(f"取值非法: sandbox.resource.{key}={val!r} 应为 >=0 的整数")
            # E3: Job Object 配额。写错范围时执行层会抛 ValueError 并降级为裸跑,
            # 必须在配置校验阶段就拦住, 否则运行时才发现"隔离没生效"。
            for key, lo, hi in (("cpu_rate_pct", 1, 100),
                                ("active_process_limit", 1, 1024)):
                val = res.get(key)
                if val is None:
                    continue
                if not isinstance(val, int) or isinstance(val, bool) or not (lo <= val <= hi):
                    errors.append(
                        f"取值非法: sandbox.resource.{key}={val!r} 应在 {lo}..{hi} 之间")
            kt = res.get("kill_timeout_seconds")
            if kt is not None:
                if not isinstance(kt, (int, float)) or isinstance(kt, bool) \
                        or not (0.5 <= kt <= 60.0):
                    errors.append(
                        f"取值非法: sandbox.resource.kill_timeout_seconds={kt!r} 应在 0.5..60 之间")
            if res.get("max_memory_mb") not in (None, 0):
                mm = res["max_memory_mb"]
                if isinstance(mm, int) and not isinstance(mm, bool) and not (16 <= mm <= 65536):
                    errors.append(
                        f"取值非法: sandbox.resource.max_memory_mb={mm} 应在 16..65536 (或 0=不限)")
            thr = res.get("isolate_copy_threshold")
            if thr is not None and thr not in _THRESHOLDS:
                errors.append(
                    f"非法枚举: sandbox.resource.isolate_copy_threshold={thr!r} "
                    f"不在 {_THRESHOLDS} 中")
            # B2: 出网边界开关
            _bool_field(errors, "sandbox.resource.egress_credential_masking",
                        res.get("egress_credential_masking"),
                        dangerous_when_false="子进程可继承父进程敏感环境变量")
            _bool_field(errors, "sandbox.resource.egress_block_local_when_denied",
                        res.get("egress_block_local_when_denied"),
                        dangerous_when_false="local 后端禁网裁决被显式放行 (安全降级)")
            _bool_field(errors, "sandbox.resource.egress_proxy_enabled",
                        res.get("egress_proxy_enabled"))
            if res.get("egress_proxy_enabled") is True:
                warnings.append(
                    "行为变更: sandbox.resource.egress_proxy_enabled=True 时所有子进程网络出口改经本地代理"
                    " (改变子进程网络拓扑)")
            sb_net = res.get("network")
            _bool_field(errors, "sandbox.network.strict",
                        sb_net.get("strict") if isinstance(sb_net, dict) else None)
            if isinstance(sb_net, dict) and sb_net.get("strict") is True:
                warnings.append(
                    "行为变更: sandbox.network.strict=True 时未命中白名单的命令将被拒")
            # B2: 强后端 strict claim 失败策略枚举
            _STRONG_POLICIES = ("deny", "metadata_only")
            scp = res.get("strict_claim_strong_backend")
            if scp is not None:
                if not isinstance(scp, str) or scp not in _STRONG_POLICIES:
                    errors.append(
                        f"非法枚举: sandbox.resource.strict_claim_strong_backend={scp!r} "
                        f"不在 {_STRONG_POLICIES} 中")
                elif scp == "metadata_only":
                    warnings.append(
                        "安全降级: sandbox.resource.strict_claim_strong_backend="
                        "metadata_only 时强后端下的逐命令域名声明仅作元数据, 不真正拦截")
        # L4 / L5: 内核强制层与融合编译点的"静默配错"也必须在 validate 阶段可见。
        # 复用已取出的 sb dict, 保证 Config 对象与普通 dict 调用方行为一致。
        if isinstance(sb, dict):
            _validate_kernel_guard(errors, warnings, sb.get("kernel_guard"))
            _validate_fusion(errors, warnings, sb.get("fusion"))

    _validate_rules(errors, warnings, get("permissions.rules"))
    _str_list(errors, "permissions.shell.deny_patterns", get("permissions.shell.deny_patterns"))
    _str_list(errors, "permissions.network.allow_domains",
              get("permissions.network.allow_domains"))
    _str_list(errors, "mode.yolo_require_confirm", get("mode.yolo_require_confirm"))

    # B2: 写路径硬边界 — 严格 bool; 开启时警告「拒绝, 提示仅读」
    FLAG_WB = "permissions.blockWritesOutsideWorkingDirectories"
    wb = get(FLAG_WB)
    if wb is not None and not isinstance(wb, bool):
        errors.append(f"类型错误: {FLAG_WB} 应为 bool, 实际为 {type(wb).__name__}")
    elif wb is True:
        warnings.append(
            "行为变更: permissions.blockWritesOutsideWorkingDirectories=True 时"
            "write/edit/delete/move 一律拒绝越出工作区 + extra_dirs 的目标, "
            "提示仅读上下文不能写 (需 /add-dir 显式可写授权)")

    # B2: denyInsteadOfPrompting — 无人值守时拒绝并继续 turn
    # 严格类型：非 bool 一律报错，未知 scope 报非法枚举。
    _VALID_SCOPES = ("no_confirm_channel", "all_confirmations")
    dip = get("permissions.denyInsteadOfPrompting")
    if dip is not None:
        if not isinstance(dip, bool):
            errors.append(f"类型错误: permissions.denyInsteadOfPrompting 应为 bool, 实际为 {type(dip).__name__}")
        elif dip is True:
            warnings.append(
                "行为变更: permissions.denyInsteadOfPrompting=True 时无人值守会拒绝需确认的调用"
                "并继续 turn (不再挂起等待)")
    scope = get("permissions.denyInsteadOfPromptingScope")
    if scope is not None:
        if not isinstance(scope, str) or scope not in _VALID_SCOPES:
            errors.append(
                f"非法枚举: permissions.denyInsteadOfPromptingScope={scope!r} "
                f"不在 {_VALID_SCOPES} 中")

    net = get("security.network")
    if net is not None and not isinstance(net, dict):
        errors.append(f"类型错误: security.network 应为配置字典, 实际为 {type(net).__name__}")

    # E1: 显式关闭 MCP 信任分级是重大降级, 必须可见 (不是静默的逃生口)。
    mcp = get("mcp")
    if mcp is not None and not isinstance(mcp, dict):
        errors.append(f"类型错误: mcp 应为配置字典, 实际为 {type(mcp).__name__}")
        mcp = None
    if isinstance(mcp, dict):
        pol = mcp.get("policy")
        if pol is not None and not isinstance(pol, dict):
            errors.append(f"类型错误: mcp.policy 应为配置字典, 实际为 {type(pol).__name__}")
            pol = None
        if isinstance(pol, dict):
            _bool_field(errors, "mcp.policy.enabled", pol.get("enabled"),
                        dangerous_when_false="MCP 信任分级整体关闭, 未登记 server 将由外层一刀切放行")

    # B3: hooks 配置验证 (fail-closed 策略)
    hooks = get("hooks")
    if hooks is not None:
        if not isinstance(hooks, dict):
            errors.append(f"类型错误: hooks 应为配置字典, 实际为 {type(hooks).__name__}")
        else:
            # 全局 on_failure 策略
            of = hooks.get("on_failure")
            if of is not None:
                if not isinstance(of, str) or of.strip().lower() not in ("block", "ask", "allow"):
                    errors.append(
                        f"非法枚举: hooks.on_failure={of!r} 不在 ('block', 'ask', 'allow') 中")
                elif of.strip().lower() == "allow":
                    warnings.append(
                        "安全降级: hooks.on_failure=allow 时 hook 执行失败不阻断 (fail-open)")
            # per-hook on_failure 验证
            _VALID_HOOK_EVENTS = (
                "PreToolUse", "PostToolUse", "UserPromptSubmit", "Stop",
                "SubagentStop", "PreCompact", "SessionStart", "SessionEnd",
                "PermissionRequest", "Notification", "DirectoryAdded",
                "ConfigChange", "WorktreeCreate", "Elicitation",
                "ElicitationResult",
            )
            for event, hooks_list in hooks.items():
                if event in ("enabled", "default_timeout", "allow_blocking",
                             "allow_edit_args", "audit_log", "on_failure"):
                    continue
                if event not in _VALID_HOOK_EVENTS:
                    warnings.append(f"未知的 hook 事件名: {event!r}")
                    continue
                if not isinstance(hooks_list, (list, tuple)):
                    continue
                for i, item in enumerate(hooks_list):
                    if not isinstance(item, dict):
                        continue
                    per_of = item.get("on_failure")
                    if per_of is not None and (
                            not isinstance(per_of, str)
                            or per_of.strip().lower() not in ("block", "ask", "allow")):
                        errors.append(
                            f"非法枚举: hooks.{event}[{i}].on_failure={per_of!r} "
                            f"不在 ('block', 'ask', 'allow') 中")

    return errors, warnings
