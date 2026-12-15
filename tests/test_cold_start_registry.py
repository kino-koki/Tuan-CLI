# -*- coding: utf-8 -*-
"""CLI 冷启动优化的回归: 静态注册表、轻模块边界、行为等价。

优化前: ``import tuan_cli.cli`` ~2.4s, ``tuan --version`` ~2.65s,
其中 48 个 cmd_* 模块 eager import 占 90%。本测试把「不再 eager 导入」
以及「静态表不漂移」固化成可断言的事实, 而不只是跑个 benchmark。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# 这些模块是 parser._auto_register() 才会导入的; 轻量启动路径不该碰它们。
_HEAVY_CMD_MODULES = (
    "tuan_cli.cli.cmd_acp",
    "tuan_cli.cli.ext_cli",
    "tuan_cli.cli.cmd_skills",
    "tuan_cli.cli.cmd_experts",
    "tuan_cli.cli.cmd_kernel",
    "tuan_cli.config",
    "tuan_cli.core.personality",
)


def _probe(code: str) -> dict:
    """在干净子进程里执行探针, 返回 sys.modules 命中列表。"""
    full = (
        "import json,sys\n" + code +
        "\nprint(json.dumps([m for m in "
        + repr(list(_HEAVY_CMD_MODULES))
        + " if m in sys.modules]))\n"
    )
    r = subprocess.run([sys.executable, "-c", full], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return {"loaded": __import__("json").loads(r.stdout.strip().splitlines()[-1])}


# ---------------------------------------------------------------- 静态表一致性
def test_static_registry_matches_source_ast():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_command_registry as g

    pairs = g.collect()
    from tuan_cli.cli._command_registry_static import _STATIC_COMMAND_REGISTRY
    assert _STATIC_COMMAND_REGISTRY == pairs
    assert len(pairs) >= 50
    # 这 3 个过去虽调用 _register_command 却从不被 _auto_register 导入,
    # 静态表顺带让它们真正可达 (修掉"注册了但永远查不到")
    for name in ("cmd_chat_handoff", "cmd_drive", "cmd_evolve"):
        assert name in pairs


def test_parser_registry_starts_from_static_table():
    from tuan_cli.cli import parser
    from tuan_cli.cli._command_registry_static import _STATIC_COMMAND_REGISTRY
    assert parser._COMMAND_REGISTRY == _STATIC_COMMAND_REGISTRY


def test_registry_check_script_passes():
    r = subprocess.run([sys.executable, "scripts/gen_command_registry.py", "--check"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "一致" in r.stdout


# ---------------------------------------------------------------- 轻路径边界
def test_import_parser_does_not_eager_import_cmd_modules():
    loaded = _probe("import tuan_cli.cli.parser")["loaded"]
    assert loaded == [], f"轻量启动仍 eager 导入重模块: {loaded}"


def test_dotenv_light_module_does_not_pull_config_package():
    loaded = _probe("import tuan_cli._dotenv; tuan_cli._dotenv.load_dotenv()")["loaded"]
    assert loaded == [], f"dotenv 轻模块拖起了重模块: {loaded}"


def test_version_path_does_not_load_config_or_cmd_modules():
    loaded = _probe(
        "import tuan_cli.cli.parser as p; "
        "p.build_parser(); "
        "from tuan_cli import _dotenv; _dotenv.load_dotenv()"
    )["loaded"]
    assert "tuan_cli.config" not in loaded
    assert "tuan_cli.core.personality" not in loaded
    assert not any(m.startswith("tuan_cli.cli.cmd_") for m in loaded)


def test_resolve_func_still_imports_target_module_on_demand():
    """静态表命中后, 真正执行命令时才导入对应模块 (DIP 不变)。"""
    from tuan_cli.cli import parser
    fn = parser._resolve_func("cmd_ext")
    assert callable(fn)
    assert fn.__module__ == "tuan_cli.cli.ext_cli"


# ---------------------------------------------------------------- 行为等价
def test_load_dotenv_behavior(tmp_path, monkeypatch):
    from tuan_cli import _dotenv

    (tmp_path / ".env").write_text(
        "# comment\nFOO=bar\nQUOTED='hi there'\nALREADY=new\n", encoding="utf-8")
    monkeypatch.setenv("ALREADY", "old")
    _dotenv.load_dotenv(tmp_path)
    assert os.environ["FOO"] == "bar"
    assert os.environ["QUOTED"] == "hi there"
    assert os.environ["ALREADY"] == "old"  # 不覆盖已有变量
    monkeypatch.delenv("FOO", raising=False)
    monkeypatch.delenv("QUOTED", raising=False)


def test_load_dotenv_respects_tuan_home(tmp_path, monkeypatch):
    from tuan_cli import _dotenv

    (tmp_path / ".env").write_text("FROM_HOME=1\n", encoding="utf-8")
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    assert _dotenv.default_home() == tmp_path
    _dotenv.load_dotenv()
    assert os.environ.get("FROM_HOME") == "1"
    monkeypatch.delenv("FROM_HOME", raising=False)


def test_config_reexports_same_load_dotenv():
    """config / config.loader 的既有导入路径仍指向同一实现。"""
    from tuan_cli import _dotenv
    from tuan_cli.config import load_dotenv as a
    from tuan_cli.config.loader import load_dotenv as b
    assert a is _dotenv.load_dotenv
    assert b is _dotenv.load_dotenv


def test_personality_names_single_source():
    from tuan_cli._personality_names import PERSONALITY_NAMES as static
    from tuan_cli.core.personality import PERSONALITIES, PERSONALITY_NAMES
    assert list(static) == [p.name for p in PERSONALITIES]
    assert list(PERSONALITY_NAMES) == list(static)


def test_help_text_still_lists_personality_names():
    r = subprocess.run([sys.executable, "-m", "tuan_cli", "personality", "set", "--help"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "专业/元气/傲娇" in r.stdout


def test_ensure_registered_after_reload_uses_static_table():
    from tuan_cli.cli import parser
    from tuan_cli.cli._command_registry_static import _STATIC_COMMAND_REGISTRY
    saved = parser._COMMAND_REGISTRY.copy()
    try:
        parser._COMMAND_REGISTRY.clear()
        parser._ensure_registered_after_reload()
        assert parser._COMMAND_REGISTRY == _STATIC_COMMAND_REGISTRY
        assert "cmd_run" not in parser._COMMAND_REGISTRY  # 门面路由不得回填
    finally:
        parser._COMMAND_REGISTRY.clear()
        parser._COMMAND_REGISTRY.update(saved)


def test_auto_register_still_works_explicitly():
    """_auto_register() 保留为显式入口, 导入后注册表不丢项。"""
    from tuan_cli.cli import parser
    from tuan_cli.cli._command_registry_static import _STATIC_COMMAND_REGISTRY
    parser._auto_register()
    assert set(_STATIC_COMMAND_REGISTRY).issubset(parser._COMMAND_REGISTRY)
