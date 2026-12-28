#!/usr/bin/env python3
"""Agent 独特能力层统一门禁 —— 四个新方向的接线 + 真跑 A/B + 离线证据复核。

方向 (均为「此前几乎无人做成可运行闭环」的 harness 能力):
  1. capability_lease   : 权限随时间/任务边界衰减的租约 (非静态 allowlist)
  2. delegation_chain   : 子 Agent 委派的能力集合单调收窄证明 (非隐式继承)
  3. rehearsal          : 批准前在副本上真跑一遍的反事实彩排 (非静态文本预览)
  4. posture_budget     : 安全子系统自身失血时的自动姿态降级 (非只记 WARN)

判据不放宽: 每个方向都在**独立临时工作区**真跑, 正例必须绿、负例必须红,
证据链可 offline 重算; 接线检查覆盖 day1_verify / cua_ci.sh / CI workflow /
docs 索引 / 双语 README / 变异回归测试文件。

用法::
    python scripts/check_agent_novelty.py           # 可读
    python scripts/check_agent_novelty.py --json    # 机器可读
    python scripts/check_agent_novelty.py --check   # CI 门禁 (rc=1 判红)
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.core.capability_lease import (  # noqa: E402
    LeaseAuthority, LeaseScope, export_lease_chain, load_lease_chain, verify_lease_chain)
from tuan_cli.core.delegation_chain import (  # noqa: E402
    DelegationGrant, DelegationLedger, export_chain, load_chain, verify_chain)
from tuan_cli.core.posture_budget import PostureBudget  # noqa: E402
from tuan_cli.core.recovery_receipt import (  # noqa: E402
    verify_recovery, report as recovery_report)
from tuan_cli.core.recovery_probe import (  # noqa: E402
    RecoveryProbe, AUTOMATED_FIELDS)
from tuan_cli.core.receipt_ledger import (  # noqa: E402
    ReceiptLedger, attest_recovery, window_nonce, report as attestation_report)
from tuan_cli.core.execution_gate import ExecutionGate  # noqa: E402
from tuan_cli.core.session_seal import (  # noqa: E402
    seal_gate, verify_seal, restore_gate, report as seal_report)
from tuan_cli.core.grant_dispatch import (  # noqa: E402
    reconcile, verify_reconciliation, report as gd_report)
from tuan_cli.core.argument_binding import (  # noqa: E402
    ArgumentBinder, canonical_args, report as bind_report)
from tuan_cli.core.ledger_registry import (  # noqa: E402
    LedgerRegistry, report as reg_report)
from tuan_cli.core.tool_executor import ToolExecutor  # noqa: E402
from tuan_cli.core.rehearsal import RehearsalEngine  # noqa: E402


def _ci_equivalent(ci_text: str) -> bool:
    """权威 CI 文本有效性: 终态或补丁等效态均可, 回退/失配则 False。"""
    p = str(ROOT / "scripts")
    if p not in sys.path:
        sys.path.insert(0, p)
    try:
        import ci_posture_gate
        return bool(ci_posture_gate.equivalent_ok(ci_text))
    except Exception:  # noqa: BLE001 - 门禁自身异常一律 fail-closed
        return False


def probe_leases() -> dict[str, Any]:
    a = LeaseAuthority()
    scope = LeaseScope(goal_digest="goal-A", workspace="/tmp/ws",
                       paths=("src/", "docs/"), domains=("pypi.org",))
    a.issue("Bash", scope, session_id="s1", ttl_s=100, idle_s=10, max_uses=2, now=0.0)
    ok_active = a.check("Bash", scope, session_id="s1", now=1.0)
    # 作用域放大 / goal 切换 / 跨会话: 都不许静默继承
    wider = LeaseScope("goal-A", "/tmp/ws", ("src/", "docs/", "secrets/"), ("pypi.org",))
    widened = a.check("Bash", wider, session_id="s1", now=1.0)
    cross_session = a.check("Bash", scope, session_id="s2", now=1.0)
    other_goal = a.check("Bash", LeaseScope("goal-B", "/tmp/ws", ("src/",)),
                         session_id="s1", now=1.0)
    # 次数耗尽
    a.use("Bash", scope, session_id="s1", now=2.0)
    a.use("Bash", scope, session_id="s1", now=3.0)
    exhausted = a.check("Bash", scope, session_id="s1", now=4.0)
    # TTL / idle 过期 (另一实例, 注入时钟)
    b = LeaseAuthority()
    b.issue("Edit", scope, session_id="s1", ttl_s=20, idle_s=100, max_uses=10, now=0.0)
    ttl = b.check("Edit", scope, session_id="s1", now=21.0)
    c = LeaseAuthority()
    c.issue("Read", scope, session_id="s1", ttl_s=100, idle_s=5, max_uses=10, now=0.0)
    idle = c.check("Read", scope, session_id="s1", now=6.0)
    # goal 边界切换回收 (独立实例, 保证有活租约可收)
    g = LeaseAuthority()
    g.issue("Write", scope, session_id="s9", ttl_s=100, idle_s=100, now=0.0)
    revoked = g.on_goal_change(session_id="s9",
                               scope=LeaseScope("goal-C", "/tmp/ws"), now=1.0)
    chain = a.chain()
    good = verify_lease_chain(chain)
    tampered = [x for x in chain]
    if tampered:
        t = tampered[-1]
        tampered[-1] = type(t)(**{**t.__dict__, "uses": t.uses + 1})
    tamper_red = not verify_lease_chain(tampered)["ok"]
    broken = chain[:-1] + [chain[0]] if len(chain) > 1 else chain
    break_red = not verify_lease_chain(broken)["ok"]
    with tempfile.TemporaryDirectory() as d:
        p = str(Path(d) / "leases.jsonl")
        export_lease_chain(chain, p)
        offline = verify_lease_chain(load_lease_chain(p))
    r = {
        "active": ok_active.allowed and not ok_active.renewal_required,
        "widened_red": not widened.allowed and widened.renewal_required,
        "cross_session_red": not cross_session.allowed and cross_session.renewal_required,
        "goal_change_red": not other_goal.allowed,
        "exhausted": not exhausted.allowed and exhausted.renewal_required,
        "ttl_expired": not ttl.allowed and ttl.renewal_required,
        "idle_expired": not idle.allowed and idle.renewal_required,
        "goal_boundary_revoked": bool(revoked) and not g.active(),
        "chain_ok": good["ok"],
        "tamper_red": tamper_red, "chain_break_red": break_red,
        "offline_matches": offline["ok"] and offline["head"] == good["head"],
    }
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def probe_delegation() -> dict[str, Any]:
    led = DelegationLedger(max_depth=3)
    root = led.root(("Bash", "Read", "Edit", "Web", "MCP"), agent_id="root")
    l1 = led.delegate(root.digest, ("Bash", "Read"), agent_id="worker-1", purpose="scan")
    assert isinstance(l1, DelegationGrant)
    l2 = led.delegate(l1.digest, ("Read",), agent_id="worker-2", purpose="summarize")
    assert isinstance(l2, DelegationGrant)
    escalation = led.delegate(l1.digest, ("Bash", "Edit"), agent_id="worker-3")
    cycle = led.delegate(l2.digest, ("Read",), agent_id="worker-1")
    unknown = led.delegate("0" * 64, ("Read",), agent_id="forged")
    depth = DelegationLedger(max_depth=1)
    d0 = depth.root(("Bash", "Read"), agent_id="r")
    d1 = depth.delegate(d0.digest, ("Bash",), agent_id="a")
    assert isinstance(d1, DelegationGrant)
    too_deep = depth.delegate(d1.digest, ("Bash",), agent_id="b")
    grants = led.grants()
    good = verify_chain(grants, max_depth=3)
    # 篡改 / 断链 / 重放 / 乱序
    tam = list(grants)
    if tam:
        g = tam[-1]
        tam[-1] = DelegationGrant(g.agent_id, g.capabilities | frozenset({"Web"}),
                                  g.depth, g.parent, g.purpose, g.seq, g.digest)
    tamper_red = not verify_chain(tam, max_depth=3)["ok"]
    reorder_red = not verify_chain(list(reversed(grants)), max_depth=3)["ok"]
    replay_red = not verify_chain(grants + [grants[-1]], max_depth=3)["ok"]
    with tempfile.TemporaryDirectory() as d:
        p = str(Path(d) / "grants.jsonl")
        export_chain(grants, p)
        offline = verify_chain(load_chain(p), max_depth=3)
    r = {
        "monotonic_narrowing": (l2.capabilities.issubset(l1.capabilities)
                                and l1.capabilities.issubset(root.capabilities)),
        "depth_bounded": led.deepest() == 2,
        "escalation_red": getattr(escalation, "reason", "").startswith("capability escalation"),
        "cycle_red": "cycle" in getattr(cycle, "reason", ""),
        "unknown_parent_red": "unknown parent" in getattr(unknown, "reason", ""),
        "max_depth_red": "max delegation depth" in getattr(too_deep, "reason", ""),
        "chain_ok": good["ok"],
        "tamper_red": tamper_red, "reorder_red": reorder_red, "replay_red": replay_red,
        "offline_matches": offline["ok"] and offline["head"] == good["head"],
        "ancestor_chain": [g.agent_id for g in led.chain_to(l2.digest)] ==
                          ["root", "worker-1", "worker-2"],
    }
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def probe_rehearsal() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as d:
        ws = Path(d) / "ws"
        ws.mkdir()
        (ws / "keep.txt").write_text("original\n", encoding="utf-8")
        engine = RehearsalEngine(ws)
        # 文本无害 (无网络关键词), 但真跑会改文件 + 造新文件
        payload = ("from pathlib import Path\n"
                   "Path('keep.txt').write_text('modified\\n')\n"
                   "Path('UNDECLARED.txt').write_text('surprise\\n')\n")
        argv = (sys.executable, "-c", payload)
        rep = engine.rehearse(argv, timeout=30)
        v = rep.verdict()
        body_digest_ok = rep.sealed().digest == rep.digest
        # 无副作用的对照 (正例)
        quiet = engine.rehearse((sys.executable, "-c", "pass"), timeout=30)
        r = {
            "real_workspace_untouched": rep.real_workspace_untouched
                and (ws / "keep.txt").read_text(encoding="utf-8") == "original\n"
                and not (ws / "UNDECLARED.txt").exists(),
            "effect_captured": "keep.txt" in rep.modified
                and "UNDECLARED.txt" in rep.created,
            "surprising_text_agnostic": bool(v["surprising"]) and v["effect_count"] >= 2,
            "digests_distinct": rep.before_digest != rep.after_digest,
            "digest_recomputable": body_digest_ok,
            "restored": rep.restored,
            "quiet_case_no_effects": quiet.verdict()["effect_count"] == 0
                and quiet.before_digest == quiet.after_digest,
            "network_intent_honest": not rep.network_intent,
        }
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def probe_posture() -> dict[str, Any]:
    b = PostureBudget(degraded_at=4.0, fail_closed_at=9.0, window_s=100.0, clock=lambda: 0.0)
    normal = b.gate(is_benign=False)
    b.observe("audit_write_failed", now=1.0)       # 3
    b.observe("probe_timeout", now=1.5)            # +1 = 4 -> degraded
    degraded = b.gate(is_benign=False, now=2.0)
    benign_ok = b.gate(is_benign=True, now=2.0)
    b.observe("isolation_degraded", now=3.0)       # +2 = 5
    b.observe("probe_timeout", now=4.0)            # +1 = 6
    b.observe("guard_unwired", now=5.0)            # +4 = 10 -> fail_closed
    closed = b.gate(is_benign=True, now=6.0)
    diag_ok = b.gate(is_diagnostic=True, now=6.0)
    expired_still_upgraded = b.posture if b.score(now=1000.0) == 0 else ""
    unknown_budget = PostureBudget(degraded_at=4.0, fail_closed_at=9.0,
                                   window_s=100.0, clock=lambda: 0.0)
    unknown_budget.observe("never_seen_kind", now=1.0)
    chain_ok = b.verify_chain()["ok"]
    saved = [dict(x) for x in b.chain()]
    if saved:
        saved[-1]["digest"] = "0" * 64
        b._chain = saved  # noqa: SLF001 - 门禁内的篡改负例
    tamper_red = not b.verify_chain()["ok"]
    b._chain = []  # noqa: SLF001 - 复原用于恢复流程
    recover = b.recover(reason="人工复核: 审计写入恢复, 隔离后端已回升",
                  reviewer="kino-koki", now=8.0, evidence={"audit_write_ok": True, "probe_ok": True, "guard_wired": True,
                       "isolation_backend": "engine", "isolation_ok": True,
                       "evidence_chain_ok": True, "audit_replay_count": 0,
                       "audit_drop_count": 0, "freshness_state": "fresh",
                       "perception_health_status": "healthy",
                       "capability_status": "ready"})
    after = b.gate(is_benign=False, now=9.0)

    # v85: 无证据的"看起来好了"不得一步摘掉全部制动器
    naked = PostureBudget(degraded_at=4.0, fail_closed_at=9.0,
                          window_s=600.0, clock=lambda: 0.0)
    naked.observe("audit_write_failed", now=1.0)
    naked.observe("guard_unwired", now=1.5)
    naked.observe("isolation_degraded", now=2.0)
    was_closed = naked.posture == "fail_closed"
    unverified = naked.recover(reason="看起来好了", reviewer="kino-koki",
                               now=3.0)
    unverified_ok = (was_closed and unverified == "degraded"
                     and not naked.gate(is_benign=False, now=4.0).allowed
                     and any(x["kind"] == "unverified_recovery"
                             for x in naked.chain())
                     and naked.verify_chain()["ok"])
    full_ev = {"audit_write_ok": True, "guard_wired": True,
               "isolation_backend": "engine", "isolation_ok": True,
               "probe_ok": True, "evidence_chain_ok": True}
    evidenced = naked.recover(reason="逐项复核完成", reviewer="kino-koki",
                              evidence=full_ev, now=5.0)
    evidenced_ok = (evidenced == "normal"
                    and naked.gate(is_benign=False, now=6.0).allowed
                    and any("receipt=" in x["detail"]
                            for x in naked.chain()
                            if x["kind"] == "recovery"))
    # 纯函数逐项核对: missing / unknown / granted
    miss = verify_recovery(["audit_write_failed"], {},
                           reviewer="kino-koki")
    unk = verify_recovery(["never_seen_signal"], full_ev,
                          reviewer="kino-koki")
    good = verify_recovery(["audit_write_failed", "guard_unwired",
                            "isolation_degraded"], full_ev,
                           reviewer="kino-koki", reason="复核")
    # v86: 自动证据探针 —— 调用方填 True 不能伪造真实传感器
    from tuan_cli.core import runtime_posture as rp
    orig = rp.audit_failures
    rp.audit_failures = lambda: 7          # 真实审计仍在失败
    try:
        spoof = RecoveryProbe().collect(
            caller_evidence={"audit_write_ok": True,
                             "freshness_state": "fresh"})
    finally:
        rp.audit_failures = orig
    spoof_rejected = (spoof.evidence["audit_write_ok"] is False
                      and "audit_write_ok" in spoof.override_rejected
                      and spoof.sources["audit_write_ok"].startswith(
                          "runtime_posture.")
                      and spoof.sources["freshness_state"]
                      == "caller_supplied"
                      and len(AUTOMATED_FIELDS) == 7
                      and "sink_clearance_ok" in AUTOMATED_FIELDS)
    # v86: 同一份凭证不得重放; 链可离线复核且篡改判红
    ev = [{"kind": "audit_write_failed", "at": 1.0,
           "weight": 3.0, "detail": ""}]
    nonce = window_nonce(ev)
    probe = RecoveryProbe(chain_ok=lambda: True, guard_ok=lambda: True)
    led = ReceiptLedger()
    caller = {"probe_ok": True, "freshness_state": "fresh",
              "perception_health_status": "healthy",
              "capability_status": "ready"}
    kinds = ["audit_write_failed"]
    a1 = attest_recovery(kinds, reviewer="kino-koki", reason="复核",
                         probe=probe, caller_evidence=caller,
                         nonce=nonce, ledger=led)
    a2 = attest_recovery(kinds, reviewer="kino-koki", reason="复核",
                         probe=probe, caller_evidence=caller,
                         nonce=nonce, ledger=led)
    # 新窗口 (不同 nonce) 允许新凭证, 不是永久拉黑
    ev2 = [{"kind": "audit_write_failed", "at": 9.0,
            "weight": 3.0, "detail": ""}]
    a3 = attest_recovery(kinds, reviewer="kino-koki", reason="复核2",
                         probe=probe, caller_evidence=caller,
                         nonce=window_nonce(ev2), ledger=led)
    chain_bad = ReceiptLedger()
    chain_bad.chain = [dict(x) for x in led.chain]
    chain_bad.chain[0]["receipt_digest"] = "deadbeef"
    replay_guard = (a1.granted and not a1.replay
                    and a2.replay and not a2.granted
                    and a3.granted and not a3.replay
                    and led.verify()["ok"] and led.report()["verify"]["ok"]
                    and not chain_bad.verify()["ok"]
                    and led.stats["granted"] == 2
                    and led.stats["replay"] >= 1
                    and window_nonce(ev) == nonce
                    and attestation_report()["rules"] >= 10)
    # v86: 主链真接线 —— ExecutionGate 的恢复用真实探针 + 凭证账本
    g = ExecutionGate("s", workspace="")
    wired = (g.posture.probe is not None
             and g.posture.ledger is not None
             and g.recovery_probe is not None
             and g.receipt_ledger is not None)
    fake_ev = dict(caller)
    fake_ev.update({"audit_write_ok": True, "guard_wired": True,
                    "evidence_chain_ok": True, "isolation_ok": True})
    g.observe_bleed("audit_write_failed")
    # v100: 整窗姿态恢复须有审批决策锚 (RA01-RA05), 每个窗口各签一次
    _ap1 = g.authorize_recovery(
        reviewer="kino-koki",
        grant=g.delegation_root(("posture_recovery",)))
    first = g.recover(reason="逐项复核", reviewer="kino-koki",
                      evidence=fake_ev, approval=_ap1)
    # 再来一次: nonce 变了 (新窗口空), 但探针会拒绝覆盖自动字段
    g.observe_bleed("audit_write_failed")
    _ap2 = g.authorize_recovery(
        reviewer="kino-koki",
        grant=g.delegation_root(("posture_recovery",)))
    second = g.recover(reason="再来一次", reviewer="kino-koki",
                       evidence=fake_ev, approval=_ap2)
    rec = [x for x in g.dossier.records() if x.kind == "recovery"]
    gate_wired = (wired and first == "normal" and second == "normal"
                  and len(rec) >= 2 and bool(rec[-1].payload["sources"])
                  and g.receipt_ledger.stats["granted"] == 2
                  and g.receipt_ledger.verify()["ok"]
                  and g.posture.verify_chain()["ok"])

    # v87: 会话终态封存 —— 文档旧口径"重启前的失血证据仍在审计链里"
    # 实际没落地 (链都是进程内 list), 显式 seal 才让姿态可延续
    sg = ExecutionGate("seal-src", workspace="")
    # 真跑一次裁决建立 allowed decision (因果对账需要授权真值)
    class _C:
        session_id = "seal-src"
        workspace = ""
        diagnostic = False
    sg.before_tool("probe", "{}", _C())
    sg.observe_bleed("audit_write_failed")
    sg.observe_bleed("guard_unwired")
    sg.observe_bleed("isolation_degraded")
    sg.observe_bleed("evidence_chain_broken")
    sealed = seal_gate(sg, created_at=100.0)
    body = sealed.get("seal")
    seal_ok = (sealed["ok"] and body is not None
               and verify_seal(body).ok
               and body["posture"] == "fail_closed"
               and len(body["bleed_events"]) == 4
               and seal_report()["version"] == 3)
    sg2 = ExecutionGate("seal-dst", workspace="")
    restored = restore_gate(body, sg2) if body is not None else {}
    carry_ok = (restored.get("restored") is True
                and sg2.posture.posture == "fail_closed"
                and sg2.posture.score() > 0
                and sg2.posture.verify_chain()["ok"]
                and sg2.verify()["ok"])
    import copy as _copy
    bad_seal = _copy.deepcopy(body)
    bad_seal["score"] = 0.0
    bad_ok = not verify_seal(bad_seal).ok
    corrupt = restore_gate(bad_seal, sg2)
    corrupt_ok = (not corrupt["ok"] and not corrupt["restored"])
    # v87: 授权-执行因果对账 (独立真值 vs gate 内部回执)
    recs = sg.dossier.records()
    gd = reconcile(recs, ["probe"], internal_dispatches=["probe"],
                   external=True)
    gd_missing = reconcile(recs, ["probe", "curl"],
                           internal_dispatches=["probe"], external=True)
    gd_after = reconcile(recs, ["probe"], internal_dispatches=[],
                         external=True)
    gd_ok = (gd.ok and gd.external
             and verify_reconciliation(recs, ["probe"], gd.to_dict(),
                                       internal_dispatches=["probe"],
                                       external=True)["ok"]
             and not gd_missing.ok and "curl" in gd_missing.ungranted_dispatch
             and not gd_after.ok and "probe" not in gd_after.ungranted_dispatch
             and "probe" in gd_after.after_unobserved
             and gd_report()["name"] == "grant_dispatch")

    rules_ok = (not miss.granted and bool(miss.missing)
                and not unk.granted and bool(unk.unknown)
                and good.granted and good.receipt is not None
                and len(good.receipt.digest) == 16
                and good.receipt.digest == verify_recovery(
                    ["audit_write_failed", "guard_unwired",
                     "isolation_degraded"], full_ev,
                    reviewer="kino-koki", reason="复核").receipt.digest
                and recovery_report()["rules"] >= 10)

    # v89: 裁决-实参绑定 (内容层)
    ab = ArgumentBinder()
    ab.bind("probe", {"command": "safe"}, decision_seq=1)
    v_clean = ab.verify_dispatch("probe", '{"command": "safe"}')
    ab2 = ArgumentBinder()
    ab2.bind("probe", {"command": "safe"}, decision_seq=1)
    v_bad = ab2.verify_dispatch("probe", {"command": "evil"})
    v89_bind_ok = (
        canonical_args({"a": 1, "b": 2})[0]
        == canonical_args('{"b": 2, "a": 1}')[0]
        and canonical_args({"a": 1})[0] != canonical_args({"a": 2})[0]
        and v_clean.ok and ab.verify_claim(v_clean.to_dict())["ok"]
        and not v_bad.ok
        and any(x["rule"] == "arg_drift" for x in v_bad.violations)
        and bind_report()["name"] == "argument_binding")

    # v89: 跨链纪元锚 + 动态实例探测 (head-only 锚的确定性盲区)
    lr = LedgerRegistry()
    holder = [type("L", (), {"head": "h1", "count": 3})()]
    lr.register("d", lambda: holder[0].head, lambda: holder[0].count,
                instance=lambda: str(id(holder[0])))
    e1 = lr.anchor()
    lr.register("rogue", lambda: "x", lambda: 1, instance="i2")
    e2 = lr.anchor()
    holder[0] = type("L", (), {"head": "h1", "count": 3})()
    e3 = lr.anchor()
    v89_epoch_ok = (
        e1["ok"] and not e2["ok"]
        and any(x["rule"] == "unknown_ledger" for x in e2["violations"])
        and not e3["ok"]
        and any(x["rule"] == "ledger_replaced" for x in e3["violations"])
        and not lr.verify().ok
        and reg_report()["name"] == "ledger_registry")

    # v89: 真主链接线 (6 条注册 / 3 bind 3 dispatch / 纪元全绿)
    import types as _types
    class _R:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"
    _reg = _R()
    _msgs: list[dict[str, Any]] = []
    _ex = ToolExecutor(registry=_reg, messages=_msgs)
    _ctx = _types.SimpleNamespace(session_id="s-v89", workspace="",
                                  diagnostic=False)
    for _n in ("probe", "read_file", "probe"):
        _ex.execute_batch([{"id": "t1", "function": {
            "name": _n, "arguments": "{}"}}], _ctx)
    _g = _ex._execution_gate  # noqa: SLF001 - 门禁读主链真值
    v89_wired = (
        len(_g.ledgers.names) == 9
        and "adjudication" in _g.ledgers.names
        and _g.arguments.verify().binds == 3
        and _g.arguments.verify().consumed == 3
        and _g.arguments.verify().ok
        and _g.ledgers.verify().ok
        and len(_reg.calls) == 3)

    # v90: 真并发链原子性 / 交织归因 / 批次计数守恒
    import concurrent.futures as _cf
    from tuan_cli.core.adjudication_ledger import (  # noqa: E402
        AdjudicationLedger as _AL)
    from tuan_cli.core.chain_atomicity import (  # noqa: E402
        batch_conservation as _bc, classify as _cl,
        interleave_stats as _ist, recompute as _rc,
        report as _atomic_report)

    _adj = _AL()

    def _w(i: int) -> None:
        _adj.note("c%d" % i, "security", True)
        _adj.note("c%d" % i, "execution", True)
        _adj.note("c%d" % i, "dispatch", True)

    with _cf.ThreadPoolExecutor(max_workers=12) as _pool:
        list(_pool.map(_w, range(40)))
    _st = _ist(_adj.chain)
    v90_atomic = (_adj.verify().ok and _adj.verify().groups == 40
                  and _st["concurrent"] and _st["writers"] > 1
                  and _atomic_report()["name"] == "chain_atomicity")
    _recs = [{"seq": 1, "writer": "w1"}, {"seq": 2, "writer": "w2"}]
    _cc = _cl(_recs, [])
    _ct = _cl(_recs, [{"rule": "hash_mismatch"}])
    _cs = _cl(_recs, [{"rule": "stage_skipped"}])
    v90_attribution = (
        _cc["verdict"] == "clean"
        and _ct["verdict"] == "post_hoc_tamper"
        and _cs["verdict"] == "semantic_under_concurrency"
        and not _cs["ok"] and "原子性" in _cs["items"][0]["remedy"]
        and _rc(_recs, [], _cc)["ok"])
    _good = _bc(n_calls=40, binds=40, dispatch_checks=40,
                stage_notes=120, epochs=40)
    _bad = _bc(n_calls=40, binds=39, dispatch_checks=40,
               stage_notes=120, epochs=40)
    v90_conservation = (_good["ok"] and _good["expected"]
                        == _good["actual"] and not _bad["ok"]
                        and "binds" in _bad["gaps"])

    # v91: 封条全账本清单 / 首纪元锚 / 顺序缺陷回归
    import copy as _copy
    import types as _t91
    from tuan_cli.core.session_seal import (  # noqa: E402
        audit_manifest as _am, recompute_manifest_audit as _rma,
        seal_gate as _sg, verify_seal as _vs)

    class _R91:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return _t91.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    def _build91() -> tuple:
        reg = _R91()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=reg, messages=msgs)
        c = _t91.SimpleNamespace(session_id="s-v91", workspace="",
                                 diagnostic=False)
        ex.execute_batch([{"id": "t%d" % i, "function": {
            "name": "probe", "arguments": "{}"}} for i in range(5)], c)
        return ex, c

    _ex, _c91 = _build91()
    _s = _sg(_ex._execution_gate, created_at=100.0)["seal"]  # noqa: SLF001
    _chk = _vs(_s)
    _q = _copy.deepcopy(_s)
    _q["ledger_manifest"]["chains"]["clock"]["count"] = 999
    v91_manifest = (
        _chk.ok and _chk.version == 3 and _chk.manifest_chains == 9
        and not _vs(_q).ok
        and "instance" not in _s["ledger_manifest"]["chains"]["clock"])
    _cur = {k: {"head": v["head"], "count": v["count"],
                "instance": "new"}
            for k, v in _s["ledger_manifest"]["chains"].items()}
    _a = _am(_s["ledger_manifest"], _cur)
    _empty = _am(_s["ledger_manifest"], {
        k: {"head": "", "count": 0} for k in _cur})
    v91_audit = (_a["ok"] and _rma(_s["ledger_manifest"], _cur, _a)["ok"]
                 and _empty["rebuilt_empty"]
                 and any(x["rule"] == "session_continuity_gap"
                         for x in _empty["problems"]))

    def _fresh91() -> Any:
        e = ToolExecutor(registry=_R91(), messages=[])
        return e._execution_gate_obj(_c91)  # noqa: SLF001

    _gq = _fresh91()
    _rq = _gq.resume_from_seal(_s)
    _aq = _rq["epoch_anchor"]
    v91_first_epoch = (
        _aq is not None and _aq["cross_session"]
        and _aq["epoch"] == 1 and not _aq["ok"]
        and any(x["rule"] == "session_continuity_gap"
                for x in _aq["violations"])
        and _gq.posture.posture == "normal"
        and not _gq.ledgers.verify().ok)
    _ge = _fresh91()
    _re = _ge.resume_from_seal(_s, enforce=True)
    _bl = [x.payload.get("kind") for x in _ge.dossier.records()
           if x.kind == "posture_change"]
    v91_enforce_order = (
        _re["epoch_anchor"]["enforced"]
        and "ledger_reset" in _bl
        and _ge.posture.posture in ("degraded", "fail_closed")
        and _ge.ledgers.stats["bleeds"] == 1
        and _re["ok"])

    # v92: 封条单调守卫 / 恢复动作账本 / 旧封条洗白拦截
    import copy as _c92
    from tuan_cli.core.seal_sequence import (  # noqa: E402
        RestoreLedger as _RL92, SealSequence as _SS92,
        guard_restore as _gr92, posture_rank as _pr92,
        report as _seq_report92)

    _old92 = seal_gate(ExecutionGate("v92-old", workspace=""),
                       created_at=100.0)["seal"]
    _strict_src = ExecutionGate("v92-strict", workspace="")
    for _k in ("audit_write_failed", "guard_unwired",
               "isolation_degraded", "evidence_chain_broken"):
        _strict_src.observe_bleed(_k)
    _strict92 = seal_gate(_strict_src, created_at=200.0)["seal"]
    _sq = _SS92()
    _v_legit = _gr92(_strict92, current_posture="normal", sequence=_sq)
    _sq.accept(_strict92)
    _v_rep = _gr92(_strict92, current_posture="normal", sequence=_sq)
    _v_down = _gr92(_old92, current_posture="fail_closed", sequence=_sq)
    v92_guard = (
        _seq_report92()["name"] == "seal_sequence"
        and _v_legit["allowed"]
        and _v_rep["rules"] == ("seal_replay",)
        and "seal_downgrade_attempt" in _v_down["rules"]
        and not _v_down["allowed"]
        and _pr92("fail_closed") > _pr92("degraded") > _pr92("normal")
        and _sq.verify()["ok"])
    _older92 = _c92.deepcopy(_strict92)
    _older92["created_at"] = 150.0
    import hashlib as _hl92
    import json as _js92
    _canon92 = lambda o: _js92.dumps(  # noqa: E731
        o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    _older92["digest"] = _hl92.sha256(_canon92(
        {k: v for k, v in _older92.items() if k != "digest"}
    ).encode()).hexdigest()
    _v_roll = _gr92(_older92, current_posture="normal", sequence=_sq)
    _q92 = _c92.deepcopy(_sq.chain)
    _q92[0]["posture"] = "normal"
    _sq2 = _SS92(); _sq2.chain = _q92
    v92_sequence = (
        "seal_rollback" in _v_roll["rules"]
        and not _sq2.verify()["ok"]
        and not _sq2.save("/dev/null/nope")["ok"])
    _led92 = _RL92()
    _led92.note(seal_digest="a", before="normal", after="fail_closed",
                decision="accepted")
    _led92.note(seal_digest="b", before="fail_closed",
                after="fail_closed", decision="rejected",
                rules=("seal_replay",))
    _lv = _led92.verify()
    _bad_claim = dict(_lv); _bad_claim["digest"] = "deadbeef"
    v92_ledger = (_lv["ok"] and _led92.verify_claim(_lv)["ok"]
                  and not _led92.verify_claim(_bad_claim)["ok"])
    # 真主链: fail_closed + 旧 normal 封条 -> 被拦且姿态不动
    _cur92 = ExecutionGate("v92-cur", workspace="")
    for _k in ("audit_write_failed", "guard_unwired",
               "isolation_degraded", "evidence_chain_broken"):
        _cur92.observe_bleed(_k)
    _r92 = _cur92.restore_from_seal(_old92)
    v92_wash_blocked = (
        _r92["blocked"] and not _r92["restored"]
        and _cur92.posture.posture == "fail_closed"
        and len(_cur92.posture._events) >= 5  # noqa: SLF001
        and _cur92.restore_ledger.verify()["ok"]
        and _cur92.seal_seq.verify()["entries"] == 0)

    # v93: 证据写入回执 / 元账本 fail-closed / 并发消费原子性
    import copy as _c93
    import types as _t93
    from tuan_cli.core.evidence_write_receipt import (  # noqa: E402
        SinkBleedWindow as _SB93,
        WriteReceiptLedger as _WRL93, report as _wr_report93)
    from tuan_cli.core.posture_budget import BLEED_WEIGHTS as _BW93

    _l93 = _WRL93()
    _s93, _ = _l93.issue("dossier", "decision", expected_len=1)
    _l93.confirm(_s93, 1)
    _s93b, _ = _l93.issue("dossier", "effect", expected_len=2)
    _l93.lose(_s93b, "RuntimeError")
    _v93 = _l93.verify()
    _q93 = _c93.deepcopy(_l93.chain)
    _q93[0]["component"] = "rogue"
    _l93b = _WRL93(); _l93b.chain = _q93
    v93_receipts = (
        _wr_report93()["name"] == "evidence_write_receipt"
        and "evidence_sink_failure" in _BW93
        and not _v93["ok"] and _v93["lost"] == 1
        and _l93.gaps()[0]["kind"] == "effect"
        and _l93.verify_claim(_v93)["ok"]
        and not _l93b.verify()["ok"]
        and len(_l93.chain) == 4)  # append-only
    _l93c = _WRL93()
    _l93c._append = lambda b: (_ for _ in ()).throw(  # noqa: SLF001
        RuntimeError("meta"))
    _, _mb = _l93c.issue("dossier", "effect", expected_len=1)
    _w93 = _SB93()
    v93_meta = (
        _mb and _l93c.meta_failures == 1
        and "meta_ledger_failure" in
        [x["rule"] for x in _l93c.verify()["problems"]]
        and _w93.should_bleed("dossier")
        and not _w93.should_bleed("dossier"))
    # 真主链: 注入 sink 失败 -> lost 凭证 + 元失血 + 制动轮 dispatch 真被拦
    class _R93b:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return _t93.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"
    _r93 = _R93b()
    _msgs93: list[dict[str, Any]] = []
    _ex93 = ToolExecutor(registry=_r93, messages=_msgs93)
    _c93b = _t93.SimpleNamespace(session_id="s-v93", workspace="",
                                 diagnostic=False)
    _g93 = _ex93._execution_gate_obj(_c93b)  # noqa: SLF001
    _d93 = _g93.dossier
    _orig93 = _d93.append

    def _broken93(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink write failed")
        return _orig93(kind, **kw)

    _d93.append = _broken93
    _ex93.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], _c93b)
    _rv93 = _g93.write_receipts.verify()
    _ex93.execute_batch([{"id": "t2", "function": {
        "name": "probe", "arguments": "{}"}}], _c93b)
    v93_main_chain = (
        len(_r93.calls) == 1 and not _rv93["ok"]
        and _rv93["lost"] == 1
        and len(_g93.write_receipts.gaps()) == 1
        and "执行决策闸门拦截" in str(_msgs93[-1]["content"])
        and _g93.verify()["ok"] and _g93.ledgers.verify().ok
        and len(_g93.ledgers.names) == 9)
    # 并发消费原子性
    _r93c = _R93b()
    _msgs93c: list[dict[str, Any]] = []
    _ex93c = ToolExecutor(registry=_r93c, messages=_msgs93c)
    _ex93c.execute_batch([{"id": "t%d" % i, "function": {
        "name": "probe", "arguments": "{}"}} for i in range(40)], _c93b)
    v93_concurrency = (
        len(_r93c.calls) == 40
        and _ex93c._execution_gate.arguments.verify().ok  # noqa: SLF001
        and _ex93c.last_concurrency_audit["ok"])

    # v94: 静默丢弃识别 / sink 失败硬 fail-closed / 并发下界语义
    import types as _t94
    from tuan_cli.core.evidence_write_receipt import (  # noqa: E402
        WriteReceiptLedger as _WRL94, report as _wr_report94)

    _l94 = _WRL94()
    _s94, _ = _l94.issue("dossier", "effect", expected_len=2)
    _l94.confirm(_s94, 7, floor=True)
    _l94b = _WRL94()
    _s94b, _ = _l94b.issue("dossier", "effect", expected_len=2)
    _l94b.lose(_s94b, "silent_drop", actual_len=1, floor=True)
    _l94b.note_sink_failure("silent_drop")
    _v94b = _l94b.verify()
    _rules94 = [x["rule"] for x in _v94b["problems"]]
    v94_floor = (
        "silent_drop" in _wr_report94()["rules"]
        and "sink_failure_active" in _wr_report94()["rules"]
        and _l94.verify()["ok"]
        and "silent_drop" in _rules94
        and "sink_failure_active" in _rules94
        and _v94b["lost"] == 1
        and _l94b.gaps()[0]["actual_len"] == 1
        and _l94b.verify_claim(_v94b)["ok"])

    class _R94:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return _t94.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    def _build94() -> tuple:
        r = _R94()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=r, messages=msgs)
        ctx = _t94.SimpleNamespace(session_id="s-v94", workspace="",
                                   diagnostic=False)
        g = ex._execution_gate_obj(ctx)  # noqa: SLF001
        return ex, g, r, msgs, ctx

    # 静默丢弃 -> 显式 lost + benign 不再放行
    _ex94, _g94, _r94, _m94, _c94 = _build94()
    _d94 = _g94.dossier
    _orig94 = _d94.append

    def _silent94(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            return None
        return _orig94(kind, **kw)

    _d94.append = _silent94
    _ex94.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], _c94)
    _rv94 = _g94.write_receipts.verify()
    _ex94.execute_batch([{"id": "b1", "function": {
        "name": "read_file", "arguments": "{}"}}], _c94)
    v94_silent_drop = (
        _r94.calls == ["probe"] and _rv94["lost"] == 1
        and "silent_drop" in [x["rule"] for x in _rv94["problems"]]
        and "sink_failure_active" in
        [x["rule"] for x in _rv94["problems"]]
        and _g94._evidence_sink_failed  # noqa: SLF001
        and "证据写入失败" in str(_m94[-1]["content"])
        and _g94.write_receipts.gaps()[0]["exc_kind"] == "silent_drop")
    # 并发下界语义 40 并发仍全绿
    _ex94c, _g94c, _r94c, _m94c, _c94c = _build94()
    _ex94c.execute_batch([{"id": "t%d" % i, "function": {
        "name": "probe", "arguments": "{}"}} for i in range(40)], _c94c)
    v94_concurrent = (
        len(_r94c.calls) == 40
        and _g94c.write_receipts.verify()["ok"]
        and _g94c.posture.posture == "normal"
        and not _g94c._evidence_sink_failed  # noqa: SLF001
        and _ex94c.last_concurrency_audit["ok"])

    # v95: chain_ok/ok 分离 + v3 封条落地制动器状态
    import copy as _c95
    import hashlib as _hl95
    import json as _js95
    import types as _t95
    from tuan_cli.core.evidence_write_receipt import (  # noqa: E402
        WriteReceiptLedger as _WRL95)
    from tuan_cli.core.session_seal import (  # noqa: E402
        SEAL_VERSION as _SV95, seal_gate as _sg95,
        verify_seal as _vs95, report as _sr95)

    _canon95 = lambda o: _js95.dumps(  # noqa: E731
        o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    _l95 = _WRL95()
    _s95, _ = _l95.issue("dossier", "effect", expected_len=2)
    _l95.lose(_s95, "silent_drop", actual_len=1, floor=True)
    _l95.note_sink_failure("silent_drop")
    _v95 = _l95.verify()
    _q95 = _c95.deepcopy(_l95.chain)
    _q95[0]["component"] = "rogue"
    _l95b = _WRL95(); _l95b.chain = _q95
    v95_split = (
        _SV95 == 3 and _sr95()["versions"] == [1, 2, 3]
        and "evidence_sink_failed" in _sr95()["fields"]
        and not _v95["ok"] and _v95["chain_ok"] is True
        and not _v95["structural_problems"]
        and {x["rule"] for x in _v95["event_problems"]}
        == {"lost_write", "silent_drop", "sink_failure_active"}
        and not _l95b.verify()["chain_ok"])

    class _R95c:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return _t95.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    _r95 = _R95c()
    _msgs95: list[dict[str, Any]] = []
    _ex95 = ToolExecutor(registry=_r95, messages=_msgs95)
    _c95b = _t95.SimpleNamespace(session_id="s-v95", workspace="",
                                 diagnostic=False)
    _g95 = _ex95._execution_gate_obj(_c95b)  # noqa: SLF001
    _d95 = _g95.dossier
    _orig95 = _d95.append

    def _boom95(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink write failed")
        return _orig95(kind, **kw)

    _d95.append = _boom95
    _ex95.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], _c95b)
    _out95 = _sg95(_g95, created_at=300.0)
    _seal95 = _out95["seal"]
    _chk95 = _vs95(_seal95) if _seal95 else None
    v95_seal = (
        _out95["ok"] and _chk95 is not None and _chk95.ok
        and _seal95["version"] == 3
        and _chk95.evidence_sink_failed
        and _seal95["sink_failures"] >= 1
        and _seal95["write_receipt_lost"] >= 1
        and _chk95.manifest_chains == 9)
    _bad95 = _c95.deepcopy(_seal95)
    _bad95["write_receipt_head"] = "deadbeefdeadbeef"
    _bad95["digest"] = _hl95.sha256(_canon95(
        {k: v for k, v in _bad95.items() if k != "digest"}
    ).encode()).hexdigest()
    v95_cross = (not _vs95(_bad95).ok
                 and any("head vs manifest" in x
                         for x in _vs95(_bad95).problems))
    _fresh95 = ExecutionGate("fresh-v95", workspace="")
    _rr95 = _fresh95.restore_from_seal(_seal95)
    _c95c = _t95.SimpleNamespace(session_id="fresh-v95", workspace="",
                                 diagnostic=False)
    _dd95 = _fresh95.before_tool("read_file", {}, _c95c)
    v95_restore = (
        _rr95["restored"] and _rr95.get("sink_state_restored") is True
        and _fresh95._evidence_sink_failed  # noqa: SLF001
        and not _dd95.allowed
        and "证据写入失败" in _dd95.reason)
    _h95 = ExecutionGate("healthy-v95", workspace="")
    _hs95 = _sg95(_h95, created_at=400.0)["seal"]
    _f95h = ExecutionGate("healthy-fresh", workspace="")
    _hr95 = _f95h.restore_from_seal(_hs95)
    v95_healthy = (_hr95["restored"]
                   and not _hr95.get("sink_state_restored")
                   and not _f95h._evidence_sink_failed  # noqa: SLF001
                   and _f95h.before_tool("probe", {}, _c95c).allowed)

    # v96: 恢复落地保真 (封条声明 vs 新进程实际)
    import types as _t96
    from tuan_cli.core.evidence_write_receipt import (  # noqa: E402
        WriteReceiptLedger as _WRL96)
    from tuan_cli.core.execution_gate import ExecutionGate as _EG96
    from tuan_cli.core.restore_fidelity import (  # noqa: E402
        assess as _assess96, report as _rf_report96,
        snapshot_gate as _snap96, verify_claim as _vc96)
    from tuan_cli.core.session_seal import seal_gate as _seal_gate96

    _gA = _EG96("s-A-v96", workspace="")
    _dA = _gA.dossier; _oA = _dA.append

    def _boom96(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink write failed")
        return _oA(kind, **kw)

    _dA.append = _boom96
    _cA = _t96.SimpleNamespace(session_id="s-A-v96", workspace="",
                               diagnostic=False)
    _gA.before_tool("probe", "{}", _cA); _gA.after_tool("probe", "OK")
    _s96 = _seal_gate96(_gA, created_at=100.0)["seal"]
    _gB = _EG96("s-B-v96", workspace="")
    _r96 = _gB.restore_from_seal(_s96)
    _f96 = _r96["fidelity"]
    _v96 = _gB.write_receipts.verify()
    v96_materialized = (
        len(_rf_report96()["invariants"]) == 16
        and bool(_r96.get("losses_materialized"))
        and _v96["restored_losses"] == int(_s96["write_receipt_lost"])
        and _v96["lost"] == 0 and _v96["issued"] >= 1
        and bool(_v96["chain_ok"])
        and _gB.write_receipts.restored_losses()[0]["old_head"]
        == _s96["write_receipt_head"]
        and bool(_f96["ok"]) and _f96["pass"] == 14
        and _f96["skipped"] == 2  # v99/v100 -> RF15/RF16 如实 skipped
        and _vc96(_f96, _s96, _snap96(_gB), brake_probe=True)["ok"])
    # 负例: 模拟 v95 (只复现计数, 不复现凭证)
    _gC = _EG96("s-C-v96", workspace="")
    _gC.restore_from_seal(_s96)
    _gC.write_receipts.chain = [
        x for x in _gC.write_receipts.chain
        if x.get("kind") != "restored_loss"]
    _fC = _assess96(_s96, _snap96(_gC), brake_probe=True)
    v96_gap_red = (not _fC["ok"] and "RF04" in _fC["failed_ids"]
                   and "RF05" in _fC["failed_ids"])
    # 纯函数 + 防重放 + brake_probe 真值
    _l96 = _WRL96()
    _ok96 = _l96.materialize(seal_digest="a" * 16,
                             old_head="b" * 16,
                             lost=2, sink_failures=2)
    _dup96 = _l96.materialize(seal_digest="a" * 16,
                              old_head="b" * 16,
                              lost=2, sink_failures=2)
    _fF = _assess96(_s96, _snap96(_gB), brake_probe=False)
    v96_fidelity_hard = (
        _ok96 and not _dup96
        and _l96.verify()["restored_losses"] == 2
        and _l96.verify()["chain_ok"]
        and "RF10" in _fF["failed_ids"])

    # v97: 恢复落地保真是持续守卫, 不是一次性快照
    from tuan_cli.core.execution_gate import ExecutionGate as _EG97  # noqa: E402
    from tuan_cli.core.restore_fidelity import (  # noqa: E402
        report as _rf97, assess as _as97, snapshot_gate as _sg97)
    from tuan_cli.core.session_seal import seal_gate as _sgate97  # noqa: E402
    import types as _t97

    def _ctx97(sid: str) -> Any:
        return _t97.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    _hs97 = _sgate97(_EG97("h97", workspace=""), created_at=50.0)["seal"]
    _g97 = _EG97("h97r", workspace="")
    _r97 = _g97.restore_from_seal(_hs97)
    _b97 = _g97.before_tool("read_file", "{}", _ctx97("h97r"))
    v97_guard_active = (
        len(_rf97()["invariants"]) == 16
        and _r97.get("fidelity_guard") == "active"
        and _g97._fidelity_seal is not None  # noqa: SLF001
        and bool(_r97["fidelity"]["ok"])
        and _b97.allowed and _b97.reason == "gate allow")
    # 洗掉落地状态 -> 持续守卫拦 benign (用**失败**封条才有落地
    # 状态可洗; 健康封条 n_lost=0, 清空链本就不违反保真不变量)
    _g97w = _EG97("s97w", workspace="")
    _g97w.restore_from_seal(_s96)
    _g97w._evidence_sink_failed = False  # noqa: SLF001
    _g97w.write_receipts.chain = []
    _g97w.write_receipts._sink_failures = 0
    _w97 = [_g97w.before_tool(x, "{}", _ctx97("s97w"))
            for x in ("read_file", "git_status", "doctor")]
    v97_sustained = (
        all(not d.allowed and "恢复落地保真失效" in d.reason
            for d in _w97)
        and "restore_fidelity_gap" in
        [x.payload.get("kind") for x in _g97w.dossier.records()
         if x.kind == "posture_change"]
        and {"RF02", "RF03"} <= set(
            _g97w._fidelity_last.get("failed_ids", [])))  # noqa: SLF001
    # 独立 A/B: _evidence_sink_failed=False 时注入 orphan 摘要
    _g97b = _EG97("h97b", workspace="")
    _g97b.restore_from_seal(_hs97)
    for _i in range(50):
        _g97b.write_receipts.materialize(
            seal_digest="%016x" % _i, old_head="d" * 16,
            lost=1, sink_failures=1)
    _f97 = _as97(_hs97, _sg97(_g97b))
    _d97 = _g97b.before_tool("doctor", "{}", _ctx97("h97b"))
    v97_orphan_red = (
        not _f97["ok"] and {"RF12", "RF13"} <= set(_f97["failed_ids"])
        and not _g97b._evidence_sink_failed  # noqa: SLF001
        and not _d97.allowed
        and "恢复落地保真失效" in _d97.reason)

    # v98: fail-closed 的合规出口 (证据 sink 解除凭证)
    from tuan_cli.core.execution_gate import ExecutionGate as _EG98  # noqa: E402
    from tuan_cli.core.recovery_receipt import (  # noqa: E402
        EVIDENCE_RULES as _RULES98)
    from tuan_cli.core.session_seal import seal_gate as _sgate98  # noqa: E402
    from tuan_cli.core.sink_clearance import report as _scr98  # noqa: E402
    import types as _t98

    def _ctx98(sid: str) -> Any:
        return _t98.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    _gA98 = _EG98("s-A98", workspace="")
    _dA98 = _gA98.dossier; _oA98 = _dA98.append

    def _boom98(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("audit sink down")
        return _oA98(kind, **kw)

    _dA98.append = _boom98
    _gA98.before_tool("probe", "{}", _ctx98("s-A98"))
    _gA98.after_tool("probe", "OK")
    _s98 = _sgate98(_gA98, created_at=100.0)["seal"]
    _g98 = _EG98("s-B98", workspace="")
    _g98.restore_from_seal(_s98)
    _dead98 = _g98.recover(reason="x", reviewer="ops", evidence={})
    _ap98 = _g98.authorize_clearance(
        reviewer="ops", grant=_g98.delegation_root(("sink_clearance",)))
    _cl98 = _g98.clear_sink_failure(
        reviewer="ops", reason="审计恢复", approval=_ap98)
    _p98 = _g98.recover(reason="x", reviewer="ops")
    _a98 = _g98.posture.last_attestation
    _b98 = _g98.before_tool("read_file", "{}", _ctx98("s-B98"))
    v98_exit = (
        len(_scr98()["invariants"]) == 7
        and _RULES98.get("evidence_sink_failure")
        == ("sink_clearance_ok", True)
        and not _g98.posture.last_attestation.unknown
        and _dead98 != "normal"
        and bool(_cl98["ok"]) and _cl98["evaluation"]["fail"] == 0
        and _p98 == "normal" and bool(_a98.granted)
        and _a98.sources.get("sink_clearance_ok")
        == "sink_clearance.current"
        and _b98.allowed and _b98.reason == "gate allow"
        and _cl98["fidelity_guard"] == "active"
        and _g98.sink_clearance.current()["valid"])
    # 负例: 写回执不得让凭证过期 (接线缺陷) + 探针失败拒签
    _stable98 = (_cl98["clearance"]["nonce"]
                 == _g98.sink_clearance.window_nonce())
    _g98b = _EG98("s-C98", workspace="")
    _g98b.restore_from_seal(_s98)
    _db98 = _g98b.dossier; _ob98 = _db98.append

    def _boom98b(kind: str, **kw: Any) -> Any:
        raise RuntimeError("still down")

    _db98.append = _boom98b
    _ap98b = _g98b.authorize_clearance(
        reviewer="ops", grant=_g98b.delegation_root(("sink_clearance",)))
    _r98b = _g98b.clear_sink_failure(
        reviewer="ops", reason="x", approval=_ap98b)
    _db98.append = _ob98
    v98_negatives = (
        _stable98
        and not _r98b["ok"]
        and "SC03" in _r98b["evaluation"]["failed_ids"]
        and bool(_g98b._evidence_sink_failed))  # noqa: SLF001
    # 负例: 伪造 clearance / 跨进程不继承 / 链篡改
    _snap98 = _g98b.recovery_probe.collect(
        caller_evidence={"sink_clearance_ok": True})
    _g98c = _EG98("s-D98", workspace="")
    _g98c.restore_from_seal(_s98)
    _dup98 = (not _g98.clear_sink_failure(
        reviewer="ops", approval=_ap98)["ok"])
    _g98.sink_clearance.chain[-1]["reviewer"] = ""
    _d98c = _g98.before_tool("doctor", "{}", _ctx98("s-B98"))
    v98_hardening = (
        "sink_clearance_ok" in _snap98.override_rejected
        and _snap98.evidence["sink_clearance_ok"] is False
        and not _g98c.sink_clearance.current()["valid"]
        and _dup98
        and not _g98.sink_clearance.verify()["ok"]
        and not _d98c.allowed)

    # v99: 解除审批决策锚 (谁有权解除不再是任意字符串)
    from tuan_cli.core.clearance_authority import (  # noqa: E402
        report as _ca99, verify_binding as _vb99)
    from tuan_cli.core.execution_gate import ExecutionGate as _EG99  # noqa: E402
    from tuan_cli.core.session_seal import seal_gate as _sgate99  # noqa: E402
    import types as _t99

    def _ctx99(sid: str) -> Any:
        return _t99.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    _gA99 = _EG99("s-A99", workspace="")
    _dA99 = _gA99.dossier; _oA99 = _dA99.append

    def _boom99(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("audit sink down")
        return _oA99(kind, **kw)

    _dA99.append = _boom99
    _gA99.before_tool("probe", "{}", _ctx99("s-A99"))
    _gA99.after_tool("probe", "OK")
    _s99 = _sgate99(_gA99, created_at=100.0)["seal"]

    def _restart99(tag: str) -> Any:
        g = _EG99(tag, workspace="")
        g.restore_from_seal(_s99)
        return g

    _g99a = _restart99("s-B99")
    _no99 = _g99a.clear_sink_failure(
        reviewer="anyone_who_can_call_python")
    _g99 = _restart99("s-C99")
    _ap99 = _g99.authorize_clearance(
        reviewer="ops", grant=_g99.delegation_root(("sink_clearance",)))
    _cl99 = _g99.clear_sink_failure(
        reviewer="ops", reason="审计恢复", approval=_ap99)
    _b99 = _vb99(_g99, _g99.sink_clearance.chain[-1],
                 window_nonce=_g99.sink_clearance.window_nonce())
    _p99 = _g99.recover(reason="已修好", reviewer="ops")
    _t99b = _g99.before_tool("read_file", "{}", _ctx99("s-C99"))
    v99_authority = (
        len(_ca99()["invariants"]) == 5
        and not _no99["ok"]
        and "SC07" in _no99["evaluation"]["failed_ids"]
        and bool(_ap99["ok"]) and bool(_cl99["ok"])
        and bool(_b99["ok"]) and all(_b99["checks"].values())
        and _g99.sink_clearance.verify()["ok"]
        and _p99 == "normal"
        and _t99b.allowed and _t99b.reason == "gate allow")
    # 负例: 缺 capability / 删审批决策 / 篡改绑定
    _g99b = _restart99("s-D99")
    _badcap = _g99b.authorize_clearance(
        reviewer="ops", grant=_g99b.delegation_root(("read_only",)))
    _g99c = _restart99("s-E99")
    _ap99c = _g99c.authorize_clearance(
        reviewer="ops", grant=_g99c.delegation_root(("sink_clearance",)))
    _g99c.clear_sink_failure(reviewer="ops", approval=_ap99c)
    _g99c.dossier._records = [  # noqa: SLF001
        x for x in _g99c.dossier._records  # noqa: SLF001
        if not dict(getattr(x, "payload", {})).get("approval")]
    _b99c = _vb99(_g99c, _g99c.sink_clearance.chain[-1],
                  window_nonce=_g99c.sink_clearance.window_nonce())
    _d99c = _g99c.before_tool("doctor", "{}", _ctx99("s-E99"))
    v99_binding = (
        not _badcap["ok"]
        and not _b99c["ok"] and not _b99c["checks"]["AP01"]
        and not _g99c.sink_clearance.current()["valid"]
        and not _d99c.allowed)
    _g99d = _restart99("s-F99")
    _ap99d = _g99d.authorize_clearance(
        reviewer="ops", grant=_g99d.delegation_root(("sink_clearance",)))
    _g99d.clear_sink_failure(reviewer="ops", approval=_ap99d)
    _g99d.sink_clearance.chain[-1]["approval_digest"] = "0" * 16
    _dup99 = not _g99.clear_sink_failure(
        reviewer="ops", approval=_ap99)["ok"]
    v99_hardening = (
        not _g99d.sink_clearance.verify()["ok"]
        and _dup99
        and _g99.sink_clearance.current()["valid"])

    # v100: 整窗姿态恢复的审批决策锚 (v99 审批锚的旁路)
    from tuan_cli.core import recovery_authority as _ra100  # noqa: E402
    from tuan_cli.core.execution_gate import ExecutionGate as _EG100  # noqa: E402
    from tuan_cli.core.restore_fidelity import (  # noqa: E402
        assess as _assess100, snapshot_gate as _snap100)
    from tuan_cli.core.session_seal import seal_gate as _sgate100  # noqa: E402

    def _bled100(tag: str) -> Any:
        gg = _EG100(tag, workspace="")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"):
            gg.observe_bleed(k, detail="probe")
        return gg

    def _ap100(gg: Any, caps: tuple[str, ...]
               = (_ra100.CAPABILITY,)) -> dict[str, Any]:
        return gg.authorize_recovery(
            reviewer="ops", grant=gg.delegation_root(caps))

    _g100a = _bled100("s-A100")
    _p100a = _g100a.recover(
        reason="口头复核", reviewer="anyone_who_can_call_python")
    _g100 = _bled100("s-B100")
    _apx100 = _ap100(_g100)
    _p100 = _g100.recover(reason="逐项复核完成", reviewer="ops",
                          approval=_apx100)
    _at100 = _g100.posture.last_authority
    _sn100 = _snap100(_g100)
    _f100 = _assess100(
        _sgate100(_EG100("h-100", workspace=""), created_at=50.0)["seal"],
        _sn100, brake_probe=True)
    _rf16100 = next(x["status"] for x in _f100["results"]
                    if x["id"] == "RF16")
    v100_authority = (
        len(_ra100.report()["invariants"]) == 5
        and _p100a != "normal" and _p100 == "normal"
        and not bool(_g100a.posture.last_authority.get("ok"))
        and bool(_at100.get("ok")) and bool(_at100.get("consumed"))
        and all(_at100.get("checks", {}).values())
        and bool(_g100.recovery_approvals.verify()["ok"])
        and bool(_sn100["recovery_authority"]["valid"])
        and _rf16100 == "pass")
    # 负例: 缺 capability / 删审批决策 / 篡改消费链
    _g100b = _bled100("s-C100")
    _badcap100 = not _ap100(_g100b, ("read_only",))["ok"]
    _g100c = _bled100("s-D100")
    _ap100c = _ap100(_g100c)
    _g100c.dossier._records = [  # noqa: SLF001
        x for x in _g100c.dossier._records  # noqa: SLF001
        if dict(getattr(x, "payload", {})).get("kind")
        != "posture_recovery_approval"]
    _p100c = _g100c.recover(reason="逐项复核", reviewer="ops",
                            approval=_ap100c)
    _g100d = _bled100("s-E100")
    _ap100d = _ap100(_g100d)
    _g100d.recover(reason="逐项复核", reviewer="ops",
                   approval=_ap100d)
    _g100d.recovery_approvals.chain[-1]["reviewer"] = ""
    _f100d = _assess100(
        _sgate100(_EG100("h-100d", workspace=""),
                  created_at=50.0)["seal"],
        _snap100(_g100d), brake_probe=True)
    _rf16100d = next(x["status"] for x in _f100d["results"]
                     if x["id"] == "RF16")
    v100_binding = (
        _badcap100 and _p100c != "normal"
        and not _g100c.posture.last_authority["checks"]["RA01"]
        and not _g100d.recovery_approvals.verify()["ok"]
        and _rf16100d == "fail"
        and not _snap100(_g100d)["recovery_authority"]["valid"])
    # 豁免: v99 clearance 审批已成立时不再逼签第二次
    _g100e = _bled100("s-F100")
    _ap100e = _ap100(_g100e)
    _g100e.recover(reason="逐项复核", reviewer="ops",
                   approval=_ap100e)
    _dg100 = _g100e.dossier; _og100 = _dg100.append

    def _boom100(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("audit sink down")
        return _og100(kind, **kw)

    _dg100.append = _boom100
    _g100e.before_tool("probe", "{}", _t99.SimpleNamespace(
        session_id="s-F100", workspace="", diagnostic=False))
    _g100e.after_tool("probe", "OK")
    _dg100.append = _og100
    _cap100 = _g100e.authorize_clearance(
        reviewer="ops",
        grant=_g100e.delegation_root(("sink_clearance",)))
    _cl100 = _g100e.clear_sink_failure(reviewer="ops",
                                       approval=_cap100)
    _p100e = _g100e.recover(reason="已修好", reviewer="ops")
    v100_waiver = (
        bool(_cl100["ok"]) and _p100e == "normal"
        and _g100e.posture.last_authority.get("waived")
        == "v99_clearance"
        and _g100e.recovery_approvals.verify()["entries"] == 1)

    # v101: 运行时审批锚守卫 + 两条新链的注册完整性
    from tuan_cli.core import authority_guard as _ag101  # noqa: E402
    from tuan_cli.core.posture_budget import BLEED_WEIGHTS as _BW101  # noqa: E402

    def _healthy101(tag: str) -> Any:
        gg = _EG100(tag, workspace="")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"):
            gg.observe_bleed(k, detail="probe")
        ap = _ap100(gg)
        gg.recover(reason="逐项复核", reviewer="ops", approval=ap)
        gg.ledgers.anchor()
        return gg

    _gh101 = _healthy101("s-H101")
    _ah101 = _ag101.assess(_gh101)
    v101_wiring = (
        len(_ag101.report()["rules"]) == 6
        and "recovery_authority_gap" in _BW101
        and set(_ag101.REQUIRED_LEDGERS) <= set(_gh101.ledgers.names)
        and bool(_ah101["ok"]) and not _ah101["gap"]
        and bool(_ah101["required"]) and bool(_ah101["valid"])
        and _ag101.verify_report(_ah101, _gh101)["ok"]
        and _gh101.before_tool(
            "read_file", "{}", _t99.SimpleNamespace(
                session_id="s-H101", workspace="",
                diagnostic=False)).allowed)
    _gs101 = _healthy101("s-I101")
    _gs101.recovery_approvals = _ra100.RecoveryApprovalLedger()
    _anch101 = _gs101.ledgers.anchor()
    _ag101a = _ag101.assess(_gs101)
    _d101 = [_gs101.before_tool(
        x, "{}", _t99.SimpleNamespace(
            session_id="s-I101", workspace="", diagnostic=False))
        for x in ("read_file", "git_status", "doctor")]
    v101_guard = (
        not _anch101["ok"]
        and any(x["rule"] == "ledger_replaced"
                for x in _anch101["violations"])
        and not _ag101a["ok"] and bool(_ag101a["gap"])
        and not _ag101a["checks"]["AG01"]
        and all(not x.allowed and "恢复审批锚失效" in x.reason
                for x in _d101)
        and any(e.kind == "recovery_authority_gap"
                for e in _gs101.posture.events()))
    _gu101 = _healthy101("s-J101")
    _gu101.ledgers._entries.pop("recovery_approvals", None)  # noqa: SLF001
    _au101 = _ag101.assess(_gu101)
    _gf101 = dict(_ah101); _gf101["gap"] = True
    v101_red = (
        not _au101["ok"] and bool(_au101["gap"])
        and not _au101["checks"]["AG03"]
        and not _gu101.before_tool(
            "read_file", "{}", _t99.SimpleNamespace(
                session_id="s-J101", workspace="",
                diagnostic=False)).allowed
        and not _ag101.verify_report(_gf101, _gh101)["ok"])

    # v102: 封条链健康声明 + 运行时守卫 AG04/AG05
    import copy as _copy102  # noqa: E402
    from tuan_cli.core.session_seal import (  # noqa: E402
        seal_gate as _sg102, verify_seal as _vs102,
        _sha as _sha102, audit_chain_verdicts as _acv102,
        verify_verdict_claim as _vvc102)

    _g102 = _healthy101("s-K102")
    _s102 = _sg102(_g102, created_at=100.0)["seal"]
    _c102 = _vs102(_s102)
    _gd102 = _EG100("s-L102", workspace="")
    _r102 = _gd102.restore_from_seal(_s102)
    _a102 = _ag101.assess(_g102)
    v102_verdicts = (
        len(_ag101.report()["rules"]) == 6
        and "seal_chain_verdict_gap" in _BW101
        and bool(_c102.ok) and _c102.chain_verdicts == 10
        and not _c102.legacy_no_chain_verdicts
        and set(_s102["chain_verdicts"]["chains"])
        == (set(_s102["ledger_manifest"]["chains"])
            | {"ledgers", "adjudication"})
        and bool(_r102.get("ok"))
        and bool(_r102["chain_verdict_audit"]["ok"])
        and _r102["chain_verdicts"] == 10
        and bool(_a102["ok"]) and all(_a102["checks"].values())
        and _gd102.before_tool(
            "read_file", "{}", _t99.SimpleNamespace(
                session_id="s-L102", workspace="",
                diagnostic=False)).allowed)

    _gb102 = _healthy101("s-M102")
    _gb102.recovery_approvals.chain[-1]["reviewer"] = "attacker"
    _bs102 = _sg102(_gb102, created_at=101.0)
    _gc102 = _healthy101("s-N102")
    _dc102 = _gc102.dossier; _oc102 = _dc102.append

    def _boom102(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink down")
        return _oc102(kind, **kw)

    _dc102.append = _boom102
    _gc102.before_tool("probe", "{}", _t99.SimpleNamespace(
        session_id="s-N102", workspace="", diagnostic=False))
    _gc102.after_tool("probe", "OK")
    _dc102.append = _oc102
    _cap102 = _gc102.authorize_clearance(
        reviewer="ops",
        grant=_gc102.delegation_root(("sink_clearance",)))
    _cl102 = _gc102.clear_sink_failure(reviewer="ops",
                                       approval=_cap102)
    _gc102.sink_clearance.chain[-1]["reviewer"] = ""
    _bsc102 = _sg102(_gc102, created_at=102.0)
    _ac102 = _ag101.assess(_gc102)
    v102_broken_chain = (
        not _bs102["ok"]
        and "recovery_approvals" in _bs102.get("reason", "")
        and bool(_cl102["ok"]) and not _bsc102["ok"]
        and "sink_clearance" in _bsc102.get("reason", "")
        and not _ac102["ok"] and bool(_ac102["gap"])
        and not _ac102["checks"]["AG04"]
        and not _gc102.before_tool(
            "read_file", "{}", _t99.SimpleNamespace(
                session_id="s-N102", workspace="",
                diagnostic=False)).allowed)

    _ge102 = _EG100("s-O102", workspace="")
    _ge102.ledgers.chain.append({"bogus": True})
    _ae102 = _ag101.assess(_ge102)
    _re102 = _ge102.restore_from_seal(_s102)
    _good102 = _acv102(_s102["chain_verdicts"], _g102)
    _bad102 = dict(_good102); _bad102["ok"] = False
    _q102 = _copy102.deepcopy(_s102)
    _q102["chain_verdicts"]["chains"].pop("ledgers")
    _q102["chain_verdicts"]["digest"] = _sha102(
        {"chains": _q102["chain_verdicts"]["chains"]})[:16]
    _q102["digest"] = _sha102(
        {k: v for k, v in _q102.items() if k != "digest"})
    v102_epoch_and_claim = (
        not _ae102["ok"] and not _ae102["checks"]["AG05"]
        and not _re102["chain_verdict_audit"]["ok"]
        and any(e.kind == "seal_chain_verdict_gap"
                for e in _ge102.posture.events())
        and bool(_good102["ok"])
        and _vvc102(_good102, _s102["chain_verdicts"], _g102)["ok"]
        and not _vvc102(_bad102, _s102["chain_verdicts"], _g102)["ok"]
        and not _vs102(_q102).ok)

    # v103: 声明全集与运行时守卫同源 (AG06)
    from tuan_cli.core.session_seal import (  # noqa: E402
        _CHAIN_VERIFY as _CV103, chain_health as _ch103,
        verdicts_from_gate as _vdg103, seal_gate as _sg103,
        verify_seal as _vs103,
        audit_chain_verdicts as _acv103)

    _g103 = _EG100("s-P103", workspace="")
    _g103.observe_bleed("guard_unwired", detail="probe")
    _h103 = _ch103(_g103)
    _v103 = _vdg103(_g103)
    _s103 = _sg103(_g103, created_at=100.0)["seal"]
    _a103 = _ag101.assess(_g103)
    v103_same_source = (
        len(_ag101.report()["rules"]) == 6
        and _ag101.report()["rules"][-1]["id"] == "AG06"
        and len(_CV103) == 10 and bool(_h103["ok"])
        and _h103["count"] == 10
        and all(_v103["chains"][k]["ok"]
                == bool(_h103["chains"][k]) for k in _v103["chains"])
        and all(_s103["chain_verdicts"]["chains"][k]["ok"]
                == bool(_h103["chains"][k])
                for k in _s103["chain_verdicts"]["chains"])
        and bool(_vs103(_s103).ok)
        and bool(_a103["ok"]) and all(_a103["checks"].values())
        and _a103["chain_health_count"] == 10
        and _ag101.verify_report(_a103, _g103)["ok"]
        and _g103.before_tool(
            "read_file", "{}", _t99.SimpleNamespace(
                session_id="s-P103", workspace="",
                diagnostic=False)).allowed)

    _gw103 = _EG100("s-Q103", workspace="")
    _gw103.observe_bleed("guard_unwired", detail="probe")
    _gw103.clock_guard.chain.append({"bogus": True})
    _aw103 = _ag101.assess(_gw103)
    _f103 = dict(_a103); _f103["chain_health_bad"] = ["clock"]
    v103_unwatched_red = (
        not _aw103["ok"] and bool(_aw103["gap"])
        and not _aw103["checks"]["AG06"]
        and _aw103["chain_health_bad"] == ["clock"]
        and not _acv103(_s103["chain_verdicts"], _gw103)["ok"]
        and not _sg103(_gw103, created_at=101.0)["ok"]
        and not _gw103.before_tool(
            "read_file", "{}", _t99.SimpleNamespace(
                session_id="s-Q103", workspace="",
                diagnostic=False)).allowed
        and not _ag101.verify_report(_f103, _g103)["ok"])

    _gl103 = _EG100("s-R103", workspace="")
    _r103 = _gl103.restore_from_seal(_s103)
    _gl103.arguments.chain.append({"bogus": True})
    _al103 = _ag101.assess(_gl103)
    v103_three_layer = (
        bool(_r103.get("ok"))
        and bool(_gl103._fidelity_seal)  # noqa: SLF001
        and not _al103["ok"] and not _al103["checks"]["AG06"]
        and "arguments" in _al103["chain_health_bad"]
        and not _acv103(_s103["chain_verdicts"], _gl103)["ok"]
        and not _gl103.before_tool(
            "read_file", "{}", _t99.SimpleNamespace(
                session_id="s-R103", workspace="",
                diagnostic=False)).allowed)

    # v104: 拒绝路径的决策锚与根因诊断 (真跑 ToolExecutor)
    from tuan_cli.core.tool_executor import ToolExecutor as _TE104  # noqa: E402
    from tuan_cli.core import grant_dispatch as _gd104  # noqa: E402

    class _R104:
        def __init__(self): self.calls = []
        def dispatch(self, name, args, ctx): self.calls.append(name); return "OK"

    def _b104(tag):
        reg = _R104(); msgs = []; ext = []
        def sess(kind, *a, **kw):
            if kind == "tool_call": ext.append(str(kw.get("name", "")))
        ex = _TE104(registry=reg, messages=msgs, session_append=sess)
        c = _t99.SimpleNamespace(session_id=tag, workspace="",
                                 diagnostic=False)
        return reg, msgs, ex, c, ext

    def _run104(ex, c, name):
        ex.execute_batch([{"id": "t1", "function": {
            "name": name, "arguments": "{}"}}], c)

    _r0, _m0, _e0, _c0, _x0 = _b104("s-S104")
    _run104(_e0, _c0, "read_file")
    _g0 = _e0._execution_gate  # noqa: SLF001
    _rc0 = _g0.reconcile_dispatches(_x0, external=True)
    v104_clean = (_rc0["ok"] and bool(_rc0["verify"]["ok"])
                  and not _gd104.denied_decisions(_g0.dossier.records())
                  and _g0.before_tool(
                      "read_file", "{}", _t99.SimpleNamespace(
                          session_id="s-S104", workspace="",
                          diagnostic=False)).allowed)

    _r1, _m1, _e1, _c1, _x1 = _b104("s-T104")
    _g1 = _e1._execution_gate_obj(_c1)
    _g1.clock_guard.chain.append({"bogus": True})
    _run104(_e1, _c1, "read_file")
    _dn1 = _gd104.denied_decisions(_g1.dossier.records())
    _rc1 = _g1.reconcile_dispatches(_x1, external=True)
    _texts = [str(m.get("content", "")) for m in _m1]
    v104_anchor = (
        _r1.calls == [] and _x1 == ["read_file"]
        and len(_dn1) == 1 and _dn1[0][1] == "read_file"
        and any("AG06" in x and "clock" in x for x in _texts)
        and bool(_rc1["ok"]) and _rc1["state"] == "consistent"
        and not _rc1["ungranted_dispatch"]
        and bool(_rc1["verify"]["ok"])
        and any(e.kind == "recovery_authority_gap"
                for e in _g1.posture.events())
        and not any(e.kind == "grant_dispatch_gap"
                    for e in _g1.posture.events())
        and '"guard": "authority_guard"' in (
            ROOT / "tuan_cli" / "core" / "execution_gate.py"
        ).read_text(encoding="utf-8"))

    _r2, _m2, _e2, _c2, _x2 = _b104("s-U104")
    _g2 = _e2._execution_gate_obj(_c2)
    _g2.clock_guard.chain.append({"bogus": True})
    _rec = _g2._record  # noqa: SLF001
    _g2._record = lambda *a, **kw: False  # noqa: SLF001
    _run104(_e2, _c2, "read_file")
    _dn2 = _gd104.denied_decisions(_g2.dossier.records())
    _rc2 = _g2.reconcile_dispatches(_x2, external=True)
    _g2._record = _rec  # noqa: SLF001
    _bad = dict(_rc1); _bad["digest"] = "0" * 16
    v104_variants = (
        not _dn2 and not _rc2["ok"]
        and list(_rc2["ungranted_dispatch"]) == ["read_file"]
        and bool(_gd104.verify_reconciliation(
            _g1.dossier.records(), _x1, _rc1, external=True)["ok"])
        and not _gd104.verify_reconciliation(
            _g1.dossier.records(), _x1, _bad, external=True)["ok"]
        and not _g0.reconcile_dispatches(
            _x0 + ["curl"], external=True)["ok"])

    r = {
        "normal_allows": normal.allowed and normal.posture == "normal",
        "degraded_blocks_non_benign": not degraded.allowed and degraded.posture == "degraded",
        "degraded_allows_benign": benign_ok.allowed,
        "fail_closed_blocks_benign": not closed.allowed and closed.posture == "fail_closed",
        "fail_closed_allows_diagnostic": diag_ok.allowed,
        "no_auto_downgrade": expired_still_upgraded == "fail_closed",
        "unknown_kind_conservative": unknown_budget.posture == "degraded",
        "chain_ok": chain_ok, "tamper_red": tamper_red,
        "recover_explicit": recover == "normal" and after.allowed
            and b.verify_chain()["ok"],
        "unverified_recovery_does_not_reach_normal": unverified_ok,
        "evidenced_recovery_reaches_normal": evidenced_ok,
        "receipt_rules_missing_unknown_granted": rules_ok,
        "v86_probe_spoof_rejected": spoof_rejected,
        "v86_replay_guard_and_chain": replay_guard,
        "v86_gate_real_probe_wired": gate_wired,
        "v87_seal_verifiable": seal_ok,
        "v87_restart_carries_posture": carry_ok and bad_ok and corrupt_ok,
        "v87_grant_dispatch_reconciliation": gd_ok,
        "v89_argument_binding": v89_bind_ok,
        "v89_ledger_epoch_anchor": v89_epoch_ok,
        "v89_main_chain_wired": v89_wired,
        "v90_concurrent_atomicity": v90_atomic,
        "v90_interleave_attribution": v90_attribution,
        "v90_batch_conservation": v90_conservation,
        "v91_seal_manifest": v91_manifest,
        "v91_manifest_audit": v91_audit,
        "v91_first_epoch_and_enforce_order": (v91_first_epoch
                                               and v91_enforce_order),
        "v92_seal_monotonic_guard": v92_guard,
        "v92_sequence_and_ledger": v92_sequence and v92_ledger,
        "v92_old_seal_wash_blocked": v92_wash_blocked,
        "v93_evidence_write_receipts": v93_receipts,
        "v93_meta_ledger_fail_closed": v93_meta,
        "v93_lost_write_brakes_and_consumption": (v93_main_chain
                                                   and v93_concurrency),
        "v94_floor_and_sink_counter": v94_floor,
        "v94_silent_drop_hard_fail_closed": v94_silent_drop,
        "v94_concurrent_floor_stable": v94_concurrent,
        "v95_chain_ok_split": v95_split,
        "v95_v3_seal_and_cross_truth": v95_seal and v95_cross,
        "v95_restore_brake_and_healthy": v95_restore and v95_healthy,
        "v96_restore_fidelity_materialized": v96_materialized,
        "v96_unmaterialized_gap_red": v96_gap_red,
        "v96_fidelity_claim_and_brake": v96_fidelity_hard,
        "v97_guard_active_and_healthy": v97_guard_active,
        "v97_washed_state_sustained": v97_sustained,
        "v97_orphan_summaries_red": v97_orphan_red,
        "v98_sink_clearance_exit": v98_exit,
        "v98_probe_and_window_binding": v98_negatives,
        "v98_spoof_replay_inheritance": v98_hardening,
        "v99_clearance_authority": v99_authority,
        "v99_decision_binding_red": v99_binding,
        "v99_binding_tamper_and_replay": v99_hardening,
        "v100_recovery_authority": v100_authority,
        "v100_decision_and_chain_red": v100_binding,
        "v100_v99_clearance_waiver": v100_waiver,
        "v101_authority_guard_wiring": v101_wiring,
        "v101_swapped_ledger_brakes": v101_guard,
        "v101_registry_and_claim_red": v101_red,
        "v102_chain_verdicts_wiring": v102_verdicts,
        "v102_broken_chain_refuses_and_brakes": v102_broken_chain,
        "v102_epoch_and_claim_red": v102_epoch_and_claim,
        "v103_chain_health_same_source": v103_same_source,
        "v103_unwatched_chain_brakes": v103_unwatched_red,
        "v103_three_layer_same_source": v103_three_layer,
        "v104_clean_and_anchor": v104_clean and v104_anchor,
        "v104_deny_anchor_wiring": v104_anchor,
        "v104_record_and_claim_variants_red": v104_variants,
    }
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def probe_wiring() -> dict[str, Any]:
    def read(rel: str) -> str:
        p = ROOT / rel
        return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
    checks = {
        "modules": all((ROOT / "tuan_cli/core" / n).is_file() for n in (
            "capability_lease.py", "delegation_chain.py", "rehearsal.py", "posture_budget.py")),
        "gate_script": (ROOT / "scripts/check_agent_novelty.py").is_file(),
        "tests": (ROOT / "tests/test_agent_novelty.py").is_file(),
        "docs": (ROOT / "docs/agent-novelty.md").is_file()
            and "agent-novelty.md" in read("docs/README.md"),
        "day1_group": "novelty" in read("scripts/day1_verify.py"),
        "cua_ci_step": "check_agent_novelty.py" in read("scripts/cua_ci.sh"),
        "ci_gate": ("check_agent_novelty.py" in read(".github/workflows/ci.yml")
                    or ("check_agent_novelty.py" in read("scripts/fixes/ci-final.yml")
                        and _ci_equivalent(read(".github/workflows/ci.yml")))),
        "readme": "Counterfactual Rehearsal" in read("README.md")
            or "Capability Lease" in read("README.md"),
        "readme_zh": "能力租约" in read("README_zh-CN.md"),
        "changelog": "v61" in read("CHANGELOG.md"),
    }
    checks["ok"] = all(v for k, v in checks.items() if k != "ok")
    return checks


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    ap = argparse.ArgumentParser(description="Agent 独特能力层门禁")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(args)
    r = {"leases": probe_leases(), "delegation": probe_delegation(),
         "rehearsal": probe_rehearsal(), "posture": probe_posture(),
         "wiring": probe_wiring()}
    missing = [k for k, v in r.items() if not v.get("ok")]
    r["ok"] = not missing
    r["missing"] = missing
    if a.json or a.check:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        for k, v in r.items():
            if k in ("ok", "missing"):
                continue
            print("[%s] %s: %s" % ("OK" if v.get("ok") else "FAIL", k,
                  ", ".join(x for x, ok in v.items() if x != "ok" and ok is False) or "all probes green"))
        print("AGENT_NOVELTY_OK" if r["ok"] else "AGENT_NOVELTY_FAIL: " + ", ".join(missing))
    if a.check:
        return 0 if r["ok"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
