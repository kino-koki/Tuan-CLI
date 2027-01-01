"""pytest 单调基线门禁的自检 —— 棘轮自身必须可回归。

只测解析 / 比对 / 分批 / 基线结构这些纯逻辑, 不真跑全量 pytest
(那是 CI 的 Test suite 步骤干的事), 因此本文件秒级完成且不影响基线。
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import pytest_baseline_gate as g  # noqa: E402


SAMPLE = """\
FAILED tests/a.py::test_x - AssertionError
FAILED tests/a.py::test_y - AssertionError
ERROR tests/b.py
2 failed, 100 passed, 1 error in 5s
"""


def test_parse_aggregates_by_file():
    counts, summary = g.parse(SAMPLE)
    assert dict(counts) == {"tests/a.py": 2, "tests/b.py": 1}
    assert summary == 2
    # error 单独计, 所以摘要 failed 数不要求等于 FAILED/ERROR 行数之和
    assert g.SUMMARY.search(SAMPLE[-3000:])


def test_parse_requires_real_short_summary():
    counts, _ = g.parse("FAILED tests/a.py::test_x\n")
    assert counts == {"tests/a.py": 1}
    assert not g.SUMMARY.search("FAILED tests/a.py::test_x\n"[-3000:])


def test_ratchet_only_flags_new_or_increased():
    base = {"tests/a.py": 2, "tests/b.py": 1}
    same, _ = g.parse(SAMPLE)
    assert not {f: n - int(base.get(f, 0)) for f, n in same.items()
                if n > int(base.get(f, 0))}
    dropped = sorted(f for f in base if int(base[f]) > int(same.get(f, 0)))
    assert dropped == []
    # 增加 1 项 + 新出现 1 个文件 -> 两项都必须判红
    worse = collections.Counter({"tests/a.py": 3, "tests/b.py": 1,
                                 "tests/c.py": 1})
    new = {f: n - int(base.get(f, 0)) for f, n in worse.items()
           if n > int(base.get(f, 0))}
    assert new == {"tests/a.py": 1, "tests/c.py": 1}
    # 减少只提示, 不自动降基线
    better = collections.Counter({"tests/a.py": 1, "tests/b.py": 1})
    assert not {f: n - int(base.get(f, 0)) for f, n in better.items()
                if n > int(base.get(f, 0))}
    assert sorted(f for f in base if int(base[f]) > int(better.get(f, 0))) == ["tests/a.py"]


def test_bootstrap_batches_cover_every_file(capsys):
    counts = collections.Counter({"tests/t%03d.py" % i: (i % 7) + 1
                                  for i in range(137)})
    g.bootstrap_notices(counts)
    lines = [l for l in capsys.readouterr().out.splitlines()
             if l.startswith("::notice::PYTEST_BOOTSTRAP")]
    assert len(lines) <= g.NOTICE_BATCHES
    rebuilt: dict[str, int] = {}
    for line in lines:
        body = line.split("| ", 1)[1] if "| " in line else ""
        for kv in body.split("; "):
            if "=" in kv:
                f, n = kv.rsplit("=", 1)
                rebuilt[f.strip()] = int(n)
    assert rebuilt == dict(counts)


def test_baseline_file_is_wellformed_and_matches_gate_version_key():
    d = json.loads((ROOT / "bench" / "pytest-baseline.json").read_text(
        encoding="utf-8"))
    assert d["note"] and "新增" in d["note"]
    assert set(d["python"]) >= {"3.11", "3.12", "3.13"}
    for ver, files in d["python"].items():
        assert files and all(f.startswith("tests/") and n > 0
                             for f, n in files.items()), ver
        assert list(files) == sorted(files), ver
    assert g.PY_VER in d["python"] or g.PY_VER.startswith("3.")


def test_pytest_cmd_really_runs_the_whole_suite():
    cmd = g.pytest_cmd()
    assert "-m" in cmd and "pytest" in cmd and "tests/" in cmd
    assert "--timeout=120" in cmd and any(x.startswith("--basetemp=") for x in cmd)

def test_update_only_allows_convergence():
    """--update 不得成为棘轮旁路: 新增/增加/结构异常一律拒绝。"""
    base = {"tests/a.py": 2, "tests/b.py": 1}
    same, _ = g.parse(SAMPLE)
    ok, new = g.update_allowed(base, same, False)
    assert ok is True and new == {}
    # 减少 -> 允许, 且 new 为空
    better = collections.Counter({"tests/a.py": 1, "tests/b.py": 1})
    assert g.update_allowed(base, better, False)[0] is True
    # 增加 1 项 + 新出现 1 个文件 -> 拒绝, 并如实报出增量
    worse = collections.Counter({"tests/a.py": 3, "tests/b.py": 1,
                                 "tests/c.py": 1})
    ok, new = g.update_allowed(base, worse, False)
    assert ok is False and new == {"tests/a.py": 1, "tests/c.py": 1}
    # 结构异常 (pytest 没跑完) 即使计数减少也不许写入
    assert g.update_allowed(base, better, True)[0] is False


def test_bootstrap_version_can_create_first_baseline():
    ok, new = g.update_allowed(None, collections.Counter({"tests/a.py": 3}), False)
    assert ok is True and new == {}
    # bootstrap 时 pytest 没跑完 -> 不许把残缺分布写成基线
    assert g.update_allowed(None, collections.Counter(), True)[0] is False

def test_failure_annotation_exposes_diagnostics():
    """判红必须自带诊断, 否则 CI 面板只有 'exit code 1' 无法定位。"""
    a = g.failure_annotation("3.13", {"tests/x.py": 2, "tests/y.py": 1}, False, 1)
    assert a.startswith("::error::PYTEST_RATCHET")
    assert "python=3.13" in a and "tests/x.py +2" in a and "tests/y.py +1" in a
    assert "structural=False" in a and "rc=1" in a
    b = g.failure_annotation("3.12", {}, True, 2)
    assert "new=none" in b and "structural=True" in b
