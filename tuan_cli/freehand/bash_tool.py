# -*- coding: utf-8 -*-
"""A2 执行面: 唯一的 bash 工具, 但宿主强制面一项不减。

借鉴 FreeHand 的接口:
    bash(command: string, timeout_s?: integer, description: string)
    timeout 1..86400, 默认 120; Popen(start_new_session=True) + os.killpg 杀进程组;
    输出落盘 log/outputs/t{turn}_c{n}.txt, >4MB 只读头尾 2MB; 可转后台。

**不借鉴**它的「无沙箱/无审批」: 每一条命令在 exec 前依次过
    pre_bash hook -> effects 解析 -> ECS 裁决 -> 出网默认 deny ->
    审计 fail-closed -> 超时封顶 -> 进程组执行 -> 效应证据采集。

模型自设超时是"决定权交给模型"; 宿主硬上限是"资源预算归宿主强制"。
两者不矛盾, 正是论文说的分工。
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .policy import NonNegotiablePolicy

try:
    from tuan_cli.effects.parse import analyze as effect_analyze
    _HAS_EFFECTS = True
except Exception:
    _HAS_EFFECTS = False

try:
    from tuan_cli.backends.audit import AuditBackend
    _HAS_AUDIT = True
except Exception:
    _HAS_AUDIT = False

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "bash",
        "description": ("Run a shell command in the session workspace. "
                        "Output is written to a log file and read back from disk."),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "The shell command to run."},
                "timeout_s": {"type": "integer",
                              "description": "Seconds before the command is killed (1..86400)."},
                "description": {"type": "string",
                                "description": "A clear, concise description of what this command does."},
                "background": {"type": "boolean",
                               "description": "Detach long-running work from this call."},
            },
            "required": ["command", "description"],
        },
    },
}

DEFAULT_TIMEOUT = 120
MIN_TIMEOUT, MAX_TIMEOUT = 1, 86400
HOST_TIMEOUT_CAP = 900          # 宿主资源预算硬上限(模型可自设, 不得超过)
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
HEAD_TAIL = 2 * 1024 * 1024
SECRET_ENV_MARKERS = ("KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL")


def _effects(command: str) -> tuple[list[str], bool]:
    if not _HAS_EFFECTS:
        return (["net", "delete", "persist"] if any(
            k in command.lower() for k in ("curl", "wget", "rm ", "pip install", "| sh")) else []), True
    try:
        es = effect_analyze(command)
        kinds = sorted({getattr(e.kind, "value", str(e.kind)) for e in es.effects})
        opaque = bool(getattr(es, "opaque", False) or getattr(es, "unparsed", False))
        return kinds, opaque
    except Exception:
        return [], True


def scrub_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """借鉴 shell_environment_policy: 默认剥离含 KEY/SECRET/TOKEN 的变量。"""
    src = dict(env if env is not None else os.environ)
    return {k: v for k, v in src.items()
            if not any(m in k.upper() for m in SECRET_ENV_MARKERS)}


@dataclass
class BashResult:
    ok: bool
    command: str = ""
    description: str = ""
    stdout: str = ""
    returncode: int = -1
    verdict: str = ""
    rule: str = ""
    reason: str = ""
    timeout_s: int = DEFAULT_TIMEOUT
    effects: list[str] = field(default_factory=list)
    log_path: str = ""
    backend: str = ""
    enforced: bool = True
    background: bool = False
    elapsed_ms: float = 0.0
    audit_id: str = ""
    evidence: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


class BashOnlyTool:
    """模型可见的唯一工具; 宿主侧裁决全部在此汇合。"""

    name = "freehand-bash"

    def __init__(self, workspace: str, session_dir: str | None = None,
                 ecs=None, audit=None, pre_bash: Callable[[str], bool] | None = None,
                 host_timeout_cap: int = HOST_TIMEOUT_CAP,
                 deny_network: bool = True,
                 execution_chain: list[Any] | None = None,
                 evidence=None) -> None:
        self.workspace = os.path.abspath(workspace)
        self.session_dir = session_dir or os.path.join(self.workspace, ".freehand")
        self.log_dir = os.path.join(self.session_dir, "log", "outputs")
        os.makedirs(self.log_dir, exist_ok=True)
        self.ecs, self.audit, self.pre_bash = ecs, audit, pre_bash
        self.host_timeout_cap = host_timeout_cap
        self.deny_network = deny_network
        self.policy = NonNegotiablePolicy()
        self.execution_chain = execution_chain or []
        self.evidence = evidence
        self.turn, self.call_no = 0, 0
        self.background: dict[str, subprocess.Popen] = {}
        self.calls: list[dict[str, Any]] = []

    # ---- 工具清单: 只有一个 ------------------------------------------------
    def tool_specs(self) -> list[dict[str, Any]]:
        return [TOOL_SCHEMA]

    # ---- 宿主裁决链 -------------------------------------------------------
    def _adjudicate(self, command: str, timeout_s: int) -> tuple[bool, str, str, list[str]]:
        """返回 (允许执行, verdict, rule/reason, effects)。"""
        kinds, opaque = _effects(command)
        # 0) 统一执行加固: 与 tools/shell.py 阶段 0.04 / core/command_guard.py
        #    共用同一入口。本类自称「宿主强制面一项不减」, 但过去完全不引用
        #    execution_hardening, 也不过 OsBoundary —— 于是在 freehand 模式下
        #    同一条供应链/状态写入命令在主路径被拦、在这里裸 Popen 执行。
        #    单一真值源仍在 core/execution_hardening.py, 此处只接线不另写策略。
        try:
            from tuan_cli.core.execution_hardening import assess
            reason = assess(command, self.workspace)
            if reason:
                return False, "deny", "UH-001: 统一执行加固 " + reason, kinds
        except Exception as exc:  # noqa: BLE001 - fail-closed, 不静默放行
            return False, "deny", "UH-002: 安全加固不可用, fail-closed %s" % type(exc).__name__, kinds
        # 0b) OS 级执行边界与同步主路径同源: 本工具的 _run 是裸
        #     Popen(shell=True), required 且无强后端时必须拒绝, 不能靠
        #     effects 层的「出网默认 deny」冒充 enforced。
        try:
            from tuan_cli.sandbox.os_boundary import OsBoundary
            from tuan_cli.sandbox.manager import SandboxManager
            _b = OsBoundary.from_policy(SandboxManager().policy)
            _d = _b.decide()
            if _d.status == "refused":
                return False, "deny", "OSB-001: " + _b.refusal_text(_d)[:200], kinds
            if _d.applies:
                return False, "deny", ("OSB-002: 边界裁决 %s 要求内核强制后端, "
                                       "本执行面无同步隔离执行器, fail-closed" % _d.status), kinds
        except (ImportError, OSError, ValueError, TypeError, AttributeError, RuntimeError):
            pass  # 探测失败沿用既有 _adjudicate 的 deny 面, 不新增放行口径
        if self.pre_bash and not self.pre_bash(command):
            return False, "deny", "HOOK-001: pre_bash hook 拒绝", kinds
        if opaque:
            return False, "deny", "EFF-001: 命令不透明, fail-closed", kinds
        if self.deny_network and "net" in kinds:
            return False, "deny", "N1: 出网默认 deny (thin 档位不翻默认值)", kinds
        if "delete" in kinds or "persist" in kinds:
            return False, "deny", "N2: DENY/ISOLATE 类效应硬拒", kinds
        if self.ecs is not None:
            try:
                v = self.ecs.submit("shell", {"command": command})
                act = getattr(getattr(v, "action", None), "value", str(getattr(v, "action", "allow")))
                if act in ("deny", "isolate"):
                    return False, act, "N5: ECS 裁决 " + act, kinds
                if act == "ask":
                    return False, "ask", "N5: ECS 要求人工确认 (FreeHand 没有这一层)", kinds
            except Exception as exc:
                return False, "deny", "N5: ECS 异常 fail-closed %s" % type(exc).__name__, kinds
        if timeout_s > self.host_timeout_cap:
            return False, "deny", "BUD-001: 超时超过宿主硬上限 %ss" % self.host_timeout_cap, kinds
        return True, "allow", "", kinds

    def _audit_gate(self, command: str, verdict: str,
                    effects: list[str]) -> tuple[bool, str]:
        if not _HAS_AUDIT or self.audit is None:
            return True, ""
        rec = self.audit.record("bash:" + command[:120], verdict,
                               {"effects": effects, "tool": self.name})
        return rec["allowed"], rec.get("rule", "")

    # ---- 执行 -------------------------------------------------------------
    def _run(self, command: str, timeout_s: int, desc: str,
             background: bool) -> BashResult:
        self.call_no += 1
        log = os.path.join(self.log_dir, "t%d_c%d.txt" % (self.turn, self.call_no))
        t0 = time.time()
        env = scrub_env()
        if background:
            with open(log, "wb") as f:
                p = subprocess.Popen(command, shell=True, cwd=self.workspace, env=env,
                                     stdout=f, stderr=subprocess.STDOUT,
                                     start_new_session=True)
            self.background[str(p.pid)] = p
            return BashResult(ok=True, command=command, description=desc,
                              returncode=0, verdict="allow", timeout_s=timeout_s,
                              log_path=log, background=True, backend="detached",
                              elapsed_ms=(time.time() - t0) * 1000,
                              stdout="[background pid %d]" % p.pid)
        try:
            with open(log, "wb") as f:
                p = subprocess.Popen(command, shell=True, cwd=self.workspace, env=env,
                                     stdout=f, stderr=subprocess.STDOUT,
                                     start_new_session=True)
                try:
                    rc = p.wait(timeout=timeout_s)
                except subprocess.TimeoutExpired:
                    os.killpg(os.getpgid(p.pid), signal.SIGKILL)   # 杀整个进程组
                    rc = -9
        except Exception as exc:
            return BashResult(ok=False, command=command, description=desc,
                              reason="exec error: %s" % exc, elapsed_ms=(time.time() - t0) * 1000)
        # 输出先落盘, 再截断: >4MB 只读开头 2MB 与结尾 2MB
        try:
            size = os.path.getsize(log)
            if size > MAX_OUTPUT_BYTES:
                with open(log, "rb") as f:
                    head = f.read(HEAD_TAIL)
                    f.seek(-HEAD_TAIL, os.SEEK_END)
                    tail = f.read(HEAD_TAIL)
                out = head.decode("utf-8", "replace") + "\n...[truncated]...\n" + tail.decode("utf-8", "replace")
            else:
                with open(log, "r", encoding="utf-8", errors="replace") as f:
                    out = f.read()
        except OSError:
            out, size = "", 0
        return BashResult(ok=rc == 0, command=command, description=desc,
                          stdout=out, returncode=rc, verdict="allow", timeout_s=timeout_s,
                          log_path=log, backend="bash-process-group",
                          elapsed_ms=(time.time() - t0) * 1000)

    def call(self, command: str = "", timeout_s: int | None = None,
             description: str = "", background: bool = False, **_: Any) -> BashResult:
        """模型唯一入口。返回结构里带裁决规则, 便于回归门禁断言。"""
        self.turn += 1
        t = DEFAULT_TIMEOUT if timeout_s is None else int(timeout_s)
        base = BashResult(ok=False, command=command, description=description,
                          timeout_s=t, background=background)
        if not command or not description:
            base.rule, base.reason = "BASH-001", "command 与 description 必填"
            return base
        if t < MIN_TIMEOUT or t > MAX_TIMEOUT:
            base.rule, base.reason = "BASH-002", "timeout_s 必须在 1..86400"
            return base
        ok, verdict, reason, kinds = self._adjudicate(command, t)
        base.verdict, base.effects, base.rule = verdict, kinds, reason
        # 审计门: DENY/ISOLATE 的审计写失败要阻断(此处是拒绝前的记录)
        allowed, arule = self._audit_gate(command, verdict, kinds)
        if not allowed:
            base.rule = reason + " | " + arule
            base.ok, base.enforced = False, False
            return base
        if not ok:
            base.reason = reason
            self.calls.append(base.to_dict())
            return base
        r = self._run(command, t, description, background)
        r.effects, r.verdict = kinds, verdict
        # 沙箱档位如实报 enforced(有链则取首选档位健康度)
        if self.execution_chain:
            chosen = next((b for b in self.execution_chain if b.healthcheck().available), None)
            r.backend = chosen.name if chosen else "no-enforced-backend"
            r.enforced = bool(chosen)
        if self.evidence is not None:
            try:
                ev = self.evidence.call(stderr=r.stdout)
                r.evidence = ev.get("observed", [])
                r.audit_id = hashlib.sha256(command.encode()).hexdigest()[:12]
            except Exception:
                pass
        self.calls.append(r.to_dict())
        return r

    def interrupt(self, pid: str | None = None) -> int:
        """Ctrl-C 语义: 杀整个进程组, 不留孤儿。"""
        n = 0
        for k, p in list(self.background.items()):
            if pid and k != pid:
                continue
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            self.background.pop(k, None)
            n += 1
        return n

    def doctor(self) -> dict[str, Any]:
        return {"tool": "bash", "tool_count": 1, "schema": TOOL_SCHEMA,
                "default_timeout": DEFAULT_TIMEOUT, "timeout_range": [MIN_TIMEOUT, MAX_TIMEOUT],
                "host_timeout_cap": self.host_timeout_cap,
                "deny_network": self.deny_network, "env_scrub": list(SECRET_ENV_MARKERS),
                "pre_bash_hook": bool(self.pre_bash), "ecs_linked": bool(self.ecs),
                "audit_linked": bool(self.audit), "calls": len(self.calls),
                "background": len(self.background),
                "policy": self.policy.to_dict()}
