"""Shell 工具插件: 在工作区执行终端命令 (危险操作, 默认需用户确认)。

世界级差异化: 命令执行前先经「最小影响半径」安全护栏 (safety 引擎) 做静态评分。
    - critical 级: 默认硬拦截, 除非 YOLO 且不在红线名单 (绝不自动执行 rm -rf / force push 等)
    - high / medium 级: 在确认提示中展示安全替代建议, 由用户决策
    - none / low: 正常放行
护栏引擎不可用时普通命令安全降级放行, 但 YOLO 红线判定本地兜底, 依然拦截致命命令。

安全架构 (v2.0):
    - 黑名单 (always block): is_hard_redline 命中的文件系统/OS 级毁灭操作无论如何都不执行
      (含 YOLO 模式); SQL 破坏性操作归为「可确认关键级」, 走极端 5 次确认
    - 白名单 (Trae 模式): CLI 手动维护, 命中自动执行, 但白名单永远低于黑名单
    - 多阶段确认: 极高风险命令弹5次警告 (不同位置按键), 高风险弹3次
    - 白名单优先级永远低于黑名单: 即使在白名单中, 命中红线仍拦截
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, cast

from ..core.proc import normalize_shell_command
from ..core.security_utils import safe_exception_text

from ..core.kernel import Kernel, Plugin
from ..core.whitelist import WhitelistManager, get_warning_level, MultiStageConfirm
from ..core.background_shell import (
    is_bg_command, run_in_background, strip_bg_prefix, get_manager,
)
from ..ext.safety_engine import is_redline as _engine_is_redline
from ..ext.safety_engine import is_benign_dev_command
from ..ext.ast_scan import scan_shell_command as _ast_scan_command
from ..ext.script_isolation import check_script_isolation as _check_script_isolation
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

MAX_OUTPUT = 20000

# 字面量兜底 (展示用/兼容旧引用); 判定逻辑以 ext/safety_engine.is_redline 为单一来源。
# 即使 YOLO 模式也绝不自动执行的致命操作红线 (与 safety 引擎的 critical 规则对齐)。
# 注: SQL 破坏性操作 (drop table / drop database) 已移出硬红线, 改走「可确认关键级」,
# 因此此处不再列出 (避免与 step3/step4 的极端确认流程冲突)。
YOLO_REDLINE = (
    "rm -rf", "rm -fr", "del /s /q", "rmdir /s", "format ", "sudo rm",
    "push --force", "push -f", "fork bomb",
    ":(){",
)


def is_redline(command: str) -> bool:
    """致命操作红线: 引擎 token 化判定 (单一来源) + 字面量兜底。

    覆盖 rm -rf / rm -r -f / --recursive --force / git push -f / del /s 等变体。
    """
    c = command.lower()
    if any(tok in c for tok in YOLO_REDLINE):
        return True
    try:
        return _engine_is_redline(c)
    except Exception as exc:  # noqa: BLE001
        log.debug("redline 引擎判定异常, 回退字面量: %s", exc)
        return False


def _strict_shell_enabled(yolo: bool = False) -> bool:
    """模型无关的严格模式开关。

    弱模型(3B+)判断不可靠, 不能由它决定一条"没见过但危险"的命令是否执行;
    严格模式把非良性命令强制交给人工确认。

    与 YOLO 的关系 (重要):
    严格模式是「standard 模式没有授权」时的兜底, 而 yolo 的语义恰恰是「用户已
    预先授权自动批准」。二者不能同时生效, 否则 --yolo 名存实亡 —— 每条非良性
    命令都弹窗, 用户开了 yolo 还要一个个敲 y。因此:

    - 显式设置了 TUAN_STRICT_SHELL 环境变量 → 无条件尊重用户显式意图;
    - 未显式设置时: standard 开启 (保守默认), yolo 关闭。

    yolo 下安全并不依赖严格兜底, 而是由三层硬保障托底:
      1) 致命红线 —— 任何模式都**不自动执行**; 但有确认通道时会把决定权交回
         人 (YOLO 也不例外), 只有无确认通道才 fail-closed;
      2) 极高危 (warning>=5) —— 同样要求 5 次人工确认, YOLO 不豁免;
      3) 沙箱隔离 —— 命令在受限环境内执行, 逃逸面已被收敛。
    即"给 yolo 适当的权力"(不拿琐碎确认打断), 而非"对真正危险的也不告知"。
    """
    raw = os.environ.get("TUAN_STRICT_SHELL")
    if raw is not None and raw.strip():
        # 用户显式设置: 无条件尊重 (yolo 也不例外)
        return raw.strip().lower() not in ("0", "false", "off", "no")
    return not yolo


# Plan 模式下的写操作特征: 命中任一即视为修改类命令, 只读模式拦截
_WRITE_MARKERS = (
    ">", ">>", "| tee", "sed -i", "rm ", "mv ", "cp ", "mkdir", "touch ", "chmod", "chown",
    "git add", "git commit", "git push", "git reset", "git checkout", "git clean",
    "git stash", "git merge", "git rebase", "git tag", "git branch -d", "git branch -D",
    "npm install", "npm i ", "npm run build", "pip install", "pip uninstall",
    "pipenv install", "poetry add", "poetry install", "cargo build", "cargo install",
    "go build", "go install", "go mod", "make ", "cmake", "docker build", "docker run",
    "docker compose", "kubectl apply", "terraform apply", "python -m pytest --cov",
    "pytest --cov", "coverage run", "black ", "isort ", "ruff --fix", "yarn add",
    "pnpm add", "bun add", "conda install", "apt install", "apt-get install",
    "brew install", "brew uninstall", "dd ", "mkfs", "fdisk", "kill ", "pkill",
    "taskkill", "del ", "erase ", "-delete", "ren ", "copy ", "xcopy", "robocopy", "move ",
    "curl -o", "wget -O", "wget -o", "tar -x", "unzip", "git init", "git clone",
    "git config", "git remote", "git fetch", "git pull",
)


def _is_readonly_command(command: str) -> bool:
    """判断命令是否只读 (Plan 模式放行)。

    fail-closed 语义: 写特征命中 → 拒绝; 只读前缀命中 → 放行;
    无法识别的命令一律视为修改类 (保守拒绝), 宁可多拦不误放。
    """
    c = command.strip().lower()
    if not c:
        return True
    if any(marker in c for marker in _WRITE_MARKERS):
        return False
    first = c.split("|")[0].strip()
    readonly_prefixes = ("ls", "cat", "head", "tail", "grep", "find", "echo",
                         "pwd", "whoami", "date", "which", "where", "type",
                         "git status", "git diff", "git log", "git show",
                         "git branch", "git remote -v", "python -c", "python -m py_compile")
    return any(first.startswith(p) for p in readonly_prefixes)


def _risk_to_advice(reasons: list, previews: list) -> str:
    parts = []
    if reasons:
        parts.append("命中风险: " + "; ".join(reasons[:3]))
    if previews:
        parts.append("安全替代: " + " | ".join(previews[:2]))
    return "  ".join(parts)


# TOCTOU 修复: 脚本文件内容安全检测
def _strip_quotes(p: str) -> str:
    """去掉路径两端成对引号 (单/双), 引号内可能含空格。"""
    if len(p) >= 2 and p[0] == p[-1] and p[0] in "'\"":
        return p[1:-1]
    return p


# 支持带空格路径: 匹配单引号路径 / 双引号路径 / 非空白序列
_SCRIPT_PATH_PATTERN = r'("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|\S+)'
_SCRIPT_FLAGS_RE = re.compile(
    r'\b(?:powershell|pwsh)\b.*?-(?:File|f|Command|c)\s+' + _SCRIPT_PATH_PATTERN, re.IGNORECASE
)
_CMD_C_SCRIPT_RE = re.compile(
    r'\bcmd\b.*/\s*c\s+' + _SCRIPT_PATH_PATTERN, re.IGNORECASE
)
_SH_SCRIPT_RE = re.compile(
    r'\b(?:bash|sh|zsh|ksh)\b\s+' + _SCRIPT_PATH_PATTERN, re.IGNORECASE
)


def _check_script_content(command: str, workspace: str) -> str | None:
    """TOCTOU 修复: 检查通过 -File/-f 等方式执行的脚本文件内容。"""
    for regex in (_SCRIPT_FLAGS_RE, _CMD_C_SCRIPT_RE, _SH_SCRIPT_RE):
        m = regex.search(command)
        if not m:
            continue
        script_path = _strip_quotes(m.group(1))
        candidates = [
            script_path,
            os.path.join(workspace, script_path),
        ]
        # 未加引号且含空格的路径会在空格处被 \S+ 截断 (如 C:\Program Files\x.ps1)。
        # 用「命令余下片段」补齐被截断路径, 逐段回填取「能解析到真实文件」的最长路径;
        # 仅当确实存在该文件才继续, 不会误伤普通文本。
        rest = command[m.end(1):].strip()
        if rest and '"' not in m.group(1) and "'" not in m.group(1):
            pieces = (script_path + " " + rest).split()
            for i in range(1, len(pieces) + 1):
                piece = ' '.join(pieces[:i])
                for base in (piece, os.path.join(workspace, piece)):
                    try:
                        rp = os.path.realpath(base)
                        if os.path.isfile(rp):
                            candidates.append(rp)
                    except (OSError, PermissionError):
                        continue
        for path in candidates:
            try:
                real_path = os.path.realpath(path)
                if os.path.isfile(real_path):
                    with open(real_path, 'r', errors='replace') as f:
                        content = f.read(8192)
                    # 分块判红线: 单次喂给引擎的文本必须短于 2048 超长哨兵,
                    # 否则任何 >2048 字节的良性脚本都会被整块误杀且白名单救不了。
                    # 重叠窗口 (审计 P0-18): 相邻片重叠 300 字符, 保证跨 1200
                    # 边界的危险模式至少完整落在某一片内; 定长片不重叠时,
                    # 用注释填充把 `rm -rf /` 顶到边界上即可整条绕过。
                    _WINDOW, _STEP = 1200, 900
                    chunks = ([content[i:i + _WINDOW]
                               for i in range(0, len(content), _STEP)]
                              if content else [])
                    for part in chunks:
                        if part and _engine_is_redline(part):
                            return (
                                f"[TOCTOU 安全拦截] 脚本文件 {script_path} 的内容包含致命操作:\n"
                                f"文件内容 (前 200 字符): {part[:200]}\n"
                                f"该脚本通过命令执行: {command}"
                            )
            except (OSError, PermissionError):
                continue
    return None


# ============================================================
# 安全架构 v2.0: 黑名单 + 白名单 + 多阶段确认
# ============================================================

# 线程安全的单例白名单管理器
_whitelist_manager: WhitelistManager | None = None
_whitelist_lock = threading.Lock()


def _get_whitelist_manager(home: Any = None) -> WhitelistManager:
    """获取全局白名单管理器单例。"""
    global _whitelist_manager
    with _whitelist_lock:
        if _whitelist_manager is None:
            _whitelist_manager = WhitelistManager(home)
        return _whitelist_manager


# 全局多阶段确认管理器
_confirmer: MultiStageConfirm | None = None
_confirmer_lock = threading.Lock()


def _get_confirmer() -> MultiStageConfirm:
    """获取全局多阶段确认管理器单例。"""
    global _confirmer
    with _confirmer_lock:
        if _confirmer is None:
            _confirmer = MultiStageConfirm()
        return _confirmer


def _ask_confirm(confirm_fn: Any, warning: str) -> tuple[bool, bool]:
    """安全调用一次确认通道。

    返回 (用户是否同意, 确认通道是否故障)。通道异常时按 fail-closed 语义
    返回 (False, True), 由调用方决定拒绝文案; 异常本身在此记录留痕。
    """
    try:
        return bool(confirm_fn(warning)), False
    except Exception as exc:  # noqa: BLE001 - 确认通道故障 ≠ 安全, 一律视为未同意
        log.error("确认通道异常, 按 fail-closed 处理: %s", exc)
        return False, True


# 阶段裁决哨兵: 「直接放行, 跳过剩余阶段」。与 None (无意见, 继续下一阶段) 区分。
_ALLOW: Any = object()

# 阶段函数共享状态: 在阶段之间传递派生数据 (如 gate_verdict 的确认要求、
# safety_check 的判定结果), 避免阶段函数互相依赖或污染 ctx。
GuardState = dict[str, Any]


def _emit_guard_security_event(command: str, event_type: str, payload: dict) -> None:
    """安全事件总线: 记录本次安全决策 (审计失败不阻断裁决, 但落日志留痕)。"""
    try:
        from ..core.security_bus import SecurityEvent, get_security_bus
        bus = get_security_bus()
        bus.emit(SecurityEvent(
            event_type=event_type,
            timestamp=time.time(),
            payload={"command": command[:300], **payload},
            source="shell_guard",
            severity=payload.get("severity", "info"),
        ))
    except Exception as exc:  # noqa: BLE001
        # 审计失败不应阻断命令裁决, 但绝不能无声: 落日志留痕
        log.warning("安全审计事件落盘失败 (event=%s): %s", event_type, exc)


def _guard_trust(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 0: 工作区信任级别 (fail-closed, 仅当 ctx 提供 trust_level 时生效)。

    已有工作区信任系统长期未被执行路径 consult, 此处补齐门禁:
      untrusted -> 直接拒绝 shell; unknown -> 必须确认; limited -> 非良性命令确认。
    """
    trust_level = getattr(ctx, "workspace_trust_level", None)
    if trust_level is None:
        return None
    try:
        from ..core.workspace_trust import consult_for_shell
        taction, treason = consult_for_shell(trust_level, command)
    except Exception as exc:  # noqa: BLE001
        taction, treason = "deny", (f"信任级别裁决异常, 保守拒绝: "
                                    f"{safe_exception_text(exc)}")
    if taction == "deny":
        ctx.safety_severity = "high"
        return f"[已拦截] {treason}: {command}"
    if taction == "confirm":
        confirm_fn = getattr(ctx, "confirm", None)
        if confirm_fn is None:
            return f"[已拦截] 无确认通道, {trust_level} 工作区禁止执行: {command}"
        agreed, channel_error = _ask_confirm(
            confirm_fn, f"⚠️ {treason}: {command}\n确认执行?")
        if channel_error:
            return f"[已拦截] 确认通道异常, {trust_level} 工作区禁止执行: {command}"
        if not agreed:
            return f"[已拦截] 用户拒绝在 {trust_level} 工作区执行: {command}"
    return None


def _guard_script_content(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """TOCTOU 修复: 检查脚本文件内容 (在命令级红线检测之前)。"""
    workspace = getattr(ctx, 'workspace', '') or ''
    return _check_script_content(command, workspace)


def _guard_ast_scan(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 0.5: Python AST 静态扫描 (检测 subprocess/os.system/eval/socket 等)。

    在正则红线检测之前, 对 Python 脚本做 AST 级精确分析, 补全正则无法区分的场景
    (如 os.path.join 不误判, os.system("rm -rf /") 精确识别)。
    """
    workspace = getattr(ctx, 'workspace', '') or ''
    ast_result = _ast_scan_command(command, workspace)
    if ast_result is None or not ast_result.findings:
        return None
    if ast_result.blocked:
        # critical: 硬拦截, 但允许用户人工放行 (与 hard_redline 一致)
        summary = ast_result.summary()
        ctx.safety_severity = "critical"
        suffix = "" if ctx.confirm is not None else "\n(当前无确认通道, 无法请求人工放行)"
        # YOLO 也要问: critical 意味着脚本里有 os.system("rm -rf /") 这类调用,
        # 「自动批准」不等于「剥夺人的知情权」。与硬红线同口径。
        if ctx.confirm is not None:
            warning = (
                f"⚠️ Python AST 扫描检测到致命危险调用:\n{command}\n{summary}\n"
                "安全引擎建议不要执行。确认要人工放行吗? (仅本次生效)"
            )
            try:
                if ctx.confirm(warning):
                    return _ALLOW
            except Exception as exc:  # noqa: BLE001
                log.debug("AST critical 人工放行确认异常, 维持拦截: %s", exc)
        return f"[已拦截] Python AST 扫描检测到致命危险调用:\n{command}\n{summary}{suffix}"

    if ast_result.needs_confirmation and ctx.confirm is not None:
        # high: 需确认
        summary = ast_result.summary()
        ctx.safety_severity = "high"
        warning = (
            f"⚠️ Python AST 扫描检测到高风险调用:\n{command}\n{summary}\n"
            "确认要执行吗? (仅本次生效)"
        )
        agreed, channel_error = _ask_confirm(ctx.confirm, warning)
        if channel_error:
            return f"[已拦截] 确认通道异常, 安全降级拒绝: {command}"
        if not agreed:
            return f"[已拦截] 用户拒绝 AST 高风险操作: {command}"
    elif ast_result.needs_confirmation:
        # 无确认通道: fail-closed
        summary = ast_result.summary()
        ctx.safety_severity = "high"
        return f"[已拦截] Python AST 扫描检测到高风险调用 (无确认通道):\n{command}\n{summary}"
    return None


def _guard_script_isolation(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 0.6: 脚本隔离优先 (模型写入的脚本默认进沙箱)。

    对脚本文件执行命令, 若 AST 扫描发现 high 级调用, 强制隔离执行 (非仅确认)。
    设置 ctx._sandbox_verdict, 由后续 _route_sandbox_isolation() 消费。
    """
    isolation = _check_script_isolation(command, ctx)
    if isolation is None:
        return None
    try:
        from ..sandbox.verdict import Action, Verdict
        from ..sandbox.manager import SandboxManager
        manager = SandboxManager.from_kernel(getattr(ctx, "kernel", None)) \
            if getattr(ctx, "kernel", None) is not None else SandboxManager()
        # 获取可用后端
        from ..sandbox.backends import pick_backend
        backend_name, backend_available = pick_backend(manager.policy.get("backend", "auto"))
        verdict = Verdict(
            action=Action.ISOLATE,
            layer="script_isolation",
            reason=f"模型脚本隔离执行: {isolation['summary']}",
            severity="high",
            isolate=True,
            backend=backend_name,
            enforced=backend_available,
            backend_available=backend_available,
        )
        setattr(ctx, "_sandbox_verdict", verdict)
    except Exception as exc:  # noqa: BLE001
        log.debug("脚本隔离裁决设置异常 (非致命, 回落本地执行): %s", exc)
    return None


def _guard_network(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """网络出口门控: 网络命令需经 NetworkGuard 评估 (数据外泄/远程执行检测)。"""
    try:
        from ..core.network_guard import get_network_guard
        net_guard = get_network_guard()
        net_decision = net_guard.check(command)
        if net_decision.action == "deny":
            reasons_str = "; ".join(net_decision.reasons[:5])
            ctx.safety_severity = net_decision.risk_level
            return (
                f"[已拦截] 网络出口门控: {command}\n"
                f"原因: {reasons_str}\n"
                f"检测到的域名: {', '.join(net_decision.detected_domains) or '(无)'}"
            )
        if net_decision.action == "confirm" and ctx.confirm is not None:
            reasons_str = "; ".join(net_decision.reasons[:3])
            warning = (
                f"⚠️ 网络出口门控检测到中风险操作:\n{command}\n"
                f"原因: {reasons_str}\n"
                f"检测到的域名: {', '.join(net_decision.detected_domains) or '(无)'}\n"
                "确认要执行网络操作吗? (仅本次生效)"
            )
            agreed, channel_error = _ask_confirm(ctx.confirm, warning)
            if channel_error:
                # fail-closed: 确认通道故障 ≠ 安全, 拒绝网络操作
                return f"[已拦截] 网络确认通道异常, 安全降级拒绝: {command}"
            if not agreed:
                return f"[已拦截] 用户拒绝网络操作: {command}"
    except Exception as exc:  # noqa: BLE001
        # fail-closed: 网络门控不可用时, 涉及网络的命令必须被拒绝,
        # 而非静默放行 (否则被禁用的门控形同虚设)。
        log.error("网络门控异常, fail-closed 拒绝: %s", exc)
        return f"[已拦截] 网络出口门控不可用, 安全降级拒绝: {command}"
    return None

def _guard_redline(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 1: 硬红线 (最高优先级, 永远拦截, 含 YOLO 模式)。

    使用 is_hard_redline: 仅文件系统/OS 级毁灭操作永不自动执行;
    SQL 破坏性操作 (DROP/DELETE/TRUNCATE) 不在此列, 走 step3/step4 的极端确认流程。
    """
    from ..core.command_risk import is_benign_env_prefix
    if is_benign_env_prefix(command):
        # 归档 anomalies 已记录的良性 env 前缀误杀; 阶段 0.05 已跑全套 deny 判据。
        return None
    from ..ext.security_gate import SecurityGate
    gate_verdict = SecurityGate(
        yolo=bool(getattr(ctx, "yolo", False)),
    ).decide_shell(command, confirmable_redline=True)
    if not gate_verdict.blocks():
        state["gate_requires_confirmation"] = gate_verdict.needs_confirm()
        return None
    if not any("致命红线" in reason for reason in gate_verdict.reasons):
        ctx.safety_severity = gate_verdict.severity
        _emit_guard_security_event(command, "security.command.blocked", {
            "reason": "; ".join(gate_verdict.reasons) or "security_gate_denied",
            "severity": gate_verdict.severity,
        })
        return f"[已拦截] 安全闸门拒绝执行: {command}\n原因: " + "; ".join(
            gate_verdict.reasons
        )
    reasons: list[str] = []
    previews: list[str] = []
    svc = ctx.kernel.get("safety_check") if ctx.kernel else None
    if svc is not None:
        try:
            verdict = svc.check(ctx, command)
            reasons = verdict.get("reasons") or []
            previews = verdict.get("safe_preview") or []
        except Exception as exc:  # noqa: BLE001
            log.debug("safety_check 调用失败 (红线拦截不受影响): %s", exc)
    advice = _risk_to_advice(reasons, previews)
    ctx.safety_severity = "critical"
    # 「不自动执行」≠「不告诉人」。
    # 红线命令在任何模式下都**不得自动执行**, 但只要有确认通道, 就必须把决定权
    # 交回给人 —— 此前这里直接 return 掉, 用户连"我确认要执行"都说不出口,
    # 于是表现为「开了 yolo 也被拦、而且没有任何选择」。安全性质不变:
    # 无人确认时一律拒绝; YOLO 也不会让它自动跑。
    if ctx.confirm is not None:
        warning = (
            "⚠️ 命中致命操作红线, 自动执行已被禁止。\n"
            f"{command}\n{advice}\n"
            "若确需执行 (确认文件系统/OS 已妥善备份), 可人工放行本次操作。"
        )
        try:
            if ctx.confirm(warning):
                _emit_guard_security_event(command, "security.command.blocked", {
                    "reason": "hard_redline_released_by_human",
                    "severity": "critical",
                })
                return _ALLOW
        except Exception as exc:  # noqa: BLE001 - 确认异常维持拦截 (fail-closed)
            log.debug("硬红线人工放行确认异常, 维持拦截: %s", exc)
        _emit_guard_security_event(command, "security.command.blocked", {"reason": "hard_redline", "severity": "critical"})
        return f"[已拦截] 用户未放行致命操作红线命令: {command}\n{advice}"
    # 无确认通道 (headless / 无人值守): fail-closed, 且明确告知原因
    _emit_guard_security_event(command, "security.command.blocked", {"reason": "hard_redline", "severity": "critical"})
    return (f"[已拦截] 命中致命操作红线, 任何模式下都不会自动执行: {command}\n"
            + advice + "\n(当前无确认通道, 无法请求人工放行)")


def _guard_disallowed(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 1.5: 会话级 disallowedTools (--disallowed-tools)。

    优先级高于白名单: 用户显式禁用的命令, 即便在白名单/YOLO 下也不放行。
    """
    _session_denied = getattr(ctx, "denied_tools", None)
    if _session_denied is not None \
            and getattr(_session_denied, "denies_bash", None) is not None \
            and _session_denied.denies_bash(command):
        _emit_guard_security_event(command, "security.command.blocked", {
            "reason": "disallowed_tools", "severity": "high"})
        return f"[已禁用] 命中本会话 disallowedTools, 不会执行: {command}\n" \
               f"作用域: {_session_denied.scopes_text()}"
    return None


def _guard_whitelist(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 2: 白名单检查 (Trae 模式: 用户同意后自动执行)。

    白名单优先级永远低于黑名单: 红线已在上游检查过, 能到这里说明不在红线中。
    命中白名单且无高危模式 -> 返回 None 继续后续阶段 (不再 _ALLOW 短路, 否则
    分类器/污点追踪/严格模式等 deny 型阶段会被整段跳过)。
    """
    wl_manager = _get_whitelist_manager()
    # 会话级 allowedTools (--allowedTools): 作为白名单的"额外加分", 优先级仍低于黑名单/红线。
    session_allowed = getattr(ctx, "allowed_tools", None)
    _session_match = bool(session_allowed is not None
                          and getattr(session_allowed, "allows_bash", lambda c: False)(command))
    if not state.get("gate_requires_confirmation", False) and (
            wl_manager.is_whitelisted(command) or _session_match):
        # 白名单命中, 但仍需检查是否包含危险子模式 (防御纵深)
        warning_level = get_warning_level(command)
        if warning_level >= 5 and not getattr(ctx, "yolo", False):
            # 即使白名单, 极高风险命令仍需5次确认 (YOLO 除外 —— 那里由下方 step3
            # 统一走 5 次确认, 避免同一操作弹两轮窗)
            if ctx.confirm is not None:
                confirmer = _get_confirmer()
                confirmer.set_confirm_fn(ctx.confirm)
                if not confirmer.confirm(command, 5, "极高风险: 白名单中的命令仍包含致命操作模式"):
                    return f"[已拦截] 用户拒绝执行极高风险命令: {command}"
            else:
                return f"[已拦截] 无确认通道, 极高风险命令无法自动执行: {command}"
        return None  # 白名单命中也不短路: 后续 deny 型阶段仍须执行
    return None


def _guard_strict_mode(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 2.5: 严格模式兜底 (模型无关): 非良性 + 低/中危直接交给人工确认。

    旧逻辑的洞: 一条「非红线、非白名单、warning_level 又偏低」的命令会一路走到
    自动放行, 执行与否全凭模型判断 —— 弱模型(3B+)被注入/诱导时, 完全可能发出
    "从未见过但危险"的低危命令而被放行。这里把执行决定权从模型挪到人手里:
    非良性命令强制人工确认(仅本次), 无确认通道则 fail-closed 拒绝。
    白名单命令已在 step2 放行跳过此处; 高危(>=3)仍走 step3 多级确认, 避免重复弹窗。
    """
    warning_level_now = get_warning_level(command)
    # yolo 已预先授权 → 关闭严格兜底 (安全由红线 + 极高危硬拦 + 沙箱托底)
    if not _strict_shell_enabled(bool(getattr(ctx, "yolo", False))):
        return None
    try:
        benign = is_benign_dev_command(command)
    except Exception:  # noqa: BLE001 - 无法评估按非良性处理 (fail-closed)
        benign = False
    if benign:
        return None
    # 非良性命令一律交给人工: 低/中危 (warning<3) 且当前那一步是最后的放行点,
    # 弹 1 次确认; warning>=3 交由下方 step3 的多级确认兜底 (不在此重复弹窗)。
    # 关键: 无确认通道 (无人值守/headless) 时对所有非良性命令直接 fail-closed 拒绝,
    # 堵住旧洞 —— 高危非良性命令 (kill -9 / docker rm -f 等) 无通道时过去只是
    # 「附建议即自动执行」, 弱模型(3B+)被诱导即可绕过。现在一律要求人类在场。
    if ctx.confirm is None:
        return (f"[已拦截] 严格模式(TUAN_STRICT_SHELL): 无确认通道, "
                f"非良性命令禁止自动执行:\n{command}")
    if warning_level_now < 3:
        agreed, channel_error = _ask_confirm(
            ctx.confirm,
            f"⚠️ 严格模式(TUAN_STRICT_SHELL): 非良性命令需人工确认(仅本次):\n"
            f"{command}\n确认执行?")
        if channel_error:
            return f"[已拦截] 严格模式确认通道异常, 保守拒绝执行: {command}"
        if not agreed:
            return f"[已拦截] 用户在严格模式拒绝非良性命令: {command}"
    return None


def _guard_multistage_confirm(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 3: 多阶段确认 (非白名单命令)。"""
    gate_requires_confirmation = state.get("gate_requires_confirmation", False)
    warning_level = get_warning_level(command)
    if warning_level >= 5:
        # 极高危: 一律要人工确认 —— **YOLO 也不例外**。
        # YOLO 的语义是「别拿琐碎确认打断我」, 不是「剥夺我对危险操作的决定权」。
        # 此前 yolo 直接硬拦, 与本函数上方设计注释「极高危仍需人工, 不自动执行」
        # 自相矛盾, 也让用户无法在确知风险时继续工作。
        # 唯一 fail-closed 的情形是**没有确认通道** (headless / 无人值守)。
        ctx.safety_severity = "critical"
        if ctx.confirm is None:
            return f"[已拦截] 极高风险操作 (需5次确认), 当前无确认通道: {command}"
        confirmer = _get_confirmer()
        confirmer.set_confirm_fn(ctx.confirm)
        if not confirmer.confirm(command, 5, "极高风险操作"):
            return f"[已拦截] 用户未放行极高风险操作: {command}"
    elif warning_level >= 3:
        # 高风险: 有确认通道时弹3次确认; 无确认通道时不做硬拦截,
        # 落到 step4 附加安全建议 (与「high 级仅提示、不硬拦」的设计一致, 见各 test_high_*)
        # YOLO: 用户已预先授权自动批准 → 跳过 3 次确认直接放行。能走到这里说明
        # 该命令既非致命红线 (step1 已拦) 也非极高危 (warning>=5 已硬拦), 属于
        # yolo 授权范围内的"高风险但可控", 放行符合 yolo 语义。
        if getattr(ctx, "yolo", False) and not gate_requires_confirmation:
            log.info("YOLO 自动批准高风险命令 (warning=%d): %s", warning_level, command)
        elif ctx.confirm is not None:
            confirmer = _get_confirmer()
            confirmer.set_confirm_fn(ctx.confirm)
            if not confirmer.confirm(command, 3, "高风险操作"):
                return f"[已拦截] 用户在第3次警告中拒绝执行: {command}"
        elif gate_requires_confirmation:
            return f"[已拦截] 高风险操作需人工确认, 当前无确认通道: {command}"
    return None


def _guard_safety_check(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 4: safety_check 流程 (服务缺失时继续后续 deny 型阶段, 不再短路)。"""
    if ctx.kernel is None:
        state.setdefault("safety_verdict", {})
        return None
    svc = ctx.kernel.get("safety_check")
    if svc is None:
        state.setdefault("safety_verdict", {})
        return None
    try:
        verdict = svc.check(ctx, command)
    except Exception as exc:  # noqa: BLE001
        # 审计 P2-28: fail-closed 落实到实现 —— 旧代码注释写 fail-closed
        # 却 return _ALLOW 静默放行。安全组件故障时必须拒绝执行。
        log.error("safety_check 异常, fail-closed 拒绝执行: %s", exc)
        return (f"[已拦截] safety_check 服务异常 (fail-closed, 不静默放行): "
                f"{safe_exception_text(exc)}")
    state["safety_verdict"] = verdict
    risk = (verdict.get("risk") or "none").lower()
    block = bool(verdict.get("block"))
    reasons = verdict.get("reasons") or []
    previews = verdict.get("safe_preview") or []
    if block or risk == "critical":
        advice = _risk_to_advice(reasons, previews)
        ctx.safety_severity = "critical"
        if not getattr(ctx, "yolo", False) and ctx.confirm is not None:
            warning = (
                f"⚠️ 检测到致命风险操作 (critical):\n{command}\n{advice}\n"
                "安全引擎建议不要执行。确认要人工放行吗? (仅本次生效)"
            )
            try:
                if ctx.confirm(warning):
                    return _ALLOW
            except Exception as exc:  # noqa: BLE001
                log.debug("critical 人工放行确认异常, 维持拦截: %s", exc)
        suffix = "" if ctx.confirm is not None else "\n(当前无确认通道, 无法请求人工放行)"
        return (f"[已拦截] 检测到致命风险操作 (critical), 必须人工确认, 不自动执行:\n{command}\n"
                + advice + suffix)
    if risk in ("high", "medium") and (reasons or previews):
        ctx.safety_severity = risk
        ctx.safety_advice = _risk_to_advice(reasons, previews)
    return None


def _guard_classifier(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 5: 独立安全分类器兜底 (Claude Code 分类器架构)。

    safety_engine 未拦截时, 由分类器做语义级评估, 捕获模式匹配遗漏的新型攻击。
    """
    verdict = state["safety_verdict"]
    try:
        from ..core.security_classifier import get_classifier
        classifier = get_classifier()
        cls_result = classifier.classify_with_safety_engine(command, verdict)
        if cls_result.action == "deny":
            advice = "; ".join(cls_result.reasons[:5])
            ctx.safety_severity = cls_result.risk_level
            suffix = "" if ctx.confirm is not None else "\n(当前无确认通道, 无法请求人工放行)"
            return (f"[已拦截] 安全分类器检测到高风险操作:\n{command}\n"
                    f"风险评分: {cls_result.risk_level} (置信度: {cls_result.confidence:.0%})\n"
                    f"原因: {advice}{suffix}")
        if cls_result.action == "confirm" and ctx.confirm is not None:
            # YOLO: 分类器只是"建议确认" (未到 deny), 而 yolo 已预先授权 → 自动批准。
            # 注意 deny 分支不受影响, 分类器的硬否决在任何模式下都拦得住。
            if getattr(ctx, "yolo", False):
                log.info("YOLO 自动批准分类器建议确认的操作 (%s): %s",
                         cls_result.risk_level, command)
            else:
                # 分类器建议确认: 弹一次确认 (非多阶段, 仅分类器兜底)
                warning = (
                    f"⚠️ 安全分类器检测到中风险操作:\n{command}\n"
                    f"风险评分: {cls_result.risk_level} (置信度: {cls_result.confidence:.0%})\n"
                    f"原因: {'; '.join(cls_result.reasons[:3])}\n"
                    "确认要执行吗? (仅本次生效)"
                )
                agreed, channel_error = _ask_confirm(ctx.confirm, warning)
                if channel_error:
                    # fail-closed: 确认通道故障 ≠ 安全
                    return f"[已拦截] 分类器确认通道异常, 安全降级拒绝: {command}"
                if not agreed:
                    return f"[已拦截] 用户拒绝分类器建议确认的操作: {command}"
    except Exception as exc:  # noqa: BLE001
        # fail-closed: 安全分类器是最后一道兜底防线, 其异常不应
        # 让命令静默通过 —— 记录异常并拒绝。
        log.error("安全分类器异常, fail-closed 拒绝: %s", exc)
        return f"[已拦截] 安全分类器不可用, 安全降级拒绝: {command}"
    return None


def _guard_exfil(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 6: 污点追踪外泄检测器 (v0.4.0 新增, 多路防御第四路)。

    与规则引擎 / 语义分类器互补: 做**数据流分析**, 追踪「敏感源 → 外部汇」。
    典型漏判被此路捕获: `cp id_rsa /tmp/` (本地外泄前落盘)、
    `curl -d @~/.ssh/id_rsa` (看似无管道实则上传)、`pbcopy < ~/.aws/credentials`。
    设计: 本模块只收紧 (allow → confirm/deny), 不放行; detector 内部 fail-closed,
    异常返回 confirm, 不会静默通过。
    """
    from ..core.taint_exfil import detect_exfiltration as _detect_exfil
    exfil_verdict = _detect_exfil(command)
    if exfil_verdict.blocks():
        advice = "; ".join(exfil_verdict.reasons[:3])
        ctx.safety_severity = exfil_verdict.severity
        _emit_guard_security_event(command, "security.command.blocked", {
            "reason": "; ".join(exfil_verdict.reasons) or "taint_exfil_denied",
            "severity": exfil_verdict.severity,
        })
        return (f"[已拦截] 污点追踪检测到数据外泄:\n{command}\n"
                f"原因: {advice}\n"
                f"疑似外泄路径: 源={list(exfil_verdict.sources)}, 汇={list(exfil_verdict.sinks)}")
    if exfil_verdict.needs_confirm() and ctx.confirm is not None:
        advice = "; ".join(exfil_verdict.reasons[:3])
        if getattr(ctx, "yolo", False):
            log.info("YOLO 自动批准污点追踪建议确认的操作 (%s): %s",
                     exfil_verdict.severity, command)
        else:
            warning = (
                f"⚠️ 污点追踪检测到可能的敏感数据外泄:\n{command}\n"
                f"原因: {advice}\n"
                f"疑似外泄路径: 源={list(exfil_verdict.sources)}, 汇={list(exfil_verdict.sinks)}\n"
                "确认要执行吗? (仅本次生效)"
            )
            agreed, channel_error = _ask_confirm(ctx.confirm, warning)
            if channel_error:
                return f"[已拦截] 污点追踪确认通道异常, 安全降级拒绝: {command}"
            if not agreed:
                _emit_guard_security_event(command, "security.command.blocked", {
                    "reason": "taint_exfil_rejected_by_human",
                    "severity": exfil_verdict.severity,
                })
                return f"[已拦截] 用户拒绝污点追踪建议确认的操作: {command}"
    return None


# 审计 P1-07: 良性前缀命令 -> 对应的构建/测试文件 (真正执行体所在)
_BUILD_FILE_HINTS: dict[str, tuple] = {
    "make": ("Makefile", "makefile", "GNUmakefile"),
    "npm": ("package.json",),
    "pnpm": ("package.json",),
    "yarn": ("package.json", "yarn.lock"),
    "pytest": ("conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg"),
    "tox": ("tox.ini",),
    "mvn": ("pom.xml",),
    "gradle": ("build.gradle", "gradlew"),
    "cargo": ("Cargo.toml",),
}


def _effects_config(ctx: ToolContext, key: str, default: Any) -> Any:
    """读效应层配置; kernel/config 缺失时静默用默认 (配置缺失≠安全放行)。"""
    try:
        v = ctx.config(key, default)
    except Exception as exc:  # noqa: BLE001
        log.debug("读配置 %s 失败, 用默认 %r: %s", key, default, exc)
        return default
    return default if v is None else v


def _effects_isolation_backend(ctx: ToolContext) -> str | None:
    """探测"真隔离"后端。``local`` 不算 —— 它是回落路径, 不是隔离。

    只有 landlock(bwrap)/docker/seatbelt/token-acl/jobobject 这些真有 OS 级
    约束的后端才能把"不该裸跑的后果"接住; 拿 local 冒充隔离是自欺。
    """
    try:
        from ..sandbox.backends import pick_backend
        prefer = str(_effects_config(ctx, "security.sandbox.backend", "auto") or "auto")
        name, available = pick_backend(prefer)
        if available and name != "local":
            return name
    except Exception as exc:  # noqa: BLE001
        log.debug("探测隔离后端失败 (按不可用处理): %s", exc)
    return None


def _effects_isolate(ctx: ToolContext, decision: Any, backend: str) -> None:
    """把"需隔离"的后果交给既有沙箱路由, 而不是拦住它。

    这是与"堵"并行的另一条路: 命令照跑, 但跑在没有工作区外写权限、
    没有网络的域里。裁决对象与 _guard_script_isolation 同构, 由
    _route_sandbox_isolation() 消费。
    """
    try:
        from ..sandbox.verdict import Action, Verdict
    except Exception as exc:  # noqa: BLE001
        log.debug("沙箱裁决模型不可用, 退回确认路径: %s", exc)
        return
    prev = getattr(ctx, "_sandbox_verdict", None)
    if prev is not None and getattr(prev, "action", None) is Action.DENY:
        return  # 已有更严裁决, 不降级
    setattr(ctx, "_sandbox_verdict", Verdict(
        action=Action.ISOLATE,
        layer="effects",
        reason="效应层: 需隔离执行 — " + "; ".join(r for r, _ in decision.reasons)[:200],
        severity="high",
        isolate=True,
        backend=backend,
        enforced=True,
        backend_available=True,
    ))


def _effects_user_authorized(ctx: ToolContext, command: str) -> bool:
    """该命令是否已被用户显式授权 (白名单 / 会话 allowedTools)。

    授权对象是"这条命令", 不是"这类后果" —— 所以只覆盖 ask 档 (软/兜底),
    deny 档仍然照判: 用户授权 `rm -rf /tmp/x` 不代表授权"删系统"。
    """
    try:
        session_allowed = getattr(ctx, "allowed_tools", None)
        if session_allowed is not None and \
                getattr(session_allowed, "allows_bash", lambda c: False)(command):
            return True
        return bool(_get_whitelist_manager().is_whitelisted(command))
    except Exception as exc:  # noqa: BLE001
        log.debug("读取用户授权失败 (按未授权处理): %s", exc)
        return False


def _guard_effects(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 1.5: 效应层 —— 按「后果」判, 不按「写法」猜。

    与阶段 1 (红线) 是**并列判据**, 不是替代:
      * 红线问"像不像危险命令", 靠模式库, 换个写法就漏;
      * 效应层问"会写到哪、删到哪、连到哪、执行谁", 换个写法照样成立;
        所以 `find / -delete`、`tar -C /`、`mv /etc/x .` 这些红线未必记得住的
        写法, 在这里与 `rm -rf /` 是同一类后果。

    三档处理, 刻意不把一切都做成"堵":
      * deny  —— 不可逆且越出容器的破坏 (删系统骨架/递归删区外/密钥外泄/
                 写后执行)。任何模式都不自动执行, 有确认通道则交人放行一次。
      * ask+需兜底 —— 能建立"未来能力"或不可静态判定的后果 (装包/装 cron/
                 读密钥/写后含未审内容…)。**要么人点头, 要么进真隔离域**;
                 两者都没有就不跑 (无人值守下这是唯一诚实的选择)。
      * ask    —— 只是"工作区外"或"风险偏高但可逆"。挂建议给确认环节,
                 不额外弹窗, 也不阻断 —— 旧管线怎么处理就怎么处理。

    deny 不受 YOLO 影响; ask 的兜底在 YOLO 下由"进隔离"完成 (YOLO 是
    "别打断我", 不是"替我签字", 更不是"裸跑危险后果")。
    """
    mode = str(_effects_config(ctx, "effects.mode", "enforce") or "enforce").strip().lower()
    if mode in ("off", "disabled", "0", "false"):
        return None
    try:
        from ..effects.api import analyze as _analyze_effects
        from ..effects.model import Severity as _EffSeverity

        workspace = getattr(ctx, "workspace", None) or os.getcwd()
        decision = _analyze_effects(
            command,
            workspace,
            # 配置键与 config/defaults.py 的 [effects] 段一致 (旧路径 safety.effects.*
            # 保留作兼容, 但默认值只在 effects.* 上 —— 两处不一致会导致"改了没生效")
            writable_roots=_effects_config(ctx, "effects.writable_roots",
                                           _effects_config(ctx, "safety.effects.writable_roots", [])),
            allow_hosts=_effects_config(ctx, "effects.allow_hosts",
                                        _effects_config(ctx, "safety.effects.allow_hosts", [])),
            advisor_mode=_effects_config(ctx, "effects.advisor",
                                         _effects_config(ctx, "safety.effects.advisor", None)),
            intent=str(getattr(ctx, "user_intent", "") or ""),
        )
    except Exception as exc:  # noqa: BLE001
        # 效应层自身故障: 不伪装成"安全放行", 也不假装拦住了 —— 如实记下,
        # 后续阶段 (红线/确认/分类器) 仍然在跑
        log.error("效应层分析失败 (后续阶段照常执行): %s", exc)
        state["effects_error"] = safe_exception_text(exc)
        return None

    state["effects"] = decision
    state["effects_severity"] = decision.severity

    if mode == "shadow":
        log.info("[effects/shadow] %s", decision.explain().replace("\n", " | "))
        return None

    if decision.severity is _EffSeverity.DENY:
        ctx.safety_severity = "critical"
        _emit_guard_security_event(command, "security.command.blocked", {
            "reason": "effects: " + ",".join(r for r, _ in decision.reasons),
            "severity": "critical",
            "effects": decision.effects.summary()[:300],
        })
        advice = decision.explain()
        if ctx.confirm is not None:
            # 不可逆的越界: 可以交人放行一次, 但不能自动执行
            warning = (
                "⚠️ 这条命令的后果不可逆且越出工作区 (与写法无关):\n"
                f"{command}\n{advice}\n"
                "确认执行吗? (仅本次生效, 请确认已有备份)"
            )
            agreed, channel_error = _ask_confirm(ctx.confirm, warning)
            if channel_error:
                return f"[已拦截] 确认通道异常, 安全降级拒绝: {command}"
            if agreed:
                _emit_guard_security_event(command, "security.command.blocked", {
                    "reason": "effects_deny_released_by_human",
                    "severity": "critical",
                })
                return None
            return f"[已拦截] 用户未放行该后果: {command}\n{advice}"
        return (
            "[已拦截] 后果越界 (效应层, 与写法无关):\n"
            f"  {command}\n"
            f"{advice}\n"
            "  → 用 `tuan safe effects \"<命令>\"` 可复现同一裁决; "
            "要在工作区内完成同样的事, 换等价操作即可。"
        )

    if decision.severity is not _EffSeverity.ASK:
        return None

    # ---- ask: 先看能不能"不堵而是隔离"
    if decision.containment_required or decision.needs_isolation:
        backend = _effects_isolation_backend(ctx)
        if backend:
            _effects_isolate(ctx, decision, backend)
            _emit_guard_security_event(command, "security.command.isolated", {
                "reason": "effects: " + ",".join(r for r, _ in decision.reasons),
                "severity": "high",
                "backend": backend,
            })
            log.info("效应层: 该后果改走隔离执行 (backend=%s): %s", backend, command)
            return None
        if decision.containment_required and ctx.confirm is None:
            _emit_guard_security_event(command, "security.command.blocked", {
                "reason": "effects_ask_no_channel_no_sandbox",
                "severity": "high",
            })
            return (
                "[已拦截] 该后果既没有人点头、也没有隔离域兜住 (无人值守不代签):\n"
                f"  {command}\n{decision.explain()}\n"
                "  → 装 bubblewrap/docker 后会自动改走隔离执行; "
                "或以 allow_hosts / writable_roots 显式收窄授权面。"
            )

    if _effects_user_authorized(ctx, command):
        # 用户显式授权 (tuan safe allow / --allowedTools): 不再追问, 只留审计。
        # deny 档在此之上, 不会被授权绕过 (红线亦然)。
        _emit_guard_security_event(command, "security.command.allowed", {
            "reason": "effects_ask_user_authorized: " + ",".join(r for r, _ in decision.reasons),
            "severity": "medium",
        })
        return None

    if decision.containment_required and ctx.confirm is not None and not getattr(ctx, "yolo", False):
        warning = (
            "⚠️ 这条命令会建立「后续能力」或后果无法静态判定 (效应层):\n"
            f"{command}\n{decision.explain()}\n"
            "确认执行吗? (仅本次生效)"
        )
        agreed, channel_error = _ask_confirm(ctx.confirm, warning)
        if channel_error:
            return f"[已拦截] 确认通道异常, 安全降级拒绝: {command}"
        if not agreed:
            _emit_guard_security_event(command, "security.command.blocked", {
                "reason": "effects_ask_declined",
                "severity": "high",
            })
            return f"[已拦截] 用户未放行该后果: {command}\n{decision.explain()}"
        return None

    # ---- ask(软): 只挂建议, 不重复弹窗, 也不阻断 —— 交既有确认链决定
    if getattr(ctx, "yolo", False):
        _emit_guard_security_event(command, "security.command.allowed", {
            "reason": "effects_ask_under_yolo: " + ",".join(r for r, _ in decision.reasons),
            "severity": "medium",
        })
        return None
    advice_text = "效应层: " + "; ".join(f"{r} {t}" for r, t in decision.reasons)
    prior = getattr(ctx, "safety_advice", None)
    ctx.safety_advice = (prior + "\n" if prior else "") + advice_text
    if getattr(ctx, "safety_severity", None) in (None, "none", "low"):
        ctx.safety_severity = "high"
    log.info("效应层建议 (不阻断): %s", advice_text)
    return None


def _guard_build_prescan(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 1.7: 构建文件内容预扫描 (审计 P1-07)。

    make / npm / pytest 这类「良性前缀」命令的真正执行体在仓库文件里
    (Makefile / package.json scripts / conftest.py), 命令字符串本身看不到
    危险内容, 静态判定零覆盖 —— README 把「零确认跑构建/测试」写成卖点,
    意味着任何能往工作区写文件的攻击者都拿到执行权。这里对工作区内对应的
    构建文件跑一遍红线引擎: 命中红线 (如 Makefile 里藏 `rm -rf /` /
    `curl|sh`) 直接拦截。
    """
    from ..ext.safety_engine import is_hard_redline as _is_hard
    try:
        first = command.strip().split(None, 1)[0].lower()
    except Exception as exc:  # noqa: BLE001
        log.debug("_guard_build_prescan(): 命令解析异常已忽略 (按无构建文件处理): %s", exc)
        return None
    names = _BUILD_FILE_HINTS.get(first)
    if not names:
        return None
    cwd = getattr(ctx, "workspace", "") or os.getcwd()
    root = Path(cwd).resolve()
    for name in names:
        p = root / name
        try:
            if not p.is_file():
                continue
            # 上限 64KB: 覆盖真实构建文件, 同时把预扫描成本压在 ~0.1s 量级
            content = p.read_text(encoding="utf-8", errors="replace")[:65536]
        except OSError:
            continue
        # 分块送红线引擎 (1500 字符 + 200 重叠): 文件内容不能整块送 ——
        # 入口的超长 fail-closed 哨兵 (P0-01) 会把任何 >2048 字符的输入
        # 直接判危险; 分块既绕开哨兵, 又覆盖文件任意位置的危险内容。
        for start in range(0, len(content), 1300):
            chunk = content[start:start + 1500]
            if chunk and (_engine_is_redline(chunk) or _is_hard(chunk)):
                return (f"[已拦截] 构建文件 {name} 内容命中安全红线 "
                        f"(审计 P1-07: 良性开发命令的执行体在仓库文件里, 已预扫描)")
    return None


# 执行前护栏的完整阶段流水线 (按优先级排序; 编号见各阶段 docstring)
def _guard_unified_risk(ctx: ToolContext, command: str, state: GuardState) -> Any:
    """阶段 0.05: 统一风险评估 —— 按段判定 + 写法归一化 + 构建执行体展开。

    补的是判定链的结构性短路: 白名单前缀不能再替复合命令的后续段做担保,
    自定义包源不再依赖词序, Makefile 变量拆分 / include 与 -C 换目录不再让
    预扫描落空, 包管理器配置文件 (.npmrc 等) 也进入判定面。
    本阶段只收紧, 返回 None 时后续阶段照常执行。
    """
    try:
        from ..core.command_risk import assess
        finding = assess(command, getattr(ctx, "workspace", "") or "")
    except Exception as exc:  # noqa: BLE001 - fail-closed, 不因评估故障静默放行
        from ..core.security_utils import safe_exception_text
        log.error("统一风险评估异常, fail-closed 拒绝: %s", exc)
        return f"[已拦截] 统一风险评估不可用 (安全降级拒绝): {command}\n{safe_exception_text(exc)}"
    if finding is None or finding.severity != "deny":
        return None
    ctx.safety_severity = "critical"
    _emit_guard_security_event(command, "security.command.blocked", {
        "reason": "unified_risk: " + finding.reason[:200], "severity": "critical"})
    return finding.text(command)


_GUARD_STAGES = (
    _guard_trust,               # 阶段 0   工作区信任
    _guard_unified_risk,        # 阶段 0.05 统一风险评估 (接线到主路径)
    _guard_script_content,      # TOCTOU  脚本内容检查
    _guard_ast_scan,            # 阶段 0.5 AST 静态扫描
    _guard_script_isolation,    # 阶段 0.6 脚本隔离裁决
    _guard_network,             # 网络出口门控
    _guard_redline,             # 阶段 1   硬红线
    _guard_effects,             # 阶段 1.5 效应层 (按后果判, 写法无关)
    _guard_build_prescan,       # 阶段 1.7 构建文件内容预扫描 (审计 P1-07)
    _guard_disallowed,          # 阶段 1.5 会话级 disallowedTools
    _guard_whitelist,           # 阶段 2   白名单 (命中可 _ALLOW 短路)
    _guard_strict_mode,         # 阶段 2.5 严格模式兜底
    _guard_multistage_confirm,  # 阶段 3   多阶段确认
    _guard_safety_check,        # 阶段 4   safety_check (缺失时 _ALLOW 短路)
    _guard_classifier,          # 阶段 5   语义分类器兜底
    _guard_exfil,               # 阶段 6   污点追踪外泄检测
)


def _pre_exec_guard(ctx: ToolContext, command: str) -> str | None:
    """执行前安全拦截。返回 None 表示放行; 返回字符串表示拦截原因 (已拒绝)。

    v2.0 安全架构: 工作区信任 → 黑名单 → 白名单 → 多阶段确认 → 网络门控 → 分类器兜底。
    v2.1 增强: 所有安全决策通过 SecurityEventBus 记录审计。

    实现按编号阶段拆分为独立函数 (见 _GUARD_STAGES): 任一阶段返回拦截字符串
    即终止并拒绝; 返回 _ALLOW 哨兵即直接放行 (跳过剩余阶段); 返回 None 继续
    下一阶段。阶段间派生状态经 state dict 传递, 不污染 ctx。
    """
    state: GuardState = {}
    for stage in _GUARD_STAGES:
        verdict = stage(ctx, command, state)
        if verdict is _ALLOW:
            return None
        if verdict is not None:
            # 阶段契约: 非 _ALLOW 的非空裁决必为拦截字符串
            return cast(str, verdict)
    return None


def _kill_proc_tree(proc: subprocess.Popen) -> None:
    """终止进程树 (Windows 用 taskkill /T, POSIX 用 killpg)。"""
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, timeout=5,
            )
        else:
            import os, signal
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception as exc:
            log.warning("_kill_proc_tree(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)


def _os_boundary_text(res: Any) -> str:
    """B2: OS 边界执行结果与本地 shell 路径保持同一输出契约 (含 exit=N)。

    边界内超时/内核自检报告缺失会让融合层 fail-closed 终态拒绝; 此时如实
    标注「OS 边界终态拒绝」并保留 exit=-1, 绝不回落裸跑、绝不假装超时成功。
    """
    rc = int(getattr(res, "returncode", 0) or 0)
    err = str(getattr(res, "error", "") or "")
    if rc == -1 and err:
        timed = "内核强制层" in err or "超时" in err
        hint = " (命令超时或内核自检报告缺失, 不回落裸跑)" if "内核强制层" in err else ""
        tail = "\n(命令超时, 进程树已被终止)" if timed else ""
        return f"exit=-1\n[OS 边界终态拒绝] {err}{hint}{tail}"
    # 沙箱内被 SIGKILL (rc=-9) 且带超时原因: 归一到本地路径的 exit=-1 契约,
    # 如实标注是 OS 边界终态拒绝, 不假装本地超时、也不回落裸跑。
    if rc < 0 and err and ("超时" in err or "内核强制层" in err):
        return f"exit=-1\n[OS 边界终态拒绝] {err}\n(命令超时, 进程树已被终止)"
    text = res.as_shell_text()
    return text if rc == -1 else f"exit={rc}\n{text}"


def _route_sandbox_isolation(ctx: ToolContext, command: str, timeout: int) -> Any:
    """若统一滤网裁决本命令需隔离, 用隔离后端执行并返回结果文本 (None=无需隔离)。

    消费 ToolExecutor 在 ctx._sandbox_verdict 写下的 L3 裁决; 未裁决时返回 None,
    交原有本地执行路径。

    B2 收口 (os_sandbox): 未裁决/非 isolate 的命令**不再直接裸跑** —— 先过
    ``sandbox.os_boundary`` 的 OS 级边界判定。本机真有内核强制后端时, 逐命令
    默认纳入该边界 (构造 isolate 裁决交既有 SandboxManager 执行链); 第十六轮
    闭合边界后, 无强后端 / 后端自检异常一律 fail-closed 拒绝 (不回落裸跑),
    仅 sandbox.os_boundary.mode=off 是显式逃生口且会在状态里留痕。
    单一真值源在 os_boundary.OsBoundary, 不在此处另写一份策略。

    B2: 唯一回落条件是 ``res.decided is False`` (隔离裁决根本没触发)。任何
    真实执行结果 (包括降级部署里 local 分支跑过的、超时返回 -1、强后端抛
    异常) 都是终态 —— 绝不再 bare Popen, 不双重执行, 不丢弃脱敏 env。
    """
    try:
        from ..sandbox.manager import SandboxManager
        manager = SandboxManager.from_kernel(getattr(ctx, "kernel", None)) \
            if getattr(ctx, "kernel", None) is not None else SandboxManager()
    except (ImportError, OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:  # 管理器构造异常不外抛, 但也不裸跑
        from ..core.security_utils import safe_exception_text as _set
        return f"[错误] 沙箱隔离执行初始化异常: {_set(exc)}"
    verdict = getattr(ctx, "_sandbox_verdict", None)
    # P0-96/99: OS 边界判定无条件先跑一次。旧实现只在「无 L3 裁决或
    # verdict.isolate=False」时进入, 于是 ToolExecutor 写下的任一
    # isolate=True 裁决 (哪怕 backend=unknown/local) 都能整段跳过边界,
    # 直接落到裸跑执行链。闭合后: 边界状态是逐命令事实, 与 L3 裁决无关。
    try:
        from ..sandbox.os_boundary import OsBoundary
        boundary = OsBoundary.from_policy(manager.policy)
        d = boundary.decide()
        setattr(ctx, "_os_boundary", d.to_dict())
        if d.status in ("refused", "probe_failed") and d.applies:
            return boundary.refusal_text(d)
        if not d.applies:
            return None                  # 仅 off 显式逃生口
        # P0-96: enforced 状态要求裁决真的指向强后端; L3 裁决若自称
        # isolate 但后端弱/未知, 用边界自检查出的真后端裁决覆盖, 绝不
        # 让「isolate=True + backend=unknown」走 local 裸跑分支。
        weak = (verdict is None or not getattr(verdict, "isolate", False)
                or str(getattr(verdict, "backend", "") or "") != d.backend
                or not bool(getattr(verdict, "enforced", False)))
        if weak:
            verdict = boundary.boundary_verdict(d)
    except (ImportError, OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
        # P0-89: 判定异常同样是 fail-closed, 旧实现 return None 会回落裸跑。
        log.debug("OS 边界判定异常, fail-closed 拒绝: %s", exc)
        return ("[已拦截] OS 级执行边界判定不可用, fail-closed 拒绝执行\n"
                f"原因: 边界自检异常 ({type(exc).__name__}); "
                "不回落裸跑, 可用 `tuan doctor --compact` 查看后端")
    try:
        res = manager.execute_isolated(command, verdict, ctx, timeout=timeout or 60.0)
    except Exception as exc:  # noqa: BLE001 - 隔离执行异常不外抛, 但也不回落
        from ..core.security_utils import safe_exception_text as _set
        return f"[错误] 沙箱隔离执行初始化异常: {_set(exc)}"
    # B2: 只把 "decided is False" 视为未触发回落; 默认 True 兼容旧结果对象
    if getattr(res, "decided", True):
        # 云端: OS 边界已强制生效时走同一输出契约 (含 exit=N / 终态拒绝标注)
        state = getattr(ctx, "_os_boundary", None)
        if isinstance(state, dict) and state.get("status") == "enforced":
            # P0-91/98: 终态核验 —— OS 边界裁决必须被后端逐层证实, 否则不得把
            # 本地裸跑结果当作「隔离执行成功」返回 (旧实现只看 decided)。
            # provider 返回 enforced=False 但 rc=0 (docker 未装 / seatbelt 仅
            # macOS / token-acl 无内核保证) 也必须终态拒绝。
            if not bool(getattr(res, "enforced", False)):
                return ("[已拦截] OS 级执行边界未证实 (enforced=False), fail-closed 拒绝\n"
                        f"原因: 后端 {getattr(res, 'backend', '?')} 未逐层证实内核强制层; "
                        "不得把本地裸跑结果当作隔离执行成功\n"
                        f"后端说明: {str(getattr(res, 'error', '') or '')[:200]}")
            return _os_boundary_text(res)
        # 本地: 空文本不是有效工具结果 —— 调用方(模型)会看到一片空白且无法判断
        # 发生了什么。明确回显退出码与后端, 让「隔离执行成功但无输出」也可诊断。
        if res.returncode < 0:
            return f"[错误] {res.error or '隔离执行失败'}"
        text = res.as_shell_text()
        if text:
            return text
        backend = getattr(res, "backend", "") or "?"
        return f"exit={res.returncode}\n[沙箱 {backend}] 命令执行完成, 无输出"
    # P0-95: decided=False 是旧实现唯一回落条件, 闭合边界后必须改成
    # fail-closed 拒绝 —— 否则 OS 边界裁决 enforced 却拿到「未触发」结果,
    # run_shell 会直接落到 bare Popen 裸跑, 整条边界被绕过。
    return ("[已拦截] OS 级执行边界未触发 (隔离执行器返回 decided=False), "
            "fail-closed 拒绝\n"
            "原因: 本次命令要求纳入内核强制后端, 但隔离执行链未产生终态结果; "
            "不回落裸跑, 可用 `tuan doctor --compact` 查看后端")


def run_shell(ctx: ToolContext, command: str, timeout: int = 0) -> str:
    # 0) 后台 Shell (`! cmd`): 异步执行, 立即返回 job id, 不阻塞该回合
    if is_bg_command(command):
        return _start_background(ctx, command, timeout)
    # 0b) Plan 模式: 只读命令放行, 写命令拦截
    if getattr(ctx, "plan_mode", False) and not _is_readonly_command(command):
        return ("[Plan 模式] 只读模式已启用, 已阻止修改类命令:\n"
                f"  {command}\n"
                "请先输出分析与实施计划, 退出 Plan 模式后再执行修改。")
    # 1) 执行前安全护栏 (v2.0: 黑名单+白名单+多阶段确认)
    guard = _pre_exec_guard(ctx, command)
    if guard:
        return guard
    # 1.5) 系统级沙箱强隔离选路: 若统一滤网裁决本命令需隔离 (L3 后端可就绪),
    #       改走隔离执行 (jobobject/bwrap/docker/local), 并返回其裁决化的结果文本。
    isolated = _route_sandbox_isolation(ctx, command, timeout)
    if isolated is not None:
        return isolated  # type: ignore[no-any-return]  # 隔离路由返回 Any
    limit = timeout or ctx.config("tools.shell.timeout", 60)
    # 降级部署 (无强隔离后端) 也必须脱敏子进程 env: 否则裸 Popen 会把
    # 父进程凭据原样带给子进程, 与「子进程不持密钥」的宣称不符。
    from ..core.security_utils import sanitize_env
    child_env = sanitize_env()
    try:
        proc = subprocess.Popen(
            normalize_shell_command(command),
            shell=True,
            cwd=ctx.workspace,
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=os.name != "nt",
        )
        try:
            if limit and limit > 0:
                out, err = proc.communicate(timeout=limit)
            else:
                out, err = proc.communicate()
        except subprocess.TimeoutExpired:
            _kill_proc_tree(proc)
            try:
                out, err = proc.communicate(timeout=5)
            except Exception:  # noqa: BLE001
                out, err = "", ""
            partial = ((out or "") + (err or "")).strip()
            if len(partial) > MAX_OUTPUT:
                _orig_len = len(partial)
                partial = partial[:MAX_OUTPUT] + f"\n...[截断, 原始输出 {_orig_len} 字符]"
            notice = "(命令超时, 进程树已被终止)"
            return f"exit=-1\n{notice}\n{partial}" if partial else f"exit=-1\n{notice}"
        out = (out or "") + (err or "")
        if len(out) > MAX_OUTPUT:
            _orig_len = len(out)
            out = out[:MAX_OUTPUT] + f"\n...[截断, 原始输出 {_orig_len} 字符]"
        return f"exit={proc.returncode}\n{out.strip()}"
    except Exception as exc:  # noqa: BLE001
        from ..core.security_utils import safe_exception_text
        return f"[错误] shell 执行异常: {safe_exception_text(exc)}"


def _start_background(ctx: ToolContext, command: str, timeout: int = 0) -> str:
    """后台 `! cmd`: 异步启动并立即返回 job 摘要文本。

    后台命令同样经过执行前安全护栏: 命中红线/非良性命令仍被拦截 (后台不等于豁免)。
    后台分支实测缺口 (先复现再修): 异步路径无法套用同步隔离执行器与确认流程,
    因此 isolate 裁决一律 fail-closed 拒绝; 子进程环境经 sanitize_env 脱敏 +
    显式补 TUAN_WORKSPACE, 不继承父进程密钥。
    """
    body = strip_bg_prefix(command).strip()
    if not body:
        return "[错误] 后台命令为空"
    # Plan 模式只读约束同样适用于后台命令 (不能借 `!` 绕过只读拦截)
    if getattr(ctx, "plan_mode", False) and not _is_readonly_command(body):
        return ("[Plan 模式] 只读模式已启用, 已阻止后台写命令 (`!` 不豁免只读约束):\n"
                f"  {body}\n"
                "请先输出分析与实施计划并退出 Plan 模式后再执行。")
    guard = _pre_exec_guard(ctx, body)
    if guard:
        return guard
    # B2: 后台侧门修复 —— isolate 裁决时 fail-closed 拒绝 (异步路径无法套用
    # 同步隔离执行器与 copy-diff-apply 确认), 不再裸 Popen 绕过整条安全链。
    verdict = getattr(ctx, "_sandbox_verdict", None)
    if verdict is not None and getattr(verdict, "isolate", False):
        return ("[错误] 后台命令不支持隔离执行: 当前裁决要求沙箱隔离 (isolate=True), "
                "但 `!` 异步路径无法套用同步隔离执行器与确认流程。"
                "请去掉 `!` 同步运行, 或调整安全策略后再试。")
    # P0-92 闭合边界: 后台 `!` 异步路径也必须过 OS 边界裁决。
    # 有强后端时后台无法套用同步隔离执行器 -> 拒绝; 无强后端 -> fail-closed 拒绝;
    # 仅 off 显式逃生口允许后台裸跑 (留痕)。绝不借 `!` 绕过 OS 级边界。
    try:
        from ..sandbox.manager import SandboxManager
        _mgr = (SandboxManager.from_kernel(getattr(ctx, "kernel", None))
                if getattr(ctx, "kernel", None) is not None else SandboxManager())
        from ..sandbox.os_boundary import OsBoundary
        _b = OsBoundary.from_policy(_mgr.policy)
        _d = _b.decide()
        setattr(ctx, "_os_boundary", _d.to_dict())
        if _d.status in ("refused", "probe_failed") and _d.applies:
            return _b.refusal_text(_d)
        if _d.status == "enforced":
            return ("[错误] 后台命令不支持 OS 级执行边界: 当前策略要求逐命令纳入 "
                    "内核强制后端, 但 `!` 异步路径无法套用同步隔离执行器与终态核验。"
                    "请去掉 `!` 同步运行, 或显式设置 sandbox.os_boundary.mode=off。")
    except (ImportError, OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
        return ("[已拦截] 后台命令 OS 边界判定不可用, fail-closed 拒绝执行\n"
                f"原因: 边界自检异常 ({type(exc).__name__}); 不回落裸跑")
    # B2: 后台子进程环境脱敏 (SECRET_HINTS 抹敏感键) + 补 TUAN_WORKSPACE
    from ..core.security_utils import sanitize_env
    bg_env = sanitize_env()
    bg_env["TUAN_WORKSPACE"] = getattr(ctx, "workspace", "") or ""
    try:
        job = run_in_background(body, cwd=getattr(ctx, "workspace", None) or None,
                                timeout=timeout or None, env=bg_env)
    except ValueError as exc:
        return f"[错误] {safe_exception_text(exc)}"
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 后台命令启动失败: {safe_exception_text(exc)}"
    return (f"[后台已启动] job={job.job_id} (pid={job.pid}) status=running\n"
            f"命令: {body}\n"
            f"该命令在后台执行, 不阻塞当前回合。用 bg_shell 工具 (action=status) "
            f"查看进度、action=logs 取输出、action=wait 阻塞等它结束、action=cancel 终止。")

bg_shell_action_prop = {
    "type": "string",
    "enum": ["status", "logs", "wait", "cancel", "list", "prune"],
    "description": "status=查状态/logs=取尾/wait=等待/cancel=终止/list=列/prune=清",
}


def run_bg_shell(ctx: ToolContext, action: str = "status", job_id: str = "",
                 lines: int = 20, timeout: float = 0, offset: int = 0) -> str:
    """后台 shell 控制工具: 查询/取回/等待/取消用 `!` 启动的后台命令。"""
    action = (action or "status").lower()
    manager = get_manager()
    try:
        if action == "list":
            view = manager.status_dict()
            if not view.get("ok"):
                return f"[错误] {view.get('error')}"
            parts = [f"后台任务共 {view['total']} 个 (按状态: {view['by_status']}; "
                     f"运行中 {view['running']}/{view['max_running'] or '不限'}):"]
            for j in view["jobs"]:
                parts.append(
                    f"  {j['job_id']:<14} {j['status']:<9} returncode={j.get('returncode')} "
                    f"elapsed={j['elapsed']}s  {j['command'][:70]}")
            return "\n".join(parts) if len(parts) > 1 else "[后台] 暂无后台任务"

        if action == "prune":
            removed = manager.prune_disk()
            manager.prune_finished()
            return f"[已清理] 移除了 {removed} 个已结束后台任务的磁盘占位"

        if not job_id:
            return "[错误] bg_shell status/logs/wait/cancel 需提供 job_id (可用 action=list 查看)"

        if action == "status":
            view = manager.status_dict(job_id, tail=0)
            if not view.get("ok"):
                return f"[错误] {view.get('error')}"
            return (f"job={view['job_id']} status={view['status']} "
                    f"returncode={view.get('returncode')} elapsed={view['elapsed']}s "
                    f"pid={view.get('pid')}\n命令: {view['command']}"
                    + (f"\n结果:{view.get('returncode')}" if view["status"] in ("done",) else ""))

        if action == "logs":
            if offset > 0:
                view = manager.tail_since(job_id, offset=offset, limit=max(1, int(lines)))
                if not view.get("ok"):
                    return f"[错误] {view.get('error')}"
                body = view["text"]
                head = (f"job={job_id} status={view['status']} (offset={offset} "
                        f"之后新增 {len(body)} 行):")
                marker = f"\n(next_offset={view['next_offset']})"
                return (f"{head}\n{body or '(暂无新输出)'}{marker}"
                        if body else f"{head}\n(暂无新输出)\n(next_offset={view['next_offset']})")
            body = manager.tail(job_id, max(1, int(lines)))
            st = manager.status_dict(job_id)
            head = f"job={job_id} status={st.get('status')} (最近 {max(1, int(lines))} 行):"
            return f"{head}\n{body}" if body else f"{head}\n(暂无输出)"

        if action == "wait":
            job = manager.get(job_id)
            if job is None:
                return f"[错误] 后台任务 {job_id} 未找到"
            job = manager.wait(job_id, timeout=timeout or None)
            tail = job.tail(max(1, int(lines)))
            head = (f"job={job_id} 已结束, status={job.status} "
                    f"returncode={job.returncode} elapsed={job.to_dict()['elapsed']}s")
            return f"{head}\n最近输出:\n{tail}" if tail else head

        if action == "cancel":
            ok = manager.cancel(job_id)
            return f"[已终止] {job_id}" if ok else f"[错误] job={job_id} 不存在或已结束"
        return f"[错误] 未知 action: {action}"
    except Exception as exc:  # noqa: BLE001
        return f"[错误] bg_shell 执行异常: {safe_exception_text(exc)}"


class ShellPlugin(Plugin):
    name = "tools.shell"
    provides = []
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        config = kernel.get("config")
        if config and not config.get("tools.shell.enabled", True):
            return
        registry = kernel.require("tool_registry")
        need_confirm = not config or config.get("tools.shell.require_confirm", True)
        registry.register(Tool(
            name="run_shell",
            description="在工作区执行 shell 命令, 返回退出码与输出。执行前经最小影响半径安全护栏静态评分, critical 级自动拦截。命令以 ! 开头时在后台异步执行, 并配合 bg_shell 工具查询。",
            parameters={
                "type": "object",
                "properties": {
                    "command": string_prop("命令 (以 ! 开头则后台异步执行)"),
                    "timeout": {"type": "integer", "description": "超时秒数 (可选)"},
                },
                "required": ["command"],
            },
            handler=run_shell,
            dangerous=need_confirm,
            group="shell",
        ))
        # 后台 shell 控制工具: 只读/控制, 不要求确认 (启动命令本身已在 run_shell 按危险度确认)
        registry.register(Tool(
            name="bg_shell",
            description="控制用 `! 命令` 后台启动的 shell 任务: 查列表/查状态/取输出尾部/阻塞等待/终止。",
            parameters={
                "type": "object",
                "properties": {
                    "action": bg_shell_action_prop,
                    "job_id": string_prop("后台任务 id (status/logs/wait/cancel 需要)"),
                    "lines": {"type": "integer", "description": "logs/wait 取输出的行数 (默认 20)"},
                    "timeout": {"type": "number", "description": "wait 阻塞的超时秒数 (0=无限)"},
                    "offset": {"type": "integer", "description": "logs 增量跟随: 只读 offset 行之后的输出 (默认 0=取末尾等价最近)"},
                },
                "required": ["action"],
            },
            handler=run_bg_shell,
            dangerous=False,
            group="shell",
        ))
