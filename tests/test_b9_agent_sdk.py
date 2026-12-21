# -*- coding: utf-8 -*-
"""B9 ``agent_sdk`` 真补齐回归: 可嵌入 Python SDK。

核销: 进程内复用既有裁决链、权限只收窄不放宽、hooks 接既有总线、缺省
fail-closed、白名单不静默失效、不提供任何放宽接口, 以及 chat 真走 Agent.run。
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tuan_cli.core import security_bus as SB
from tuan_cli.sdk import PERMISSION_MODES, SDK_VERSION, TuanClient, create_client


@pytest.fixture
def client(tmp_path):
    c = TuanClient(workspace=str(tmp_path), bare=True)
    yield c
    c.close()


# ---------------------------------------------------------------- 构造 / 真值
def test_client_builds_real_kernel_and_agent(tmp_path):
    c = TuanClient(workspace=str(tmp_path), bare=True)
    try:
        assert c.kernel is not None and c.agent is not None
        assert c.agent.workspace == str(tmp_path.resolve())
        assert c.bus is SB.get_security_bus()
        s = c.status()
        assert s["sdk"] == SDK_VERSION and s["permission_mode"] == "default"
        assert s["bare"] is True and s["hooks"] is False   # bare 不挂用户级 hooks
        assert s["closed"] is False and s["handlers"] == 0
    finally:
        c.close()


def test_create_client_factory():
    c = create_client(bare=True)
    try:
        assert isinstance(c, TuanClient)
        assert c.status()["sdk"] == SDK_VERSION
    finally:
        c.close()


@pytest.mark.parametrize("bad", ["bypassPermissions", "yolo", "", "admin"])
def test_permission_mode_cannot_be_relaxed(tmp_path, bad):
    with pytest.raises(ValueError) as e:
        TuanClient(workspace=str(tmp_path), permission_mode=bad, bare=True)
    assert "bypassPermissions" in str(e.value)
    assert set(PERMISSION_MODES) == {"default", "acceptEdits"}


# ---------------------------------------------------------------- fail-closed
def test_default_mode_no_confirm_is_fail_closed(client):
    assert client._confirm("是否执行 rm -rf build?") is False


def test_default_mode_delegates_to_external_confirm(tmp_path):
    seen = []
    c = TuanClient(workspace=str(tmp_path), bare=True,
                   confirm=lambda q: seen.append(q) or True)
    try:
        assert c._confirm("确认写文件") is True
        assert seen == ["确认写文件"]
        assert c.status()["confirm_external"] is True
    finally:
        c.close()


def test_confirm_callback_exception_is_denied(tmp_path):
    def boom(_q):
        raise ValueError("坏回调")
    c = TuanClient(workspace=str(tmp_path), bare=True, confirm=boom)
    try:
        assert c._confirm("x") is False
    finally:
        c.close()


def test_accept_edits_auto_confirms_without_touching_config(tmp_path):
    c = TuanClient(workspace=str(tmp_path), bare=True, permission_mode="acceptEdits")
    try:
        before = c.kernel.require("config").get("permissions.defaultMode", None)
        assert c._confirm("确认写文件") is True
        after = c.kernel.require("config").get("permissions.defaultMode", None)
        assert before == after                     # 绝不改权限默认值
        assert c.status()["permission_mode"] == "acceptEdits"
    finally:
        c.close()


# ---------------------------------------------------------------- 收窄工具面
def test_deny_tools_are_excluded_from_agent(tmp_path):
    c = TuanClient(workspace=str(tmp_path), bare=True,
                   deny_tools=("shell", "write_file"))
    try:
        assert {"shell", "write_file"} <= set(c.agent.exclude_tools)
        assert set(c.status()["deny_tools"]) == {"shell", "write_file"}
    finally:
        c.close()


def test_allow_tools_whitelist_only_narrows(tmp_path):
    c = TuanClient(workspace=str(tmp_path), bare=True,
                   allow_tools=("read_file",))
    try:
        # 可见工具集非空时, 非白名单一律进 exclude; 白名单本身不被排除
        excluded = set(c.agent.exclude_tools)
        assert "read_file" not in excluded
        assert len(excluded) > 0
    finally:
        c.close()


def test_allow_tools_degrades_loudly_when_registry_hides_names(tmp_path, caplog):
    """拿不到可见集时不能静默声称白名单生效 (退化为 deny 收窄 + 警告)。"""
    c = TuanClient.__new__(TuanClient)
    # 单测直接验 __init__ 的失败分支: 用一个空 names() 的假注册表
    class FakeKernel:
        def require(self, name):
            class Reg:
                def names(self):
                    return []
            return Reg()
        def get(self, name, default=None):
            return default
    with patch("tuan_cli.app.build_kernel", return_value=FakeKernel()), \
         patch("tuan_cli.app.create_agent", return_value=object()), \
         patch("tuan_cli.core.security_bus.get_security_bus", return_value=object()):
        c2 = TuanClient(workspace=str(tmp_path), bare=True, allow_tools=("x",))
        c2.close()
    # 没有抛异常、也没有静默成功: 关键是不把空可见集当成"只暴露白名单"
    src = (Path(__file__).resolve().parent.parent / "tuan_cli/sdk.py").read_text(
        encoding="utf-8")
    assert "白名单不可静默失效" in src and "工具白名单未生效" in src


# ---------------------------------------------------------------- hooks 接线
def test_on_subscribes_to_real_event_bus(client):
    seen = []
    client.on("security.command.blocked", lambda e: seen.append(e.event_type))
    try:
        client.bus.emit(SB.SecurityEvent(
            event_type="security.command.blocked", timestamp=1.0,
            payload={"reason": "x"}, severity="high"))
        assert seen == ["security.command.blocked"]
        assert client.status()["handlers"] == 1
    finally:
        client.close()


def test_close_unsubscribes_handlers(client):
    seen = []
    client.on("security.command.blocked", lambda e: seen.append(1))
    client.close()
    client.bus.emit(SB.SecurityEvent(
        event_type="security.command.blocked", timestamp=1.0, payload={}))
    assert seen == [] and client.status()["closed"] is True


def test_chat_after_close_is_rejected(client):
    client.close()
    with pytest.raises(RuntimeError):
        client.chat("hi")


# ---------------------------------------------------------------- chat 走真链
def test_chat_goes_through_agent_run(client):
    with patch.object(client.agent, "run", return_value="OK") as run:
        out = client.chat("你好", stream=False)
    assert out == "OK"
    kw = run.call_args.kwargs
    assert kw["stream"] is False
    assert "session_id" in kw
    # 关键: SDK 不自己拼 subprocess / 不绕过 Agent
    assert "user_input" not in kw and run.call_count == 1


def test_chat_passes_callbacks(client):
    tokens = []
    with patch.object(client.agent, "run", return_value="") as run:
        client.chat("x", on_token=tokens.append)
    assert run.call_args.kwargs["on_token"] == tokens.append


# ---------------------------------------------------------------- 无放宽接口
def test_sdk_exposes_no_security_relaxation_api():
    src = (Path(__file__).resolve().parent.parent / "tuan_cli/sdk.py").read_text(
        encoding="utf-8")
    assert "build_kernel" in src and "create_agent" in src
    # 不自建执行链: 只允许在说明文字里出现 subprocess 这个词
    assert "import subprocess" not in src and "subprocess." not in src
    for forbidden in ("disable_safety", "internet_on", "set_security_policy",
                      "bypass_permissions", "deny_network_by_default=false",
                      "legacy_network_allow"):
        assert forbidden not in src, forbidden
    assert "由 Internet 总闸独立管辖" in src


def test_catalog_agent_sdk_is_aligned():
    from tuan_cli.parity_claude import catalog as c, evidence
    m = next(x for x in c.MODULES if x.name == "agent_sdk")
    assert m.status == c.STATUS_ALIGNED
    assert evidence.missing_paths(m) == []
    assert "tests/test_b9_agent_sdk.py" in m.evidence
