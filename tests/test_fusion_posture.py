"""融合层"宣称与实际一致"回归: 配置校验 / 运行姿态 / doctor / 可观测命令。

这一轮修的不是内核能力, 而是**口径**: 新增融合执行面后, 若 config validate、
doctor、sandbox backends / policy / trace 仍按旧后端名报, 用户会以为看到的就是
执行面 —— 对 safety-first 宿主来说, 宣称与能力不一致比能力弱更危险。
"""
from __future__ import annotations

import io
import json
import os
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from tuan_cli.config.security_schema import validate_security_config
from tuan_cli.core import runtime_posture
from tuan_cli.core.fused_sandbox import FusedPolicy
from tuan_cli.core.security_bus import SecurityEventBus, SecurityEventType


# ================================================================ 配置强校验
def test_backend_enum_includes_kernel_hardened():
    e, _ = validate_security_config({"sandbox": {"backend": "bwrap-hardened"}})
    assert e == []
    e2, _ = validate_security_config({"sandbox": {"backend": "nonexistent"}})
    assert any("非法枚举: sandbox.backend" in x for x in e2)


def test_unknown_syscall_name_is_config_error():
    """写错 syscall 名会被 names_to_numbers 静默过滤, 必须提前拦住。"""
    e, _ = validate_security_config({"sandbox": {"kernel_guard": {
        "deny_syscalls": ["ptrace", "not_a_syscall"]}}})
    assert any("未知 syscall" in x and "静默过滤" in x for x in e), e
    e2, _ = validate_security_config({"sandbox": {"kernel_guard": {
        "deny_syscalls": ["ptrace", "bpf"]}}})
    assert e2 == []


def test_forbidden_writable_path_rejected_at_config_stage():
    e, _ = validate_security_config({"sandbox": {"kernel_guard": {
        "writable_paths": ["/etc"]}}})
    assert any("管制目录" in x for x in e), e


def test_kernel_guard_dangerous_flags_visible():
    for flag in ("enabled", "enforce_required", "selftest"):
        e, _ = validate_security_config({"sandbox": {"kernel_guard": {flag: False}}})
        assert any(f"sandbox.kernel_guard.{flag}" in x for x in e), (flag, e)
    e2, _ = validate_security_config({"sandbox": {"kernel_guard": "not-a-dict"}})
    assert any("类型错误" in x for x in e2)


def test_fusion_mode_enums_and_disable_audit():
    e, _ = validate_security_config({"sandbox": {"fusion": {"codex_mode": "yolo"}}})
    assert any("非法枚举: sandbox.fusion.codex_mode" in x for x in e)
    e2, _ = validate_security_config({"sandbox": {"fusion": {
        "claude_permission_mode": "god"}}})
    assert any("非法枚举: sandbox.fusion.claude_permission_mode" in x for x in e2)
    # 缺 reason / 双轴不匹配 都必须在 validate 阶段可见, 而非运行时才拒绝
    e3, _ = validate_security_config({"sandbox": {"fusion": {
        "disable_sandbox": True, "codex_mode": "danger-full-access",
        "claude_permission_mode": "bypassPermissions"}}})
    assert any("disable_reason" in x for x in e3)
    e4, _ = validate_security_config({"sandbox": {"fusion": {
        "disable_sandbox": True, "disable_reason": "x"}}})
    assert any("同时成立" in x for x in e4)
    e5, w = validate_security_config({"sandbox": {"fusion": {
        "disable_sandbox": True, "disable_reason": "用户审批",
        "codex_mode": "danger-full-access",
        "claude_permission_mode": "bypassPermissions"}}})
    assert e5 == [] and any("安全降级" in x for x in w)


def test_hide_host_secrets_off_is_warning():
    e, w = validate_security_config({"sandbox": {"fusion": {
        "hide_host_secrets": False}}})
    assert e == [] and any("只读根不挡读" in x for x in w)


def test_strict_backend_warns_about_behavior_change():
    _, w = validate_security_config({"sandbox": {"fusion": {"strict_backend": True}}})
    assert any("fail-closed 拒绝" in x for x in w)


def test_valid_default_config_has_no_new_errors():
    """默认配置不能被新增校验误伤 (回归保护)。"""
    from tuan_cli.config.defaults import DEFAULT_CONFIG
    e, _ = validate_security_config(DEFAULT_CONFIG)
    assert e == [], e


# ================================================================ 运行姿态
def test_posture_reports_execution_backend_not_just_selected_backend():
    p = runtime_posture.posture()
    fp = p["fusion"]
    assert p["execution_backend"] == fp["execution_backend"]
    assert p["isolation_backend"] in ("bwrap-hardened", "local", "unknown")
    # 融合开启且内核后端可用时, 执行面必须是融合名而非选中后端名
    from tuan_cli.core import os_guard
    caps = os_guard.probe_capabilities()
    if fp["fused_enabled"] and p["isolation_backend"] == "bwrap-hardened" \
            and caps.available:
        assert p["execution_backend"] == "claude-codex-fused"
    assert isinstance(fp["missing_kernel_layers"], list)
    assert isinstance(fp["landlock_abi"], int)


def test_summary_lines_keep_three_line_contract_and_fusion_is_additive():
    """既有 grep-friendly 三条契约不因融合层改动而破坏。"""
    core = runtime_posture.summary_lines()
    assert len(core) == 3
    joined = "\n".join(core)
    for key in ("isolation backend:", "network default:", "audit failures:"):
        assert key in joined
    assert "\x1b[" not in joined
    lines = "\n".join(runtime_posture.fusion_lines())
    assert "execution backend:" in lines
    assert "kernel layers unavailable:" in lines


def test_fusion_posture_fail_soft_on_broken_config():
    """姿态探测绝不抛到 doctor (项目原有不变量, 新增字段后仍成立)。"""
    class Broken:
        def get(self, *a, **k):
            raise RuntimeError("broken config")
    fp = runtime_posture.fusion_posture(Broken())
    assert fp["execution_backend"] == "claude-codex-fused" or "unknown" in str(
        fp["execution_backend"])


def test_doctor_fusion_findings_are_separate_from_three_line_contract():
    from tuan_cli.cli import cmd_doctor
    assert len(cmd_doctor._check_runtime_posture()) == 3
    findings = cmd_doctor._check_fusion_posture()
    msgs = [f.get("message", "") for f in findings]
    assert any("execution backend:" in m for m in msgs), msgs
    assert any("kernel layers unavailable:" in m for m in msgs), msgs


# ================================================================ 可观测命令
def test_sandbox_backends_json_reports_execution_backend():
    from tuan_cli.cli.cmd_sandbox import _sandbox_backends
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = _sandbox_backends(SimpleNamespace(json=True))
    assert rc == 0
    d = json.loads(buf.getvalue())
    assert "execution_backend" in d and "fused" in d
    assert "execution_note" in d
    assert d["chosen"] == "bwrap-hardened" or d["chosen"] == "local"


def test_sandbox_policy_json_exposes_both_layers():
    from tuan_cli.cli.cmd_sandbox import _sandbox_policy
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = _sandbox_policy(SimpleNamespace(json=True))
    assert rc == 0
    d = json.loads(buf.getvalue())
    assert "kernel_guard" in d and "fusion" in d
    assert d["fusion"]["enabled"] is True


def test_trace_shows_executed_event_details():
    """执行终态事件必须能经 sandbox trace 回读 (审计闭环可观测面)。"""
    bus = SecurityEventBus(persist_path=Path(tempfile.mktemp(suffix=".jsonl")))
    from tuan_cli.core.security_bus import SecurityEvent
    bus.emit(SecurityEvent(
        event_type=SecurityEventType.SANDBOX_EXECUTED,
        timestamp=1_700_000_000.0,
        payload={"command": "echo hi", "layer": "kernel-cli",
                 "execution_path": "fused", "enforced": True,
                 "confirmed": ["namespace", "seccomp"],
                 "effective_fs_mode": "workspace-write",
                 "network_posture": "deny-all", "terminal_refusal": False},
        source="sandbox-exec", severity="info"))
    bus.flush()
    import tuan_cli.cli.cmd_sandbox as cs
    # _sandbox_trace 内部局部 import, patch 源模块属性即可
    import tuan_cli.core.security_bus as sbmod
    prev = sbmod.get_security_bus
    sbmod.get_security_bus = lambda *a, **k: bus
    try:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cs._sandbox_trace(SimpleNamespace(json=True, limit=20))
        assert rc == 0
        d = json.loads(buf.getvalue())
        rec = next(r for r in d["records"]
                   if r.get("event_type") == "security.sandbox.executed")
        assert rec["execution_path"] == "fused"
        assert rec["enforced"] is True
        assert rec["confirmed_count"] == 2
        assert rec["effective_fs_mode"] == "workspace-write"
    finally:
        sbmod.get_security_bus = prev


def test_readme_numbers_block_matches_code_truth():
    """新增 4 个 sandbox 子命令后, README 数字块必须按单一真值源重生成。"""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from scripts import readme_numbers
    assert readme_numbers.check_block() == [], readme_numbers.check_block()
    assert readme_numbers.truth()["subcommands_total"] >= 462
