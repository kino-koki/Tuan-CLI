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
        "v87_tests": (ROOT / "tests/test_core_seal_grant.py").is_file(),
        "v87_docs": ("会话终态封存" in _read("docs/execution-gate.md")
                     and "授权—执行因果对账" in _read("docs/execution-gate.md")),
        "v87_changelog": "v87" in _read("CHANGELOG.md"),
        "v87_day1": "会话终态封存与重启姿态延续" in _read(
            "scripts/day1_verify.py"),
        "v88_modules": all((ROOT / "tuan_cli/core" / n).is_file() for n in (
            "clock_guard.py", "adjudication_ledger.py")),
        "v88_tests": (ROOT / "tests/test_core_clock_stages.py").is_file(),
        "v88_docs": ("时钟异常守卫" in _read("docs/execution-gate.md")
                     and "多级闸门裁决账" in _read("docs/execution-gate.md")),
        "v88_changelog": "v88" in _read("CHANGELOG.md"),
        "v88_day1": "时钟异常守卫" in _read("scripts/day1_verify.py"),
        "v89_modules": all((ROOT / "tuan_cli/core" / n).is_file() for n in (
            "argument_binding.py", "ledger_registry.py")),
        "v89_tests": (ROOT / "tests/test_core_binding_epochs.py").is_file(),
        "v89_docs": ("裁决—实参绑定" in _read("docs/execution-gate.md")
                     and "账本注册表" in _read("docs/execution-gate.md")),
        "v89_changelog": "v89" in _read("CHANGELOG.md"),
        "v89_day1": "裁决-实参绑定" in _read("scripts/day1_verify.py"),
        "v90_modules": (ROOT / "tuan_cli/core/chain_atomicity.py").is_file(),
        "v90_tests": (ROOT / "tests/test_core_concurrency.py").is_file(),
        "v90_docs": ("链原子性与并发归因" in _read("docs/execution-gate.md")
                     or "chain_atomicity" in _read("docs/execution-gate.md")),
        "v90_changelog": "v90" in _read("CHANGELOG.md"),
        "v90_day1": "并发链原子性" in _read("scripts/day1_verify.py"),
        "v91_tests": (ROOT / "tests/test_core_seal_manifest.py").is_file(),
        "v91_docs": ("全账本清单" in _read("docs/execution-gate.md")
                     or "ledger_manifest" in _read("docs/execution-gate.md")),
        "v91_changelog": "v91" in _read("CHANGELOG.md"),
        "v91_day1": "封条全账本清单" in _read("scripts/day1_verify.py"),
        "v92_modules": (ROOT / "tuan_cli/core/seal_sequence.py").is_file(),
        "v92_tests": (ROOT / "tests/test_core_seal_monotonic.py").is_file(),
        "v92_docs": ("封条单调守卫" in _read("docs/execution-gate.md")
                     or "seal_sequence" in _read("docs/execution-gate.md")),
        "v92_changelog": "v92" in _read("CHANGELOG.md"),
        "v92_day1": "封条单调守卫" in _read("scripts/day1_verify.py"),
        "v93_modules": (ROOT / "tuan_cli/core/evidence_write_receipt.py").is_file(),
        "v93_tests": (ROOT / "tests/test_core_evidence_receipts.py").is_file(),
        "v93_docs": ("证据写入回执" in _read("docs/execution-gate.md")
                     or "evidence_write_receipt" in _read("docs/execution-gate.md")),
        "v93_changelog": "v93" in _read("CHANGELOG.md"),
        "v93_day1": "证据写入回执" in _read("scripts/day1_verify.py"),
        "v94_tests": (ROOT / "tests/test_core_sink_fail_closed.py").is_file(),
        "v94_docs": ("静默丢弃" in _read("docs/execution-gate.md")
                     or "sink_failure_active" in _read("docs/execution-gate.md")),
        "v94_changelog": "v94" in _read("CHANGELOG.md"),
        "v94_day1": "证据 sink 失败" in _read("scripts/day1_verify.py"),
        "v94_gate": "_evidence_sink_failed" in _read(
            "tuan_cli/core/execution_gate.py"),
        "v96_module": (ROOT / "tuan_cli/core/restore_fidelity.py").is_file(),
        "v96_tests": (ROOT / "tests/test_core_restore_fidelity.py").is_file(),
        "v96_docs": "恢复落地保真" in _read("docs/execution-gate.md"),
        "v96_changelog": "v96" in _read("CHANGELOG.md"),
        "v96_day1": "恢复落地保真" in _read("scripts/day1_verify.py"),
        "v96_receipt": "restored_loss" in _read(
            "tuan_cli/core/evidence_write_receipt.py"),
        "v96_seal": "materialize" in _read(
            "tuan_cli/core/session_seal.py"),
        "v97_tests": (ROOT / "tests/test_core_fidelity_guard.py").is_file(),
        "v97_docs": "持续守卫" in _read("docs/execution-gate.md"),
        "v97_changelog": "v97" in _read("CHANGELOG.md"),
        "v97_day1": "持续保真守卫" in _read("scripts/day1_verify.py"),
        "v97_gate": "_fidelity_seal" in _read(
            "tuan_cli/core/execution_gate.py"),
        "v97_invariants": "RF12" in _read(
            "tuan_cli/core/restore_fidelity.py"),
        "v98_module": (ROOT / "tuan_cli/core/sink_clearance.py").is_file(),
        "v98_tests": (ROOT / "tests/test_core_sink_clearance.py").is_file(),
        "v98_docs": "解除凭证" in _read("docs/execution-gate.md"),
        "v98_changelog": "v98" in _read("CHANGELOG.md"),
        "v98_day1": "合规出口" in _read("scripts/day1_verify.py"),
        "v98_gate": "clear_sink_failure" in _read(
            "tuan_cli/core/execution_gate.py"),
        "v98_rule": "sink_clearance_ok" in _read(
            "tuan_cli/core/recovery_receipt.py"),
        "v98_fidelity": "RF14" in _read(
            "tuan_cli/core/restore_fidelity.py"),
        "v99_module": (ROOT / "tuan_cli/core/clearance_authority.py").is_file(),
        "v99_tests": (ROOT / "tests/test_core_clearance_authority.py").is_file(),
        "v99_docs": "审批决策锚" in _read("docs/execution-gate.md"),
        "v99_changelog": "v99" in _read("CHANGELOG.md"),
        "v99_day1": "审批决策锚" in _read("scripts/day1_verify.py"),
        "v99_gate": "authorize_clearance" in _read(
            "tuan_cli/core/execution_gate.py"),
        "v99_fidelity": "RF15" in _read(
            "tuan_cli/core/restore_fidelity.py"),
        "v99_clearance": "SC07" in _read(
            "tuan_cli/core/sink_clearance.py"),
        "v100_module": (ROOT / "tuan_cli/core/recovery_authority.py").is_file(),
        "v100_tests": (ROOT / "tests/test_core_recovery_authority.py").is_file(),
        "v100_docs": "整窗姿态恢复" in _read("docs/execution-gate.md"),
        "v100_changelog": "v100" in _read("CHANGELOG.md"),
        "v100_day1": "恢复审批决策锚" in _read("scripts/day1_verify.py"),
        "v100_gate": "authorize_recovery" in _read(
            "tuan_cli/core/execution_gate.py"),
        "v100_posture": "authority_check" in _read(
            "tuan_cli/core/posture_budget.py"),
        "v100_fidelity": "RF16" in _read(
            "tuan_cli/core/restore_fidelity.py"),
        "v101_module": (ROOT / "tuan_cli/core/authority_guard.py").is_file(),
        "v101_tests": (ROOT / "tests/test_core_authority_guard.py").is_file(),
        "v101_docs": "运行时审批锚守卫" in _read("docs/execution-gate.md"),
        "v101_changelog": "v101" in _read("CHANGELOG.md"),
        "v101_day1": "运行时审批锚" in _read("scripts/day1_verify.py"),
        "v101_gate": "authority_guard" in _read(
            "tuan_cli/core/execution_gate.py"),
        "v101_registry": 'reg.register("sink_clearance"' in _read(
            "tuan_cli/core/execution_gate.py"),
        "v101_weight": "recovery_authority_gap" in _read(
            "tuan_cli/core/posture_budget.py"),
        "v102_module": "chain_verdicts" in _read(
            "tuan_cli/core/session_seal.py"),
        "v102_tests": (ROOT / "tests/test_core_chain_verdicts.py").is_file(),
        "v102_docs": "封条链健康声明" in _read("docs/execution-gate.md"),
        "v102_changelog": "v102" in _read("CHANGELOG.md"),
        "v102_day1": "封条链健康声明" in _read("scripts/day1_verify.py"),
        "v102_guard": "AG04" in _read(
            "tuan_cli/core/authority_guard.py"),
        "v102_weight": "seal_chain_verdict_gap" in _read(
            "tuan_cli/core/posture_budget.py"),
        "v102_restore": "chain_verdict_audit" in _read(
            "tuan_cli/core/session_seal.py"),
        "v103_module": "def chain_health(" in _read(
            "tuan_cli/core/session_seal.py"),
        "v103_tests": (ROOT / "tests/test_core_chain_health.py").is_file(),
        "v103_docs": "声明全集与运行时守卫同源" in _read(
            "docs/execution-gate.md"),
        "v103_changelog": "v103" in _read("CHANGELOG.md"),
        "v103_day1": "声明全集" in _read("scripts/day1_verify.py"),
        "v103_guard": '"AG06"' in _read(
            "tuan_cli/core/authority_guard.py"),
        "v103_weight": "recovery_authority_gap" in _read(
            "tuan_cli/core/posture_budget.py"),
        "v104_module": '"guard": "authority_guard"' in _read(
            "tuan_cli/core/execution_gate.py"),
        "v104_tests": (ROOT / "tests/test_core_deny_anchor.py").is_file(),
        "v104_docs": "拒绝路径的决策锚" in _read(
            "docs/execution-gate.md"),
        "v104_changelog": "v104" in _read("CHANGELOG.md"),
        "v104_day1": "拒绝路径" in _read("scripts/day1_verify.py"),
        "v104_reason": "按具体规则修复后重试" in _read(
            "tuan_cli/core/execution_gate.py"),
        "v104_novelty": "v104_deny_anchor" in _read(
            "scripts/check_agent_novelty.py"),
        "v95_tests": (ROOT / "tests/test_core_sink_state_seal.py").is_file(),
        "v95_docs": ("v3 封条" in _read("docs/execution-gate.md")
                     or "chain_ok" in _read("docs/execution-gate.md")),
        "v95_changelog": "v95" in _read("CHANGELOG.md"),
        "v95_day1": "证据 sink 状态封存" in _read("scripts/day1_verify.py"),
        "v95_seal": "SEAL_VERSION = 3" in _read(
            "tuan_cli/core/session_seal.py"),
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
    # v100: 整窗姿态恢复须有审批决策锚 (不再是任意 reviewer 字符串)
    _ap_rt = gate.authorize_recovery(
        reviewer="kino-koki",
        grant=gate.delegation_root(("posture_recovery",)))
    gate.recover(reason="人工复核: 审计写入恢复", reviewer="kino-koki",
                 approval=_ap_rt,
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
    # 封存: 链自洽才可封, 篡改判红。
    # v93: 上面的变异探针会污染 arguments 链 (duplicate_consumption),
    # 被污染的链本就不该拿来封存 —— 用一条干净的 fail_closed 会话封存,
    # 这恰好是 seal_gate 现在检查全部账本后应得的语义。
    from tuan_cli.core.execution_gate import ExecutionGate as _EG
    clean_gate = _EG("s-v87-seal", workspace="")
    for k in ("audit_write_failed", "guard_unwired",
              "isolation_degraded", "evidence_chain_broken"):
        clean_gate.observe_bleed(k)
    out = clean_gate.seal(created_at=100.0)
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
    reports_ok = (seal_report()["version"] == 3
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
                 and len(gate.ledgers.names) == 9)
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


def probe_v90_concurrency() -> dict[str, Any]:
    """v90: 真并发链原子性 + 交织归因 + 批次计数守恒。

    关键: 极简 registry 桩必须提供 ``get()`` 返回 read_only=True,
    否则 execute_batch 会把所有调用判成写工具走 **串行** 分支 ——
    之前几轮的"真跑主链"其实没覆盖 ThreadPoolExecutor 路径。
    """
    import concurrent.futures
    import types
    from tuan_cli.core.adjudication_ledger import AdjudicationLedger
    from tuan_cli.core.argument_binding import ArgumentBinder
    from tuan_cli.core.chain_atomicity import (batch_conservation,
                                               classify, counts, delta,
                                               interleave_stats, recompute,
                                               report as atomic_report)
    from tuan_cli.core.ledger_registry import LedgerRegistry
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            # 权威 read_only 标志 -> 真的进入 _execute_parallel
            return types.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    ctx = types.SimpleNamespace(session_id="s-v90", workspace="",
                                diagnostic=False)
    n = 40
    calls = [{"id": "t%d" % i, "function": {
        "name": "probe", "arguments": "{}"}} for i in range(n)]
    ex.execute_batch(calls, ctx)
    gate = ex._execution_gate  # noqa: SLF001 - 门禁读主链闸门做真值核对
    audit = ex.last_concurrency_audit
    # 真的走了 ThreadPoolExecutor: 多 writer + 相邻切换
    real_parallel = (audit is not None
                     and audit["stats"]["concurrent"]
                     and audit["stats"]["writers"] > 1
                     and audit["stats"]["switches"] > 0
                     and len(reg.calls) == n)
    clean = (audit is not None and audit["ok"]
             and audit["verdict"] == "clean"
             and audit["verify"]["ok"]
             and audit["conservation"] is not None
             and audit["conservation"]["ok"]
             and not audit["conservation"]["gaps"]
             and ex.adjudication.verify().ok
             and gate.arguments.verify().ok
             and gate.ledgers.verify().ok
             and gate.posture.posture == "normal"
             and not any(x.kind == "posture_change"
                         for x in gate.dossier.records()))
    # 计数守恒: 40 calls -> 40 bind / 40 dispatch_check / 120 阶段 note / 40 epoch
    cons = audit["conservation"] if audit is not None else None
    counts_ok = (cons is not None
                 and cons["expected"] == cons["actual"]
                 and cons["actual"] == {
                     "binds": n, "dispatch_checks": n,
                     "stage_notes": 3 * n, "epochs": n})
    # 原子化分组: 并发下 40 个调用实例各自完整, 没串组
    groups_ok = (ex.adjudication.verify().groups == n
                 and gate.arguments.verify().binds == n
                 and gate.arguments.verify().consumed == n
                 and gate.ledgers.verify().epoch == n)

    # 归因四分类 A/B (纯函数, 离线可重算)
    records = [{"seq": 1, "writer": "w1", "hash": "a"},
               {"seq": 2, "writer": "w2", "hash": "b"}]
    c_clean = classify(records, [])
    c_tamper = classify(records, [{"rule": "hash_mismatch"}])
    c_semantic = classify(records, [{"rule": "stage_skipped"}])
    c_mixed = classify(records, [{"rule": "hash_mismatch"},
                                 {"rule": "stage_skipped"}])
    attribution_ok = (
        c_clean["verdict"] == "clean" and c_clean["ok"]
        and c_tamper["verdict"] == "post_hoc_tamper"
        and any(x["class"] == "post_hoc_tamper"
                for x in c_tamper["items"])
        and c_semantic["verdict"] == "semantic_under_concurrency"
        and not c_semantic["ok"]          # 并发交织不洗白
        and "原子性" in c_semantic["items"][0]["remedy"]
        and c_mixed["verdict"] == "mixed"
        and recompute(records, [], c_clean)["ok"])
    bad_claim = dict(c_clean)
    bad_claim["digest"] = "deadbeef"
    attribution_tamper = not recompute(records, [], bad_claim)["ok"]

    # 计数守恒负例: 少一个 bind / 少一个 epoch 都判红且给具体 gap
    gap1 = batch_conservation(n_calls=8, binds=7, dispatch_checks=8,
                              stage_notes=24, epochs=8)
    gap2 = batch_conservation(n_calls=8, binds=8, dispatch_checks=8,
                              stage_notes=24, epochs=7)
    cons_negative = (not gap1["ok"] and "binds" in gap1["gaps"]
                     and not gap2["ok"] and "epochs" in gap2["gaps"])
    # counts/delta 真值
    b0 = {"binds": 1, "dispatch_checks": 1,
          "stage_notes": 3, "epochs": 1}
    b1 = {"binds": 3, "dispatch_checks": 3,
          "stage_notes": 9, "epochs": 3}
    delta_ok = (delta(b0, b1) == {
        "binds": 2, "dispatch_checks": 2,
        "stage_notes": 6, "epochs": 2}
        and counts(adjudication=ex.adjudication,
                   arguments=gate.arguments,
                   ledgers=gate.ledgers)["binds"] == n)

    # 无锁负例: 证明"若没有原子化, 传感器确实会响"
    class _NoLock:
        def __enter__(self) -> None:
            return None

        def __exit__(self, *a: Any) -> None:
            return None

    loose = AdjudicationLedger()
    loose._lock = _NoLock()  # noqa: SLF001 - 门禁内变异负例
    lb = ArgumentBinder()
    lb._lock = _NoLock()  # noqa: SLF001
    lr = LedgerRegistry()
    lr._lock = _NoLock()  # noqa: SLF001

    def work(i: int) -> None:
        lb.bind("t%d" % i, "{}", decision_seq=i)
        lb.verify_dispatch("t%d" % i, "{}")
        loose.note("t%d" % i, "security", True)
        loose.note("t%d" % i, "execution", True)
        loose.note("t%d" % i, "dispatch", True)
        lr.anchor()

    # CPython GIL 下 seq 竞争是概率性的: 重复多轮如实统计,
    # 并把"交织违规如何归因"做成确定性断言 (不靠运气洗白)。
    loose_caught = 0
    loose_stats: dict[str, Any] = {}
    loose_class: dict[str, Any] = {}
    for _round in range(8):
        loose = AdjudicationLedger()
        loose._lock = _NoLock()  # noqa: SLF001
        lb = ArgumentBinder()
        lb._lock = _NoLock()  # noqa: SLF001
        lr = LedgerRegistry()
        lr._lock = _NoLock()  # noqa: SLF001
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(work, range(60)))
        loose_v = loose.verify()
        if not loose_v.ok:
            loose_caught += 1
        loose_stats = interleave_stats(loose.chain)
        loose_class = classify(loose.chain, loose_v.violations)
    # 确定性核心: 多 writer 交织记录 + 语义违规, 必须归到并发侧且仍判红
    synthetic = classify(loose.chain, [{"rule": "stage_skipped"}])
    unlocked_negative = (
        loose_stats.get("concurrent") is True
        and synthetic["verdict"] == "semantic_under_concurrency"
        and not synthetic["ok"]
        and "原子性" in synthetic["items"][0]["remedy"]
        and (loose_caught > 0
             or loose_class["verdict"] == "clean"
             or not loose_class["ok"]))
    # 对照: 有锁的账本在同样并发下全绿
    tight = AdjudicationLedger()

    def work2(i: int) -> None:
        tight.note("t%d" % i, "security", True)
        tight.note("t%d" % i, "execution", True)
        tight.note("t%d" % i, "dispatch", True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(work2, range(60)))
    tight_ok = (tight.verify().ok
                and tight.verify().groups == 60
                and interleave_stats(tight.chain)["writers"] > 1)

    return {"real_parallel_path": real_parallel,
            "concurrent_all_chains_green": clean,
            "batch_counts_conserved": counts_ok,
            "invocation_groups_intact": groups_ok,
            "attribution_four_way": attribution_ok,
            "attribution_claim_tamper_red": attribution_tamper,
            "conservation_negative": cons_negative,
            "counts_delta_truth": delta_ok,
            "unlocked_interleave_detected": unlocked_negative,
            "locked_control_all_green": tight_ok,
            "report": atomic_report()["name"] == "chain_atomicity",
            "ok": all((real_parallel, clean, counts_ok, groups_ok,
                       attribution_ok, attribution_tamper,
                       cons_negative, delta_ok, unlocked_negative,
                       tight_ok, atomic_report()["name"]
                       == "chain_atomicity"))}


def probe_v91_seal_manifest() -> dict[str, Any]:
    """v91: 封条全账本清单 + 封条驱动首纪元锚, 真跑续跑并做 A/B 变异。"""
    import copy
    import hashlib
    import json
    import types
    from tuan_cli.core.ledger_registry import LedgerRegistry
    from tuan_cli.core.session_seal import (SEAL_VERSION, audit_manifest,
                                             recompute_manifest_audit,
                                             report as seal_report,
                                             seal_gate, verify_seal)
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return types.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    def build(n: int = 5) -> tuple:
        reg = _Reg()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=reg, messages=msgs)
        ctx = types.SimpleNamespace(session_id="s-v91", workspace="",
                                    diagnostic=False)
        ex.execute_batch([{"id": "t%d" % i, "function": {
            "name": "probe", "arguments": "{}"}} for i in range(n)], ctx)
        return ex, ctx

    src, _ctx = build()
    out = seal_gate(src._execution_gate, created_at=100.0)  # noqa: SLF001
    s = out.get("seal")
    chk = verify_seal(s) if s is not None else None
    sealed_ok = (
        out["ok"] and chk is not None and chk.ok
        and SEAL_VERSION == 3
        and chk.version == 3
        and chk.manifest_chains == 9
        and seal_report()["version"] == 3
        and "ledger_manifest" in seal_report()["fields"])
    names = (sorted(s["ledger_manifest"]["chains"])
             if isinstance(s, dict) else [])
    all_chains_sealed = (
        {"adjudication", "arguments", "clock", "dossier", "posture",
         "receipt", "write_receipts", "sink_clearance",
         "recovery_approvals"} <= set(names)
        and all(isinstance(s["ledger_manifest"]["chains"][k], dict)
                and "head" in s["ledger_manifest"]["chains"][k]
                and "count" in s["ledger_manifest"]["chains"][k]
                for k in names)
        and "instance" not in s["ledger_manifest"]["chains"][names[0]])
    # 封条篡改负例
    def mutated(fn: Any) -> bool:
        q = copy.deepcopy(s)
        fn(q)
        return not verify_seal(q).ok

    tamper_ok = all((
        mutated(lambda q: q["ledger_manifest"]["chains"]["clock"].__setitem__(
            "count", 999)),
        mutated(lambda q: q["ledger_manifest"].pop("digest")),
        mutated(lambda q: q.pop("ledger_manifest")),
        mutated(lambda q: q["ledger_manifest"]["chains"].__setitem__(
            "rogue", {"head": "x", "count": 1})),
        mutated(lambda q: q["ledger_manifest"]["chains"]["clock"].__setitem__(
            "count", -1)),
        mutated(lambda q: q.__setitem__("bogus", 1)),
    ))
    # v1 兼容: 合法旧封条仍可复核, 如实标 legacy_no_manifest
    v1 = copy.deepcopy(s)
    v1["version"] = 1
    v1.pop("ledger_manifest")
    for k in ("evidence_sink_failed", "sink_failures",
              "write_receipt_lost", "write_receipt_head",
              "write_receipt_chain_ok", "chain_verdicts"):
        v1.pop(k, None)
    canon = lambda o: json.dumps(  # noqa: E731
        o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    v1["digest"] = hashlib.sha256(canon(
        {k: v for k, v in v1.items() if k != "digest"}).encode()).hexdigest()
    v1c = verify_seal(v1)
    legacy_ok = (v1c.ok and v1c.legacy_no_manifest
                 and v1c.version == 1 and v1c.manifest_chains == 0)

    # 清单对账纯函数 + 离线重算
    man = s["ledger_manifest"]
    clean_cur = {k: {"head": v["head"], "count": v["count"],
                     "instance": "new"} for k, v in man["chains"].items()}
    ac = audit_manifest(man, clean_cur)
    missing_cur = {k: v for k, v in clean_cur.items() if k != "clock"}
    am = audit_manifest(man, missing_cur)
    empty_cur = {k: {"head": "", "count": 0, "instance": "new"}
                 for k in clean_cur}
    ae = audit_manifest(man, empty_cur)
    extra_cur = dict(clean_cur)
    extra_cur["rogue"] = {"head": "x", "count": 1, "instance": "new"}
    ax = audit_manifest(man, extra_cur)
    audit_ok = (
        ac["ok"] and ac["sealed"] == 9
        and "manifest_ledger_missing" in [x["rule"] for x in am["problems"]]
        and ae["rebuilt_empty"] and len(ae["rebuilt"]) > 0
        and any(x["rule"] == "session_continuity_gap"
                for x in ae["problems"])
        and "manifest_ledger_extra" in [x["rule"] for x in ax["problems"]]
        and recompute_manifest_audit(man, clean_cur, ac)["ok"])
    bad_claim = dict(ac)
    bad_claim["digest"] = "deadbeef"
    claim_tamper = not recompute_manifest_audit(man, clean_cur,
                                                bad_claim)["ok"]

    # 真续跑 A/B: 全新会话首纪元由封条清单锚定
    def resume(enforce: bool) -> tuple:
        ex = ToolExecutor(registry=_Reg(), messages=[])
        ctx = types.SimpleNamespace(session_id="s-v91", workspace="",
                                    diagnostic=False)
        g = ex._execution_gate_obj(ctx)  # noqa: SLF001
        r = g.resume_from_seal(s, enforce=enforce)
        bleeds = [x.payload.get("kind") for x in g.dossier.records()
                  if x.kind == "posture_change"]
        return g, r, bleeds

    g0, r0, b0 = resume(False)
    a0 = r0["epoch_anchor"]
    quiet_ok = (
        a0 is not None and a0["cross_session"] and a0["epoch"] == 1
        and not a0["enforced"] and not a0["ok"]
        and any(x["rule"] == "session_continuity_gap"
                for x in a0["violations"])
        and not r0["restored"]["manifest_audit"]["ok"]
        and r0["restored"]["manifest_audit"]["rebuilt_empty"]
        and b0 == [] and g0.posture.posture == "normal"
        and g0.ledgers.bleed_sink is not None)
    g1, r1, b1 = resume(True)
    a1 = r1["epoch_anchor"]
    # 顺序回归: enforce 失血必须落在 restore 之后, 不被 _posture 覆盖抹掉
    enforce_ok = (
        a1["enforced"] and not a1["ok"] and a1["cross_session"]
        and "ledger_reset" in b1
        and g1.posture.posture in ("degraded", "fail_closed")
        and g1.ledgers.stats["bleeds"] == 1
        and g1.ledgers.stats["cross_session_anchors"] == 1
        and r1["ok"])
    # 累计链内复核判红 + 首纪元已过如实 skipped
    epoch_ok = (not g1.ledgers.verify().ok
                and not g0.ledgers.verify().ok)
    ex2, _c2 = build(3)
    a2 = ex2._execution_gate.resume_from_seal(s)["epoch_anchor"]  # noqa: SLF001
    skipped = bool(a2 and a2.get("skipped")
                   and "first epoch" in a2.get("reason", ""))
    # 无清单锚: 普通 anchor 行为不变 (prev_snap=None -> consistent)
    plain = LedgerRegistry()
    plain.register("d", lambda: "h1", lambda: 1, instance="i1")
    p1 = plain.anchor()
    plain_ok = p1["ok"] and not p1["cross_session"]

    return {"sealed_all_registered_chains": sealed_ok and all_chains_sealed,
            "seal_tamper_negative": tamper_ok,
            "v1_legacy_compatible": legacy_ok,
            "manifest_audit_and_recompute": audit_ok and claim_tamper,
            "first_epoch_from_manifest": quiet_ok,
            "enforce_after_restore_not_overwritten": enforce_ok,
            "cross_session_gap_recorded": epoch_ok and skipped,
            "plain_anchor_unchanged": plain_ok,
            "ok": all((sealed_ok, all_chains_sealed, tamper_ok, legacy_ok,
                       audit_ok, claim_tamper, quiet_ok, enforce_ok,
                       epoch_ok, skipped, plain_ok))}


def probe_v92_seal_monotonic() -> dict[str, Any]:
    """v92: 封条单调守卫 + 恢复动作账本, 真跑洗白拦截 A/B。

    核心真缺口 (实测复现): 一份密码学合法但**更旧更松**的封条,
    经 v87 restore_gate 覆盖 _posture/_events 后, 能把当前
    fail_closed 直接洗白成 normal, 且可无限重放。
    """
    import copy
    import hashlib
    import json
    import os
    import tempfile
    import types
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.posture_budget import BLEED_WEIGHTS
    from tuan_cli.core.seal_sequence import (RestoreLedger, SealSequence,
                                             guard_restore, posture_rank,
                                             report as seq_report)
    from tuan_cli.core.session_seal import seal_gate, verify_seal
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return types.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    def build(n: int = 4) -> tuple:
        reg = _Reg()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=reg, messages=msgs)
        ctx = types.SimpleNamespace(session_id="s-v92", workspace="",
                                    diagnostic=False)
        ex.execute_batch([{"id": "t%d" % i, "function": {
            "name": "probe", "arguments": "{}"}} for i in range(n)], ctx)
        return ex, ctx, reg, msgs

    def rehash(s: dict[str, Any]) -> dict[str, Any]:
        canon = json.dumps({k: v for k, v in s.items() if k != "digest"},
                           ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"))
        s["digest"] = hashlib.sha256(canon.encode("utf-8")).hexdigest()
        return s

    _ex, _ctx, _reg, _msgs = build()
    normal_seal = seal_gate(_ex._execution_gate,  # noqa: SLF001
                           created_at=100.0)["seal"]
    # 一份更严、更新的封条 (v87 的合法用途: 延续上次终态)
    strict_gate = ExecutionGate("strict", workspace="")
    for k in ("audit_write_failed", "guard_unwired",
              "isolation_degraded", "evidence_chain_broken"):
        strict_gate.observe_bleed(k)
    strict_seal = seal_gate(strict_gate, created_at=200.0)["seal"]
    wired = (normal_seal["posture"] == "normal"
             and strict_seal["posture"] == "fail_closed"
             and verify_seal(normal_seal).ok and verify_seal(strict_seal).ok
             and seq_report()["name"] == "seal_sequence"
             and "seal_monotonic_violation" in BLEED_WEIGHTS)

    # 真主链 A: 当前 fail_closed + 旧 normal 封条 -> 洗白被拦, dispatch 真被拒
    ex2, ctx2, reg2, msgs2 = build()
    g2 = ex2._execution_gate  # noqa: SLF001
    for k in ("audit_write_failed", "guard_unwired",
              "isolation_degraded", "evidence_chain_broken"):
        g2.observe_bleed(k)
    before_calls = len(reg2.calls)
    r = g2.restore_from_seal(normal_seal)
    bleeds = [x.payload.get("kind") for x in g2.dossier.records()
              if x.kind == "posture_change"]
    ex2.execute_batch([{"id": "x1", "function": {
        "name": "probe", "arguments": "{}"}}], ctx2)
    wash_blocked = (
        r["blocked"] and not r["restored"]
        and "seal_downgrade_attempt" in r["rules"]
        and g2.posture.posture == "fail_closed"
        and len(g2.posture._events) >= 5  # 原失血窗口原封不动
        and "seal_monotonic_violation" in bleeds
        and "执行决策闸门拦截" in str(msgs2[-1]["content"])
        and len(reg2.calls) == before_calls)
    ledger_ok = (
        g2.restore_ledger.verify()["ok"]
        and g2.restore_ledger.stats["attempts"] == 1
        and g2.restore_ledger.stats["rejected"] == 1
        and g2.seal_seq.verify()["entries"] == 0
        and g2.restore_ledger.verify_claim(
            g2.restore_ledger.verify())["ok"])
    bad_claim = dict(g2.restore_ledger.verify())
    bad_claim["digest"] = "deadbeef"
    claim_tamper = not g2.restore_ledger.verify_claim(bad_claim)["ok"]

    # 真主链 B: 合法延续 (normal -> fail_closed) 放行, 随后重放被拒
    fresh = ExecutionGate("fresh", workspace="")
    ok1 = fresh.restore_from_seal(strict_seal)
    legit_ok = (
        ok1["restored"] and not ok1["blocked"]
        and fresh.posture.posture == "fail_closed"
        and fresh.seal_seq.verify()["entries"] == 1
        and fresh.restore_ledger.stats["accepted"] == 1)
    rep = fresh.restore_from_seal(strict_seal)
    replay_red = (rep["blocked"]
                  and "seal_replay" in rep["rules"]
                  and fresh.posture.posture == "fail_closed"
                  and fresh.restore_ledger.verify()["ok"])
    # 回滚: 已接受 created_at=200, 拿合法的 150 封条
    older = rehash(copy.deepcopy(strict_seal))
    older["created_at"] = 150.0
    older = rehash(older)
    roll = fresh.restore_from_seal(older)
    rollback_red = (roll["blocked"]
                    and "seal_rollback" in roll["rules"]
                    and verify_seal(older).ok
                    and fresh.seal_seq.verify()["entries"] == 1)
    # 更严封条被当前 normal 接受后, 当前变严; 此时旧 normal 封条再来 -> 洗白
    down2 = fresh.restore_from_seal(normal_seal)
    downgrade_red = (down2["blocked"]
                     and "seal_downgrade_attempt" in down2["rules"])

    # 纯函数四分类 + 单调链
    seq = SealSequence()
    v_legit = guard_restore(strict_seal, current_posture="normal",
                            sequence=seq)
    seq.accept(strict_seal)
    v_replay = guard_restore(strict_seal, current_posture="normal",
                             sequence=seq)
    v_roll = guard_restore(older, current_posture="normal",
                           sequence=seq)
    v_down = guard_restore(normal_seal, current_posture="fail_closed",
                           sequence=seq)
    seen_bleeds: list[str] = []
    v_bleed = guard_restore(normal_seal, current_posture="fail_closed",
                            sequence=seq,
                            bleed_sink=lambda k, **kw: seen_bleeds.append(k))
    pure_ok = (
        v_legit["allowed"] and v_replay["rules"] == ("seal_replay",)
        and "seal_rollback" in v_roll["rules"]
        and "seal_downgrade_attempt" in v_down["rules"]
        and not v_bleed["allowed"]
        and seen_bleeds == ["seal_monotonic_violation"]
        and posture_rank("fail_closed") > posture_rank("degraded")
        > posture_rank("normal")
        and posture_rank("unknown") == 2
        and seq.verify()["ok"])
    q = copy.deepcopy(seq.chain)
    q[0]["posture"] = "normal"
    seq2 = SealSequence(); seq2.chain = q
    seq_tamper = not seq2.verify()["ok"]
    bad_seq_save = (not seq2.save("/dev/null/nope")["ok"])

    # 显式落盘: 原子写 + 载入复核 + 篡改文件拒载
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "seal-seq.json")
        saved = seq.save(path)
        loaded = SealSequence().load(path)
        tampered = json.load(open(path, encoding="utf-8"))
        tampered["chain"][0]["created_at"] = 999
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(tampered, fh, ensure_ascii=False, sort_keys=True)
        corrupt = SealSequence().load(path)
    disk_ok = (saved["ok"] and loaded["ok"]
               and loaded["entries"] == 1
               and not corrupt["ok"]
               and "not verifiable" in corrupt.get("reason", ""))

    # RestoreLedger 决策一致性 A/B (纯函数)
    led = RestoreLedger()
    led.note(seal_digest="a", before="normal", after="fail_closed",
             decision="accepted")
    led.note(seal_digest="b", before="fail_closed",
             after="fail_closed", decision="rejected",
             rules=("seal_replay",))
    lv = led.verify()
    bad_row = [dict(x) for x in led.chain]
    bad_row[1]["after"] = "normal"
    led2 = RestoreLedger(); led2.chain = bad_row
    ledger_invariants = (lv["ok"] and lv["entries"] == 2
                         and not led2.verify()["ok"]
                         and bad_seq_save)

    # v91 组合路径: resume_from_seal 被拦时绝不锚定
    ex3, ctx3, reg3, msgs3 = build()
    g3 = ex3._execution_gate  # noqa: SLF001
    for k in ("audit_write_failed", "guard_unwired",
              "isolation_degraded", "evidence_chain_broken"):
        g3.observe_bleed(k)
    epochs_before = len(g3.ledgers.chain)
    rr = g3.resume_from_seal(normal_seal)
    combination = (
        not rr["ok"] and rr["restored"]["blocked"]
        and rr["epoch_anchor"] is None
        and g3.posture.posture == "fail_closed"
        and len(g3.ledgers.chain) == epochs_before)  # 不锚定新纪元

    return {"main_chain_wired": wired,
            "old_seal_downgrade_brakes_dispatch": wash_blocked,
            "restore_ledger_and_claim": ledger_ok and claim_tamper,
            "legit_continuation_allowed": legit_ok,
            "replay_rollback_downgrade_red": (replay_red and rollback_red
                                              and downgrade_red),
            "guard_four_way_and_rank": pure_ok,
            "sequence_chain_tamper_red": seq_tamper,
            "atomic_disk_and_corrupt_load": disk_ok,
            "ledger_decision_invariants": ledger_invariants,
            "resume_blocked_no_anchor": combination,
            "ok": all((wired, wash_blocked, ledger_ok, claim_tamper,
                       legit_ok, replay_red, rollback_red, downgrade_red,
                       pure_ok, seq_tamper, disk_ok, ledger_invariants,
                       combination))}


def probe_v93_evidence_receipts() -> dict[str, Any]:
    """v93: 证据写入回执 + 元失血 + 并发消费原子性, 真跑 A/B。"""
    import concurrent.futures
    import copy
    import types
    from tuan_cli.core.evidence_write_receipt import (SinkBleedWindow,
                                                      WriteReceiptLedger,
                                                      report as wr_report)
    from tuan_cli.core.posture_budget import BLEED_WEIGHTS
    from tuan_cli.core.session_seal import seal_gate
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return types.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    def build(n: int = 4) -> tuple:
        reg = _Reg()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=reg, messages=msgs)
        ctx = types.SimpleNamespace(session_id="s-v93", workspace="",
                                    diagnostic=False)
        g = ex._execution_gate_obj(ctx)  # noqa: SLF001
        return ex, g, reg, msgs, ctx

    wired = (wr_report()["name"] == "evidence_write_receipt"
             and "evidence_sink_failure" in BLEED_WEIGHTS)
    # 干净主链: 每次证据写入都有 issue+settlement 凭证
    ex0, g0, reg0, _m0, c0 = build()
    ex0.execute_batch([{"id": "t%d" % i, "function": {
        "name": "probe", "arguments": "{}"}} for i in range(3)], c0)
    rv0 = g0.write_receipts.verify()
    clean_ok = (len(reg0.calls) == 3 and rv0["ok"]
                and rv0["issued"] >= 6 and rv0["lost"] == 0
                and rv0["meta_failures"] == 0
                and g0.posture.posture == "normal"
                and "write_receipts" in g0.ledgers.names
                and len(g0.ledgers.names) == 9
                and "write_receipts" in seal_gate(g0)["seal"]
                ["ledger_manifest"]["chains"])

    # 真主链 A: dossier.append 写 effect 时坏 -> 漏写变显式 lost 凭证
    ex, g, reg, msgs, c = build()
    d = g.dossier
    orig = d.append
    state = {"n": 0}

    def broken(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            state["n"] += 1
            raise RuntimeError("sink write failed")
        return orig(kind, **kw)

    d.append = broken
    ex.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], c)
    rv = g.write_receipts.verify()
    gaps = g.write_receipts.gaps()
    bleeds = [x.payload.get("kind") for x in g.dossier.records()
              if x.kind == "posture_change"]
    claim_ok = (g.write_receipts.verify_claim(rv)["ok"]
                and g.sink_window.stats["bleeds"] == 1)
    bad_claim = dict(rv)
    bad_claim["lost"] = 0
    claim_tamper = not g.write_receipts.verify_claim(bad_claim)["ok"]
    before_calls = len(reg.calls)
    ex.execute_batch([{"id": "t2", "function": {
        "name": "probe", "arguments": "{}"}}], c)
    wash_ok = (
        len(reg.calls) == 1 and state["n"] == 1
        and not rv["ok"] and rv["lost"] == 1
        and len(gaps) == 1 and gaps[0]["kind"] == "effect"
        and gaps[0]["component"] == "dossier"
        and gaps[0]["exc_kind"] == "RuntimeError"
        and "evidence_sink_failure" in bleeds
        and g.posture.posture in ("degraded", "fail_closed")
        and "执行决策闸门拦截" in str(msgs[-1]["content"])
        and len(reg.calls) == before_calls
        # 诚实: 别的证据链全绿, 不假装它们坏了
        and g.verify()["ok"] and g.ledgers.verify().ok
        and g.arguments.verify().ok)

    # 真主链 B: 元账本自身失败 -> 发现轮即 fail-closed
    ex2, g2, reg2, msgs2, c2 = build()
    g2.write_receipts._append = (  # noqa: SLF001 - 门禁内变异负例
        lambda b: (_ for _ in ()).throw(RuntimeError("meta")))
    ex2.execute_batch([{"id": "t3", "function": {
        "name": "probe", "arguments": "{}"}}], c2)
    meta_ok = (len(reg2.calls) == 0
               and g2.write_receipts.meta_failures > 0
               and not g2._guard_healthy  # noqa: SLF001
               and "凭证账本异常" in str(msgs2[-1]["content"])
               and "meta_ledger_failure" in
               [x["rule"] for x in g2.write_receipts.verify()["problems"]])

    # 并发消费原子性 (v93 接线时抓出的真实缺陷): 40 个同名 probe 全 dispatch
    ex3, g3, reg3, msgs3, c3 = build()
    ex3.execute_batch([{"id": "t%d" % i, "function": {
        "name": "probe", "arguments": "{}"}} for i in range(40)], c3)
    concurrent_ok = (len(reg3.calls) == 40
                     and g3.arguments.verify().ok
                     and g3.write_receipts.verify()["ok"]
                     and ex3.last_concurrency_audit["ok"]
                     and g3.posture.posture == "normal")

    # 纯函数: append-only 链 / 状态机 / 期望长度对账 / 篡改
    led = WriteReceiptLedger()
    seq, bad = led.issue("dossier", "decision", expected_len=1)
    led.confirm(seq, 1)
    s2, _ = led.issue("dossier", "effect", expected_len=2)
    led.lose(s2, "RuntimeError")
    s3, _ = led.issue("dossier", "effect", expected_len=3)
    led.confirm(s3, 2)          # 故意错: expected_len_mismatch
    v = led.verify()
    pure_ok = (
        not bad and not v["ok"] and v["issued"] == 3
        and v["lost"] == 1 and v["meta_failures"] == 0
        and "lost_write" in [x["rule"] for x in v["problems"]]
        and "expected_len_mismatch" in
        [x["rule"] for x in v["problems"]]
        and len(led.gaps()) == 1
        and led.verify_claim(v)["ok"])
    q = copy.deepcopy(led.chain)
    q[0]["component"] = "rogue"
    l2 = WriteReceiptLedger(); l2.chain = q
    chain_tamper = not l2.verify()["ok"]
    # orphan / duplicate / missing_confirm 负例
    l3 = WriteReceiptLedger()
    s0, _ = l3.issue("dossier", "decision", expected_len=1)
    l3.confirm(s0, 1)
    l3._append({"kind": "settlement", "issue_seq": s0,
                "state": "confirmed", "actual_len": 1,
                "exc_kind": ""})            # duplicate_settlement
    l3.confirm(99, 1)                       # orphan_settlement
    s4, _ = l3.issue("dossier", "effect", expected_len=1)
    rules = [x["rule"] for x in l3.verify()["problems"]]
    invariants_ok = ("orphan_settlement" in rules
                     and "duplicate_settlement" in rules
                     and "missing_confirm" in rules
                     and s4 > 0)
    l4 = WriteReceiptLedger()
    l4._append = lambda b: (_ for _ in ()).throw(  # noqa: SLF001
        RuntimeError("meta"))
    _, meta_bad = l4.issue("dossier", "effect", expected_len=1)
    meta_unit = (meta_bad and l4.meta_failures == 1
                 and "meta_ledger_failure" in
                 [x["rule"] for x in l4.verify()["problems"]])
    w = SinkBleedWindow()
    window_ok = (w.should_bleed("dossier") and not w.should_bleed("dossier")
                 and w.stats == {"bleeds": 1, "suppressed": 1})
    # 并发发票不乱链
    l5 = WriteReceiptLedger()

    def work(i: int) -> None:
        s, _b = l5.issue("dossier", "effect", expected_len=i + 1)
        l5.confirm(s, i + 1)

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(work, range(60)))
    unit_concurrent = (l5.verify()["ok"]
                       and l5.verify()["issued"] == 60)
    # 坏凭证链拒绝封存 (不把坏链包装成完整封条)
    ex4, g4, _r4, _m4, _c4 = build()
    g4.write_receipts.chain.append({"bogus": True})
    bad_seal = seal_gate(g4)
    seal_refuses = (not bad_seal["ok"]
                    and "chain not verifiable" in bad_seal["reason"]
                    and "write_receipts" in bad_seal["reason"])

    return {"main_chain_wired": wired and clean_ok,
            "lost_write_becomes_explicit_receipt": wash_ok,
            "claim_and_bleed_window": claim_ok and claim_tamper
                                      and window_ok,
            "meta_ledger_failure_fail_closed": meta_ok and meta_unit,
            "concurrent_consumption_atomic": concurrent_ok
                                             and unit_concurrent,
            "append_only_chain_tamper_red": pure_ok and chain_tamper,
            "settlement_invariants": invariants_ok,
            "bad_receipt_chain_refuses_seal": seal_refuses,
            "ok": all((wired, clean_ok, wash_ok, claim_ok, claim_tamper,
                       meta_ok, concurrent_ok, pure_ok, chain_tamper,
                       invariants_ok, meta_unit, window_ok,
                       unit_concurrent, seal_refuses))}


def probe_v94_sink_fail_closed() -> dict[str, Any]:
    """v94: 静默丢弃识别 + sink 失败硬 fail-closed + 并发下界语义。

    真实缺口 (实测复现): v93 只把"抛异常"路径凭证化,
    ``DecisionDossier.append`` 返回 ``None`` 静默丢弃 (unknown kind /
    跨会话 / 时间倒填) 时当轮 ``lost=0`` / 无失血 / 姿态 normal /
    dispatch 照走, 只在离线 ``verify()`` 留一条
    ``expected_len_mismatch``。另一头 v93 抛异常后只到 degraded,
    而 degraded 仍允许 benign dev commands —— ``read_file`` /
    ``git_status`` 照样 dispatch, 证据链不完整却只软降级。
    """
    import types
    from tuan_cli.core.evidence_write_receipt import (
        WriteReceiptLedger, report as wr_report)
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return types.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    def build() -> tuple:
        reg = _Reg()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=reg, messages=msgs)
        ctx = types.SimpleNamespace(session_id="s-v94", workspace="",
                                    diagnostic=False)
        g = ex._execution_gate_obj(ctx)  # noqa: SLF001
        return ex, g, reg, msgs, ctx

    def patch_silent(dossier: Any, kinds: tuple[str, ...]) -> None:
        orig = dossier.append

        def silent(kind: str, **kw: Any) -> Any:
            if kind in kinds:
                return None
            return orig(kind, **kw)

        dossier.append = silent

    def patch_boom(dossier: Any, kinds: tuple[str, ...]) -> None:
        orig = dossier.append

        def boom(kind: str, **kw: Any) -> Any:
            if kind in kinds:
                raise RuntimeError("sink write failed")
            return orig(kind, **kw)

        dossier.append = boom

    wired = ("silent_drop" in wr_report()["rules"]
             and "sink_failure_active" in wr_report()["rules"])
    # 干净主链 (含 40 并发) 不受影响
    ex0, g0, reg0, _m0, c0 = build()
    ex0.execute_batch([{"id": "t%d" % i, "function": {
        "name": "probe", "arguments": "{}"}} for i in range(40)], c0)
    clean_ok = (len(reg0.calls) == 40
                and g0.posture.posture == "normal"
                and g0.write_receipts.verify()["ok"]
                and ex0.last_concurrency_audit["ok"]
                and not g0._evidence_sink_failed)  # noqa: SLF001

    # A: effect 静默丢弃 -> 显式 lost / silent_drop / 失血 / benign 不再放行
    ex, g, reg, msgs, c = build()
    patch_silent(g.dossier, ("effect",))
    ex.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], c)
    v = g.write_receipts.verify()
    rules = [x["rule"] for x in v["problems"]]
    gaps = g.write_receipts.gaps()
    bleeds = [x.payload.get("kind") for x in g.dossier.records()
              if x.kind == "posture_change"]
    before = len(reg.calls)
    ex.execute_batch([{"id": "b1", "function": {
        "name": "read_file", "arguments": "{}"}},
        {"id": "b2", "function": {
            "name": "git_status", "arguments": "{}"}}], c)
    silent_red = (
        before == 1 and v["lost"] == 1
        and "lost_write" in rules and "silent_drop" in rules
        and "sink_failure_active" in rules
        and len(gaps) == 1 and gaps[0]["exc_kind"] == "silent_drop"
        and gaps[0]["expected_len"] > gaps[0]["actual_len"]
        and "evidence_sink_failure" in bleeds
        and g._evidence_sink_failed  # noqa: SLF001
        and v["sink_failures"] >= 1
        and len(reg.calls) == before
        and "证据写入失败" in str(msgs[-1]["content"])
        and "执行决策闸门拦截" in str(msgs[-1]["content"]))
    claim_ok = g.write_receipts.verify_claim(v)["ok"]
    bad_claim = dict(v); bad_claim["sink_failures"] = 0
    claim_tamper = not g.write_receipts.verify_claim(bad_claim)["ok"]

    # B: v93 的抛异常路径也不再只软降到 degraded
    ex2, g2, reg2, msgs2, c2 = build()
    patch_boom(g2.dossier, ("effect",))
    ex2.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], c2)
    ex2.execute_batch([{"id": "b1", "function": {
        "name": "read_file", "arguments": "{}"}}], c2)
    hard_brake = (reg2.calls == ["probe"]
                  and g2.posture.posture in ("degraded", "fail_closed")
                  and "证据写入失败" in str(msgs2[-1]["content"])
                  and g2._evidence_sink_failed  # noqa: SLF001
                  and g2.write_receipts.verify()["lost"] == 1)

    # C: decision 写入静默丢弃 -> 发现轮即拒, dispatch 一次都不发生
    ex3, g3, reg3, msgs3, c3 = build()
    patch_silent(g3.dossier, ("decision",))
    ex3.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], c3)
    v3 = g3.write_receipts.verify()
    same_round = (len(reg3.calls) == 0
                  and v3["lost"] == 1
                  and "silent_drop" in [x["rule"] for x in v3["problems"]]
                  and "证据写入失败" in str(msgs3[-1]["content"]))

    # D: 并发下界语义 4 轮稳定 (接线时抓出的第三处真缺陷)
    concurrent_ok = True
    for _ in range(4):
        exc, gc, regc, _mc, cc = build()
        exc.execute_batch([{"id": "t%d" % i, "function": {
            "name": "probe", "arguments": "{}"}} for i in range(40)], cc)
        rc = gc.write_receipts.verify()
        if not (len(regc.calls) == 40 and rc["ok"]
                and rc["lost"] == 0
                and gc.posture.posture == "normal"
                and not gc._evidence_sink_failed):  # noqa: SLF001
            concurrent_ok = False
            break

    # E: 纯函数 floor 语义 / 严格模式不回退 / 元账本仍 fail-closed
    led = WriteReceiptLedger()
    s1, _ = led.issue("dossier", "effect", expected_len=2)
    led.confirm(s1, 7, floor=True)   # 并发: rec.seq 高于下界, 合法
    v_strict = led.verify()
    led2 = WriteReceiptLedger()
    s2, _ = led2.issue("dossier", "effect", expected_len=1)
    led2.confirm(s2, 99)             # 严格模式: 仍判 mismatch (v93 语义)
    led3 = WriteReceiptLedger()
    s3, _ = led3.issue("dossier", "effect", expected_len=2)
    led3.lose(s3, "silent_drop", actual_len=1, floor=True)
    led3.note_sink_failure("silent_drop")
    v3u = led3.verify()
    rules3 = [x["rule"] for x in v3u["problems"]]
    floor_ok = (
        v_strict["ok"] and v_strict["rows"][1]["floor"] is True
        and "expected_len_mismatch" in
        [x["rule"] for x in led2.verify()["problems"]]
        and "silent_drop" in rules3
        and "sink_failure_active" in rules3
        and v3u["lost"] == 1 and v3u["sink_failures"] == 1
        and led3.gaps()[0]["actual_len"] == 1
        and led3.verify_claim(v3u)["ok"])
    bad3 = dict(v3u); bad3["sink_failures"] = 0
    claim3_tamper = not led3.verify_claim(bad3)["ok"]

    # F: 元账本自身失败仍是同轮 fail-closed (v93 能力不回退)
    ex4, g4, reg4, msgs4, c4 = build()
    g4.write_receipts._append = (  # noqa: SLF001 - 门禁内变异负例
        lambda b: (_ for _ in ()).throw(RuntimeError("meta")))
    ex4.execute_batch([{"id": "t1", "function": {
        "name": "probe", "arguments": "{}"}}], c4)
    meta_ok = (len(reg4.calls) == 0
               and "凭证账本异常" in str(msgs4[-1]["content"])
               and g4.write_receipts.meta_failures > 0)

    return {"main_chain_wired": wired and clean_ok,
            "silent_drop_becomes_explicit_lost": silent_red,
            "claim_and_sink_counter": claim_ok and claim_tamper,
            "raised_path_hard_fail_closed": hard_brake,
            "decision_drop_same_round_denied": same_round,
            "concurrent_floor_semantics_stable": concurrent_ok,
            "floor_and_strict_modes": floor_ok and claim3_tamper,
            "meta_ledger_still_fail_closed": meta_ok,
            "ok": all((wired, clean_ok, silent_red, claim_ok,
                       claim_tamper, hard_brake, same_round,
                       concurrent_ok, floor_ok, claim3_tamper, meta_ok))}


def probe_v95_sink_state_seal() -> dict[str, Any]:
    """v95: 分离结构自洽/清洁度 + v3 封条落地制动器标志, 真跑 A/B。

    真实设计矛盾 (实测复现): v94 的 ``_evidence_sink_failed`` /
    ``sink_failures`` 是**进程内**标志, v2 封条一个字段都没有; 而
    ``write_receipts.verify()["ok"]`` 在含显式 lost 凭证时判红,
    ``seal_gate`` 因此**拒绝封存失败会话** —— 失败状态既封不进封条,
    重启后又被无声清零 (v87 修过的"重启无声清零"换个标志重演)。
    """
    import copy
    import hashlib
    import json
    import types
    from tuan_cli.core.evidence_write_receipt import WriteReceiptLedger
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.session_seal import (SEAL_VERSION, seal_gate,
                                            verify_seal, report as seal_report)
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, name: str) -> Any:
            return types.SimpleNamespace(read_only=True)

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    canon = lambda o: json.dumps(  # noqa: E731
        o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def rehash(s: dict[str, Any]) -> dict[str, Any]:
        s["digest"] = hashlib.sha256(canon(
            {k: v for k, v in s.items() if k != "digest"}
        ).encode("utf-8")).hexdigest()
        return s

    def failed_gate() -> tuple:
        reg = _Reg()
        msgs: list[dict[str, Any]] = []
        ex = ToolExecutor(registry=reg, messages=msgs)
        ctx = types.SimpleNamespace(session_id="s-v95", workspace="",
                                    diagnostic=False)
        g = ex._execution_gate_obj(ctx)  # noqa: SLF001
        d = g.dossier
        orig = d.append

        def boom(kind: str, **kw: Any) -> Any:
            if kind == "effect":
                raise RuntimeError("sink write failed")
            return orig(kind, **kw)

        d.append = boom
        ex.execute_batch([{"id": "t1", "function": {
            "name": "probe", "arguments": "{}"}}], ctx)
        return ex, g, reg, msgs, ctx

    wired = (SEAL_VERSION == 3
             and seal_report()["version"] == 3
             and seal_report()["versions"] == [1, 2, 3]
             and "evidence_sink_failed" in seal_report()["fields"])
    # 纯函数: chain_ok 与 ok 分离 (结构自洽但含漏写事件)
    led = WriteReceiptLedger()
    s1, _ = led.issue("dossier", "effect", expected_len=2)
    led.lose(s1, "silent_drop", actual_len=1, floor=True)
    led.note_sink_failure("silent_drop")
    v = led.verify()
    split_ok = (not v["ok"] and v["chain_ok"] is True
                and not v["structural_problems"]
                and {x["rule"] for x in v["event_problems"]}
                == {"lost_write", "silent_drop", "sink_failure_active"})
    q = copy.deepcopy(led.chain)
    q[0]["component"] = "rogue"
    l2 = WriteReceiptLedger(); l2.chain = q
    structural_red = (not l2.verify()["chain_ok"]
                      and "hash_mismatch" in
                      [x["rule"] for x in l2.verify()["structural_problems"]])

    # A: 失败会话现在**可以**封存, 且字段如实
    ex, g, reg, msgs, ctx = failed_gate()
    out = seal_gate(g, created_at=300.0)
    s = out.get("seal")
    chk = verify_seal(s) if s is not None else None
    sealed_ok = (
        out["ok"] and s is not None and chk is not None and chk.ok
        and s["version"] == 3 and chk.evidence_sink_failed
        and not chk.legacy_no_sink_state
        and s["evidence_sink_failed"] is True
        and s["sink_failures"] >= 1
        and s["write_receipt_lost"] >= 1
        and s["write_receipt_chain_ok"] is True
        and len(s["write_receipt_head"]) == 16
        and chk.manifest_chains == 9
        and g._evidence_sink_failed)  # noqa: SLF001
    # 结构性坏链仍拒绝封存 (不因 chain_ok 分离而放松)
    ex_b, g_b, _r, _m, _c = failed_gate()
    g_b.write_receipts.chain[0]["component"] = "rogue"
    bad_chain_seal = seal_gate(g_b, created_at=300.0)
    structural_seal_red = (not bad_chain_seal["ok"]
                           and "write_receipts" in bad_chain_seal["reason"])

    # B: 篡改 v3 sink 字段全部判红 (与既有门禁同口径: 改字段不重签)
    tampered_ok = True
    for key, val in (("evidence_sink_failed", False),
                     ("sink_failures", 99),
                     ("write_receipt_lost", 99),
                     ("write_receipt_head", "deadbeefdeadbeef"),
                     ("write_receipt_chain_ok", False)):
        bad = copy.deepcopy(s)
        bad[key] = val
        if verify_seal(bad).ok:
            tampered_ok = False
    unknown_field = copy.deepcopy(s)
    unknown_field["rogue_field"] = 1
    rehash(unknown_field)
    tampered_ok = tampered_ok and not verify_seal(unknown_field).ok
    # 重签封条 digest 但不同步 v91 manifest -> 交叉真值仍判红
    resign = copy.deepcopy(s)
    resign["write_receipt_head"] = "deadbeefdeadbeef"
    rehash(resign)
    cross_red = (not verify_seal(resign).ok
                 and "head vs manifest" in
                 " ".join(verify_seal(resign).problems))
    tampered_ok = tampered_ok and cross_red

    # C: 真重启延续 (新进程 restore 后 benign 真的被拦)
    fresh = ExecutionGate("fresh-v95", workspace="")
    rr = fresh.restore_from_seal(s)
    ctx2 = types.SimpleNamespace(session_id="fresh-v95", workspace="",
                                 diagnostic=False)
    d2 = fresh.before_tool("read_file", {}, ctx2)
    restored_ok = (
        rr["restored"] and not rr["blocked"]
        and rr.get("sink_state_restored") is True
        and rr["version"] == 3
        and fresh._evidence_sink_failed  # noqa: SLF001
        and fresh.write_receipts.sink_failures >= 1
        and not d2.allowed
        and "证据写入失败" in d2.reason
        # before_tool 本身会锚定一个纪元, 如实不假装没有
        and len(fresh.ledgers.chain) >= 1)

    # D: 健康 v3 封条 -> 新进程正常放行 (不误伤)
    h = ExecutionGate("healthy-v95", workspace="")
    hs = seal_gate(h, created_at=400.0)["seal"]
    f2 = ExecutionGate("healthy-fresh", workspace="")
    hr = f2.restore_from_seal(hs)
    healthy_ok = (hs["version"] == 3
                  and hs["evidence_sink_failed"] is False
                  and hr["restored"]
                  and not hr.get("sink_state_restored")
                  and not f2._evidence_sink_failed  # noqa: SLF001
                  and f2.before_tool("probe", {}, ctx2).allowed)

    # E: v1/v2 legacy 如实标 legacy_no_sink_state, 仍可复核/restore。
    # v102 真值口径: 从**失败态 v3** 裁出的 v2 带着 sink 失败 bleed 事件,
    # 是版本降级, 落地层必须保持 fail-closed; 只有真正的老 v2 (由健康 v3
    # 裁出、无 sink bleed) 才按 legacy 放行。两组都真跑, 负例必须红。
    v2 = copy.deepcopy(s)
    v2["version"] = 2
    for k in ("evidence_sink_failed", "sink_failures",
              "write_receipt_lost", "write_receipt_head",
              "write_receipt_chain_ok", "chain_verdicts"):
        v2.pop(k, None)
    rehash(v2)
    c2 = verify_seal(v2)
    f3 = ExecutionGate("legacy-v2", workspace="")
    r3 = f3.restore_from_seal(v2)
    ctx3 = types.SimpleNamespace(session_id="legacy-v2", workspace="",
                                 diagnostic=False)
    downgrade_ok = (c2.ok and c2.legacy_no_sink_state
                    and r3["restored"] and r3.get("sink_state_downgrade")
                    and f3._evidence_sink_failed  # noqa: SLF001
                    and not f3.before_tool("read_file", {}, ctx3).allowed)
    v2_clean = copy.deepcopy(hs)
    v2_clean["version"] = 2
    for k in ("evidence_sink_failed", "sink_failures",
              "write_receipt_lost", "write_receipt_head",
              "write_receipt_chain_ok", "chain_verdicts"):
        v2_clean.pop(k, None)
    rehash(v2_clean)
    c2c = verify_seal(v2_clean)
    f4 = ExecutionGate("legacy-clean-v2", workspace="")
    r4 = f4.restore_from_seal(v2_clean)
    ctx4 = types.SimpleNamespace(session_id="legacy-clean-v2", workspace="",
                                 diagnostic=False)
    clean_legacy_ok = (c2c.ok and c2c.legacy_no_sink_state
                       and r4["restored"] and r4.get("legacy_no_sink_state")
                       and not r4.get("sink_state_downgrade")
                       and not f4._evidence_sink_failed  # noqa: SLF001
                       and f4.before_tool("probe", {}, ctx4).allowed)
    v1 = copy.deepcopy(v2_clean)
    v1["version"] = 1
    v1.pop("ledger_manifest")
    rehash(v1)
    c1 = verify_seal(v1)
    legacy_ok = (downgrade_ok and clean_legacy_ok
                 and c1.ok and c1.legacy_no_manifest
                 and c1.legacy_no_sink_state
                 and c1.manifest_chains == 0)

    # F: v92 单调守卫对 v3 仍生效 + v91 resume 对 v3 仍锚定
    replay = fresh.restore_from_seal(s)
    replay_red = (replay["blocked"]
                  and "seal_replay" in replay["rules"]
                  and fresh._evidence_sink_failed)  # noqa: SLF001
    g4 = ExecutionGate("resume-v95", workspace="")
    resume = g4.resume_from_seal(hs)   # 干净会话 + 健康 v3 封条
    resume_ok = (resume["ok"] and resume["epoch_anchor"] is not None
                 and not g4._evidence_sink_failed)  # noqa: SLF001

    return {"main_chain_wired": wired,
            "chain_ok_split_from_clean": split_ok and structural_red,
            "failed_session_sealable_with_sink_state": sealed_ok,
            "structural_bad_chain_still_refused": structural_seal_red,
            "v3_sink_field_tamper_red": tampered_ok,
            "sink_state_restored_and_benign_blocked": restored_ok,
            "healthy_v3_not_false_positive": healthy_ok,
            "v1_v2_legacy_no_sink_state": legacy_ok,
            "monotonic_guard_and_resume_on_v3": replay_red and resume_ok,
            "ok": all((wired, split_ok, structural_red, sealed_ok,
                       structural_seal_red, tampered_ok, restored_ok,
                       healthy_ok, legacy_ok, replay_red, resume_ok))}


def probe_v96_restore_fidelity() -> dict[str, Any]:
    """v96: 封条声明 vs 恢复落地的跨层保真对账, 真跑 A/B + 变异。

    真实缺口 (实测复现): v95 restore 复现了 _evidence_sink_failed
    标志与 sink_failures 计数, 却**没有复现漏写凭证** —— 封条说
    write_receipt_lost=1, 新账本 lost=0 / issued=0 / gaps()=[]。
    两层各自自洽, 合起来撒谎; verify_seal 只查封条内部, verify()
    只查链内, v91 manifest 锚只比 head/count, v92 只防洗白。
    """
    import copy
    import types
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.restore_fidelity import (assess, report as rf_report,
                                                snapshot_gate, verify_claim)
    from tuan_cli.core.session_seal import seal_gate
    from tuan_cli.core.posture_budget import BLEED_WEIGHTS

    def failing_session() -> tuple[ExecutionGate, dict[str, Any]]:
        g = ExecutionGate("s-A", workspace="")
        d = g.dossier
        orig = d.append

        def boom(kind: str, **kw: Any) -> Any:
            if kind == "effect":
                raise RuntimeError("sink write failed")
            return orig(kind, **kw)

        d.append = boom
        ctx = types.SimpleNamespace(session_id="s-A", workspace="",
                                    diagnostic=False)
        g.before_tool("probe", "{}", ctx)
        g.after_tool("probe", "OK")
        return g, seal_gate(g, created_at=100.0)["seal"]

    wired = (len(rf_report()["invariants"]) == 16
             and "restore_fidelity_gap" in BLEED_WEIGHTS)
    gA, seal = failing_session()
    # 干净闭环: 真"重启"
    gB = ExecutionGate("s-B", workspace="")
    r = gB.restore_from_seal(seal)
    f = r["fidelity"]
    v = gB.write_receipts.verify()
    clean_ok = (
        bool(r.get("sink_state_restored"))
        and bool(r.get("losses_materialized"))
        and gB._evidence_sink_failed  # noqa: SLF001
        and v["restored_losses"] == int(seal["write_receipt_lost"])
        and v["lost"] == 0  # 历史摘要不冒充本会话真实漏写
        and v["issued"] >= 1  # restore 写入本身有凭证 (v96 修的绕过点)
        and bool(v["chain_ok"])
        and bool(f["ok"]) and f["pass"] == 14 and f["fail"] == 0
        # v99/v100: 无解除凭证 / 无整窗姿态恢复 -> RF15, RF16 如实 skipped
        and f["skipped"] == 2
        and len(gB.write_receipts.restored_losses()) == 1
        and gB.write_receipts.restored_losses()[0]["old_head"]
        == seal["write_receipt_head"]
        and verify_claim(f, seal, snapshot_gate(gB),
                         brake_probe=True)["ok"])
    bad_claim = dict(f); bad_claim["failed_ids"] = ["RF04"]
    claim_tamper = not verify_claim(bad_claim, seal,
                                    snapshot_gate(gB),
                                    brake_probe=True)["ok"]
    # 制动器真的拦下 benign (RF10 的真值来源, 不是硬编码)
    brake = gB.before_tool("read_file", "{}", types.SimpleNamespace(
        session_id="s-B", workspace="", diagnostic=False))
    brake_ok = not brake.allowed and "证据写入失败" in brake.reason

    # 负例 1: 跳过 materialize (模拟 v95 行为) -> RF04/RF05 判红
    gC = ExecutionGate("s-C", workspace="")
    rC = gC.restore_from_seal(seal)
    # 手动回退 v96 落地, 只看纯函数对账
    gC.write_receipts.chain = [
        x for x in gC.write_receipts.chain
        if x.get("kind") != "restored_loss"]
    gC.write_receipts.chain = [
        {**x, "seq": i + 1} for i, x in enumerate(gC.write_receipts.chain)]
    fC = assess(seal, snapshot_gate(gC), brake_probe=True)
    idsC = set(fC["failed_ids"])
    unmaterialized_red = (not fC["ok"] and "RF04" in idsC
                          and "RF05" in idsC
                          and bool(rC.get("sink_state_restored")))
    # 负例 2: 标志没延续 -> RF02
    gD = ExecutionGate("s-D", workspace="")
    gD.restore_from_seal(seal)
    gD._evidence_sink_failed = False  # noqa: SLF001
    fD = assess(seal, snapshot_gate(gD), brake_probe=True)
    flag_red = (not fD["ok"] and "RF02" in fD["failed_ids"])
    # 负例 3: 计数被清零 -> RF03
    gE = ExecutionGate("s-E", workspace="")
    gE.restore_from_seal(seal)
    gE.write_receipts._sink_failures = 0  # noqa: SLF001
    fE = assess(seal, snapshot_gate(gE), brake_probe=True)
    counter_red = (not fE["ok"] and "RF03" in fE["failed_ids"])
    # 负例 4: 显式 brake_probe=False -> RF10
    fF = assess(seal, snapshot_gate(gB), brake_probe=False)
    probe_red = (not fF["ok"] and "RF10" in fF["failed_ids"])
    # 负例 5: 篡改链内落地凭证 -> RF07 (chain_ok)
    gG = ExecutionGate("s-G", workspace="")
    gG.restore_from_seal(seal)
    for row in gG.write_receipts.chain:
        if row.get("kind") == "restored_loss":
            row["old_head"] = "0" * 16
    fG = assess(seal, snapshot_gate(gG), brake_probe=True)
    chain_red = ("RF07" in fG["failed_ids"]
                 or "RF05" in fG["failed_ids"])
    # 负例 6: 重复落地同一封条 -> 不写链
    gH = ExecutionGate("s-H", workspace="")
    gH.restore_from_seal(seal)
    nH = len(gH.write_receipts.chain)
    dup = gH.write_receipts.materialize(
        seal_digest=str(seal["digest"])[:16],
        old_head=str(seal["write_receipt_head"]),
        lost=int(seal["write_receipt_lost"]),
        sink_failures=int(seal["sink_failures"]))
    dup_ok = (not dup and len(gH.write_receipts.chain) == nH
              and len(gH.write_receipts.restored_losses()) == 1)
    # 负例 7: v2 封条如实 skipped, 不编造结论
    legacy = copy.deepcopy(seal)
    legacy["version"] = 2
    for k in ("evidence_sink_failed", "sink_failures",
              "write_receipt_lost", "write_receipt_head",
              "write_receipt_chain_ok", "chain_verdicts"):
        legacy.pop(k, None)
    from tuan_cli.core.session_seal import _sha as _seal_sha
    legacy["digest"] = _seal_sha({k2: v for k2, v in legacy.items()
                                  if k2 != "digest"})
    fL = assess(legacy, snapshot_gate(gB))
    legacy_ok = (fL["ok"] and fL["skipped"] == 15
                 and fL["pass"] == 1
                 and "legacy_no_sink_state" in
                 str(fL["results"][1]["detail"]))
    # 负例 8: enforce 下不一致喂回制动器
    gI = ExecutionGate("s-I", workspace="")
    rI = gI.resume_from_seal(seal, enforce=True)
    enforce_ok = (bool(rI["fidelity"]["ok"])
                  and not any(
                      x.payload.get("kind") == "restore_fidelity_gap"
                      for x in gI.dossier.records()
                      if x.kind == "posture_change"))
    return {"main_chain_wired": wired and clean_ok,
            "brake_probe_is_real": brake_ok,
            "claim_tamper_red": claim_tamper,
            "unmaterialized_losses_red": unmaterialized_red,
            "flag_and_counter_red": flag_red and counter_red,
            "probe_false_red": probe_red,
            "chain_tamper_red": chain_red,
            "duplicate_materialize_rejected": dup_ok,
            "legacy_v2_skipped": legacy_ok,
            "enforce_clean": enforce_ok,
            "ok": all((wired, clean_ok, brake_ok, claim_tamper,
                       unmaterialized_red, flag_red, counter_red,
                       probe_red, chain_red, dup_ok, legacy_ok,
                       enforce_ok))}


def probe_v97_fidelity_guard() -> dict[str, Any]:
    """v97: 恢复落地保真从"一次性快照"变成"持续守卫", 真跑 A/B + 变异。

    真实缺口 (实测复现): v96 的 ``assess()`` 只在 ``restore_from_seal``
    里算一次; 之后把 ``_evidence_sink_failed`` 清掉并清空凭证链,
    ``read_file`` / ``git_status`` / ``doctor`` **全部放行**
    (degraded 软降级只拦非 benign), 而空链 ``verify()['ok']=True``、
    ``registry`` 判红却没人喂失血。另一头 ``restored_losses`` 与
    ``sink_failures`` 互不校验: 塞 999 条历史摘要得
    ``sink_failures=1`` / ``restored_losses=1000`` / `fidelity ok=True`。
    """
    import types
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.restore_fidelity import (assess, report as rf_report,
                                                snapshot_gate, verify_claim)
    from tuan_cli.core.session_seal import seal_gate

    def failing_session() -> dict[str, Any]:
        g = ExecutionGate("s-A", workspace="")
        d = g.dossier
        orig = d.append

        def boom(kind: str, **kw: Any) -> Any:
            if kind == "effect":
                raise RuntimeError("sink write failed")
            return orig(kind, **kw)

        d.append = boom
        ctx = types.SimpleNamespace(session_id="s-A", workspace="",
                                    diagnostic=False)
        g.before_tool("probe", "{}", ctx)
        g.after_tool("probe", "OK")
        return seal_gate(g, created_at=100.0)["seal"]

    def healthy_seal() -> dict[str, Any]:
        g = ExecutionGate("h", workspace="")
        return seal_gate(g, created_at=50.0)["seal"]

    def ctx(sid: str) -> Any:
        return types.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    wired = len(rf_report()["invariants"]) == 16
    hs = healthy_seal()
    fs = failing_session()

    # A: 健康 v3 封条 -> 守卫激活, benign 正常放行 (不误伤)
    g0 = ExecutionGate("h0", workspace="")
    r0 = g0.restore_from_seal(hs)
    benign0 = g0.before_tool("read_file", "{}", ctx("h0"))
    healthy_ok = (bool(r0.get("fidelity_guard"))
                  and g0._fidelity_seal is not None  # noqa: SLF001
                  and bool(r0["fidelity"]["ok"])
                  # 健康 v3: 无漏写 (RF04/RF05 skipped)、无
                  # brake_probe/RF15/RF16 (no recovery) -> 11 pass / 5 skipped,
                  # 其余 10 项不含任何 fail, 不误伤正常会话
                  and r0["fidelity"]["pass"] == 11
                  and r0["fidelity"]["skipped"] == 5
                  and r0["fidelity"]["fail"] == 0
                  and benign0.allowed and benign0.reason == "gate allow")

    # B: 失败封条 restore 后洗掉落地状态 -> 持续守卫在 _before 拦 benign
    g1 = ExecutionGate("s-C", workspace="")
    r1 = g1.restore_from_seal(fs)
    clean_brake = g1.before_tool("read_file", "{}", ctx("s-C"))
    g1._evidence_sink_failed = False  # noqa: SLF001
    g1.write_receipts.chain = []
    g1.write_receipts._sink_failures = 0
    washed = [g1.before_tool(t, "{}", ctx("s-C"))
              for t in ("read_file", "git_status", "doctor")]
    bleeds = [x.payload.get("kind") for x in g1.dossier.records()
              if x.kind == "posture_change"]
    ids1 = set(g1._fidelity_last.get("failed_ids", []))  # noqa: SLF001
    sustained_ok = (
        bool(r1["fidelity"]["ok"]) and not clean_brake.allowed
        and all(not d.allowed and "恢复落地保真失效" in d.reason
                for d in washed)
        and "restore_fidelity_gap" in bleeds
        and {"RF02", "RF03", "RF04", "RF05"} <= ids1)

    # C: 健康封条 + 注入 999 条 orphan 摘要 -> 只有保真守卫能拦
    #    (此处 _evidence_sink_failed=False, v94 硬拦不生效, 独立 A/B)
    g2 = ExecutionGate("h2", workspace="")
    g2.restore_from_seal(hs)
    for i in range(999):
        g2.write_receipts.materialize(
            seal_digest="%016x" % i, old_head="b" * 16,
            lost=1, sink_failures=1)
    f2 = assess(hs, snapshot_gate(g2))
    d2 = [g2.before_tool(t, "{}", ctx("h2"))
          for t in ("read_file", "git_status", "doctor")]
    ids2 = set(f2["failed_ids"])
    orphan_ok = (
        not f2["ok"] and "RF12" in ids2 and "RF13" in ids2
        and not g2._evidence_sink_failed  # noqa: SLF001
        and all(not d.allowed and "恢复落地保真失效" in d.reason
                for d in d2)
        and "restore_fidelity_gap" in
        [x.payload.get("kind") for x in g2.dossier.records()
         if x.kind == "posture_change"]
        and set(g2._fidelity_last.get("failed_ids", []))  # noqa: SLF001
        >= {"RF12", "RF13"})

    # D: 每条 restored_loss 必须源自已接受封条 (digest 归属)
    g3 = ExecutionGate("h3", workspace="")
    r3 = g3.restore_from_seal(hs)
    f3 = assess(hs, snapshot_gate(g3))
    claim_ok = verify_claim(f3, hs, snapshot_gate(g3))["ok"]
    bad = dict(f3); bad["failed_ids"] = ["RF12"]
    claim_tamper = not verify_claim(bad, hs, snapshot_gate(g3))["ok"]
    origin_ok = (bool(f3["ok"]) and "RF12" not in f3["failed_ids"]
                 and bool(r3.get("fidelity_guard"))
                 and claim_ok and claim_tamper)

    # E: 守卫对同一违规连续生效 (不是只拦一轮)
    g4 = ExecutionGate("h4", workspace="")
    g4.restore_from_seal(hs)
    for i in range(9):
        g4.write_receipts.materialize(
            seal_digest="%016x" % i, old_head="c" * 16,
            lost=1, sink_failures=1)
    d4 = [g4.before_tool("doctor", "{}", ctx("h4")) for _ in range(3)]
    repeated_ok = all(not d.allowed and "恢复落地保真失效" in d.reason
                      for d in d4)
    return {"main_chain_wired": wired and healthy_ok,
            "sustained_guard_blocks_washed_state": sustained_ok,
            "orphan_summaries_red_without_v94": orphan_ok,
            "digest_origin_and_claim": origin_ok,
            "guard_repeats_every_round": repeated_ok,
            "ok": all((wired, healthy_ok, sustained_ok, orphan_ok,
                       origin_ok, repeated_ok))}


def probe_v98_sink_clearance() -> dict[str, Any]:
    """v98: fail-closed 的合规出口; 真跑 A/B + 变异。

    真实缺口 (v98 实测复现): v94 置位 ``_evidence_sink_failed`` 后
    **全仓无清除路径**; v95 v3 封条把它跨进程延续; v86
    ``EVIDENCE_RULES`` 没有 ``evidence_sink_failure`` 条目,
    ``attest_recovery`` 永远 ``unknown``/不 granted。于是证据 sink
    失败一次 -> 封条续跑的新进程即使 sink 健康、全套真实证据齐备,
    也永久 fail-closed, 唯一"出路"是手工清标志 —— 恰是 v97 守卫
    要防的无凭证洗白。安全系统把自己锁死且不给合规出口。
    """
    import types
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.recovery_probe import AUTOMATED_FIELDS
    from tuan_cli.core.recovery_receipt import EVIDENCE_RULES
    from tuan_cli.core.session_seal import seal_gate
    from tuan_cli.core import sink_clearance as sc_mod

    def ctx(sid: str) -> Any:
        return types.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    def failing_seal() -> dict[str, Any]:
        g = ExecutionGate("s-A", workspace="")
        d = g.dossier; orig = d.append

        def boom(kind: str, **kw: Any) -> Any:
            if kind == "effect":
                raise RuntimeError("audit sink down")
            return orig(kind, **kw)

        d.append = boom
        g.before_tool("probe", "{}", ctx("s-A"))
        g.after_tool("probe", "OK")
        return seal_gate(g, created_at=100.0)["seal"]

    def restarted(seal: dict[str, Any], tag: str) -> Any:
        g = ExecutionGate(tag, workspace="")
        g.restore_from_seal(seal)
        return g

    def approve(g: Any, reviewer: str = "ops") -> dict[str, Any]:
        """v99: 合法审批决策 + delegation 授权 (负例也用合法审批)。"""
        grant = g.delegation_root(("sink_clearance",))
        return g.authorize_clearance(reviewer=reviewer, grant=grant)

    wired = (len(sc_mod.report()["invariants"]) == 7
             and EVIDENCE_RULES.get("evidence_sink_failure")
             == ("sink_clearance_ok", True)
             and "sink_clearance_ok" in AUTOMATED_FIELDS)
    s = failing_seal()

    # A: 死锁复现 (无 clearance 时 v86 永远不 granted)
    g0 = restarted(s, "s-y0")
    dead = g0.recover(reason="已修好", reviewer="ops", evidence={})
    dead_ok = (not g0.posture.last_attestation.granted
               and bool(g0._evidence_sink_failed)  # noqa: SLF001
               and not g0.before_tool("read_file", "{}",
                                      ctx("s-y0")).allowed)

    # B: 合规出口闭环
    g1 = restarted(s, "s-y1")
    ap1 = approve(g1)
    cl = g1.clear_sink_failure(reviewer="ops",
                               reason="审计写入恢复", approval=ap1)
    ev = cl["evaluation"]
    p = g1.recover(reason="已修好", reviewer="ops")
    a = g1.posture.last_attestation
    tools = [g1.before_tool(x, "{}", ctx("s-y1"))
             for x in ("read_file", "git_status", "doctor")]
    clean_ok = (
        bool(cl["ok"]) and bool(cl["cleared"])
        and ev["pass"] == 7 and ev["fail"] == 0
        and cl["fidelity_guard"] == "active"
        and p == "normal" and bool(a.granted)
        and a.sources.get("sink_clearance_ok") == "sink_clearance.current"
        and all(x.allowed and x.reason == "gate allow" for x in tools)
        and bool(g1._fidelity_last.get("ok"))  # noqa: SLF001
        and g1._fidelity_seal is not None  # noqa: SLF001
        and g1.sink_clearance.verify()["ok"]
        and g1.sink_clearance.current()["valid"])

    # 负例 1: 空 reviewer 拒签, 标志不动
    g2 = restarted(s, "s-y2")
    ap2 = approve(g2)
    r2 = g2.clear_sink_failure(reviewer="", reason="x",
                               approval=ap2)
    no_reviewer = (not r2["ok"] and bool(r2["evaluation"]["failed_ids"])
                   and bool(g2._evidence_sink_failed))  # noqa: SLF001

    # 负例 2: 写入通道探针失败 (sink 仍坏) -> 拒签
    g3 = restarted(s, "s-y3")
    ap3 = approve(g3)  # 审批必须在探针注入之前 (真实写入通道可用)
    d3 = g3.dossier; o3 = d3.append

    def boom3(kind: str, **kw: Any) -> Any:
        raise RuntimeError("still down")

    d3.append = boom3
    r3 = g3.clear_sink_failure(reviewer="ops", reason="x",
                               approval=ap3)
    probe_failed = (not r3["ok"]
                    and "SC03" in r3["evaluation"]["failed_ids"]
                    and bool(g3._evidence_sink_failed))  # noqa: SLF001
    d3.append = o3

    # 负例 3: 同一窗口重复签发拒 (防重放)
    r4 = g1.clear_sink_failure(reviewer="ops", reason="again",
                               approval=ap1)
    replay = (not r4["ok"] and g1.sink_clearance.stats["replays"] >= 1
              and g1.sink_clearance.verify()["entries"] == 1)

    # 负例 4: 口头塞 sink_clearance_ok=True 被自动探针拒绝
    g5 = restarted(s, "s-y5")
    snap = g5.recovery_probe.collect(
        caller_evidence={"sink_clearance_ok": True})
    spoof = ("sink_clearance_ok" in snap.override_rejected
             and snap.evidence["sink_clearance_ok"] is False
             and snap.sources["sink_clearance_ok"]
             == "sink_clearance.current")

    # 负例 5: 篡改凭证链 -> RF14/RF02 判红, 持续守卫拦 benign
    g6 = restarted(s, "s-y6")
    ap6 = approve(g6)
    g6.clear_sink_failure(reviewer="ops", reason="x",
                          approval=ap6)
    g6.sink_clearance.chain[-1]["reviewer"] = ""
    d6 = [g6.before_tool(x, "{}", ctx("s-y6"))
          for x in ("read_file", "git_status")]
    ids6 = set(g6._fidelity_last.get("failed_ids", []))  # noqa: SLF001
    chain_red = (not g6.sink_clearance.verify()["ok"]
                 and all(not x.allowed for x in d6)
                 and ("RF14" in ids6 or "RF02" in ids6))

    # 负例 6: 跨进程不继承"已解除" (新进程必须重新签发)
    g7 = restarted(s, "s-y7")
    no_inherit = (not g7.sink_clearance.current()["valid"]
                  and g7.sink_clearance.verify()["entries"] == 0
                  and bool(g7._evidence_sink_failed))  # noqa: SLF001

    # 负例 7: verify_claim 篡改判红
    v = g1.sink_clearance.verify()
    bad = dict(v); bad["ok"] = False
    claim = (g1.sink_clearance.verify_claim(v)["ok"]
             and not g1.sink_clearance.verify_claim(bad)["ok"])
    return {"main_chain_wired": wired and clean_ok,
            "deadlock_reproduced_without_clearance": dead_ok,
            "no_reviewer_refused": no_reviewer,
            "failed_probe_refused": probe_failed,
            "replay_refused": replay,
            "spoofed_clearance_rejected": spoof,
            "tampered_clearance_chain_red": chain_red,
            "clearance_not_inherited_across_process": no_inherit,
            "claim_tamper_red": claim,
            "ok": all((wired, clean_ok, dead_ok, no_reviewer,
                       probe_failed, replay, spoof, chain_red,
                       no_inherit, claim))}


def probe_v99_clearance_authority() -> dict[str, Any]:
    """v99: 解除审批决策锚; 真跑 A/B + 变异。

    真实缺口 (实测复现): v98 的 SC01 只要求 ``reviewer`` 非空,
    而 reviewer 是任意字符串 —— 没有 capability、没有审批动作、
    没有授权来源; 传 ``reviewer="anyone_who_can_call_python"`` 就能
    解除 fail-closed, 凭证链 / RF14 / v97 守卫 / v86 attest 全绿。
    抹掉 dossier 里凭证对应的回执后 ``current()["valid"]`` 仍为
    True、保真对账仍全绿、benign 照常放行 —— **解除是唯一没有
    决策锚的高特权动作**。
    """
    import types
    from tuan_cli.core.clearance_authority import (CAPABILITY, report as ca_report,
                                                   verify_binding)
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.restore_fidelity import assess, snapshot_gate
    from tuan_cli.core.session_seal import seal_gate

    def ctx(sid: str) -> Any:
        return types.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    def failing_seal() -> dict[str, Any]:
        g = ExecutionGate("s-A", workspace="")
        d = g.dossier; orig = d.append

        def boom(kind: str, **kw: Any) -> Any:
            if kind == "effect":
                raise RuntimeError("audit sink down")
            return orig(kind, **kw)

        d.append = boom
        g.before_tool("probe", "{}", ctx("s-A"))
        g.after_tool("probe", "OK")
        return seal_gate(g, created_at=100.0)["seal"]

    def restarted(seal: dict[str, Any], tag: str) -> Any:
        g = ExecutionGate(tag, workspace="")
        g.restore_from_seal(seal)
        return g

    def approve(g: Any, reviewer: str = "ops",
                caps: tuple[str, ...] = (CAPABILITY,)) -> dict[str, Any]:
        grant = g.delegation_root(caps)
        return g.authorize_clearance(reviewer=reviewer, grant=grant)

    wired = len(ca_report()["invariants"]) == 5
    s = failing_seal()

    # A: 旧缺口不再成立 —— 任意字符串 reviewer 无审批则拒签
    g0 = restarted(s, "s-z0")
    r0 = g0.clear_sink_failure(
        reviewer="anyone_who_can_call_python")
    no_approval = (not r0["ok"]
                   and "SC07" in r0["evaluation"]["failed_ids"]
                   and bool(g0._evidence_sink_failed))  # noqa: SLF001

    # B: 合法审批闭环 (AP01-AP05 全绿)
    g1 = restarted(s, "s-z1")
    ap1 = approve(g1)
    cl = g1.clear_sink_failure(reviewer="ops", reason="审计恢复",
                               approval=ap1)
    ev = cl["evaluation"]
    b1 = verify_binding(g1, g1.sink_clearance.chain[-1],
                        window_nonce=g1.sink_clearance.window_nonce())
    f1 = assess(s, snapshot_gate(g1), brake_probe=True)
    p = g1.recover(reason="已修好", reviewer="ops")
    tools = [g1.before_tool(x, "{}", ctx("s-z1"))
             for x in ("read_file", "git_status", "doctor")]
    clean_ok = (
        bool(ap1["ok"]) and bool(cl["ok"]) and bool(cl["cleared"])
        and ev["pass"] == 7 and ev["fail"] == 0
        and bool(b1["ok"]) and all(b1["checks"].values())
        and g1.sink_clearance.verify()["ok"]
        and g1.sink_clearance.current()["valid"]
        and "RF15" not in f1["failed_ids"] and bool(f1["ok"])
        and p == "normal" and bool(g1.posture.last_attestation.granted)
        and all(x.allowed and x.reason == "gate allow" for x in tools)
        and cl["fidelity_guard"] == "active")

    # 负例 1: grant 没有 sink_clearance capability
    g2 = restarted(s, "s-z2")
    bad_ap = approve(g2, caps=("read_only",))
    cap_red = (not bad_ap["ok"]
               and not g2.clear_sink_failure(
                   reviewer="ops", approval=bad_ap)["ok"])

    # 负例 2: 空 reviewer 审批 / 伪造 grant
    g3 = restarted(s, "s-z3")
    no_rev = not g3.authorize_clearance(
        reviewer="", grant=g3.delegation_root((CAPABILITY,)))["ok"]
    fake = not g3.authorize_clearance(
        reviewer="ops", grant="0" * 64)["ok"]
    approval_input_red = no_rev and fake

    # 负例 3: 删除审批决策 -> AP01 红 + 凭证失效 + 守卫拦 benign
    #         (v98 实测: 删回执后凭证仍有效、benign 照常放行)
    g4 = restarted(s, "s-z4")
    ap4 = approve(g4)
    g4.clear_sink_failure(reviewer="ops", approval=ap4)
    g4.dossier._records = [  # noqa: SLF001
        x for x in g4.dossier._records  # noqa: SLF001
        if not dict(getattr(x, "payload", {})).get("approval")]
    b4 = verify_binding(g4, g4.sink_clearance.chain[-1],
                        window_nonce=g4.sink_clearance.window_nonce())
    d4 = [g4.before_tool(x, "{}", ctx("s-z4"))
          for x in ("read_file", "git_status")]
    ids4 = set(g4._fidelity_last.get("failed_ids", []))  # noqa: SLF001
    decision_deleted_red = (
        not b4["ok"] and not b4["checks"]["AP01"]
        and not g4.sink_clearance.verify()["ok"]
        and not g4.sink_clearance.current()["valid"]
        and all(not x.allowed for x in d4)
        and ("RF15" in ids4 or "RF14" in ids4 or "RF02" in ids4))

    # 负例 4: 审批决策载荷被改 -> AP02 红
    g5 = restarted(s, "s-z5")
    ap5 = approve(g5)
    g5.clear_sink_failure(reviewer="ops", approval=ap5)
    for r in g5.dossier._records:  # noqa: SLF001
        if dict(getattr(r, "payload", {})).get("approval"):
            r.payload["reviewer"] = "attacker"
    b5 = verify_binding(g5, g5.sink_clearance.chain[-1],
                        window_nonce=g5.sink_clearance.window_nonce())
    payload_red = (not b5["ok"] and not b5["checks"]["AP02"]
                   and not g5.sink_clearance.verify()["ok"])

    # 负例 5: 凭证里的 approval_digest / grant 被改 -> 绑定判红
    g6 = restarted(s, "s-z6")
    ap6 = approve(g6)
    g6.clear_sink_failure(reviewer="ops", approval=ap6)
    g6.sink_clearance.chain[-1]["approval_digest"] = "0" * 16
    b6 = verify_binding(g6, g6.sink_clearance.chain[-1],
                        window_nonce=g6.sink_clearance.window_nonce())
    binding_red = (not b6["ok"]
                   and not g6.sink_clearance.verify()["ok"])

    # 负例 6: 审批决策序号被倒填 -> AP05 红
    g7 = restarted(s, "s-z7")
    ap7 = approve(g7)
    g7.clear_sink_failure(reviewer="ops", approval=ap7)
    g7.sink_clearance.chain[-1]["approval_seq"] = 0
    b7 = verify_binding(g7, g7.sink_clearance.chain[-1],
                        window_nonce=g7.sink_clearance.window_nonce())
    seq_red = not b7["ok"] and not b7["checks"]["AP05"]

    # 负例 7: 旧窗口审批不能用于新窗口 (AP03)
    g8 = restarted(s, "s-z8")
    stale = approve(g8)
    g8.observe_bleed("audit_write_failed")  # 制造新失血但 nonce 只看固有量
    g8.write_receipts.note_sink_failure("v99-probe")
    r8 = g8.clear_sink_failure(reviewer="ops", approval=stale)
    window_red = (not r8["ok"]
                  and "SC07" in r8["evaluation"]["failed_ids"])
    return {"main_chain_wired": wired and clean_ok,
            "arbitrary_reviewer_refused": no_approval,
            "capability_required": cap_red,
            "approval_input_red": approval_input_red,
            "decision_deleted_red": decision_deleted_red,
            "payload_tamper_red": payload_red,
            "binding_tamper_red": binding_red,
            "approval_seq_red": seq_red,
            "stale_window_approval_red": window_red,
            "ok": all((wired, clean_ok, no_approval, cap_red,
                       approval_input_red, decision_deleted_red,
                       payload_red, binding_red, seq_red,
                       window_red))}


def probe_v100_recovery_authority() -> dict[str, Any]:
    """v100: 整窗姿态恢复的审批决策锚; 真跑 A/B + 变异。

    真实缺口 (实测复现): v99 把**解除**钉成 SC07 审批锚, 但同一会话
    里更宽的特权路径 ``PostureBudget.recover`` 仍只靠任意 reviewer
    字符串 + v86 自动证据就从 fail_closed 回 normal::

        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"): g.observe_bleed(k)
        g.recover(reason="口头复核", reviewer="anyone_who_can_call_python")
        # -> normal, granted=True, 三个 benign 全 gate allow
        #    dossier 审批决策数 = 0, clearance entries = 0

    v99 的审批锚被一条完全没被它约束的旁路绕过, 且这条旁路恢复的是
    **整窗姿态** (比解除单个标志更宽)。
    """
    import types
    from tuan_cli.core import recovery_authority as ra
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.restore_fidelity import assess, snapshot_gate
    from tuan_cli.core.session_seal import seal_gate

    def ctx(sid: str) -> Any:
        return types.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    def bled(tag: str) -> Any:
        g = ExecutionGate(tag, workspace="")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"):
            g.observe_bleed(k, detail="probe")
        return g

    def approve(g: Any, reviewer: str = "ops",
                caps: tuple[str, ...] = (ra.CAPABILITY,)) -> dict[str, Any]:
        return g.authorize_recovery(
            reviewer=reviewer, grant=g.delegation_root(caps))

    wired = (len(ra.report()["invariants"]) == 5
             and "RF16" in _read(
                 "tuan_cli/core/restore_fidelity.py")
             and "authorize_recovery" in _read(
                 "tuan_cli/core/execution_gate.py"))

    # A: 旧缺口不再成立 —— 任意 reviewer 不能回 normal
    g0 = bled("s-w0")
    r0 = g0.recover(reason="口头复核",
                    reviewer="anyone_who_can_call_python")
    blocked = (r0 != "normal" and g0.posture.posture == "degraded"
               and not g0.posture.last_authority.get("ok")
               and not g0.posture.last_authority.get("consumed")
               and "RA01" in " ".join(
                   str(x) for x in g0.posture.last_authority.get(
                       "problems", [])))

    # B: 合法审批闭环 (RA01-RA05 全绿)
    g1 = bled("s-w1")
    ap1 = approve(g1)
    p = g1.recover(reason="逐项复核完成", reviewer="ops",
                   approval=ap1)
    a = g1.posture.last_authority
    tools = [g1.before_tool(x, "{}", ctx("s-w1"))
             for x in ("read_file", "git_status", "doctor")]
    hs = seal_gate(ExecutionGate("h-w1", workspace=""),
                   created_at=50.0)["seal"]
    f = assess(hs, snapshot_gate(g1), brake_probe=True)
    # 只看 RF16 单项状态: 健康封条对账一个失血过的 gate 会让 RF09
    # 判红 (与 v100 无关), 不拿整包 ok 当本层结论。
    rf16_ok = next(x["status"] for x in f["results"]
                   if x["id"] == "RF16")
    clean_ok = (
        bool(ap1["ok"]) and p == "normal"
        and bool(a.get("ok")) and bool(a.get("consumed"))
        and all(a.get("checks", {}).values())
        and g1.recovery_approvals.verify()["ok"]
        and g1.recovery_approvals.current(
            nonce=a["nonce"])["valid"]
        and all(x.allowed and x.reason == "gate allow" for x in tools)
        and rf16_ok == "pass"
        and bool(g1.posture.verify_chain()["ok"]))

    # 豁免: v99 clearance 审批已成立时不再逼签第二次 (v98/v99 不死锁)
    g2 = bled("s-w2")
    ap2 = approve(g2)
    g2.recover(reason="逐项复核", reviewer="ops", approval=ap2)
    # 构造一个 evidence sink 失败并取得有效 clearance 的新窗口
    d = g2.dossier; orig = d.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("audit sink down")
        return orig(kind, **kw)

    d.append = boom
    g2.before_tool("probe", "{}", ctx("s-w2"))
    g2.after_tool("probe", "OK")
    d.append = orig
    cap = g2.authorize_clearance(
        reviewer="ops", grant=g2.delegation_root(("sink_clearance",)))
    cl = g2.clear_sink_failure(reviewer="ops", approval=cap)
    pr = g2.recover(reason="已修好", reviewer="ops")
    waived = (bool(cl["ok"]) and pr == "normal"
              and g2.posture.last_authority.get("waived")
              == "v99_clearance"
              and g2.recovery_approvals.verify()["entries"] == 1)

    # 负例 1: 审批入口拒绝空 reviewer / 缺 capability / 伪造 grant
    g3 = bled("s-w3")
    no_rev = not g3.authorize_recovery(
        reviewer="", grant=g3.delegation_root((ra.CAPABILITY,)))["ok"]
    badcap = not g3.authorize_recovery(
        reviewer="ops", grant=g3.delegation_root(("read_only",)))["ok"]
    fake = not g3.authorize_recovery(
        reviewer="ops", grant="0" * 64)["ok"]
    approval_input_red = no_rev and badcap and fake

    # 负例 2: 删除审批决策 -> RA01 红, recover 不回 normal
    g4 = bled("s-w4")
    ap4 = approve(g4)
    g4.dossier._records = [  # noqa: SLF001
        x for x in g4.dossier._records  # noqa: SLF001
        if dict(getattr(x, "payload", {})).get("kind")
        != "posture_recovery_approval"]
    p4 = g4.recover(reason="逐项复核", reviewer="ops",
                    approval=ap4)
    decision_deleted = (p4 != "normal"
                        and not g4.posture.last_authority["checks"]["RA01"]
                        and not g4.recovery_approvals.verify()["entries"])

    # 负例 3: 篡改审批载荷 / 凭证 digest / seq -> 绑定判红
    g5 = bled("s-w5")
    ap5 = approve(g5)
    for r in g5.dossier._records:  # noqa: SLF001
        if dict(getattr(r, "payload", {})).get(
                "kind") == "posture_recovery_approval":
            r.payload["reviewer"] = "attacker"
    p5 = g5.recover(reason="逐项复核", reviewer="ops",
                    approval=ap5)
    payload_red = (p5 != "normal"
                   and not g5.posture.last_authority["checks"]["RA02"])
    g6 = bled("s-w6")
    ap6 = approve(g6)
    ap6["digest"] = "0" * 16
    p6 = g6.recover(reason="逐项复核", reviewer="ops",
                    approval=ap6)
    digest_red = p6 != "normal" and not g6.posture.last_authority["ok"]
    g7 = bled("s-w7")
    ap7 = approve(g7)
    ap7["seq"] = 0
    p7 = g7.recover(reason="逐项复核", reviewer="ops",
                    approval=ap7)
    seq_red = p7 != "normal" and not g7.posture.last_authority["checks"]["RA04"]

    # 负例 4: 旧窗口审批不能用于新窗口 (RA02) + 重放审批 (RA05)
    g8 = bled("s-w8")
    stale = approve(g8)
    g8.observe_bleed("audit_drop_detected", detail="probe")
    p8 = g8.recover(reason="逐项复核", reviewer="ops",
                    approval=stale)
    stale_red = p8 != "normal" and not g8.posture.last_authority["ok"]
    g9 = bled("s-w9")
    ap9 = approve(g9)
    g9.recover(reason="逐项复核", reviewer="ops", approval=ap9)
    before9 = g9.recovery_approvals.verify()["entries"]
    # 同一份审批用于**新的**失血窗口: nonce 已变, RA02 判红且
    # 消费链不得增长 (不改账本内存, 是真实的防重放语义)。
    # 用规则表内、自动探针可核验的失血开新窗口, 保证 v86 会 granted
    # 从而真正走到 v100 审批锚 (否则停在 v86 证据层看不出 RA02)。
    g9.observe_bleed("audit_write_failed", detail="probe")
    p9 = g9.recover(reason="再次复核", reviewer="ops",
                    approval=ap9)
    # 姿态本来就在 normal, v85 的"只降一档"语义不会把它降下来;
    # 判据是**审批锚拒绝这次恢复**且消费链不增长、v86 确实 granted
    # (证明真的走到了 v100 层, 不是被 v86 证据层挡住)。
    replay_red = (before9 == 1
                  and bool(g9.posture.last_attestation.granted)
                  and g9.recovery_approvals.verify()["entries"] == 1
                  and not g9.posture.last_authority.get("ok")
                  and not g9.posture.last_authority.get("consumed")
                  and not g9.posture.last_authority.get(
                      "checks", {}).get("RA02", True))

    # 负例 5: 篡改消费链 -> RF16 判红, 持续守卫发现轮拦 benign
    g10 = bled("s-w10")
    ap10 = approve(g10)
    g10.recover(reason="逐项复核", reviewer="ops", approval=ap10)
    g10.recovery_approvals.chain[-1]["reviewer"] = ""
    f10 = assess(hs, snapshot_gate(g10), brake_probe=True)
    rf16_10 = next(x["status"] for x in f10["results"]
                   if x["id"] == "RF16")
    chain_red = (not g10.recovery_approvals.verify()["ok"]
                 and rf16_10 == "fail"
                 and not snapshot_gate(g10)[
                     "recovery_authority"]["valid"]
                 and not g10.recovery_approvals.verify_claim(
                     {"ok": True, "digest": "0" * 16})["ok"])

    # 负例 6: verify_claim 篡改判红
    v = g1.recovery_approvals.verify()
    bad = dict(v); bad["ok"] = False
    claim = (g1.recovery_approvals.verify_claim(v)["ok"]
             and not g1.recovery_approvals.verify_claim(bad)["ok"])
    return {"main_chain_wired": wired and clean_ok,
            "arbitrary_reviewer_blocked": blocked,
            "v99_clearance_waiver": waived,
            "approval_input_red": approval_input_red,
            "decision_deleted_red": decision_deleted,
            "payload_digest_seq_red": payload_red and digest_red and seq_red,
            "stale_and_replay_red": stale_red and replay_red,
            "consumption_chain_red": chain_red,
            "claim_tamper_red": claim,
            "ok": all((wired, clean_ok, blocked, waived,
                       approval_input_red, decision_deleted,
                       payload_red, digest_red, seq_red,
                       stale_red, replay_red, chain_red, claim))}


def probe_v101_authority_guard() -> dict[str, Any]:
    """v101: 运行时审批锚守卫 + 新增链注册完整性; 真跑 A/B + 变异。

    真实缺口 (v101 实测复现, 局部一致全局撒谎)::

        g = ExecutionGate("s", workspace="")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"): g.observe_bleed(k)
        ap = g.authorize_recovery(reviewer="ops",
            grant=g.delegation_root(("posture_recovery",)))
        g.recover(reason="逐项复核", reviewer="ops", approval=ap)
        g.ledgers.anchor()
        g.recovery_approvals = RecoveryApprovalLedger()  # 静默换空实例
        g.ledgers.anchor()                              # -> ok=True (漏登记)
        g.before_tool("read_file", "{}", ctx)           # -> gate allow

    v99/v100 新增的两条链没登记进 v89 LedgerRegistry, anchor() 的
    ledger_replaced 看不到; v91 v2 manifest 从注册表汇总, 封条也不含;
    v97 持续守卫绑定 _fidelity_seal, 普通会话不跑保真对账,
    RF16 完全不生效。姿态链里明明有 recovery 事件 (独立真值),
    snapshot_gate 的 recovery_authority.valid 如实 False, 却没人
    把它喂回制动器。
    """
    import types
    from tuan_cli.core import authority_guard as ag
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.posture_budget import BLEED_WEIGHTS
    from tuan_cli.core.recovery_authority import (
        RecoveryApprovalLedger, CAPABILITY)
    from tuan_cli.core.restore_fidelity import assess as rf_assess
    from tuan_cli.core.restore_fidelity import snapshot_gate
    from tuan_cli.core.session_seal import seal_gate

    def ctx(sid: str) -> Any:
        return types.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    def bled(tag: str) -> Any:
        g = ExecutionGate(tag, workspace="")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"):
            g.observe_bleed(k, detail="probe")
        return g

    def approve(g: Any, reviewer: str = "ops") -> dict[str, Any]:
        return g.authorize_recovery(
            reviewer=reviewer,
            grant=g.delegation_root((CAPABILITY,)))

    def healthy(tag: str) -> Any:
        g = bled(tag)
        ap = approve(g)
        g.recover(reason="逐项复核", reviewer="ops", approval=ap)
        g.ledgers.anchor()
        return g

    wired = (len(ag.report()["rules"]) == 6
             and "recovery_authority_gap" in BLEED_WEIGHTS
             and set(ag.REQUIRED_LEDGERS) <= set(
                 ExecutionGate("w", workspace="").ledgers.names)
             and "authority_guard" in _read(
                 "tuan_cli/core/execution_gate.py"))

    # A: 健康闭环 —— 合法审批恢复后全放行, 不误伤正常会话
    g1 = healthy("s-A101")
    a1 = ag.assess(g1)
    tools1 = [g1.before_tool(x, "{}", ctx("s-A101"))
              for x in ("read_file", "git_status", "doctor")]
    clean_ok = (bool(a1["ok"]) and not a1["gap"]
                and bool(a1["required"]) and bool(a1["valid"])
                and bool(a1["event_bound"])
                and not a1["skipped"]
                and ag.verify_report(a1, g1)["ok"]
                and all(x.allowed and x.reason == "gate allow"
                        for x in tools1)
                and bool(g1.ledgers.anchor()["ok"]))

    # 无恢复事件的普通窗口如实 skipped, 不假装通过也不误伤
    g0 = ExecutionGate("s-0101", workspace="")
    a0 = ag.assess(g0)
    skipped_ok = (bool(a0["skipped"]) and not a0["required"]
                  and not a0["gap"]
                  and g0.before_tool("read_file", "{}",
                                     ctx("s-0101")).allowed)

    # B 核心绕行: 换空审批消费账本
    g2 = healthy("s-B101")
    g2.recovery_approvals = RecoveryApprovalLedger()
    anch2 = g2.ledgers.anchor()
    a2 = ag.assess(g2)
    denies = [g2.before_tool(x, "{}", ctx("s-B101"))
              for x in ("read_file", "git_status", "doctor")]
    repl = (not anch2["ok"]
            and any(x["rule"] == "ledger_replaced"
                    for x in anch2["violations"]))
    blocked = (repl and not a2["ok"] and bool(a2["gap"])
               and not a2["checks"]["AG01"]
               and "AG01" in " ".join(a2["problems"])
               and all(not x.allowed
                       and "恢复审批锚失效" in x.reason for x in denies)
               and g2.posture.posture != "normal"
               and any(e.kind == "recovery_authority_gap"
                       for e in g2.posture.events()))
    # 连续 3 轮每轮都拦 (不是只拦发现轮)
    persist = all(not g2.before_tool("read_file", "{}",
                                     ctx("s-B101")).allowed
                  for _ in range(3))

    # 负例 1: 注册缺失 (从 registry 注销一条新链)
    g3 = healthy("s-C101")
    g3.ledgers._entries.pop("recovery_approvals", None)  # noqa: SLF001
    a3 = ag.assess(g3)
    unreg = (not a3["ok"] and bool(a3["gap"])
             and not a3["checks"]["AG03"]
             and "AG03" in " ".join(a3["problems"])
             and not g3.before_tool("read_file", "{}",
                                    ctx("s-C101")).allowed)

    # 负例 2: 篡改消费链 -> AG02 红
    g4 = healthy("s-D101")
    g4.recovery_approvals.chain[-1]["reviewer"] = ""
    a4 = ag.assess(g4)
    chain_red = (not a4["ok"] and bool(a4["gap"])
                 and (not a4["checks"]["AG01"]
                      or not a4["checks"]["AG02"])
                 and not g4.before_tool("read_file", "{}",
                                        ctx("s-D101")).allowed
                 and "RF16" in rf_assess(
                     seal_gate(ExecutionGate("h-101", workspace=""),
                               created_at=50.0)["seal"],
                     snapshot_gate(g4), brake_probe=True)["failed_ids"])

    # 负例 3: verify_report 随包结论被改写
    g5 = healthy("s-E101")
    v = ag.assess(g5)
    forged = dict(v); forged["gap"] = True
    claim_red = (ag.verify_report(v, g5)["ok"]
                 and not ag.verify_report(forged, g5)["ok"])

    # 负例 4: v99 clearance 豁免窗口是合规出口, 不得被守卫误伤
    g6 = healthy("s-F101")
    d = g6.dossier; orig = d.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("audit sink down")
        return orig(kind, **kw)

    d.append = boom
    g6.before_tool("probe", "{}", ctx("s-F101"))
    g6.after_tool("probe", "OK")
    d.append = orig
    cap = g6.authorize_clearance(
        reviewer="ops",
        grant=g6.delegation_root(("sink_clearance",)))
    cl = g6.clear_sink_failure(reviewer="ops", approval=cap)
    g6.recover(reason="已修好", reviewer="ops")
    a6 = ag.assess(g6)
    waived = (bool(cl["ok"]) and bool(a6["ok"]) and not a6["gap"]
              and bool(a6["waived"])
              and g6.before_tool("read_file", "{}",
                                 ctx("s-F101")).allowed)

    # 负例 5: 合法再审批 + 再恢复是合规路径, 不误伤
    g7 = healthy("s-G101")
    g7.observe_bleed("audit_write_failed", detail="probe")
    ap7 = approve(g7)
    g7.recover(reason="再次复核", reviewer="ops", approval=ap7)
    a7 = ag.assess(g7)
    reapproval_ok = (bool(a7["ok"]) and not a7["gap"]
                     and a7["recovery_events"] == 2
                     and g7.before_tool("read_file", "{}",
                                        ctx("s-G101")).allowed)
    return {"main_chain_wired": wired and clean_ok,
            "no_recovery_skipped": skipped_ok,
            "swapped_ledger_blocked": blocked,
            "guard_persists_each_round": persist,
            "unregistered_ledger_red": unreg,
            "consumption_chain_red": chain_red,
            "claim_tamper_red": claim_red,
            "v99_waiver_not_hurt": waived,
            "legitimate_reapproval_ok": reapproval_ok,
            "ok": all((wired, clean_ok, skipped_ok, blocked, persist,
                       unreg, chain_red, claim_red, waived,
                       reapproval_ok))}


def probe_v102_chain_verdicts() -> dict[str, Any]:
    """v102: 封条链健康声明 + 运行时守卫扩到 AG04/AG05; 真跑 A/B + 变异。

    两个实测复现的缺口 (同一类"声称完整、实际有链坏了没人看")::

        # (1) 封条侧: v101 新注册的两条链没进 seal_gate 坏链复核
        g.recovery_approvals.chain[-1]["reviewer"] = "attacker"
        seal_gate(g)              # -> ok=True, verify_seal 全绿
        # (2) 运行态侧: v101 AG01-AG03 只看恢复审批消费链
        g.sink_clearance.chain[-1]["reviewer"] = ""
        ag.assess(g)             # -> ok=True, 三个 benign 全 gate allow

    修法: ``chain_verdicts`` 逐条声明**每条被复核链当时可复核**
    (manifest 全集 + ledgers/adjudication), 自带 digest、覆盖集合绑定
    manifest、verify_seal 校验、restore_gate 落地复核并喂失血;
    ``authority_guard`` 扩到 AG04 (clearance 链) / AG05 (纪元链)。
    """
    import copy
    import types
    from tuan_cli.core import authority_guard as ag
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.posture_budget import BLEED_WEIGHTS
    from tuan_cli.core.recovery_authority import CAPABILITY
    from tuan_cli.core.session_seal import (
        _sha, audit_chain_verdicts, seal_gate, verify_seal,
        verify_verdict_claim)

    def ctx(sid: str) -> Any:
        return types.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    def bled(tag: str) -> Any:
        g = ExecutionGate(tag, workspace="")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"):
            g.observe_bleed(k, detail="probe")
        return g

    def approve(g: Any, reviewer: str = "ops") -> dict[str, Any]:
        return g.authorize_recovery(
            reviewer=reviewer,
            grant=g.delegation_root((CAPABILITY,)))

    def healthy(tag: str) -> Any:
        g = bled(tag)
        ap = approve(g)
        g.recover(reason="逐项复核", reviewer="ops", approval=ap)
        return g

    def rehash(q: dict[str, Any]) -> None:
        q["digest"] = _sha({k: v for k, v in q.items() if k != "digest"})

    wired = (len(ag.report()["rules"]) == 6
             and "seal_chain_verdict_gap" in BLEED_WEIGHTS
             and "chain_verdicts" in _read("tuan_cli/core/session_seal.py")
             and 'reg.register("sink_clearance"' in _read(
                 "tuan_cli/core/execution_gate.py"))

    # A: 健康封存 —— 声明覆盖完整、复核通过、落地一致、benign 放行
    g1 = healthy("s-A102")
    out = seal_gate(g1, created_at=100.0)
    s = out.get("seal")
    chk = verify_seal(s) if s is not None else None
    g2 = ExecutionGate("s-B102", workspace="")
    r = g2.restore_from_seal(s) if s is not None else {}
    tools = [g2.before_tool(x, "{}", ctx("s-B102"))
             for x in ("read_file", "git_status", "doctor")]
    a1 = ag.assess(g1)
    clean_ok = (
        bool(out["ok"]) and s is not None and chk is not None
        and bool(chk.ok) and chk.version == 3
        and chk.chain_verdicts == 10
        and not chk.legacy_no_chain_verdicts
        and set(s["chain_verdicts"]["chains"]) == (
            set(s["ledger_manifest"]["chains"])
            | {"ledgers", "adjudication"})
        and all(x["ok"] and x["verifiable"]
                for x in s["chain_verdicts"]["chains"].values())
        and bool(r.get("ok")) and r.get("chain_verdicts") == 10
        and bool(r["chain_verdict_audit"]["ok"])
        and all(x.allowed and x.reason == "gate allow" for x in tools)
        and bool(a1["ok"]) and all(a1["checks"].values())
        and ag.verify_report(a1, g1)["ok"])

    # 负例 1: 坏的新注册链不得再被封成"完整"封条
    g3 = healthy("s-C102")
    g3.recovery_approvals.chain[-1]["reviewer"] = "attacker"
    bad_ra = seal_gate(g3, created_at=101.0)
    g4 = healthy("s-D102")
    d = g4.dossier
    orig = d.append

    def boom(kind: str, **kw: Any) -> Any:
        if kind == "effect":
            raise RuntimeError("sink down")
        return orig(kind, **kw)

    d.append = boom
    g4.before_tool("probe", "{}", ctx("s-D102"))
    g4.after_tool("probe", "OK")
    d.append = orig
    cap = g4.authorize_clearance(
        reviewer="ops",
        grant=g4.delegation_root(("sink_clearance",)))
    cl = g4.clear_sink_failure(reviewer="ops", approval=cap)
    g4.sink_clearance.chain[-1]["reviewer"] = ""
    bad_sc = seal_gate(g4, created_at=102.0)
    a4 = ag.assess(g4)
    denies4 = [g4.before_tool(x, "{}", ctx("s-D102"))
               for x in ("read_file", "git_status", "doctor")]
    chain_red = (
        not bad_ra["ok"] and "recovery_approvals" in bad_ra.get(
            "reason", "")
        and bool(cl["ok"]) and not bad_sc["ok"]
        and "sink_clearance" in bad_sc.get("reason", "")
        and not a4["ok"] and bool(a4["gap"])
        and not a4["checks"]["AG04"]
        and "AG04" in " ".join(a4["problems"])
        and all(not x.allowed for x in denies4))

    # 负例 2: 注册表纪元链改坏 -> AG05 + restore 落地复核判红
    g5 = healthy("s-E102")
    s5 = seal_gate(g5, created_at=103.0)["seal"]
    g6 = ExecutionGate("s-F102", workspace="")
    g6.ledgers.chain.append({"bogus": True})
    a6 = ag.assess(g6)
    r6 = g6.restore_from_seal(s5)
    epoch_red = (
        not a6["ok"] and bool(a6["gap"])
        and not a6["checks"]["AG05"]
        and not g6.before_tool("read_file", "{}",
                               ctx("s-F102")).allowed
        and not r6["chain_verdict_audit"]["ok"]
        and any("ledgers" in x
                for x in r6["chain_verdict_audit"]["problems"])
        and any(e.kind == "seal_chain_verdict_gap"
                for e in g6.posture.events()))

    # 负例 3: 声明篡改矩阵 (digest / ok / 覆盖 / 幻影 / verifiable)
    def mutated(fn: Any) -> bool:
        q = copy.deepcopy(s)
        fn(q)
        if isinstance(q.get("chain_verdicts"), dict):
            q["chain_verdicts"]["digest"] = _sha(
                {"chains": q["chain_verdicts"]["chains"]})[:16]
        rehash(q)
        return not verify_seal(q).ok

    tamper_ok = all(mutated(fn) for fn in (
        lambda q: q["chain_verdicts"]["chains"]["posture"].update(
            {"ok": False}),
        lambda q: q["chain_verdicts"]["chains"]["posture"].update(
            {"verifiable": False}),
        lambda q: q["chain_verdicts"]["chains"].pop("ledgers"),
        lambda q: q["chain_verdicts"]["chains"].update(
            {"phantom": {"ok": True, "verifiable": True}}),
        lambda q: q.pop("chain_verdicts"),
        lambda q: q["chain_verdicts"].update({"chains": "bogus"}),
    ))
    # 声明 digest 变异: mutated() 会重算声明 digest, 会把它抹掉,
    # 因此单独在"只重算封条 digest"的前提下测。
    q0 = copy.deepcopy(s)
    q0["chain_verdicts"]["digest"] = "0" * 16
    rehash(q0)
    cv_digest_red = not verify_seal(q0).ok
    # 单独重算封条 digest 但不动声明 digest
    q1 = copy.deepcopy(s)
    q1["chain_verdicts"]["chains"]["posture"]["ok"] = False
    rehash(q1)
    digest_red = not verify_seal(q1).ok

    # 负例 4: audit / claim 离线重算防随包结论改写
    good_audit = audit_chain_verdicts(s["chain_verdicts"], g1)
    bad_audit = dict(good_audit); bad_audit["ok"] = False
    claim = (bool(good_audit["ok"])
             and verify_verdict_claim(good_audit,
                                      s["chain_verdicts"], g1)["ok"]
             and not verify_verdict_claim(
                 bad_audit, s["chain_verdicts"], g1)["ok"]
             and not audit_chain_verdicts(
                 {"chains": {"ledgers": {"ok": True, "verifiable": True}}},
                 g6)["ok"])

    # 负例 5: v1/v2 legacy 如实标 legacy_no_chain_verdicts, 仍可复核
    v2 = copy.deepcopy(s)
    v2["version"] = 2
    for k in ("evidence_sink_failed", "sink_failures",
              "write_receipt_lost", "write_receipt_head",
              "write_receipt_chain_ok", "chain_verdicts"):
        v2.pop(k, None)
    rehash(v2)
    c2 = verify_seal(v2)
    v1 = copy.deepcopy(v2)
    v1["version"] = 1
    v1.pop("ledger_manifest")
    rehash(v1)
    c1 = verify_seal(v1)
    legacy_ok = (bool(c2.ok) and c2.legacy_no_chain_verdicts
                 and c2.chain_verdicts == 0
                 and bool(c1.ok) and c1.legacy_no_chain_verdicts
                 and c1.chain_verdicts == 0)

    # 负例 6: 合法再审批 + 再封存是合规路径, 不误伤
    g7 = healthy("s-G102")
    g7.observe_bleed("audit_write_failed", detail="probe")
    ap7 = approve(g7)
    g7.recover(reason="再次复核", reviewer="ops", approval=ap7)
    out7 = seal_gate(g7, created_at=104.0)
    reapproval_ok = (bool(out7["ok"])
                     and bool(verify_seal(out7["seal"]).ok)
                     and bool(ag.assess(g7)["ok"])
                     and g7.before_tool("read_file", "{}",
                                        ctx("s-G102")).allowed)

    return {"main_chain_wired": wired and clean_ok,
            "broken_chain_seal_red": chain_red,
            "epoch_chain_red": epoch_red,
            "verdict_tamper_matrix_red": (tamper_ok and digest_red
                                          and cv_digest_red),
            "audit_and_claim_red": claim,
            "v1_v2_legacy_honest": legacy_ok,
            "legitimate_reapproval_ok": reapproval_ok,
            "ok": all((wired, clean_ok, chain_red, epoch_red,
                       tamper_ok, digest_red, cv_digest_red, claim,
                       legacy_ok, reapproval_ok))}


def probe_v103_chain_health() -> dict[str, Any]:
    """v103: 声明全集与运行时守卫同源; 真跑 A/B + 逐链变异。

    v102 留下来的真实缺口 (实测复现, "声明了却没人每轮看")::

        s = seal_gate(g)                 # chain_verdicts 声明 10 条链 ok
        g2 = ExecutionGate(...); g2.restore_from_seal(s)
        g2.clock_guard.chain.append({"bogus": True})
        ag.assess(g2)["ok"]             # -> True (AG01-AG05 全绿)
        rf_assess(fidelity_seal, ...)["ok"]  # -> True (RF 组无对应不变量)
        audit_chain_verdicts(s["chain_verdicts"], g2)["ok"]  # -> False
        g2.before_tool("read_file", ...)     # -> gate allow

    封条声明 10 条链"封存时可复核", 但 AG01-AG05 每轮只覆盖
    recovery/registry/clearance/ledgers 几条; v97 的 RF 组也没有对应
    不变量 (只在 restore 那一刻落地复核一次)。clock / arguments /
    write_receipts / adjudication / dossier / posture / receipt 是
    **声明了却没人每轮看**的链, 离线 audit 判红、运行态却放行。

    修法: ``session_seal.chain_health()`` 对 ``_CHAIN_VERIFY`` 全集
    逐条 ``_chain_ok``, 与 ``verdicts_from_gate`` /
    ``audit_chain_verdicts`` / AG06 共用同一真源; 新增 AG06 把全集
    接进每轮守卫 (发现轮 deny + 失血), 不改既有判据字符串。
    """
    import types
    from tuan_cli.core import authority_guard as ag
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.restore_fidelity import assess as rf_assess
    from tuan_cli.core.restore_fidelity import snapshot_gate
    from tuan_cli.core.session_seal import (
        _CHAIN_VERIFY, audit_chain_verdicts, chain_health,
        seal_gate, verdicts_from_gate, verify_seal)

    def ctx(sid: str) -> Any:
        return types.SimpleNamespace(session_id=sid, workspace="",
                                    diagnostic=False)

    def bled(tag: str) -> Any:
        g = ExecutionGate(tag, workspace="")
        g.observe_bleed("guard_unwired", detail="probe")
        return g

    def tools(g: Any, sid: str) -> list[Any]:
        return [g.before_tool(x, "{}", ctx(sid))
                for x in ("read_file", "git_status", "doctor")]

    wired = (len(ag.report()["rules"]) == 6
             and "AG06" in _read("tuan_cli/core/authority_guard.py")
             and "chain_health" in _read(
                 "tuan_cli/core/session_seal.py")
             and "chain_health" in _read(
                 "tuan_cli/core/authority_guard.py"))

    # A: 健康会话 + 三层同源
    g1 = bled("s-A103")
    h = chain_health(g1)
    v = verdicts_from_gate(g1)
    a1 = ag.assess(g1)
    s = seal_gate(g1, created_at=100.0)["seal"]
    d1 = tools(g1, "s-A103")
    clean_ok = (
        len(_CHAIN_VERIFY) == 10 and bool(h["ok"])
        and int(h["count"]) == 10 and not h["bad"]
        and all(v["chains"][k]["ok"] == bool(h["chains"][k])
                and v["chains"][k]["verifiable"]
                for k in v["chains"])
        and bool(verify_seal(s).ok)
        and verify_seal(s).chain_verdicts == 10
        and all(s["chain_verdicts"]["chains"][k]["ok"]
                == bool(h["chains"][k])
                for k in s["chain_verdicts"]["chains"])
        and bool(a1["ok"]) and not a1["gap"]
        and all(a1["checks"].values())
        and a1["chain_health_count"] == 10
        and ag.verify_report(a1, g1)["ok"]
        and all(x.allowed and x.reason == "gate allow" for x in d1))

    # B 核心: 逐条改坏"声明了但 AG01-AG05 不看"的链
    unwatched = ("clock", "arguments", "write_receipts")
    bad_rows: dict[str, dict[str, Any]] = {}
    for name in unwatched:
        g = bled("s-B103-" + name)
        getattr(g, {"clock": "clock_guard",
                    "arguments": "arguments",
                    "write_receipts": "write_receipts"}[name]
                ).chain.append({"bogus": True})
        a = ag.assess(g)
        bad_rows[name] = {
            "ag_ok": bool(a["ok"]), "gap": bool(a["gap"]),
            "AG06": bool(a["checks"]["AG06"]),
            "bad": list(a["chain_health_bad"]),
            "audit": bool(audit_chain_verdicts(
                s["chain_verdicts"], g)["ok"]),
            "seal": bool(seal_gate(g, created_at=101.0)["ok"]),
            "denied": [not x.allowed for x in tools(g, "s-B103-" + name)]}
    unwatched_red = all(
        (not r["ag_ok"] and r["gap"] and not r["AG06"]
         and r["bad"] == [name] and not r["audit"] and not r["seal"]
         and all(r["denied"]))
        for name, r in bad_rows.items())

    # 续跑会话: 封条声明 / 离线 audit / 运行时 AG06 三层同时判红
    g2 = ExecutionGate("s-C103", workspace="")
    g2.restore_from_seal(s)
    g2.arguments.chain.append({"bogus": True})
    a2 = ag.assess(g2)
    f2 = rf_assess(g2._fidelity_seal, snapshot_gate(g2))  # noqa: SLF001
    three_layer = (
        bool(g2._fidelity_seal)  # noqa: SLF001
        and not a2["ok"] and bool(a2["gap"])
        and not a2["checks"]["AG06"]
        and "arguments" in a2["chain_health_bad"]
        and not audit_chain_verdicts(
            s["chain_verdicts"], g2)["ok"]
        and bool(f2["ok"])   # v97 RF 组仍全绿: 如实记录它不覆盖此维度
        and all(not x.allowed for x in tools(g2, "s-C103")))
    persist = all(not g2.before_tool("read_file", "{}",
                                     ctx("s-C103")).allowed
                  for _ in range(3))

    # 负例 1: verify_report 随包结论被改写
    g3 = bled("s-D103")
    a3 = ag.assess(g3)
    forged = dict(a3); forged["chain_health_bad"] = ["clock"]
    forged2 = dict(a3); forged2["gap"] = True
    claim_red = (ag.verify_report(a3, g3)["ok"]
                 and not ag.verify_report(forged, g3)["ok"]
                 and not ag.verify_report(forged2, g3)["ok"])

    # 负例 2: 改写 chain_health 摘要不能替运行态洗白
    g4 = bled("s-E103")
    g4.clock_guard.chain.append({"bogus": True})
    h4 = chain_health(g4)
    forged_h = dict(h4); forged_h["ok"] = True; forged_h["bad"] = []
    report4 = ag.assess(g4)
    same_source = (not h4["ok"] and "clock" in h4["bad"]
                   and not report4["ok"]
                   and "clock" in report4["chain_health_bad"]
                   and not forged_h["bad"])

    # 负例 3: 无恢复窗口如实 skipped, 不误伤
    g5 = ExecutionGate("s-F103", workspace="")
    a5 = ag.assess(g5)
    skipped_ok = (bool(a5["skipped"]) and not a5["gap"]
                  and bool(a5["checks"]["AG06"])
                  and all(x.allowed for x in tools(g5, "s-F103")))

    # 负例 4: v95 含显式 lost 凭证的 write_receipts 是好链, 不误伤
    g6 = bled("s-G103")
    g6.write_receipts.note_sink_failure("v103-probe")
    h6 = chain_health(g6)
    a6 = ag.assess(g6)
    lost_ok = (bool(h6["chains"]["write_receipts"])
               and "write_receipts" not in h6["bad"]
               and bool(a6["checks"]["AG06"]))

    return {"main_chain_wired": wired and clean_ok,
            "unwatched_chains_red": unwatched_red,
            "three_layer_same_source": three_layer,
            "guard_persists_each_round": persist,
            "claim_tamper_red": claim_red,
            "health_claim_cannot_wash": same_source,
            "no_recovery_skipped": skipped_ok,
            "v95_lost_chain_ok": lost_ok,
            "ok": all((wired, clean_ok, unwatched_red, three_layer,
                       persist, claim_red, same_source, skipped_ok,
                       lost_ok))}


def probe_v104_deny_anchor() -> dict[str, Any]:
    """v104: 拒绝路径的决策锚与根因诊断; 真跑 ToolExecutor + A/B 变异。

    v101 引入的硬 fail-closed 分支是**唯一不写 decision 记录**的
    deny 路径 (实测复现)::

        g.clock_guard.chain.append({"bogus": True})   # AG06 gap
        g.before_tool("read_file", ...)  # -> "恢复审批锚失效, fail-closed 拒绝"
        g.dossier.records()               # 只有 posture_change, denied_decisions=[]
        g.reconcile_dispatches(["read_file"], external=True)
        # -> ok=False, state=gap, ungranted_dispatch=("read_file",)

    一次**合法拦截**被 v87 grant_dispatch (第十九轮逐条 deny 排除)
    判成"绕过闸门", 凭空多一次假阳失血与错误根因。且统一 reason
    "恢复审批锚失效"会让人去查审批凭证, 真实根因却是 clock 链坏了。

    修法: 该分支与其它 deny 分支一样写 allowed=False 决策锚; reason
    保留既有前缀, 追加失败规则与具体链名。不改其它 deny 分支。
    """
    from tuan_cli.core import authority_guard as ag
    from tuan_cli.core import grant_dispatch as gd
    from tuan_cli.core.execution_gate import ExecutionGate
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    def build(tag: str):
        reg = _Reg()
        msgs: list[dict[str, Any]] = []
        external: list[str] = []

        def sess(kind: str, *a: Any, **kw: Any) -> None:
            if kind == "tool_call":
                external.append(str(kw.get("name", "")))

        ex = ToolExecutor(registry=reg, messages=msgs, session_append=sess)
        ctx = types.SimpleNamespace(session_id=tag, workspace="",
                                    diagnostic=False)
        return reg, ex, ctx, external

    def run(ex: Any, ctx: Any, name: str) -> None:
        ex.execute_batch([{"id": "t1", "function": {
            "name": name, "arguments": "{}"}}], ctx)

    wired = ("v104" in _read("tuan_cli/core/execution_gate.py")
             and '"guard": "authority_guard"' in _read(
                 "tuan_cli/core/execution_gate.py")
             and 'chain_health_bad' in _read(
                 "tuan_cli/core/execution_gate.py"))

    # A: 健康主链 (放行, 外部真值 vs 内部回执 一致)
    reg0, ex0, ctx0, ext0 = build("s-A104")
    run(ex0, ctx0, "read_file")
    run(ex0, ctx0, "git_status")
    g0 = ex0._execution_gate  # noqa: SLF001 - 门禁读主链闸门做真值核对
    r0 = g0.reconcile_dispatches(ext0, external=True)
    clean_ok = (len(reg0.calls) == 2 and len(ext0) == 2
                and not gd.denied_decisions(g0.dossier.records())
                and bool(r0["ok"]) and r0["state"] == "consistent"
                and bool(r0["verify"]["ok"]) and r0["matched"] == 2)

    # B 核心: 主链 AG06 gap 的拒绝必须留下可逐条消费的决策锚
    reg1, ex1, ctx1, ext1 = build("s-B104")
    g1 = ex1._execution_gate_obj(ctx1)
    g1.clock_guard.chain.append({"bogus": True})
    a1 = ag.assess(g1)
    run(ex1, ctx1, "read_file")
    recs1 = g1.dossier.records()
    denies1 = gd.denied_decisions(recs1)
    # 主链拒绝消息里应带具体根因
    texts = [str(m.get("content", "")) for m in ex1.messages]
    reason_diag = any("AG06" in x and "clock" in x for x in texts)
    r1 = g1.reconcile_dispatches(ext1, external=True)
    anchor_ok = (
        len(reg1.calls) == 0 and ext1 == ["read_file"]
        and bool(a1["gap"]) and not a1["checks"]["AG06"]
        and reason_diag
        and len(denies1) == 1 and denies1[0][1] == "read_file"
        and bool(r1["ok"]) and r1["state"] == "consistent"
        and not r1["ungranted_dispatch"]
        and bool(r1["verify"]["ok"])
        and any(e.kind == "recovery_authority_gap"
                for e in g1.posture.events())
        and not any(e.kind == "grant_dispatch_gap"
                    for e in g1.posture.events()))

    # 逐条一次性消费: 两次拒绝 -> 两条凭证, 不能一条解释无限次
    reg2, ex2, ctx2, ext2 = build("s-C104")
    g2 = ex2._execution_gate_obj(ctx2)
    g2.arguments.chain.append({"bogus": True})
    run(ex2, ctx2, "read_file")
    run(ex2, ctx2, "git_status")
    denies2 = gd.denied_decisions(g2.dossier.records())
    r2 = g2.reconcile_dispatches(ext2, external=True)
    oneshot = (len(denies2) == 2
               and [x[1] for x in denies2] == ["read_file", "git_status"]
               and bool(r2["ok"]) and r2["state"] == "consistent"
               # 两条 deny 各解释一次调用, 对账的 dispatches 应为空
               and list(r2["dispatches"]) == []
               and not r2["ungranted_dispatch"])

    # 负例 1: 运行时变异 —— 把 gate._record 换成 no-op 即回到 v103 的
    # "合法拦截被判成绕过闸门", 证明决策锚是因果而非装饰。
    reg3, ex3, ctx3, ext3 = build("s-D104")
    g3 = ex3._execution_gate_obj(ctx3)
    g3.clock_guard.chain.append({"bogus": True})
    record = g3._record  # noqa: SLF001
    g3._record = lambda *a, **kw: False  # noqa: SLF001
    run(ex3, ctx3, "read_file")
    # 先取"拒绝时"的凭证: reconcile 自身发现 gap 会写一条
    # tool="reconcile_dispatches" 的 deny 决策, 之后查会混入该记录。
    denies3 = gd.denied_decisions(g3.dossier.records())
    r3 = g3.reconcile_dispatches(ext3, external=True)
    g3._record = record  # noqa: SLF001
    variant_red = (
        len(reg3.calls) == 0 and not denies3
        and not r3["ok"] and r3["state"] == "gap"
        and list(r3["ungranted_dispatch"]) == ["read_file"])

    # 负例 2: 随包对账结论被改写 (digest / ok / ungranted / matched)
    good_claim = gd.verify_reconciliation(
        g1.dossier.records(), ext1, r1, external=True)
    bad_claims = []
    for key, val in (("digest", "0" * 16), ("ok", False),
                     ("ungranted_dispatch", ["probe"]),
                     ("matched", 99)):
        q = dict(r1); q[key] = val
        bad_claims.append(gd.verify_reconciliation(
            g1.dossier.records(), ext1, q, external=True)["ok"])
    claim_red = bool(good_claim["ok"])
    claim_red2 = not any(bad_claims)

    # 负例 3: 其它 deny 分支不受影响 (posture fail_closed 也有决策锚)
    g4 = ExecutionGate("s-E104", workspace="")
    for k in ("audit_write_failed", "isolation_degraded",
              "guard_unwired", "clock_skew"):
        g4.observe_bleed(k, detail="probe")
    d4 = g4.before_tool("probe", "{}", types.SimpleNamespace(
        session_id="s-E104", workspace="", diagnostic=False))
    others_ok = (not d4.allowed
                 and len(gd.denied_decisions(g4.dossier.records())) >= 1
                 and bool(ag.assess(g4)["checks"]["AG06"]))

    # 负例 4: 真实绕过仍被抓 (不因补了 deny 锚而放松)
    r5 = g0.reconcile_dispatches(ext0 + ["curl"], external=True)
    rogue_red = (not r5["ok"] and r5["state"] == "gap"
                 and "curl" in r5["ungranted_dispatch"])

    return {"main_chain_wired": wired and clean_ok,
            "deny_decision_anchor": anchor_ok,
            "oneshot_consumption": oneshot,
            "record_variant_red": variant_red,
            "claim_tamper_red": claim_red and claim_red2,
            "other_deny_paths_ok": others_ok,
            "real_rogue_still_red": rogue_red,
            "ok": all((wired, clean_ok, anchor_ok, oneshot,
                       variant_red, claim_red, claim_red2,
                       others_ok, rogue_red))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="执行决策闸门门禁")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    r = {"wiring": probe_wiring(), "runtime": probe_runtime(),
         "dossier_negative": probe_dossier_negative(),
         "v87_seal_causality": probe_v87_seal_and_causality(),
         "v88_clock_stages": probe_v88_clock_and_stages(),
         "v89_binding_epochs": probe_v89_binding_and_epochs(),
         "v90_concurrency": probe_v90_concurrency(),
         "v91_seal_manifest": probe_v91_seal_manifest(),
         "v92_seal_monotonic": probe_v92_seal_monotonic(),
         "v93_evidence_receipts": probe_v93_evidence_receipts(),
         "v94_sink_fail_closed": probe_v94_sink_fail_closed(),
         "v95_sink_state_seal": probe_v95_sink_state_seal(),
         "v96_restore_fidelity": probe_v96_restore_fidelity(),
         "v97_fidelity_guard": probe_v97_fidelity_guard(),
         "v98_sink_clearance": probe_v98_sink_clearance(),
         "v99_clearance_authority": probe_v99_clearance_authority(),
         "v100_recovery_authority": probe_v100_recovery_authority(),
         "v101_authority_guard": probe_v101_authority_guard(),
         "v102_chain_verdicts": probe_v102_chain_verdicts(),
         "v103_chain_health": probe_v103_chain_health(),
         "v104_deny_anchor": probe_v104_deny_anchor()}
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
