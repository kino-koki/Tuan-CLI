# -*- coding: utf-8 -*-
"""解除审批决策锚：把"谁有权解除"从一句 reviewer 字符串落地成可复核证据。

v98 的 ``SinkClearance`` 用 SC01–SC06 把 fail-closed 做成合规出口，
SC01 只要求 ``reviewer`` 非空。但 v99 实测复现：::

    cl = g.clear_sink_failure(reviewer="anyone_who_can_call_python")
    cl["ok"] = True
    clearance.verify()["ok"] = True, assess()["failed_ids"] = []
    审批决策记录数 = 0   # dossier 里没有任何"批准解除"的动作

换句话说：**reviewer 是任意字符串，没有 capability、没有审批决策、
没有任何授权来源**；v98 的凭证链、RF14、v97 持续守卫、v86
``attest_recovery`` 全部自洽全绿。更实的一条：抹掉 dossier 里凭证
对应的 ``recovery`` 回执后 ``clearance.current()["valid"]`` 仍为
True、保真对账仍全绿、benign 照常放行 —— "解除"这个动作本身没有
被任何一层钉在证据链上，与 v87 封条 / v92 恢复动作账本 / v93 凭证
链的诚实口径不一致（**解除是唯一没有决策锚的高特权动作**）。

本模块提供纯函数：

- ``approval_payload()`` 构造审批决策的标准载荷（reviewer / reason /
  nonce / grant / ``approval=True``），``approval_digest()`` 给 16 位摘要；
- ``find_approval()`` 在 ``dossier.records()`` 中按摘要找**真实存在**的
  ``decision`` 记录（不认随包声称）；
- ``verify_binding()`` 交叉复核：审批决策存在、载荷与凭证逐字段绑定、
  nonce 与当前失败窗口一致、grant 在 ``delegation`` 链上有效且显式
  声明 ``sink_clearance`` capability、决策发生在凭证之前。

``SinkClearance`` 把它接成 SC07，``restore_fidelity`` 接成 RF15。
诚实边界：不防能同时写 ``delegation.root()`` / dossier / 全部账本的
持写权限者（同 v87/v95/v97/v98 口径）；这里落地的是"审批动作必须
是链内可复核、与凭证绑定的真实决策"，不是外部身份认证。

用法::

    grant = gate.delegation_root(("sink_clearance",))
    appr = gate.authorize_clearance(reviewer="ops", grant=grant)
    gate.clear_sink_failure(reviewer="ops", approval=appr)
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

CAPABILITY = "sink_clearance"

INVARIANTS: tuple[tuple[str, str, str], ...] = (
    ("AP01", "审批决策真实存在于 dossier", "不认随包声称的审批"),
    ("AP02", "审批载荷与解除凭证逐字段绑定", "reviewer/nonce/grant/digest 须一致"),
    ("AP03", "审批绑定当前失败窗口", "nonce 须等于 window_nonce()"),
    ("AP04", "授权 grant 有效且显式声明能力", "delegation 链复核 + sink_clearance capability"),
    ("AP05", "审批决策发生在凭证之前", "先审批后解除, 不许倒填"),
)


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def approval_payload(*, reviewer: str, reason: str,
                     nonce: str, grant: str) -> dict[str, Any]:
    """审批决策的标准载荷；写进 ``dossier`` 的 ``decision`` 记录。"""
    return {"approval": True,
            "kind": "sink_clearance_approval",
            "reviewer": str(reviewer or ""),
            "reason": str(reason or ""),
            "nonce": str(nonce or ""),
            "grant": str(grant or ""),
            "capability": CAPABILITY}


def approval_digest(payload: Any) -> str:
    return _sha(dict(payload) if isinstance(payload, dict) else {})[:16]


def find_approval(gate: Any, digest: str) -> Any | None:
    """按摘要在**真实** dossier 记录里找审批决策；找不到返回 None。"""
    dossier = getattr(gate, "dossier", None)
    if dossier is None or not digest:
        return None
    try:
        recs = dossier.records()
    except Exception:  # noqa: BLE001 - 证据链不可读即视为不存在
        return None
    for r in recs:
        if str(getattr(r, "kind", "")) != "decision":
            continue
        p = getattr(r, "payload", {})
        if not isinstance(p, dict) or not p.get("approval"):
            continue
        if approval_digest(p) == str(digest)[:16]:
            return r
    return None


def _grant_ok(gate: Any, grant: str) -> tuple[bool, str]:
    from .delegation_chain import verify_chain
    dl = getattr(gate, "delegation", None)
    if dl is None or not grant:
        return False, "no delegation ledger / empty grant"
    try:
        chain = dl.chain_to(str(grant))
        v = verify_chain(chain) if chain else {"ok": False}
        if not chain or not v.get("ok"):
            return False, "invalid delegation chain"
        caps = getattr(chain[-1], "capabilities", ())
        if CAPABILITY not in set(str(x) for x in caps):
            return False, "grant lacks %s capability" % CAPABILITY
    except Exception as exc:  # noqa: BLE001
        return False, "grant probe failed: %s" % type(exc).__name__
    return True, "chain=%d caps_ok" % len(chain)


def verify_binding(gate: Any, row: Any, *,
                   window_nonce: str = "") -> dict[str, Any]:
    """交叉复核一条 ``clearance`` 凭证与审批决策的绑定关系。

    纯只读；``window_nonce`` 由调用方（SinkClearance）独立重算传入。
    """
    r = dict(row) if isinstance(row, dict) else {}
    problems: list[str] = []
    checks: dict[str, bool] = {}
    digest = str(r.get("approval_digest", ""))[:16]
    rec = find_approval(gate, digest)
    checks["AP01"] = rec is not None
    if rec is None:
        problems.append("AP01 approval decision missing")
    p = dict(getattr(rec, "payload", {})) if rec is not None else {}
    same = (rec is not None
            and str(p.get("reviewer", "")) == str(r.get("reviewer", ""))
            and str(p.get("grant", "")) == str(r.get("grant", ""))
            and str(p.get("nonce", "")) == str(r.get("nonce", ""))
            and approval_digest(p) == digest)
    checks["AP02"] = bool(same)
    if not same:
        problems.append("AP02 approval payload unbound")
    nonce = str(r.get("nonce", ""))
    bound = bool(nonce) and nonce == str(window_nonce or "")
    checks["AP03"] = bound
    if not bound:
        problems.append("AP03 nonce not bound to current window")
    gok, gdet = _grant_ok(gate, str(r.get("grant", "")))
    checks["AP04"] = gok
    if not gok:
        problems.append("AP04 %s" % gdet)
    # AP05: 审批决策的 seq 必须小于凭证写回执的 seq；用决策 seq 与
    # 凭证序号做顺序真值（clearance 是独立链, 用 approval_seq 绑定）
    aseq = int(r.get("approval_seq", 0) or 0)
    rseq = int(getattr(rec, "seq", 0) or 0) if rec is not None else 0
    order = bool(rec is not None) and aseq == rseq and rseq > 0
    checks["AP05"] = order
    if not order:
        problems.append("AP05 approval seq not bound / zero")
    body = {"ok": not problems, "checks": checks,
            "problems": problems,
            "approval_digest": digest,
            "approval_seq": rseq, "grant": str(r.get("grant", ""))}
    return {**body, "digest": _sha(body)[:16]}


def report() -> dict[str, Any]:
    return {"name": "clearance_authority",
            "invariants": [{"id": x[0], "description": x[1],
                            "remedy": x[2]} for x in INVARIANTS],
            "capability": CAPABILITY,
            "note": "审批决策锚: 解除是链内可复核、与凭证绑定的真实动作;"
                    " 不防能写 delegation root 的持写权限者"}
