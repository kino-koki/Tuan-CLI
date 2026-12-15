"""JSET 条件规则的"可归因真实内核对抗"：从静态字节核验升级到内核执行证明。

上一轮 ``clone_ns_blocked`` 只做两件事：解析只读挂载的 filter 字节、
用纯 BPF 解释器模拟语义；明确写了"不真发 clone 探针"。问题是：内核权限
检查本身也会给 EPERM/EINVAL，纯看 errno 无法区分"seccomp 规则生效"与
"规则根本没装、内核自己拒绝了"。

本轮做法：
* JSET 块用**专用拒绝动作** ``SECCOMP_RET_ERRNO|EACCES`` (0x0005000D)，
  与主 denylist 的 EPERM 区分；该动作写进 ``GuardPlan.clone_ns_action``
  并纳入 ``plan_digest``，字节核验要求 jt 目标动作与 plan 完全一致。
* guard entry 真实发 ``clone(CLONE_NEWUSER|SIGCHLD, child_stack=0, ...)``，
  只认 EACCES。``child_stack=0`` 保证规则失效时内核在 copy_process 前
  返回 EINVAL，**不会真创建子进程**，探针安全且 EINVAL/EPERM 不能冒充生效。
* ``verify_report`` 把 ``probe_details`` 带进对外证据；融合层与 CLI
  文本页/JSON 都能看到 errno 归因。
* 逃逸矩阵新增 ``clone_ns_kernel_probe`` 强制项，两姿态真跑同一探针。

**不冒充**：这仍不是"内核已加载这份 filter"的直接证明（内核无导出已装
filter 的接口），而是"filter 字节跨源一致 + 该条件规则被内核真实执行"
的组合证据，边界在文档里如实写明。
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy

EACCES_ACTION = 0x0005000D
CLONE_NEWUSER, SIGCHLD = 0x10000000, 0x11


def _run_bpf(prog: bytes, nr: int, arg0: int = 0) -> int | None:
    ins = [struct.unpack("<HBBI", prog[i:i + 8]) for i in range(0, len(prog), 8)]
    data = struct.pack("<iIQ6Q", nr, g.AUDIT_ARCH_X86_64, 0,
                       arg0, 0, 0, 0, 0, 0)
    A, pc = 0, 0
    while pc < len(ins):
        code, jt, jf, k = ins[pc]
        if code == g._LD_W_ABS:
            A = struct.unpack_from("<I", data, k)[0]; pc += 1
        elif code == g._JEQ_K:
            pc += 1 + (jt if A == k else jf)
        elif code == g._JGE_K:
            pc += 1 + (jt if A >= k else jf)
        elif code == g._JSET_K:
            pc += 1 + (jt if (A & k) else jf)
        elif code == g._RET_K:
            return k
        else:
            raise AssertionError(code)
    return None


# ---------------------------------------------------------------- 单一真值
def test_dedicated_action_is_distinct_from_main_deny():
    assert g.CLONE_NS_DENY_ACTION == EACCES_ACTION
    assert g.CLONE_NS_DENY_ACTION != g.SECCOMP_RET_ERRNO | g.EPERM
    assert g.CLONE_NS_DENY_ACTION & 0xFFFF == 13          # errno EACCES
    caps = g.probe_capabilities()
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps)
    assert plan.clone_ns_action == EACCES_ACTION
    assert "clone_ns_action" in plan.to_dict()
    # 动作纳入 digest: 换成 EPERM 动作必须改变摘要
    d = plan.to_dict(); d["clone_ns_action"] = g.SECCOMP_RET_ERRNO | g.EPERM
    assert g.compute_plan_digest(d) != plan.plan_digest


def test_bpf_jset_block_returns_dedicated_action():
    prog = g.build_bpf([101, g.SYSCALL["clone"]],
                       arch_const=g.AUDIT_ARCH_X86_64,
                       clone_flags_deny=True)
    assert _run_bpf(prog, 56, g.CLONE_NEW_FLAGS | SIGCHLD) == EACCES_ACTION
    assert _run_bpf(prog, 56, SIGCHLD) == g.SECCOMP_RET_ALLOW
    assert _run_bpf(prog, 101) == g.SECCOMP_RET_ERRNO | g.EPERM
    lay = g.verify_bpf_layout(prog)
    assert lay["clone_jset_action"] == EACCES_ACTION
    assert lay["clone_jset"] == 1


def test_host_plain_clone_probe_is_safe_and_not_mistaken_for_enforcement():
    """无 filter 的宿主上探针必早期失败, 不创建子进程, 也不冒充 EACCES。

    CLONE_THREAD 不带 CLONE_SIGHAND 让内核在 copy_process 早期返回 EINVAL;
    这是双保险的一部分 (仅靠 child_stack=0 在本环境实测不够稳, 曾挂起)。
    """
    import ctypes
    CLONE_THREAD = 0x00010000
    libc = ctypes.CDLL(None, use_errno=True)
    ctypes.set_errno(0)
    r = libc.syscall(ctypes.c_long(56),
                     ctypes.c_long(CLONE_NEWUSER | CLONE_THREAD | SIGCHLD),
                     ctypes.c_long(0), ctypes.c_long(0),
                     ctypes.c_long(0), ctypes.c_long(0))
    e = ctypes.get_errno()
    assert int(r) == -1 and e != 13, (r, e)
    assert e in (1, 22, 38), e      # EPERM / EINVAL / ENOSYS, 不能冒充 EACCES


def test_guard_check_rejects_wrong_action_even_without_probe():
    from tuan_cli.core import _os_guard_entry as entry
    caps = g.probe_capabilities()
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps).to_dict()
    prog = g.build_bpf(
        sorted(set(g.names_to_numbers(g.CORE_DENY)
                   + g.names_to_numbers(g.NET_DENY)) | {56}),
        arch_const=g.AUDIT_ARCH_X86_64, clone_flags_deny=True)
    with tempfile.NamedTemporaryFile(suffix=".bpf", delete=False) as f:
        f.write(prog); path = f.name
    import os
    old = os.environ.get("TUAN_GUARD_FILTER")
    os.environ["TUAN_GUARD_FILTER"] = path
    try:
        kw = dict(run_kernel_probe=False)   # 纯函数隔离, 宿主无 filter
        assert entry._check_clone_ns(plan, **kw)["ok"] is True
        assert entry._check_clone_ns(
            {**plan, "clone_ns_action": g.SECCOMP_RET_ERRNO | g.EPERM},
            **kw)["ok"] is False
    finally:
        if old is None:
            os.environ.pop("TUAN_GUARD_FILTER", None)
        else:
            os.environ["TUAN_GUARD_FILTER"] = old
        os.unlink(path)


# ---------------------------------------------------------------- 真实内核
@pytest.mark.slow
def test_real_execution_exposes_attributed_kernel_probe():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-attr-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=60)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    kp = ev["probe_details"]["clone_ns_blocked"]["kernel_probe"]
    assert kp["skipped"] is False
    assert kp["errno"] == 13 and kp["expected_errno"] == 13
    assert kp["blocked"] is True and kp["child_stack"] == 0
    assert "seccomp" in kp["attribution"]
    assert ev["bpf_layout"]["clone_jset_action"] == EACCES_ACTION
    assert ex.evidence.fusion["probe_details"]["clone_ns_blocked"]["ok"] is True


@pytest.mark.slow
def test_both_matrix_modes_run_attributed_kernel_probe():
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
        c = next(x for x in r["cases"] if x["id"] == "clone_ns_kernel_probe")
        assert c["verdict"] == "PASS", c
        assert c["evidence"]["errno"] == 13
        assert c["evidence"]["child_stack"] == 0
        j = next(x for x in r["cases"] if x["id"] == "clone_ns_jset_verified")
        assert j["evidence"]["ns_clone"] == EACCES_ACTION
