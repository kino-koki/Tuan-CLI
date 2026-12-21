"""对外文档数字核对脚本的回归测试。

以子进程方式调用, 与 CI/人工用法完全一致, 避免导入路径耦合。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "verify_doc_numbers.py"


def test_script_exists() -> None:
    assert SCRIPT.is_file(), f"缺少核对脚本: {SCRIPT}"


@pytest.mark.timeout(600)   # 冷盘/环境重建后脚本实测可达 4 分钟;
                            # 只给足时间, 断言仍是 returncode==0 且 problems==[]
def test_doc_numbers_are_consistent() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--json"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"

    data = json.loads(proc.stdout)
    # 真值由脚本从代码实时计算, 这里与 catalog 交叉核对 (不再硬编码具体数字,
    # 避免每次增删供应商都要改测试)。
    from scripts import verify_doc_numbers as v
    from tuan_cli.models.provider_catalog import ALL_PROVIDERS
    assert data["truth"]["providers"] == len(ALL_PROVIDERS)
    assert data["truth"]["providers"] >= 50
    assert data["truth"]["models"] >= 1100
    assert data["problems"] == []
    # 版本 / 历史快照 / 旧口径也纳入同一核对器 (防止再出现 0.3.3/0.5.0/0.5.5 漂移)
    # 核心子命令真值由核对脚本从 build_parser() 现场计算; 测试只锁口径自洽,
    # 不硬编码数字 (每次增删子命令都改测试是历史漂移源头)。
    assert data["truth"]["subcommands"] == v._subcommand_truth()[0]
    assert data["truth"]["subcommands"] >= 90
    assert v.check_version_consistency() == []
    assert v.check_benchmark_snapshot() == []
    assert v.check_stale_claims() == []
    assert v.check_learning_docs_consistency() == []


def test_release_tag_matches_package_version() -> None:
    """发布 tag 必须等于 v<权威版本>, 与 publish.yml 的门禁同口径。"""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--check-tag", "v" + _pkg_version()],
        capture_output=True, text=True, cwd=str(REPO_ROOT),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _pkg_version() -> str:
    import re
    m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']',
                  (REPO_ROOT / "tuan_cli/version.py").read_text(encoding="utf-8"), re.M)
    return m.group(1)
