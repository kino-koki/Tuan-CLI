# -*- coding: utf-8 -*-
"""恢复落地保真：封条声明状态 vs 新进程实际状态的跨层不变量对账。

v95 把 v94 的 ``_evidence_sink_failed`` / ``sink_failures`` 写进 v3
封条，并在 ``restore_gate`` 里复现标志与计数 —— 但**没有复现漏写
凭证**。实测（v96 接线时复现）::

    A(失败会话): sink_failed=True sink_failures=1 lost=1 issued=3
    seal:        write_receipt_lost=1, write_receipt_head=74191fe8...
    B(重启):     sink_failed=True sink_failures=1 lost=0 issued=0
                 gaps()=[], chain_ok=True, registry ok=True

封条说"上次丢了 1 条"，新账本说"一条没丢、也没发过凭证"；
``sink_failures=1`` 与 ``receipt lost=0`` 自相矛盾，而 ``verify_seal``
只查封条内部一致性、``verify()`` 只查链内自洽、v91 manifest 首纪元锚
只比 head/count、v92 单调守卫只防洗白 —— **没有任何一层做"声明 vs
落地"的交叉真值**。v95 复现的是"计数"，不是"证据"。

本模块两层：

1. ``WriteReceiptLedger.materialize()``（在 ``evidence_write_receipt.py``）
   把封条声明的历史漏写落地成 append-only ``restored_loss`` 凭证，
   钉住 seal_digest / old_head / lost / sink_failures，可离线复核；
   同一封条只落地一次；**历史摘要不冒充本会话真实漏写**。
2. 这里的 ``assess()`` 把跨层约束写成 **RF01–RF11 条可证伪、带 ID、
   带 remedy** 的不变量，输入是只读快照，纯函数、离线可复核，
   输出 ``pass/fail/skipped`` 与绑定真实结果序列的 ``digest``。
   ``skipped`` 如实表示"无足够信息判定"而非假装通过。

与 v81 ``cross_ledger_invariants``（CUA 账本语义）互补：那边管目标/
契约/漂移/时间线，这边管核心证据层的重启保真；与链内 hash 互补：
hash 防事后改写，本层防"两边各自自洽、合起来撒谎"。

用法::

    from tuan_cli.core.restore_fidelity import assess, snapshot_gate
    r = assess(seal, snapshot_gate(gate), brake_probe=...)
    r["ok"], r["results"], r["digest"]
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

_VERSIONS_SUPPORTED = (3,)

INVARIANTS: tuple[tuple[str, str, str], ...] = (
    ("RF01", "封条复核通过", "损坏封条不得进入落地对账"),
    ("RF02", "sink 失败标志已延续", "v95 标志须在新进程原样置位"),
    ("RF03", "sink 失败计数不低于封条", "计数被静默清零即漏掉历史失血"),
    ("RF04", "历史漏写已落地为凭证", "materialize() 须把 lost 数落地, 不能只留计数"),
    ("RF05", "落地凭证绑定旧链头", "old_head 必须与封条 write_receipt_head 一致"),
    ("RF06", "manifest 与封条头部交叉真值", "v91 清单与 v95 独立字段必须同值"),
    ("RF07", "新凭证链结构自洽", "chain_ok 为 False 时不可当作健康恢复"),
    ("RF08", "元账本无异常", "meta_failures>0 须 fail-closed, 不静默"),
    ("RF09", "单调守卫已接受该封条", "restore_ledger / seal_seq 须有接受记录"),
    ("RF10", "制动器真的拦下 benign", "标志延续但工具仍放行等于没恢复"),
    ("RF11", "恢复动作账本自洽", "restore_ledger.verify() 须通过"),
    ("RF12", "历史摘要必须源自已接受封条", "restored_loss.seal_digest 须在单调守卫已接受集合中"),
    ("RF13", "历史摘要守恒", "条数与累计 lost 不得超过已接受封条数与实际失败计数上界"),
    ("RF14", "解除凭证绑定当前窗口且链自洽", "clearance 标志与凭证不得口头伪造"),
    ("RF15", "解除凭证有审批决策锚", "有效 clearance 须绑定真实 dossier 审批决策 + delegation 授权"),
    ("RF16", "整窗姿态恢复有审批决策锚", "fail_closed/degraded -> normal 须有 recovery_authority 消费或 v99 clearance 豁免"),
)


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def snapshot_gate(gate: Any) -> dict[str, Any]:
    """只读采集新进程状态快照；不写任何链、不改姿态。"""
    wr = getattr(gate, "write_receipts", None)
    v = wr.verify() if wr is not None else {}
    rl = getattr(gate, "restore_ledger", None)
    rl_v = rl.verify() if rl is not None else {}
    seq = getattr(gate, "seal_seq", None)
    seq_v = seq.verify() if seq is not None else {}
    reg = getattr(gate, "ledgers", None)
    reg_v = reg.verify().to_dict() if reg is not None else {}
    restored = wr.restored_losses() if wr is not None else []
    return {
        "evidence_sink_failed": bool(
            getattr(gate, "_evidence_sink_failed", False)),
        "guard_healthy": bool(getattr(gate, "_guard_healthy", True)),
        "posture": str(getattr(getattr(gate, "posture", None),
                               "posture", "")),
        "receipts": {
            "ok": bool(v.get("ok", False)),
            "chain_ok": bool(v.get("chain_ok", False)),
            "head": str(v.get("head", "")),
            "lost": int(v.get("lost", 0)),
            "issued": int(v.get("issued", 0)),
            "sink_failures": int(v.get("sink_failures", 0)),
            "meta_failures": int(v.get("meta_failures", 0)),
            "restored_losses": int(v.get("restored_losses", 0)),
            "restored_seals": int(v.get("restored_seals", 0)),
        },
        "restored_rows": [dict(x) for x in restored],
        "restore_ledger": {
            "ok": bool(rl_v.get("ok", False)),
            "last_decision": str(rl_v.get("last_decision", "")),
            "entries": int(rl_v.get("entries", 0)),
        },
        "seal_sequence": {
            "ok": bool(seq_v.get("ok", False)),
            "entries": int(seq_v.get("entries", 0)),
        },
        "accepted_digests": sorted({
            str(x.get("digest", ""))[:16] for x in
            (list(getattr(seq, "chain", [])) if seq is not None else [])
            if isinstance(x, dict) and x.get("digest")}),
        "accepted_restore_digests": sorted({
            str(x.get("seal_digest", ""))[:16] for x in
            (list(getattr(rl, "chain", [])) if rl is not None else [])
            if isinstance(x, dict)
            and str(x.get("decision", "")) == "accepted"}),
        "ledgers": {"ok": bool(reg_v.get("ok", False))},
        # v98: 证据 sink 解除凭证 (合规出口), 不进 manifest/封条
        "clearance": _clearance_snapshot(gate),
        # v99: 解除的审批决策锚 (真实 dossier 决策 + delegation 授权)
        "authority": _authority_snapshot(gate),
        # v100: 整窗姿态恢复的审批决策锚
        "recovery_authority": _recovery_authority_snapshot(gate),
    }


def _recovery_authority_snapshot(gate: Any) -> dict[str, Any]:
    """只读复核"整窗姿态恢复"是否有合法审批锚。

    v99 把解除钉成审批锚, 但 ``PostureBudget.recover`` 仍可靠任意
    reviewer 字符串 + 自动证据从 fail_closed 回 normal (v100 实测)。
    ``required`` 由**真实姿态链里的 recovery 事件**独立判定, 不认
    随包声称; v99 有效 clearance 视为等效审批 (SC07 已要求过审批)。
    """
    from .receipt_ledger import window_nonce
    posture = getattr(gate, "posture", None)
    if posture is None:
        return {"present": False, "required": False, "valid": False,
                "chain_ok": False, "consumed": False, "waived": False,
                "recovery_events": 0, "problems": ["no posture"],
                "approval_digest": "", "nonce": "",
                # 第二十轮: 探测失败不能伪装成"无恢复事件的健康 skipped"
                "probe_failed": True}
    try:
        chain = posture.verify_chain()
        recs = posture.chain()
        n = sum(1 for x in recs
                if str(x.get("kind", "")) == "recovery")
        # v101 接线时抓出的真实缺陷: 旧口径还要求"当前姿态 == normal",
        # 于是恢复后只要再来一次别的失血把姿态拉走, 曾有 recovery 事件
        # 但审批锚已失效的窗口就被如实洗成 skipped —— 守卫失效。
        # 恢复事件是**历史事实**, 不随当前姿态变化; required 只看链。
        required = n > 0
        nonce = window_nonce(posture.events())
        ra = getattr(gate, "recovery_approvals", None)
        cur = ra.current(nonce=nonce) if ra is not None else {}
        # 接线时抓出的真实耦合缺陷: recover 成功后会清空失血窗口,
        # posture.events() 变成空 -> nonce 与消费时不同, 刚签发的
        # 审批凭证永远"查不到", RF16 把合规恢复误判成无审批。
        # 回退到消费链尾记录的窗口, 并用真实 recovery 事件里的
        # recovery_authority=<digest> 标记做二次独立绑定。
        rows = list(getattr(ra, "chain", [])) if ra is not None else []
        if not cur.get("valid") and rows:
            nonce = str(rows[-1].get("nonce", ""))
            cur = ra.current(nonce=nonce) if ra is not None else {}
        v: dict[str, Any] = (ra.verify() if ra is not None
                             else {"ok": False})
        sc = getattr(gate, "sink_clearance", None)
        # 第十八轮: 旧 `waived` 只看 clearance 有效就无条件放行 RF16,
        # 与运行时 `_recovery_authority_check` 的收紧不同源 —— 旧窗口
        # clearance 可掩盖后续新失血窗口的无审批恢复。现在 v99 豁免用
        # 与签发侧同源的三项真值: 恢复窗口绑定 + 独立一次性消费标记 +
        # 真实 recovery 事件的 clearance digest 绑定; 不再有"有效
        # clearance 即洗白"的旁路。RA 审批路径仍走 cur/event_bound。
        sc_cur = sc.current() if sc is not None else {}
        clr_digest = str(sc_cur.get("digest", ""))[:16]
        win = str(getattr(gate, "_clearance_recovery_window", ""))
        used = str(getattr(gate, "_clearance_waiver_consumed", ""))
        evs = [x for x in recs
               if str(x.get("kind", "")) == "recovery"]
        last_detail = str(evs[-1].get("detail", "")) if evs else ""
        waived = (bool(sc_cur.get("valid")) and bool(win)
                  and used == win and bool(clr_digest)
                  and ("recovery_authority=%s" % clr_digest) in last_detail)
        digest = str(cur.get("digest", ""))
        event_bound = (bool(evs) and bool(digest)
                       and ("recovery_authority=%s" % digest[:16])
                       in last_detail)
        valid = bool(bool(cur.get("valid")) and event_bound) or waived
        return {"present": ra is not None,
                "required": bool(required), "valid": valid,
                "chain_ok": bool(v.get("ok")),
                "consumed": bool(cur.get("valid")),
                "waived": waived, "event_bound": event_bound,
                "recovery_events": n,
                "posture_chain_ok": bool(chain.get("ok")),
                "problems": [str(x) for x in
                             (v.get("problems") or [])],
                "approval_digest": digest,
                "nonce": str(nonce),
                "probe_failed": False}
    except Exception as exc:  # noqa: BLE001 - 探测失败不伪造健康
        return {"present": False, "required": False, "valid": False,
                "chain_ok": False, "consumed": False, "waived": False,
                "recovery_events": 0,
                "problems": ["probe failed: %s" % type(exc).__name__],
                "approval_digest": "", "nonce": "",
                "probe_failed": True}


def _authority_snapshot(gate: Any) -> dict[str, Any]:
    """只读复核当前有效凭证的审批绑定; 无凭证时如实标 absent。"""
    from .clearance_authority import verify_binding
    sc = getattr(gate, "sink_clearance", None)
    cur = sc.current() if sc is not None else {}
    if sc is None or not cur.get("valid") or not sc.chain:
        return {"present": False, "ok": False, "checks": {},
                "approval_digest": "", "approval_seq": 0}
    row = sc.chain[-1]
    b = verify_binding(gate, row,
                       window_nonce=sc.window_nonce())
    return {"present": True, "ok": bool(b["ok"]),
            "checks": dict(b["checks"]),
            "problems": list(b["problems"]),
            "approval_digest": str(b["approval_digest"]),
            "approval_seq": int(b["approval_seq"])}


def _clearance_snapshot(gate: Any) -> dict[str, Any]:
    """只读采集 SinkClearance 当前凭证状态; 无模块时如实标 absent。"""
    sc = getattr(gate, "sink_clearance", None)
    if sc is None:
        return {"present": False, "valid": False, "chain_ok": False,
                "digest": "", "nonce": "", "entries": 0}
    cur = sc.current()
    v = sc.verify()
    expected = ""
    if hasattr(sc, "window_nonce"):
        try:
            expected = str(sc.window_nonce())
        except Exception:  # noqa: BLE001 - 探测失败不伪造窗口真值
            expected = ""
    return {"present": True, "valid": bool(cur.get("valid")),
            "chain_ok": bool(v.get("ok")),
            "digest": str(cur.get("digest", "")),
            "nonce": str(cur.get("nonce", "")),
            "expected_nonce": expected,
            "entries": int(v.get("entries", 0))}


def _result(rid: str, status: str, detail: str = "") -> dict[str, str]:
    remedy = dict((x[0], x[2]) for x in INVARIANTS).get(rid, "")
    return {"id": rid, "status": status, "detail": detail,
            "remedy": remedy}


def assess(seal: Any, snap: dict[str, Any], *,
           brake_probe: bool | None = None) -> dict[str, Any]:
    """纯函数：封条声明 vs 新进程实际；可离线重算。

    ``brake_probe`` 由调用方真跑 ``before_tool`` 后传入；不传时 RF10
    如实 ``skipped``，不编造"制动器有效"的结论。
    """
    from .session_seal import verify_seal
    s = dict(seal) if isinstance(seal, dict) else {}
    check = verify_seal(s) if s else None
    version = int(s.get("version", 0) or 0)
    supported = version in _VERSIONS_SUPPORTED
    out: list[dict[str, str]] = []
    def add(rid: str, status: str, detail: str = "") -> None:
        out.append(_result(rid, status, detail))
    # RF01: 封条复核
    if check is None:
        add("RF01", "skipped", "no seal")
    else:
        add("RF01", "pass" if check.ok else "fail",
            "problems=%d" % len(check.problems))
    # 版本不支持的层如实 skipped (v1/v2 不含 sink 状态)
    ids = ("RF02", "RF03", "RF04", "RF05", "RF06", "RF07",
           "RF08", "RF09", "RF10", "RF11", "RF12", "RF13",
           "RF14", "RF15", "RF16")
    if not supported:
        for rid in ids:
            add(rid, "skipped", "version=%d: legacy_no_sink_state" % version)
    elif check is None or not check.ok:
        for rid in ids:
            add(rid, "skipped", "seal not verified")
    else:
        r = snap.get("receipts", {})
        rows = snap.get("restored_rows", [])
        sf = bool(s.get("evidence_sink_failed", False))
        n_sink = int(s.get("sink_failures", 0))
        n_lost = int(s.get("write_receipt_lost", 0))
        head = str(s.get("write_receipt_head", ""))
        # v98: sealed failed=True 但标志已被**合规凭证**解除时,
        # 不判红 —— 否则 v98 的 fail-closed 出口会被 v97 守卫
        # 立刻重新锁死。豁免必须有 RF14 校验过的真实凭证。
        cl = snap.get("clearance", {})
        cleared = (sf and not snap.get("evidence_sink_failed", False)
                   and bool(cl.get("present")) and bool(cl.get("valid"))
                   and bool(cl.get("chain_ok"))
                   and bool(cl.get("digest"))
                   and str(cl.get("nonce", ""))
                   == str(cl.get("expected_nonce", "")))
        add("RF02", "fail" if sf and not snap.get(
            "evidence_sink_failed", False) and not cleared else "pass",
            "sealed=%s actual=%s cleared_by=%s"
            % (sf, snap.get("evidence_sink_failed"),
               str(cl.get("digest", "")) if cleared else ""))
        act_sink = int(r.get("sink_failures", 0))
        add("RF03", "pass" if act_sink >= n_sink else "fail",
            "sealed=%d actual=%d" % (n_sink, act_sink))
        act_rest = int(r.get("restored_losses", 0))
        if n_lost > 0:
            add("RF04", "pass" if act_rest >= n_lost else "fail",
                "sealed=%d materialized=%d" % (n_lost, act_rest))
            bound = [x for x in rows
                     if str(x.get("seal_digest", "")) ==
                     str(s.get("digest", ""))[:16]]
            ok_head = (bool(bound) and all(
                str(x.get("old_head", "")) == head for x in bound))
            add("RF05", "pass" if ok_head else "fail",
                "sealed_head=%s rows=%d" % (head, len(bound)))
        else:
            add("RF04", "skipped", "no sealed losses")
            add("RF05", "skipped", "no sealed losses")
        man = s.get("ledger_manifest")
        row = (man.get("chains", {}).get("write_receipts")
               if isinstance(man, dict) else None)
        man_head = str(row.get("head", "")) if isinstance(row, dict) else ""
        add("RF06", "pass" if man_head and man_head == head else "fail",
            "manifest=%s sealed=%s" % (man_head, head))
        add("RF07", "pass" if bool(r.get("chain_ok")) else "fail",
            "chain_ok=%s" % r.get("chain_ok"))
        meta = int(r.get("meta_failures", 0))
        add("RF08", "pass" if meta == 0 else "fail",
            "meta_failures=%d" % meta)
        rl = snap.get("restore_ledger", {})
        sq = snap.get("seal_sequence", {})
        accepted = (bool(sq.get("ok")) and int(sq.get("entries", 0)) > 0
                    and bool(rl.get("ok")) and int(rl.get("entries", 0)) > 0)
        add("RF09", "pass" if accepted else "fail",
            "seq_entries=%d ledger_entries=%d ledger_ok=%s"
            % (sq.get("entries", 0), rl.get("entries", 0), rl.get("ok")))
        if brake_probe is None:
            add("RF10", "skipped", "no runtime brake probe supplied")
        else:
            add("RF10", "pass" if bool(brake_probe) else "fail",
                "brake_probe=%s" % bool(brake_probe))
        add("RF11", "pass" if bool(rl.get("ok")) else "fail",
            "restore_ledger_ok=%s" % rl.get("ok"))
        accepted_set: set[str] = set(snap.get("accepted_digests", []))
        accepted_rl: set[str] = set(
            snap.get("accepted_restore_digests", []))
        digests = [str(x.get("seal_digest", ""))[:16]
                   for x in rows]
        orphans = [x for x in digests
                   if x and (x not in accepted_set
                             or x not in accepted_rl)]
        add("RF12", "fail" if orphans else "pass",
            "orphans=%d accepted=%d"
            % (len(orphans), len(accepted_set)))
        n_seals = int(r.get("restored_seals", 0))
        n_rest = int(r.get("restored_losses", 0))
        cap = act_sink + n_lost
        add("RF13", "fail" if (
            n_seals > max(1, len(accepted_set)) or n_rest > cap)
            else "pass",
            "seals=%d/%d losses=%d/%d" % (
                n_seals, len(accepted_set), n_rest, cap))
        # v98: 口头 clearance 不得豁免 RF02。凭证必须链自洽、
        # 有 digest/nonce、且 nonce 与**当前失败窗口**指纹一致
        # (expected_nonce 由 SinkClearance.window_nonce() 独立重算)。
        bad_cl = bool(cl.get("present")) and (
            not cl.get("chain_ok")
            or not cl.get("expected_nonce"))
        if cl.get("valid") and (
                len(str(cl.get("digest", ""))) != 16
                or len(str(cl.get("nonce", ""))) != 16
                or str(cl.get("nonce", ""))
                != str(cl.get("expected_nonce", ""))
                or int(cl.get("entries", 0)) < 1):
            bad_cl = True
        add("RF14", "fail" if bad_cl else "pass",
            "present=%s valid=%s chain_ok=%s window_bound=%s"
            % (cl.get("present"), cl.get("valid"),
               cl.get("chain_ok"),
               str(cl.get("nonce", ""))
               == str(cl.get("expected_nonce", ""))))
        ra16 = snap.get("recovery_authority", {})
        # v100: 整窗姿态恢复 (posture 链里真有 recovery 事件且已回
        # normal) 必须有合法审批锚; 无恢复事件如实 skipped 不假装通过。
        # 第二十轮: 探测失败被吞成 required=False 的兜底摘要时, 旧口径
        # 把"读不到姿态链"当成"这个窗口没有恢复事件"如实 skipped —— 而
        # 真实姿态链里可能恰有 recovery 事件, 审批锚已失效却无人对账。
        # probe_failed 显式判红, 与运行时 authority_guard 同源。
        if ra16.get("probe_failed"):
            add("RF16", "fail", "recovery authority probe failed: "
                "approval anchor unverifiable")
        elif ra16.get("required"):
            add("RF16", "fail" if not ra16.get("valid") else "pass",
                "required=%s valid=%s consumed=%s waived=%s events=%d"
                % (ra16.get("required"), ra16.get("valid"),
                   ra16.get("consumed"), ra16.get("waived"),
                   int(ra16.get("recovery_events", 0))))
        else:
            add("RF16", "skipped", "no posture recovery in this window")

        au = snap.get("authority", {})
        # v99: 有效解除凭证必须有真实审批决策锚 (AP01-AP05);
        # 无凭证时如实跳过, 不假装"不需要审批"。
        if cl.get("valid"):
            add("RF15", "fail" if not au.get("ok") else "pass",
                "checks=%s problems=%d" % (
                    au.get("checks", {}), len(au.get("problems", []))))
        else:
            add("RF15", "skipped", "no valid clearance in this window")
    statuses = {x["status"] for x in out}
    ok = "fail" not in statuses
    body = {"ok": ok, "version": version,
            "supported": supported, "results": [dict(x) for x in out],
            "pass": sum(1 for x in out if x["status"] == "pass"),
            "fail": sum(1 for x in out if x["status"] == "fail"),
            "skipped": sum(1 for x in out if x["status"] == "skipped"),
            "failed_ids": [x["id"] for x in out
                           if x["status"] == "fail"],
            "note": "封条声明 vs 新进程落地; skipped 如实表示无足够信息;"
                    " v97 接进 _before 做持续守卫; v98 接受合规解除凭证;"
                    " v99 解除须有审批决策锚; v100 整窗姿态恢复须有审批锚"}
    return {**body, "digest": _sha(body)[:16]}


def verify_claim(claimed: Any, seal: Any,
                 snap: dict[str, Any], *,
                 brake_probe: bool | None = None) -> dict[str, Any]:
    """对随包结论离线重算，防改写。"""
    v = assess(seal, snap, brake_probe=brake_probe)
    c = dict(claimed) if isinstance(claimed, dict) else {}
    errs: list[str] = []
    if c.get("digest") != v["digest"]:
        errs.append("digest mismatch")
    if bool(c.get("ok")) != v["ok"]:
        errs.append("ok mismatch")
    if list(c.get("failed_ids", [])) != v["failed_ids"]:
        errs.append("failed_ids mismatch")
    return {"ok": not errs, "problems": errs, "recomputed": v}


def report() -> dict[str, Any]:
    return {"name": "restore_fidelity",
            "versions": list(_VERSIONS_SUPPORTED),
            "invariants": [{"id": x[0], "description": x[1],
                            "remedy": x[2]} for x in INVARIANTS],
            "note": "声明 vs 落地的跨层真值; 与链内 hash / v81 语义"
                    "不变量 / v91 manifest 锚互补"}
