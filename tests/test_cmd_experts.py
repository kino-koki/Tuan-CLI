"""cmd_experts tests -- 专家 Agent 系统 CLI。"""
from __future__ import annotations

import json
from types import SimpleNamespace

from tuan_cli.cli import cmd_experts as P


class TestList:
    def test_list_text(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd="list", json=False))
        assert rc == 0
        out = capsys.readouterr().out
        assert "专家 Agent 系统" in out
        assert "盾爷" in out

    def test_list_json(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd="list", json=True))
        assert rc == 0
        d = json.loads(capsys.readouterr().out)
        assert d["count"] == 12
        assert len(d["experts"]) == 12

    def test_default_is_list(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd=None, json=False))
        assert rc == 0
        assert "专家 Agent 系统" in capsys.readouterr().out


class TestGet:
    def test_get_known(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd="get", expert_id="sec_guard", json=False))
        assert rc == 0
        out = capsys.readouterr().out
        assert "盾爷" in out
        assert "security_auditor" in out

    def test_get_json(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd="get", expert_id="builder", json=True))
        assert rc == 0
        d = json.loads(capsus_dummy := capsys.readouterr().out)
        assert d["expert_id"] == "builder"
        assert d["name"] == "码农阿强"

    def test_get_unknown_returns_error(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd="get", expert_id="nope", json=False))
        assert rc == 1
        assert "未找到专家" in capsys.readouterr().out


class TestSuggest:
    def test_suggest_security(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd="suggest", task="审查认证安全性", json=False))
        assert rc == 0
        out = capsys.readouterr().out
        assert "推荐专家" in out

    def test_suggest_json(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd="suggest", task="写测试", json=True))
        assert rc == 0
        d = json.loads(capsys.readouterr().out)
        assert d["suggested_expert"] == "test_whisperer"

    def test_suggest_empty_task(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(experts_cmd="suggest", task="", json=False))
        assert rc == 1


class TestTeam:
    def test_team_dry_run(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="实现+测试+审查",
            max_experts=3, dry_run=True, json=False,
        ))
        assert rc == 0
        out = capsys.readouterr().out
        assert "组建团队" in out
        assert "dry-run" in out

    def test_team_json_dry_run(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="安全审查",
            max_experts=2, dry_run=True, json=True,
        ))
        assert rc == 0
        d = json.loads(capsys.readouterr().out)
        assert d["dry_run"] is True
        assert 1 <= len(d["team"]) <= 2

    def test_team_without_execute_reports_not_executed(self, capsys):
        """默认只组建团队, 如实说明未执行, 不伪造 '✓ 完成' 输出。"""
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="实现功能",
            max_experts=2, dry_run=False, execute=False, json=False,
        ))
        assert rc == 0
        out = capsys.readouterr().out
        assert "执行结果" in out and "未执行" in out
        assert "本地模拟" not in out and "完成:" not in out
        assert "黑板 keys" in out

    def test_team_json_reports_execution_backend(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="安全审查",
            max_experts=2, dry_run=False, execute=False, json=True,
        ))
        assert rc == 0
        d = json.loads(capsys.readouterr().out)
        assert d["executed"] is False
        assert d["execution_backend"] == "none"

    def test_team_execute_uses_real_dispatch(self, capsys, monkeypatch):
        """--execute 走可注入的真实 dispatch; 每位专家各派发一次。"""
        seen = []

        def fake_dispatch(expert, prompt, ctx):
            seen.append((expert.expert_id, prompt, ctx))
            return f"真实产出:{expert.expert_id}"

        monkeypatch.setattr(P, "_make_subagent_dispatch", lambda: fake_dispatch)
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="实现功能 + 审查",
            max_experts=3, dry_run=False, execute=True, json=False,
        ))
        assert rc == 0
        # team.run 传专家专属 prompt + 真实 ctx (goal/board/depends_results)
        assert seen and all(p and ctx.get("goal") and "board" in ctx
                            for _, p, ctx in seen)
        out = capsys.readouterr().out
        assert "SubAgentPool 真实派发" in out
        assert "真实产出:" in out

    def test_team_execute_failure_is_reported_not_faked(self, capsys, monkeypatch):
        def bad_dispatch(expert, prompt, ctx):
            raise RuntimeError("子 Agent 不可用")

        monkeypatch.setattr(P, "_make_subagent_dispatch", lambda: bad_dispatch)
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="实现功能",
            max_experts=2, dry_run=False, execute=True, json=False,
        ))
        assert rc == 1
        out = capsys.readouterr().out
        assert "子 Agent 不可用" in out
        assert "✓" not in out  # 不虚报任何专家完成

    def test_team_execute_backend_unavailable_is_explicit(self, capsys, monkeypatch):
        def boom():
            raise RuntimeError("模型未配置")

        monkeypatch.setattr(P, "_make_subagent_dispatch", boom)
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="实现功能",
            max_experts=2, dry_run=False, execute=True, json=False,
        ))
        assert rc == 1
        assert "真实执行后端不可用" in capsys.readouterr().out

    def test_team_empty_task(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="", max_experts=3, dry_run=False, json=False,
        ))
        assert rc == 1


class TestSubagentDispatchAssembly:
    """_make_subagent_dispatch 真的把专家/上下文喂给 SubAgentPool, 不伪造输出。"""

    def test_dispatch_builds_task_and_rejects_failure(self, monkeypatch):
        from types import SimpleNamespace as NS
        from tuan_cli.core import expert_agents as EA

        captured = {}

        class FakePool:
            def __init__(self, **kw):
                captured["pool_kw"] = kw

            def dispatch(self, tasks):
                captured["tasks"] = tasks
                return [NS(ok=True, output="真实模型产出", error=None)]

        class FakeKernel:
            def require(self, name):
                assert name == "config"
                return NS(get=lambda k, d=None: d)

        monkeypatch.setattr("tuan_cli.app.build_kernel", lambda: FakeKernel())
        monkeypatch.setattr("tuan_cli.core.subagents.SubAgentPool", FakePool)

        fn = P._make_subagent_dispatch()
        expert = EA.EXPERT_ROSTER.get("builder")
        out = fn(expert, "写代码", {"goal": "做项目",
                                    "board": None,
                                    "depends_results": {"sec_guard": "安全建议"}})
        assert out == "真实模型产出"
        task = captured["tasks"][0]
        assert task.task_id == "expert-builder"
        assert "[专家" in task.prompt and "写代码" in task.prompt
        assert "团队目标: 做项目" in task.prompt
        assert "安全建议" in task.prompt
        assert task.meta == {"expert_id": "builder"}

        # 失败结果必须抛, 由 ExpertTeam.run 记成 failed
        class FailPool(FakePool):
            def dispatch(self, tasks):
                return [NS(ok=False, output="", error="模型超时")]

        monkeypatch.setattr("tuan_cli.core.subagents.SubAgentPool", FailPool)
        fn2 = P._make_subagent_dispatch()
        import pytest
        with pytest.raises(RuntimeError, match="模型超时"):
            fn2(expert, "写代码", {"goal": "g", "board": None,
                                   "depends_results": {}})
