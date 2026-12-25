# -*- coding: utf-8 -*-
"""B2 最后一项 os_sandbox 真补齐回归: OS 级默认执行边界。

核销「L3 只在 verdict.isolate 时介入」这条硬理由被真消除: 所有 shell 命令
都过一次 OS 边界判定, 有真内核强制后端时逐命令纳入边界; 第十六轮闭合边界后
无能力平台与后端自检异常一律 fail-closed 拒绝 (旧 auto 的降级裸跑语义已废除),
仅 off 是显式逃生口; 不翻出厂禁网默认、不伪造 enforced、不新开进程出口。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from tuan_cli.sandbox.os_boundary import (
    STRONG_BACKENDS, VALID_MODES, OsBoundary, boundary_lines, from_config,
)


def _b(mode="auto", probe=None, **kw):
    return OsBoundary(mode=mode, probe=probe, **kw)


# ================================================================ 裁决真值表
def test_auto_enforced_only_with_real_strong_backend():
    d = _b("auto", lambda _p: ("bwrap-hardened", True)).decide()
    assert d.status == "enforced" and d.applies and d.strong
    assert d.backend == "bwrap-hardened" and "namespace" in d.required_layers
    assert d.mode == "auto" and not d.config_error


@pytest.mark.parametrize("backend,available", [("local", True), ("docker", False),
                                               ("unknown", False)])
def test_auto_without_strong_is_fail_closed(backend, available):
    """闭合边界: auto 不再 degraded 裸跑, 无强后端一律 refused。"""
    d = _b("auto", lambda _p, b=backend, a=available: (b, a)).decide()
    assert d.status == "refused" and d.applies and not d.strong
    assert "fail-closed" in d.reason
    assert "[已拦截]" in _b("auto", lambda _p, b=backend, a=available: (b, a)).refusal_text(d)


def test_required_fail_closed_without_strong_backend():
    d = _b("required", lambda _p: ("local", True)).decide()
    assert d.status == "refused" and d.applies and not d.strong
    assert "fail-closed 拒绝" in d.reason
    assert "[已拦截]" in _b("required", lambda _p: ("local", True)).refusal_text(d)


def test_off_is_explicit_escape_hatch():
    b = _b("off", lambda _p: ("bwrap-hardened", True))
    d = b.decide()
    assert d.status == "off" and not d.applies and not d.strong
    assert "off" in b.status()["decision"]["reason"]


def test_probe_exception_never_pretends_enforced():
    def boom(_p):
        raise OSError("probe broken")
    auto = _b("auto", boom).decide()
    req = _b("required", boom).decide()
    # 闭合边界: 自检异常时 auto 与 required 同语义, 都 fail-closed。
    assert auto.status == "probe_failed" and auto.applies
    assert req.status == "probe_failed" and req.applies
    assert "fail-closed" in auto.reason


def test_invalid_mode_is_fail_closed_not_silent_fallback():
    b = _b("yolo", lambda _p: ("local", True))
    assert b.config_error is True and b.mode == "required"
    assert b.decide().status == "refused"
    assert set(VALID_MODES) == {"auto", "required", "off"}
    assert "bwrap-hardened" in STRONG_BACKENDS and "local" not in STRONG_BACKENDS


def test_boundary_verdict_only_for_enforced():
    b = _b("auto", lambda _p: ("bwrap-hardened", True))
    d = b.decide()
    v = b.boundary_verdict(d)
    assert v.isolate is True and v.backend == "bwrap-hardened"
    assert v.enforced is True and v.backend_available is True
    assert v.action.value == "isolate" and v.layer == "os_boundary"
    assert v.extra["os_boundary"]["status"] == "enforced"
    assert v.network is True          # deny_by_default=False 时边界内允许出网(egress 再收紧)
    with pytest.raises(ValueError):
        b.boundary_verdict(_b("auto", lambda _p: ("local", True)).decide())


def test_deny_by_default_flows_into_verdict_network():
    b = OsBoundary(mode="auto", network=True,
                    probe=lambda _p: ("bwrap-hardened", True))
    assert b.boundary_verdict(b.decide()).network is False
    assert "network_denied" in b.decide().required_layers


def test_from_policy_reads_same_keys_as_config():
    b = OsBoundary.from_policy({"backend": "docker",
                                "resource": {"deny_network_by_default": True},
                                "os_boundary": {"mode": "required",
                                                "required_layers": ["custom"]}})
    assert b.mode == "required" and b.prefer == "docker" and b.network is True
    assert "custom" in b.decide().required_layers


def test_status_is_read_only_observation():
    b = _b("auto", lambda _p: ("bwrap-hardened", True))
    st = b.status()
    assert st["decisions"] == 0 and st["network_default_unchanged"] is True
    assert st["default_behavior_when_no_strong"] == "refused (fail-closed, 不裸跑)"
    assert st["decision"]["status"] == "enforced" and st["network"] is False


# ================================================================ 生产接线
class _Result:
    decided = True
    returncode = 0
    error = ""
    enforced = True      # 闭合边界: 后端必须逐层证实内核强制层
    def as_shell_text(self):
        return "OS_BOUNDARY_OK"


def _ctx():
    return SimpleNamespace(kernel=None, workspace="/tmp/ws")


def _manager(policy=None):
    m = MagicMock()
    m.policy = policy or {"backend": "auto",
                          "os_boundary": {"mode": "auto"}}
    m.execute_isolated.return_value = _Result()
    return m


def _route(ctx, command="echo hi", manager=None, probe=("bwrap-hardened", True)):
    from tuan_cli.tools import shell
    mgr = manager or _manager()
    with patch("tuan_cli.sandbox.manager.SandboxManager", return_value=mgr), \
         patch("tuan_cli.sandbox.os_boundary.OsBoundary._probe_backend",
               return_value=probe):
        return shell._route_sandbox_isolation(ctx, command, 10), mgr


def test_every_command_enters_os_boundary_when_strong_backend_real():
    """核心: 没有 L3 isolate 裁决的普通命令也必须进 OS 边界。"""
    ctx = _ctx()
    out, mgr = _route(ctx)
    assert out == "exit=0\nOS_BOUNDARY_OK"
    assert mgr.execute_isolated.call_count == 1
    args = mgr.execute_isolated.call_args[0]
    assert args[0] == "echo hi" and args[2] is ctx
    v = args[1]
    assert v.isolate and v.backend == "bwrap-hardened" and v.enforced
    assert ctx._os_boundary["status"] == "enforced"


def test_no_strong_backend_auto_is_fail_closed():
    """闭合边界: 主路径不再回落裸跑, 直接 fail-closed 拒绝。"""
    ctx = _ctx()
    out, mgr = _route(ctx, probe=("local", True))
    assert out.startswith("[已拦截]") and "fail-closed" in out
    assert mgr.execute_isolated.call_count == 0
    assert ctx._os_boundary["status"] == "refused"


def test_required_mode_blocks_before_any_execution():
    ctx = _ctx()
    mgr = _manager({"backend": "auto", "os_boundary": {"mode": "required"}})
    out, m = _route(ctx, manager=mgr, probe=("local", True))
    assert out.startswith("[已拦截]") and "fail-closed" in out
    assert m.execute_isolated.call_count == 0


def test_l3_isolate_verdict_cannot_skip_os_boundary():
    """P0-96/99: L3 裁决也必须过边界; 无强后端时 fail-closed 拒绝。"""
    from tuan_cli.sandbox.verdict import Verdict
    ctx = _ctx()
    v = Verdict(isolate=True, backend="docker", enforced=True)
    ctx._sandbox_verdict = v
    out, mgr = _route(ctx, probe=("local", True))   # 故意让边界探测无强后端
    assert out.startswith("[已拦截]") and "fail-closed" in out
    assert mgr.execute_isolated.call_count == 0
    assert ctx._os_boundary["status"] == "refused"


def test_l3_weak_verdict_is_overridden_by_boundary():
    """P0-96: isolate=True 但 backend 与自检真值不符时, 用边界裁决覆盖。"""
    from tuan_cli.sandbox.verdict import Verdict
    ctx = _ctx()
    ctx._sandbox_verdict = Verdict(isolate=True, backend="unknown", enforced=True)
    out, mgr = _route(ctx, probe=("bwrap-hardened", True))
    assert out == "exit=0\nOS_BOUNDARY_OK"
    v = mgr.execute_isolated.call_args[0][1]
    assert v.backend == "bwrap-hardened" and v.enforced
    assert ctx._os_boundary["status"] == "enforced"


def test_off_mode_never_routes():
    ctx = _ctx()
    mgr = _manager({"backend": "auto", "os_boundary": {"mode": "off"}})
    out, m = _route(ctx, manager=mgr)
    assert out is None and m.execute_isolated.call_count == 0
    assert ctx._os_boundary["status"] == "off"


def test_terminal_isolation_result_is_not_dropped():
    from tuan_cli.tools import shell
    mgr = _manager()
    mgr.execute_isolated.return_value = SimpleNamespace(
        decided=True, returncode=-1, error="backend refused", as_shell_text=lambda: "x")
    with patch("tuan_cli.sandbox.manager.SandboxManager", return_value=mgr), \
         patch("tuan_cli.sandbox.os_boundary.OsBoundary._probe_backend",
               return_value=("bwrap-hardened", True)):
        out = shell._route_sandbox_isolation(_ctx(), "echo hi", 10)
    # P0-98: enforced=False 时终态核验先于 _os_boundary_text, 拒绝文本仍
    # 保留后端原因, 不回落 bare Popen、不丢弃结果。
    assert out.startswith("[已拦截]") and "backend refused" in out
    assert "fail-closed" in out and "超时" not in out


# ================================================================ 姿态 / 配置 / catalog
def test_boundary_lines_and_doctor_wiring():
    lines = boundary_lines(probe=lambda _p: ("bwrap-hardened", True))
    assert len(lines) == 1 and "os boundary:" in lines[0]
    assert "status=enforced" in lines[0] and "applies=yes" in lines[0]
    assert "ANSI" not in lines[0]
    from tuan_cli.core.runtime_posture import os_boundary_lines
    assert "status=refused" in os_boundary_lines(
        probe=lambda _p: ("local", True))[0]
    doc = (Path(__file__).resolve().parent.parent /
           "tuan_cli/cli/cmd_doctor.py").read_text(encoding="utf-8")
    assert "os_boundary_lines as _boundary_lines" in doc
    assert "for _line in _boundary_lines():" in doc


def test_config_defaults_and_manager_policy_share_mode():
    from tuan_cli.config.defaults import DEFAULT_CONFIG
    from tuan_cli.sandbox.manager import DEFAULT_POLICY
    assert DEFAULT_CONFIG["sandbox"]["os_boundary"]["mode"] == "auto"
    assert DEFAULT_POLICY["os_boundary"]["mode"] == "auto"
    # 出厂禁网真值未被这波改动
    from tuan_cli._policy_defaults import DEFAULT_DENY_NETWORK_BY_DEFAULT
    assert DEFAULT_DENY_NETWORK_BY_DEFAULT is True


def test_shell_source_is_really_wired():
    src = (Path(__file__).resolve().parent.parent /
           "tuan_cli/tools/shell.py").read_text(encoding="utf-8")
    assert "OsBoundary.from_policy(manager.policy)" in src
    assert "boundary.boundary_verdict(d)" in src
    assert "boundary.refusal_text(d)" in src


def test_catalog_gap_zero_and_honest_superiority():
    from tuan_cli.parity_claude import catalog as c, evidence, matrix
    m = next(x for x in c.MODULES if x.name == "os_sandbox")
    assert m.status == c.STATUS_ALIGNED and evidence.missing_paths(m) == []
    pm = next(x for x in c.MODULES if x.name == "plugin_manifest")
    assert pm.status == c.STATUS_ALIGNED and evidence.missing_paths(pm) == []
    assert evidence.gaps() == [] and matrix.validate() == []
    s = matrix.summary()
    assert s["superiority_criteria"]["gaps_zero"] is True
    # 仍不宣称"完全超越": B 轮有 partial, 外部红队未做
    assert s["fully_superior"] is False
    assert s["superiority_criteria"]["external_adaptive_red_team"] is False


# ================================================================ 第十六轮: 闭合边界
def test_enforced_verdict_must_be_confirmed_by_backend():
    """P0-91: 宣称 enforced 但后端 enforced=False 时, 不得把裸跑结果当成功。"""
    from tuan_cli.tools import shell
    mgr = _manager()
    mgr.execute_isolated.return_value = SimpleNamespace(
        decided=True, returncode=0, error="", enforced=False, backend="bwrap-hardened",
        as_shell_text=lambda: "BARE_RUN_OUTPUT")
    with patch("tuan_cli.sandbox.manager.SandboxManager", return_value=mgr), \
         patch("tuan_cli.sandbox.os_boundary.OsBoundary._probe_backend",
               return_value=("bwrap-hardened", True)):
        out = shell._route_sandbox_isolation(_ctx(), "echo hi", 10)
    assert out.startswith("[已拦截]") and "enforced=False" in out
    assert "BARE_RUN_OUTPUT" not in out


def test_route_boundary_exception_is_fail_closed():
    """P0-89: 边界判定异常不再 return None 回落裸跑。"""
    from tuan_cli.tools import shell
    mgr = _manager()
    with patch("tuan_cli.sandbox.manager.SandboxManager", return_value=mgr), \
         patch("tuan_cli.sandbox.os_boundary.OsBoundary.decide",
               side_effect=OSError("probe broken")):
        out = shell._route_sandbox_isolation(_ctx(), "echo hi", 10)
    assert out.startswith("[已拦截]") and "fail-closed" in out
    assert mgr.execute_isolated.call_count == 0


def test_off_is_the_only_background_escape_hatch():
    """P0-92: 后台 `!` 路径也必须过 OS 边界, enforced 时不许裸跑。"""
    from tuan_cli.tools import shell
    ctx = SimpleNamespace(kernel=None, workspace="/tmp/ws", yolo=False, confirm=None,
                          plan_mode=False)
    mgr = _manager()
    with patch("tuan_cli.sandbox.manager.SandboxManager", return_value=mgr), \
         patch("tuan_cli.sandbox.os_boundary.OsBoundary._probe_backend",
               return_value=("bwrap-hardened", True)):
        out = shell._start_background(ctx, "! echo hi")
    assert "后台命令不支持 OS 级执行边界" in out


def test_strong_backend_name_without_execution_branch_is_refused():
    """P0-90: 强后端名字没有任何 OS 级执行分支时 fail-closed, 不落 local。"""
    from tuan_cli.sandbox.manager import SandboxManager
    from tuan_cli.sandbox.verdict import Verdict
    m = SandboxManager()
    v = Verdict(isolate=True, backend="microvm", enforced=True)
    res = m._execute_backend_raw("echo hi", v, "/tmp", 10)
    assert res.enforced is False and res.returncode == -1
    assert getattr(res, "terminal_refusal", False)
    assert "fail-closed" in (res.error or "")


# ================================================================ 第十七轮: 闭合后新面
def test_decided_false_is_fail_closed():
    """P0-95: 隔离执行器返回 decided=False 不得回落 bare Popen。"""
    from tuan_cli.tools import shell
    mgr = _manager()
    mgr.execute_isolated.return_value = SimpleNamespace(
        decided=False, returncode=0, error="", enforced=False,
        backend="bwrap-hardened", as_shell_text=lambda: "BARE")
    with patch("tuan_cli.sandbox.manager.SandboxManager", return_value=mgr), \
         patch("tuan_cli.sandbox.os_boundary.OsBoundary._probe_backend",
               return_value=("bwrap-hardened", True)):
        out = shell._route_sandbox_isolation(_ctx(), "echo hi", 10)
    assert out.startswith("[已拦截]") and "decided=False" in out


def test_unknown_backend_name_is_refused_not_bare():
    """P0-97: 任何非 local 的未知后端名都不得落 local 裸跑。"""
    from tuan_cli.sandbox.manager import SandboxManager
    from tuan_cli.sandbox.verdict import Verdict
    m = SandboxManager()
    for name in ("unknown", "BWRAP-HARDENED", "bwrap_hardened", "strongbox"):
        r = m._execute_backend_raw("echo BARE", Verdict(isolate=True, backend=name,
                                                        enforced=True), "/tmp", 10)
        assert r.returncode == -1 and not r.enforced, name
        assert getattr(r, "terminal_refusal", False), name


def test_provider_without_enforcement_is_terminal_refusal():
    """P0-98: provider 自报 enforced=False 时不得把 rc=0 结果当成功。"""
    from tuan_cli.sandbox.manager import SandboxManager
    from tuan_cli.sandbox.verdict import Verdict
    m = SandboxManager()
    r = m._execute_backend_raw("echo BARE", Verdict(isolate=True, backend="docker",
                                                    enforced=True), "/tmp", 10)
    assert r.returncode == -1 and not r.enforced
    assert getattr(r, "terminal_refusal", False)
