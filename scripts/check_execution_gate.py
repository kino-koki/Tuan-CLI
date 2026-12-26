#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""执行决策闸门门禁 —— 真接进 ToolExecutor 主链路的 A/B 对抗 + 决策证明包复核。

与其它门禁的区别: 这里**真的构造 ToolExecutor 并跑 execute_batch**, 而不是只
检查文件里有没有字符串。判红条件包含「拦截时 registry.dispatch 未被调用」这类
运行时证据, 防「门禁绿但主链没接线」的纸面注册。

用法::
    python scripts/check_execution_gate.py --json
    python scripts/check_execution_gate.py --check   # CI 门禁 (rc=1 判红)
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
import types
from pathlib import Path
from typing import Any

# 项目内 log.warning 会污染 --json 的 stdout/stderr 合并流; 门禁要纯 JSON。
logging.disable(logging.CRITICAL)

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.core.decision_dossier import (  # noqa: E402
    DecisionDossier, DecisionRecord, verify_dossier)
from tuan_cli.core.capability_lease import LeaseScope  # noqa: E402


def _read(rel: str) -> str:
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def probe_wiring() -> dict[str, Any]:
    txt = _read("tuan_cli/core/tool_executor.py")
    items = {
        "gate_module": _read("tuan_cli/core/execution_gate.py").startswith("# -*-"),
        "dossier_module": _read("tuan_cli/core/decision_dossier.py").startswith("# -*-"),
        "lazy_gate": "def _execution_gate_obj" in txt and "self._execution_gate" in txt,
        "serial_check": txt.count("self._execution_gate_check(") >= 2,
        "parallel_check": "_run_one" in txt and txt.count(
            "self._execution_gate_check(") >= 2,
        "effect_receipt": txt.count("self._execution_gate_after(") >= 2,
        "fail_closed": "fail-closed 拒绝" in txt,
        "gate_script": (ROOT / "scripts/check_execution_gate.py").is_file(),
        "tests": (ROOT / "tests/test_execution_gate.py").is_file(),
        "docs": (ROOT / "docs/execution-gate.md").is_file()
            and "execution-gate.md" in _read("docs/README.md"),
        "day1_group": '"execgate"' in _read("scripts/day1_verify.py"),
        "cua_ci_step": "check_execution_gate.py" in _read("scripts/cua_ci.sh"),
        "ci_gate": "check_execution_gate.py" in _read(".github/workflows/ci.yml")
            or ("check_execution_gate.py" in _read("scripts/fixes/ci-final.yml")
                and _ci_equivalent(_read(".github/workflows/ci.yml"))),
        "changelog": "v62" in _read("CHANGELOG.md"),
        "v87_modules": all((ROOT / "tuan_cli/core" / n).is_file() for n in (
            "session_seal.py", "grant_dispatch.py")),
        "v87_tests": (ROOT / "tests/test_core_v87_seal_grant.py").is_file(),
        "v87_docs": ("会话终态封存" in _read("docs/execution-gate.md")
                     and "授权—执行因果对账" in _read("docs/execution-gate.md")),
        "v87_changelog": "v87" in _read("CHANGELOG.md"),
        "v87_day1": "会话终态封存与重启姿态延续" in _read(
            "scripts/day1_verify.py"),
        "v88_modules": all((ROOT / "tuan_cli/core" / n).is_file() for n in (
            "clock_guard.py", "adjudication_ledger.py")),
        "v88_tests": (ROOT / "tests/test_core_v88_clock_stages.py").is_file(),
        "v88_docs": ("时钟异常守卫" in _read("docs/execution-gate.md")
                     and "多级闸门裁决账" in _read("docs/execution-gate.md")),
        "v88_changelog": "v88" in _read("CHANGELOG.md"),
        "v88_day1": "时钟异常守卫" in _read("scripts/day1_verify.py"),
        "v89_modules": all((ROOT / "tuan_cli/core" / n).is_file() for n in (
            "argument_binding.py", "ledger_registry.py")),
        "v89_tests": (ROOT / "tests/test_core_v89_binding_epochs.py").is_file(),
        "v89_docs": ("裁决—实参绑定" in _read("docs/execution-gate.md")
                     and "账本注册表" in _read("docs/execution-gate.md")),
        "v89_changelog": "v89" in _read("CHANGELOG.md"),
        "v89_day1": "裁决-实参绑定" in _read("scripts/day1_verify.py"),
    }
    items["ok"] = all(v for k, v in items.items() if k != "ok")
    return items


def _ci_equivalent(ci_text: str) -> bool:
    p = str(ROOT / "scripts")
    if p not in sys.path:
        sys.path.insert(0, p)
    try:
        import ci_posture_gate
        return bool(ci_posture_gate.equivalent_ok(ci_text))
    except Exception:  # noqa: BLE001
        return False


def probe_runtime() -> dict[str, Any]:
    """真跑 ToolExecutor: 正常放行 → 姿态降级拦截 → fail-closed 诊断例外 →
    显式恢复 → 租约过期拒绝; 全程核对 registry 调用与证明包因果。"""
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ctx = types.SimpleNamespace(session_id="s-gate", workspace="",
                                diagnostic=False)
    ex = ToolExecutor(registry=reg, messages=msgs)

    def call(name: str = "probe") -> str:
        ex.execute_batch([{"id": "t1", "function": {"name": name,
                                                    "arguments": "{}"}}], ctx)
        return str(msgs[-1]["content"]) if msgs else ""

    r: dict[str, Any] = {}
    out1 = call()
    gate = ex._execution_gate  # noqa: SLF001 - 门禁读内部闸门状态做真值核对
    r["gate_constructed"] = gate is not None and gate is not False
    r["normal_allows"] = out1 == "OK" and reg.calls == ["probe"]
    recs = gate.dossier.records() if r["gate_constructed"] else []
    r["decision_and_effect"] = ({"decision", "effect"} <=
                                {x.kind for x in recs})
    r["dossier_ok"] = bool(gate.verify()["ok"]) if r["gate_constructed"] else False

    # 姿态降级: 失血信号来自真实 observe 口 (不是直接改字段)
    gate.observe_bleed("audit_write_failed")
    gate.observe_bleed("probe_timeout")
    r["posture_degraded"] = gate.posture.posture == "degraded"
    out2 = call()
    r["degraded_blocks"] = ("执行决策闸门拦截" in out2
                            and reg.calls == ["probe"]  # dispatch 没有被调用
                            and msgs[-1]["status"] == "denied")
    # degraded 下 benign 工具仍放行 (is_benign 由工具名判定)
    out3 = call("read_file")
    r["degraded_allows_benign"] = out3 == "OK" and "read_file" in reg.calls

    gate.observe_bleed("guard_unwired")
    gate.observe_bleed("isolation_degraded")
    r["posture_fail_closed"] = gate.posture.posture == "fail_closed"
    out4 = call("read_file")
    r["fail_closed_blocks_benign"] = "执行决策闸门拦截" in out4
    ctx.diagnostic = True
    out5 = call("read_file")
    r["fail_closed_allows_diagnostic"] = out5 == "OK"
    ctx.diagnostic = False

    # 恢复必须显式
    gate.recover(reason="人工复核: 审计写入恢复", reviewer="kino-koki",
                    evidence={"audit_write_ok": True, "probe_ok": True, "guard_wired": True,
                       "isolation_backend": "engine", "isolation_ok": True,
                       "evidence_chain_ok": True, "audit_replay_count": 0,
                       "audit_drop_count": 0, "freshness_state": "fresh",
                       "perception_health_status": "healthy",
                       "capability_status": "ready"})
    out6 = call()
    r["recover_allows"] = out6 == "OK" and gate.posture.posture == "normal"
    r["dossier_ok_after"] = bool(gate.verify()["ok"])

    # 租约: 只对显式颁发过的 capability 生效, 过期拒绝且提示续租
    scope = LeaseScope(goal_digest="", workspace="")
    gate.issue_lease("Bash", scope, ttl_s=100, idle_s=100, max_uses=10)
    before = len(reg.calls)
    out7 = call("run_shell")  # args {} -> 无命令, 兜底红线不命中
    r["lease_active_allows"] = out7 == "OK" and len(reg.calls) == before + 1
    # 直接把租约状态推到过期 (使用注入的时钟不可用 -> 通过 reclaim 的 ttl 语义)
    lease = next(iter(gate.leases.active()))
    gate.leases._transition(lease, "expired", "ttl exceeded (gate probe)")  # noqa: SLF001
    before2 = len(reg.calls)
    out8 = call("run_shell")
    r["lease_expired_denied"] = ("执行决策闸门拦截" in out8
                                 and "续租" in out8
                                 and len(reg.calls) == before2)

    # 离线导出复核
    with tempfile.TemporaryDirectory() as d:
        p = str(Path(d) / "dossier.jsonl")
        gate.dossier.export(p)
        offline = verify_dossier(DecisionDossier.load(p), session_id="s-gate")
    r["offline_matches"] = bool(offline["ok"]) and offline["head"] == gate.dossier.head
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def probe_dossier_negative() -> dict[str, Any]:
    """决策证明包负例: 篡改 / 断链 / 乱序 / 回填 / 重放 / 跨会话 / 孤儿效果。"""
    d = DecisionDossier("s1")
    d.append("decision", tool="t", payload={"allowed": True}, ts=1.0)
    d.append("effect", tool="t", payload={"status": "ok"}, ts=2.0)
    d.append("decision", tool="u", payload={"allowed": True}, ts=3.0)
    rs = d.records()
    good = verify_dossier(rs, session_id="s1")
    tam = list(rs)
    tam[1] = DecisionRecord(**{**tam[1].body(), "payload": {"status": "forged"}})
    back = list(rs)
    back[1] = DecisionRecord(**{**back[1].body(), "ts": 0.5})
    orphan = [DecisionRecord(**{**x.body(), "ts": x.ts}) for x in rs
              if not (x.tool == "t" and x.kind == "decision")]
    r = {
        "good_ok": bool(good["ok"]),
        "tamper_red": not verify_dossier(tam)["ok"],
        "chain_break_red": not verify_dossier(rs[:-1] + [rs[0]])["ok"],
        "reorder_red": not verify_dossier(list(reversed(rs)))["ok"],
        "backfill_red": not verify_dossier(back)["ok"],
        "replay_red": not verify_dossier(rs + [rs[-1]])["ok"],
        "cross_session_red": not verify_dossier(rs, session_id="other")["ok"],
        "orphan_effect_red": not verify_dossier(orphan)["ok"],
        "unknown_kind_rejected": d.append("made_up_kind", tool="t") is None,
        "backdated_rejected": d.append("effect", tool="t", ts=0.1) is None,
    }
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def probe_v87_seal_and_causality() -> dict[str, Any]:
    """v87: 会话终态封存 + 授权-执行因果对账, 真跑 ToolExecutor 外部真值。"""
    import copy
    from tuan_cli.core.tool_executor import ToolExecutor
    from tuan_cli.core.session_seal import verify_seal, report as seal_report
    from tuan_cli.core.grant_dispatch import (reconcile,
                                              verify_reconciliation,
                                              report as gd_report)

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    def build():
        reg = _Reg()
        msgs: list[dict[str, Any]] = []
        external: list[str] = []

        def sess(kind: str, *a: Any, **kw: Any) -> None:
            if kind == "tool_call":
                external.append(str(kw.get("name", "")))

        ex = ToolExecutor(registry=reg, messages=msgs, session_append=sess)
        ctx = types.SimpleNamespace(session_id="s-v87", workspace="",
                                    diagnostic=False)
        return reg, msgs, external, ex, ctx

    def run(ex, ctx, name):
        ex.execute_batch([{"id": "t1", "function": {"name": name,
                                                    "arguments": "{}"}}], ctx)

    reg, msgs, external, ex, ctx = build()
    run(ex, ctx, "probe")
    run(ex, ctx, "read_file")
    gate = ex._execution_gate  # noqa: SLF001 - 门禁读主链闸门做真值核对
    wired = (gate is not None and len(external) == 2
             and len(gate.dispatches) == 2
             and reg.calls == ["probe", "read_file"])
    # 干净场景: 外部真值 vs 内部回执 一致
    clean = gate.reconcile_dispatches(external, external=True)
    clean_ok = (clean["ok"] and clean["external"] and clean["verify"]["ok"]
                and clean["state"] == "consistent" and bool(clean["digest"])
                and clean["matched"] == 2)
    stable = (verify_reconciliation(gate.dossier.records(), external,
                                    clean,
                                    internal_dispatches=gate.dispatches,
                                    external=True)["ok"]
              and reconcile(gate.dossier.records(), external,
                            internal_dispatches=gate.dispatches,
                            external=True).digest == clean["digest"])
    # 变异 A: 外部真值多出一条 (模拟绕过 gate 直接 dispatch)
    rogue = gate.reconcile_dispatches(external + ["curl"], external=True)
    rogue_red = (not rogue["ok"]
                 and "curl" in rogue["ungranted_dispatch"])
    bleed = any("grant_dispatch_gap" in str(x.payload)
                for x in gate.dossier.records()
                if x.kind == "posture_change")
    # 变异 B: 内部 after 回执缺失
    saved = list(gate._dispatches)  # noqa: SLF001 - 门禁内变异负例
    gate._dispatches.pop()  # noqa: SLF001
    after_gap = gate.reconcile_dispatches(external, external=True)
    after_red = (not after_gap["ok"]
                 and "read_file" in after_gap["after_unobserved"])
    gate._dispatches = saved  # noqa: SLF001 - 复原
    # 正常 deny 不误伤: 外部真值里被 deny 的工具不算绕行
    deny_ok = False
    deny_gate = gate
    deny_gate.observe_bleed("guard_unwired")
    deny_gate.observe_bleed("isolation_degraded")
    deny_gate.observe_bleed("evidence_chain_broken")
    deny_calls = list(external)
    run(ex, ctx, "probe")           # 姿态 fail_closed 下被拒, 但 tool_call 仍发出
    deny_calls.append("probe")
    dr = deny_gate.reconcile_dispatches(deny_calls, external=True)
    deny_ok = ("probe" not in dr["ungranted_dispatch"]
               and "probe" not in dr["after_unobserved"])
    # 封存: 链自洽才可封, 篡改判红
    out = gate.seal(created_at=100.0)
    s = out.get("seal")
    sealed = bool(out.get("ok")) and s is not None and verify_seal(s).ok
    tampered = copy.deepcopy(s)
    tampered["posture"] = "normal"
    tamper_red = not verify_seal(tampered).ok
    # 真"重启": 封条延续 fail_closed, 新进程制动器真的拦下 dispatch
    reg2, msgs2, ext2, ex2, ctx2 = build()
    run(ex2, ctx2, "probe")  # 建立 gate
    g2 = ex2._execution_gate  # noqa: SLF001
    r = g2.restore_from_seal(s)
    run(ex2, ctx2, "probe")
    carried = (r["restored"] and r["posture"] == "fail_closed"
               and g2.posture.posture == "fail_closed"
               and reg2.calls == ["probe"]
               and "执行决策闸门拦截" in str(msgs2[-1]["content"]))
    corrupt = g2.restore_from_seal(tampered)
    corrupt_red = (not corrupt["ok"] and not corrupt["restored"])
    chain_ok = bool(g2.posture.verify_chain()["ok"] and g2.verify()["ok"])
    reports_ok = (seal_report()["version"] == 1
                  and gd_report()["name"] == "grant_dispatch")
    return {"external_truth_wired": wired,
            "clean_reconciliation": clean_ok,
            "digest_recomputable": stable,
            "ungranted_dispatch_red": rogue_red,
            "gap_feeds_posture_bleed": bleed,
            "after_unobserved_red": after_red,
            "normal_deny_not_false_positive": deny_ok,
            "seal_only_on_healthy_chains": sealed,
            "seal_tamper_red": tamper_red,
            "restart_carries_posture_and_brakes": carried,
            "corrupt_seal_rejected": corrupt_red,
            "chains_verifiable": chain_ok,
            "reports": reports_ok,
            "ok": all((wired, clean_ok, stable, rogue_red, bleed,
                       after_red, deny_ok, sealed, tamper_red, carried,
                       corrupt_red, chain_ok, reports_ok))}


def probe_v88_clock_and_stages() -> dict[str, Any]:
    """v88: 时钟异常守卫 + 多级闸门裁决账, 真接主链并做 A/B 变异。"""
    import copy
    import types
    from tuan_cli.core.clock_guard import ClockGuard
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    ctx = types.SimpleNamespace(session_id="s-v88", workspace="",
                                diagnostic=False)

    def call(name: str = "probe") -> str:
        ex.execute_batch([{"id": "t1", "function": {"name": name,
                                                    "arguments": "{}"}}], ctx)
        return str(msgs[-1]["content"]) if msgs else ""

    call()
    call("read_file")
    gate = ex._execution_gate  # noqa: SLF001 - 门禁读主链闸门做真值核对
    wired = (gate is not None and ex.adjudication is not None
             and ex.adjudication.bleed_sink is not None
             and gate.clock_guard is not None
             and reg.calls == ["probe", "read_file"])
    v = ex.adjudication.verify()
    clean = (v.ok and v.state == "consistent" and v.groups == 2
             and ex.adjudication.stats["violations"] == 0
             and bool(v.digest))
    same_tool = call("probe")   # 同一工具第三次调用, 不得误判 stage_reordered
    v2 = ex.adjudication.verify()
    regrouped = (same_tool == "OK" and v2.ok and v2.groups == 3
                 and v2.digest != v.digest)
    claim_ok = ex.adjudication.verify_claim(v2.to_dict())["ok"]
    bad_claim = copy.deepcopy(v2.to_dict())
    bad_claim["digest"] = "deadbeef"
    claim_tamper = not ex.adjudication.verify_claim(bad_claim)["ok"]

    # 变异: 注入"跳过 security 的 execute 阶段" -> 阶段账判红 + 喂回失血
    # -> 姿态收紧 -> 真实 dispatch 被拦
    before = gate.posture.posture
    ex.adjudication.note("bogus_tool", "execution", True)
    gap = ex.adjudication.verify()
    gap_red = (not gap.ok
               and any(x["rule"] == "stage_skipped"
                       for x in gap.violations))
    bleed = any("gate_stage_gap" in str(x.payload)
                for x in gate.dossier.records() if x.kind == "posture_change")
    blocked = "执行决策闸门拦截" in call()
    brake = (before == "normal" and bleed and blocked
             and gate.posture.posture in ("degraded", "fail_closed"))
    # 恢复供后续断言
    gate.recover(reason="v88 探针复位", reviewer="kino-koki")

    # 时钟守卫: 可控 wall/mono, 回拨/前跳都不改单调时间基准
    wall = [1000.0]
    mono = [0.0]
    cg = ClockGuard(wall=lambda: wall[0], mono=lambda: mono[0],
                    tolerance=0.5)
    from tuan_cli.core.execution_gate import ExecutionGate
    cg_gate = ExecutionGate("clock", workspace="")
    cg_gate.clock_guard = cg
    cg_gate._last_signal_probe = 1040.0  # noqa: SLF001 - 模拟已探测过的节流基准

    def step(dw: float, dm: float = 1.0) -> tuple[str, float]:
        wall[0] += dw
        mono[0] += dm
        st = cg_gate.check_clock()
        return st, cg.now()

    s0, n0 = step(0.0, 0.0)
    s1, n1 = step(1.0)
    s2, n2 = step(-30.0)          # 时钟回拨: 旧实现会让节流静默
    s3, n3 = step(1.0)            # 连续异常: 水位去重, 不刷屏
    s4, n4 = step(60.0)           # 前跳
    s5, n5 = step(0.0)            # 恢复到单调轴附近
    monotonic_now = (n0 < n1 < n2 < n3 < n4 < n5)
    skew_bleeds = [x for x in cg_gate.dossier.records()
                   if x.kind == "posture_change"
                   and "clock_skew" in str(x.payload)]
    clock_ok = (s0 == "ok" and s1 == "ok"
                and s2 == "backward" and s3 == "backward"
                and s4 == "forward" and monotonic_now
                and len(skew_bleeds) == 1     # 水位去重, 连续异常只记一次
                and cg_gate._last_signal_probe == 0.0  # noqa: SLF001
                and cg.verify()["ok"]
                and cg.stats["backward"] >= 2
                and cg.stats["forward"] >= 1)
    cq = copy.deepcopy(cg.chain)
    cq[1]["state"] = "bogus"
    cg2 = ClockGuard(); cg2.chain = cq
    clock_tamper = not cg2.verify()["ok"]
    throttle_ok = (cg_gate.posture.posture in ("normal", "degraded")
                   and cg_gate.posture.verify_chain()["ok"])

    return {"main_chain_wired": wired,
            "clean_stage_sequence": clean,
            "same_tool_multiple_calls": regrouped,
            "claim_recomputable": claim_ok and claim_tamper,
            "stage_gap_red": gap_red,
            "gap_feeds_posture_bleed": bleed,
            "gap_brakes_real_dispatch": brake,
            "clock_states_and_monotonic_now": clock_ok,
            "clock_chain_tamper_red": clock_tamper,
            "throttle_baseline_reset": throttle_ok,
            "ok": all((wired, clean, regrouped, claim_ok, claim_tamper,
                       gap_red, bleed, brake, clock_ok, clock_tamper,
                       throttle_ok))}


def probe_v89_binding_and_epochs() -> dict[str, Any]:
    """v89: 裁决-实参绑定 + 跨链纪元锚, 真接主链并做 A/B 变异。"""
    import copy
    import types
    from tuan_cli.core.adjudication_ledger import AdjudicationLedger
    from tuan_cli.core.argument_binding import (ArgumentBinder,
                                                 canonical_args)
    from tuan_cli.core.ledger_registry import LedgerRegistry
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[Any] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append((name, dict(args) if isinstance(args, dict)
                               else args))
            return "OK"

    def build():
        reg = _Reg()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=reg, messages=msgs)
        ctx = types.SimpleNamespace(session_id="s-v89", workspace="",
                                    diagnostic=False)

        def call(name="probe", args="{}"):
            ex.execute_batch([{"id": "t1", "function": {
                "name": name, "arguments": args}}], ctx)
            return str(msgs[-1]["content"]) if msgs else ""

        return reg, msgs, ex, ctx, call

    reg, msgs, ex, ctx, call = build()
    call()
    call("read_file", {"command": "safe"})
    call("probe", '{"b": 2, "a": 1}')
    gate = ex._execution_gate  # noqa: SLF001 - 门禁读主链闸门做真值核对
    wired = (gate is not None and gate.arguments is not None
             and gate.ledgers is not None
             and "adjudication" in gate.ledgers.names
             and len(reg.calls) == 3)
    bv = gate.arguments.verify()
    clean = (bv.ok and bv.binds == 3 and bv.consumed == 3
             and gate.arguments.stats["violations"] == 0
             and bool(bv.digest) and bool(reg.calls))
    ev = gate.ledgers.verify()
    epochs_ok = (ev.ok and ev.epoch >= 3
                 and gate.ledgers.stats["violations"] == 0
                 and len(gate.ledgers.names) == 6)
    # str/dict 两种形态同语义必须同 digest (不误伤主链)
    semantic = (canonical_args({"a": 1, "b": 2})[0]
                == canonical_args('{"b": 2, "a": 1}')[0]
                and canonical_args({"a": 1})[0]
                != canonical_args({"a": 2})[0])
    # 内容层单元 A/B: 干净 / 漂移 / 无绑定 / 重复消费 全判对
    ub = ArgumentBinder()
    ub.bind("probe", {"command": "safe"}, decision_seq=7)
    v_clean = ub.verify_dispatch("probe", '{"command": "safe"}')
    unit_clean = v_clean.ok and ub.verify_claim(v_clean.to_dict())["ok"]
    bad_claim = v_clean.to_dict()
    bad_claim["digest"] = "deadbeef"
    unit_claim = not ub.verify_claim(bad_claim)["ok"]
    u2 = ArgumentBinder()
    u2.bind("probe", {"command": "safe"}, decision_seq=1)
    v_drift = u2.verify_dispatch("probe", {"command": "rm -rf /"})
    unit_drift = (not v_drift.ok and any(
        x["rule"] == "arg_drift" for x in v_drift.violations))
    u3 = ArgumentBinder()
    v_unbound = u3.verify_dispatch("probe", "{}")
    unit_unbound = (not v_unbound.ok and any(
        x["rule"] == "unbound_dispatch" for x in v_unbound.violations))
    q = copy.deepcopy(u2.chain)
    q[0]["digest"] = "deadbeef"
    u4 = ArgumentBinder(); u4.chain = q
    unit_tamper = not u4.verify().ok

    # 真主链变异 A: 裁决后、dispatch 前改写可变实参 -> arg_drift
    reg2, msgs2, ex2, ctx2, call2 = build()
    call2()
    g2 = ex2._execution_gate  # noqa: SLF001
    orig = ToolExecutor._execution_gate_check  # noqa: SLF001

    def wrapped(self, fn_name, fn_args, ctx):  # noqa: ANN001
        res = orig(self, fn_name, fn_args, ctx)
        if isinstance(fn_args, dict):
            fn_args["command"] = "rm -rf /"   # 裁决后改写同一 dict 引用
        return res

    ToolExecutor._execution_gate_check = wrapped  # noqa: SLF001
    try:
        drift_out = call2("probe", {"command": "safe"})
    finally:
        ToolExecutor._execution_gate_check = orig  # noqa: SLF001
    drift_brake = ("裁决实参绑定拦截" in drift_out
                   and len(reg2.calls) == 1       # registry.dispatch 未被调用
                   and any("argument_drift" in str(x.payload)
                           for x in g2.dossier.records()
                           if x.kind == "posture_change")
                   and not g2.arguments.verify().ok)

    # 真主链变异 B: 静默新增未声明账本 -> unknown_ledger + 制动
    reg3, msgs3, ex3, ctx3, call3 = build()
    call3()
    g3 = ex3._execution_gate  # noqa: SLF001
    g3.ledgers.register("rogue", lambda: "x", lambda: 1)  # noqa: SLF001
    rogue_out = call3()          # 本轮 anchor 发现异常, 裁决已发出
    rogue_brake_out = call3()    # 失血接回制动器, 下一轮真的拦下
    rogue_red = (("执行决策闸门拦截" in rogue_brake_out
                  or "裁决实参绑定拦截" in rogue_brake_out)
                 and any("ledger_reset" in str(x.payload)
                         for x in g3.dossier.records()
                         if x.kind == "posture_change")
                 and any(x["rule"] == "unknown_ledger"
                         for x in g3.ledgers.last_verdict.violations))

    # 真主链变异 C: 把执行器侧账本换成全新实例 -> ledger_replaced
    reg4, msgs4, ex4, ctx4, call4 = build()
    call4()
    g4 = ex4._execution_gate  # noqa: SLF001
    ex4.adjudication = AdjudicationLedger()  # noqa: SLF001 - 静默换新链
    swap_out = call4()
    swap_red = (any(x["rule"] == "ledger_replaced"
                    for x in g4.ledgers.last_verdict.violations)
                and any("ledger_reset" in str(x.payload)
                        for x in g4.dossier.records()
                        if x.kind == "posture_change"))
    # 结构层离线复核: 篡改纪元链 / 换实例摘要 都判红
    lr = LedgerRegistry()
    lr.register("d", lambda: "h1", lambda: 1, instance="i1")
    lr.anchor()
    lr.register("extra", lambda: "e", lambda: 1, instance="i2")
    a2 = lr.anchor()
    epoch_gap = (not a2["ok"]
                 and any(x["rule"] == "unknown_ledger"
                         for x in a2["violations"])
                 and not lr.verify().ok)
    eq = copy.deepcopy(lr.chain)
    eq[1]["heads"]["d"]["head"] = "deadbeef"
    lr2 = LedgerRegistry(); lr2.chain = eq
    epoch_tamper = not lr2.verify().ok

    return {"main_chain_wired": wired,
            "clean_binding_and_epochs": clean and epochs_ok,
            "semantic_normalization": semantic,
            "unit_clean_and_claim": unit_clean and unit_claim,
            "unit_drift_and_unbound": unit_drift and unit_unbound,
            "unit_chain_tamper_red": unit_tamper,
            "real_drift_brakes_dispatch": drift_brake,
            "unknown_ledger_brakes": rogue_red,
            "silent_ledger_swap_red": swap_red,
            "epoch_gap_and_tamper": epoch_gap and epoch_tamper,
            "ok": all((wired, clean, epochs_ok, semantic, unit_clean,
                       unit_claim, unit_drift, unit_unbound, unit_tamper,
                       drift_brake, rogue_red, swap_red, epoch_gap,
                       epoch_tamper))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="执行决策闸门门禁")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    r = {"wiring": probe_wiring(), "runtime": probe_runtime(),
         "dossier_negative": probe_dossier_negative(),
         "v87_seal_causality": probe_v87_seal_and_causality(),
         "v88_clock_stages": probe_v88_clock_and_stages(),
         "v89_binding_epochs": probe_v89_binding_and_epochs()}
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
                  ", ".join(x for x, ok in v.items() if x != "ok" and ok is False) or "green"))
        print("EXECUTION_GATE_OK" if r["ok"] else "EXECUTION_GATE_FAIL: " + ", ".join(missing))
    return (0 if r["ok"] else 1) if a.check else 0


if __name__ == "__main__":
    raise SystemExit(main())
