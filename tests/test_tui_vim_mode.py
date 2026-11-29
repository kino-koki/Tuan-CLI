"""vim 编辑模式 (NORMAL/INSERT 双态) 回归测试。

覆盖:
- prefs.vim_mode / set_vim_mode / set_vim_mode_persist 读写 + 持久化 config.yaml
- _apply_vim_mode 按偏好设置 app.editing_mode (VI / EMACS)
- _on_vim_mode_changed 会话内热切换 (prefs 监听器 → 即时改 editing_mode)
- Esc 绑定带 filter: 无面板打开时不匹配 (让默认 vi _back_to_navigation 胜出),
  有面板打开时匹配 (panel_close 接管)
- /vim 命令分支已注册 (孤儿测试覆盖)
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prompt_toolkit.application.application import EditingMode
from prompt_toolkit.keys import Keys
from tuan_cli.core.agent import Agent
from tuan_cli.app import build_kernel
from tuan_cli.models.base import ModelAdapter, ModelResponse
from tuan_cli.ui import prefs

CMDS = ["/help", "/vim", "/statusline"]


class MockModel(ModelAdapter):
    name = "mock"

    def __init__(self, script=()):
        self.script = list(script)
        self.calls = []

    def chat(self, messages, tools=None, stream=False, on_token=None, **kwargs):
        self.calls.append(messages)
        resp = self.script.pop(0) if self.script else ModelResponse(content="")
        if stream and resp.content and on_token:
            on_token(resp.content)
        return resp


def _tui(tmp_path):
    from tuan_cli.tui.tui import QxtTUI
    t = QxtTUI(
        on_submit=lambda _x: "ok",
        commands=CMDS,
        command_meta={c: f"desc {c}" for c in CMDS},
        workspace=str(tmp_path),
    )
    t._booting = False
    t._boot_error = None
    return t


def _agent(tmp_path):
    kernel = build_kernel()
    config = kernel.require("config")
    config.data["agent"]["skill_nudge_interval"] = 0
    kernel.unprovide("model_adapter")
    kernel.provide("model_adapter", MockModel(), owner="test")
    return Agent(kernel=kernel, config=config, workspace=str(tmp_path),
                 confirm=lambda _p: True)


@pytest.fixture(autouse=True)
def _reset_prefs(tmp_path, monkeypatch):
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    prefs.reset_for_tests()
    yield
    prefs.reset_for_tests()


def _esc_matches(t):
    """当前生效 (filter 为真) 的 escape 绑定列表, 按注册顺序。"""
    kp = t._app.key_processor
    return [b for b in kp._bindings.get_bindings_for_keys((Keys.Escape,)) if b.filter()]


# ---------------------------------------------------------------- prefs 读写
class TestPrefs:
    def test_default_off(self):
        assert prefs.vim_mode() is False

    def test_set_and_get(self):
        prefs.set_vim_mode(True)
        assert prefs.vim_mode() is True

    def test_persist_to_config(self, tmp_path):
        prefs.set_vim_mode_persist(True)
        prefs.reset_for_tests()  # 清缓存 → 从磁盘重读
        assert prefs.vim_mode() is True
        assert (tmp_path / "home" / "config.yaml").exists()

    def test_persist_off(self, tmp_path):
        prefs.set_vim_mode_persist(True)
        prefs.set_vim_mode_persist(False)
        prefs.reset_for_tests()
        assert prefs.vim_mode() is False


# ---------------------------------------------------------------- 应用偏好
class TestApplyVimMode:
    def test_default_is_emacs(self, tmp_path):
        t = _tui(tmp_path)
        assert t._app.editing_mode is EditingMode.EMACS
        assert t._vim_mode_enabled is False

    def test_vim_pref_applies_vi(self, tmp_path):
        prefs.set_vim_mode(True)
        t = _tui(tmp_path)
        assert t._app.editing_mode is EditingMode.VI
        assert t._vim_mode_enabled is True

    def test_set_editing_mode_both_ways(self, tmp_path):
        t = _tui(tmp_path)
        t._set_editing_mode(True)
        assert t._app.editing_mode is EditingMode.VI
        t._set_editing_mode(False)
        assert t._app.editing_mode is EditingMode.EMACS

    def test_hot_toggle_via_listener(self, tmp_path):
        """prefs 监听器: /vim on|off 即时改 editing_mode, 无需重建应用。"""
        t = _tui(tmp_path)
        prefs.set_vim_mode(True)
        assert t._app.editing_mode is EditingMode.VI
        prefs.set_vim_mode(False)
        assert t._app.editing_mode is EditingMode.EMACS
        assert t._vim_mode_enabled is False

    def test_apply_rereads_preference(self, tmp_path):
        """_apply_vim_mode 重新读偏好 (不依赖监听器也一致)。"""
        t = _tui(tmp_path)
        prefs.set_vim_mode(True)
        t._apply_vim_mode()
        assert t._app.editing_mode is EditingMode.VI


# ---------------------------------------------------------------- Esc 不劫持 vi
class TestEscNotHijackingVi:
    def test_esc_no_match_without_panel(self, tmp_path):
        """无面板打开时我们的 panel_close 不匹配 → 默认 vi _back_to_navigation 胜出。

        prompt_toolkit 只调用 matches[-1]; 若我们的绑定无条件接管 Esc,
        vi 模式 INSERT→NORMAL 会被吞掉。
        """
        t = _tui(tmp_path)
        t._app.editing_mode = EditingMode.VI
        assert _esc_matches(t) == []

    def test_esc_matches_when_slash_open(self, tmp_path):
        t = _tui(tmp_path)
        t._slash_open = True
        assert len(_esc_matches(t)) == 1

    def test_esc_matches_when_help_open(self, tmp_path):
        t = _tui(tmp_path)
        t._help_open = True
        assert len(_esc_matches(t)) == 1

    def test_esc_matches_when_sp_panel_open(self, tmp_path):
        t = _tui(tmp_path)
        t._sp_panel = object()
        assert len(_esc_matches(t)) == 1

    def test_esc_matches_when_tb_panel_open(self, tmp_path):
        t = _tui(tmp_path)
        t._tb_panel = object()
        assert len(_esc_matches(t)) == 1

    def test_esc_matches_when_mention_open(self, tmp_path):
        t = _tui(tmp_path)
        t._mention_open = True
        assert len(_esc_matches(t)) == 1

    def test_esc_matches_when_mcp_visible(self, tmp_path):
        t = _tui(tmp_path)
        t._mcp_visible = True
        assert len(_esc_matches(t)) == 1

    def test_vi_state_present(self, tmp_path):
        """vi 状态机存在 (NORMAL/INSERT 双态由 prompt_toolkit 驱动)。"""
        t = _tui(tmp_path)
        t._app.editing_mode = EditingMode.VI
        assert t._app.vi_state is not None
        assert t._app.vi_state.input_mode is not None


# ---------------------------------------------------------------- /vim 命令
class TestVimSlashCommand:
    def test_vim_registered(self):
        from tuan_cli.cli.cmd_slash import SLASH_COMMAND_NAMES
        assert "/vim" in SLASH_COMMAND_NAMES

    def test_vim_tier_is_expert(self):
        from tuan_cli.cli.slash_tier import slash_command_tier
        assert slash_command_tier("/vim") == "expert"

    def test_vim_on_off_via_slash(self, tmp_path, capsys):
        from tuan_cli.cli.commands import _handle_slash
        agent = _agent(tmp_path)
        assert _handle_slash("/vim on", agent, agent.config, str(tmp_path)) is True
        assert prefs.vim_mode() is True
        assert "vi" in capsys.readouterr().out.lower()

        assert _handle_slash("/vim off", agent, agent.config, str(tmp_path)) is True
        assert prefs.vim_mode() is False

    def test_vim_no_arg_reports_state(self, tmp_path, capsys):
        from tuan_cli.cli.commands import _handle_slash
        agent = _agent(tmp_path)
        assert _handle_slash("/vim", agent, agent.config, str(tmp_path)) is True
        out = capsys.readouterr().out
        assert "未启用" in out or "已启用" in out