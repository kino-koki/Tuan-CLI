"""测试: /output-style 斜杠命令 —— Claude Code /output-style 同款切换。

覆盖:
- 无参: 展示当前风格 + 列出可用风格
- 切换内置风格: 持久化 ui.output_style 且内存即时生效
- 恢复 default
- 未知值作为自定义风格路径保存
- 命令返回 True (已处理)
"""

from __future__ import annotations

from tuan_cli.core.agent import Agent
from tuan_cli.app import build_kernel
from tuan_cli.models.base import ModelAdapter, ModelResponse


class MockModel(ModelAdapter):
    name = "mock"

    def __init__(self, script=()):
        self.script = list(script)
        self.calls = []

    def chat(self, messages, tools=None, stream=False, on_token=None, **kwargs):
        self.calls.append(messages)
        resp = self.script.pop(0)
        if stream and resp.content and on_token:
            on_token(resp.content)
        return resp


def _build_agent(tmp_path, tuan_home, script=()):
    kernel = build_kernel()
    config = kernel.require("config")
    config.data["agent"]["skill_nudge_interval"] = 0
    kernel.unprovide("model_adapter")
    kernel.provide("model_adapter", MockModel(script), owner="test")
    return Agent(kernel=kernel, config=config, workspace=str(tmp_path),
                 confirm=lambda _p: True)


def _slash(cmd, agent, ws):
    from tuan_cli.cli.commands import _handle_slash
    return _handle_slash(cmd, agent, agent.config, ws)


# ----------------------------------------------------------------- 无参展示

def test_slash_output_style_lists_current(tmp_path, tuan_home, capsys):
    agent = _build_agent(tmp_path, tuan_home)
    agent.config.data["ui"]["output_style"] = "explanatory"
    assert _slash("/output-style", agent, str(tmp_path)) is True
    out = capsys.readouterr().out
    assert "当前输出风格" in out
    assert "explanatory" in out
    assert "default" in out and "learning" in out


# ----------------------------------------------------------------- 切换内置

def test_slash_output_style_set_concise_persists(tmp_path, tuan_home, capsys):
    agent = _build_agent(tmp_path, tuan_home)
    assert _slash("/output-style concise", agent, str(tmp_path)) is True
    capsys.readouterr()
    assert agent.config.get("ui.output_style") == "concise"
    # 内存即时生效: Agent 构建 system prompt 读取到新风格
    assert "尽可能少" in agent._build_system()


def test_slash_output_style_set_learning(tmp_path, tuan_home, capsys):
    agent = _build_agent(tmp_path, tuan_home)
    assert _slash("/output-style learning", agent, str(tmp_path)) is True
    capsys.readouterr()
    assert agent.config.get("ui.output_style") == "learning"
    assert "TODO(human)" in agent._build_system()


def test_slash_output_style_set_explanatory(tmp_path, tuan_home, capsys):
    agent = _build_agent(tmp_path, tuan_home)
    assert _slash("/output-style explanatory", agent, str(tmp_path)) is True
    capsys.readouterr()
    assert agent.config.get("ui.output_style") == "explanatory"
    assert "设计取舍" in agent._build_system()


# ----------------------------------------------------------------- 恢复 default

def test_slash_output_style_reset_default(tmp_path, tuan_home, capsys):
    agent = _build_agent(tmp_path, tuan_home)
    agent.config.set_user("ui.output_style", "concise")
    assert _slash("/output-style default", agent, str(tmp_path)) is True
    capsys.readouterr()
    assert agent.config.get("ui.output_style") == "default"
    # default 不注入风格段 (system 前缀稳定)
    assert "## 输出风格" not in agent._build_system()


# ----------------------------------------------------------------- 自定义路径

def test_slash_output_style_custom_path_saved(tmp_path, tuan_home, capsys):
    agent = _build_agent(tmp_path, tuan_home)
    assert _slash("/output-style my-style.md", agent, str(tmp_path)) is True
    capsys.readouterr()
    assert agent.config.get("ui.output_style") == "my-style.md"


# ----------------------------------------------------------------- 持久化落盘

def test_slash_output_style_writes_config_yaml(tmp_path, tuan_home, capsys):
    agent = _build_agent(tmp_path, tuan_home)
    _slash("/output-style concise", agent, str(tmp_path))
    capsys.readouterr()
    # 重新加载 config 验证落盘
    from tuan_cli.config import Config
    fresh = Config()
    assert fresh.get("ui.output_style") == "concise"
