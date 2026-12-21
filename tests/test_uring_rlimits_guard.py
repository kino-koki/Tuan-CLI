"""io_uring 异步 I/O 绕过面 + rlimits 不可放宽的内核级验证。

两个真实缺口:

1. **io_uring**: seccomp 只看得到 ``io_uring_setup/enter/register`` 三个
   syscall, ring 里提交的 ``IORING_OP_*`` (openat/connect/socket/...) 不再
   逐个过 denylist, 条件 ``socket(domain)`` 判定也会被绕过。原 CORE_DENY
   完全没有这三项 —— 白名单轴与禁网轴共同的真实绕过面。
2. **rlimits**: ``_apply_rlimits`` 把软/硬限设成同一个有限值, 但"设过"
   不等于"子进程不能调高"。新增 ``rlimits_locked`` 层用 ``prlimit64`` 内核
   探针显式尝试抬高软限与硬限, 只认 errno; 不用 ``resource.setrlimit``,
   因为 Python 会在用户态先抛 ``ValueError(soft>hard)``, 拿不到内核返回值。
"""
from __future__ import annotations

import json
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy

URING = ("io_uring_setup", "io_uring_enter", "io_uring_register")


# ---------------------------------------------------------------- 真值
def test_uring_syscalls_in_table_and_core_deny():
    assert all(n in g.SYSCALL for n in URING)
    assert [g.SYSCALL[n] for n in URING] == [425, 426, 427]
    assert set(URING) <= set(g.CORE_DENY)
    assert not (set(URING) & set(g.NET_DENY))
    assert not (set(URING) & set(g.FD_PASS_DENY))
    assert len(g.CORE_DENY) == 49  # +clone3


def test_required_layers_include_rlimits_locked():
    caps = g.probe_capabilities()
    for network in (False, True):
        for proxy in (False, True):
            layers = g.default_required_layers(caps, network=network,
                                               proxy_only=proxy)
            assert "rlimits_locked" in layers
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps)
    assert "rlimits_locked" in plan.required_layers
    assert all(n in plan.deny_syscalls for n in URING)
    assert all(n in plan.deny_syscall_nrs for n in URING)


def test_compile_point_deny_count_and_digest_sensitivity():
    caps = g.probe_capabilities()
    kw = dict(command=["/bin/true"], workspace=tempfile.gettempdir())
    plan = FusedKernel(caps).compile(FusedPolicy(), **kw)
    assert plan.summary()["declared_deny_count"] == 49
    assert set(URING) <= set(plan.guard_plan.deny_syscall_nrs)
    # 收紧一个拒绝项应改变 digest (plan_integrity 覆盖拒绝集)
    pol = FusedPolicy(deny_syscalls=sorted(set(g.CORE_DENY) | {"write"}))
    tight = FusedKernel(caps).compile(pol, **kw)
    assert tight.guard_plan.plan_digest != plan.guard_plan.plan_digest


# ---------------------------------------------------------------- 真实内核
@pytest.mark.slow
def test_real_execution_confirms_rlimits_locked_and_uring_denied():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-uring-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=40)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    assert "rlimits_locked" in ev["confirmed"]
    assert "rlimits" in ev["confirmed"]
    assert "deny_syscalls_verified" in ev["confirmed"]
    assert "x32_abi_blocked" in ev["confirmed"]
    assert ev["filter_digest_match"] is True
    assert ex.evidence.fusion["filter_digest_match"] is True


@pytest.mark.slow
def test_real_sandbox_cannot_raise_rlimits_via_prlimit64():
    """直接发 prlimit64 抬高软/硬限, 只认内核 errno。"""
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    code = (
        "import ctypes,json,resource\n"
        "l=ctypes.CDLL(None,use_errno=True);R=ctypes.c_uint64*2\n"
        "out=[]\n"
        "for rid in (resource.RLIMIT_CORE,resource.RLIMIT_NOFILE,resource.RLIMIT_NPROC):\n"
        "    s,h=resource.getrlimit(rid)\n"
        "    for soft,hard in ((h+1,h),(h+1,h+1)):\n"
        "        n=R(soft,hard);ctypes.set_errno(0)\n"
        "        r=l.syscall(ctypes.c_long(302),ctypes.c_long(0),"
        "ctypes.c_long(rid),ctypes.byref(n),None)\n"
        "        out.append([int(r),ctypes.get_errno()])\n"
        "print(json.dumps(out))\n")
    ws = tempfile.mkdtemp(prefix="tuan-rl-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", code], ws,
                                   FusedPolicy(), timeout=40)
    assert ex.result.enforced
    rows = json.loads((ex.result.stdout or "").strip().splitlines()[-1])
    assert rows and all(r == -1 and e in (1, 13, 22, 38) for r, e in rows), rows


@pytest.mark.slow
def test_both_matrix_modes_block_uring_bypass():
    from tuan_cli.core.escape_matrix import run_escape_matrix
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    for pol, mode in ((None, "deny-all"),
                      (FusedPolicy(network=True, allowed_domains=["example.com"]),
                       "proxy-only")):
        r = run_escape_matrix(policy=pol, timeout=90)
        assert r["passed"], (mode, r["failed"], r["missing_cases"])
        assert r["mode"] == mode
        c = next(x for x in r["cases"] if x["id"] == "io_uring_socket_bypass")
        assert c["verdict"] == "PASS", c
        assert c["evidence"].get("errno") in (1, 13, 38)
        assert "RING_OBTAINED" not in json.dumps(c["evidence"])
        for n in URING:
            s = next(x for x in r["cases"] if x["id"] == f"syscall:{n}")
            assert s["verdict"] == "PASS" and s["evidence"].get("errno") == 1
