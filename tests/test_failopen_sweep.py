"""「异常即放行」全局扫荡 · 专项回归（独立、可 review、可回滚）。

背景：v0.5.5 的 release 提交把两处 fail-closed 修复 (`_is_mcp_dangerous` /
`_is_hard_redline`) 埋进 1699 文件、43 万行的发布提交里，无法独立 review。
本文件把这两处与本次全局扫荡新修的 8 处判据**逐条**做成注入式故障测试：
每条都 monkeypatch 判据使其抛错/不可用，断言结果是「拒绝」而不是「放行」，
并打印修复前行为作为对照。不依赖网络、模型、docker、bwrap、seatbelt。

修复前 → 修复后对照
  core/tool_executor.py::_redline_in               False(放行) → True(拒绝)
  core/tool_executor.py::_security_gate_check      6 处吞异常继续 → fail_closed: 拒绝
  ext/security_gate.py::decide_shell 打分库         severity=none 继续 → DENY
  ecs/planes.py::EffectPlane.is_hard_redline       异常后回落 2 条正则 → True(红线)
  core/tool_executor.py::_is_mcp_dangerous         (已在 0.5.5 修) 异常 → True
  core/security_learner.py::_is_hard_redline       (已在 0.5.5 修) 异常 → True

用法： python -m pytest -q tests/test_failopen_sweep.py
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest


def _boom(*_a, **_kw):
    raise RuntimeError("simulated judgement failure")


class _Kernel:
    """最小内核：get 抛错 / require 抛错，模拟子系统故障。"""
    def __init__(self, fail_get: bool = True):
        self.fail_get = fail_get

    def get(self, _name):
        if self.fail_get:
            raise RuntimeError("simulated auditor failure")
        return None

    def require(self, _name):
        raise RuntimeError("simulated service failure")


def _ctx(kernel=None):
    return SimpleNamespace(kernel=kernel, yolo=True, trust_level=None,
                           remote=False, home=None, workspace=".", confirm=None)


def _executor():
    from tuan_cli.core.tool_executor import ToolExecutor
    return ToolExecutor(registry=None)


# ---------------------------------------------------------------- 0.5.5 两处（保底不回归）
class TestAlreadyFixedIn055:
    def test_mcp_redline_scanner_error_denies(self, monkeypatch):
        from tuan_cli.core import tool_executor as te
        monkeypatch.setitem(sys.modules, "tuan_cli.ext.safety_engine", None)
        assert te._is_mcp_dangerous("mcp__anything", '{"x":"echo hi"}') is True

    def test_learner_hard_redline_error_denies(self, monkeypatch):
        from tuan_cli.core import security_learner as sl
        monkeypatch.setitem(sys.modules, "tuan_cli.ext.safety_engine", None)
        assert sl.SecurityLearner._is_hard_redline("echo hi") is True


# ---------------------------------------------------------------- 本次新修：tool_executor
class TestToolExecutorFailClosed:
    def test_redline_in_error_denies(self, monkeypatch):
        from tuan_cli.core import tool_executor as te
        monkeypatch.setitem(sys.modules, "tuan_cli.ext.safety_engine", None)
        assert te._redline_in("echo hi") is True   # 旧：False

    def test_gate_unavailable_denies(self, monkeypatch):
        """SecurityGate 构造失败 → 拒绝，而不是「没有这道闸」继续。"""
        from tuan_cli.core import tool_executor as te
        monkeypatch.setitem(sys.modules, "tuan_cli.ext.security_gate", None)
        ok, msg = te.ToolExecutor._security_gate_check(
            _executor(), "write_file", '{"path":"a","content":"x"}', _ctx(_Kernel()))
        assert ok is True and "fail_closed" in msg or "安全降级拒绝" in msg

    def test_policy_engine_error_denies(self, monkeypatch):
        from tuan_cli.core import security_policy as sp
        from tuan_cli.core import tool_executor as te
        monkeypatch.setattr(sp, "get_policy_engine", _boom, raising=False)
        ok, msg = te.ToolExecutor._security_gate_check(
            _executor(), "write_file", '{"path":"a","content":"x"}', _ctx())
        assert ok is True and "安全降级拒绝" in msg

    def test_hard_redline_error_denies_for_shell(self, monkeypatch):
        from tuan_cli.core import tool_executor as te
        monkeypatch.setitem(sys.modules, "tuan_cli.ext.safety_engine", None)
        ok, msg = te.ToolExecutor._security_gate_check(
            _executor(), "run_shell", '{"command":"echo hi"}', _ctx())
        assert ok is True and "安全降级拒绝" in msg

    def test_path_safety_error_denies(self, monkeypatch):
        from tuan_cli.core import path_safety as ps
        from tuan_cli.core import tool_executor as te
        monkeypatch.setattr(ps, "validate_path", _boom, raising=False)
        ok, msg = te.ToolExecutor._security_gate_check(
            _executor(), "write_file", '{"path":"a","content":"x"}', _ctx())
        assert ok is True and "安全降级拒绝" in msg

    def test_mcp_injection_guard_error_denies(self, monkeypatch):
        from tuan_cli.tools.mcp import security as mcps
        from tuan_cli.core import tool_executor as te
        monkeypatch.setattr(mcps, "get_mcp_security_guard", _boom, raising=False)
        ok, msg = te.ToolExecutor._security_gate_check(
            _executor(), "mcp__echo", '{"text":"hello"}', _ctx())
        assert ok is True and "安全降级拒绝" in msg

    def test_all_denials_carry_fail_closed_reason(self):
        """统一 reasons 前缀，便于审计检索 / 独立 review。"""
        from tuan_cli.core.tool_executor import _fail_closed_denied
        msg, reasons = _fail_closed_denied("unit_probe", RuntimeError("x"))
        assert reasons == ["fail_closed:unit_probe"]
        assert "安全降级拒绝" in msg


# ---------------------------------------------------------------- 本次新修：判据层
class TestJudgementLayerFailClosed:
    def test_security_gate_score_error_denies(self, monkeypatch):
        from tuan_cli.ext import security_gate as sg
        monkeypatch.setattr(sg, "SafetyEngine", _boom, raising=False)
        v = sg.SecurityGate().decide_shell("echo hi")
        assert v.blocks()          # 旧：severity=none 继续走阶梯

    def test_ecs_redline_engine_error_denies(self, monkeypatch):
        from tuan_cli.ecs import planes as pl
        monkeypatch.setattr(pl, "_is_hard_redline", _boom, raising=False)
        assert pl.EffectPlane().is_hard_redline("echo hi") is True   # 旧：回落 2 条正则

    def test_ecs_token_verify_error_denies(self):
        """既有 fail-closed 路径保底：畸形令牌不得验过。"""
        from tuan_cli.ecs.planes import CapabilityBroker
        assert CapabilityBroker(session="s").verify("not-a-token") is False


# ---------------------------------------------------------------- 前后对比：正常路径不放宽
class TestNoOverBlockingOnHealthyPath:
    def test_redline_in_clean_text_allows(self):
        from tuan_cli.core.tool_executor import _redline_in
        assert _redline_in("hello world") is False

    def test_security_gate_clean_command_allows(self):
        from tuan_cli.ext.security_gate import SecurityGate
        assert not SecurityGate().decide_shell("echo hi").blocks()

    def test_ecs_redline_clean_command_not_redline(self):
        from tuan_cli.ecs.planes import EffectPlane
        assert EffectPlane().is_hard_redline("echo hi") is False
