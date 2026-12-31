# -*- coding: utf-8 -*-
"""v104 回归: 拒绝路径的决策锚与根因诊断。

v101 引入的硬 fail-closed 分支是**唯一不写 decision 记录**的 deny
路径（实测复现，"一次合法拦截被对账判成绕过闸门"）::

    g.clock_guard.chain.append({"bogus": True})   # AG06 gap
    g.before_tool("read_file", ...)  # -> "恢复审批锚失效, fail-closed 拒绝"
    g.dossier.records()               # 只有 posture_change, denied_decisions=[]
    g.reconcile_dispatches(["read_file"], external=True)
    # -> ok=False, state=gap, ungranted_dispatch=("read_file",)

一次**合法拦截**被 v87 grant_dispatch（第十九轮逐条 deny 排除）判成
"绕过闸门"，凭空多一次假阳失血与错误根因；且统一 reason "恢复审批
锚失效"会让人去查审批凭证，真实根因却是 clock 链坏了。

修法：该分支与其它 deny 分支一样写 ``allowed=False`` 决策锚；reason
保留既有前缀，追加失败规则与具体链名。不改其它 deny 分支、不改
``grant_dispatch`` 的逐条一次性消费语义。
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
from tuan_cli.core import grant_dispatch as gd
from tuan_cli.core.execution_gate import ExecutionGate
from tuan_cli.core.tool_executor import ToolExecutor


class _Reg:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def dispatch(self, name: str, args: Any, ctx: Any) -> str:
        self.calls.append(name)
        return "OK"


def _build(tag: str):
    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    external: list[str] = []

    def sess(kind: str, *a: Any, **kw: Any) -> None:
        if kind == "tool_call":
            external.append(str(kw.get("name", "")))

    ex = ToolExecutor(registry=reg, messages=msgs, session_append=sess)
    ctx = types.SimpleNamespace(session_id=tag, workspace="",
                                diagnostic=False)
    return reg, msgs, ex, ctx, external


def _run(ex: Any, ctx: Any, name: str) -> None:
    ex.execute_batch([{"id": "t1", "function": {
        "name": name, "arguments": "{}"}}], ctx)


class T01_Wiring(unittest.TestCase):
    def test_source_pinned(self):
        src = (_ROOT / "tuan_cli" / "core" /
               "execution_gate.py").read_text(encoding="utf-8")
        self.assertIn('"guard": "authority_guard"', src)
        self.assertIn('chain_health_bad', src)
        self.assertIn("按具体规则修复后重试", src)


class T02_MainChain(unittest.TestCase):
    def test_clean_main_chain(self):
        reg, _msgs, ex, ctx, ext = _build("s-t01")
        _run(ex, ctx, "read_file")
        _run(ex, ctx, "git_status")
        g = ex._execution_gate  # noqa: SLF001
        r = g.reconcile_dispatches(ext, external=True)
        self.assertEqual(reg.calls, ["read_file", "git_status"])
        self.assertEqual(gd.denied_decisions(g.dossier.records()), [])
        self.assertTrue(r["ok"] and r["verify"]["ok"])
        self.assertEqual(r["state"], "consistent")

    def test_ag06_deny_leaves_decision_anchor(self):
        reg, msgs, ex, ctx, ext = _build("s-t02")
        g = ex._execution_gate_obj(ctx)
        g.clock_guard.chain.append({"bogus": True})
        a = ag.assess(g)
        self.assertTrue(a["gap"] and not a["checks"]["AG06"])
        _run(ex, ctx, "read_file")
        self.assertEqual(reg.calls, [])
        self.assertEqual(ext, ["read_file"])
        texts = [str(m.get("content", "")) for m in msgs]
        self.assertTrue(any("AG06" in x and "clock" in x for x in texts),
                        "拒绝消息未给具体根因")
        denies = gd.denied_decisions(g.dossier.records())
        self.assertEqual(len(denies), 1)
        self.assertEqual(denies[0][1], "read_file")
        r = g.reconcile_dispatches(ext, external=True)
        self.assertTrue(r["ok"] and r["verify"]["ok"])
        self.assertEqual(r["state"], "consistent")
        self.assertEqual(list(r["ungranted_dispatch"]), [])
        self.assertTrue(any(e.kind == "recovery_authority_gap"
                            for e in g.posture.events()))
        self.assertFalse(any(e.kind == "grant_dispatch_gap"
                             for e in g.posture.events()))

    def test_reason_names_specific_rule_and_chain(self):
        g = ExecutionGate("s-t03", workspace="")
        g.arguments.chain.append({"bogus": True})
        d = g.before_tool("read_file", "{}", types.SimpleNamespace(
            session_id="s-t03", workspace="", diagnostic=False))
        self.assertFalse(d.allowed)
        self.assertIn("恢复审批锚失效", d.reason)
        self.assertIn("AG06", d.reason)
        self.assertIn("arguments", d.reason)
        self.assertIn("按具体规则修复后重试", d.reason)

    def test_oneshot_consumption(self):
        _reg, _msgs, ex, ctx, ext = _build("s-t04")
        g = ex._execution_gate_obj(ctx)
        g.arguments.chain.append({"bogus": True})
        _run(ex, ctx, "read_file")
        _run(ex, ctx, "git_status")
        denies = gd.denied_decisions(g.dossier.records())
        self.assertEqual([x[1] for x in denies],
                         ["read_file", "git_status"])
        r = g.reconcile_dispatches(ext, external=True)
        self.assertTrue(r["ok"])
        self.assertEqual(r["state"], "consistent")
        self.assertEqual(list(r["dispatches"]), [])


class T03_Negatives(unittest.TestCase):
    def test_record_variant_returns_to_v103_gap(self):
        reg, _msgs, ex, ctx, ext = _build("s-t05")
        g = ex._execution_gate_obj(ctx)
        g.clock_guard.chain.append({"bogus": True})
        record = g._record  # noqa: SLF001
        g._record = lambda *a, **kw: False  # noqa: SLF001
        _run(ex, ctx, "read_file")
        denies = gd.denied_decisions(g.dossier.records())
        r = g.reconcile_dispatches(ext, external=True)
        g._record = record  # noqa: SLF001
        self.assertEqual(reg.calls, [])
        self.assertEqual(denies, [])
        self.assertFalse(r["ok"])
        self.assertEqual(r["state"], "gap")
        self.assertEqual(list(r["ungranted_dispatch"]), ["read_file"])

    def test_claim_tamper_red(self):
        _reg, _msgs, ex, ctx, ext = _build("s-t06")
        g = ex._execution_gate_obj(ctx)
        g.clock_guard.chain.append({"bogus": True})
        _run(ex, ctx, "read_file")
        r = g.reconcile_dispatches(ext, external=True)
        self.assertTrue(gd.verify_reconciliation(
            g.dossier.records(), ext, r, external=True)["ok"])
        for key, val in (("digest", "0" * 16), ("ok", False),
                         ("ungranted_dispatch", ["probe"]),
                         ("matched", 99)):
            q = dict(r); q[key] = val
            self.assertFalse(gd.verify_reconciliation(
                g.dossier.records(), ext, q, external=True)["ok"], key)

    def test_other_deny_paths_unaffected(self):
        g = ExecutionGate("s-t07", workspace="")
        for k in ("audit_write_failed", "isolation_degraded",
                  "guard_unwired", "clock_skew"):
            g.observe_bleed(k, detail="probe")
        d = g.before_tool("probe", "{}", types.SimpleNamespace(
            session_id="s-t07", workspace="", diagnostic=False))
        self.assertFalse(d.allowed)
        self.assertGreaterEqual(
            len(gd.denied_decisions(g.dossier.records())), 1)
        self.assertTrue(ag.assess(g)["checks"]["AG06"])

    def test_real_rogue_still_red(self):
        _reg, _msgs, ex, ctx, ext = _build("s-t08")
        _run(ex, ctx, "read_file")
        g = ex._execution_gate  # noqa: SLF001
        r = g.reconcile_dispatches(ext + ["curl"], external=True)
        self.assertFalse(r["ok"])
        self.assertEqual(r["state"], "gap")
        self.assertIn("curl", r["ungranted_dispatch"])

    def test_no_recovery_window_allows(self):
        g = ExecutionGate("s-t09", workspace="")
        for name in ("read_file", "git_status", "doctor"):
            d = g.before_tool(name, "{}", types.SimpleNamespace(
                session_id="s-t09", workspace="", diagnostic=False))
            self.assertTrue(d.allowed, name)
        self.assertTrue(ag.assess(g)["checks"]["AG06"])


if __name__ == "__main__":
    unittest.main()
