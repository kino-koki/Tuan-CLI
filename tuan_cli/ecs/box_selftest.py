# -*- coding: utf-8 -*-
"""Strongbox 强隔离回归: python -m tuan_cli.ecs.box_selftest

七组断言, 不依赖 netns/Landlock (本容器 EPERM/ENOSYS 也能跑),
但要求 seccomp 或 netns 至少一条真内核出网护栏, 否则按 fail-closed 判。
无第三方依赖、无特权、离线可复现。
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile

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
        ck("wiring", "mismatch_alert", any(x["kind"] == "proof.mismatch"
                                           for x in e.alerts))
        va = e.submit("shell", {"command": "cat README.md"})
        ck("wiring", "allow_verdict_real", va.action is Verdict.ALLOW)
        no = e.execute_isolated(va, command="echo hi", workspace=ws)
        ck("wiring", "allow_never_executes_here", no["executed"] is False)
        vd = e.submit("shell", {"command": "rm -rf /"})
        ck("wiring", "deny_verdict_real", vd.action is Verdict.DENY)
        ck("wiring", "deny_never_executes_here",
           e.execute_isolated(vd, workspace=ws)["executed"] is False)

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
    print("\nOK: 七组全通过")


if __name__ == "__main__":
    main()
