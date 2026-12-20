"""`tuan run` headless 退出码契约回归 (0=成功 / 1=失败)。

背景 (P0): `cmd_run` 的装配期 (build_kernel / create_agent) 若抛
ConfigError / AuthError, 此前没有任何 except, 异常由上层兜底渲染成
「配置有误」后函数仍走到 return 0。CI 脚本因此把失败当成功。
本测试用真实 build_parser() 走真实分派, 不构 SimpleNamespace 假对象。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from tuan_cli.cli.parser import build_parser
from tuan_cli.core.errors import AuthError, ConfigError

REPO = Path(__file__).resolve().parents[1]


def test_cmd_run_source_guards_agent_assembly() -> None:
    """源码级锁: create_agent( 在 cmd_run 内必须被 try 包裹。

    用 AST 而非字符串匹配, 避免注释/文档字符串造成假阳性。
    """
    import ast

    tree = ast.parse((REPO / "tuan_cli/cli/cmd_agents.py").read_text(encoding="utf-8"))
    fn = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "cmd_run"
    )
    # 收集所有 try 块内直接调用的裸函数名
    guarded: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Try):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    guarded.add(sub.func.id)
    assert "create_agent" in guarded, (
        "cmd_run 的 create_agent( 未被 try 包裹: 装配期异常会逃逸并导致退出码误报 0"
    )


def test_error_classes_helper_maps_contract() -> None:
    """惰性工厂必须返回 (ConfigError, AuthError) 两员, 缺一则退出码契约出现缺口。"""
    from tuan_cli.cli.cmd_agents import _error_classes

    classes = _error_classes()
    assert ConfigError in classes, "ConfigError 未纳入退出码映射"
    assert AuthError in classes, "AuthError 未纳入退出码映射"


@pytest.mark.parametrize("exc", [ConfigError, AuthError], ids=["config", "auth"])
def test_cmd_run_returns_1_when_assembly_fails(exc) -> None:
    """装配期抛配置/鉴权异常 -> cmd_run 必须返回 1 (不是 0)。"""
    from tuan_cli.cli import cmd_agents

    args = build_parser().parse_args(["run", "说 ok", "--print", "--bare"])
    with patch.object(cmd_agents, "create_agent", side_effect=exc("装配失败")):
        rc = cmd_agents.cmd_run(args)
    assert rc == 1, f"{exc.__name__} 应映射为退出码 1, 实得 {rc}"


def test_real_subprocess_exit_code_on_missing_config(tmp_path) -> None:
    """真进程级验证: 无配置环境下 `tuan run -p --bare` 退出码非 0。

    只断言「非 0」而不写死 1: 不同缺配置路径可能给出不同失败码,
    契约要求是「失败不得假装成功」。stdout 必须保持纯净 (数据面)。
    """
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "LC_ALL": "C"}
    proc = subprocess.run(
        [sys.executable, "-m", "tuan_cli", "run", "说 ok", "--print", "--bare"],
        capture_output=True, text=True, timeout=300, env=env, cwd=str(REPO),
    )
    assert proc.returncode != 0, (
        f"缺配置时退出码应为非 0, 实得 0 (stdout={proc.stdout!r})"
    )
    assert proc.stdout.strip() == "", "错误场景 stdout 必须保持纯净, 诊断走 stderr"
