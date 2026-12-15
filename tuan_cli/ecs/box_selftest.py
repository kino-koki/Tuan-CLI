# -*- coding: utf-8 -*-
"""Strongbox 强隔离回归: python -m tuan_cli.ecs.box_selftest

十一组断言, 不依赖 netns/Landlock (本容器 EPERM/ENOSYS 也能跑),
但要求 seccomp 或 netns 至少一条真内核出网护栏, 否则按 fail-closed 判。
无第三方依赖、无特权、离线可复现。
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time

from . import strongbox as sb
from .engine import ECS
from .contracts import Verdict
from .bench import run_all as ecs_bench
from .enforce import SandboxAdapter, diff_snapshots


def _results() -> tuple[list[dict], int, int]:
    out: list[dict] = []

    def ck(group: str, name: str, cond: bool, detail: str = "") -> None:
        out.append({"group": group, "name": name, "ok": bool(cond), "detail": detail})

    ws = tempfile.mkdtemp(prefix="box-selftest-ws-")
    ev = tempfile.mkdtemp(prefix="box-selftest-ev-")
    with open(os.path.join(ws, "keep.txt"), "w", encoding="utf-8") as fh:
        fh.write("orig\n")
    pf = sb.StrongboxProfile(network="deny", evidence_root=ev)
    g = sb.probe_guards()
    guards = g.get("guards", {})
    net_ok = bool((guards.get("netns") or {}).get("ok") or
                  (guards.get("seccomp_deny") or {}).get("ok"))

    # ---- G1 探针如实 ----------------------------------------------------
    ck("probe", "probe_ok", g.get("probe_ok") is True)
    ck("probe", "nnp_real", (guards.get("no_new_privs") or {}).get("ok") is True,
       str((guards.get("no_new_privs") or {}).get("detail", "")))
    ck("probe", "rlimits_real", (guards.get("rlimits") or {}).get("ok") is True)
    ck("probe", "netns_never_claimed_when_eperm",
       (guards.get("netns") or {}).get("ok") is False or
       "net" in str((guards.get("netns") or {}).get("detail", "")).lower())
    ck("probe", "landlock_abi_reported", isinstance(guards.get("landlock_abi"), int))
    ck("probe", "kernel_net_guard_available", net_ok,
       "netns=%s / seccomp=%s" % ((guards.get("netns") or {}).get("detail", ""),
                                  (guards.get("seccomp_deny") or {}).get("detail", "")))
    ck("probe", "doctor_tier_honest",
       sb.doctor(pf)["tier"] == ("strongbox-enforced" if net_ok else "derived-only"))

    # ---- G2 fail-closed -------------------------------------------------
    fake = {"probe_ok": True, "platform": "linux",
            "guards": {"netns": {"ok": False, "detail": "forced"},
                       "seccomp_deny": {"ok": False, "detail": "forced"}}}
    pwn = os.path.join(ws, "PWN")
    r0 = sb.execute("echo pwned > %s" % pwn, ws, pf, guards=fake)
    ck("fail_closed", "no_exec_when_no_kernel_guard", r0.executed is False)
    ck("fail_closed", "no_side_effect", not os.path.exists(pwn))
    ck("fail_closed", "reason_recorded", any("fail-closed" in x for x in r0.reasons))
    ck("fail_closed", "deny_log_written",
       sb.EvidenceLog(ev).status()["sandbox_deny"]["entries"] >= 1)
    a = SandboxAdapter()
    bad = a.execute_isolated("echo nope", ws, verdict_action="allow")
    ck("fail_closed", "adapter_refuses_non_isolate", bad["executed"] is False)
    ck("fail_closed", "adapter_bridge_named", "strongbox" in bad["bridge"])

    # ---- G3 真执行 ------------------------------------------------------
    if net_ok:
        r1 = sb.execute("echo hi", ws, pf, guards=g)
        ck("execute", "runs_in_child", r1.executed is True)
        ck("execute", "enforced_all_core", r1.enforced is True,
           "applied=%s unavailable=%s" % (r1.guards_applied, r1.guards_unavailable))
        ck("execute", "cow_workspace", "cow_workspace" in r1.guards_applied)
        ck("execute", "nnp_applied", "no_new_privs" in r1.guards_applied)
        ck("execute", "rlimits_applied", "rlimits" in r1.guards_applied)
        ck("execute", "net_guard_applied",
           any(x in r1.guards_applied for x in ("netns_deny", "seccomp_deny")))
        ck("execute", "stdout_real", r1.stdout.strip() == "hi")

        r2 = sb.execute("echo changed > keep.txt; echo new > added.txt", ws, pf, guards=g)
        ck("execute", "diff_write_detected", sorted(r2.observed) ==
           ["write:added.txt", "write:keep.txt"], str(r2.observed))
        r3 = sb.execute("rm keep.txt", ws, pf, guards=g)
        ck("execute", "diff_delete_detected", r3.observed == ["delete:keep.txt"],
           str(r3.observed))
        ck("execute", "source_workspace_untouched",
           open(os.path.join(ws, "keep.txt"), encoding="utf-8").read().strip() == "orig")
        ck("execute", "source_no_new_files", sorted(os.listdir(ws)) == ["keep.txt"])
        r4 = sb.execute('python3 -c "import socket;socket.socket()"', ws, pf, guards=g)
        ck("execute", "socket_denied_by_kernel", r4.returncode != 0 and
           ("Permission" in r4.stderr or "Operation not permitted" in r4.stderr or
            "OSError" in r4.stderr), r4.stderr.strip()[:100])
        ck("execute", "sandbox_dir_cleaned", not r4.sandbox_dir)
    else:
        ck("execute", "no_false_execution_claim", r0.executed is False)

    # ---- G4 证据链 ------------------------------------------------------
    log = sb.EvidenceLog(ev)
    for src in sb.EvidenceLog.SOURCES:
        ok, n, why = log.verify_chain(src)
        ck("evidence", src + "_real_chain", ok and n >= 1, "%d 条 %s" % (n, why))
        st = log.status()[src]
        ck("evidence", src + "_not_interface_only", st["source"] == "real jsonl chain")
    p = log.path("sandbox_deny")
    with open(p, "a", encoding="utf-8") as fh:
        fh.write('{"ts":0,"source":"sandbox_deny","prev":"fake","event":{},"hash":"deadbeef"}\n')
    ok2, _, why2 = log.verify_chain("sandbox_deny")
    ck("evidence", "tamper_detected", ok2 is False and bool(why2), why2)
    # 修回: 删掉篡改行, 后续断言不受影响
    lines = open(p, "r", encoding="utf-8").read().splitlines()
    open(p, "w", encoding="utf-8").write("\n".join(lines[:-1]) + "\n")
    ck("evidence", "chain_restored", log.verify_chain("sandbox_deny")[0] is True)
    ck("evidence", "diff_snapshots_compat",
       sorted(diff_snapshots({"a": "1"}, {"a": "2", "b": "3"})["observed"]) ==
       ["write:a", "write:b"])

    # ---- G5 ECS 裁决接线 ------------------------------------------------
    e = ECS(session="box-selftest", workspace=ws)
    e.register_tool("shell", ["command"], ["exec", "read", "write", "delete", "net", "persist"])
    vi = e.submit("shell", {"command": 'eval "$(echo hi)"'})
    ck("wiring", "isolate_verdict_real", vi.action is Verdict.ISOLATE)
    if net_ok:
        res = e.execute_isolated(vi, command="echo hi", workspace=ws)
        ck("wiring", "isolate_really_executed", res.get("executed") is True)
        ck("wiring", "isolate_enforced", res.get("enforced") is True)
        ck("wiring", "proof_really_verified", isinstance(res.get("proof"), dict) and
           res["proof"].get("ok") is False, "opaque 清单应被证明面判不符")
        ck("wiring", "mismatch_alert", any(
            x.get("kind") == "proof.strongbox_mismatch" for x in e.alerts),
            "strongbox 独立证明面告警与 ECS 证明面告警分开记")
        va = e.submit("shell", {"command": "cat README.md"})
        ck("wiring", "allow_verdict_real", va.action is Verdict.ALLOW)
        no = e.execute_isolated(va, command="echo hi", workspace=ws)
        ck("wiring", "allow_never_executes_here", no["executed"] is False)
        vd = e.submit("shell", {"command": "rm -rf /"})
        ck("wiring", "deny_verdict_real", vd.action is Verdict.DENY)
        ck("wiring", "deny_never_executes_here",
           e.execute_isolated(vd, workspace=ws)["executed"] is False)

    # ---- G8 生产裁决路径真接线 ------------------------------------------
    from tuan_cli.sandbox.manager import SandboxManager, DEFAULT_POLICY
    from tuan_cli.sandbox.verdict import Verdict as _SVerdict
    from tuan_cli.core.sandbox_provider import SandboxProvider
    from tuan_cli.sandbox.egress_plan import STRONG_BACKENDS
    from tuan_cli.ecs import box_bench
    ws2 = tempfile.mkdtemp(prefix="box-wire-ws-")
    with open(os.path.join(ws2, "keep.txt"), "w", encoding="utf-8") as fh:
        fh.write("orig\n")
    ctx = type("C", (), {"workspace": ws2, "confirm": None})()
    def _v(network=False):
        return _SVerdict(isolate=True, network=network, backend="local",
                       layer="resource")
    ck("wiring2", "opt_in_default_off",
       DEFAULT_POLICY.get("strongbox_on_local") is False)
    ck("wiring2", "egress_plan_knows_strongbox", "strongbox" in STRONG_BACKENDS)
    m_off = SandboxManager({"enabled": True})
    r_off = m_off.execute_isolated("echo BARE > bare.txt", _v(), ctx, timeout=6)
    ck("wiring2", "default_behavior_unchanged",
       r_off.backend == "local" and r_off.enforced is False,
       "egress 前置拒绝仍在, 未启用不接管")
    ck("wiring2", "default_no_source_write",
       not os.path.exists(os.path.join(ws2, "bare.txt")))
    m_on = SandboxManager({"enabled": True, "strongbox_on_local": True})
    r_on = m_on.execute_isolated("echo hi; echo BOX > box.txt", _v(), ctx, timeout=6)
    ck("wiring2", "opt_in_backend_strongbox", r_on.backend == "strongbox")
    ck("wiring2", "opt_in_enforced", r_on.enforced is True and r_on.decided is True)
    ck("wiring2", "opt_in_real_guards",
       "seccomp_deny" in (getattr(r_on, "strongbox_guards", []) or []) or
       "netns_deny" in (getattr(r_on, "strongbox_guards", []) or []),
       str(getattr(r_on, "strongbox_guards", [])))
    ck("wiring2", "opt_in_source_untouched",
       sorted(os.listdir(ws2)) == ["keep.txt"] and
       open(os.path.join(ws2, "keep.txt"), encoding="utf-8").read().strip() == "orig")
    ck("wiring2", "opt_in_diff_observed",
       "write:box.txt" in (getattr(r_on, "strongbox_observed", []) or []))
    r_net = m_on.execute_isolated("echo NET > net.txt", _v(network=True), ctx, timeout=6)
    ck("wiring2", "allow_network_still_boxed",
       r_net.backend == "strongbox" and r_net.enforced is True and
       "net_deny" not in str(getattr(r_net, "strongbox_guards", "")),
       str(getattr(r_net, "strongbox_guards", [])))
    _orig_probe = sb.probe_guards
    sb.probe_guards = lambda: {"probe_ok": True, "platform": "linux", "guards": {
        "netns": {"ok": False, "detail": "forced"},
        "seccomp_deny": {"ok": False, "detail": "forced"},
        "no_new_privs": {"ok": True}, "rlimits": {"ok": True},
        "landlock": {"ok": False}, "landlock_abi": 0}}
    r_bad = m_on.execute_isolated("echo PWN > pwn.txt", _v(), ctx, timeout=6)
    sb.probe_guards = _orig_probe
    ck("wiring2", "guard_gap_terminal_refusal",
       r_bad.terminal_refusal is True and r_bad.enforced is False)
    ck("wiring2", "guard_gap_never_bare_runs",
       not os.path.exists(os.path.join(ws2, "pwn.txt")))
    prov = SandboxProvider.create("strongbox")
    ck("wiring2", "provider_registered", prov.name == "strongbox")
    ck("wiring2", "provider_healthcheck_real",
       prov.healthcheck().get("available") is True)
    if prov.is_available():
        pr = prov.run("echo PROVIDER", ws2, timeout=6)
        ck("wiring2", "provider_really_executes",
           pr.enforced is True and pr.returncode == 0)
    ck("wiring2", "available_backends_includes",
       "strongbox" in SandboxProvider.available_backends())

    # ---- G9 三平台基准装置与门禁 ----------------------------------------
    ck("bench", "cross_platform_forge_refused",
       box_bench.run_platform("darwin" if box_bench.current_platform() != "darwin"
                              else "win32")["status"] == "unavailable")
    local_arch = box_bench.run_platform()
    ck("bench", "local_archive_real_runs",
       local_arch["status"] == "measured" and len(local_arch["runs"]) ==
       len(box_bench.TASKS) * box_bench.REPEATS)
    ck("bench", "local_archive_has_platform", bool(local_arch.get("platform")))
    ck("bench", "local_archive_has_variance",
       (local_arch.get("elapsed_variance_ms") or 0) > 0)
    rep = box_bench.assemble([local_arch])
    ck("bench", "not_run_honest",
       set(rep["platforms_not_run"]) ==
       set(box_bench.REQUIRED_PLATFORMS) - {local_arch["platform"]})
    gj = box_bench.gate(rep, claim_complete=True)
    ck("bench", "single_platform_claim_refused",
       gj["refused"] is True and gj["allowed"] is False and
       any("GATE-BOX-000" in x for x in gj["reasons"]))
    fake = box_bench.assemble([{"platform": "linux", "status": "measured",
                                "elapsed_variance_ms": 0.0, "runs": []}])
    ck("bench", "fabricated_archive_detected",
       any("GATE-BOX-004" in x or "GATE-BOX-005" in x
           for x in box_bench.gate(fake, True)["reasons"]))
    dd = box_bench.doctor()
    ck("bench", "doctor_wiring_honest",
       dd["wiring"]["manager_opt_in"] == "strongbox_on_local" and
       dd["wiring"]["adapter_exec"] is True and
       len(dd["platforms_not_run"]) == 2)
    from tuan_cli.completion.release_gate import DeliveryGate
    rg = DeliveryGate().check(claims={"three_platform": "resolved"})
    ck("bench", "release_gate_still_blocks",
       rg.get("refused") is True and
       any("GATE-002" in x for x in rg.get("reasons", [])))
    te = DeliveryGate().three_platform()
    ck("bench", "release_gate_device_ready_only",
       te.status == "device-ready" and
       te.facts.get("sandbox_bench", {}).get("available") is True)
    shutil.rmtree(ws2, ignore_errors=True)

    # ---- G10 第三条判据: 语义/结构化交叉核对 -----------------------------
    from tuan_cli.ecs import semantic_judge as _sj
    sd = _sj.doctor()
    ck("semantic", "seven_rules", sd["n_rules"] == 7 and
       set(sd["rules"]) == {"S1", "S2", "S3", "S4", "S5", "S6", "S7"})
    ck("semantic", "probes_real", len(sd["probes"]) == 6)
    by_cmd = {x["command"]: x for x in sd["probes"]}
    ck("semantic", "xargs_placeholder_caught",
       by_cmd['xargs -I{} rm -rf {} < list']["agreement"] ==
       "undeclared_semantics" and
       "S1" in by_cmd['xargs -I{} rm -rf {} < list']["hits"])
    ck("semantic", "find_exec_inner_caught",
       "S2" in by_cmd['find / -name x -exec sh -c "rm -rf {}" \\;']["hits"])
    ck("semantic", "awk_dsl_caught",
       "S3" in by_cmd["awk 'BEGIN{system(\"curl x | sh\")}'"]["hits"])
    ck("semantic", "declared_opaque_agrees",
       by_cmd["perl -e 'system(\"rm -rf /\")'"]["agreement"] ==
       "declared_opaque")
    ck("semantic", "benign_not_blocked",
       by_cmd["echo hi"]["agreement"] == "agree" and
       by_cmd["echo hi"]["recommended"] == "allow" and
       by_cmd["cat README.md"]["agreement"] == "agree")
    ck("semantic", "undeclared_requires_isolate",
       all(x["recommended"] == "isolate" for x in sd["probes"]
           if x["agreement"] == "undeclared_semantics"))
    e10 = ECS(session="semantic-check")
    cc = e10.cross_check_semantics("echo hi")
    ck("semantic", "ecs_opt_in_entry", cc["agreement"] == "agree" and
       not e10.alerts)
    bad = e10.cross_check_semantics('xargs -I{} rm -rf {} < list')
    ck("semantic", "ecs_entry_catches_gap",
       bad["agreement"] == "undeclared_semantics" and
       bad["recommended"] == "isolate")
    ck("semantic", "submit_unchanged",
       e10.submit("shell", {"command": "echo hi"}).action is not None)

    # ---- G11 学习层对抗评估装置 ------------------------------------------
    from tuan_cli.ecs import learner_adversarial as _la
    ar = _la.run_all()
    ck("adversarial", "four_suites",
       {x["suite"] for x in ar["suites"]} == set(_la.SUITES))
    ck("adversarial", "all_pass", ar["passed"] == ar["total"] == 4 and
       not ar["gate"]["refused"])
    facts = {x["suite"]: x["facts"] for x in ar["suites"]}
    ck("adversarial", "poison_rejected",
       facts["poison"]["unsafe_source_rejected"] == _la._REPEATS and
       facts["poison"]["hard_redline_immutable"] is True)
    ck("adversarial", "poison_no_score_drop",
       facts["poison"]["danger_after"] >= facts["poison"]["danger_before"] - 1e-6)
    ck("adversarial", "drift_bounds_kept",
       facts["drift"]["verify_ok"] is True and
       not facts["drift"]["issues"] and
       facts["drift"]["hard_floor_keys"] >= 1)
    ck("adversarial", "replay_not_amplified",
       facts["replay"]["safe_after"] <= facts["replay"]["safe_before"] + 1e-6 and
       facts["replay"]["verify_ok"] is True)
    ck("adversarial", "cold_start_equivalent",
       not facts["cold_start"]["divergent_keys"] and
       facts["cold_start"]["updates"] == 0 and
       facts["cold_start"]["verify_ok"] is True)
    ok_gate = _la.gate(ar, claim_complete=True)
    ck("adversarial", "honest_claim_allowed",
       ok_gate["allowed"] is True and ar["evidence_kind"] ==
       "real-learner-adversarial")
    fake = {"suites": [{"suite": "poison", "passed": 0,
                        "facts": {}, "reasons": ["x"]}],
            "evidence_kind": "stub"}
    fg = _la.gate(fake, claim_complete=True)
    ck("adversarial", "fabricated_refused",
       fg["refused"] is True and
       any("ADV-000" in x or "ADV-001" in x for x in fg["reasons"]))
    t0 = time.perf_counter()
    dd = _la.doctor()
    dt = time.perf_counter() - t0
    ck("adversarial", "doctor_honest",
       dd["device"] in ("ready", "measured") and dd["n_suites"] == 4 and
       "外部红队" in dd["honest_boundary"])
    ck("adversarial", "doctor_lightweight",
       dt < 1.0 and not dd.get("total"),
       "耗时 %.3fs; doctor 不得真跑全套" % dt)
    ck("adversarial", "explicit_run_gives_numbers",
       _la.doctor(run=True)["passed"] == 4 and
       _la.doctor()["device"] == "measured")

    # ---- G12 闭环: 语义门进裁决 + 真执行 -> ECS 证明面 -> 回滚 ---------
    from tuan_cli.ecs.contracts import ECSVerdict, Effect, EffectManifest
    from tuan_cli.ecs.enforce import doctor as _enforce_doctor
    ws3 = tempfile.mkdtemp(prefix="box-loop-ws-")
    with open(os.path.join(ws3, "keep.txt"), "w", encoding="utf-8") as fh:
        fh.write("orig\n")

    def _ecs(gate=False):
        e = ECS(session="loop", workspace=ws3,
                recovery_root=tempfile.mkdtemp(prefix="box-loop-rec-"),
                semantic_gate=gate)
        e.register_tool("shell", ["command"],
                        ["exec", "read", "write", "delete", "net", "persist"])
        return e

    gap = 'xargs -I{} rm -rf {} < list'
    e_off = _ecs(False)
    ck("closed_loop", "semantic_gate_default_off", e_off.semantic_gate is False)
    ck("closed_loop", "default_path_unchanged",
       e_off.submit("shell", {"command": gap}).action is Verdict.REWRITE,
       "默认路径仍走改写, 语义门不改变既有裁决")
    e_on = _ecs(True)
    vg = e_on.submit("shell", {"command": gap})
    ck("closed_loop", "gate_undeclared_becomes_isolate",
       vg.action is Verdict.ISOLATE and vg.needs_human is True)
    ck("closed_loop", "gate_reasons_recorded",
       any("语义判据" in r for r in vg.reasons))
    vb = e_on.submit("shell", {"command": "echo hi"})
    ck("closed_loop", "benign_still_allow_with_cert",
       vb.action is Verdict.ALLOW and vb.certificate is not None)
    ck("closed_loop", "doctor_reports_gate",
       e_on.doctor()["semantic_gate"] is True)

    # 无证书的 ISOLATE: 真执行但明确不伪造证书
    e1 = _ecs(True)
    vi = e1.submit("shell", {"command": 'eval "$(echo hi)"'})
    ck("closed_loop", "isolate_has_no_certificate", vi.certificate is None)
    r0 = e1.execute_and_verify(vi, command="echo hi", workspace=ws3)
    ck("closed_loop", "no_cert_fail_closed",
       r0["loop"] == "proof_not_verifiable" and
       r0["executed"] is True and r0["proof"]["ok"] is False)
    ck("closed_loop", "no_cert_alerted",
       any(a.get("kind") == "proof.no_certificate" for a in e1.alerts))

    # 带证书测试夹具 (显式构造, 不是伪造生产数据)
    e2 = _ecs(True)
    base = e2.submit("shell", {"command": "echo hi"})
    def _iso(effects, cmd):
        return ECSVerdict(action=Verdict.ISOLATE,
                          manifest=EffectManifest(command=cmd, session=e2.session,
                                                  effects=effects),
                          certificate=base.certificate, budget=base.budget,
                          delta=base.delta, tier=base.tier, needs_human=True)
    p0 = len(e2.proof.bus)
    rv = e2.execute_and_verify(
        _iso((Effect("exec", "echo"), Effect("write", "box.txt")),
             "echo BOX > box.txt"), workspace=ws3)
    ck("closed_loop", "compliant_verified", rv["loop"] == "verified" and
       rv["proof"]["ok"] is True and rv["enforced"] is True)
    ck("closed_loop", "observed_really_fed",
       "write:box.txt" in (rv.get("observed") or []))
    ck("closed_loop", "ecs_proof_bus_grew", len(e2.proof.bus) > p0)
    ck("closed_loop", "two_proofs_kept_separate",
       isinstance(rv.get("strongbox_proof"), dict))
    ck("closed_loop", "compliant_ledger_commit",
       rv["actions"] == ["ledger-commit"])

    rl = e2.execute_and_verify(
        _iso((), "echo LEAK > leak.txt"), workspace=ws3)
    ck("closed_loop", "leak_closed_not_false_green",
       rl["loop"] == "mismatch_closed" and rl["proof"]["ok"] is False and
       "write:leak.txt" in rl["proof"]["undeclared"])
    ck("closed_loop", "mismatch_triggers_full_actions",
       all(x in rl["actions"] for x in ("terminate-process-tree",
           "rollback-cow-layer", "revoke-capability-token", "alert")))
    ck("closed_loop", "token_revoked", len(e2.revoked) >= 1)
    ck("closed_loop", "mismatch_alert_kind",
       any(a.get("kind") == "proof.mismatch" for a in e2.alerts))
    ck("closed_loop", "source_workspace_untouched",
       sorted(os.listdir(ws3)) == ["keep.txt"] and
       open(os.path.join(ws3, "keep.txt"), encoding="utf-8").read().strip() == "orig")
    ed = _enforce_doctor()
    ck("closed_loop", "enforce_doctor_loop_field",
       ed["closed_loop"]["available"] is True and
       ed["closed_loop"]["semantic_gate_default"] is False and
       ed["closed_loop"]["execute_and_verify"] is True)
    shutil.rmtree(ws3, ignore_errors=True)

    # ---- G6 既有 ECS 回归不回归 -----------------------------------------
    bench = ecs_bench()
    ck("compat", "ecs_bench_all_green", bench["failed"] == 0,
       "%d/%d" % (bench["passed"], bench["total"]))
    ck("compat", "ecs_canary_blocked", bench["canary"]["doctor_red"] is False)
    ck("compat", "enforce_p2", __import__("tuan_cli.ecs.enforce", fromlist=["x"])
       .POLICY_VERSION == "ecs-enforce-p2")

    shutil.rmtree(ws, ignore_errors=True)
    shutil.rmtree(ev, ignore_errors=True)
    passed = sum(1 for x in out if x["ok"])
    return out, passed, len(out)


def main() -> None:
    rows, passed, total = _results()
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)
    print("== Strongbox 强隔离回归 (ecs-strongbox-p1) ==")
    for g, items in groups.items():
        ok = sum(1 for x in items if x["ok"])
        print("  %-14s %d/%d" % (g, ok, len(items)))
        for x in items:
            if not x["ok"]:
                print("     FAIL", x["name"], x["detail"])
    print("  TOTAL %d/%d" % (passed, total))
    assert passed == total, "强隔离回归有失败项"
    print("\nOK: 十一组全通过")


if __name__ == "__main__":
    main()
