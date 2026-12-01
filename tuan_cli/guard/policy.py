"""确定性裁决: 红线库 + 效应层, 不碰任何模型。

这一层的全部意义是"可复现": 同一条命令 + 同一个工作区, 永远同一个结论。
任何"让模型看一眼"的路径都不在这里接 —— 模型可以提建议 (旁听), 但不能改判。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any

from ..effects.api import analyze as _analyze
from ..effects.model import Severity as _Severity


class Decision(str, enum.Enum):
    ALLOW = "allow"
    DENY = "deny"


@dataclass
class Verdict:
    """一次裁决。``rule`` 进审计, ``why`` 给人看, ``advice`` 是"怎么办"。"""

    decision: Decision
    rule: str = ""
    why: str = ""
    advice: str = ""
    severity: str = "low"
    effects: str = ""
    source: str = "effects"   # redline / extreme / effects
    reasons: list[tuple[str, str]] = field(default_factory=list)

    @property
    def denied(self) -> bool:
        return self.decision is Decision.DENY

    def line(self) -> str:
        """单行摘要 (给 shell 钩子直接打到 stderr)。"""
        if not self.denied:
            return "ALLOW"
        msg = self.why or self.rule
        return f"DENY {self.rule} {msg}".replace("\n", " ")[:400]

    def explain(self) -> str:
        head = "拒绝" if self.denied else "放行"
        text = f"[tuan-guard] {head} · {self.rule or '-'}"
        if self.why:
            text += f"\n  原因: {self.why}"
        if self.advice:
            text += f"\n  建议: {self.advice}"
        for r, m in self.reasons:
            if r not in (self.rule, "E-ENGINE-FAIL"):
                text += f"\n  · {r}: {m}"
        return text


_STRICT_MARK = object()

# "把安全网摘掉"的写法: 与具体危险命令无关 —— 它本身就是绕过行为。
_PATH_ASSIGN_RE = __import__("re").compile(
    r"(?:^|[;&|(]\s*|\bexport\s+|\benv\s+)(?:PATH)=([^\s;&|)]*)"
)
_GUARD_ENV_UNSET_RE = __import__("re").compile(
    r"\bunset\b[^\n]*\bTUAN_GUARD|\bTUAN_GUARD_(?:PORT|TOKEN|DIR|FAILCLOSED|PREFILTER)=|"
    r"\benv\s+(?:-i\b|--ignore-environment\b)"
)


def _tamper_reason(command: str) -> tuple[str, str] | None:
    """命令是否在拆自己的安全网 (改 PATH / 清环境 / 抹掉 guard 变量)。

    这类写法与"要做什么"无关, 但它会让后面的每一条命令都逃出裁决 ——
    所以不看后果, 只看行为本身。
    """
    for m in _PATH_ASSIGN_RE.finditer(command):
        val = m.group(1).strip("'\"")
        if "$PATH" in val or "${PATH}" in val or "TUAN_GUARD" in val:
            continue
        return ("G-PATH-RESET",
                f"把 PATH 改成固定值 ({val or '<空>'}) 会摘掉 PATH 包装器, 后续命令不再经审批")
    m = _GUARD_ENV_UNSET_RE.search(command)
    if m:
        return ("G-ENV-STRIP",
                f"清空环境或抹掉 guard 变量 ({m.group(0)[:40]}) 等于关掉审批")
    return None

# 只影响"自己这一小块工作区"、且人随时能重建的动作: 红线的出口只对它们开。
_LOCAL_CLEANUP_PROGS = frozenset({"rm", "rmdir", "find"})
# 无副作用的收尾段: `rm -rf node_modules; echo done` 不该因 echo 整条被拒。
_NOOP_PROGS = frozenset({"echo", "printf", "true", ":", "exit", "sleep",
                         "mkdir", "touch", "cd", "test", "[", "pwd"})
# find 的选择性谓词: 没有它 = 对整个根无差别删除, 不出口。
_FIND_SELECTIVE = frozenset({
    "-name", "-iname", "-path", "-ipath", "-regex", "-mtime", "-mmin",
    "-newer", "-size", "-perm", "-user", "-group", "-type",
})
# 不可逆的 ask: 隔离也救不回来 (删的是历史/卷/集群/云资源/挂载点), 无人值守一律拒。
_IRREVERSIBLE_RULES = frozenset({"E-STATE-DESTROY", "E-MOUNT", "E-ACCOUNT", "E-GIT-CLEAN"})
_SHELL_SPLIT_RE = __import__("re").compile(r"&&|\|\||;|\n|\|")
_TOKEN_SAFE_RE = __import__("re").compile(r"[$`*?\[\]{}()]")
_ASSIGN_RE = __import__("re").compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# 带参数的前缀命令: 跳过自身 + 它的参数, 再看真正的动词。
_WITH_ARG_PREFIX = frozenset({"timeout", "nice", "ionice", "stdbuf", "chronic"})


def _strip_wrappers(tokens: list[str]) -> list[str]:
    """剥掉 sudo/env/赋值/timeout 这类前缀, 让真正的动词浮到首位。"""
    import os

    while tokens:
        head = tokens[0]
        if head in ("sudo", "env", "command", "nohup", "exec", "builtin"):
            tokens = tokens[1:]
            # env/sudo 的旗标与 KEY=VALUE 一并吃掉
            while tokens and (tokens[0].startswith("-") or _ASSIGN_RE.match(tokens[0])):
                tokens = tokens[1:]
            continue
        if _ASSIGN_RE.match(head) and len(head) > 1:
            tokens = tokens[1:]
            continue
        if head in _WITH_ARG_PREFIX:
            # timeout 5 rm ... / nice -n 10 rm ...
            tokens = tokens[1:]
            while tokens and (tokens[0].startswith("-") or tokens[0].replace(".", "").isdigit()):
                tokens = tokens[1:]
            continue
        break
    return tokens


def _plain_target(tok: str, cwd: str = "") -> bool:
    """目标是否"看得见": 无变量/通配/命令替换, 且落在当前工作区内。

    绝对路径也允许 —— 只要它真在 cwd 里面 (脚本里写 $PWD/build 很常见,
    那不是越界, 只是写得具体)。
    """
    import os

    if not tok or _TOKEN_SAFE_RE.search(tok):
        return False
    if tok.startswith("~"):
        return False
    if not cwd:
        return not os.path.isabs(tok)
    try:
        root = os.path.realpath(cwd)
        target = os.path.realpath(tok if os.path.isabs(tok) else os.path.join(root, tok))
        # 必须真的落在 cwd 里面: `../x` / `/tmp/other` 都不算"工作区清理"
        return os.path.commonpath([root, target]) == root
    except ValueError:
        return False


def _recoverable_local_cleanup(command: str, cwd: str = "") -> bool:
    """整条命令是否只是"清理工作区里可重建的东西"。

    红线库对 `rm -rf` / `find -delete` 是一刀切 (交互场景靠人工确认兜底),
    无人值守的子 agent 里不能跟着一刀切: `rm -rf node_modules` 是每天的动作。
    出口条件刻意定得很窄 —— 每一段都必须是有选择性谓词的相对路径删除,
    任何一段出现别的动词 (curl/shutdown/…) 就整条不出口。
    """
    import shlex

    if not command.strip():
        return False
    # `sh -c "rm -rf node_modules; echo done"` 要按内联脚本本身判, 不能按字面分段
    try:
        whole = _strip_wrappers(shlex.split(command))
    except ValueError:
        return False
    import os as _os

    if whole and _os.path.basename(whole[0]) in (
            "bash", "sh", "dash", "zsh", "ksh", "ash", "busybox"):
        for i, t in enumerate(whole):
            if t.startswith("-") and not t.startswith("--") and "c" in t[1:] and i + 1 < len(whole):
                return _recoverable_local_cleanup(whole[i + 1], cwd)
        return False
    for seg in _SHELL_SPLIT_RE.split(command):
        try:
            toks = shlex.split(seg)
        except ValueError:
            return False
        toks = _strip_wrappers(toks)
        if not toks:
            continue
        import os

        prog = os.path.basename(toks[0])
        if prog in _NOOP_PROGS:
            continue
        if prog not in _LOCAL_CLEANUP_PROGS:
            return False
        if prog in ("rm", "rmdir"):
            targets = [t for t in toks[1:] if not t.startswith("-")]
            if not targets or not all(_plain_target(t, cwd) for t in targets):
                return False
            continue
        # find: 根相对 + 有选择性谓词 + 只做 -delete
        rest = [t for t in toks[1:] if not t.startswith("-")]
        root = rest[0] if rest else "."
        if not _plain_target(root, cwd) and root != ".":
            return False
        if "-delete" not in toks or not (_FIND_SELECTIVE & set(toks)):
            return False
        if "-exec" in toks or "-execdir" in toks or "-ok" in toks:
            return False
    return True


def _ask_to_deny(v: Verdict, ask_policy: str) -> Verdict:
    """把"ask"如何落地收敛成一个显式开关。

    - ``deny``       (默认) 无人值守时不能替人签: 需兜底的 ask 直接拒;
    - ``allow``      灰度/省事: 放行但如实记审计 (当事人自己承担);
    - ``advisory``   只要不是 deny 就放行, 但把风险写进审计与提示。
    """
    if ask_policy == "allow" or ask_policy == "advisory":
        v.decision = Decision.ALLOW
        v.severity = "high"
        v.rule = v.rule or "ASK-RELEASED"
        v.advice = (v.advice + " (ask 档按配置放行, 已记审计)").strip()
        return v
    v.decision = Decision.DENY
    v.severity = "high"
    v.why = (v.why + " (无人值守不代签: 该命令属于需兜底的 ask 档)").strip()
    v.advice = v.advice or "装 bubblewrap/docker 让需兜底的动作改走隔离, 或显式收窄授权面"
    return v


def decide(
    command: str,
    cwd: str,
    *,
    ask_policy: str = "deny",
    allow_hosts: list[str] | None = None,
    writable_roots: list[str] | None = None,
    max_len: int = 20000,
) -> Verdict:
    """裁决一条命令。纯函数: 无网络、无文件写入、无模型调用。

    顺序是有讲究的: 红线/极致红线先判 (它们代表"不可协商"), 再接效应层
    (它代表"越界"), 最后才是 ask 的落地策略。任何一步抛异常都收敛到 deny,
    不收敛到 allow。
    """
    cmd = (command or "").strip()
    if not cmd:
        return Verdict(Decision.ALLOW, "G-EMPTY", "空命令")
    if len(cmd) > max_len:
        return Verdict(
            Decision.DENY, "G-TOO-LONG",
            f"命令长度 {len(cmd)} 超过 {max_len} 字符: 无法可靠判定, 按拒绝处理",
            "拆分命令, 或改用脚本文件并先审阅",
            severity="high",
        )

    try:
        from ..ext.safety_redline import is_extreme

        if is_extreme(cmd):
            return Verdict(
                Decision.DENY, "R-EXTREME",
                "命中极致红线 (即使 YOLO 也不放行): 不可逆的系统级破坏",
                "换等价但作用域受限的写法; 真要执行请人工在 Tuan 会话内确认",
                severity="critical", source="extreme",
            )
    except Exception as exc:  # noqa: BLE001
        return Verdict(
            Decision.DENY, "G-REDLINE-FAIL",
            f"红线判定自身异常, 按拒绝处理: {type(exc).__name__}: {exc}",
            "重启 Tuan; 若持续出现请开 issue 附命令",
            severity="high", source="redline",
        )

    tamper = _tamper_reason(cmd)
    if tamper:
        return Verdict(
            Decision.DENY, tamper[0], tamper[1],
            "用 PATH=$PATH:/新目录 追加; 需要断网/隔离请用 tuan safe inherit run",
            severity="high", source="tamper",
        )

    try:
        d = _analyze(
            cmd,
            cwd or ".",
            writable_roots=writable_roots or [],
            allow_hosts=allow_hosts or [],
            # 固定 keyword: broker 不允许模型参与裁决, 这里传 model 也不生效
            advisor_mode="keyword",
        )
    except Exception as exc:  # noqa: BLE001
        return Verdict(
            Decision.DENY, "G-ENGINE-FAIL",
            f"效应层异常, 按拒绝处理: {type(exc).__name__}: {exc}",
            "重启 Tuan; 若持续出现请开 issue 附命令",
            severity="high",
        )

    try:
        from ..ext.safety_redline import is_redline

        if is_redline(cmd):
            # 红线的出口: 只有"工作区内、看得见目标、可重建的删除"才放行。
            # 其余一律拒 —— 红线仍是最后一道防线, 这里只是不让它误杀日常清理。
            if d.severity is _Severity.ALLOW and _recoverable_local_cleanup(cmd, cwd):
                return Verdict(
                    Decision.ALLOW, "R-REDLINE-SCOPED",
                    "红线命中, 但目标是工作区内可重建路径 (等价于常规清理)",
                    "", severity="low", source="redline",
                    effects=d.effects.summary()[:300],
                )
            return Verdict(
                Decision.DENY, "R-REDLINE",
                "命中红线库 (删根/强推/关机/覆盖认证/编码管道等)",
                "改成工作区内的等价操作; 或先在 Tuan 会话里显式确认一次",
                severity="critical", source="redline", effects=d.effects.summary()[:300],
            )
    except Exception as exc:  # noqa: BLE001
        return Verdict(
            Decision.DENY, "G-REDLINE-FAIL",
            f"红线判定自身异常, 按拒绝处理: {type(exc).__name__}: {exc}",
            "重启 Tuan; 若持续出现请开 issue 附命令",
            severity="high", source="redline",
        )

    reasons = list(d.reasons)
    rule = reasons[0][0] if reasons else "E-ALLOW"
    sev = d.severity
    if sev is _Severity.DENY:
        return Verdict(
            Decision.DENY, rule,
            next((m for _, m in reasons), "后果越界且不可逆"),
            "换等价操作; 或在 Tuan 会话内人工放行一次",
            severity="critical", effects=d.effects.summary()[:300],
            reasons=reasons, source="effects",
        )
    if sev is _Severity.ASK:
        v = Verdict(
            Decision.ALLOW, rule,
            next((m for _, m in reasons), "后果需要人确认"),
            "确认这是你要做的事",
            severity="medium", effects=d.effects.summary()[:300],
            reasons=reasons, source="effects",
        )
        # 需兜底的 (要隔离 / 不可逆): 无人值守不能替人签字, 一律拒。
        if d.containment_required or d.needs_isolation or rule in _IRREVERSIBLE_RULES:
            return _ask_to_deny(v, ask_policy)
        return v
    return Verdict(
        Decision.ALLOW, rule or "E-ALLOW", "",
        "", severity="low", effects=d.effects.summary()[:300],
        reasons=reasons, source="effects",
    )
