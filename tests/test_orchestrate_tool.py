"""任务编排工具测试 (DAG + 故障恢复 + checkpoint; 离线, 不依赖真实模型)。

覆盖:
- 注册: builtin_tool_plugins() + 生产内核 build_kernel()
- 分层: orchestrate 组应判 deferred (不进默认 schema)
- orchestrate_plan: 合法 DAG / 环检测 / 非法 JSON / 重复 id / 空 group_id
- orchestrate_status: plan 前后状态
- orchestrate_run: 无模型时优雅降级 (不崩, 返回错误信息)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

WORKSPACE = Path(__file__).resolve().parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))


class _FakeCtx:
    def __init__(self, workspace):
        self.workspace = str(workspace)
        self.session = None
        self.kernel = None
        self.confirm = lambda _p: True


@pytest.fixture
def ctx(tmp_path):
    return _FakeCtx(tmp_path)


# ============================================================ 注册与分层


def test_plugin_in_builtin_tool_plugins():
    from tuan_cli.tools import builtin_tool_plugins

    names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
    assert "deep_integration.orchestrate" in names


def test_tools_registered_in_production_kernel():
    from tuan_cli.app import build_kernel

    k = build_kernel()
    reg = k.require("tool_registry")
    for name in ("orchestrate_plan", "orchestrate_run",
                 "orchestrate_status", "orchestrate_resume"):
        assert reg.get(name) is not None, f"编排工具未注册: {name}"


def test_orchestrate_group_is_deferred():
    from tuan_cli.tools.tiers import effective_tier, group_is_deferred

    assert group_is_deferred("orchestrate") is True
    for name in ("orchestrate_plan", "orchestrate_run"):
        assert effective_tier(name, "orchestrate") == "deferred"


def test_orchestrate_tools_not_in_default_exposure():
    from tuan_cli.app import build_kernel

    k = build_kernel()
    reg = k.require("tool_registry")
    exposed = {s["function"]["name"] for s in reg.schemas(exposure="standard")}
    assert "orchestrate_run" not in exposed
    assert "orchestrate_plan" not in exposed


# ============================================================ orchestrate_plan


def test_plan_valid_dag(ctx):
    from tuan_cli.tools.orchestrate_tool import orchestrate_plan

    nodes = [{"id": "a", "task": "写快排", "deps": []},
             {"id": "b", "task": "写测试", "deps": ["a"]}]
    out = orchestrate_plan(ctx, "g1", json.dumps(nodes, ensure_ascii=False))
    assert "编排计划" in out
    assert "无环" in out
    assert "g1" in out


def test_plan_detects_cycle(ctx):
    from tuan_cli.tools.orchestrate_tool import orchestrate_plan

    nodes = [{"id": "a", "task": "x", "deps": ["b"]},
             {"id": "b", "task": "y", "deps": ["a"]}]
    out = orchestrate_plan(ctx, "g1", json.dumps(nodes))
    assert "非法" in out or "环" in out


def test_plan_rejects_duplicate_id(ctx):
    from tuan_cli.tools.orchestrate_tool import orchestrate_plan

    nodes = [{"id": "a", "task": "x", "deps": []},
             {"id": "a", "task": "y", "deps": []}]
    out = orchestrate_plan(ctx, "g1", json.dumps(nodes))
    assert "重复" in out


def test_plan_rejects_bad_json(ctx):
    from tuan_cli.tools.orchestrate_tool import orchestrate_plan

    out = orchestrate_plan(ctx, "g1", "not json")
    assert "错误" in out


def test_plan_rejects_empty_group_id(ctx):
    from tuan_cli.tools.orchestrate_tool import orchestrate_plan

    nodes = [{"id": "a", "task": "x", "deps": []}]
    out = orchestrate_plan(ctx, "", json.dumps(nodes))
    assert "group_id" in out


# ============================================================ orchestrate_status


def test_status_before_plan_errors(ctx):
    from tuan_cli.tools.orchestrate_tool import orchestrate_status

    out = orchestrate_status(ctx, "nonexistent")
    assert "未找到" in out


def test_status_after_plan_shows_nodes(ctx):
    from tuan_cli.tools.orchestrate_tool import orchestrate_plan, orchestrate_status

    nodes = [{"id": "a", "task": "写快排", "deps": []},
             {"id": "b", "task": "写测试", "deps": ["a"]}]
    orchestrate_plan(ctx, "g1", json.dumps(nodes, ensure_ascii=False))
    out = orchestrate_status(ctx, "g1")
    assert "编排状态" in out
    assert "a" in out and "b" in out


# ============================================================ orchestrate_run


def test_run_without_plan_errors(ctx):
    from tuan_cli.tools.orchestrate_tool import orchestrate_run

    out = orchestrate_run(ctx, "nonexistent")
    assert "未找到" in out


def test_run_missing_subagent_degrades_gracefully(ctx):
    """无 kernel (无法创建 SubAgentPool) 时优雅降级: 节点失败→重试→回滚→返回摘要,
    不崩 (证明 Orchestrator 故障恢复正常)。"""
    from tuan_cli.tools.orchestrate_tool import orchestrate_plan, orchestrate_run

    nodes = [{"id": "a", "task": "写快排", "deps": []},
             {"id": "b", "task": "写测试", "deps": ["a"]}]
    orchestrate_plan(ctx, "g1", json.dumps(nodes, ensure_ascii=False))
    # ctx.kernel=None → SubAgentPool 无法创建 → 节点失败, 但 Orchestrator 应
    # 重试+回滚+返回摘要 (故障恢复), 而非抛异常崩掉。
    out = orchestrate_run(ctx, "g1")
    assert "编排完成" in out
    assert "failed" in out or "rolled_back" in out