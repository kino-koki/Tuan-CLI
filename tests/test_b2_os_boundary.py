# -*- coding: utf-8 -*-
"""B2 最后一项 os_sandbox 真补齐回归: OS 级默认执行边界。

核销「L3 只在 verdict.isolate 时介入」这条硬理由被真消除: 所有 shell 命令
都过一次 OS 边界判定, 有真内核强制后端时逐命令纳入边界, 无能力平台如实
降级 (既有路径逐字不变), required 模式 fail-closed 拒绝; 不翻出厂禁网默认、
不伪造 enforced、不新开进程出口。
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
def test_auto_without_strong_is_honest_degradation(backend, available):
    d = _b("auto", lambda _p, b=backend, a=available: (b, a)).decide()
    assert d.status == "degraded" and not d.applies and not d.strong
    assert "如实降级" in d.reason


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
    assert auto.status == "probe_failed" and not auto.applies
    assert req.status == "probe_failed" and req.applies   # fail-closed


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
    assert st["default_behavior_when_no_strong"] == "degraded (不假装 enforced)"
    assert st["decision"]["status"] == "enforced" and st["network"] is False


# ================================================================ 生产接线
class _Result:
    decided = True
    returncode = 0
    error = ""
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


def test_no_strong_backend_auto_keeps_legacy_path_verbatim():
    ctx = _ctx()
    out, mgr = _route(ctx, probe=("local", True))
    assert out is None and mgr.execute_isolated.call_count == 0
    assert ctx._os_boundary["status"] == "degraded"


def test_required_mode_blocks_before_any_execution():
    ctx = _ctx()
    mgr = _manager({"backend": "auto", "os_boundary": {"mode": "required"}})
    out, m = _route(ctx, manager=mgr, probe=("local", True))
    assert out.startswith("[已拦截]") and "fail-closed" in out
    assert m.execute_isolated.call_count == 0


def test_existing_l3_isolate_verdict_is_not_rewritten():
    from tuan_cli.sandbox.verdict import Verdict
    ctx = _ctx()
    v = Verdict(isolate=True, backend="docker", enforced=True)
    ctx._sandbox_verdict = v
    out, mgr = _route(ctx, probe=("local", True))   # 故意让边界探测无强后端
    assert out == "OS_BOUNDARY_OK"
    assert mgr.execute_isolated.call_args[0][1] is v   # 历史裁决原样传递
    assert not hasattr(ctx, "_os_boundary")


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
    assert out.startswith("exit=-1") and "backend refused" in out
    assert "[OS 边界终态拒绝]" in out and "超时" not in out  # 终态, 不回落 bare Popen


# ================================================================ 姿态 / 配置 / catalog
def test_boundary_lines_and_doctor_wiring():
    lines = boundary_lines(probe=lambda _p: ("bwrap-hardened", True))
    assert len(lines) == 1 and "os boundary:" in lines[0]
    assert "status=enforced" in lines[0] and "applies=yes" in lines[0]
    assert "ANSI" not in lines[0]
    from tuan_cli.core.runtime_posture import os_boundary_lines
    assert "status=degraded" in os_boundary_lines(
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
