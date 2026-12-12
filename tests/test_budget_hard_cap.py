"""成本硬上限: 会话级 --max-cost 不落盘 + `tuan models budget` 管理面。

真实缺陷 (本轮复现): ``cmd_chat`` / ``cmd_agents`` 把 ``--max-cost`` /
``--max-turns`` 通过 ``Config.set_user`` 写进 ``~/.tuan/config.yaml`` ——
一次 ``tuan run --max-cost 0.5`` 会永久把全局预算改成 $0.50, 之后所有会话
被静默限流。现在会话级覆盖走 ``Config.set_runtime`` (仅内存), 持久上限
只能通过显式的 ``tuan models budget <USD>`` 设置。

同时锁定 MagicMock-kernel 沙箱回落用例的根因: ``should_auto_isolate``
必须读 ``kernel.get('config')`` 并尊重 ``sandbox.auto_isolate_scripts=False``。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------- Config 层


def test_set_runtime_updates_memory_without_writing_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.config.loader import Config

    cfg = Config()
    cfg.set_runtime("router.budget_limit", 0.25)
    assert cfg.get("router.budget_limit") == 0.25
    assert not (tmp_path / "config.yaml").exists(), "set_runtime 不应写盘"


def test_set_user_still_persists(tmp_path, monkeypatch):
    """对照组: 显式设置 (models budget / config set) 仍要落盘。"""
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.config.loader import Config

    cfg = Config()
    cfg.set_user("router.budget_limit", 3.0)
    assert (tmp_path / "config.yaml").exists()
    assert Config().get("router.budget_limit") == 3.0


# ---------------------------------------------------------------- 会话级覆盖


class _RecordingConfig:
    def __init__(self) -> None:
        self.runtime: dict = {}
        self.user: dict = {}

    def set_runtime(self, key, value):
        self.runtime[key] = value

    def set_user(self, key, value):  # 不应被调用
        self.user[key] = value


def test_apply_run_limits_is_session_scoped():
    from tuan_cli.cli._limits import apply_run_limits

    cfg = _RecordingConfig()
    applied = apply_run_limits(
        cfg, SimpleNamespace(max_cost=0.5, max_turns=3))
    assert cfg.runtime == {
        "router.budget_limit": 0.5,
        "agent.max_iterations": 3,
    }
    assert cfg.user == {}, "--max-cost/--max-turns 不得写用户配置"
    assert applied["router.budget_limit"] == 0.5


def test_apply_run_limits_ignores_zero_and_invalid():
    from tuan_cli.cli._limits import apply_run_limits

    cfg = _RecordingConfig()
    assert apply_run_limits(cfg, SimpleNamespace(max_cost=0, max_turns=-1)) == {}
    assert apply_run_limits(
        cfg, SimpleNamespace(max_cost="abc", max_turns=None)) == {}
    assert cfg.runtime == {} and cfg.user == {}


# ---------------------------------------------------------------- models budget


def _model_args(**kw):
    base = dict(model_cmd="budget", amount=None, profile="default", patch=None)
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture
def model_cli(monkeypatch, tmp_path):
    from tuan_cli.cli import cmd_model as P

    state = {"limit": 0.0, "set": [], "deleted": []}

    class _Cfg:
        home = tmp_path

        def get(self, key, default=None):
            if key == "router.budget_limit":
                return state["limit"]
            return default

        def set_user(self, key, value):
            state["set"].append((key, value))
            state["limit"] = value

        def delete_user(self, key):
            state["deleted"].append(key)
            had = state["limit"] > 0
            state["limit"] = 0.0
            return had

    monkeypatch.setattr(P, "Config", lambda **k: _Cfg())
    out: list[str] = []
    monkeypatch.setattr(P.console, "print", lambda *a, **k: out.append(" ".join(map(str, a))))
    return P, state, out


def test_models_budget_set(model_cli):
    P, state, out = model_cli
    assert P.cmd_model(_model_args(amount="2.5")) == 0
    assert state["set"] == [("router.budget_limit", 2.5)]
    assert any("2.50" in line for line in out)


def test_models_budget_show(model_cli):
    P, state, out = model_cli
    state["limit"] = 1.5
    assert P.cmd_model(_model_args(amount=None)) == 0
    assert any("1.50" in line for line in out)
    assert state["set"] == [] and state["deleted"] == []


def test_models_budget_off(model_cli):
    P, state, _out = model_cli
    state["limit"] = 1.5
    assert P.cmd_model(_model_args(amount="off")) == 0
    assert state["deleted"] == ["router.budget_limit"]
    assert state["limit"] == 0.0


def test_models_budget_rejects_invalid(model_cli):
    P, state, _out = model_cli
    assert P.cmd_model(_model_args(amount="abc")) == 2
    assert P.cmd_model(_model_args(amount="-1")) == 2
    assert state["set"] == []


# ---------------------------------------------------------------- 沙箱回落根因


def test_should_auto_isolate_reads_kernel_get_config(tmp_path):
    """MagicMock kernel 场景: 必须走 kernel.get('config'), 且尊重 False。"""
    from tuan_cli.ext.script_isolation import should_auto_isolate

    cfg = SimpleNamespace(
        get=lambda k, d=None: {"sandbox.auto_isolate_scripts": False}.get(k, d))
    kernel = SimpleNamespace(get=lambda name: cfg if name == "config" else None)
    ctx = SimpleNamespace(kernel=kernel, workspace=str(tmp_path))
    assert should_auto_isolate(ctx) is False


def test_check_script_isolation_disabled_by_config(tmp_path):
    """配置关闭时, 脚本执行不得进入隔离分支 (超时用例的根因回归)。"""
    from tuan_cli.ext.script_isolation import check_script_isolation

    script = tmp_path / "slow_task.py"
    script.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    cfg = SimpleNamespace(
        get=lambda k, d=None: {"sandbox.auto_isolate_scripts": False}.get(k, d))
    kernel = SimpleNamespace(get=lambda name: cfg if name == "config" else None)
    ctx = SimpleNamespace(kernel=kernel, workspace=str(tmp_path))
    assert check_script_isolation(f'"{script}"', ctx) is None
