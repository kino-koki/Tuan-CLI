# -*- coding: utf-8 -*-
"""Agent 独特能力层变异回归: 每个方向的「放宽口径」都必须被判红。

覆盖 capability_lease / delegation_chain / rehearsal / posture_budget,
以及 check_agent_novelty 门禁自身的接线完整性。纯 stdlib + 临时目录, 不联网。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.core.capability_lease import (  # noqa: E402
    CapabilityLease, LeaseAuthority, LeaseScope, verify_lease_chain)
from tuan_cli.core.delegation_chain import (  # noqa: E402
    DelegationGrant, DelegationLedger, verify_chain)
from tuan_cli.core.posture_budget import PostureBudget  # noqa: E402
from tuan_cli.core.rehearsal import RehearsalEngine  # noqa: E402

SCOPE = LeaseScope("goal-A", "/tmp/ws", ("src/",), ("pypi.org",))


# ---------------------------------------------------------------- 能力租约
def test_lease_active_then_expires_by_ttl_and_idle():
    a = LeaseAuthority()
    a.issue("Bash", SCOPE, session_id="s", ttl_s=10, idle_s=100, max_uses=5, now=0.0)
    assert a.check("Bash", SCOPE, session_id="s", now=1.0).allowed
    v = a.check("Bash", SCOPE, session_id="s", now=11.0)
    assert not v.allowed and v.renewal_required and v.state == "expired"
    b = LeaseAuthority()
    b.issue("Read", SCOPE, session_id="s", ttl_s=100, idle_s=3, max_uses=5, now=0.0)
    assert not b.check("Read", SCOPE, session_id="s", now=4.0).allowed


def test_lease_never_crosses_session_or_widens_scope():
    a = LeaseAuthority()
    a.issue("Bash", SCOPE, session_id="s1", ttl_s=100, idle_s=100, now=0.0)
    assert not a.check("Bash", SCOPE, session_id="s2", now=1.0).allowed
    wider = LeaseScope("goal-A", "/tmp/ws", ("src/", "etc/"), ("pypi.org",))
    assert not a.check("Bash", wider, session_id="s1", now=1.0).allowed
    assert not a.check("Bash", LeaseScope("goal-B", "/tmp/ws", ("src/",)),
                       session_id="s1", now=1.0).allowed


def test_lease_exhaustion_and_goal_boundary_reclaim():
    a = LeaseAuthority()
    a.issue("Edit", SCOPE, session_id="s1", ttl_s=100, idle_s=100,
            max_uses=1, now=0.0)
    assert a.use("Edit", SCOPE, session_id="s1", now=1.0).allowed
    v = a.check("Edit", SCOPE, session_id="s1", now=2.0)
    assert not v.allowed and v.renewal_required
    b = LeaseAuthority()
    b.issue("Bash", SCOPE, session_id="s1", ttl_s=100, idle_s=100, now=0.0)
    assert b.active()
    assert b.on_goal_change(session_id="s1",
                            scope=LeaseScope("goal-C", "/tmp/ws"), now=1.0)
    assert not b.active()
    assert not b.on_session_end("s1")


def test_lease_chain_tamper_and_break_red():
    a = LeaseAuthority()
    a.issue("Bash", SCOPE, session_id="s1", ttl_s=100, idle_s=100, now=0.0)
    a.use("Bash", SCOPE, session_id="s1", now=1.0)
    chain = a.chain()
    assert verify_lease_chain(chain)["ok"]
    tam = list(chain)
    t = tam[-1]
    tam[-1] = CapabilityLease(**{**t.__dict__, "uses": t.uses + 7})
    assert not verify_lease_chain(tam)["ok"]
    assert not verify_lease_chain(chain[:-1] + [chain[0]])["ok"]


# ---------------------------------------------------------------- 委托链
def _ledger() -> tuple[DelegationLedger, DelegationGrant]:
    led = DelegationLedger(max_depth=3)
    root = led.root(("Bash", "Read", "Edit"), agent_id="root")
    return led, root


def test_delegation_monotonic_narrowing_and_ancestors():
    led, root = _ledger()
    l1 = led.delegate(root.digest, ("Bash", "Read"), agent_id="a")
    assert isinstance(l1, DelegationGrant)
    l2 = led.delegate(l1.digest, ("Read",), agent_id="b")
    assert isinstance(l2, DelegationGrant)
    assert l2.capabilities.issubset(l1.capabilities)
    assert l1.capabilities.issubset(root.capabilities)
    assert [g.agent_id for g in led.chain_to(l2.digest)] == ["root", "a", "b"]
    assert verify_chain(led.grants(), max_depth=3)["ok"]


def test_delegation_escalation_cycle_depth_forged_all_red():
    led, root = _ledger()
    l1 = led.delegate(root.digest, ("Bash",), agent_id="a")
    assert isinstance(l1, DelegationGrant)
    assert "capability escalation" in getattr(
        led.delegate(l1.digest, ("Bash", "Edit"), agent_id="b"), "reason", "")
    assert "unknown parent" in getattr(
        led.delegate("f" * 64, ("Bash",), agent_id="b"), "reason", "")
    shallow = DelegationLedger(max_depth=1)
    r = shallow.root(("Bash",), agent_id="r")
    d1 = shallow.delegate(r.digest, ("Bash",), agent_id="a")
    assert isinstance(d1, DelegationGrant)
    assert "max delegation depth" in getattr(
        shallow.delegate(d1.digest, ("Bash",), agent_id="b"), "reason", "")
    l2 = led.delegate(l1.digest, (), agent_id="c")
    assert isinstance(l2, DelegationGrant)
    assert "cycle" in getattr(led.delegate(l2.digest, (), agent_id="a"), "reason", "")


def test_delegation_chain_negative_cases():
    led, root = _ledger()
    l1 = led.delegate(root.digest, ("Bash", "Read"), agent_id="a")
    assert isinstance(l1, DelegationGrant)
    l2 = led.delegate(l1.digest, ("Read",), agent_id="b")
    assert isinstance(l2, DelegationGrant)
    grants = led.grants()
    assert verify_chain(grants, max_depth=3)["ok"]
    assert not verify_chain(list(reversed(grants)), max_depth=3)["ok"]
    assert not verify_chain(grants + [grants[-1]], max_depth=3)["ok"]
    tam = list(grants)
    g = tam[-1]
    tam[-1] = DelegationGrant(g.agent_id, g.capabilities | frozenset({"Edit"}),
                              g.depth, g.parent, g.purpose, g.seq, g.digest)
    assert not verify_chain(tam, max_depth=3)["ok"]


# ---------------------------------------------------------------- 反事实彩排
def test_rehearsal_shows_real_effects_without_touching_workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "keep.txt").write_text("original\n", encoding="utf-8")
    engine = RehearsalEngine(ws)
    payload = ("from pathlib import Path\n"
               "Path('keep.txt').write_text('changed\\n')\n"
               "Path('NEW.txt').write_text('new\\n')\n")
    rep = engine.rehearse((sys.executable, "-c", payload), timeout=30)
    assert rep.real_workspace_untouched and rep.restored
    assert (ws / "keep.txt").read_text(encoding="utf-8") == "original\n"
    assert not (ws / "NEW.txt").exists()
    assert "keep.txt" in rep.modified and "NEW.txt" in rep.created
    assert rep.before_digest != rep.after_digest
    assert rep.sealed().digest == rep.digest
    assert rep.verdict()["surprising"] and rep.verdict()["effect_count"] == 2


def test_rehearsal_quiet_case_and_network_intent(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    engine = RehearsalEngine(ws)
    quiet = engine.rehearse((sys.executable, "-c", "pass"), timeout=30)
    assert quiet.verdict()["effect_count"] == 0
    assert quiet.before_digest == quiet.after_digest
    net = engine.rehearse((sys.executable, "-c", "pass", "curl https://example.com"),
                          timeout=30)
    assert "curl" in net.network_intent


# ---------------------------------------------------------------- 姿态预算
def test_posture_escalates_and_requires_explicit_recovery():
    b = PostureBudget(degraded_at=4.0, fail_closed_at=9.0,
                      window_s=100.0, clock=lambda: 0.0)
    assert b.gate().allowed
    b.observe("audit_write_failed", now=1.0)
    b.observe("probe_timeout", now=1.5)
    assert b.posture == "degraded"
    assert not b.gate(is_benign=False, now=2.0).allowed
    assert b.gate(is_benign=True, now=2.0).allowed
    b.observe("isolation_degraded", now=3.0)
    b.observe("guard_unwired", now=3.5)
    assert b.posture == "fail_closed"
    assert not b.gate(is_benign=True, now=4.0).allowed
    assert b.gate(is_diagnostic=True, now=4.0).allowed
    assert b.score(now=1000.0) == 0 and b.posture == "fail_closed"
    assert b.verify_chain()["ok"]
    assert b.recover(reason="人工复核: 子系统恢复", reviewer="kino-koki",
               now=5.0, evidence={"audit_write_ok": True, "probe_ok": True, "guard_wired": True,
                       "isolation_backend": "engine", "isolation_ok": True,
                       "evidence_chain_ok": True, "audit_replay_count": 0,
                       "audit_drop_count": 0, "freshness_state": "fresh",
                       "perception_health_status": "healthy",
                       "capability_status": "ready"}) == "normal"
    assert b.gate(is_benign=False, now=6.0).allowed


def test_posture_unknown_signal_conservative_and_chain_tamper_red():
    b = PostureBudget(degraded_at=4.0, fail_closed_at=9.0, clock=lambda: 0.0)
    b.observe("totally_new_kind", now=1.0)
    assert b.posture == "degraded"
    saved = [dict(x) for x in b.chain()]
    saved[-1]["digest"] = "0" * 64
    b._chain = saved  # noqa: SLF001 - 变异负例
    assert not b.verify_chain()["ok"]
    with pytest.raises(ValueError):
        b.recover(reason="   ")


# ---------------------------------------------------------------- 门禁接线
def test_gate_script_json_contract():
    import subprocess
    r = subprocess.run([sys.executable, "scripts/check_agent_novelty.py", "--json"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(r.stdout)
    assert d["ok"] is True, d["missing"]
    for k in ("leases", "delegation", "rehearsal", "posture", "wiring"):
        assert d[k]["ok"], (k, [x for x, v in d[k].items() if x != "ok" and v is False])
