# -*- coding: utf-8 -*-
"""执行决策闸门 / 会话决策证明包变异回归 (v62)。

重点: 每一个「放宽口径」都必须被判红 —— 静默续租、姿态自动降级、
闸门异常放行、证据链重排 / 回填 / 孤儿回执。
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.core.capability_lease import LeaseScope  # noqa: E402
from tuan_cli.core.decision_dossier import (  # noqa: E402
    DecisionDossier, DecisionRecord, verify_dossier)
from tuan_cli.core.execution_gate import ExecutionGate  # noqa: E402

CTX = types.SimpleNamespace(session_id="s", workspace="", diagnostic=False,
                            benign=False)


def _gate() -> ExecutionGate:
    return ExecutionGate("s", workspace="")


# ------------------------------------------------------------ 主链裁决
def test_normal_allows_and_writes_decision_effect():
    g = _gate()
    d = g.before_tool("custom_probe", "{}", CTX)
    assert d.allowed and d.posture == "normal"
    g.after_tool("custom_probe", "OK")
    kinds = [x.kind for x in g.dossier.records()]
    assert kinds == ["decision", "effect"]
    assert g.verify()["ok"]


def test_posture_bleed_brakes_execution_and_requires_explicit_recovery():
    g = _gate()
    g.observe_bleed("audit_write_failed")
    g.observe_bleed("probe_timeout")
    assert g.posture.posture == "degraded"
    assert not g.before_tool("custom_probe", "{}", CTX).allowed
    assert g.before_tool("read_file", "{}", CTX).allowed  # benign 例外
    g.observe_bleed("guard_unwired")
    g.observe_bleed("isolation_degraded")
    assert g.posture.posture == "fail_closed"
    assert not g.before_tool("read_file", "{}", CTX).allowed
    diag = types.SimpleNamespace(**{**vars(CTX), "diagnostic": True})
    assert g.before_tool("read_file", "{}", diag).allowed
    assert g.verify()["ok"]
    # v100: 整窗姿态恢复须有审批决策锚 (不再是任意 reviewer 字符串)
    ap = g.authorize_recovery(
        reviewer="kino-koki",
        grant=g.delegation_root(("posture_recovery",)))
    assert g.recover(reason="人工复核", reviewer="kino-koki",
               approval=ap,
               evidence={"audit_write_ok": True, "probe_ok": True, "guard_wired": True,
                       "isolation_backend": "engine", "isolation_ok": True,
                       "evidence_chain_ok": True, "audit_replay_count": 0,
                       "audit_drop_count": 0, "freshness_state": "fresh",
                       "perception_health_status": "healthy",
                       "capability_status": "ready"}) == "normal"
    assert g.before_tool("custom_probe", "{}", CTX).allowed


def test_lease_only_binds_explicitly_issued_capability():
    g = _gate()
    # 未颁发: 不受阻 (兼容既有路径)
    assert g.before_tool("run_shell", "{}", CTX).allowed
    g.issue_lease("Bash", LeaseScope("", ""))
    assert g.before_tool("run_shell", "{}", CTX).allowed
    lease = next(iter(g.leases.active()))
    g.leases._transition(lease, "expired", "ttl exceeded")  # noqa: SLF001
    v = g.before_tool("run_shell", "{}", CTX)
    assert not v.allowed and v.renewal_required
    assert g.verify()["ok"]


def test_unknown_delegation_grant_is_denied():
    g = _gate()
    ctx = types.SimpleNamespace(**{**vars(CTX), "delegation_digest": "f" * 64})
    assert not g.before_tool("custom_probe", "{}", ctx).allowed
    root = g.delegation_root(("Bash", "Read"))
    ctx_ok = types.SimpleNamespace(**{**vars(CTX), "delegation_digest": root})
    assert g.before_tool("custom_probe", "{}", ctx_ok).allowed


def test_gate_exception_is_fail_closed_and_registers_bleed(monkeypatch):
    g = _gate()

    def boom(*_a: object, **_kw: object) -> object:
        raise RuntimeError("injected")

    monkeypatch.setattr(g, "_before", boom)
    v = g.before_tool("custom_probe", "{}", CTX)
    assert not v.allowed
    assert g.posture.posture == "degraded"  # guard_unwired 权重 4
    assert g.verify()["ok"]


# ------------------------------------------------------------ 证明包负例
def test_dossier_all_negative_cases():
    d = DecisionDossier("s")
    d.append("decision", tool="t", payload={"allowed": True}, ts=1.0)
    d.append("effect", tool="t", payload={"status": "ok"}, ts=2.0)
    rs = d.records()
    assert verify_dossier(rs, session_id="s")["ok"]
    assert not verify_dossier(list(reversed(rs)))["ok"]                 # 乱序/断链
    assert not verify_dossier(rs + [rs[-1]])["ok"]                     # 重放
    assert not verify_dossier(rs, session_id="other")["ok"]            # 跨会话
    tam = [DecisionRecord(**{**x.body(), "payload": {"x": 1}}) for x in rs]
    assert not verify_dossier(tam)["ok"]                               # 篡改
    back = list(rs)
    back[1] = DecisionRecord(**{**back[1].body(), "ts": 0.5})
    assert not verify_dossier(back)["ok"]                             # 回填
    assert not verify_dossier([rs[1]])["ok"]                          # 孤儿效果
    assert d.append("unknown_kind", tool="t") is None                 # 非法 kind
    assert d.append("effect", tool="t", ts=0.1) is None               # 倒填拒绝


def test_dossier_export_load_roundtrip(tmp_path):
    d = DecisionDossier("s")
    d.append("decision", tool="t", payload={"allowed": True}, ts=1.0)
    d.append("effect", tool="t", payload={"status": "ok"}, ts=2.0)
    p = tmp_path / "d.jsonl"
    d.export(p)
    v = verify_dossier(DecisionDossier.load(p), session_id="s")
    assert v["ok"] and v["head"] == d.head


# ------------------------------------------------------------ 主链真接线
def test_tool_executor_actually_calls_gate():
    from tuan_cli.core.tool_executor import ToolExecutor

    class Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: object, ctx: object) -> str:
            self.calls.append(name)
            return "OK"

    reg = Reg()
    msgs: list[dict] = []
    ex = ToolExecutor(registry=reg, messages=msgs)
    ctx = types.SimpleNamespace(session_id="s", workspace="", diagnostic=False)
    ex.execute_batch([{"id": "1", "function": {"name": "custom_probe",
                                               "arguments": "{}"}}], ctx)
    assert reg.calls == ["custom_probe"]
    assert ex._execution_gate is not None and ex._execution_gate is not False  # noqa: SLF001
    assert {"decision", "effect"} <= {x.kind for x in
                                      ex._execution_gate.dossier.records()}  # noqa: SLF001
    ex._execution_gate.observe_bleed("guard_unwired")  # noqa: SLF001
    ex.execute_batch([{"id": "2", "function": {"name": "custom_probe",
                                               "arguments": "{}"}}], ctx)
    assert reg.calls == ["custom_probe"]  # 真拦截, dispatch 未再调用
    assert msgs[-1]["status"] == "denied"
