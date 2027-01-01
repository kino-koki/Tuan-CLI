"""绝对墙钟断言登记门禁的自检: 扫描、分类、棘轮判据、CI 接线。

不真改任何测试文件, 用临时源码 + monkeypatch 指向临时 TESTS 目录来验证
「新增未登记判红」这条核心判据, 避免自检自身依赖仓库当前命中数。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import wallclock_inventory as w  # noqa: E402
import verify_doc_numbers as v  # noqa: E402


def test_scan_is_deterministic_and_nonempty():
    a = w.scan()
    assert a == w.scan()
    assert len(a) >= 25
    assert a == sorted(a, key=lambda d: (d["file"], d["line"]))


def test_kind_classification():
    assert w._kind("elapsed") == "wallclock"
    assert w._kind("time.monotonic() - t0") == "wallclock"
    assert w._kind("wall_parallel") == "wallclock"
    assert w._kind("time.time() - t0") == "wallclock"
    # 数据字段/容差比较不是墙钟测量
    assert w._kind('abs(a.duration - 0.05)') == "data"
    assert w._kind('row["elapsed"]') == "data"
    assert w._kind("j2.result['assets'][0]['metadata']['duration']") == "data"
    assert w._kind("len(block)") is None


def test_relative_criterion_is_not_scanned():
    """`serial * 0.75` 右侧不是常量 -> 已是相对判据, 不该被当成绝对断言。"""
    assert all("serial" not in x["expr"] for x in w.scan())
    assert not any("parallel_ok" in str(x) for x in w.scan())


def test_registered_inventory_passes_in_ci_step():
    assert v.check_wallclock_inventory() == []


def test_new_unregistered_assertion_is_red(monkeypatch, tmp_path):
    """核心负例: 往 tests/ 塞一条新的绝对墙钟断言, 门禁必须判红。"""
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_new_flaky.py").write_text(
        "import time\n\ndef test_x():\n    t0 = time.time()\n"
        "    assert time.time() - t0 < 0.01\n", encoding="utf-8")
    monkeypatch.setattr(w, "TESTS", tests)
    monkeypatch.setattr(w, "ROOT", tmp_path)
    items = w.scan()
    assert len(items) == 1 and items[0]["kind"] == "wallclock"
    d = w.drift(items)
    assert d["ok"] is False and len(d["new"]) == 1
    problems = v.check_wallclock_inventory()
    assert problems and "墙钟断言未登记" in problems[0]


def test_inventory_shape():
    d = json.loads((ROOT / "bench" / "wallclock-inventory.json").read_text(
        encoding="utf-8"))
    assert d["note"] and "新增" in d["note"]
    for x in d["items"]:
        assert x["file"].startswith("tests/test_") and x["line"] > 0
        assert x["kind"] in ("wallclock", "data")
        assert isinstance(x["threshold"], (int, float))
    assert (ROOT / "docs" / "wallclock-assertion-inventory.md").exists()
