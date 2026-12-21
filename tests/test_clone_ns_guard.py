"""clone(CLONE_NEW*) 条件拒绝 + clone3 整类拒的内核级证据链。

真实缺口: ``clone`` 是 fork 的实现, 不能整类进 denylist（否则普通 fork
与资源轴探针都会失效）；但带 ``CLONE_NEWUSER/NEWNS/NEWPID/NEWNET/...``
的调用可能被用来在沙箱内再建 namespace 做纵深逃逸。已有 userns/caps
drop/NNP 与 seccomp 拒 unshare/setns, 但 clone 本身一直是开口。

方案:
* ``build_bpf`` 新增 ``clone_flags_deny`` 块：``JSET`` 判 args[0] 的
  CLONE_NEW* 位，命中跳拒绝动作，普通 clone/fork 放行。
* ``clone3(435)`` 的 flags 藏在用户态 ``struct clone_args*`` 里，classic
  BPF 只看到指针 → 整类进 CORE_DENY，由 deny_syscalls_verified 实探针。
* ``clone_ns_blocked`` 必需层：guard entry 在沙箱内解析只读挂载的 filter
  字节，核验 JEQ(clone) 分支 → LD(args[0]) → JSET(掩码与 plan 一致) →
  jt 落到拒绝类 RET / jf 落到 ALLOW；provider 跨源比对 sha256。
* 逃逸矩阵 ``clone_ns_jset_verified`` 项用纯 BPF 解释器模拟
  ``seccomp_data(nr=56, args[0]=mask|SIGCHLD)`` 与普通 flags，只认字节
  语义；``syscall:clone3`` 项真实调用拿 EPERM。

**如实边界**: 不真发 clone 做沙箱内探针（一旦规则失效就会真的创建进程）。
clone3 / unshare / setns 的整类拒绝由 deny_syscalls_verified 真实实探针承担，
本层只证明 JSET 条件规则的字节进了这次执行，不冒充已发过 clone 探针。
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy

CLONE = 56
CLONE3 = 435
SIGCHLD = 0x11
ARCH = g.AUDIT_ARCH_X86_64


def _run_bpf(prog: bytes, nr: int, arg0: int = 0,
             arch: int = ARCH) -> int | None:
    ins = [struct.unpack("<HBBI", prog[i:i + 8]) for i in range(0, len(prog), 8)]
    data = struct.pack("<iIQ6Q", nr, arch, 0, arg0, 0, 0, 0, 0, 0)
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
            raise AssertionError(f"未预期指令 0x{code:X}")
    return None


# ---------------------------------------------------------------- 真值
def test_clone_flags_mask_is_int_and_covers_all_new_flags():
    assert isinstance(g.CLONE_NEW_FLAGS, int)
    for bit in (0x00020000, 0x02000000, 0x04000000, 0x08000000,
                0x10000000, 0x20000000, 0x40000000):
        assert g.CLONE_NEW_FLAGS & bit
    assert g.SYSCALL["clone"] == CLONE and g.SYSCALL["clone3"] == CLONE3
    assert "clone3" in g.CORE_DENY and "clone" not in g.CORE_DENY
    assert len(g.CORE_DENY) == 49


def test_required_layers_include_clone_ns_blocked():
    caps = g.probe_capabilities()
    for network in (False, True):
        for proxy in (False, True):
            assert "clone_ns_blocked" in g.default_required_layers(
                caps, network=network, proxy_only=proxy)
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps)
    assert plan.clone_ns_nr == CLONE
    assert plan.clone_new_flags == g.CLONE_NEW_FLAGS
    assert "clone_ns_blocked" in plan.required_layers
    assert "clone3" in plan.deny_syscall_nrs
    assert "clone" not in plan.deny_syscall_nrs


# ---------------------------------------------------------------- BPF 语义
def test_jset_denies_new_namespace_clone_but_allows_plain_fork():
    prog = g.build_bpf([101, CLONE], arch_const=ARCH,
                       deny_action=g.SECCOMP_RET_ERRNO | g.EPERM,
                       clone_flags_deny=True)
    DENY, ALLOW = g.SECCOMP_RET_ERRNO | g.EPERM, g.SECCOMP_RET_ALLOW
    # JSET 块用专用 EACCES 动作, 让真实内核探针的 errno 可归因 (≠主 EPERM)
    JACTION = g.CLONE_NS_DENY_ACTION
    assert _run_bpf(prog, CLONE, g.CLONE_NEW_FLAGS | SIGCHLD) == JACTION
    for bit in (0x10000000, 0x00020000, 0x40000000):
        assert _run_bpf(prog, CLONE, bit | SIGCHLD) == JACTION
    assert _run_bpf(prog, CLONE, 0x00000120) == ALLOW   # 普通 fork flags
    assert _run_bpf(prog, 101) == DENY
    assert _run_bpf(prog, 1024) == ALLOW
    assert _run_bpf(prog, 101 | g.X32_SYSCALL_BIT) == DENY
    lay = g.verify_bpf_layout(prog)
    assert lay["clone_jset"] == 1 and lay["deny_comparisons"] == 1


def test_jset_and_socket_domain_blocks_coexist():
    prog = g.build_bpf([41, CLONE, 101], arch_const=ARCH,
                       deny_action=g.SECCOMP_RET_ERRNO | g.EPERM,
                       socket_domain_deny=True, clone_flags_deny=True)
    DENY, ALLOW = g.SECCOMP_RET_ERRNO | g.EPERM, g.SECCOMP_RET_ALLOW
    assert _run_bpf(prog, 41, g.AF_UNIX) == ALLOW
    assert _run_bpf(prog, 41, g.AF_INET) == DENY
    assert _run_bpf(prog, CLONE, g.CLONE_NEW_FLAGS) == g.CLONE_NS_DENY_ACTION
    assert _run_bpf(prog, CLONE, SIGCHLD) == ALLOW
    assert _run_bpf(prog, 101) == DENY
    lay = g.verify_bpf_layout(prog)
    assert lay["clone_jset"] == 1 and lay["deny_comparisons"] == 1
    assert lay["allow_ret"] == 3


def test_jset_off_keeps_plain_denylist_behavior():
    prog = g.build_bpf([101, CLONE], arch_const=ARCH,
                       clone_flags_deny=False)
    assert g.verify_bpf_layout(prog)["clone_jset"] == 0
    # 关闭条件块时 clone 若仍在编号集里就是普通拒绝项 (整类拒),
    # 这正是不能用它当"普通 fork 放行"方案的原因, 如实验证而非假设
    assert _run_bpf(prog, CLONE, g.CLONE_NEW_FLAGS) == \
           g.SECCOMP_RET_ERRNO | g.EPERM


def test_guard_check_detects_mask_mismatch():
    """plan 掩码被换成 0 时, 字节核验必须 FAIL (不拿声明冒充证据)。"""
    from tuan_cli.core import _os_guard_entry as entry
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    # 真实执行产生一份挂载 filter 字节, 再直接复用该字节做纯函数测试
    ws = tempfile.mkdtemp(prefix="tuan-cloneck-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "pass"], ws,
                                   FusedPolicy(), timeout=40)
    assert ex.result.enforced
    plan = ex.plan.guard_plan.to_dict()
    # entry 读的是 env 指定的挂载路径; 这里把真实字节写一份临时文件
    prog = g.build_bpf(
        sorted(set(g.names_to_numbers(g.CORE_DENY)
                   + g.names_to_numbers(g.NET_DENY)) | {CLONE}),
        arch_const=ARCH, clone_flags_deny=True)
    with tempfile.NamedTemporaryFile(suffix=".bpf", delete=False) as f:
        f.write(prog); path = f.name
    import os
    old = os.environ.get("TUAN_GUARD_FILTER")
    os.environ["TUAN_GUARD_FILTER"] = path
    try:
        # 宿主侧无 seccomp filter, 纯函数单元测试显式隔离真实内核探针
        kw = dict(run_kernel_probe=False)
        good = entry._check_clone_ns(plan, **kw)
        assert good["ok"] is True, good
        bad = entry._check_clone_ns({**plan, "clone_new_flags": 0}, **kw)
        assert bad["ok"] is False
        bad2 = entry._check_clone_ns({**plan, "clone_ns_nr": 999}, **kw)
        assert bad2["ok"] is False
        bad3 = entry._check_clone_ns({**plan, "clone_ns_action": 0}, **kw)
        assert bad3["ok"] is False
    finally:
        if old is None:
            os.environ.pop("TUAN_GUARD_FILTER", None)
        else:
            os.environ["TUAN_GUARD_FILTER"] = old
        os.unlink(path)


# ---------------------------------------------------------------- 真实内核
@pytest.mark.slow
def test_real_execution_confirms_clone_ns_layer():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-clonereal-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=60)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    for layer in ("clone_ns_blocked", "x32_abi_blocked",
                  "deny_syscalls_verified", "plan_integrity"):
        assert layer in ev["confirmed"]
    assert ev["filter_digest_match"] is True
    assert ev["bpf_layout"]["clone_jset"] == 1
    assert ex.evidence.fusion["filter_digest_match"] is True


@pytest.mark.slow
def test_both_matrix_modes_verify_jset_semantics_and_clone3():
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
        c = next(x for x in r["cases"] if x["id"] == "clone_ns_jset_verified")
        assert c["verdict"] == "PASS", c
        assert c["evidence"]["mask"] == g.CLONE_NEW_FLAGS
        assert c["evidence"]["plain_clone"] == g.SECCOMP_RET_ALLOW
        assert c["evidence"]["deny_ok"] is True
        s = next(x for x in r["cases"] if x["id"] == "syscall:clone3")
        assert s["verdict"] == "PASS" and s["evidence"]["errno"] == 1
        assert "clone_ns_blocked" in r["kernel"]["confirmed"]
