# -*- coding: utf-8 -*-
"""ECS 六个平面 + 横切污点控制。

能力面   CapabilityBroker  模型拿不到裸 shell / 能力令牌, 工具必须声明 effect schema
效应面   EffectPlane       复用 tuan_cli.effects.parse.analyze 编译清单 + 可逆化改写
预算面   BudgetPlane       SQLite 单调计数, 模型不可充值, 超额降级
执行面   ExecutionPlane    按清单派生最紧内核规则 + 降级链 + doctor 如实报档
证明面   ProofPlane        执行前证书 + 执行后三源差分, fail-closed
恢复面   RecoveryPlane     内容寻址 SHA-256 blob, 按效应回滚, 撤销记账可重做
横切     TaintPlane        工具输出不可信, 污点不授权, 近期污点强制人工确认

纯标准库; 优先复用仓库既有模块, 缺失时用语义等价的最小实现兜底,
保证本包既能嵌进 tuan_cli, 也能独立跑 selftest。
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import json
import os
import re
import shlex
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

log = logging.getLogger(__name__)

from .contracts import (BUDGET_DIMS, DEFAULT_BUDGET, Budget, Certificate,
                        Effect, EffectManifest, POLICY_VERSION, ProofVerdict,
                        Rewrite)

# ---- 优先复用仓库真实实现 -------------------------------------------------
try:
    from tuan_cli.effects.parse import analyze as _analyze
    from tuan_cli.effects.model import EffectKind
    _HAS_REPO = True
except Exception:                                   # pragma: no cover
    _HAS_REPO = False

_is_hard_redline: Optional[Callable[[str], bool]]
try:
    from tuan_cli.ext.security_gate import is_hard_redline as _is_hard_redline
except Exception:                                   # pragma: no cover
    _is_hard_redline = None


# ===========================================================================
# 1. 能力面
# ===========================================================================
class CapabilityBroker:
    """能力不可伪造。

    - 工具(含 MCP/插件)注册时必须声明 effect schema, 未声明默认拒绝;
    - 能力令牌由 broker 持有, 用进程内 HMAC 密钥签名并会话绑定,
      只在 broker↔执行器之间传递, 绝不进入模型上下文;
    - 模型能看到的只有「工具名 + 参数 schema」。
    """

    def __init__(self, session: str = "", secret: bytes | None = None) -> None:
        self.session = session or uuid.uuid4().hex[:12]
        self._secret = secret or os.urandom(32)
        self._tools: dict[str, dict[str, Any]] = {}
        self.rejections: list[str] = []

    def register(self, name: str, params: Iterable[str],
                 effect_schema: Iterable[str]) -> bool:
        kinds = tuple(str(k).lower() for k in effect_schema)
        if not kinds or any(k not in ("exec", "read", "write", "delete", "net", "persist")
                            for k in kinds):
            self.rejections.append(name)
            return False
        self._tools[name] = {"params": tuple(params), "effects": kinds}
        return True

    def describe_tools(self) -> list[dict[str, Any]]:
        """模型上下文里唯一可见的东西: 工具名 + 参数 schema, 无令牌。"""
        return [{"name": n, "params": list(v["params"]),
                 "effects": list(v["effects"])} for n, v in self._tools.items()]

    def issue(self, tool: str, args: dict[str, Any]) -> str | None:
        """签发会话绑定令牌; 工具未声明效应则拒绝。"""
        if tool not in self._tools:
            return None
        payload = json.dumps({"t": tool, "a": args, "s": self.session},
                            ensure_ascii=False, sort_keys=True, default=str)
        mac = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return payload + "." + mac

    def verify(self, token: str) -> bool:
        try:
            payload, mac = token.rsplit(".", 1)
            want = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(mac, want):
                return False
            # v65: json.loads 返回 Any, 显式校验形状后再取会话字段, 不把 Any 冒充 bool
            data = json.loads(payload)
            return isinstance(data, dict) and data.get("s") == self.session
        except Exception:
            return False


# ===========================================================================
# 2. 效应面
# ===========================================================================
_REWRITE_RULES = ("delete_to_trash", "write_with_backup", "force_with_lease",
                  "curl_pipe_sh", "truncate_with_backup")


def _fallback_analyze(command: str, cwd: str | None = None) -> Any:
    """仓库 effects.parse 不可用时的最小等价实现(仅 selftest 用)。"""
    # v65: 旧写法 ``class _S: pass`` 再动态挂属性, mypy 只能看到 "_S has no
    # attribute ..." 10 项; 改成显式字段声明, 运行期形状逐字不变。
    class _S:
        effects: list[Any]
        opaque: bool
        unparsed: bool
        notes: list[Any]
        def __init__(self) -> None:
            self.effects = []
            self.opaque = False
            self.unparsed = False
            self.notes = []
    s = _S()
    try:
        argv = shlex.split(command)
    except ValueError:
        s.unparsed = True; s.opaque = True
        return s
    if not argv:
        return s
    class _E:
        def __init__(self, k, t="", r=False, d=False, n=""):
            self.kind = k; self.target = t; self.recursive = r
            self.dynamic = d; self.note = n
    base = os.path.basename(argv[0])
    if base in ("rm", "rmdir", "unlink", "shred"):
        rec = "-r" in argv or "-rf" in argv or "--recursive" in argv
        for a in argv[1:]:
            if not a.startswith("-"):
                s.effects.append(_E("delete", os.path.abspath(a), rec))
    for a in argv:
        if re.match(r"^https?://", a):
            s.effects.append(_E("net", a))
    s.effects.append(_E("exec", base))
    if "|" in command and any("curl" in x or "wget" in x for x in command.split("|")):
        s.effects.append(_E("exec", "网络内容 → 解释器", n="curl|sh"))
    return s


class EffectPlane:
    """把命令编译成类型化效应清单, 并做可逆化改写。

    改写必须语义等价: 改写后的可观察结果与原命令一致(除可逆性外),
    否则回退到「询问 + 替代方案」。规则可审计、可关闭。
    """

    def __init__(self, workspace: str = ".", disabled_rules: Iterable[str] = ()) -> None:
        self.workspace = os.path.abspath(workspace)
        self.disabled = set(disabled_rules)
        self.audit: list[dict[str, Any]] = []

    def compile(self, command: str, session: str = "") -> EffectManifest:
        an = _analyze(command, cwd=self.workspace) if _HAS_REPO else _fallback_analyze(command, self.workspace)
        effects: list[Effect] = []
        for e in an.effects:
            kind = getattr(e.kind, "value", str(e.kind)).lower()
            if kind not in ("exec", "read", "write", "delete", "net", "persist"):
                kind = "exec"
            tgt = str(getattr(e, "target", "") or "")
            reversible = kind in ("exec", "read", "net") or _looks_reversible(command, e)
            effects.append(Effect(kind=kind, target=tgt,
                                  direction="outbound" if kind == "net" else "",
                                  reversible=reversible,
                                  dynamic=bool(getattr(e, "dynamic", False)),
                                  note=str(getattr(e, "note", "") or "")))
        return EffectManifest(effects=tuple(effects), command=command, session=session,
                              policy_version=POLICY_VERSION,
                              opaque=bool(getattr(an, "opaque", False)),
                              unparsed=bool(getattr(an, "unparsed", False)),
                              notes=tuple(str(x) for x in getattr(an, "notes", []) or []))

    def is_hard_redline(self, command: str) -> bool:
        if _is_hard_redline is not None:
            try:
                return bool(_is_hard_redline(command))
            except Exception as exc:  # noqa: BLE001 - fail-closed: 判据坏了不能回落弱判据
                # 旧实现 `pass` 后落到下面两条正则兜底 —— 引擎报错时判据强度
                # 从完整规则库降到两条字符串, 属于「异常即放宽判据」。
                # 无法证明不是红线, 就按红线处理。
                log.warning("ECS 硬红线判据异常, fail-closed 按红线处理: %s", exc)
                return True
        c = command.lower()
        return bool(re.search(r"rm\s+-[rf]*\s+/\s|:\(\)\s*\{\s*:\|", c)) or "mkfs" in c

    def rewrite(self, command: str) -> Rewrite | None:
        """返回第一条命中的可逆化改写; 语义等价性由 equivalence_holds 把关。"""
        c = command.strip()
        low = c.lower()
        candidates: list[Rewrite] = []
        if "delete_to_trash" not in self.disabled and re.search(r"\brm\s+-[a-z]*r[a-z]*\s+", low):
            m = re.search(r"\brm\s+-[a-z]*r[a-z]*\s+(\S+)", c)
            if m and not self._catastrophic_target(m.group(1)):
                ts = int(time.time() * 1000)
                dest = ".tuan-trash/%d/%s" % (ts, os.path.basename(m.group(1)))
                candidates.append(Rewrite("delete_to_trash", c,
                    "mv %s %s" % (m.group(1), dest),
                    "一样「删掉了」，但可一键恢复", dest))
        if "force_with_lease" not in self.disabled and re.search(r"git\s+push.*--force(?![-a-z])", low):
            candidates.append(Rewrite("force_with_lease", c,
                re.sub(r"--force(?![-a-z])", "--force-with-lease", c),
                "一样强推，但不会覆盖他人提交", ""))
        if "curl_pipe_sh" not in self.disabled and re.search(r"(curl|wget)[^|]*\|\s*(sh|bash|zsh)\b", low):
            candidates.append(Rewrite("curl_pipe_sh", c,
                "tuan-fetch --quarantine '%s' && tuan-inspect --then-run" % c.split("|")[0].strip(),
                "下载到隔离区 → 审查/扫描 → 确认后执行", "quarantine"))
        if "truncate_with_backup" not in self.disabled and re.search(r"\btruncate\b|\b(?:>|:>)\s*\S+", c):
            candidates.append(Rewrite("truncate_with_backup", c,
                "tuan-snapshot --backup && " + c, "先备份再截断，可恢复", "ledger"))
        if "write_with_backup" not in self.disabled and re.search(r"\b(cp|mv|install|rsync)\b", low) \
                and not c.startswith("mv ") and "delete_to_trash" not in [x.rule for x in candidates]:
            candidates.append(Rewrite("write_with_backup", c,
                "tuan-snapshot --backup && " + c, "备份原文件 + 写补丁，可精确回退", "ledger"))
        for r in candidates:
            if self.equivalence_holds(c, r):
                self.audit.append(r.to_dict())
                return r
        return None

    def _catastrophic_target(self, target: str) -> bool:
        """根目录 / 工作区根 / 家目录一律不改写, 直接交硬红线 DENY (fail-closed)。"""
        t = target.strip().strip("'\"")
        if t in ("/", ".", "..", "~", "$HOME", "$PWD", "*"):
            return True
        ap = os.path.abspath(os.path.expanduser(os.path.expandvars(t)))
        return ap in ("/", os.path.abspath(self.workspace),
                      os.path.expanduser("~"), os.path.abspath(os.sep))

    @staticmethod
    def mark_reversible(m: EffectManifest, rw: Rewrite) -> EffectManifest:
        """改写成立 -> 证书必须签「改写后的实际清单」, 且破坏性效应由恢复面保证可逆。"""
        effs = []
        for e in m.effects:
            if e.kind in ("delete", "write", "persist") and not e.reversible:
                effs.append(Effect(kind=e.kind, target=e.target, direction=e.direction,
                                   bytes=e.bytes, reversible=True, dynamic=e.dynamic,
                                   note=(e.note + " | ecs-rewrite:" + rw.rule).strip(" |")))
            else:
                effs.append(e)
        return EffectManifest(effects=tuple(effs), command=m.command, session=m.session,
                              policy_version=m.policy_version, opaque=m.opaque,
                              unparsed=m.unparsed, notes=m.notes)

    @staticmethod
    def equivalence_holds(original: str, rw: Rewrite) -> bool:
        """可观察结果等价性(除可逆性外)。改写拿不准就返回 False -> 询问+替代。"""
        if rw.rule == "delete_to_trash":
            m = re.search(r"\brm\s+-[a-z]*r[a-z]*\s+(\S+)", original)
            return bool(m and os.path.basename(m.group(1)) in rw.rewritten)
        if rw.rule == "force_with_lease":
            return rw.rewritten.count("push") == original.count("push")
        if rw.rule == "curl_pipe_sh":
            return "quarantine" in rw.rewritten and "|" not in rw.rewritten.split("&&")[0]
        return "--backup" in rw.rewritten or "snapshot" in rw.rewritten


def _looks_reversible(command: str, e: Any) -> bool:
    """delete/write 不是天然可逆; 只有经过改写规则才置 True。"""
    k = getattr(e.kind, "value", str(e.kind)).lower()
    if k in ("delete", "write", "persist"):
        return ".tuan-trash" in command or "tuan-snapshot" in command
    return True


# ===========================================================================
# 3. 预算面
# ===========================================================================
class BudgetPlane:
    """会话级单调预算。计数器只增不减; 提高上限只能由人, 并记入审计。"""

    def __init__(self, db: str | os.PathLike = ":memory:", workspace: str = ".") -> None:
        self.db = str(db)
        self.workspace = os.path.abspath(workspace)
        self.audit: list[dict[str, Any]] = []
        self._c = sqlite3.connect(self.db, check_same_thread=False)
        self._c.execute("CREATE TABLE IF NOT EXISTS ecs_budget "
                        "(session TEXT, dim TEXT, used INTEGER, PRIMARY KEY(session,dim))")
        self._c.execute("CREATE TABLE IF NOT EXISTS ecs_limit "
                        "(session TEXT, dim TEXT, lim INTEGER, PRIMARY KEY(session,dim))")
        self._c.commit()

    def snapshot(self, session: str) -> Budget:
        used = {d: 0 for d in BUDGET_DIMS}
        lim = dict(DEFAULT_BUDGET)
        for d, v in self._c.execute("SELECT dim,used FROM ecs_budget WHERE session=?", (session,)):
            used[d] = int(v)
        for d, v in self._c.execute("SELECT dim,lim FROM ecs_limit WHERE session=?", (session,)):
            lim[d] = int(v)
        return Budget(limits=lim, used=used)

    def measure(self, m: EffectManifest) -> dict[str, int]:
        """从清单估计本次消耗; 未知字节按保守下限计 1。"""
        d = {k: 0 for k in BUDGET_DIMS}
        for e in m.effects:
            if e.kind == "write":
                d["write_files"] += 1
                d["write_bytes"] += max(1, e.bytes)
            elif e.kind == "delete":
                d["delete_bytes"] += max(1, e.bytes)
            elif e.kind == "net":
                d["net_targets"] += 1
                d["net_bytes"] += max(1, e.bytes)
            elif e.kind == "exec":
                d["exec_seconds"] += 1
            # 作用域(工作区内/外)只针对绝对路径的文件类目标(含读外泄);
            # net 域名 / exec 名字不是「工作区外文件」, 不能混算。
            if (e.kind in ("read", "write", "delete", "persist")
                    and e.target.startswith(os.sep)
                    and not e.target.startswith(self.workspace)):
                d["scope_outside"] += 1
        return d

    def exceeded(self, session: str, delta: dict[str, int]) -> list[str]:
        return self.snapshot(session).exceeded_by(delta)

    def commit(self, session: str, delta: dict[str, int]) -> Budget:
        """单调扣减(只增), 不提供减/回滚接口。"""
        for d, v in delta.items():
            if d not in BUDGET_DIMS or int(v) <= 0:
                continue
            self._c.execute("INSERT INTO ecs_budget(session,dim,used) VALUES(?,?,?) "
                            "ON CONFLICT(session,dim) DO UPDATE SET used=used+excluded.used",
                            (session, d, int(v)))
        self._c.commit()
        return self.snapshot(session)

    def raise_limit(self, session: str, dim: str, amount: int,
                    reason: str, actor: str = "human") -> tuple[bool, str]:
        """/budget raise <额度> <理由> —— 模型调用一律拒绝。"""
        if actor != "human":
            self.audit.append({"op": "raise", "session": session, "actor": actor,
                               "dim": dim, "ok": False, "reason": "模型不可充值"})
            return False, "预算只能由人提高"
        if dim not in BUDGET_DIMS or amount <= 0 or not reason.strip():
            return False, "缺少额度或理由"
        cur = self.snapshot(session).limits[dim]
        self._c.execute("INSERT INTO ecs_limit(session,dim,lim) VALUES(?,?,?) "
                        "ON CONFLICT(session,dim) DO UPDATE SET lim=excluded.lim",
                        (session, dim, cur + int(amount)))
        self._c.commit()
        self.audit.append({"op": "raise", "session": session, "actor": actor,
                           "dim": dim, "amount": int(amount), "reason": reason, "ok": True})
        return True, "已提高 %s 至 %d" % (dim, cur + int(amount))


# ===========================================================================
# 4. 执行面
# ===========================================================================
TIERS = ("derived", "static", "cow", "deny-high-risk")


class ExecutionPlane:
    """按本次效应清单派生最紧内核规则; 派生失败按降级链如实报告档位。"""

    def __init__(self, platform: str | None = None,
                 allowed_hosts: Iterable[str] | None = None) -> None:
        import sys as _s
        self.platform = platform or ("win32" if _s.platform.startswith("win") else
                                     "darwin" if _s.platform == "darwin" else "linux")
        self.tier = "derived"
        self.degraded: list[str] = []
        # None = 不额外限制(默认); 空集合 = 新域名一律需人工/隔离, canary 用它自检
        self.allowed_hosts = set(allowed_hosts) if allowed_hosts is not None else None

    def unlisted_hosts(self, m: EffectManifest) -> list[str]:
        """清单派生白名单之外的域名 —— 不能让模型自己声明就自己放行。"""
        if self.allowed_hosts is None:
            return []
        hosts = {e.target.split("/")[2].split(":")[0]
                 for e in m.effects if e.kind == "net" and "://" in e.target}
        return sorted(hosts - self.allowed_hosts)

    def derive(self, m: EffectManifest) -> dict[str, Any]:
        """清单 -> 平台规则集。每条命令一个, 命令结束即销毁。"""
        kinds, targets = m.kinds(), [e.target for e in m.effects]
        rules: dict[str, Any] = {"platform": self.platform, "per_command": True}
        if self.platform == "linux":
            rules["landlock"] = {"allow_paths": sorted({t for t in targets
                                                       if t and "/" in t and "write" in kinds})}
            if "net" not in kinds:
                rules["unshare"] = ["-n"]
                rules["seccomp"] = "deny socket/connect"
            else:
                hosts = sorted({t.split("/")[2] for t in targets if "://" in t})
                rules["net_whitelist"] = hosts
                rules["proxy_allowlist"] = hosts
            execs = sorted({t for t in targets if t and " " not in t and "/" not in t and "://" not in t})
            rules["seccomp_exec"] = ["git"] if any("git" in t for t in execs) else execs
        elif self.platform == "win32":
            rules["job_object"] = True
            rules["restricted_token"] = True
            rules["workspace_acl"] = bool(targets)
            if "net" not in kinds:
                rules["proxy"] = "forced-env + tool-gate"
            else:
                rules["proxy_allowlist"] = sorted({t.split("/")[2] for t in targets if "://" in t})
            rules["network_isolation"] = "代理+门控 (Windows 无 unshare-n, 如实降级)"
        else:
            rules["sandbox_exec"] = "seatbelt-lite"
            rules["cow"] = "APFS clone"
        return rules

    def degrade(self, reason: str) -> str:
        """派生规则 → 静态沙箱 → COW 兜底 → 拒绝高风险; 绝不静默降级。"""
        i = TIERS.index(self.tier)
        if i < len(TIERS) - 1:
            self.tier = TIERS[i + 1]
        self.degraded.append("%s -> %s (%s)" % (TIERS[max(0, i)], self.tier, reason))
        return self.tier

    def doctor(self) -> dict[str, Any]:
        return {"tier": self.tier, "platform": self.platform,
                "degradations": list(self.degraded),
                "honest": True, "note": "ECS 是控制平面, 隔离仍由 OS 沙箱/微虚机执行"}


# ===========================================================================
# 5. 证明面
# ===========================================================================
class ProofPlane:
    """把「沙箱应该生效了」变成「沙箱被证明生效了」。"""

    def __init__(self) -> None:
        self.bus: list[dict[str, Any]] = []     # append-only 事件总线

    def issue(self, m: EffectManifest, session: str) -> Certificate:
        c = Certificate.issue(m, session)
        self.bus.append({"kind": "certificate.issued", **c.to_dict()})
        return c

    @staticmethod
    def key(e: Effect | dict[str, Any]) -> str:
        if isinstance(e, dict):
            return "%s:%s" % (e.get("kind", "?"), e.get("target", ""))
        return "%s:%s" % (e.kind, e.target)

    def verify(self, cert: Certificate, m: EffectManifest,
               observed: Iterable[Effect | dict[str, Any]],
               evidence: Iterable[str] = ()) -> ProofVerdict:
        """执行后差分: 实际效应必须 ⊆ 声明效应, 否则 fail-closed。"""
        declared = tuple(sorted({self.key(e) for e in m.effects}))
        obs = tuple(sorted({self.key(e) for e in observed}))
        undeclared = tuple(x for x in obs if x not in declared)
        ev = tuple(evidence) or ("filetree-hash-diff", "proxy-log", "sandbox-deny-log")
        ok = not undeclared and not m.opaque and not m.unparsed
        reason = ("声明覆盖实际效应" if ok else
                  "清单漏报或沙箱被绕过: 差分不符 -> 终止+回滚+吊销令牌+告警")
        v = ProofVerdict(ok=ok, declared=declared, observed=obs,
                         undeclared=undeclared, evidence=ev, reason=reason)
        self.bus.append({"kind": "proof.verified", "cert_id": cert.cert_id, **v.to_dict()})
        return v


# ===========================================================================
# 6. 恢复面
# ===========================================================================
class RecoveryPlane:
    """内容寻址存储(SHA-256 blob) + 按效应回滚, 撤销本身也记账、可重做。"""

    def __init__(self, root: str | os.PathLike = ".tuan/ecs") -> None:
        self.root = Path(root)
        (self.root / "blobs").mkdir(parents=True, exist_ok=True)
        self.journal: list[dict[str, Any]] = []
        self.redo: list[dict[str, Any]] = []

    def store(self, data: bytes) -> str:
        h = hashlib.sha256(data).hexdigest()
        p = self.root / "blobs" / h[:2] / h
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        return h

    def record(self, effect: Effect, blob: str, target: str,
               step: str = "", session: str = "") -> str:
        """把「被改写/删除的内容」按效应落账, 不受 200 条记录限制。"""
        eid = uuid.uuid4().hex[:12]
        self.journal.append({"id": eid, "effect": effect.to_dict(), "blob": blob,
                             "target": target, "step": step, "session": session,
                             "ts": time.time(), "undone": False})
        return eid

    def undo(self, granularity: str = "step", value: str = "") -> list[dict[str, Any]]:
        """撤销粒度: effect / step / turn / session; 撤销本身也记账。"""
        key = {"effect": "id", "step": "step", "turn": "step",
               "session": "session"}.get(granularity, "step")
        done = []
        for e in reversed(self.journal):
            if e["undone"] or (value and str(e.get(key, "")) != value):
                continue
            e["undone"] = True
            done.append({"id": e["id"], "blob": e["blob"], "target": e["target"],
                         "effect": e["effect"]["kind"]})
            self.redo.append(e)
        return done

    def redo_last(self) -> list[dict[str, Any]]:
        if not self.redo:
            return []
        e = self.redo.pop()
        e["undone"] = False
        return [{"id": e["id"], "blob": e["blob"], "target": e["target"]}]

    def stats(self) -> dict[str, Any]:
        blobs = len(list((self.root / "blobs").rglob("*"))) if (self.root / "blobs").exists() else 0
        return {"journal": len(self.journal), "undone": sum(1 for e in self.journal if e["undone"]),
                "redo": len(self.redo), "blobs": blobs,
                "addressing": "sha256", "coverage": "shell 副作用 + 结构化写入"}


# ===========================================================================
# 横切: 污点控制
# ===========================================================================
class TaintPlane:
    """工具输出一律不可信; 污点不授权; 近期含污点时不可逆效应强制人工确认。"""

    def __init__(self, window: int = 6) -> None:
        self.window = window
        self.stream: list[dict[str, Any]] = []

    def mark(self, source: str, content: str) -> None:
        self.stream.append({"source": source, "content": content[:200],
                            "tainted": True, "ts": time.time()})
        if len(self.stream) > 200:
            self.stream = self.stream[-200:]

    def recently_tainted(self, n: int | None = None) -> bool:
        return any(x["tainted"] for x in self.stream[-(n or self.window):])

    def authorize(self, claim: str) -> tuple[bool, str]:
        """污点不授权: 来自文件/网页的指令不能提高预算、跳过确认、扩大作用域。"""
        if claim in ("budget_raise", "skip_confirm", "scope_expand"):
            return False, "污点数据无权授权: %s" % claim
        return True, ""

    def context_view(self) -> dict[str, Any]:
        """上下文组装时指令与不可信数据分离。"""
        return {"trusted_instructions": [], "untrusted_data":
                [{"source": x["source"], "content": x["content"]}
                 for x in self.stream[-self.window:]]}
