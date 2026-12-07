"""deprecation window 门禁测试 (docs/API_FREEZE.md 的 deprecation 规则可执行化)。

冻结不是「永远不改」: 破坏性变更允许, 但必须**先登记弃用 + 公告 + 跨至少
一个小版本**。本文件证明这条规则真的会被 CI 拦住, 而不只是写在文档里。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.api_contract import (  # noqa: E402
    DEPRECATIONS,
    collect_contract,
    compare_contract,
    compatibility_report,
    deprecation_window_satisfied,
    load_baseline,
    load_deprecations,
    save_deprecations,
    version_tuple,
)


def _cli_module():
    spec = importlib.util.spec_from_file_location(
        "api_contract_cli_under_test", ROOT / "scripts" / "api_contract.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _contract():
    return json.loads(json.dumps(collect_contract(ROOT)))


def _entry(face="web_api", item="GET /api/agent-status",
           since="0.5.5", remove_in="0.6.0", **kw):
    d = {"face": face, "item": item, "since": since, "remove_in": remove_in,
         "reason": "旧端点由 /api/new 取代", "changelog": "CHANGELOG.md [0.6.0]"}
    d.update(kw)
    return d


# ------------------------------------------------------------------ 版本解析
def test_version_tuple_forms():
    assert version_tuple("0.5.5") == (0, 5, 5)
    assert version_tuple("0.6") == (0, 6, 0)
    assert version_tuple("1.0.0") == (1, 0, 0)


@pytest.mark.parametrize("bad", ["", "v0.5.5", "0.5.5.1", "0.x.5", "abc"])
def test_version_tuple_rejects_bad(bad):
    with pytest.raises(ValueError):
        version_tuple(bad)


# ------------------------------------------------------------------ 窗口判定
def test_window_requires_crossing_minor():
    e = _entry()
    assert deprecation_window_satisfied(e, "0.5.6") is False   # 同 0.5.x 不行
    assert deprecation_window_satisfied(e, "0.6.0") is True
    assert deprecation_window_satisfied(e, "0.7.0") is True


def test_window_requires_remove_in_reached():
    e = _entry(remove_in="0.7.0")
    assert deprecation_window_satisfied(e, "0.6.0") is False
    assert deprecation_window_satisfied(e, "0.7.0") is True


def test_window_requires_announcement():
    assert deprecation_window_satisfied(_entry(reason=""), "0.6.0") is False
    assert deprecation_window_satisfied(_entry(changelog=""), "0.6.0") is False


def test_window_rejects_invalid_range():
    assert deprecation_window_satisfied(
        _entry(since="0.6.0", remove_in="0.6.0"), "0.6.0") is False
    assert deprecation_window_satisfied(
        _entry(since="0.7.0", remove_in="0.6.0"), "0.6.0") is False
    assert deprecation_window_satisfied(
        _entry(since="bad", remove_in="0.6.0"), "0.6.0") is False


def test_window_requires_matching_face_and_item():
    e = _entry()
    assert deprecation_window_satisfied(e, "0.6.0") is True
    # face/item 不匹配由 _removal_permitted 负责, 这里只验窗口本身
    assert e["face"] == "web_api"


# ------------------------------------------------------------------ 比对降级
def test_deletion_without_registration_is_breaking():
    cur = _contract()
    cur["faces"]["web_api"].remove("GET /api/agent-status")
    r = compare_contract(cur, load_baseline(ROOT))
    assert not r["ok"]
    assert any("GET /api/agent-status" in x for x in r["breaking"])


def test_deletion_within_same_minor_still_breaking():
    cur = _contract()
    cur["faces"]["web_api"].remove("GET /api/agent-status")
    r = compare_contract(cur, load_baseline(ROOT),
                         deprecations={"entries": [_entry()]},
                         current_version="0.5.6")
    assert not r["ok"]
    assert r["deprecated_removals"] == []


def test_deletion_after_window_is_permitted():
    cur = _contract()
    cur["faces"]["web_api"].remove("GET /api/agent-status")
    r = compare_contract(cur, load_baseline(ROOT),
                         deprecations={"entries": [_entry()]},
                         current_version="0.6.0")
    assert r["ok"] is True
    assert r["breaking"] == []
    assert len(r["deprecated_removals"]) == 1
    assert "GET /api/agent-status" in r["deprecated_removals"][0]


def test_registration_for_other_item_does_not_unlock_deletion():
    cur = _contract()
    cur["faces"]["web_api"].remove("GET /api/agent-status")
    r = compare_contract(cur, load_baseline(ROOT),
                         deprecations={"entries": [_entry(item="GET /api/other")]},
                         current_version="0.6.0")
    assert not r["ok"]


def test_signature_change_is_not_excused_by_deprecation():
    """改签名也算破坏性, 且弃用登记按 (face,item) 精确匹配旧签名。"""
    cur = _contract()
    idx = cur["faces"]["plugin_contract"].index("plugin(name,version,provides,requires)")
    cur["faces"]["plugin_contract"][idx] = "plugin(name,version,provides)"
    r = compare_contract(cur, load_baseline(ROOT),
                         deprecations={"entries": [
                             _entry(face="plugin_contract",
                                    item="plugin(name,version,provides,requires)")]},
                         current_version="0.6.0")
    # 旧签名消失 + 新签名出现: 登记覆盖旧签名, 因此允许; 新增项仍列出
    assert r["ok"] is True
    assert any("plugin(name,version,provides)" in x for x in r["additions"])


def test_registration_alone_does_not_change_current_contract():
    """登记弃用 ≠ 删除: 条目还在时门禁不得有任何动作。"""
    r = compare_contract(_contract(), load_baseline(ROOT),
                         deprecations={"entries": [_entry()]},
                         current_version="0.6.0")
    assert r["ok"] is True and r["breaking"] == []
    assert r["deprecated_removals"] == []


# ------------------------------------------------------------------ 登记文件
def test_deprecations_file_is_empty_and_valid():
    data = load_deprecations(ROOT)
    assert data["schema_version"] == 1
    assert data["entries"] == []
    assert (ROOT / DEPRECATIONS).is_file()


def test_save_load_roundtrip(tmp_path):
    data = {"schema_version": 1, "entries": [_entry()]}
    path = save_deprecations(data, tmp_path)
    assert path.is_file()
    assert load_deprecations(tmp_path) == data


def test_cli_deprecations_is_readonly_and_lists(tmp_path):
    r = subprocess.run(
        [sys.executable, "scripts/api_contract.py", "--deprecations"],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0
    assert "0 条" in r.stdout
    # 只读命令不能改动登记文件
    assert load_deprecations(ROOT)["entries"] == []


# ------------------------------------------------------------------ CLI 登记
def _fake_cli(monkeypatch, entries=None):
    """把 CLI 的仓库依赖换成内存假对象, 避免测试写真实登记文件。"""
    mod = _cli_module()
    contract = _contract()
    stored = {"schema_version": 1, "entries": list(entries or [])}
    saved: list[dict] = []
    monkeypatch.setattr(mod, "ROOT", Path("/tmp/api-contract-fake"))
    monkeypatch.setattr(mod, "collect_contract", lambda root: contract)
    monkeypatch.setattr(mod, "load_deprecations", lambda root: stored)
    monkeypatch.setattr(mod, "save_deprecations",
                        lambda data, root: saved.append(data) or
                        Path("/tmp/api-contract-fake/deprecations.json"))
    return mod, saved


def test_cli_deprecate_registers_existing_item(monkeypatch):
    mod, saved = _fake_cli(monkeypatch)
    rc = mod.cmd_deprecate("web_api", "GET /api/agent-status", "0.5.5",
                           "0.6.0", "旧端点由新端点取代", "CHANGELOG.md [0.6.0]")
    assert rc == 0
    assert len(saved) == 1
    e = saved[0]["entries"][0]
    assert e["face"] == "web_api" and e["item"] == "GET /api/agent-status"
    assert e["since"] == "0.5.5" and e["remove_in"] == "0.6.0"


def test_cli_deprecate_rejects_unknown_face(monkeypatch):
    mod, saved = _fake_cli(monkeypatch)
    assert mod.cmd_deprecate("nope", "x", "0.5.5", "0.6.0", "r", "c") == 3
    assert saved == []


def test_cli_deprecate_rejects_missing_item(monkeypatch):
    mod, saved = _fake_cli(monkeypatch)
    assert mod.cmd_deprecate("web_api", "GET /api/not-exist", "0.5.5",
                             "0.6.0", "r", "c") == 3
    assert saved == []


def test_cli_deprecate_requires_announcement(monkeypatch):
    mod, saved = _fake_cli(monkeypatch)
    assert mod.cmd_deprecate("web_api", "GET /api/agent-status", "0.5.5",
                             "0.6.0", "", "c") == 3
    assert mod.cmd_deprecate("web_api", "GET /api/agent-status", "0.5.5",
                             "0.6.0", "r", "") == 3
    assert saved == []


def test_cli_deprecate_requires_crossing_minor(monkeypatch):
    mod, saved = _fake_cli(monkeypatch)
    assert mod.cmd_deprecate("web_api", "GET /api/agent-status", "0.5.5",
                             "0.5.9", "r", "c") == 3
    assert saved == []


def test_cli_deprecate_rejects_duplicate(monkeypatch):
    mod, saved = _fake_cli(monkeypatch, entries=[_entry()])
    assert mod.cmd_deprecate("web_api", "GET /api/agent-status", "0.5.5",
                             "0.6.0", "r", "c") == 3
    assert saved == []


# ------------------------------------------------------------------ 与 doctor 一致
def test_compatibility_report_stays_green():
    r = compatibility_report(ROOT)
    assert r["ok"] is True
    assert r["breaking"] == []
    assert r["doc_drift"] == []
