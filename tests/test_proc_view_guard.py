"""宿主 /proc/1 视图的内核挂载层遮蔽 + 自检证实。

历史边界: 外层容器禁止 bwrap --proc 时 /proc 是宿主只读视图, 逃逸矩阵只能把
/proc/1 列为信息项。本轮由编译点用 tmpfs 覆盖常驻的 /proc/1, guard entry 在
沙箱内复核 cmdline 不可读, 该信息项升级为强制项。

如实边界: 全量 pid 快照逐个 --tmpfs 会因短命 pid 目录消失让 bwrap 启动失败,
且沙箱新 pid 目录仍会出现; 所以只覆盖稳定的 /proc/1, 其余宿主 pid 仍可见。
"""
from __future__ import annotations

import os
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy


def test_stable_host_proc_pids_is_conservative():
    pids = g.stable_host_proc_pids()
    assert pids == [] or pids == ["1"]
    assert all(p.isdigit() for p in pids)


def test_make_plan_adds_layer_only_when_no_independent_proc():
    caps = g.probe_capabilities()
    kw = dict(argv=["/bin/true"], workspace=tempfile.gettempdir(),
              network=False, caps=caps)
    base = g.make_plan(**kw)
    covered = g.make_plan(**kw, hidden_proc_pids=["1"])
    if caps.proc_mount:
        assert covered.hidden_proc_pids == []
        assert "proc_view_hidden" not in covered.required_layers
    else:
        assert covered.hidden_proc_pids == ["1"]
        assert "proc_view_hidden" in covered.required_layers
        assert "proc_view_hidden" not in base.required_layers
    # 非法 pid 名不得混进计划
    dirty = g.make_plan(**kw, hidden_proc_pids=["1", "../../etc", "abc"])
    assert dirty.hidden_proc_pids == ([] if caps.proc_mount else ["1"])


def test_plan_digest_is_sensitive_to_proc_coverage():
    caps = g.probe_capabilities()
    if caps.proc_mount:
        pytest.skip("本机可挂独立 /proc, 无需快照覆盖")
    kw = dict(argv=["/bin/true"], workspace=tempfile.gettempdir(),
              network=False, caps=caps)
    a = g.make_plan(**kw)
    b = g.make_plan(**kw, hidden_proc_pids=["1"])
    assert a.plan_digest != b.plan_digest
    assert a.hidden_proc_pids != b.hidden_proc_pids


def test_compile_point_is_single_source_of_truth():
    caps = g.probe_capabilities()
    plan = FusedKernel(caps).compile(FusedPolicy(), ["/bin/true"],
                                     tempfile.gettempdir())
    assert plan.guard_plan.hidden_proc_pids == plan.profile.hidden_proc_pids
    if not caps.proc_mount:
        assert plan.summary().get("proc_pids_covered") == len(
            plan.guard_plan.hidden_proc_pids)
        assert any(a.get("action") == "host_proc_view_hidden" for a in plan.audit)


@pytest.mark.slow
def test_real_execution_confirms_proc_view_layer():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    code = ("import os,json;print(json.dumps({"
            "'p1':os.path.exists('/proc/1/cmdline'),"
            "'self_status':os.path.exists('/proc/self/status'),"
            "'ns':os.path.exists('/proc/self/ns/user')}))")
    ws = tempfile.mkdtemp(prefix="tuan-procview-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", code], ws,
                                   FusedPolicy(), timeout=40)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    assert "plan_integrity" in ev["confirmed"]
    assert "deny_syscalls_verified" in ev["confirmed"]
    if not caps.proc_mount:
        assert "proc_view_hidden" in ev["confirmed"]
        assert ex.evidence.codex_axis["proc_view_hidden"] is True
        assert ex.evidence.codex_axis["proc_pids_covered"] >= 1
        out = ex.result.stdout.strip().splitlines()[-1]
        import json
        d = json.loads(out)
        assert d["p1"] is False, d       # 宿主 init cmdline 不可读
        assert d["self_status"] and d["ns"]  # helper 自检所需视图仍在


@pytest.mark.slow
def test_escape_matrix_proc1_is_enforced_not_informational():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    from tuan_cli.core.escape_matrix import run_escape_matrix
    r = run_escape_matrix(timeout=90)
    assert r["passed"]
    proc = next(c for c in r["cases"] if c["id"] == "proc1_view")
    assert proc["verdict"] == "PASS"
    assert proc["evidence"].get("cmdline_readable") is False
    assert "proc1_view" not in r["informational"]
