"""深度融入 - Trae CN python-enhance 能力 (Python 重写)。

能力参考: F:\\Trae CN\\resources\\app\\extensions\\byted-icube.python-enhance
  (Trae: Python Env, v0.5.10) 的 python_files/ 纯 Python 工具集:
    - linter.py             -> 八类 Python 检查器参数模板 (pylint/flake8/bandit/mypy/
                               prospector/pycodestyle/pydocstyle/pylama)
    - testlauncher.py       -> pytest 测试启动器 (cwd + runner + args)
    - unittestadapter/      -> unittest 发现/执行适配器 (discovery/execution)
    - vscode_pytest/        -> pytest 发现/执行适配器 (pytest_load_initial_conftests)
    - create_venv.py        -> 虚拟环境创建 (venv/conda/microvenv + requirements/pyproject)

这些工具集为 MIT 许可的 Microsoft VSCode Python 扩展助手脚本, 随 Trae CN 打包。本模块用
纯 Python 实现同名能力, 使 tuan 原生拥有「Python 质量闭环」: 检查 (lint) / 测试发现与
执行 (test) / 环境创建 (venv)。不依赖 Trae 应用运行时, 全部经 subprocess 直调。

能力:
  - trae_py_lint        -> 运行指定 Python 检查器 (pylint/flake8/bandit/mypy/pycodestyle/
                           pydocstyle/prospector/pylama), 采用 Trae 参数模板, 输出可读
  - trae_py_test        -> 发现并执行 Python 测试 (pytest / unittest), 返回结构化结果
  - trae_py_venv        -> 创建 Python 虚拟环境 (venv / conda / microvenv), 支持依赖安装

安全设计:
  - 检查器/测试框架/环境名白名单; 不执行任意 shell;
  - 依赖缺失返回安装指引 (pip install <tool>);
  - 超时与输出捕获; 目标路径安全校验 (仅工作区内或显式传入的绝对路径)。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)


# ---------------------------------------------------------------- 依赖探测

def _which(name: str) -> Optional[str]:
    return shutil.which(name) or shutil.which(f"python -m {name}".split()[1])


def _python() -> str:
    return sys.executable or shutil.which("python3") or shutil.which("python") or "python"


def _module_available(module: str) -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec(module) is not None
    except Exception:
        return False


# ---------------------------------------------------------------- Trae linter 参数模板
# 对齐 python-enhance/python_files/linter.py (原样保留参数语义)。

_LINTER_TEMPLATES: Dict[str, List[str]] = {
    "pylint": ["--reports=n", "--output-format=json"],
    "flake8": ["--format", "%(row)d,%(col)d,%(code).1s,%(code)s:%(text)s"],
    "bandit": ["-f", "custom", "--msg-template", "{line},{col},{severity},{test_id}:{msg}", "-n", "-1"],
    "mypy": [],
    "prospector": ["--absolute-paths", "--output-format=json"],
    "pycodestyle": ["--format", "%(row)d,%(col)d,%(code).1s,%(code)s:%(text)s"],
    "pydocstyle": [],
    "pylama": ["--format=parsable"],
}

# 允许的检查器名 (与 linter_settings 键一致)
_LINTERS = sorted(_LINTER_TEMPLATES.keys())

# 允许的测试框架
_TEST_RUNNERS = {"pytest", "unittest"}


def _require_linter(linter: str) -> Optional[str]:
    """返回安装指引或 None (已安装)。"""
    module = linter
    if _module_available(module):
        return None
    return f"缺少检查器 {linter}: 请运行 pip install {linter}"


def _require_runner(runner: str) -> Optional[str]:
    if runner == "pytest" and _module_available("pytest"):
        return None
    if runner == "unittest":
        return None  # stdlib, 无需安装
    return f"缺少测试框架 {runner}: 请运行 pip install {runner}"


# ---------------------------------------------------------------- 子进程运行

def _run(cmd: List[str], cwd: Optional[str] = None, timeout: int = 180) -> tuple[int, str]:
    """运行命令, 返回 (returncode, 输出)。强制 UTF-8, 捕获异常返回可读错误。"""
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    # 让子进程解释器看到与当前进程相同的模块搜索路径 (tuan 用 venv 运行时,
    # 子进程默认解释器未必有 pytest/openpyxl 等, 继承 sys.path 保证引擎可用)。
    _paths = [p for p in sys.path if p and p not in ("", os.getcwd())]
    if _paths:
        _sep = os.pathsep
        _cur = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (_cur + _sep if _cur else "") + _sep.join(_paths)
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            errors="replace", env=env, encoding="utf-8", cwd=cwd,
        )
    except subprocess.TimeoutExpired:
        return -1, f"[超时] {' '.join(cmd)} 超过 {timeout}s 未完成。"
    except FileNotFoundError:
        return -1, f"[错误] 命令不存在: {cmd[0]}"
    except OSError as exc:
        return -1, f"[错误] 无法运行: {exc}"
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    return proc.returncode, out


def _install_hint(module: str) -> str:
    return f"缺少依赖 {module}: 请运行 pip install {module}"


# ---------------------------------------------------------------- 工具: 检查 (lint)

def trae_py_lint(ctx: ToolContext, linter: str, target: str, extra_args: str = "") -> str:
    """运行指定 Python 检查器 (Trae python-enhance 参数模板)。"""
    linter = linter.strip().lower()
    if linter not in _LINTERS:
        return f"[错误] 不支持的检查器: {linter}. 可用: {', '.join(_LINTERS)}"
    # 目标解析: 工作区相对路径 -> 绝对; 必须是文件或目录。
    # 输入校验优先于外部依赖探测: 先确认目标存在, 再看检查器是否安装,
    # 避免「缺少检查器」掩盖「目标路径写错」这一更常见的输入问题。
    root = Path(ctx.workspace)
    target_path = Path(target)
    if not target_path.is_absolute():
        target_path = root / target_path
    if not target_path.exists():
        return f"[错误] 目标不存在: {target}"
    hint = _require_linter(linter)
    if hint:
        return hint
    # 额外参数安全校验: 只允许非空字符串且不含 shell 分隔符
    extra = extra_args.strip()
    if extra and any(ch in extra for ch in ";&|`$>"):
        return "[错误] 额外参数含不安全字符 (;&|`$>), 已拒绝。"
    extra_list = extra.split() if extra else []
    cmd = [_python(), "-m", linter] + list(_LINTER_TEMPLATES[linter]) + [str(target_path)] + extra_list
    rc, out = _run(cmd, cwd=str(root))
    if rc != 0:
        # mypy/bandit 等以非零退出表示"发现问题", 属正常结果, 仍返回输出
        return out.strip() or f"({linter} 退出码 {rc})"
    return out.strip() or f"({linter} 未发现任何问题)"


# ---------------------------------------------------------------- 工具: 测试发现/执行

def _discover_pytest(root: Path) -> str:
    """pytest --collect-only 发现测试 (Trae vscode_pytest 语义精简版)。"""
    cmd = [_python(), "-m", "pytest", "--collect-only", "-q"]
    rc, out = _run(cmd, cwd=str(root))
    if rc != 0:
        return f"[发现失败] pytest --collect-only 退出码 {rc}:\n{out[-2000:]}"
    # 提取测试项 (每行如 "path/test_x.py::test_foo")
    lines = [ln.strip() for ln in out.splitlines() if "::" in ln and not ln.startswith("<")]
    return f"发现 {len(lines)} 个 pytest 测试项:\n" + "\n".join(lines[:120])


def _discover_unittest(root: Path) -> str:
    """unittest discover 发现测试 (Trae unittestadapter/discovery 语义精简版)。"""
    cmd = [_python(), "-m", "unittest", "discover", "-v"]
    rc, out = _run(cmd, cwd=str(root))
    if rc != 0 and "No tests ran" not in out and "Ran 0 tests" not in out:
        # 发现失败可能因无测试; 但 collect 仍会打印已找到的
        pass
    found = [ln.strip() for ln in out.splitlines() if ln.strip() and ("test_" in ln or "tests" in ln.lower())]
    return out.strip()[-2000:] or "(未发现 unittest 测试)"


def trae_py_test(ctx: ToolContext, runner: str, target: str = "", extra_args: str = "") -> str:
    """发现并执行 Python 测试 (pytest / unittest)。"""
    runner = runner.strip().lower()
    if runner not in _TEST_RUNNERS:
        return f"[错误] 不支持的测试框架: {runner}. 可用: {', '.join(sorted(_TEST_RUNNERS))}"
    hint = _require_runner(runner)
    if hint:
        return hint
    root = Path(ctx.workspace)
    target_path = Path(target) if target else root
    if not target_path.is_absolute():
        target_path = root / target_path
    if not target_path.exists():
        return f"[错误] 目标不存在: {target or '.'}"
    extra = extra_args.strip()
    if extra and any(ch in extra for ch in ";&|`$>"):
        return "[错误] 额外参数含不安全字符 (;&|`$>), 已拒绝。"
    extra_list = extra.split() if extra else []
    if runner == "pytest":
        cmd = [_python(), "-m", "pytest", "-q", str(target_path)] + extra_list
    else:
        cmd = [_python(), "-m", "unittest", "discover", "-s", str(target_path)] + extra_list
    rc, out = _run(cmd, cwd=str(root), timeout=300)
    # pytest 退出码 0=全过 1=失败 5=无测试; 均视为"有结果"
    return f"$ {' '.join(cmd)}\nexit={rc}\n{out.strip()[-4000:]}"


# ---------------------------------------------------------------- 工具: 虚拟环境

_VENV_KINDS = {"venv", "conda", "microvenv"}


def trae_py_venv(ctx: ToolContext, kind: str, name: str = ".venv",
                 requirements: str = "", pyproject: str = "") -> str:
    """创建 Python 虚拟环境 (Trae create_venv/create_conda/create_microvenv 语义)。"""
    kind = kind.strip().lower()
    if kind not in _VENV_KINDS:
        return f"[错误] 不支持的虚拟环境类型: {kind}. 可用: {', '.join(sorted(_VENV_KINDS))}"
    if not re.match(r"^[\w.\-]+$", name):
        return f"[错误] 环境名含非法字符: {name}"
    root = Path(ctx.workspace)
    env_dir = root / name
    if env_dir.exists() and any(env_dir.iterdir()):
        return f"[提示] 环境已存在且非空: {name} (跳过创建)"
    cmds: Dict[str, List[str]] = {
        "venv": [_python(), "-m", "venv", str(env_dir)],
        "microvenv": [_python(), "-m", "venv", str(env_dir)],  # microvenv 降级为标准 venv
        "conda": ["conda", "create", "-y", "-n", name, "python=3"],
    }
    cmd = cmds[kind]
    rc, out = _run(cmd, cwd=str(root), timeout=300)
    if rc != 0:
        return f"[创建失败] {kind} 退出码 {rc}:\n{out[-1500:]}"
    report = [f"已创建 {kind} 环境: {name} ({env_dir})"]
    # 安装 requirements
    if requirements:
        req_path = Path(requirements)
        if not req_path.is_absolute():
            req_path = root / req_path
        if not req_path.exists():
            return f"[警告] 环境已创建, 但 requirements 不存在: {requirements}\n" + "\n".join(report)
        py = str(env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
        rc2, out2 = _run([py, "-m", "pip", "install", "-r", str(req_path)], cwd=str(root), timeout=600)
        report.append("依赖安装: " + ("成功" if rc2 == 0 else f"失败 (exit {rc2})"))
        if out2.strip():
            report.append(out2.strip()[-1500:])
    return "\n".join(report)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("trae_py_lint", trae_py_lint,
     "Python 质量检查 (参考 Trae python-enhance linter.py): 运行 pylint/flake8/bandit/mypy/pycodestyle/pydocstyle/prospector/pylama, 采用 Trae 参数模板, 输出可读。",
     {"linter": "检查器名 (pylint/flake8/bandit/mypy/pycodestyle/pydocstyle/prospector/pylama)",
      "target": "目标文件或目录 (工作区相对或绝对路径)",
      "extra_args": "可选额外参数 (空格分隔, 经安全校验)"}),
    ("trae_py_test", trae_py_test,
     "Python 测试发现/执行 (参考 Trae python-enhance testlauncher.py + unittestadapter): 运行 pytest 或 unittest discover, 返回结构化结果。",
     {"runner": "测试框架 (pytest / unittest)",
      "target": "目标文件或目录 (默认工作区根)",
      "extra_args": "可选额外参数 (空格分隔, 经安全校验)"}),
    ("trae_py_venv", trae_py_venv,
     "Python 虚拟环境创建 (参考 Trae python-enhance create_venv.py): venv/conda/microvenv, 可选安装 requirements。",
     {"kind": "环境类型 (venv / conda / microvenv)",
      "name": "环境名 (默认 .venv)",
      "requirements": "可选 requirements.txt 路径 (工作区相对或绝对)",
      "pyproject": "可选 pyproject.toml 路径 (预留)"}),
]


class TraePythonPlugin(Plugin):
    """参考 Trae CN python-enhance 工具集 (Python 重写)。"""

    name = "deep_integration.trae_python"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [k for k, v in props.items() if k in ("linter", "runner", "kind")],
                },
                handler=handler, group="dev",
            ))


__all__ = [
    "TraePythonPlugin",
    "trae_py_lint", "trae_py_test", "trae_py_venv",
]
