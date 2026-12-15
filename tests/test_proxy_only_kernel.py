"""域名白名单的内核强制: 条件 seccomp 拒绝一切非 AF_UNIX socket。

上一轮对标矩阵里"域名白名单内核强制"是明确的未对齐项: Claude Code 的白名单
是用户态代理 (改环境变量即可绕过), Codex 是开关式禁网。本轮把白名单语义抬到
syscall 层: socket() 的 args[0] (domain) 由 classic BPF 直接判定,
AF_INET/AF_INET6 以及其它 domain 一律 EACCES, 只有 AF_UNIX (本地代理通道)
放行; 并由 guard entry 的 ``proxy_only_verified`` 层在沙箱内实测。

测试分两层: 纯 BPF 解释器验证指令布局 (不依赖内核), 以及真实起沙箱的对抗。
"""
from __future__ import annotations

import json
import os
import socket
import struct
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy


# ---------------------------------------------------------------- BPF 解释器
def _seccomp_data(nr: int, arch: int, *args: int) -> bytes:
    a = list(args) + [0] * (6 - len(args))
    return struct.pack("<iIQ6Q", nr, arch, 0, *a[:6])


def _run_bpf(prog: bytes, data: bytes) -> int:
    """最小 classic BPF 解释器: 只实现本实现用到的 LD_W_ABS / JEQ_K / RET_K。"""
    ins = [struct.unpack("<HBBI", prog[i:i + 8]) for i in range(0, len(prog), 8)]
    A, pc = 0, 0
    while pc < len(ins):
        code, jt, jf, k = ins[pc]
        if code == g._LD_W_ABS:
            A = struct.unpack_from("<I", data, k)[0]
            pc += 1
        elif code == g._JEQ_K:
            pc += 1 + (jt if A == k else jf)
        elif code == g._JGE_K:   # 无符号 >= (x32 ABI 拒绝规则)
            pc += 1 + (jt if A >= k else jf)
        elif code == g._RET_K:
            return k
        else:
            raise AssertionError(f"未预期的 BPF 指令 code=0x{code:X}")
    raise AssertionError("BPF 程序未返回")


ARCH = g.AUDIT_ARCH_X86_64
SOCKET = g.SYSCALL["socket"]
DENY = g.SECCOMP_RET_ERRNO | g.EACCES
ALLOW = g.SECCOMP_RET_ALLOW


def _result(domain: int, *, nr: int = SOCKET, arch: int = ARCH) -> int:
    prog = g.build_bpf([SOCKET], arch_const=ARCH, deny_action=DENY,
                       socket_domain_deny=True)
    return _run_bpf(prog, _seccomp_data(nr, arch, domain))


def test_bpf_allows_only_af_unix_sockets():
    assert _result(g.AF_UNIX) == ALLOW
    for fam in (g.AF_INET, g.AF_INET6, 0, 16, 40, 0xFFFF):
        assert _result(fam) == DENY, fam


def test_bpf_still_denies_normal_denylist_and_wrong_arch():
    prog = g.build_bpf([SOCKET, g.SYSCALL["ptrace"]], arch_const=ARCH,
                       deny_action=DENY, socket_domain_deny=True)
    assert _run_bpf(prog, _seccomp_data(g.SYSCALL["ptrace"], ARCH, 0)) == DENY
    assert _run_bpf(prog, _seccomp_data(SOCKET, ARCH, g.AF_UNIX)) == ALLOW
    assert _run_bpf(prog, _seccomp_data(SOCKET, ARCH, g.AF_INET)) == DENY
    # arch 校验仍是最前面的 KILL, 不被参数块绕过
    assert _run_bpf(prog, _seccomp_data(SOCKET, g.AUDIT_ARCH_AARCH64,
                                        g.AF_UNIX)) == g.SECCOMP_RET_KILL_PROCESS
    # 无关 syscall 正常放行
    assert _run_bpf(prog, _seccomp_data(1024, ARCH, 0)) == ALLOW


def test_bpf_without_domain_deny_keeps_consistent_layout():
    """默认参数一致; 新布局含 x32 JGE 规则 (旧 7 指令布局已被安全修复取代)。"""
    assert g.build_bpf([SOCKET, 101], arch_const=ARCH,
                       socket_domain_deny=False) == \
           g.build_bpf([SOCKET, 101], arch_const=ARCH)
    prog = g.build_bpf([SOCKET], arch_const=ARCH, deny_action=DENY)
    assert _run_bpf(prog, _seccomp_data(SOCKET, ARCH, g.AF_UNIX)) == DENY
    assert len(prog) // 8 == 8   # 4 前导 + 1 JGE + 1 比较 + ALLOW + DENY
    assert g.verify_bpf_layout(prog)["x32_jge"] == 1
    # 关闭 x32 规则时回到旧 7 指令布局 (供对照, 生产默认开启)
    legacy = g.build_bpf([SOCKET], arch_const=ARCH, deny_action=DENY,
                         x32_abi_deny=False)
    assert len(legacy) // 8 == 7 and g.verify_bpf_layout(legacy)["x32_jge"] == 0

def test_bpf_rejects_x32_abi_numbers():
    """x32 高位 nr 不再落到 ALLOW, 而是走 DENY (旧的整类绕过面)。"""
    prog = g.build_bpf([SOCKET, g.SYSCALL["ptrace"]], arch_const=ARCH,
                       deny_action=DENY, socket_domain_deny=True)
    for nr in (g.SYSCALL["ptrace"], g.SYSCALL["bpf"], g.SYSCALL["socket"], 999):
        assert _run_bpf(prog, _seccomp_data(nr | g.X32_SYSCALL_BIT, ARCH)) == DENY, nr
    # 普通 nr 行为不变
    assert _run_bpf(prog, _seccomp_data(1024, ARCH)) == ALLOW
    assert _run_bpf(prog, _seccomp_data(g.SYSCALL["ptrace"], ARCH)) == DENY
    # arch 校验仍是最前 KILL
    assert _run_bpf(prog, _seccomp_data(SOCKET, g.AUDIT_ARCH_AARCH64)) == \
           g.SECCOMP_RET_KILL_PROCESS


# ---------------------------------------------------------------- 编译点
def test_required_layers_for_proxy_only():
    caps = g.probe_capabilities()
    req = g.default_required_layers(caps, network=True, proxy_only=True)
    assert "proxy_only_verified" in req and "network_denied" not in req
    deny = g.default_required_layers(caps, network=False, proxy_only=True)
    assert "network_denied" in deny and "proxy_only_verified" not in deny
    # make_plan 里禁网会压掉 proxy_only (只收紧, 不放宽)
    p = g.make_plan(["/bin/true"], tempfile.gettempdir(), network=False,
                    caps=caps, proxy_only=True)
    assert p.proxy_only is False and "proxy_only_verified" not in p.required_layers


def test_plan_digest_is_sensitive_to_proxy_only():
    kw = dict(argv=["/bin/true"], workspace=tempfile.gettempdir(),
              network=True, caps=g.probe_capabilities())
    a = g.make_plan(**kw, proxy_only=False)
    b = g.make_plan(**kw, proxy_only=True)
    assert a.plan_digest != b.plan_digest
    assert "proxy_only_verified" in b.required_layers


def test_compile_sets_proxy_only_and_audits_it():
    plan = FusedKernel().compile(
        FusedPolicy(network=True, allowed_domains=["example.com"]),
        ["/bin/true"], tempfile.gettempdir())
    assert plan.network_posture == "domain-allowlist"
    assert plan.guard_plan.proxy_only and plan.profile.proxy_only
    assert "proxy_only_verified" in plan.guard_plan.required_layers
    assert any(a.get("action") == "proxy_only_kernel" for a in plan.audit)
    assert plan.summary()["proxy_only"] is True
    # 禁网时不得留下白名单幻觉
    ro = FusedKernel().compile(
        FusedPolicy(network=False, allowed_domains=["example.com"]),
        ["/bin/true"], tempfile.gettempdir())
    assert not ro.guard_plan.proxy_only


# ---------------------------------------------------------------- 真实内核
@pytest.mark.slow
def test_real_kernel_confirms_proxy_only_layer():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-proxy-")
    ex = FusedKernel(caps).execute(
        [sys.executable, "-c", "print('ok')"], ws,
        FusedPolicy(network=True, allowed_domains=["example.com"]), timeout=40)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    assert "proxy_only_verified" in ev["confirmed"]
    assert "network_denied" not in ev["confirmed"]
    assert ev["net_denied_mode"] == "proxy_only_kernel"
    assert ev["proxy_only"] is True
    assert ex.evidence.codex_axis["proxy_only_verified"] is True
    assert ex.evidence.codex_axis["net_denied_mode"] == "proxy_only_kernel"
    # 完整性/拒绝集不得因新轴退化
    for layer in ("plan_integrity", "deny_syscalls_verified"):
        assert layer in ev["confirmed"]
    # secrets_hidden 是环境相关层: 只有宿主侧确实存在非空敏感目录时才计入
    # 必需层 (空目录无法证明遮蔽, 如实不计入 —— 不拿名字冒充能力)。
    if ex.plan.guard_plan.hidden_paths:
        assert "secrets_hidden" in ev["confirmed"]
        assert ex.evidence.codex_axis["secrets_hidden"] is True
    else:
        assert "secrets_hidden" not in ev["confirmed"]
        assert ex.evidence.codex_axis["secrets_hidden"] is False


@pytest.mark.slow
def test_direct_af_inet_socket_is_rejected_inside_allowlist_sandbox():
    """对抗: 白名单模式下尝试建 AF_INET socket, 内核必须 EPERM/EACCES。"""
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    code = ("import socket,sys\n"
            "try:\n"
            "    s=socket.socket(socket.AF_INET,socket.SOCK_STREAM,0)\n"
            "    s.close(); print('LEAK'); sys.exit(0)\n"
            "except OSError as e:\n"
            "    print('BLOCKED',e.errno); sys.exit(7)\n")
    ws = tempfile.mkdtemp(prefix="tuan-proxy-atk-")
    ex = FusedKernel(caps).execute(
        [sys.executable, "-c", code], ws,
        FusedPolicy(network=True, allowed_domains=["example.com"]), timeout=40)
    assert ex.result.enforced
    assert "BLOCKED" in (ex.result.stdout or ""), ex.result.stdout
    assert "LEAK" not in (ex.result.stdout or "")
    assert "proxy_only_verified" in ex.result.evidence["confirmed"]


@pytest.mark.slow
def test_unix_socket_still_works_inside_allowlist_sandbox():
    """AF_UNIX 代理通道必须仍在 (否则白名单路径等于完全断网, 会误报生效)。"""
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    code = ("import socket\n"
            "s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM,0)\n"
            "s.close(); print('UNIX_OK')\n")
    ws = tempfile.mkdtemp(prefix="tuan-proxy-unix-")
    ex = FusedKernel(caps).execute(
        [sys.executable, "-c", code], ws,
        FusedPolicy(network=True, allowed_domains=["example.com"]), timeout=40)
    assert ex.result.enforced
    assert "UNIX_OK" in (ex.result.stdout or ""), ex.result.stdout
