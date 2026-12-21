"""aarch64 / asm-generic syscall 编号表: 从"缺表 fail-closed"到"配对真值可用"。

上一轮修架构错配时, aarch64 尽管有 AUDIT_ARCH 常量也一律 fail-closed,
理由是"缺 aarch64 syscall 编号表" —— 那是正确的降级, 但也是真实能力缺口。
本轮把 Linux UAPI ``/usr/include/asm-generic/unistd.h`` 的通用 ABI 表
(aarch64/riscv64 等共用) 解析后内嵌, 并做三件事:

* ``SYSCALL_TABLES`` 让 arch 常量、编号表、本次进程加载的表三者同源;
* ``GuardPlan.probe_syscalls`` 把 guard entry 自检探针的硬编码 x86_64 号
  换成架构真值 (纳入 plan_digest, 换号即被发现);
* ``uapi_consistency()`` 用本机 UAPI 头逐项复算内嵌表, 不拿内嵌数据
  冒充内核 ABI。

**如实边界**: 补齐编号表不等于"aarch64 沙箱在本机已验证"。本机是
x86_64, 模拟 aarch64 探测仍必须 fail-closed (加载的表与 machine 不一致),
真机 aarch64 上的 bwrap/userns/seccomp_fd 等能力仍要各自真实探测。
x86 专有 4 个 syscall (create_module/get_kernel_syms/iopl/ioperm) 在
通用 ABI 里本就不存在, ``names_to_numbers`` 忽略它们是正确行为, 不补假号。
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile

import pytest

from tuan_cli.core import _os_guard_entry as entry
from tuan_cli.core import os_guard as g
from tuan_cli.core import syscall_tables as st
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy


def _run_bpf(prog: bytes, nr: int, arg0: int = 0,
             arch: int = g.AUDIT_ARCH_AARCH64) -> int | None:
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
            raise AssertionError(code)
    return None


# ---------------------------------------------------------------- UAPI 真值
def test_embedded_table_matches_uapi_header():
    d = st.uapi_consistency()
    assert d["available"], "本机应有 asm-generic UAPI 头用于复算"
    assert d["embedded_entries"] == st.UAPI_DEFINE_COUNT == 316
    assert d["header_entries"] == d["embedded_entries"]
    assert d["mismatches"] == [] and d["ok"] is True


def test_aarch64_table_covers_deny_set():
    a = g.SYSCALL_TABLES["aarch64"]
    assert a is st.ASM_GENERIC_SYSCALLS
    names = set(g.CORE_DENY) | set(g.NET_DENY) | set(g.FD_PASS_DENY) | {
        "clone", "clone3", "socket", "landlock_create_ruleset",
        "landlock_add_rule", "landlock_restrict_self"}
    missing = sorted(n for n in names if n not in a)
    # 只有 x86 专有 syscall 允许缺席, 不能拿别的号冒充
    assert missing == ["create_module", "get_kernel_syms", "ioperm", "iopl"]
    assert all(n in a for n in g.PROBE_SYSCALLS), g.PROBE_SYSCALLS
    assert (a["ptrace"], a["clone"], a["clone3"], a["prctl"],
            a["capset"], a["prlimit64"]) == (117, 220, 435, 167, 91, 261)


def test_two_tables_are_distinct_and_arch_constants_paired():
    x, a = g.SYSCALL_TABLES["x86_64"], g.SYSCALL_TABLES["aarch64"]
    assert x is not a and x["ptrace"] == 101 and a["ptrace"] == 117
    assert g.AUDIT_ARCH_BY_MACHINE["x86_64"] == g.AUDIT_ARCH_X86_64
    assert g.AUDIT_ARCH_BY_MACHINE["aarch64"] == g.AUDIT_ARCH_AARCH64
    assert g.SYSCALL_ARCH in g.SYSCALL_TABLES
    assert g.SYSCALL is g.SYSCALL_TABLES[g.SYSCALL_ARCH]


def test_simulated_aarch64_still_fails_closed():
    """本机加载的是 x86_64 表; 即使 aarch64 表已备, 模拟也不许混用。"""
    if g.SYSCALL_ARCH != "x86_64":
        pytest.skip("本机非 x86_64")
    c, ok, detail = g.audit_arch_for("aarch64")
    assert c == g.AUDIT_ARCH_AARCH64 and ok is False
    assert "编号表" in detail and "fail-closed" in detail
    assert g.audit_arch_for("x86_64")[1] is True
    assert g.audit_arch_for("riscv64")[1] is False


def test_syscall_table_posture_exposes_uapi_evidence():
    p = g.syscall_table_posture()
    assert p["syscall_arch"] == g.SYSCALL_ARCH
    assert p["tables"] == ["aarch64", "x86_64"]
    assert p["uapi_checked"] and p["uapi_matches"] and not p["uapi_mismatches"]
    s = g.hardening_summary(g.probe_capabilities(), network=False)
    assert s["syscall_tables"] == p
    assert len(s["layers"]) == 7        # 顶层附加面不挤进既有 7 层契约


# ---------------------------------------------------------------- BPF 语义
def test_aarch64_filter_uses_aarch64_numbers_not_x86_ones():
    a = g.SYSCALL_TABLES["aarch64"]
    prog = g.build_bpf([a["ptrace"], a["clone3"]],
                       arch_const=g.AUDIT_ARCH_AARCH64,
                       clone_flags_deny=False)
    DENY, ALLOW = g.SECCOMP_RET_ERRNO | g.EPERM, g.SECCOMP_RET_ALLOW
    assert _run_bpf(prog, 117) == DENY        # aarch64 ptrace
    assert _run_bpf(prog, 101) == ALLOW       # 101 在 aarch64 是别的 syscall
    assert _run_bpf(prog, 435) == DENY        # clone3
    assert _run_bpf(prog, 117,
                    arch=g.AUDIT_ARCH_X86_64) == g.SECCOMP_RET_KILL_PROCESS
    lay = g.verify_bpf_layout(prog)
    assert lay["arch_kill"] and lay["deny_comparisons"] == 2


# ---------------------------------------------------------------- 探针号注入
def test_probe_code_injects_arch_true_numbers():
    ps = {n: g.SYSCALL_TABLES["aarch64"][n] for n in g.PROBE_SYSCALLS}
    nrs = entry._probe_nrs({"probe_syscalls": ps})
    assert nrs == {"NR_PTRACE": 117, "NR_CLONE": 220, "NR_PRCTL": 167,
                   "NR_CAPSET": 91, "NR_PRLIMIT64": 261}
    code = entry._probe_code({"probe_syscalls": ps},
                             "import json;print(json.dumps(NR_PTRACE),flush=True)")
    import subprocess
    p = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=20)
    assert p.returncode == 0 and p.stdout.strip() == "117"
    # 旧 plan 无 probe_syscalls 时回退 x86_64 号 (兼容, 本机语义不变)
    assert entry._probe_nrs()["NR_PTRACE"] == 101
    assert entry._probe_nrs({})["NR_PRCTL"] == 157


def test_plan_probe_syscalls_are_digest_sensitive():
    caps = g.probe_capabilities()
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps)
    assert plan.probe_syscalls == {
        n: g.SYSCALL[n] for n in g.PROBE_SYSCALLS}
    d = plan.to_dict()
    d["probe_syscalls"] = {**plan.probe_syscalls, "prctl": 167}
    assert g.compute_plan_digest(d) != plan.plan_digest


@pytest.mark.slow
def test_real_execution_still_confirms_all_layers():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-archreal-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=60)
    assert ex.result.enforced, ex.evidence.to_dict()
    # secrets_hidden 随宿主敏感目录状态动态计入必需层, 不硬编码层数:
    # 契约是"所有 required 层都被证实", 而不是某个固定数字。
    req = set(ex.plan.guard_plan.required_layers)
    assert set(ex.evidence.confirmed) == req
    assert {"seccomp", "plan_integrity", "exec_domain_verified",
            "no_self_relaxation", "clone_ns_blocked"} <= req
    assert ex.plan.guard_plan.probe_syscalls["prctl"] == (
        157 if g.SYSCALL_ARCH == "x86_64" else 167)
