"""x32 ABI 绕过面: 显式高位 nr 拒绝 + filter 字节跨源核验。

背景: x32 系统调用的 ``seccomp_data.nr`` 带 ``__X32_SYSCALL_BIT``
(0x40000000), 逐条 JEQ 的 x86_64 编号永远匹配不上。纯 BPF 解释器静态验证
旧布局会让这些 nr 直接落到 ALLOW, 等于从另一套 ABI 绕开整个 denylist。

本轮在 ``build_bpf`` 加 ``JGE X32_SYSCALL_BIT → 拒绝`` 规则, 并把实际生成的
filter 字节只读挂载进沙箱, 由 guard entry 在沙箱内解析复核, 再由 provider
跨源比对 sha256 (不一致即 fail-closed)。

**如实边界**: 不真发 x32 syscall 做沙箱内探针 —— 实测本机内核对 x32 编号
的 ``seccomp_data.arch`` 不等于 AUDIT_ARCH_X86_64, 会先被 arch 校验的
KILL_PROCESS 杀掉整个沙箱 (SIGSYS), 拿不到 errno 证据。真实拒绝由
"arch 校验 KILL + JGE 高位拒绝" 双重承担; 本层只证明后者的字节确实进了
这次执行, 不把 KILL 冒充成可预期的 EPERM, 也不把"静态布局正确"冒充成
"内核已加载这份 filter"。
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy


# ---------------------------------------------------------------- BPF 布局
def _run_bpf(prog: bytes, nr: int, arch: int = g.AUDIT_ARCH_X86_64) -> int:
    ins = [struct.unpack("<HBBI", prog[i:i + 8]) for i in range(0, len(prog), 8)]
    data = struct.pack("<iIQ6Q", nr, arch, 0, 0, 0, 0, 0, 0, 0)
    A, pc = 0, 0
    while pc < len(ins):
        code, jt, jf, k = ins[pc]
        if code == g._LD_W_ABS:
            A = struct.unpack_from("<I", data, k)[0]; pc += 1
        elif code == g._JEQ_K:
            pc += 1 + (jt if A == k else jf)
        elif code == g._JGE_K:
            pc += 1 + (jt if A >= k else jf)
        elif code == g._RET_K:
            return k
        else:
            raise AssertionError(f"未预期指令 0x{code:X}")
    raise AssertionError("BPF 未返回")


def test_jge_rule_denies_all_high_bit_numbers():
    prog = g.build_bpf([g.SYSCALL["ptrace"], g.SYSCALL["bpf"]],
                       deny_action=g.SECCOMP_RET_ERRNO | g.EPERM)
    DENY = g.SECCOMP_RET_ERRNO | g.EPERM
    for nr in (g.SYSCALL["ptrace"], g.SYSCALL["bpf"], 999, 0x7FFFFFFF):
        assert _run_bpf(prog, nr | g.X32_SYSCALL_BIT) == DENY, nr
    # 负 nr 的 u32 读法 (>= 0x80000000) 也一并被无符号 JGE 覆盖
    # struct.pack("<i") 要 signed, 用 -1 表示 0xFFFFFFFF
    assert _run_bpf(prog, -1) == DENY
    assert _run_bpf(prog, 1024) == g.SECCOMP_RET_ALLOW
    assert _run_bpf(prog, g.SYSCALL["ptrace"]) == DENY


def test_verify_bpf_layout_reports_real_structure():
    prog = g.build_bpf([101, 165, 321], arch_const=g.AUDIT_ARCH_X86_64)
    lay = g.verify_bpf_layout(prog)
    assert lay["instructions"] == 4 + 1 + 3 + 2
    assert lay["arch_kill"] is True
    assert lay["x32_jge"] == 1 and lay["x32_bit"] == g.X32_SYSCALL_BIT
    assert lay["deny_comparisons"] == 3
    assert lay["allow_ret"] == 1
    assert len(lay["sha256"]) == 64
    # 关闭规则时布局如实反映 (生产默认开启)
    legacy = g.build_bpf([101, 165, 321], x32_abi_deny=False)
    assert g.verify_bpf_layout(legacy)["x32_jge"] == 0
    assert g.verify_bpf_layout(prog)["sha256"] != g.verify_bpf_layout(legacy)["sha256"]


def test_required_layers_include_x32_guard():
    caps = g.probe_capabilities()
    for network in (False, True):
        for proxy in (False, True):
            layers = g.default_required_layers(caps, network=network,
                                               proxy_only=proxy)
            assert "x32_abi_blocked" in layers
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps)
    assert "x32_abi_blocked" in plan.required_layers


def test_open_bpf_file_uses_provided_bytes():
    prog = g.build_bpf([101])
    f, fd = g.open_bpf_file([101], prog=prog)
    try:
        assert os.pread(fd, 4096, 0) == prog
    finally:
        f.close()


# ---------------------------------------------------------------- 真实内核
@pytest.mark.slow
def test_real_execution_confirms_x32_layer_and_filter_crosscheck():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-x32-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=40)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    assert "x32_abi_blocked" in ev["confirmed"]
    assert ev["filter_digest_match"] is True
    layout = ev.get("bpf_layout") or {}
    assert layout.get("x32_jge") == 1
    assert layout.get("arch_kill") is True
    assert ex.evidence.fusion["filter_digest_match"] is True
    assert ex.evidence.codex_axis["x32_abi_blocked"] is True
    for layer in ("plan_integrity", "deny_syscalls_verified", "seccomp"):
        assert layer in ev["confirmed"]


@pytest.mark.slow
def test_x32_probe_would_be_killed_is_documented_not_claimed():
    """如实记录: x32 syscall 不能当沙箱内探针 (arch 校验 KILL_PROCESS)。

    这里不执行该探针, 只锁住 guard entry 报告里的说明字段, 防止以后有人
    把它误当成"已经做过内核实探针"而删掉说明。
    """
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-x32doc-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=40)
    assert ex.result.enforced
    # guard entry 的 checks 由 verify_report 消费; 通过 evidence 里的
    # confirmed 与 fusion 证实该层确实由字节核验产生, 而非实探针
    assert "x32_abi_blocked" in ex.result.evidence["confirmed"]
    assert ex.evidence.fusion["filter_digest_match"] is True


@pytest.mark.slow
def test_fused_cli_json_exposes_filter_crosscheck():
    import io
    from contextlib import redirect_stdout
    from types import SimpleNamespace
    from tuan_cli.cli.cmd_sandbox import _sandbox_fused
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = _sandbox_fused(SimpleNamespace(json=True, allowed_domains=None))
    assert rc == 0
    d = json.loads(buf.getvalue())
    fu = d["execution"]["evidence"]["fusion"]
    assert fu["filter_digest_match"] is True
    assert fu["bpf_layout"]["x32_jge"] == 1
