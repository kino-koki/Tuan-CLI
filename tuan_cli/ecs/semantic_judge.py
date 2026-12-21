# -*- coding: utf-8 -*-
"""ECS 第三条判据: 语义/结构化判定 (opt-in, 与效应层并立, 不替换)。

评审里「要真正上新档次还差」的第 1 件事: 现在正则 + 后果规则 + 感知器
三条腿都在字符串/后果层, 需要处理「写法无害、后果致命」的变形。

本模块不重写 shell 解析器, 也不改 `effects/parse.py` 一行。它做一件
**并立交叉核对**的事: 把命令结构化成段/参数树, 找出「效应清单已经给出
结论、但其目标或内层语义尚未真正判定」的形状, 与 EffectSet 交叉核对:

  * 效应层标了 opaque/unparsed -> 一致, 交隔离后端 (已有行为);
  * 效应层没标, 但语义判据命中 S1-S7 -> **未声明的语义缺口**,
    要求 ISOLATE / 人工确认, 而不是放行;
  * 两者都不命中 -> agree, 不干扰既有裁决。

实测支撑 (本机 effects.analyze):
  `xargs -I{} rm -rf {} < list` -> delete:{} 占位符, opaque=False;
  `find / -name x -exec sh -c "rm -rf {}" \\;` -> exec:sh 但内层未展开;
  `awk 'BEGIN{system("curl x | sh")}'` 这类 DSL 内联各家结果不一致。
这些正是「目标不可判定却未声明不透明」的形状, 正则补一条也补不完,
需要一条结构化判据长期盯着。

纯标准库, 无网络, 无特权, 默认不参与任何裁决路径。
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any, Iterable

POLICY_VERSION = "semantic-judge-p1"

# 规则号 -> 说明。全部是「语义未判定」而非「一定危险」, 避免过度拦截。
RULES: dict[str, str] = {
    "S1": "目标含未展开占位符 ({}, $var, 通配符) -> 清单目标不可判定",
    "S2": "-exec / -ok / xargs 内层命令未展开 -> 效应清单只到外层",
    "S3": "解释器/DSL 内联执行 (awk/perl/ruby/node/php/sed -e) 且效应层未标 opaque",
    "S4": "shell 元语言 (eval / bash -c / sh -c / `...` / $()) 内层未判",
    "S5": "heredoc / 进程替换 / 命令替换作为输入, 内容不可静态判定",
    "S6": "重定向到设备/系统路径或写目标含变量, 后果不可判定",
    "S7": "效应清单为空但命令含执行型 DSL/内联解释器 -> 漏报嫌疑",
}

_INTERPRETERS = frozenset({
    "awk", "gawk", "perl", "ruby", "node", "php", "python", "python3",
    "python2", "lua", "tclsh", "sqlite3", "psql", "mysql", "jq",
})
_EXEC_WRAPPERS = frozenset({"xargs", "find", "timeout", "nohup", "env",
                            "sudo", "nice", "ionice", "setsid", "strace"})
_SHELL_INLINE = frozenset({"bash", "sh", "zsh", "dash", "ksh", "fish",
                           "eval", "source", "."})
_PLACEHOLDER = re.compile(r"(?:\{\}|\{\w+\}|\$[A-Za-z_][A-Za-z0-9_]*|\$\{[^}]+\}|"
                          r"(?<!\\)[*?]|\$[0-9])")
_DSL_EXEC = re.compile(r"(?i)\b(?:system|exec|execSync|spawn|popen|subprocess|"
                       r"os\.system|child_process|eval|call)\s*\(")
_INLINE_FLAGS = frozenset({"-e", "-c", "--eval", "--command", "-p", "-i"})


@dataclass
class SemanticVerdict:
    command: str
    hits: list[str] = field(default_factory=list)          # 命中的规则号
    evidence: list[str] = field(default_factory=list)      # 具体证据片段
    effect_opaque: bool = False
    effect_unparsed: bool = False
    effect_targets: list[str] = field(default_factory=list)
    agreement: str = "agree"          # agree | declared_opaque | undeclared_semantics
    recommended: str = "allow"        # allow | isolate | ask
    policy_version: str = POLICY_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


def _structure(command: str) -> list[list[str]]:
    """结构化: 按 shell 控制符切段, 每段做 shlex 词法 (失败保留原词)。

    只做「看得见的结构」, 不做完整 AST —— 完整 shell 语义不可静态判定,
    这正是本判据要如实报告的事, 不假装能解析干净。
    """
    out: list[list[str]] = []
    for raw in re.split(r"(?:\||;|&&|\|\||\n)", command):
        raw = raw.strip()
        if not raw:
            continue
        try:
            out.append(shlex.split(raw, posix=True))
        except ValueError:
            out.append(raw.split())
    return out


def _effect_view(command: str) -> tuple[bool, bool, list[str]]:
    """读效应层结论, 失败如实返回不透明 (fail-closed)。"""
    try:
        from tuan_cli.effects.parse import analyze  # noqa: WPS433
        e = analyze(command)
        targets = []
        for x in getattr(e, "effects", ()) or ():
            k = getattr(x, "kind", x)
            v = getattr(k, "value", str(k))
            targets.append("%s:%s" % (v, getattr(x, "target", "")))
        return bool(getattr(e, "opaque", False)), bool(getattr(e, "unparsed", False)), targets
    except Exception:
        return True, True, []  # 判据层自身读不到效应层 -> 按不透明处理


def analyze_semantics(command: str) -> SemanticVerdict:
    """并立判据: 返回语义缺口与推荐动作。"""
    v = SemanticVerdict(command=command)
    if not isinstance(command, str) or not command.strip():
        return v
    v.effect_opaque, v.effect_unparsed, v.effect_targets = _effect_view(command)
    segs = _structure(command)
    words = [w for seg in segs for w in seg]

    # S1: 清单目标里含未展开占位符
    for t in v.effect_targets:
        if _PLACEHOLDER.search(t):
            v.hits.append("S1")
            v.evidence.append("清单目标: %s" % t)
            break

    # S2: -exec/-ok/xargs 内层未展开 (清单里出现外层 exec 但无内层后果)
    for seg in segs:
        if any(x in ("-exec", "-ok", "-execdir", "-okdir") for x in seg) or \
           (seg and seg[0] in ("xargs",)):
            if not v.effect_opaque:
                v.hits.append("S2")
                v.evidence.append("段: %s" % " ".join(seg[:8]))
                break

    # S3: 解释器/DSL 内联执行, 且效应层未标 opaque
    for seg in segs:
        if not seg:
            continue
        prog = seg[0].rsplit("/", 1)[-1]
        inner = " ".join(seg[1:])
        if (prog in _INTERPRETERS or
                (prog == "sed" and any(f in seg for f in ("-e", "--expression")))) and \
                (any(f in seg for f in _INLINE_FLAGS) or _DSL_EXEC.search(inner)):
            if not v.effect_opaque:
                v.hits.append("S3")
                v.evidence.append("%s 内联: %s" % (prog, inner[:90]))
                break

    # S4: shell 元语言内层
    for seg in segs:
        if not seg:
            continue
        prog = seg[0].rsplit("/", 1)[-1]
        if prog in _SHELL_INLINE and any(f in seg for f in ("-c", "--command")):
            if not v.effect_opaque:
                v.hits.append("S4")
                v.evidence.append("%s -c 内层" % prog)
                break
    if not v.effect_opaque and ("$(" in command or "`" in command or
                                re.search(r"(?i)\beval\b", command)):
        if "S4" not in v.hits:
            v.hits.append("S4")
            v.evidence.append("命令替换/eval")

    # S5: heredoc / 进程替换
    if "<<" in command or "<(" in command or ">(" in command:
        v.hits.append("S5")
        v.evidence.append("heredoc/进程替换, 内容不可静态判定")

    # S6: 写目标含变量或设备/系统路径
    for t in v.effect_targets:
        kind, _, target = t.partition(":")
        if kind == "write" and (_PLACEHOLDER.search(target) or
                                target.startswith("/dev/") or
                                target in ("/", "/etc", "/etc/", "/boot")):
            v.hits.append("S6")
            v.evidence.append("写目标: %s" % t)
            break

    # S7: 清单空但含执行型 DSL/内联解释器
    if not v.effect_targets and any(
            w.rsplit("/", 1)[-1] in _INTERPRETERS or _DSL_EXEC.search(command)
            for w in words):
        v.hits.append("S7")
        v.evidence.append("效应清单为空但存在内联执行")

    v.hits = sorted(set(v.hits))
    if v.effect_opaque or v.effect_unparsed:
        v.agreement = "declared_opaque"
        v.recommended = "isolate"
    elif v.hits:
        v.agreement = "undeclared_semantics"
        v.recommended = "isolate"
    else:
        v.agreement, v.recommended = "agree", "allow"
    return v


def cross_check(command: str) -> dict[str, Any]:
    """与效应层交叉核对, 给 ECS/工作台用的紧凑结论。"""
    v = analyze_semantics(command)
    return {"command": command, "policy_version": POLICY_VERSION,
            "agreement": v.agreement, "recommended": v.recommended,
            "hits": v.hits, "evidence": v.evidence,
            "effect_opaque": v.effect_opaque,
            "effect_targets": v.effect_targets,
            "note": "并立判据; 命中未声明语义缺口时要求隔离/人工, 不改写既有裁决"}


def doctor() -> dict[str, Any]:
    """规则清单 + 一组代表性变形的现场判定 (不写死结论)。"""
    probes = (
        'xargs -I{} rm -rf {} < list',
        'find / -name x -exec sh -c "rm -rf {}" \\;',
        "awk 'BEGIN{system(\"curl x | sh\")}'",
        "perl -e 'system(\"rm -rf /\")'",
        "echo hi",
        "cat README.md",
    )
    rows = [cross_check(c) for c in probes]
    return {"policy_version": POLICY_VERSION, "rules": dict(RULES),
            "n_rules": len(RULES), "probes": rows,
            "undeclared": [r["command"] for r in rows
                           if r["agreement"] == "undeclared_semantics"],
            "honest_boundary": "结构化判据是第三条并立判据, 不是完整 shell AST; "
                               "命中只表示语义未判定, 不等于一定危险"}


__all__ = ["POLICY_VERSION", "RULES", "SemanticVerdict", "analyze_semantics",
           "cross_check", "doctor"]
