"""Agent SDK 门面测试 (进程内 agent + 回调式 hooks + permissions 注入)。

覆盖:
- SdkConfig / SdkAgent 装配: 真实 kernel + create_agent (bare 模式, Mock 模型)
- run() 事件流: assistant / tool_use / tool_result / user 事件形状
- permissions: bypassPermissions / 默认 fail-closed / 显式 confirm 注入
- hooks: register_inproc 挂在真实 agent.ctx.hooks, PreToolUse 裁决 (block)
- bare 模式 hooks 降级警告 (不伪造注册)
- cancel / close / agent / kernel 代理
- HookManager.register_inproc 直接单测: 注册/装饰器/未知事件/注销/枚举/异常闭合
"""

import json

import pytest

from tuan_cli.app import build_kernel
from tuan_cli.core.agent import Agent
from tuan_cli.hooks import HookManager
from tuan_cli.models.base import ModelAdapter, ModelResponse, ToolCall
from tuan_cli.sdk import SdkAgent, SdkConfig, SdkEvent, SdkResult


class MockModel(ModelAdapter):
    name = "mock"

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def chat(self, messages, tools=None, stream=False, on_token=None, **kwargs):
        self.calls.append(messages)
        resp = self.script.pop(0)
        if stream and resp.content and on_token:
            on_token(resp.content)
        return resp


def _make_agent(tmp_path, script, **sdk_kwargs):
    """构造 SdkAgent (bare 内核 + Mock 模型), 返回 (sdk, mock)。"""
    mock_holder = {}

    def _patch(kernel):
        config = kernel.require("config")
        config.data["agent"]["skill_nudge_interval"] = 0
        kernel.unprovide("model_adapter")
        mock = MockModel(script)
        mock_holder["mock"] = mock
        kernel.provide("model_adapter", mock, owner="test")

    sdk = SdkAgent(SdkConfig(
        workspace=str(tmp_path), bare=True, kernel_patch=_patch,
        **sdk_kwargs))
    sdk._ensure()
    return sdk, mock_holder["mock"]


# ---------------------------------------------------------------- 事件流

def test_run_emits_event_stream(tmp_path):
    sdk, _ = _make_agent(tmp_path, [
        ModelResponse(tool_calls=[ToolCall(
            id="c1", name="write_file",
            arguments=json.dumps({"path": "out.txt", "content": "hi"}))]),
        ModelResponse(content="完成"),
    ], permission_mode="bypassPermissions")
    result = sdk.run("写文件")
    assert isinstance(result, SdkResult)
    assert result.text == "完成"
    types = [e.type for e in result.events]
    assert "tool_use" in types
    assert "tool_result" in types
    assert "assistant" in types
    # tool_use 事件带工具名与参数
    tu = [e for e in result.events if e.type == "tool_use"][0]
    assert tu.tool == "write_file"
    assert "out.txt" in tu.args
    # 文件真实写入
    assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "hi"
    assert result.turn_count >= 1
    assert "prompt_tokens" in result.usage


def test_run_on_event_observer_called(tmp_path):
    sdk, _ = _make_agent(tmp_path, [
        ModelResponse(content="ok")], permission_mode="bypassPermissions")
    seen = []
    sdk.run("hi", on_event=seen.append)
    assert seen
    assert all(isinstance(e, SdkEvent) for e in seen)


def test_run_error_event(tmp_path):
    # 模型抛异常 -> on_error 事件
    class BoomModel(MockModel):
        def chat(self, messages, tools=None, stream=False, on_token=None, **kwargs):
            raise RuntimeError("boom")

    def _patch(kernel):
        config = kernel.require("config")
        config.data["agent"]["skill_nudge_interval"] = 0
        kernel.unprovide("model_adapter")
        kernel.provide("model_adapter", BoomModel([]), owner="test")

    sdk = SdkAgent(SdkConfig(workspace=str(tmp_path), bare=True,
                             permission_mode="bypassPermissions",
                             kernel_patch=_patch))
    result = sdk.run("hi")
    assert any(e.type == "error" for e in result.events)


# ---------------------------------------------------------------- permissions

def test_default_fail_closed_denies_dangerous(tmp_path):
    sdk, _ = _make_agent(tmp_path, [
        ModelResponse(tool_calls=[ToolCall(
            id="c1", name="run_shell",
            arguments=json.dumps({"command": "echo hi"}))]),
        ModelResponse(content="被拒绝了"),
    ])  # 默认 confirm -> fail-closed 拒绝
    result = sdk.run("执行 echo")
    assert result.text == "被拒绝了"
    tool_msgs = [m for m in result.messages if m.get("role") == "tool"]
    assert tool_msgs and "已拒绝" in tool_msgs[0]["content"]


def test_bypass_permissions_allows(tmp_path):
    sdk, _ = _make_agent(tmp_path, [
        ModelResponse(tool_calls=[ToolCall(
            id="c1", name="run_shell",
            arguments=json.dumps({"command": "echo hi"}))]),
        ModelResponse(content="done"),
    ], permission_mode="bypassPermissions")
    result = sdk.run("执行 echo")
    assert result.text == "done"


def test_explicit_confirm_injected(tmp_path):
    answers = []
    sdk, _ = _make_agent(tmp_path, [
        ModelResponse(tool_calls=[ToolCall(
            id="c1", name="run_shell",
            arguments=json.dumps({"command": "echo hi"}))]),
        ModelResponse(content="done"),
    ], confirm=lambda q: answers.append(q) or True)
    result = sdk.run("执行 echo")
    assert result.text == "done"
    assert answers  # confirm 回调确实被调用


# ---------------------------------------------------------------- hooks

def test_inproc_hook_blocks_pre_tool_use(tmp_path):
    blocked = []
    sdk, _ = _make_agent(tmp_path, [
        ModelResponse(tool_calls=[ToolCall(
            id="c1", name="run_shell",
            arguments=json.dumps({"command": "echo hi"}))]),
        ModelResponse(content="hook 已阻断"),
    ], permission_mode="bypassPermissions",
        hooks=[("PreToolUse", "run_shell",
                lambda p: blocked.append(p.get("tool_name")) or
                {"decision": "block", "reason": "by sdk"})])
    result = sdk.run("执行 echo")
    assert result.text == "hook 已阻断"
    assert blocked  # 回调被调用
    hm = sdk.agent.ctx.hooks
    assert hm is not None
    assert ("PreToolUse", "run_shell") in hm.inproc_hooks()


def test_inproc_hook_error_fails_closed(tmp_path):
    # 回调抛异常 -> 故障闭合 (on_failure=block) -> 工具不执行
    def boom(_p):
        raise RuntimeError("hook broken")

    sdk, _ = _make_agent(tmp_path, [
        ModelResponse(tool_calls=[ToolCall(
            id="c1", name="write_file",
            arguments=json.dumps({"path": "x.txt", "content": "x"}))]),
        ModelResponse(content="hook 故障闭合"),
    ], permission_mode="bypassPermissions",
        hooks=[("PreToolUse", "*", boom)])
    result = sdk.run("写文件")
    assert result.text == "hook 故障闭合"
    assert not (tmp_path / "x.txt").exists()  # 工具未执行


def test_bare_mode_hooks_self_assembled(tmp_path):
    # bare 模式 create_agent 不注入 HookManager; SDK 作为嵌入方自行装配,
    # 让进程内回调有真实消费者 (tools/base.py 读 ctx.hooks), 并留痕来源。
    sdk = SdkAgent(SdkConfig(workspace=str(tmp_path), bare=True,
                             permission_mode="bypassPermissions",
                             hooks=[("PreToolUse", "*", lambda p: None)]))
    sdk._ensure()
    assert any("hooks 挂载来源" in w for w in sdk.warnings)
    assert sdk.agent.ctx.hooks is not None
    assert sdk.agent.ctx.hooks.inproc_hooks() == [("PreToolUse", "*")]


def test_no_hooks_no_warning(tmp_path):
    # 无 hooks 配置时, 不产生挂载来源/未挂载警告
    sdk = SdkAgent(SdkConfig(workspace=str(tmp_path), bare=True,
                             permission_mode="bypassPermissions"))
    sdk._ensure()
    assert not any("hooks" in w for w in sdk.warnings)


# ---------------------------------------------------------------- 代理

def test_cancel_and_close_proxies(tmp_path):
    sdk, _ = _make_agent(tmp_path, [ModelResponse(content="ok")],
                         permission_mode="bypassPermissions")
    sdk.cancel()  # 未运行: no-op
    assert sdk.agent is not None
    assert sdk.kernel is not None
    sdk.close()
    assert sdk.kernel is None


# ---------------------------------------------------------------- HookManager 直测

def test_register_inproc_roundtrip():
    mgr = HookManager({"hooks": {"enabled": True}})
    fn = lambda p: {"decision": "block"}  # noqa: E731
    spec = mgr.register_inproc("PreToolUse", "*", fn)
    assert spec is not None
    assert mgr.inproc_hooks() == [("PreToolUse", "*")]
    assert mgr.unregister_inproc("PreToolUse", "*", fn) == 1
    assert mgr.inproc_hooks() == []


def test_register_inproc_decorator():
    mgr = HookManager({"hooks": {"enabled": True}})

    @mgr.register_inproc("PostToolUse", "*")
    def _cb(payload):
        return None

    assert mgr.inproc_hooks() == [("PostToolUse", "*")]
    assert mgr.clear_inproc() == 1
    assert mgr.inproc_hooks() == []


def test_register_inproc_unknown_event():
    mgr = HookManager({"hooks": {"enabled": True}})
    spec = mgr.register_inproc("BogusEvent", "*", lambda p: None)
    assert spec is None  # 未知事件不注册, 记审计


def test_register_inproc_requires_callable():
    mgr = HookManager({"hooks": {"enabled": True}})
    with pytest.raises(TypeError):
        mgr.register_inproc("PreToolUse", "*", "not-callable")


def test_inproc_same_decision_as_command():
    # 进程内回调返回 JSON decision, 与 command hook 同样走 _exit_gate 裁决
    mgr = HookManager({"hooks": {"enabled": True}})
    mgr.register_inproc("PreToolUse", "*",
                        lambda p: {"decision": "block",
                                   "reason": "inproc-block"})
    d = mgr.run_pre("run_shell", {"command": "echo hi"}, dangerous=True)
    assert d.block is True
    assert "inproc-block" in d.reason
    assert d.failure_kind == ""  # 主动 block, 非故障


def test_inproc_return_none_no_block():
    mgr = HookManager({"hooks": {"enabled": True}})
    mgr.register_inproc("PreToolUse", "*", lambda p: None)
    d = mgr.run_pre("write_file", {"path": "x.txt"}, dangerous=False)
    assert d.block is False
    assert d.failure_kind == ""
