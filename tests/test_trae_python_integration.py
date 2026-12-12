"""深度融入: Trae CN python-enhance 工具集 (trae_py_lint / trae_py_test / trae_py_venv)。

覆盖:
  1. 插件经 builtin_tool_plugins() 注册, 工具经 ToolRegistry.dispatch_result 可调用;
  2. trae_py_lint: 白名单校验 (未知检查器拒绝)、目标缺失拒绝;
  3. trae_py_test: 白名单校验 (未知框架拒绝)、不安全参数拒绝;
  4. trae_py_venv: 环境名/类型校验拒绝。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tuan_cli.config import Config
from tuan_cli.core.kernel import Kernel
from tuan_cli.tools import ToolRegistryPlugin, builtin_tool_plugins
from tuan_cli.tools.base import ToolContext


@pytest.fixture()
def kernel():
    k = Kernel()
    k.provide("config", Config(), owner="test")
    k.register(ToolRegistryPlugin())
    for p in builtin_tool_plugins():
        if p.name in ("deep_integration.trae_python", "tools.filesystem"):
            k.register(p)
    k.activate_all()
    return k


@pytest.fixture()
def ctx(kernel):
    return ToolContext(kernel=kernel, workspace=str(Path.cwd()), confirm=lambda _p: True)


def _dispatch(ctx, tool: str, **kwargs):
    kernel = ctx.kernel
    return kernel.require("tool_registry").dispatch_result(tool, json.dumps(kwargs), ctx)


def test_plugin_registered(kernel):
    """TraePythonPlugin 经 builtin_tool_plugins() 注册。"""
    names = [type(p).__name__ for p in builtin_tool_plugins()]
    assert "TraePythonPlugin" in names
    # 插件已激活: 三个工具可分发
    for t in ("trae_py_lint", "trae_py_test", "trae_py_venv"):
        assert kernel.require("tool_registry").get(t) is not None


def test_lint_unknown_linter_rejected(ctx, kernel):
    res = _dispatch(ctx, "trae_py_lint", linter="nope", target=".")
    assert res.status == "ok"
    assert "不支持的检查器" in res.content


def test_lint_missing_target(ctx, kernel):
    res = _dispatch(ctx, "trae_py_lint", linter="pycodestyle", target="__no_such__.py")
    assert "目标不存在" in res.content


def test_test_unknown_runner_rejected(ctx, kernel):
    res = _dispatch(ctx, "trae_py_test", runner="jest", target=".")
    assert "不支持的测试框架" in res.content


def test_test_unsafe_extra_args_rejected(ctx, kernel):
    res = _dispatch(ctx, "trae_py_test", runner="pytest", target=".", extra_args="x; rm -rf /")
    assert "不安全字符" in res.content


def test_venv_bad_name_rejected(ctx, kernel):
    res = _dispatch(ctx, "trae_py_venv", kind="venv", name="../escape")
    assert "非法字符" in res.content


def test_venv_unknown_kind_rejected(ctx, kernel):
    res = _dispatch(ctx, "trae_py_venv", kind="pipenv", name=".venv")
    assert "不支持的虚拟环境类型" in res.content
