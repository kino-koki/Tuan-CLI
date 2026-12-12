"""测试: 输出风格 (Output Styles) —— 对标 Claude Code 2.1.237 的内置/自定义输出风格。

覆盖:
- default 时 system 提示逐字节不变 (prompt cache 硬约束)
- 内置 concise / explanatory / learning 风格注入
- 自定义风格文件 (路径 / 工作区 .tuan/output-style.md) 注入
- 未知风格安全忽略
- 全局输出风格目录 (~/.tuan/output-styles/, 对标 ~/.claude/output-styles/) 注入
- Agent._build_system 从 ui.output_style 读取配置
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tuan_cli.core.agent import Agent
from tuan_cli.app import build_kernel
from tuan_cli.core.prompts import (
    build_system_prompt, resolve_output_style,
    global_output_styles_dir, install_global_output_style,
    remove_global_output_style, list_global_output_styles,
    validate_output_style_name, available_output_styles,
)
from tuan_cli.core import prompts as _prompts_mod


class _MockModel:
    name = "mock"

    def chat(self, messages, tools=None, stream=False, on_token=None, **kwargs):
        return None


def _prompt(home: Path, workspace: str, **kw) -> str:
    return build_system_prompt(home=home, workspace=workspace, **kw)


# ----------------------------------------------------------------- default 不注入

def test_default_style_keeps_prompt_byte_identical(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    base = _prompt(home, str(tmp_path))
    assert _prompt(home, str(tmp_path), output_style="") == base
    assert _prompt(home, str(tmp_path), output_style="default") == base
    assert "输出风格" not in base


# ----------------------------------------------------------------- 内置风格

def test_builtin_styles_injected(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    for style, marker in (("concise", "尽可能少"),
                          ("explanatory", "设计取舍"),
                          ("learning", "TODO(human)")):
        text = _prompt(home, str(tmp_path), output_style=style)
        assert "## 输出风格" in text
        assert marker in text
        # 风格段在准则之后追加 (保持其他段落次序稳定)
        assert text.index("准则:") < text.index("## 输出风格")


def test_resolve_output_style_case_insensitive():
    assert resolve_output_style("Concise", "") == resolve_output_style("concise", "")
    assert resolve_output_style("DEFAULT", "") == ""


# ----------------------------------------------------------------- 自定义风格

def test_custom_style_file_by_name_or_path(tmp_path):
    ws = tmp_path / "ws"
    (ws / ".tuan").mkdir(parents=True)
    (ws / "my-style.md").write_text("# 只输出 diff", encoding="utf-8")
    assert resolve_output_style("my-style.md", str(ws)) == "# 只输出 diff"

    (ws / ".tuan" / "output-style.md").write_text("工作区级自定义风格", encoding="utf-8")
    assert resolve_output_style("custom", str(ws)) == "工作区级自定义风格"


def test_unknown_style_ignored(tmp_path, monkeypatch):
    # 隔离全局目录, 防止开发者真实 home 里有同名文件干扰 (B10 全局风格)。
    monkeypatch.setattr(_prompts_mod, "_GLOBAL_OUTPUT_STYLES_DIR", tmp_path / "glob")
    assert resolve_output_style("no-such-style", str(tmp_path)) == ""
    home = tmp_path / "home"
    home.mkdir()
    assert "输出风格" not in _prompt(home, str(tmp_path), output_style="no-such-style")


# ----------------------------------------------------------------- Agent 接线

def test_agent_reads_output_style_from_config(tmp_path, tuan_home):
    kernel = build_kernel()
    config = kernel.require("config")
    config.data["agent"]["skill_nudge_interval"] = 0
    config.data["ui"]["output_style"] = "concise"
    kernel.unprovide("model_adapter")
    kernel.provide("model_adapter", _MockModel(), owner="test")
    agent = Agent(kernel=kernel, config=config, workspace=str(tmp_path),
                  confirm=lambda _p: True)
    system = agent._build_system()
    assert "## 输出风格" in system and "尽可能少" in system


# ----------------------------------------------------------------- 全局输出风格目录 (B10)

def test_global_dir_created_on_demand(tmp_path, monkeypatch):
    """按需创建全局目录, 返回该目录。"""
    d = tmp_path / "glob"
    monkeypatch.setattr(_prompts_mod, "_GLOBAL_OUTPUT_STYLES_DIR", d)
    assert not d.exists()
    result = global_output_styles_dir()
    assert result == d and d.is_dir()


def test_validate_output_style_name():
    """命名校验: 允许合法字符, 拒绝空/路径穿越/非常规字符。"""
    assert validate_output_style_name("release-notes_2")
    assert validate_output_style_name("A1.b-c")
    for bad in ("", ".", "..", "a/b", "a\\b", "a b", "a\nb", "x=y",
                "..%2f", "../x", None, 123):
        assert not validate_output_style_name(bad), bad


def test_list_global_styles_empty_when_missing(tmp_path, monkeypatch):
    d = tmp_path / "glob"
    monkeypatch.setattr(_prompts_mod, "_GLOBAL_OUTPUT_STYLES_DIR", d)
    assert list_global_output_styles() == []


def test_install_and_list_and_resolve(tmp_path, monkeypatch):
    """安装命名风格 -> 可列出 -> resolve_output_style 优先命中全局目录。"""
    d = tmp_path / "glob"
    monkeypatch.setattr(_prompts_mod, "_GLOBAL_OUTPUT_STYLES_DIR", d)
    ws = tmp_path / "ws"
    ws.mkdir()

    path = install_global_output_style("my-global", "# 全局风格正文")
    assert path is not None and path.name == "my-global.md" and path.is_file()
    assert list_global_output_styles() == ["my-global"]
    # 工作区里没有同名文件时, resolve 命中全局目录
    assert resolve_output_style("my-global", str(ws)) == "# 全局风格正文"
    assert "my-global" in available_output_styles()[1]


def test_install_rejects_bad_name(tmp_path, monkeypatch):
    monkeypatch.setattr(_prompts_mod, "_GLOBAL_OUTPUT_STYLES_DIR", tmp_path / "glob")
    assert install_global_output_style("../evil", "x") is None
    assert install_global_output_style("", "x") is None


def test_remove_global_style(tmp_path, monkeypatch):
    d = tmp_path / "glob"
    monkeypatch.setattr(_prompts_mod, "_GLOBAL_OUTPUT_STYLES_DIR", d)
    install_global_output_style("to-drop", "x")
    assert remove_global_output_style("to-drop") is True
    assert list_global_output_styles() == []
    # 再删一次 / 非法名 -> False
    assert remove_global_output_style("to-drop") is False
    assert remove_global_output_style("..") is False


def test_resolve_prefers_workspace_over_global(tmp_path, monkeypatch):
    """工作区显式文件优先于全局命名风格 (B10 优先级 1 > 2)。

    工作区路径按显式文件路径语义 (``ws / style``) 匹配, 故需传 ``prio.md``。
    """
    gd = tmp_path / "glob"
    monkeypatch.setattr(_prompts_mod, "_GLOBAL_OUTPUT_STYLES_DIR", gd)
    ws = tmp_path / "ws"
    ws.mkdir()
    install_global_output_style("prio", "# 全局")
    (ws / "prio.md").write_text("# 工作区显式", encoding="utf-8")
    assert resolve_output_style("prio.md", str(ws)) == "# 工作区显式"


def test_resolve_global_before_workspace_default(tmp_path, monkeypatch):
    """全局命名风格优先于工作区 .tuan/output-style.md (B10 优先级 2 > 3)。"""
    gd = tmp_path / "glob"
    monkeypatch.setattr(_prompts_mod, "_GLOBAL_OUTPUT_STYLES_DIR", gd)
    ws = tmp_path / "ws"
    (ws / ".tuan").mkdir(parents=True)
    (ws / ".tuan" / "output-style.md").write_text("# 工作区默认", encoding="utf-8")
    install_global_output_style("prio2", "# 全局命名")
    assert resolve_output_style("prio2", str(ws)) == "# 全局命名"
