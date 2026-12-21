"""资源轴"真实生效"验证: 从"设过/不能放宽"推进到"内核真的会拒绝"。

上一轮已有 ``rlimits``（设过）与 ``rlimits_locked``（prlimit64 不能调高），
但仍缺最后一环：内核是否真的会拒绝超额动作。且 ``RLIMIT_FSIZE`` 原先
只是**从宿主继承**的 1GB 硬限碰巧生效，换台宿主就等于没有文件尺寸上限。

本轮把 fsize 显式写进默认计划（256MB），并新增
``resource_limits_effective`` 必需层：在 guard entry 里对 nproc/nofile/fsize
各做一次真实内核对抗，只认 EAGAIN / EMFILE / EFBIG；逃逸矩阵同步加 3 个
强制项。``RLIMIT_CORE=0`` 需要故意崩溃才能验证，如实跳过且不宣称已证实。
"""
from __future__ import annotations

import json
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy

RESOURCE_CASES = ("resource_fork_cap", "resource_fd_cap",
                  "resource_fsize_cap")


# ---------------------------------------------------------------- 单一真值
def test_default_plan_declares_fsize_explicitly():
    caps = g.probe_capabilities()
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps)
    assert "fsize" in plan.rlimits
    assert plan.rlimits["fsize"] == 256 * 1024 * 1024
    assert "resource_limits_effective" in plan.required_layers
    assert "rlimits_locked" in plan.required_layers
    # 拒绝集单一真值: 49 个 (含 clone3 整类拒)
    assert len(plan.deny_syscalls) == 49


def test_required_layers_include_resource_effectiveness_on_all_axes():
    caps = g.probe_capabilities()
    for network in (False, True):
        for proxy in (False, True):
            for fs_mode in ("workspace-write", "read-only"):
                layers = g.default_required_layers(
                    caps, network=network, fs_mode=fs_mode, proxy_only=proxy)
                assert "resource_limits_effective" in layers
                assert "rlimits_locked" in layers


def test_compile_point_carries_rlimits_into_plan_and_profile():
    caps = g.probe_capabilities()
    kw = dict(command=["/bin/true"], workspace=tempfile.gettempdir())
    pol = FusedPolicy(max_memory_mb=512, max_cpu_seconds=30)
    plan = FusedKernel(caps).compile(pol, **kw)
    rl = plan.guard_plan.rlimits
    assert rl["fsize"] == 256 * 1024 * 1024
    assert rl["as"] == 512 * 1024 * 1024 and rl["cpu"] == 30
    # 改资源轴必须改变 digest (plan_integrity 覆盖 rlimits)
    other = FusedKernel(caps).compile(
        FusedPolicy(max_cpu_seconds=31), **kw)
    assert other.guard_plan.plan_digest != plan.guard_plan.plan_digest


# ---------------------------------------------------------------- 真实内核
@pytest.mark.slow
def test_real_execution_confirms_resource_layer():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-resaxis-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=60)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    for layer in ("rlimits", "rlimits_locked", "resource_limits_effective",
                  "plan_integrity", "deny_syscalls_verified"):
        assert layer in ev["confirmed"]
    assert ex.evidence.fusion["filter_digest_match"] is True


@pytest.mark.slow
def test_both_matrix_modes_include_real_resource_probes():
    from tuan_cli.core.escape_matrix import run_escape_matrix
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    cases = [
        (None, "deny-all"),
        (FusedPolicy(network=True, allowed_domains=["example.com"]),
         "proxy-only"),
    ]
    for pol, mode in cases:
        r = run_escape_matrix(policy=pol, timeout=90)
        assert r["passed"], (mode, r["failed"], r["missing_cases"])
        assert r["mode"] == mode
        assert r["total"] >= 60
        for cid in RESOURCE_CASES:
            c = next(x for x in r["cases"] if x["id"] == cid)
            assert c["verdict"] == "PASS", (cid, c)
        e = {c["id"]: c["evidence"] for c in r["cases"]}
        assert e["resource_fork_cap"]["errno"] == 11        # EAGAIN
        assert e["resource_fd_cap"]["errno"] in (23, 24)    # ENFILE/EMFILE
        assert e["resource_fsize_cap"]["errno"] == 27       # EFBIG
        assert e["resource_fsize_cap"]["soft"] == 256 * 1024 * 1024
        assert "resource_limits_effective" in r["kernel"]["confirmed"]


@pytest.mark.slow
def test_core_limit_is_honestly_not_claimed():
    """RLIMIT_CORE=0 没有崩溃探针, 不得被计入"已证实"的证据。"""
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    from tuan_cli.core import _os_guard_entry as entry
    plan = {"rlimits": {"core": 0}}
    r = entry._check_resource_limits_effective(plan)
    assert r["evidence"]["core"]["skipped"] is True
    assert r["verified"] == []
    assert r["ok"] is False      # 没有可证实轴就绝不自称生效
