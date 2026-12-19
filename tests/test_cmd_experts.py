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

    def test_team_real_run(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="实现功能",
            max_experts=2, dry_run=False, json=False,
        ))
        assert rc == 0
        out = capsys.readouterr().out
        assert "执行结果" in out
        assert "黑板 keys" in out

    def test_team_empty_task(self, capsys):
        rc = P.cmd_experts(SimpleNamespace(
            experts_cmd="team", task="", max_experts=3, dry_run=False, json=False,
        ))
        assert rc == 1
