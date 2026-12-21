"""检测层平台纯净 / 归一化等价入口回归 (第 5 安全套件补强)。

背景: v53 为抵消「归一化变体把相对 rm 目标 realpath 成绝对路径后误升级为
硬红线」的问题, 在 ``tuan_cli/ext/safety_redline.py`` 里直接调用了
``os.path.realpath``。这违反 ``test_platform_portability.py`` 的结构契约
(纯检测层不得引用平台相关 API), 让 CI 的
"Platform portability (POSIX/Linux/macOS payloads)" 步骤长期判红 ——
不是测试写错, 是真接线违例。

修法: 把 realpath 等价展开收归 ``safety_normalize.py`` 的
``_realpath_equiv`` (归一化层是契约唯一允许碰 os.path 的例外),
检测层只消费结果。本测试锁住「不再回漂」+「搬移后行为不变」两面。
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

import pytest

from tuan_cli.ext import safety_engine as se
from tuan_cli.ext.safety_normalize import _realpath_equiv
from tuan_cli.ext.safety_redline import _normalize

REPO = Path(__file__).resolve().parents[1]
REDLINE = REPO / "tuan_cli" / "ext" / "safety_redline.py"
NORMALIZE = REPO / "tuan_cli" / "ext" / "safety_normalize.py"


def test_detection_layer_has_no_platform_api() -> None:
    """红线模块不得出现平台相关 API 字面量 (含注释/文档字符串)。"""
    src = REDLINE.read_text(encoding="utf-8")
    for pat in (r"os\.path", r"\bntpath\b", r"platform\.system", r"\bos\.name\b"):
        assert not re.search(pat, src), f"检测层回漂: 出现 {pat}"


def test_platform_api_confined_to_normalize_layer() -> None:
    """平台相关 API 只准在归一化层; 且用的仍是契约允许的 realpath/exists。"""
    src = NORMALIZE.read_text(encoding="utf-8")
    used = set(re.findall(r"os\.path\.(\w+)", src))
    assert used <= {"realpath", "exists"}, f"归一化层 os.path 使用超限: {used}"
    assert "_realpath_equiv" in src


def test_redline_consumes_equiv_entry() -> None:
    """检测层必须消费归一化层的唯一入口, 而不是自己再写一份 realpath。"""
    src = REDLINE.read_text(encoding="utf-8")
    assert "_realpath_equiv" in src
    assert "_eq = _realpath_equiv(_t)" in src
    assert "import os" not in src


def test_equiv_entry_matches_legacy_behavior() -> None:
    """等价入口与原实现逐字等价: realpath + 去尾斜杠, 不要求目标存在。"""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        (p / "build").mkdir()
        import os

        cwd = os.getcwd()
        os.chdir(d)
        try:
            assert _realpath_equiv("build/") == os.path.realpath("build").rstrip("/")
            assert _realpath_equiv("nope/") == os.path.realpath("nope").rstrip("/")
            assert _realpath_equiv("build/").endswith("build")
        finally:
            os.chdir(cwd)


def test_relative_rm_target_stays_confirm_not_hard_redline() -> None:
    """搬移后语义不变: 工作区存在 build/ 时, 归一化变体把相对目标
    realpath 成绝对路径, 但等价登记把它认作同一操作, 不误升级硬红线;
    显式绝对危险目标仍照常硬拦 (不是放宽红线)。
    """
    from tuan_cli.ext.safety_redline import has_dangerous_recursive_rm

    with tempfile.TemporaryDirectory() as d:
        import os

        p = Path(d)
        (p / "build").mkdir()
        cwd = os.getcwd()
        os.chdir(d)
        try:
            assert has_dangerous_recursive_rm("rm -rf build/") is False
            assert has_dangerous_recursive_rm("rm -rf /etc") is True
        finally:
            os.chdir(cwd)
