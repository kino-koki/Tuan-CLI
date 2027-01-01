"""``pytest_baseline_gate.main()`` 端到端接线回归。

``test_pytest_baseline_gate.py`` 钉的是纯函数 (parse / update_allowed /
annotation)。但纯函数全对、``main()`` 没接上同样会让棘轮失效 —— 例如
``--update`` 忘了调 ``update_allowed``，或拒绝时仍旧写了基线文件。
这里 mock 掉 ``collect()`` 与 ``BASELINE``，把主流程的每条分支真跑一遍，
断言**返回值、annotation、以及基线文件是否真的落盘/未落盘**。
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import pytest_baseline_gate as g  # noqa: E402


OK_RAW = "FAILED tests/a.py::test_x\n2 failed, 100 passed in 5s\n"


def _stage(monkeypatch, tmp_path, baseline, counts, *, rc=1):
    """把门禁指向临时基线, 并让 collect() 返回确定性结果。"""
    p = tmp_path / "pytest-baseline.json"
    if baseline is not None:
        p.write_text(json.dumps({"note": "test", "python": baseline},
                                ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    monkeypatch.setattr(g, "BASELINE", p)
    monkeypatch.setattr(g, "collect", lambda: (collections.Counter(counts),
                                               sum(counts.values()), rc, OK_RAW))
    return p


def _base(**kw):
    d = {g.PY_VER: {"tests/a.py": 2, "tests/b.py": 1}, "3.99": {"tests/z.py": 4}}
    d.update(kw)
    return d


# ---------------------------------------------------------------- --check
def test_check_passes_on_convergence(monkeypatch, tmp_path, capsys):
    p = _stage(monkeypatch, tmp_path, _base(), {"tests/a.py": 1, "tests/b.py": 1})
    before = p.read_bytes()
    assert g.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "PYTEST_GATE_OK" in out and "PYTEST_CONVERGED" in out
    assert "tests/a.py 2->1" in out
    assert p.read_bytes() == before  # --check 永不写基线


def test_check_fails_on_new_failure_with_annotation(monkeypatch, tmp_path, capsys):
    p = _stage(monkeypatch, tmp_path, _base(),
               {"tests/a.py": 3, "tests/b.py": 1, "tests/c.py": 1})
    before = p.read_bytes()
    assert g.main(["--check"]) == 1
    out = capsys.readouterr().out
    assert "::error::PYTEST_RATCHET" in out and "tests/c.py +1" in out
    assert "PYTEST_GATE_FAIL" in out
    assert p.read_bytes() == before


def test_check_fails_closed_on_structural_anomaly(monkeypatch, tmp_path, capsys):
    _stage(monkeypatch, tmp_path, _base(), {"tests/a.py": 2, "tests/b.py": 1},
           rc=2)
    assert g.main(["--check"]) == 1
    assert "structural=True" in capsys.readouterr().out


def test_check_bootstraps_when_no_baseline_for_version(monkeypatch, tmp_path, capsys):
    _stage(monkeypatch, tmp_path, {"3.99": {"tests/z.py": 4}},
           {"tests/a.py": 2})
    assert g.main(["--check"]) == 1
    assert "PYTEST_BOOTSTRAP" in capsys.readouterr().out


# ---------------------------------------------------------------- --update
def test_update_refuses_new_failure_and_does_not_write(monkeypatch, tmp_path, capsys):
    """核心: 拒绝时基线文件必须逐字节不变, 否则 --update 仍是旁路。"""
    p = _stage(monkeypatch, tmp_path, _base(),
               {"tests/a.py": 3, "tests/b.py": 1, "tests/c.py": 1})
    before = p.read_bytes()
    assert g.main(["--update"]) == 1
    out = capsys.readouterr().out
    assert "PYTEST_BASELINE_UPDATE_REFUSED" in out
    assert "::error::" in out
    assert "PYTEST_BASELINE_UPDATED" not in out
    assert p.read_bytes() == before


def test_update_refuses_structural_anomaly_even_on_convergence(monkeypatch, tmp_path):
    p = _stage(monkeypatch, tmp_path, _base(), {"tests/a.py": 1, "tests/b.py": 1},
               rc=2)
    before = p.read_bytes()
    assert g.main(["--update"]) == 1
    assert p.read_bytes() == before


def test_update_converges_and_preserves_other_versions(monkeypatch, tmp_path, capsys):
    p = _stage(monkeypatch, tmp_path, _base(), {"tests/a.py": 1, "tests/b.py": 1})
    assert g.main(["--update"]) == 0
    out = capsys.readouterr().out
    assert "PYTEST_BASELINE_UPDATED" in out and "baseline=3->2 converged=1" in out
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["python"][g.PY_VER] == {"tests/a.py": 1, "tests/b.py": 1}
    assert d["python"]["3.99"] == {"tests/z.py": 4}  # 其它版本不被抹掉


def test_update_can_bootstrap_first_baseline_for_version(monkeypatch, tmp_path):
    p = _stage(monkeypatch, tmp_path, {"3.99": {"tests/z.py": 4}},
               {"tests/new.py": 2})
    assert g.main(["--update"]) == 0
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["python"][g.PY_VER] == {"tests/new.py": 2}
    assert d["python"]["3.99"] == {"tests/z.py": 4}
