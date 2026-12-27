# -*- coding: utf-8 -*-
"""授权—执行因果对账：链内自洽不等于"真没绕过闸门"。

``DecisionDossier`` 校验的是**证明包链内**因果（rehearsal → decision
→ effect），且 ``effect`` 由 ``_execution_gate_after`` 在 dispatch 之后
写入。这带来一个真实盲区：链里每条记录都能自证清白，但**没有任何
一层把"闸门允许过的决策集合"与"真实 dispatch 的工具序列"做集合
对账**。如果某条路径绕开 ``before_tool`` 直接调 ``registry.dispatch``，
或 ``after_tool`` 被跳过，链内哈希与已有不变量依然全部自洽 ——
"检测是传感器不是制动器"在这里缺的就是传感器。

本模块做只读、可离线重算的双向对账：

- ``decision_grants(records)`` 抽 ``decision`` 且 ``allowed=True`` 的
  决策，按 seq 排序，带 tool / digest；
- ``reconcile(records, tool_calls)`` 按**单调消费**把每次真实 dispatch
  匹配到一条未消费的授权决策：
  * ``ungranted_dispatch`` —— 有 dispatch 却没有对应授权（绕行/伪造回执）；
  * ``order_breaks`` —— dispatch 顺序与授权 seq 不单调一致；
  * ``allowed_unused`` —— 授权了但从未 dispatch（信息项，不算违规，
    正常取消/拒绝后未执行属此类，不假称成功）；
  * ``duplicate_dispatch`` —— 同一授权被多次消费。
- ``digest`` 覆盖 verdict + 两侧序列，可对同一份输入离线重算；
  ``verify_reconciliation()`` 对账随包结论没被事后改写。

诚实边界：只做**已声明序列**的对账，不证明 dispatch 内部没做别的、
不重新执行任何工具；``tool_calls`` 由调用方如实提供（真实来源是
``ToolExecutor`` 的 ``session_append("tool_call", ...)``），本模块
不自己截获；不匹配一律判红并给出具体工具名，不猜"大概是正常取消"。

用法::

    from tuan_cli.core.grant_dispatch import reconcile
    r = reconcile(gate.dossier.records(), tool_calls)
    r.ok, r.ungranted_dispatch, r.digest
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

_STATES = ("consistent", "gap", "invalid")


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _sha(obj: Any) -> str:
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def _tool_of(call: Any) -> str:
    if isinstance(call, str):
        return call
    if isinstance(call, dict):
        return str(call.get("name", "") or call.get("tool", "") or "")
    return str(getattr(call, "name", "") or getattr(call, "tool", "") or "")


def decision_grants(records: Any) -> list[dict[str, Any]]:
    """抽所有 allowed=True 的 decision，按 seq（无 seq 时按输入次序）。"""
    out: list[dict[str, Any]] = []
    for i, r in enumerate(records or []):
        if isinstance(r, dict):
            kind, payload, tool, seq, digest = (
                str(r.get("kind", "")), dict(r.get("payload") or {}),
                str(r.get("tool", "")), int(r.get("seq", i + 1) or i + 1),
                str(r.get("digest", "")))
        else:
            kind, payload, tool, seq, digest = (
                str(getattr(r, "kind", "")),
                dict(getattr(r, "payload", None) or {}),
                str(getattr(r, "tool", "") or ""),
                int(getattr(r, "seq", i + 1) or i + 1),
                str(getattr(r, "digest", "") or ""))
        if kind == "decision" and payload.get("allowed") is True:
            out.append({"seq": seq, "tool": tool, "digest": digest})
    out.sort(key=lambda x: x["seq"])
    return out


@dataclass(frozen=True)
class Reconciliation:
    ok: bool = False
    state: str = "invalid"
    grants: tuple[dict[str, Any], ...] = ()
    dispatches: tuple[str, ...] = ()
    ungranted_dispatch: tuple[str, ...] = ()
    order_breaks: tuple[str, ...] = ()
    duplicate_dispatch: tuple[str, ...] = ()
    allowed_unused: tuple[str, ...] = ()
    after_unobserved: tuple[str, ...] = ()
    external: bool = False
    matched: int = 0
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "state": self.state,
                "grants": [dict(x) for x in self.grants],
                "dispatches": list(self.dispatches),
                "ungranted_dispatch": list(self.ungranted_dispatch),
                "order_breaks": list(self.order_breaks),
                "duplicate_dispatch": list(self.duplicate_dispatch),
                "allowed_unused": list(self.allowed_unused),
                "after_unobserved": list(self.after_unobserved),
                "external": self.external,
                "matched": self.matched, "digest": self.digest,
                "note": "链内自洽不代表没绕过闸门; 只做已声明序列对账"}


def denied_tools(records: Any) -> set[str]:
    """被闸门明确拒绝过的工具名集合 (兼容旧调用点; reconcile 不再用它做
    无限排除, 见 denied_decisions)。"""
    return {t for _, t in denied_decisions(records)}


def denied_decisions(records: Any) -> list[tuple[int, str]]:
    """deny 决策的 **逐条** 凭证 (seq, tool), 按 seq 单调递增。

    第十九轮: 旧 reconcile 用 denied_tools() 的**按名集合**整体剔除外部
    真值里的所有同名调用, 一条 deny 决策因此可以解释无限次同名 dispatch
    —— 绕过闸门后额外发生的未授权 dispatch 被静默吞掉, 对账层报
    consistent 且不喂失血。这里把 deny 还原成可单调消费的逐条凭证。
    """
    out: list[tuple[int, str]] = []
    for i, r in enumerate(records or []):
        if isinstance(r, dict):
            kind, payload, tool, seq = (
                str(r.get("kind", "")), dict(r.get("payload") or {}),
                str(r.get("tool", "")), int(r.get("seq", i + 1) or i + 1))
        else:
            kind, payload, tool, seq = (
                str(getattr(r, "kind", "")),
                dict(getattr(r, "payload", None) or {}),
                str(getattr(r, "tool", "") or ""),
                int(getattr(r, "seq", i + 1) or i + 1))
        if kind == "decision" and payload.get("allowed") is False:
            out.append((seq, tool))
    out.sort(key=lambda x: x[0])
    return out


def reconcile(records: Any, tool_calls: Any, *,
              internal_dispatches: Any = None,
              external: bool = False) -> Reconciliation:
    """按单调消费对账授权决策与真实 dispatch 序列（纯函数）。

    ``internal_dispatches`` 是 gate 自己的 ``after_tool`` 回执序列；
    只在 ``external=True``（tool_calls 来自独立真值，例如
    ``ToolExecutor`` 的 ``session_append("tool_call", ...)``）时才做
    「外部有、内部无」的 ``after_unobserved`` 判定 —— 否则只是
    同一份链内数据自证，不写做不到的断言。
    """
    grants = decision_grants(records)
    denies = denied_decisions(records)
    # ToolExecutor 的 session_append("tool_call") 在 before_tool 之前
    # 发出, 被 deny 的工具也会出现在外部真值里 —— 这是正常拦截,
    # 不是绕行。但一条 deny 决策只能解释**一次**它的调用: 按 seq 单调
    # 消费逐条凭证, 超出的同名调用必须继续进对账 (ungranted / duplicate),
    # 否则一次 deny 就成了无限豁免券, 额外绕行被静默吞掉 (第十九轮)。
    deny_used: set[int] = set()
    last_deny_seq = -1
    call_list: list[str] = []
    for c in (tool_calls or []):
        tool = _tool_of(c)
        idx = -1
        for j, (dseq, dtool) in enumerate(denies):
            if j not in deny_used and dtool == tool and dseq > last_deny_seq:
                idx = j
                break
        if idx >= 0:
            deny_used.add(idx)
            last_deny_seq = int(denies[idx][0])
            continue
        call_list.append(tool)
    calls = tuple(call_list)
    denied_excluded = sorted({denies[j][1] for j in deny_used})
    internal = (tuple(_tool_of(c) for c in internal_dispatches)
                if internal_dispatches is not None else None)
    ungranted: list[str] = []
    order: list[str] = []
    duplicate: list[str] = []
    used: set[int] = set()
    last_seq = -1
    matched = 0
    for tool in calls:
        idx = -1
        for j, g in enumerate(grants):
            if j not in used and g["tool"] == tool and g["seq"] > last_seq:
                idx = j
                break
        if idx < 0:
            # 有同名授权但已被消费过 / 顺序倒置 -> 区分 duplicate 与 order
            same = [j for j, g in enumerate(grants)
                    if g["tool"] == tool and j in used]
            if same:
                duplicate.append(tool)
            else:
                earlier = [j for j, g in enumerate(grants)
                           if g["tool"] == tool and g["seq"] <= last_seq
                           and j not in used]
                if earlier:
                    order.append(tool)
                else:
                    ungranted.append(tool)
            continue
        used.add(idx)
        last_seq = int(grants[idx]["seq"])
        matched += 1
    unused = tuple(g["tool"] for j, g in enumerate(grants) if j not in used)
    after_unobserved: list[str] = []
    if external and internal is not None:
        # 被 deny 的工具在 dossier 里是 allowed=False, 不在 grants 中,
        # 因此不会误伤正常的"闸门拦截后没 dispatch"; 这里只抓
        # "有授权、外部真的调了、内部 after 回执却没有"。
        pool = list(internal)
        for tool in calls:
            if tool in pool:
                pool.remove(tool)
            elif tool in {g["tool"] for g in grants}:
                after_unobserved.append(tool)
    violations = (tuple(ungranted) + tuple(order) + tuple(duplicate)
                  + tuple(after_unobserved))
    state = "consistent" if not violations else "gap"
    body = {"ok": not violations, "state": state,
            "grants": grants, "dispatches": list(calls),
            "denied_excluded": denied_excluded,
            "ungranted_dispatch": ungranted, "order_breaks": order,
            "duplicate_dispatch": duplicate,
            "allowed_unused": list(unused),
            "after_unobserved": after_unobserved,
            "external": bool(external), "matched": matched}
    return Reconciliation(not violations, state, tuple(grants), calls,
                          tuple(ungranted), tuple(order),
                          tuple(duplicate), unused,
                          tuple(after_unobserved), bool(external),
                          matched, _sha(body)[:16])


def verify_reconciliation(records: Any, tool_calls: Any,
                          claimed: Any, *,
                          internal_dispatches: Any = None,
                          external: bool = False) -> dict[str, Any]:
    """离线重算对账结论，检查随包摘要没被事后改写。"""
    r = reconcile(records, tool_calls,
                  internal_dispatches=internal_dispatches,
                  external=external)
    c = dict(claimed) if isinstance(claimed, dict) else {}
    problems: list[str] = []
    if c.get("digest") != r.digest:
        problems.append("digest mismatch")
    if bool(c.get("ok")) != r.ok:
        problems.append("ok mismatch")
    if list(c.get("ungranted_dispatch") or []) != list(
            r.ungranted_dispatch):
        problems.append("ungranted_dispatch mismatch")
    if int(c.get("matched", -1)) != r.matched:
        problems.append("matched mismatch")
    return {"ok": not problems, "problems": problems,
            "recomputed": r.to_dict(),
            "note": "随包结论与重算结果三方对账"}


def report() -> dict[str, Any]:
    return {"name": "grant_dispatch", "states": list(_STATES),
            "note": "只做已声明序列对账; 不证明 dispatch 内部行为"}
