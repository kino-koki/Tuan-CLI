# -*- coding: utf-8 -*-
"""运行时审批锚守卫：RF16 不该只在封条续跑语境生效。

v101 实测复现的真实缺口（局部一致、全局撒谎）::

    g = ExecutionGate("s", workspace="")
    for k in ("audit_write_failed", "isolation_degraded",
              "guard_unwired"): g.observe_bleed(k)
    ap = g.authorize_recovery(reviewer="ops",
        grant=g.delegation_root(("posture_recovery",)))
    g.recover(reason="逐项复核", reviewer="ops", approval=ap)
    g.ledgers.anchor()
    g.recovery_approvals = RecoveryApprovalLedger()   # 静默换成空实例
    g.ledgers.anchor()                               # -> ok=True (漏登记)
    g.before_tool("read_file", "{}", ctx)            # -> gate allow

v100 的恢复审批消费账本与 v99 的解除凭证链**没登记进** v89 的
``LedgerRegistry``，``anchor()`` 的 ``ledger_replaced`` /
``head_regression`` 看不到；v91 v2 manifest 从注册表汇总，封条也不含
它们；v90 并发守恒同样不含。更关键的是：v97 的持续守卫绑定
``_fidelity_seal``，只有 ``restore_from_seal`` 之后才每轮跑
``assess()`` —— **普通会话压根不跑保真对账**，RF16 完全不生效。
姿态链里明明有 ``recovery`` 事件（独立真值），
``snapshot_gate()['recovery_authority']['valid']`` 也如实为 False，
却没有任何运行时层把这个不一致喂回制动器，三个 benign 全放行。

本模块提供**不依赖封条**的每轮只读守卫：

- ``assess(gate)`` 汇总三条独立真值：v100 ``recovery_authority``
  摘要（姿态链真实 recovery 事件 + 消费链/豁免绑定）、v99
  ``authority`` 摘要、``LedgerRegistry.names`` 注册完整性；
  输出 ``ok / required / gap / skipped / problems / remedy / digest``。
- ``verify_report(claimed, gate)`` 纯函数离线重算，防随包结论被改写。

``ExecutionGate._before`` 每轮调用：``gap`` 时喂
``recovery_authority_gap`` 失血（4.0）并在**发现轮直接 deny**，绕过
degraded 的 benign 放行（与 v94 硬 fail-closed 同构）。无恢复事件的
窗口如实 ``skipped``，健康窗口不改裁决口径。

诚实边界：只读快照对账，不落盘不带签名；``skipped`` 不是 ``pass``；
守卫不阻止"合法再审批 + 再恢复"（那是合规路径，姿态链会多一个
recovery 事件且消费链相应增长）。与 v89 注册表、v91 manifest、
v97 持续守卫、v99/v100 审批锚**互补**，不互相替代；注册完整性与
封条清单是两层独立真值。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

REQUIRED_LEDGERS: tuple[str, ...] = ("sink_clearance",
                                    "recovery_approvals")

RULES: tuple[tuple[str, str, str], ...] = (
    ("AG01", "恢复窗口必须有有效审批锚",
     "姿态链真有 recovery 事件且回 normal 时, 须有消费链绑定或 v99 clearance 豁免"),
    ("AG02", "审批消费链自身可复核", "recovery_approvals.verify() 须 ok"),
    ("AG03", "两条新链已登记进 LedgerRegistry",
     "漏登记时 anchor() 的 ledger_replaced 看不到换实例"),
    ("AG04", "解除凭证链自身可复核",
     "sink_clearance.verify() 须 ok; 改坏凭证不得靠 v99 摘要蒙混"),
    ("AG05", "注册表纪元链自身可复核",
     "ledgers.verify() 须 ok; 改坏纪元链不得只在封存时才被发现"),
    ("AG06", "封条声明全集在运行时逐条可复核",
     "chain_health 与 verdicts_from_gate 同源; 声明了却没人每轮看的链必须判 gap"),
)


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def assess(gate: Any) -> dict[str, Any]:
    """只读评估当前运行态的审批锚一致性; 不依赖任何封条。"""
    from .restore_fidelity import snapshot_gate
    problems: list[str] = []
    checks: dict[str, bool] = {}
    try:
        snap = snapshot_gate(gate)
    except Exception as exc:  # noqa: BLE001 - 探测失败不伪造健康
        body = {"ok": False, "required": False, "gap": True,
                "skipped": False, "checks": {}, "problems": [
                    "snapshot failed: %s" % type(exc).__name__],
                "remedy": "修复守卫只读探测后重试",
                "registry_names": [], "recovery_events": 0,
                "probe_failed": True}
        return {**body, "digest": _sha(body)[:16]}
    ra = dict(snap.get("recovery_authority") or {})
    names = list(getattr(getattr(gate, "ledgers", None),
                         "names", []) or [])
    required = bool(ra.get("required"))
    # 第二十轮: _recovery_authority_snapshot 内部探测异常会被它自己吞成
    # required=False / chain_ok=False 的兜底摘要。旧口径把它当成"这个窗口
    # 没有恢复事件"的健康 skipped, 于是姿态链里明明有 recovery 事件、
    # 审批消费链甚至已被抹掉, 运行时守卫仍 ok=True / gap=False, 三个
    # benign 全放行 —— v101 自己的"探测失败不伪造健康"边界被破坏。
    # 探测失败必须显式判 gap, 发现轮直接 deny (与 v94 硬 fail-closed 同构)。
    probe_failed = bool(ra.get("probe_failed"))
    checks["AG01"] = (not required and not probe_failed) or bool(
        ra.get("valid"))
    if not checks["AG01"]:
        problems.append("AG01 recovery event without valid approval anchor")
    if probe_failed:
        problems.append("AG01 recovery authority probe failed: "
                        "anchor unverifiable")
    checks["AG02"] = bool(ra.get("chain_ok", True))
    # 第二十一轮: 旧口径只在 required (姿态链有 recovery 事件) 时把
    # AG02 坏链算 gap; 无恢复事件窗口里消费链被改坏仍 ok=True / gap=False,
    # 与 v102 补 AG04/AG05 的"链自身坏了运行态无感"同构。链的自洽是
    # 结构性真值, 不依赖当前窗口有没有恢复事件。
    if not checks["AG02"]:
        problems.append("AG02 approval consumption chain not verifiable")
    missing: list[str] = [x for x in REQUIRED_LEDGERS
                          if x not in names]
    checks["AG03"] = not missing
    if missing:
        problems.append("AG03 unregistered ledgers: %s"
                        % ",".join(missing))
    # v102: AG02 只看恢复审批消费链, 解除凭证链与注册表纪元链
    # 改坏时此前运行态无感 —— 实测把 clearance 链尾 reviewer 清空后
    # 三个 benign 仍全 gate allow, AG01-AG03 全绿, _clearance_snapshot
    # 早如实 chain_ok=False 却没人喂回制动器。v97 的 RF14 只在有
    # _fidelity_seal 的续跑会话里查。
    cl = dict(snap.get("clearance") or {})
    cl_present = bool(cl.get("present")) and int(cl.get("entries", 0)) > 0
    checks["AG04"] = (not cl_present) or bool(cl.get("chain_ok"))
    if cl_present and not checks["AG04"]:
        problems.append("AG04 clearance chain not verifiable")
    reg = getattr(gate, "ledgers", None)
    try:
        reg_ok = bool(reg is not None and reg.verify().ok)
    except Exception:  # noqa: BLE001 - 探测失败不伪造健康
        reg_ok = False
    checks["AG05"] = reg_ok
    if not reg_ok:
        problems.append("AG05 ledger epoch chain not verifiable")
    gap = (bool(required) and not checks["AG01"]) or not checks["AG02"]
    # 注册缺失本身也是结构性 gap (即使当前没有 recovery 事件):
    # 漏登记会让未来的锚定/封条都看不到这两条链。
    gap = gap or bool(missing) or probe_failed
    # v102: clearance / 纪元链自身坏了同样是 gap (另起一行, 不改写
    # 云端第二十轮静态钉住的探测失败判据)
    gap = gap or not checks["AG04"] or not checks["AG05"]
    # v103: 封条 chain_verdicts 声明了 10 条链"封存时可复核", 但
    # AG01-AG05 每轮只覆盖其中几条; v97 的 RF 组也没有对应不变量
    # (只在 restore 那一刻落地复核一次)。实测改坏 clock_guard.chain
    # 后 AG 全绿、持续守卫全绿、benign 放行, 离线 audit 却判红 ——
    # "声明了却没人每轮看"。AG06 复用 session_seal.chain_health
    # 的**同源**逐条真值 (与 verdicts_from_gate / audit_chain_verdicts
    # 同一套 _chain_ok 映射), 让三层不再是三套各说各话的口径。
    from .session_seal import _CHAIN_VERIFY, chain_health
    try:
        ch = chain_health(gate)
    except Exception as exc:  # noqa: BLE001 - 探测失败不伪造健康
        ch = {"ok": False, "chains": {}, "bad": [
            "probe failed: %s" % type(exc).__name__], "count": 0}
    ch_bad = list(ch.get("bad") or [])
    checks["AG06"] = (bool(ch.get("ok"))
                      and int(ch.get("count", 0)) == len(_CHAIN_VERIFY))
    if not checks["AG06"]:
        problems.append("AG06 chain health gap: %s"
                        % (",".join(ch_bad) or "probe incomplete"))
    # v103: 另起一行, 不改写云端第二十轮静态钉住的探测失败判据
    gap = gap or not checks["AG06"]
    body = {"ok": not problems, "required": required,
            "gap": gap,
            "skipped": not required and not missing and not probe_failed,
            "checks": checks, "problems": problems,
            "remedy": ("重新签发审批凭证并恢复, 或修复注册表登记; "
                       "不要清空姿态链 recovery 事件" if gap else ""),
            "valid": bool(ra.get("valid")),
            "consumed": bool(ra.get("consumed")),
            "waived": bool(ra.get("waived")),
            "event_bound": bool(ra.get("event_bound")),
            "chain_ok": bool(ra.get("chain_ok", True)),
            "approval_digest": str(ra.get("approval_digest", "")),
            "nonce": str(ra.get("nonce", "")),
            "recovery_events": int(ra.get("recovery_events", 0)),
            "clearance_present": cl_present,
            "clearance_chain_ok": bool(cl.get("chain_ok", True)),
            "registry_chain_ok": reg_ok,
            "chain_health_ok": bool(ch.get("ok")),
            "chain_health_bad": ch_bad,
            "chain_health_count": int(ch.get("count", 0)),
            "registry_names": sorted(names),
            "probe_failed": probe_failed,
            "invariants": len(RULES)}
    return {**body, "digest": _sha(body)[:16]}


def verify_report(claimed: Any, gate: Any) -> dict[str, Any]:
    """离线重算守卫结论, 防随包摘要被事后改写。"""
    recomputed = assess(gate)
    c = dict(claimed) if isinstance(claimed, dict) else {}
    errs: list[str] = []
    if c.get("digest") != recomputed["digest"]:
        errs.append("digest mismatch")
    if bool(c.get("ok")) != recomputed["ok"]:
        errs.append("ok mismatch")
    if bool(c.get("gap")) != recomputed["gap"]:
        errs.append("gap mismatch")
    # v103: 随包同源摘要也不得改写 (伪造 chain_health_bad 把坏链
    # 说成干净, 旧 verify_report 只比 ok/gap/digest 看不出来)。
    if list(c.get("chain_health_bad") or []) != list(
            recomputed["chain_health_bad"]):
        errs.append("chain_health_bad mismatch")
    if bool(c.get("chain_health_ok")) != recomputed["chain_health_ok"]:
        errs.append("chain_health_ok mismatch")
    # 第二十三轮: 逐字段比对会不断漏掉新字段 (实测改 chain_health_count
    # 或整个 checks 判据字典、保留 digest/ok/gap 后旧 verify_report 判绿,
    # "防随包摘要被事后改写"形同虚设)。改为重算 claimed **body 全集**的
    # digest: 任一字段 (含未来新增) 被改写都会与随包 digest 不符。
    if _sha({k: v for k, v in c.items()
             if k != "digest"})[:16] != str(c.get("digest", "")):
        errs.append("body digest mismatch")
    return {"ok": not errs, "problems": errs,
            "recomputed": recomputed}


def report() -> dict[str, Any]:
    return {"name": "authority_guard",
            "rules": [{"id": x[0], "description": x[1],
                       "remedy": x[2]} for x in RULES],
            "required_ledgers": list(REQUIRED_LEDGERS),
            "note": "RF16 的运行时对偶: 不依赖 _fidelity_seal, 每轮只读复核;"
                    " v102 扩到 clearance/registry 两条链的自身可复核性;"
                    " v103 AG06 复用 chain_health 同源逐条复核声明全集;"
                    " 与 v89 registry / v91 manifest / v97 守卫互补"}
