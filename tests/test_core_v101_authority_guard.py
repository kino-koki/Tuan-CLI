# -*- coding: utf-8 -*-
"""v101 回归: 运行时审批锚守卫 + 新增链注册完整性。

锁死的真实缺口（实测复现，局部一致、全局撒谎）：v99/v100 新增的
``SinkClearance`` 链与 ``RecoveryApprovalLedger`` 链**没登记进** v89
``LedgerRegistry``，``anchor()`` 的 ``ledger_replaced`` 看不到；v91 v2
manifest 从注册表汇总，封条也不含它们；v90 并发守恒同样不含。更
关键的是 v97 持续守卫绑定 ``_fidelity_seal``，只有 ``restore_from_seal``
之后才每轮跑 ``assess()`` —— **普通会话压根不跑保真对账**，RF16
完全不生效：

    g.recover(..., approval=ap)        # 合法审批恢复
    g.recovery_approvals = RecoveryApprovalLedger()   # 静默换空实例
    g.ledgers.anchor()                # -> ok=True (漏登记)
    g.before_tool("read_file", ...)   # -> gate allow

姿态链里明明有 ``recovery`` 事件（独立真值），
``snapshot_gate()['recovery_authority']['valid']`` 也如实为 False，
却没有任何运行时层把这个不一致喂回制动器，三个 benign 全放行。

修法：两条新链注册进 registry（Callable instance + 各链锁）；
``authority_guard.py`` 提供不依赖封条的每轮只读守卫（AG01–AG03），
``_before`` 发现 gap 时喂 ``recovery_authority_gap`` 失血并在发现轮
直接 deny；``required`` 判定改为只看姿态链里的真实 recovery 事件，
不再要求当前姿态 == normal（接线时抓出的真实缺陷）。
"""
from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.core import authority_guard as ag
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.posture_budget import BLEED_WEIGHTS
from tuan_cli.core.recovery_authority import (CAPABILITY,
                                              RecoveryApprovalLedger)
from tuan_cli.core.restore_fidelity import assess as rf_assess
from tuan_cli.core.restore_fidelity import snapshot_gate
from tuan_cli.core.session_seal import seal_gate


def _ctx(sid: str) -> Any:
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _bled(tag: str) -> ExecutionGate:
    g = ExecutionGate(tag, workspace="")
    for k in ("audit_write_failed", "isolation_degraded",
              "guard_unwired"):
        g.observe_bleed(k, detail="probe")
    return g


def _approve(g: ExecutionGate, reviewer: str = "ops") -> dict[str, Any]:
    return g.authorize_recovery(
        reviewer=reviewer,
        grant=g.delegation_root((CAPABILITY,)))


def _healthy(tag: str) -> ExecutionGate:
    g = _bled(tag)
    ap = _approve(g)
    g.recover(reason="逐项复核", reviewer="ops", approval=ap)
    g.ledgers.anchor()
    return g


class T01_Wiring(unittest.TestCase):
    def test_report_and_weights(self):
        self.assertEqual(len(ag.report()["rules"]), 5)
        self.assertEqual(set(ag.REQUIRED_LEDGERS),
                         {"sink_clearance", "recovery_approvals"})
        self.assertIn("recovery_authority_gap", BLEED_WEIGHTS)

    def test_two_new_ledgers_registered(self):
        g = ExecutionGate("s-t01", workspace="")
        self.assertTrue(set(ag.REQUIRED_LEDGERS) <= set(g.ledgers.names))
        a = g.ledgers.anchor()
        self.assertTrue(a["ok"])


class T02_MainChain(unittest.TestCase):
    def test_healthy_recovery_allows(self):
        g = _healthy("s-t02")
        a = ag.assess(g)
        self.assertTrue(a["ok"] and not a["gap"])
        self.assertTrue(a["required"] and a["valid"] and a["event_bound"])
        self.assertFalse(a["skipped"])
        self.assertTrue(ag.verify_report(a, g)["ok"])
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("s-t02"))
            self.assertTrue(d.allowed, tool)
            self.assertEqual(d.reason, "gate allow")

    def test_no_recovery_skipped(self):
        g = ExecutionGate("s-t02b", workspace="")
        a = ag.assess(g)
        self.assertTrue(a["skipped"])
        self.assertFalse(a["required"] or a["gap"])
        self.assertTrue(g.before_tool("read_file", "{}",
                                      _ctx("s-t02b")).allowed)

    def test_swapped_ledger_blocked_each_round(self):
        g = _healthy("s-t03")
        g.recovery_approvals = RecoveryApprovalLedger()
        anch = g.ledgers.anchor()
        self.assertFalse(anch["ok"])
        self.assertTrue(any(x["rule"] == "ledger_replaced"
                            for x in anch["violations"]))
        a = ag.assess(g)
        self.assertFalse(a["ok"] and not a["gap"])
        self.assertFalse(a["checks"]["AG01"])
        self.assertIn("AG01", " ".join(a["problems"]))
        for tool in ("read_file", "git_status", "doctor"):
            d = g.before_tool(tool, "{}", _ctx("s-t03"))
            self.assertFalse(d.allowed)
            self.assertIn("恢复审批锚失效", d.reason)
        self.assertTrue(any(e.kind == "recovery_authority_gap"
                            for e in g.posture.events()))
        for _ in range(3):
            self.assertFalse(g.before_tool(
                "read_file", "{}", _ctx("s-t03")).allowed)

    def test_required_survives_later_bleed(self):
        """接线时抓出的缺陷: required 不该要求当前姿态 == normal。"""
        g = _healthy("s-t04")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired"):
            g.observe_bleed(k, detail="probe")
        self.assertNotEqual(g.posture.posture, "normal")
        a = ag.assess(g)
        self.assertTrue(a["required"])
        self.assertTrue(a["ok"] and not a["gap"])


class T03_Negatives(unittest.TestCase):
    def test_unregistered_ledger_red(self):
        g = _healthy("s-t05")
        g.ledgers._entries.pop("recovery_approvals", None)  # noqa: SLF001
        a = ag.assess(g)
        self.assertFalse(a["ok"] and not a["gap"])
        self.assertFalse(a["checks"]["AG03"])
        self.assertIn("AG03", " ".join(a["problems"]))
        self.assertFalse(g.before_tool("read_file", "{}",
                                       _ctx("s-t05")).allowed)

    def test_consumption_chain_tamper_red(self):
        g = _healthy("s-t06")
        g.recovery_approvals.chain[-1]["reviewer"] = ""
        a = ag.assess(g)
        self.assertFalse(a["ok"] and not a["gap"])
        self.assertTrue(not a["checks"]["AG01"]
                        or not a["checks"]["AG02"])
        f = rf_assess(
            seal_gate(ExecutionGate("h-t06", workspace=""),
                      created_at=50.0)["seal"],
            snapshot_gate(g), brake_probe=True)
        self.assertIn("RF16", f["failed_ids"])

    def test_verify_report_tamper(self):
        g = _healthy("s-t07")
        v = ag.assess(g)
        self.assertTrue(ag.verify_report(v, g)["ok"])
        forged = dict(v); forged["gap"] = True
        self.assertFalse(ag.verify_report(forged, g)["ok"])
        forged2 = dict(v); forged2["digest"] = "0" * 16
        self.assertFalse(ag.verify_report(forged2, g)["ok"])

    def test_v99_waiver_not_hurt(self):
        g = _healthy("s-t08")
        d = g.dossier; orig = d.append

        def boom(kind: str, **kw: Any) -> Any:
            if kind == "effect":
                raise RuntimeError("audit sink down")
            return orig(kind, **kw)

        d.append = boom
        g.before_tool("probe", "{}", _ctx("s-t08"))
        g.after_tool("probe", "OK")
        d.append = orig
        cap = g.authorize_clearance(
            reviewer="ops",
            grant=g.delegation_root(("sink_clearance",)))
        cl = g.clear_sink_failure(reviewer="ops", approval=cap)
        self.assertTrue(cl["ok"])
        g.recover(reason="已修好", reviewer="ops")
        a = ag.assess(g)
        self.assertTrue(a["ok"] and not a["gap"] and a["waived"])
        self.assertTrue(g.before_tool("read_file", "{}",
                                      _ctx("s-t08")).allowed)

    def test_legitimate_reapproval_ok(self):
        g = _healthy("s-t09")
        g.observe_bleed("audit_write_failed", detail="probe")
        ap = _approve(g)
        g.recover(reason="再次复核", reviewer="ops", approval=ap)
        a = ag.assess(g)
        self.assertTrue(a["ok"] and not a["gap"])
        self.assertEqual(a["recovery_events"], 2)
        self.assertTrue(g.before_tool("read_file", "{}",
                                      _ctx("s-t09")).allowed)


if __name__ == "__main__":
    unittest.main()
