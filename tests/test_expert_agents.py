"""expert_agents tests -- 专家 Agent 系统 (核心层)。"""
from __future__ import annotations

import pytest

from tuan_cli.core.expert_agents import (
    EXPERT_ROSTER,
    Expert,
    ExpertResult,
    ExpertTeam,
    build_team_for_task,
    suggest_expert,
)


# ---------------------------------------------------------------- 预置专家

class TestPresetExperts:
    def test_roster_has_12_experts(self):
        assert len(EXPERT_ROSTER.list_all()) == 12

    def test_all_experts_have_valid_role(self):
        for e in EXPERT_ROSTER.list_all():
            assert e.role is not None
            assert e.role.role_id == e.role_id

    def test_all_experts_have_valid_personality(self):
        for e in EXPERT_ROSTER.list_all():
            assert e.personality is not None
            assert e.personality.key == e.personality_key

    def test_expert_ids_unique(self):
        ids = [e.expert_id for e in EXPERT_ROSTER.list_all()]
        assert len(ids) == len(set(ids))

    def test_get_known_expert(self):
        e = EXPERT_ROSTER.get("sec_guard")
        assert e is not None
        assert e.name == "盾爷"
        assert e.role_id == "security_auditor"

    def test_get_unknown_expert_returns_none(self):
        assert EXPERT_ROSTER.get("nonexistent") is None


# ---------------------------------------------------------------- 路由

class TestRouting:
    def test_suggest_security_task(self):
        expert = suggest_expert("审查这段认证代码的安全性")
        assert expert.expert_id == "sec_guard"

    def test_suggest_implementation_task(self):
        expert = suggest_expert("实现用户登录功能")
        # 应该匹配到 builder 或其他实现类专家
        assert expert.role_id in ("implementer", "architect", "debugger", "reviewer", "tester", "documenter", "security_auditor")

    def test_suggest_debug_task(self):
        expert = suggest_expert("修复这个空指针崩溃 bug")
        assert expert.expert_id == "bug_hunter"

    def test_suggest_test_task(self):
        expert = suggest_expert("写单元测试覆盖率 80%")
        assert expert.expert_id == "test_whisperer"

    def test_suggest_returns_expert_object(self):
        expert = suggest_expert("任意任务")
        assert isinstance(expert, Expert)

    def test_by_role(self):
        reviewers = EXPERT_ROSTER.by_role("reviewer")
        assert len(reviewers) >= 2  # code_critic, data_sage, ux_whisperer


# ---------------------------------------------------------------- system_prompt

class TestSystemPrompt:
    def test_prompt_contains_identity(self):
        e = EXPERT_ROSTER.get("sec_guard")
        prompt = e.system_prompt()
        assert "盾爷" in prompt
        assert "sec_guard" in prompt

    def test_prompt_contains_personality_tone(self):
        e = EXPERT_ROSTER.get("builder")
        prompt = e.system_prompt()
        # personality.tone 是语气词列表
        assert any(tone in prompt for tone in e.personality.tone)

    def test_prompt_contains_role_instructions(self):
        e = EXPERT_ROSTER.get("code_critic")
        prompt = e.system_prompt()
        # 角色系统提示应该包含质量标准
        assert any(criterion in prompt for criterion in e.role.quality_criteria)


# ---------------------------------------------------------------- ExpertTeam

class TestExpertTeam:
    def test_from_task_auto_selects_experts(self):
        team = build_team_for_task("实现功能 + 测试 + 安全审查", max_experts=3)
        assignments = team.list_assignments()
        assert 1 <= len(assignments) <= 3

    def test_team_assign_manual(self):
        team = ExpertTeam(goal="test")
        team.assign("builder", prompt="写代码")
        team.assign("test_whisperer", prompt="写测试", depends_on=["builder"])
        assignments = team.list_assignments()
        assert len(assignments) == 2

    def test_team_assign_unknown_expert_raises(self):
        team = ExpertTeam(goal="test")
        with pytest.raises(ValueError, match="专家未注册"):
            team.assign("nonexistent", prompt="...")

    def test_team_run_mock_dispatch(self):
        team = ExpertTeam(goal="test")
        team.assign("builder", prompt="写代码")

        def mock_dispatch(expert, prompt, ctx):
            return f"done by {expert.name}"

        results = team.run(mock_dispatch)
        assert len(results) == 1
        assert results[0].status == "ok"
        assert results[0].expert_name == "码农阿强"
        assert "done by" in str(results[0].output)

    def test_team_run_with_dependency_chain(self):
        team = ExpertTeam(goal="test")
        team.assign("builder", prompt="写代码")
        team.assign("test_whisperer", prompt="写测试", depends_on=["builder"])
        team.assign("code_critic", prompt="审查", depends_on=["builder"])

        execution_order = []

        def mock_dispatch(expert, prompt, ctx):
            execution_order.append(expert.expert_id)
            return f"ok"

        team.run(mock_dispatch)
        # builder 应该最先执行
        assert execution_order[0] == "builder"

    def test_team_run_skips_on_failed_dependency(self):
        team = ExpertTeam(goal="test")
        team.assign("builder", prompt="写代码")
        team.assign("test_whisperer", prompt="写测试", depends_on=["builder"])

        def failing_dispatch(expert, prompt, ctx):
            if expert.expert_id == "builder":
                raise Exception("boom")
            return "should not reach here"

        results = team.run(failing_dispatch)
        statuses = {r.expert_id: r.status for r in results}
        assert statuses["builder"] == "failed"
        assert statuses["test_whisperer"] == "skipped"

    def test_team_board_snapshot_after_run(self):
        team = ExpertTeam(goal="test")
        team.assign("builder", prompt="写代码")
        team.run(lambda e, p, c: "output")
        snapshot = team.board_snapshot()
        assert "result:builder" in snapshot

    def test_team_summary(self):
        team = build_team_for_task("测试任务", max_experts=2)
        summary = team.summary()
        assert "goal" in summary
        assert "experts" in summary
        assert "board_stats" in summary


# ---------------------------------------------------------------- 序列化

class TestSerialization:
    def test_expert_to_dict(self):
        e = EXPERT_ROSTER.get("sec_guard")
        d = e.to_dict()
        assert d["expert_id"] == "sec_guard"
        assert d["name"] == "盾爷"
        assert d["role"] == "security_auditor"
        assert d["personality"] == "sharp_tongued"
        assert isinstance(d["handles"], list)
        assert isinstance(d["preferred"], list)

    def test_list_experts_function(self):
        from tuan_cli.core.expert_agents import list_experts
        experts = list_experts()
        assert len(experts) == 12
        assert all(isinstance(e, dict) for e in experts)
