"""棘轮治理闭环回归: 门禁被登记、负例有效、基线不含在制品隔离项。

与 ``test_pytest_baseline_gate.py`` 分工: 那个测棘轮脚本自身逻辑,
这个测**棘轮与 CI 终态治理的接线** —— 防止有人把棘轮从 workflow
或 posture gate 里悄悄摘掉而全部门禁仍然显示绿。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import ci_posture_gate as g  # noqa: E402


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_ratchet_is_registered_in_posture_gate():
    names = [n for n, _ in g.REQUIRED_GATES]
    assert "pytest_baseline_gate.py" in names
    assert "Test suite" in g.REQUIRED_STEPS


def test_three_ci_truths_stay_byte_identical():
    assert _read(".github/workflows/ci.yml") == _read("scripts/fixes/ci-final.yml")


def test_workflow_really_invokes_the_ratchet():
    ci = _read(".github/workflows/ci.yml")
    assert "python scripts/pytest_baseline_gate.py --check" in ci
    assert "Test suite" in ci


def test_removing_ratchet_from_workflow_makes_posture_gate_red():
    """负例有效性: 摘掉入口后门禁必须报未接线, 而不是继续显示绿。"""
    ci = _read(".github/workflows/ci.yml")
    bad = ci.replace("run: python scripts/pytest_baseline_gate.py --check",
                     "run: python -m pytest tests/ -q")
    assert bad != ci
    r = g.evaluate(bad)
    assert r["ok"] is False
    assert any("pytest_baseline_gate" in v for v in r["violations"]), r["violations"]
    assert r["gates_in_effective_ci"].get("pytest_baseline_gate.py") is False


def test_clean_workflow_still_passes_posture_gate():
    r = g.check()
    assert r["ok"] is True, r["violations"]
    assert r["state"] == "final_applied"
    assert all(r["gates_in_effective_ci"].values())
    assert all(r["steps_in_effective_ci"].values())


def test_baseline_has_no_isolated_in_progress_test():
    """conftest 按能力隔离的文件不得混进基线 (否则等于给在制品记假债)。"""
    d = json.loads(_read("bench/pytest-baseline.json"))
    assert set(d["python"]) >= {"3.11", "3.12", "3.13"}
    iso = "tests/test_security_audit_hardening.py"
    for ver, files in d["python"].items():
        assert iso not in files, ver
        assert files and all(f.startswith("tests/") and n > 0
                             for f, n in files.items()), ver
        assert list(files) == sorted(files), ver
