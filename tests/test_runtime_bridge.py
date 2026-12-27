# -*- coding: utf-8 -*-
"""运行姿态信号桥变异回归 (v63): 真实信号 → 自动制动, 且不误报 / 不重复 / 不撕裂。"""
from __future__ import annotations

import sys
import threading
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.core import runtime_posture as rp  # noqa: E402
from tuan_cli.core.execution_gate import ExecutionGate  # noqa: E402
from tuan_cli.core.tool_executor import ToolExecutor  # noqa: E402

CTX = types.SimpleNamespace(session_id="s", workspace="", diagnostic=False)


@pytest.fixture
def signals(monkeypatch):
    """把真实信号源替换成可控计数器 (不碰 observe_bleed)。"""
    state = {"fails": 0, "replayed": 0, "dropped": 0}
    monkeypatch.setattr(rp, "audit_failures", lambda: state["fails"])
    monkeypatch.setattr(rp, "audit_replayed", lambda: state["replayed"])
    monkeypatch.setattr(rp, "audit_dropped", lambda: state["dropped"])
    monkeypatch.setattr(rp, "effective_isolation_backend",
                        lambda: ("bwrap", True, "auto"))
    return state


def test_clean_runtime_is_not_faked_as_bleed(signals):
    g = ExecutionGate("s", workspace="")
    d = g.before_tool("custom_probe", "{}", CTX)
    assert d.allowed and d.posture == "normal"
    assert not g.signals_seen
    assert g.verify()["ok"]


def test_real_audit_failures_automatically_brake(signals):
    g = ExecutionGate("s", workspace="")
    g.before_tool("custom_probe", "{}", CTX)
    signals["fails"] = 2
    d = g.before_tool("custom_probe", "{}", CTX)
    assert not d.allowed and d.posture == "degraded"
    assert any("audit_write_failed" in s for s in g.signals_seen)
    assert g.verify()["ok"]


def test_watermark_dedup(signals):
    g = ExecutionGate("s", workspace="")
    signals["fails"] = 1
    g.before_tool("custom_probe", "{}", CTX)
    n = len([x for x in g.dossier.records() if x.kind == "posture_change"])
    g.before_tool("custom_probe", "{}", CTX)
    assert len([x for x in g.dossier.records() if x.kind == "posture_change"]) == n


def test_escalation_to_fail_closed_and_explicit_recovery(signals):
    g = ExecutionGate("s", workspace="")
    signals["fails"] = 3
    d = g.before_tool("custom_probe", "{}", CTX)
    assert not d.allowed and d.posture == "fail_closed"
    diag = types.SimpleNamespace(**{**vars(CTX), "diagnostic": True})
    assert g.before_tool("read_file", "{}", diag).allowed
    # v86: 证据由真实只读探针采集 —— 审计计数仍为 3 时, 调用方填
    # audit_write_ok=True 也不能摘掉制动器; 真正恢复后才放行。
    ev = {"audit_write_ok": True, "probe_ok": True, "guard_wired": True,
          "isolation_backend": "engine", "isolation_ok": True,
          "evidence_chain_ok": True, "audit_replay_count": 0,
          "audit_drop_count": 0, "freshness_state": "fresh",
          "perception_health_status": "healthy",
          "capability_status": "ready"}
    assert g.recover(reason="口头复核", reviewer="kino-koki",
                     evidence=ev) == "degraded"
    att = g.posture.last_attestation
    assert att.missing and att.sources["audit_write_ok"].startswith(
        "runtime_posture.")
    signals["fails"] = 0
    ap = g.authorize_recovery(
        reviewer="kino-koki",
        grant=g.delegation_root(("posture_recovery",)))
    assert g.recover(reason="逐项复核: 审计写入已恢复",
                     reviewer="kino-koki", evidence=ev,
                     approval=ap) == "normal"
    assert g.receipt_ledger.verify()["ok"]
    # 水位不回退, 恢复后同一计数不会立刻再把姿态打回去
    assert g.before_tool("custom_probe", "{}", CTX).allowed


def test_isolation_degradation_signal(signals, monkeypatch):
    monkeypatch.setattr(rp, "effective_isolation_backend",
                        lambda: ("local", False, "bwrap"))
    g = ExecutionGate("s", workspace="")
    g.before_tool("custom_probe", "{}", CTX)
    assert any("isolation_degraded" in s for s in g.signals_seen)


def test_probe_failure_is_fail_soft(signals, monkeypatch):
    def boom():
        raise RuntimeError("probe unavailable")

    monkeypatch.setattr(rp, "audit_failures", boom)
    monkeypatch.setattr(rp, "audit_replayed", boom)
    monkeypatch.setattr(rp, "audit_dropped", boom)
    g = ExecutionGate("s", workspace="")
    d = g.before_tool("custom_probe", "{}", CTX)
    assert d.allowed and d.posture == "normal" and not g.signals_seen


def test_concurrent_decisions_do_not_tear_dossier(signals):
    g = ExecutionGate("s", workspace="")
    errs: list[str] = []

    def worker() -> None:
        try:
            g.before_tool("read_file", "{}", CTX)
            g.after_tool("read_file", "OK")
        except Exception as exc:  # noqa: BLE001
            errs.append(type(exc).__name__)

    ts = [threading.Thread(target=worker) for _ in range(16)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errs
    recs = g.dossier.records()
    assert sum(1 for x in recs if x.kind == "decision") == 16
    assert sum(1 for x in recs if x.kind == "effect") == 16
    assert g.verify()["ok"]


def test_tool_executor_brakes_on_real_signal(signals):
    class Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: object, ctx: object) -> str:
            self.calls.append(name)
            return "OK"

    reg = Reg()
    msgs: list[dict] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    ex.execute_batch([{"id": "1", "function": {"name": "custom_probe",
                                               "arguments": "{}"}}], CTX)
    signals["fails"] = 2
    ex.execute_batch([{"id": "2", "function": {"name": "custom_probe",
                                               "arguments": "{}"}}], CTX)
    assert reg.calls == ["custom_probe"]
    assert msgs[-1]["status"] == "denied"
    assert ex._execution_gate.posture.posture == "degraded"  # noqa: SLF001
