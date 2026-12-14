"""架构错配 fail-closed + 审计链绑定执行计划 digest。

两个真实缺口:
1. seccomp BPF 的 ``AUDIT_ARCH`` 常量与 syscall 编号表必须同架构。原实现把
   x86_64 编号表当成全局真值, 在 aarch64 上装 filter 会静默错配 (或全杀),
   而 ``caps.available`` 完全不看 arch —— 等于"拿名字冒充能力"。
2. ``security.sandbox.executed`` 审计行没有 plan_digest, 无法把一次执行与
   那份只读计划绑定, 事后核验计划是否被替换缺少锚点。
"""
from __future__ import annotations

import io
import json
import platform
import struct
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy


# ================================================================ 架构真值
def test_audit_arch_for_known_machines():
    c, ok, detail = g.audit_arch_for("x86_64")
    assert c == g.AUDIT_ARCH_X86_64 and ok and "x86_64" in detail
    assert g.audit_arch_for("amd64")[1] is True
    for m in ("aarch64", "arm64"):
        c, ok, detail = g.audit_arch_for(m)
        assert c == g.AUDIT_ARCH_AARCH64
        assert ok is False and "编号表" in detail and "fail-closed" in detail
    c, ok, detail = g.audit_arch_for("riscv64")
    assert c == 0 and ok is False and "未知架构" in detail


def test_available_requires_matching_syscall_table():
    """手工构造 caps: 除 arch 外全齐, 架构不支持时仍必须不可用。"""
    base = dict(bwrap="/usr/bin/bwrap", user_namespaces=True, seccomp_fd=True)
    assert g.KernelCapabilities(**base, audit_arch=g.AUDIT_ARCH_X86_64,
                                arch_supported=True).available
    for kwargs in (
        {"audit_arch": g.AUDIT_ARCH_AARCH64, "arch_supported": False},
        {"audit_arch": 0, "arch_supported": True},
        {"audit_arch": g.AUDIT_ARCH_X86_64, "arch_supported": False},
    ):
        c = g.KernelCapabilities(**base, **kwargs)
        assert not c.available, kwargs
        assert c.to_dict()["available"] is False


@pytest.fixture
def restore_cap_cache():
    saved = g._CAP_CACHE
    yield
    g._CAP_CACHE = saved


def test_probe_detects_aarch64_and_fails_closed(monkeypatch, restore_cap_cache):
    """模拟 aarch64: 有 bwrap / userns / seccomp_fd 也不可用, 且不做错配探测。"""
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    caps = g.probe_capabilities(force=True)
    assert caps.arch == "aarch64"
    assert caps.audit_arch == g.AUDIT_ARCH_AARCH64
    assert caps.arch_supported is False and caps.available is False
    assert "编号表" in caps.arch_detail
    # 没有匹配编号表时, Landlock ABI 探测用的 syscall 号也是错配的 → 不做
    assert caps.landlock_abi == 0 and "未探测" in caps.landlock_detail

    # 融合内核必须拒绝执行, 并把架构原因带进 error (不是笼统的"不可用")
    ex = FusedKernel(caps).execute(["/bin/true"], tempfile.mkdtemp(),
                                   FusedPolicy(), timeout=20)
    assert ex.result.enforced is False
    assert ex.evidence.enforced is False
    assert "编号表" in (ex.result.error or "")


def test_build_bpf_embeds_requested_arch():
    """provider 传入的 arch_const 必须真的写进 BPF 第二条指令。"""
    for const in (g.AUDIT_ARCH_X86_64, g.AUDIT_ARCH_AARCH64):
        prog = g.build_bpf([101], arch_const=const)
        ins = [struct.unpack("<HBBI", prog[i:i + 8]) for i in range(0, len(prog), 8)]
        assert ins[1][3] == const, (const, ins[1])
    # 不同架构产生不同 filter (不是被默认值悄悄覆盖)
    assert g.build_bpf([101], arch_const=g.AUDIT_ARCH_X86_64) != \
           g.build_bpf([101], arch_const=g.AUDIT_ARCH_AARCH64)


def test_hardening_summary_exposes_arch_without_breaking_layer_contract():
    """既有 7 层 layers 集合是契约, 架构姿态走顶层附加面。"""
    caps = g.probe_capabilities()
    s = g.hardening_summary(caps, network=False)
    assert {x["layer"] for x in s["layers"]} == {
        "L4-a namespace", "L4-b seccomp-bpf", "L4-c seccomp-bpf",
        "L4-d landlock", "L4-e capabilities", "L4-f rlimits", "L4-g mount"}
    a = s["arch"]
    assert a["supported"] is caps.arch_supported
    assert a["detail"] == caps.arch_detail
    assert a["syscall_arch"] == g.SYSCALL_ARCH
    assert a["audit_arch"] == f"0x{caps.audit_arch:X}"


def test_kernel_cli_shows_arch_posture():
    from tuan_cli.cli.cmd_sandbox import _sandbox_kernel
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = _sandbox_kernel(SimpleNamespace(json=True))
    assert rc in (0, 2)
    d = json.loads(buf.getvalue())
    caps = d["capabilities"]
    assert "arch_supported" in caps and "audit_arch" in caps
    assert d["arch"]["supported"] is caps["arch_supported"]
    assert d["arch"]["syscall_arch"] == g.SYSCALL_ARCH


# ================================================================ 审计绑定
def test_fused_plan_summary_carries_digest():
    caps = g.probe_capabilities()
    k = FusedKernel(caps)
    plan = k.compile(FusedPolicy(), ["/bin/true"], tempfile.gettempdir())
    s = plan.summary()
    assert len(s["plan_digest"]) == 64
    assert s["plan_digest"] == plan.guard_plan.plan_digest
    assert s["declared_deny_count"] == len(plan.guard_plan.deny_syscall_nrs)


@pytest.mark.slow
def test_executed_audit_event_binds_plan_digest():
    """走真实执行链, 审计行必须带本次计划的 digest (可事后核验)。"""
    from tuan_cli.core.security_bus import SecurityEventBus, SecurityEventType
    from tuan_cli.sandbox.manager import SandboxManager
    from tuan_cli.sandbox.verdict import Action, Verdict

    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    bus = SecurityEventBus(persist_path=Path(tempfile.mktemp(suffix=".jsonl")))
    mgr = SandboxManager({"fusion": {"enabled": True}}, bus=bus)
    ws = tempfile.mkdtemp(prefix="tuan-audit-digest-")
    v = Verdict(Action.ISOLATE, isolate=True, network=False,
                backend="bwrap-hardened")
    r = mgr._execute_backend("echo bound", v, ws, 20.0)
    assert r.enforced
    evs = [e for e in bus.get_events(limit=50)
           if e.event_type == SecurityEventType.SANDBOX_EXECUTED]
    assert evs, "执行终态审计事件缺失"
    p = evs[0].payload
    assert len(p["plan_digest"]) == 64
    assert p["declared_deny_count"] >= 38
    assert p["execution_path"] == "fused"
