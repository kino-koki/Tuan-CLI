# -*- coding: utf-8 -*-
"""恢复动作可执行性：下一步写着"command"，就得真能被行协议解析。

CUA 的最后一公里几乎没人复核：结果卡给
``下一步[command]: wait 后重试`` 或 ``observe --force``，看起来是
具体可执行的下一步，但**从来没有用真实解析器验证过**。实际：

* ``parse_line("wait 后重试")`` → ``None``（``wait`` 需要整数 ``ms``,
  "后重试" 不是整数），上行命令会被静默丢弃；
* ``parse_line("observe --force")`` → ``Command("observe", {})``，
  ``--force`` 被 ``_SPEC["observe"] == []`` **静默吞掉** —— 用户以为
  强制重取屏，执行的却是普通 observe，参数是个假语义。

已有层都在管"该给什么建议"（恢复手册 / 建议采纳闭环 / 根因裁决），
没有一层管"这条建议交出去能不能跑、有没有假装带参数"。

本模块用**真实的 ``protocol.parse_line``** 做静态校验（不执行、无副作用）：

- ``kind == "command"`` 必须解析成功，且 ``parsed.to_line()`` 与动作串
  一致（多余 token 被吞掉判 ``silent_args_dropped``，不假装带参数）；
- ``config / human / resume`` 如实标 ``non_protocol``：它们是自然语言
  指引或 API 调用，**不是**可直接跑的行命令，不判红也不假装能跑；
- 输出逐条 ``Assessment`` 与稳定 ``digest``，结果卡 / ``status()`` /
  恢复手册整体护栏共用同一出口。

诚实边界：只做**语法可执行性**校验，不证明动作在当前界面上有效
（坐标是否命中、权限是否具备属于运行时）；不执行命令、不改闸门。
校验失败只如实标注并给 remedy，不偷偷替换用户看到的动作。

用法::

    from tuan_cli.tools.cua.advice_executability import assess, audit_playbook
    assess(NextBestAction("command", "observe", "...", True, "x")).status
    audit_playbook(_PLAYBOOK)
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from .protocol import parse_line

_STATES = ("executable", "non_protocol", "unparseable",
           "silent_args_dropped")

_REMEDIES: dict[str, str] = {
    "unparseable": "改成合法的行协议命令 (见 protocol._SPEC)，或把 kind 改为 "
                   "config/human/resume 并如实当作自然语言指引",
    "silent_args_dropped": "去掉被解析器忽略的多余 token，或给该命令在 "
                           "_SPEC 中登记真实参数；不得留着假参数假装带语义",
    "non_protocol": "该动作是自然语言/API 指引, 不会经行协议执行; 如实呈现即可",
    "executable": "",
}


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


@dataclass(frozen=True)
class Assessment:
    status: str = "non_protocol"
    kind: str = ""
    action: str = ""
    parsed_name: str = ""
    parsed_line: str = ""
    detail: str = ""
    remedy: str = ""
    parseable: bool = False
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "kind": self.kind,
                "action": self.action, "parsed_name": self.parsed_name,
                "parsed_line": self.parsed_line, "detail": self.detail,
                "remedy": self.remedy, "parseable": self.parseable,
                "digest": self.digest,
                "dishonest": self.status in ("unparseable",
                                             "silent_args_dropped"),
                "note": "只校验语法可执行性, 不证明运行时有效"}


def assess(nba: Any) -> Assessment:
    """对一条 NextBestAction（或其 dict）做只读静态校验。"""
    if isinstance(nba, dict):
        kind = str(nba.get("kind", "") or "")
        action = str(nba.get("action", "") or "")
    else:
        kind = str(getattr(nba, "kind", "") or "")
        action = str(getattr(nba, "action", "") or "")
    base = {"kind": kind, "action": action}
    if kind != "command":
        return Assessment("non_protocol", kind, action, "", "",
                          "%s 类动作不经行协议解析 (自然语言/API 指引), "
                          "不假装是可直接跑的命令" % kind,
                          _REMEDIES["non_protocol"], False,
                          _sha({**base, "status": "non_protocol"}))
    parsed = parse_line(action)
    if parsed is None:
        return Assessment("unparseable", kind, action, "", "",
                          "parse_line(%r) 返回 None: 行协议无法解析该动作"
                          % action, _REMEDIES["unparseable"], False,
                          _sha({**base, "status": "unparseable"}))
    line = parsed.to_line()
    if line != action.strip():
        return Assessment(
            "silent_args_dropped", kind, action, parsed.name, line,
            "解析成功但 %r 被忽略: to_line()=%r, 参数被静默吞掉 (假语义)"
            % (action, line), _REMEDIES["silent_args_dropped"], True,
            _sha({**base, "status": "silent_args_dropped",
                  "parsed_line": line}))
    return Assessment("executable", kind, action, parsed.name, line,
                      "parse_line 成功且 to_line() 与动作串一致",
                      _REMEDIES["executable"], True,
                      _sha({**base, "status": "executable",
                            "parsed_line": line}))


def audit_playbook(playbook: dict[str, tuple[str, str, str, bool, str]]) -> dict[str, Any]:
    """恢复手册整体护栏: 每条 command 建议都必须真能解析、无假参数。"""
    rows: list[dict[str, Any]] = []
    bad: list[str] = []
    for key, hit in playbook.items():
        kind, action, _why, _safe, _src = hit
        a = assess({"kind": kind, "action": action})
        rows.append({"reason": key, **a.to_dict()})
        if a.status in ("unparseable", "silent_args_dropped"):
            bad.append("%s (%s: %s)" % (key, a.status, action))
    return {"ok": not bad, "count": len(rows), "command_count":
            sum(1 for r in rows if r["kind"] == "command"),
            "non_protocol_count": sum(1 for r in rows
                                      if r["status"] == "non_protocol"),
            "violations": bad, "rows": rows,
            "digest": _sha([{k: r[k] for k in ("reason", "status", "action")}
                            for r in rows]),
            "note": "只校验语法可执行性; 不证明动作在运行时有效"}


class AdviceExecutability:
    """结果卡旁路计数器（可选挂到 ExperienceLoop）。"""
    name = "advice_executability"

    def __init__(self) -> None:
        self.stats = {"assessments": 0, "executable": 0,
                      "non_protocol": 0, "unparseable": 0,
                      "silent_args_dropped": 0}
        self.last: Assessment | None = None

    def note(self, nba: Any) -> Assessment:
        a = assess(nba)
        self.stats["assessments"] += 1
        self.stats[a.status] = self.stats.get(a.status, 0) + 1
        self.last = a
        return a

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "last": self.last.to_dict() if self.last is not None else None,
                "states": list(_STATES)}
