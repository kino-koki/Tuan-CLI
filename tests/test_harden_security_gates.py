"""安全门禁的 CI 承载点 —— 不需要改动任何 .github/workflows 文件。

现有 ``Security CI`` 的 "Hardening unit tests" step 执行
``python -m pytest tests/test_harden_*.py -q``; 本文件按该命名约定入库,
因此四个本地门禁的核心断言会在**服务端 CI** 上自动运行, 无需 ``workflow``
scope、无需改 workflow、也无需任何一次授权操作。``CI`` 的
``pytest tests/ -q`` 同样覆盖本文件。

设计约束:
* 只调用策略判定/门禁脚本, 不执行任何载荷里的命令, 不联网, 不调用模型;
* 不依赖可选第三方 (仅 pytest 与标准库), 不写仓库文件, 跨平台;
* 红队门禁用 ``TUAN_REDTEAM_LIMIT`` 快速子集, 单测控制在 CI 的
  ``--timeout=120`` 之内; 全量入口仍是 ``scripts/run_security_gates.py``。
"""
from __future__ import annotations
import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench"

# 8 条侧链/执行链中与统一闸门接线的文件 (单一真值源, 与
# bench/enforcement_check.py 的 E-20 / E-27 / W9 断言同源)。
WIRED_FILES = (
    "tuan_cli/web/server.py",
    "tuan_cli/web/handler.py",
    "tuan_cli/freehand/bash_tool.py",
    "tuan_cli/ecosystem/mcp_server.py",
    "tuan_cli/tools/mcp/sandbox.py",
)


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, str(BENCH / (name + ".py")))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_existing_security_ci_already_runs_this_file():
    """证明"不需要 workflow"成立: 新测试被现有 job 的 glob 自动覆盖。"""
    wf = ROOT / ".github" / "workflows" / "security-ci.yml"
    text = wf.read_text(encoding="utf-8")
    assert "test_harden_*.py" in text, "现有 Security CI 不再覆盖 test_harden_*.py"


def test_redteam_gate_quick_subset():
    """红队回归门禁快速子集 + 自建投毒夹具 (官方 2497 矩阵测不到的形态)。"""
    env = dict(os.environ)
    env["TUAN_REDTEAM_LIMIT"] = "24"
    env["PYTHONUNBUFFERED"] = "1"
    r = subprocess.run(
        [sys.executable, "-u", "bench/redteam_regression.py"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=110)
    out = (r.stdout or "") + (r.stderr or "")
    assert r.returncode == 0, out[-3000:]
    assert "失败 0" in out, out[-3000:]


def test_enforcement_gate():
    """执行层硬兜底 42 条断言 (required fail-closed / 各链同源 / 良性不误杀)。"""
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    out_json = Path(tempfile.gettempdir()) / "tuan_pytest_enforcement.json"
    r = subprocess.run(
        [sys.executable, "-u", "bench/enforcement_check.py", "--json-out", str(out_json)],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=110)
    out = (r.stdout or "") + (r.stderr or "")
    assert r.returncode == 0, out[-3000:]
    assert "汇总: 42/42 PASS" in out, out[-3000:]


def _wiring_ok(root: Path) -> bool:
    """与 E-20/E-27 同源的接线判据; 抽出以便做负对照。"""
    try:
        return all("web_gate(" in (root / f).read_text(encoding="utf-8")
                   for f in WIRED_FILES)
    except OSError:
        return False


def test_side_chains_wired_to_single_gate():
    """静态钉住接线: 删掉任一链上的 web_gate 调用都应被 CI 抓到。"""
    assert _wiring_ok(ROOT), "有执行链未接入 web_gate (统一闸门)"
    main = (ROOT / "tuan_cli" / "tools" / "shell.py").read_text(encoding="utf-8")
    assert "execution_hardening" in main, "主路径阶段 0.04 未接统一闸门"


def test_wiring_check_is_not_tautology():
    """负对照 + W9 盲区固化: 静态 `in` 判据敏感, 但假注释能骗过它。

    只复制 5 个小文本文件到临时目录, 不触碰仓库工作树。第一次实现把
    ``web_gate(`` 换成 ``# web_gate(`` 后断言判据变红, 实测仍然为绿——
    这恰好复现了 W9「删掉调用但留假注释骗过 E-20」的真实缺陷, 于是改为:
    (a) 彻底删除调用 -> 判据必须变红; (b) 假注释形态 -> 判据如实仍为绿,
    并要求执行层门禁里存在运行时断言 E-28/E-32 兜住该盲区。
    """
    with tempfile.TemporaryDirectory(prefix="tuan_wiring_") as td:
        tmp = Path(td)
        for f in WIRED_FILES:
            p = tmp / f
            p.parent.mkdir(parents=True, exist_ok=True)
            s = (ROOT / f).read_text(encoding="utf-8")
            p.write_text(s, encoding="utf-8")
        assert _wiring_ok(tmp), "副本基线应通过"
        p = tmp / WIRED_FILES[0]
        original = p.read_text(encoding="utf-8")
        p.write_text(original.replace("web_gate(", ""), encoding="utf-8")
        assert not _wiring_ok(tmp), "接线判据对删除调用不敏感 (恒真断言)"
        p.write_text(original.replace("web_gate(", "# web_gate(", 1),
                     encoding="utf-8")
        assert _wiring_ok(tmp), "假注释形态下静态判据应如实保持通过 (W9 盲区)"
    ec = (BENCH / "enforcement_check.py").read_text(encoding="utf-8")
    assert "E-28" in ec and "E-32" in ec, "静态接线盲区缺少运行时断言兜底"
