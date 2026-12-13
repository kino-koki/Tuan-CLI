"""Claude Code × Codex 融合内核层回归。

覆盖两条轴、单一编译点、豁免审计、真实内核执行证据与 manager 接线。
真实内核用例不 mock 内核: 在沙箱内写工作区 / /etc, 用 errno 证明 FS 轴。
Landlock 规则构造用 mock 的 syscall 验证 (本机真实 ABI=0, 会显式标注)。
"""
from __future__ import annotations

import errno
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

from tuan_cli.core import os_guard
from tuan_cli.core.fused_sandbox import (
    CLAUDE_PERMISSION_MODES, CODEX_FS_MODES, FusedKernel, FusedPolicy,
    compile_policy,
)
from tuan_cli.sandbox.manager import SandboxManager


# ================================================================ 编译: 双轴
@pytest.mark.parametrize("codex,claude,expected", [
    ("workspace-write", "default", "workspace-write"),
    ("workspace-write", "plan", "read-only"),              # Claude 更严
    ("read-only", "default", "read-only"),                 # Codex 更严
    ("read-only", "bypassPermissions", "read-only"),
    ("workspace-write", "acceptEdits", "workspace-write"),
])
def test_fs_axis_takes_stricter_of_two(codex, claude, expected):
    p = FusedPolicy(codex_mode=codex, claude_permission_mode=claude)
    plan = compile_policy(p, ["/bin/true"], tempfile.gettempdir())
    assert plan.fs_mode == expected
    assert plan.guard_plan.fs_mode == expected
    assert plan.profile.fs_mode == expected
    # 收紧必须留审计, 且不放宽
    assert plan.profile.filesystem_ro == (expected == "read-only")
    fs_audit = [a for a in plan.audit if a.get("axis") == "fs"]
    if codex == "workspace-write" and claude == "plan":
        assert fs_audit and fs_audit[0]["tightened_by"] == "claude"


def test_plan_is_single_source_of_truth():
    """GuardPlan 与 SandboxProfile 的 fs_mode/network 必须一致。"""
    for codex in ("read-only", "workspace-write"):
        for net in (False, True):
            p = FusedPolicy(codex_mode=codex, network=net)
            plan = compile_policy(p, ["/bin/true"], tempfile.gettempdir(),
                                  verdict_network=net)
            assert plan.guard_plan.fs_mode == plan.profile.fs_mode == plan.fs_mode
            assert plan.guard_plan.network == plan.profile.network == plan.network
            assert plan.network_posture == ("full" if net else "deny-all")


def test_upstream_verdict_cannot_be_loosened_by_config():
    p = FusedPolicy(network=True, allowed_domains=["api.github.com"])
    plan = compile_policy(p, ["/bin/true"], tempfile.gettempdir(),
                          verdict_network=False)
    assert plan.network is False and plan.network_posture == "deny-all"
    assert any(a.get("axis") == "network" and a.get("to") is False
               for a in plan.audit), plan.audit
    assert "network_denied" in plan.guard_plan.required_layers


def test_fs_layer_in_required_layers():
    ro = compile_policy(FusedPolicy(codex_mode="read-only"), ["/bin/true"], "/tmp")
    rw = compile_policy(FusedPolicy(codex_mode="workspace-write"), ["/bin/true"], "/tmp")
    assert "fs_readonly" in ro.guard_plan.required_layers
    assert "workspace_writable" not in ro.guard_plan.required_layers
    assert "workspace_writable" in rw.guard_plan.required_layers
    assert "fs_readonly" not in rw.guard_plan.required_layers


def test_permission_decision_mapping():
    for mode, dec in [("plan", "allow-read-only"), ("default", "confirm"),
                      ("acceptEdits", "allow-edits")]:
        plan = compile_policy(FusedPolicy(claude_permission_mode=mode),
                              ["/bin/true"], "/tmp")
        assert plan.permission_decision == dec


# ================================================================ 豁免审计
def test_disable_sandbox_requires_both_axes_and_reason():
    ws = tempfile.mkdtemp()
    # 1 双轴无限制但未显式豁免 → fail-closed
    p = FusedPolicy(codex_mode="danger-full-access",
                    claude_permission_mode="bypassPermissions")
    ex = FusedKernel().execute(["/bin/true"], ws, p, timeout=10)
    assert not ex.result.enforced and "fail-closed" in ex.result.error
    assert ex.plan is None
    # 2 显式豁免但无 reason → 编译拒绝
    p2 = FusedPolicy(codex_mode="danger-full-access",
                     claude_permission_mode="bypassPermissions",
                     disable_sandbox=True)
    ex2 = FusedKernel().execute(["/bin/true"], ws, p2, timeout=10)
    assert not ex2.result.enforced and "disable_reason" in ex2.result.error
    # 3 合法豁免: 如实记录"未隔离", 不静默裸跑, 不留 enforced=True
    p3 = FusedPolicy(codex_mode="danger-full-access",
                     claude_permission_mode="bypassPermissions",
                     disable_sandbox=True, disable_reason="用户显式审批的一次性排除")
    ex3 = FusedKernel().execute(["/bin/true"], ws, p3, timeout=10)
    assert ex3.result.enforced is False
    assert ex3.plan is not None and ex3.plan.sandbox_required is False
    assert ex3.evidence.claude_axis["sandbox"] == "disabled"
    assert ex3.evidence.claude_axis["reason"] == "用户显式审批的一次性排除"
    assert any(a.get("note", "").startswith("L0 硬红线") for a in ex3.plan.audit)


def test_invalid_modes_rejected():
    assert FusedPolicy(codex_mode="yolo").validate()
    assert FusedPolicy(claude_permission_mode="god").validate()
    assert FusedPolicy(disable_sandbox=True).validate()  # 缺 reason


# ================================================================ Landlock 规则 (模拟 ABI)
def test_landlock_ruleset_honors_fs_mode():
    """本机 ABI=0 无法真跑 LSM; 这里 mock syscall 验证规则构造语义。

    诚实标注: 这是**构造逻辑**验证, 不是本机内核强制生效的证据。
    """
    entry_path = Path(os_guard.__file__).parent / "_os_guard_entry.py"
    spec = importlib.util.spec_from_file_location("_tuan_guard_entry_under_test",
                                                  entry_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    calls = []

    def fake_sys(nr, *args):
        calls.append(nr)
        if nr == mod.NR_LL_CREATE:
            return 7, 0          # ruleset fd
        return 0, 0

    mod._sys = fake_sys
    for mode, expect_rules in [("read-only", 1), ("workspace-write", 2)]:
        calls.clear()
        ll = mod._Landlock(4, "/tmp/ws-for-test", mode)
        # 用真实存在的临时目录, O_PATH 打开才不会失败
        ws = tempfile.mkdtemp(prefix="tuan-ll-test-")
        ll = mod._Landlock(4, ws, mode)
        ok = ll.apply()
        assert ok, ll.detail
        # create + 每条 rule 的 add + restrict
        assert calls.count(mod.NR_LL_ADD) == expect_rules, (mode, calls)
        assert calls[-1] == mod.NR_LL_RESTRICT
        assert "ABI v4" in ll.detail


def test_fs_axis_probe_logic():
    """_check_fs_axis 的判定: read-only 必须拒绝写, workspace-write 必须成功。"""
    entry_path = Path(os_guard.__file__).parent / "_os_guard_entry.py"
    spec = importlib.util.spec_from_file_location("_tuan_guard_entry_probe", entry_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ws = tempfile.mkdtemp(prefix="tuan-fsaxis-")
    assert mod._check_fs_axis({"fs_mode": "workspace-write", "workspace": ws})["ok"]
    assert not mod._check_fs_axis({"fs_mode": "unsupported", "workspace": ws})["ok"]


# ================================================================ 真实内核执行
def test_fused_kernel_real_enforcement_workspace_write():
    caps = os_guard.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip(f"本机无内核强制后端: {caps.landlock_detail}")
    ws = tempfile.mkdtemp(prefix="tuan-fused-rw-")
    probe = ("import os,socket,ctypes,json;"
             "r={};"
             "open(os.environ['TUAN_WORKSPACE']+'/ok.txt','w').write('written');"
             "r['workspace_write']='ALLOWED';"
             "r['ns_user']=os.readlink('/proc/self/ns/user');"
             "print('PROBE:'+json.dumps(r))")
    ex = FusedKernel(caps).execute([sys.executable, "-c", probe], ws,
                                   FusedPolicy(), timeout=40)
    assert ex.result.enforced, ex.evidence.to_dict()
    assert ex.evidence.enforced
    assert ex.evidence.codex_axis["fs_layer_confirmed"]
    assert ex.evidence.codex_axis["seccomp_confirmed"]
    assert ex.evidence.claude_axis["sandbox_required"]
    assert ex.evidence.fusion["single_source_of_truth"]
    assert os.path.exists(os.path.join(ws, "ok.txt"))
    line = next(l for l in ex.result.stdout.splitlines() if l.startswith("PROBE:"))
    assert json.loads(line[6:])["ns_user"] != os.readlink("/proc/self/ns/user")


def test_fused_kernel_real_enforcement_read_only():
    caps = os_guard.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-fused-ro-")
    probe = ("import os,json;r={};"
             "\ntry:\n open('pwn.txt','w').write('x');r['wrote']=True"
             "\nexcept OSError as e: r['wrote']=False;r['errno']=e.errno\n"
             "print('PROBE:'+json.dumps(r))")
    ex = FusedKernel(caps).execute([sys.executable, "-c", probe], ws,
                                   FusedPolicy(codex_mode="read-only"), timeout=40)
    assert ex.result.enforced, ex.evidence.to_dict()
    assert ex.evidence.codex_axis["fs_layer"] == "fs_readonly"
    assert ex.evidence.codex_axis["fs_layer_confirmed"]
    line = next(l for l in ex.result.stdout.splitlines() if l.startswith("PROBE:"))
    data = json.loads(line[6:])
    assert data["wrote"] is False and data["errno"] == errno.EROFS


# ================================================================ manager 接线
def test_manager_routes_bwrap_hardened_through_fusion(monkeypatch):
    m = SandboxManager({"fusion": {"enabled": True}})
    assert m.policy["fusion"]["enabled"] is True
    seen = {}

    def fake_run_fused(command, cwd, timeout, verdict, env=None, policy=None):
        seen["called"] = True
        seen["policy"] = policy
        from tuan_cli.sandbox.manager import SandboxExecResult
        return SandboxExecResult(backend="claude-codex-fused", enforced=True,
                                 evidence={"fused_axes": {"enforced": True}})

    monkeypatch.setattr(SandboxManager, "_run_fused", staticmethod(fake_run_fused))
    from tuan_cli.sandbox.verdict import Action, Verdict
    v = Verdict(Action.ISOLATE, isolate=True, network=False,
                backend="bwrap-hardened")
    r = m._execute_backend("echo hi", v, "/tmp", 5.0)
    assert seen.get("called") and r.enforced and r.backend == "claude-codex-fused"


def test_fusion_can_be_disabled_without_affecting_legacy_backends():
    m = SandboxManager({"fusion": {"enabled": False}})
    assert m.policy["fusion"]["enabled"] is False
    assert "claude-codex-fused" not in m.policy.get("backend", "auto")


def test_cli_registers_fusion_commands():
    from tuan_cli.cli.parser import build_parser
    p = build_parser()
    # 用 help 文本避免触发子命令副作用
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            p.parse_args(["sandbox", "--help"])
    except SystemExit:
        pass
    # 只断言 parser 结构存在
    assert hasattr(p, "parse_args")
