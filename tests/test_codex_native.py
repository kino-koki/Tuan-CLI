"""CodeX-CLI 原生工具融入测试 (开源 github.com/openai/codex; 离线, 不依赖网络)。

覆盖:
- 插件注册: builtin_tool_plugins() + 生产内核 build_kernel()
- 分层: codex_native 组应判 deferred (不进默认 schema)
- 校验分支: 空 prompt / 非法 sandbox / 非法 mcp-plugin action / 空 task_id 等
- 参数构造: mock _run, 断言 codex exec/review 的 argv 透传正确 (跨平台, 不真调进程)
- 真实能力面: codex_capability 返回目录 (本机装了 codex 时 available=True)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

WORKSPACE = Path(__file__).resolve().parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))


class MockToolContext:
    def __init__(self):
        self.workspace = str(WORKSPACE)
        self.session = None


@pytest.fixture
def ctx():
    return MockToolContext()


# ============================================================ 注册与分层


def test_plugin_in_builtin_tool_plugins():
    from tuan_cli.tools import builtin_tool_plugins

    names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
    assert "deep_integration.codex_native" in names


def test_tools_registered_in_production_kernel():
    from tuan_cli.app import build_kernel

    k = build_kernel()
    reg = k.require("tool_registry")
    for name in ("codex_capability", "codex_exec", "codex_resume", "codex_review",
                 "codex_apply", "codex_mcp", "codex_plugin", "codex_doctor"):
        assert reg.get(name) is not None, f"codex 原生工具未注册: {name}"


def test_codex_native_group_is_deferred():
    """codex_native 组应判 deferred —— 不进默认 schema, 仅按名/经 tool_search 发现。"""
    from tuan_cli.tools.tiers import effective_tier, group_is_deferred

    assert group_is_deferred("codex_native") is True
    for name in ("codex_exec", "codex_review", "codex_apply"):
        assert effective_tier(name, "codex_native") == "deferred"


def test_codex_tools_not_in_default_exposure():
    from tuan_cli.app import build_kernel

    k = build_kernel()
    reg = k.require("tool_registry")
    exposed = {s["function"]["name"] for s in reg.schemas(exposure="standard")}
    assert "codex_exec" not in exposed
    assert "codex_review" not in exposed


# ============================================================ 校验分支


def test_exec_requires_prompt(ctx):
    from tuan_cli.tools.codex_native import codex_exec

    out = codex_exec(ctx, prompt="")
    assert "请提供 prompt" in out


def test_exec_rejects_bad_sandbox(ctx):
    from tuan_cli.tools.codex_native import codex_exec

    out = codex_exec(ctx, prompt="hi", sandbox="bogus")
    assert "sandbox 仅支持" in out
    assert "read-only" in out


def test_resume_requires_session_or_last(ctx):
    from tuan_cli.tools.codex_native import codex_resume

    out = codex_resume(ctx)
    assert "请提供 session_id" in out


def test_apply_requires_task_id(ctx):
    from tuan_cli.tools.codex_native import codex_apply

    out = codex_apply(ctx, task_id="")
    assert "请提供 task_id" in out


def test_mcp_rejects_bad_action(ctx):
    from tuan_cli.tools.codex_native import codex_mcp

    out = codex_mcp(ctx, action="bogus")
    assert "不支持的 action" in out


def test_mcp_get_requires_name(ctx):
    from tuan_cli.tools.codex_native import codex_mcp

    out = codex_mcp(ctx, action="get")
    assert "需提供 name" in out


def test_plugin_rejects_bad_action(ctx):
    from tuan_cli.tools.codex_native import codex_plugin

    out = codex_plugin(ctx, action="bogus")
    assert "不支持的 action" in out


def test_unavailable_when_no_codex(ctx, monkeypatch):
    """找不到 codex 可执行时优雅降级 (返回不可用, 不抛异常)。"""
    import tuan_cli.tools.codex_native as cn

    monkeypatch.setattr(cn, "_codex_exe", lambda: None)
    out = cn.codex_exec(ctx, prompt="hi")
    assert "不可用" in out


# ============================================================ 参数构造 (mock _run)


def test_exec_builds_expected_argv(ctx, monkeypatch):
    """codex exec 的 flag 应正确透传到 argv (不真调进程)。"""
    import tuan_cli.tools.codex_native as cn

    captured: dict[str, list[str]] = {}

    def fake_run(args, timeout=240.0, cwd=""):
        captured["args"] = list(args)
        return 0, "ok output"

    monkeypatch.setattr(cn, "_codex_exe", lambda: "codex")
    monkeypatch.setattr(cn, "_run", fake_run)
    out = cn.codex_exec(ctx, prompt="do the task", model="o3",
                        sandbox="workspace-write", worktree=True,
                        ephemeral=True, config="a=b;c=d", json_output=True)
    args = captured["args"]
    assert args[0] == "codex" and args[1] == "exec"
    assert "--model" in args and "o3" in args
    assert "--sandbox" in args and "workspace-write" in args
    assert "--worktree" in args and "--ephemeral" in args
    assert "--json" in args
    # config 拆成多个 --config key=value
    assert args.count("--config") == 2
    assert args[-1] == "do the task"
    assert "ok output" in out


def test_exec_full_access_uses_bypass_flag(ctx, monkeypatch):
    import tuan_cli.tools.codex_native as cn

    captured: dict[str, list[str]] = {}

    def fake_run(args, timeout=240.0, cwd=""):
        captured["args"] = list(args)
        return 0, "ok"

    monkeypatch.setattr(cn, "_codex_exe", lambda: "codex")
    monkeypatch.setattr(cn, "_run", fake_run)
    cn.codex_exec(ctx, prompt="x", full_access=True)
    assert "--dangerously-bypass-approvals-and-sandbox" in captured["args"]


def test_review_builds_expected_argv(ctx, monkeypatch):
    import tuan_cli.tools.codex_native as cn

    captured: dict[str, list[str]] = {}

    def fake_run(args, timeout=240.0, cwd=""):
        captured["args"] = list(args)
        return 0, "review done"

    monkeypatch.setattr(cn, "_codex_exe", lambda: "codex")
    monkeypatch.setattr(cn, "_run", fake_run)
    out = cn.codex_review(ctx, uncommitted=True, base="main", title="t")
    args = captured["args"]
    assert args[:2] == ["codex", "review"]
    assert "--uncommitted" in args and "--base" in args and "main" in args
    assert "review done" in out


# ============================================================ 真实能力面


def test_capability_surface(ctx):
    """codex_capability 返回能力目录; 本机装了 codex 时 available=True。"""
    from tuan_cli.tools.codex_native import codex_capability

    d = json.loads(codex_capability(ctx))
    assert isinstance(d["available"], bool)
    assert set(d["commands"]) >= {"exec", "review", "apply", "mcp", "plugin", "doctor"}
    assert "read-only" in d["commands"]["exec"]["flags"]["-s/--sandbox"]


def test_capability_works_even_without_codex(ctx, monkeypatch):
    """没装 codex 时能力目录仍可返回 (available=False), 不崩。"""
    import tuan_cli.tools.codex_native as cn

    monkeypatch.setattr(cn, "_codex_exe", lambda: None)
    d = json.loads(cn.codex_capability(ctx))
    assert d["available"] is False


def test_dangerous_flags_marked(ctx):
    """委派/写类工具应标 dangerous (触发确认流程), 只读目录类不标。"""
    from tuan_cli.app import build_kernel

    k = build_kernel()
    reg = k.require("tool_registry")
    assert reg._tools["codex_exec"].dangerous is True
    assert reg._tools["codex_apply"].dangerous is True
    assert reg._tools["codex_capability"].dangerous is False