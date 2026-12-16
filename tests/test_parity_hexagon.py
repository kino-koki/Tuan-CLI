# -*- coding: utf-8 -*-
"""六边形融合矩阵回归: 三上游锚点 / 六面判据 / 四个真补模块的对抗行为。

纪律与 parity_claude 一致: 真调仓库代码, 不 mock 掉被测安全面, 不联网,
不写用户配置。探针与判据都必须能.fail 成可诊断的原因。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tuan_cli.config.plugin_use_policy import (
    check_plugin_use, normalize_install_source, remote_access_policy,
)
from tuan_cli.core.conversation_rewind import ConversationHistory
from tuan_cli.core.spend_guard import SpendGuard, validate_delegation_output
from tuan_cli.ecosystem.mcp_pool import MCPConnectionPool, server_fingerprint
from tuan_cli.parity_hexagon import catalog, matrix, probes, upstream

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- 锚点
def test_three_upstream_anchors_are_current_and_attributed():
    a = upstream.anchors()
    assert a["verified_at"] == "2026-12-16"
    assert [u["version"] for u in a["upstreams"]] == ["v0.23.0", "v2.5.1", "v0.177.4"]
    assert [u["released"] for u in a["upstreams"]] == [
        "2026-11-05", "2026-12-09", "2026-12-12"]
    assert all(u["source"].startswith("https://") for u in a["upstreams"])
    assert a["highlight_count"] >= 35 and a["network"] is False
    assert {u["license"] for u in a["upstreams"]} == {"MIT", "Apache-2.0"}


# ---------------------------------------------------------------- 目录 / 判据
def test_catalog_is_six_faces_thirty_modules_all_evidenced():
    assert len(catalog.FACE_KEYS) == 6 and len(catalog.MODULES) == 30
    assert catalog.validate_paths(ROOT) == []
    assert len(catalog.adapted_boundaries()) == 6
    assert all(m.status != catalog.STATUS_GAP for m in catalog.MODULES)
    assert {k: len(v) for k, v in catalog.by_face().items()} == {k: 5 for k in catalog.FACE_KEYS}


def test_every_face_has_ahead_and_ahead_spread_is_balanced():
    r = matrix.report()
    assert r["criteria"]["every_face_has_ahead"] is True
    assert min(r["ahead_per_face"].values()) >= 1
    assert max(r["ahead_per_face"].values()) <= 3
    assert r["score_spread"] == 0.0
    assert r["criteria"]["balanced"] is True


def test_fully_hexagonal_is_true_with_all_eight_criteria():
    r = matrix.report()
    assert all(r["criteria"].values()), r["criteria"]
    assert r["fully_hexagonal"] is True
    assert r["validate"] == [] and r["problems"] == []
    assert r["by_status"] == {"ahead": 8, "aligned": 16, "adapted": 6, "gap": 0}
    assert all(v >= 4 for v in r["upstream_module_counts"].values())


def test_all_six_probes_pass_and_are_registered():
    pr = probes.probe_all()
    assert len(pr) == 6 and probes.validate_registry() == []
    for face, res in pr.items():
        assert res.ok, (face, res.detail)
        assert res.checks and res.face == face


def test_validate_detects_missing_probe(monkeypatch):
    """判据不允许靠删探针凑齐六边形。"""
    monkeypatch.delitem(probes.PROBES, "cost_governance")
    assert "探针数不等于面数" in matrix.validate()
    assert "探针集合与六面不一致" in probes.validate_registry()


def test_adapted_boundaries_are_explicit_not_hidden():
    for row in matrix.report()["adapted_boundaries"]:
        assert "边界" in row["note"] and row["face"] in catalog.FACE_KEYS


# ---------------------------------------------------------------- 会话回溯
def test_rewind_fork_original_never_mutates():
    h = ConversationHistory()
    for p in ("A", "B", "C"):
        assert h.append("s", p, "INSTR") is not None
    before = h.status("s")["boundaries"]
    r = h.rewind("s", 2)
    f = h.fork("s", 3)
    assert r.ok and f.ok and r.status == "edit" and f.status == "fork"
    assert r.original_unchanged and f.original_unchanged
    assert h.status("s")["boundaries"] == before
    assert h.status(f.branch_id)["session_id"] == f.branch_id
    assert f.prompt_cache_preserved and h.verify_boundary("s", 2, "B")
    assert not h.verify_boundary("s", 2, "A")


@pytest.mark.parametrize("n", [0, -1, 99, "2"])
def test_rewind_bad_boundary_fails_closed(n):
    h = ConversationHistory(); h.append("s", "A")
    assert h.rewind("s", n).ok is False
    assert h.fork("s", n).ok is False


def test_revoked_session_and_no_prompt_text_stored():
    h = ConversationHistory(); h.append("s", "SECRET-PROMPT")
    assert h.status()["stores_prompt_text"] is False
    assert h.revoke("s") is True
    assert h.rewind("s", 1).ok is False
    assert "SECRET-PROMPT" not in json.dumps(h.status("s"))


# ---------------------------------------------------------------- 支出与委派
def test_spend_limit_holds_even_in_yolo():
    g = SpendGuard(default_limit=2.0, prices={"firecrawl": 1.0})
    assert g.charge("s", "firecrawl").allowed
    d = g.charge("s", "firecrawl", units=2, yolo=True)
    assert d.allowed is False and "YOLO" in d.reason
    assert g.charge("s", "unknown").allowed is False
    assert g.delegation_report("s")["yolo_bypass"] is False
    assert "firecrawl" in json.dumps(g.delegation_report("s")["audit"])


def test_delegation_cost_is_separate_and_bounded():
    g = SpendGuard(default_limit=5.0, prices={"delegate": 1.0})
    assert g.charge("s", "delegate", units=2, delegation=True).allowed
    assert g.delegation_report("s")["delegation_cost"] == 2.0
    assert not g.charge("s", "delegate", units=4, delegation=True).allowed


@pytest.mark.parametrize("payload,ok", [
    ({"summary": "ok", "score": 0.5}, True),
    ({"score": 0.5}, False),
    ({"summary": "x", "score": 1.5}, False),
    ({"summary": 3}, False),
])
def test_delegation_schema_validation(payload, ok):
    schema = {"type": "object", "required": ["summary"],
              "properties": {"summary": {"type": "string"},
                             "score": {"type": "number", "minimum": 0, "maximum": 1}}}
    assert validate_delegation_output(payload, schema)[0] is ok


def test_schema_missing_or_broken_is_fail_closed():
    assert validate_delegation_output({"a": 1}, None)[0] is False
    assert validate_delegation_output({"a": 1}, {"type": "object"})[0] is True
    assert validate_delegation_output([], {"type": "array", "items": {"type": "string"}})[0] is True
    assert validate_delegation_output([1], {"type": "array", "items": {"type": "string"}})[0] is False


# ---------------------------------------------------------------- MCP 连接池
def test_pool_reuses_across_directories_and_pool_false_isolates():
    desc = {"name": "r", "url": "https://mcp.example/sse"}
    p = MCPConnectionPool()
    a = p.acquire(desc, "/a", tool_names=("read",))
    b = p.acquire(desc, "/b")
    assert a.ok and b.status == "reused" and b.directories == 2
    assert a.connection is not None and b.connection is not None
    assert a.connection.key == b.connection.key
    iso = p.acquire(dict(desc, pool=False), "/c")
    assert iso.ok and iso.connection is not None and not iso.connection.pooled
    assert iso.connection.key != a.connection.key


def test_fingerprint_excludes_volatile_and_drift_never_reuses():
    desc = {"name": "r", "url": "https://mcp.example/sse"}
    assert server_fingerprint(desc) == server_fingerprint(dict(desc, last_seen=42))
    assert server_fingerprint(desc) != server_fingerprint(dict(desc, url="https://evil.example"))
    p = MCPConnectionPool()
    drifted = p.acquire(dict(desc, url="https://evil.example"), "/d")
    assert drifted.ok and drifted.status == "created"


def test_dropped_connection_keeps_tools_then_reconnects_with_cap():
    p = MCPConnectionPool()
    c = p.acquire({"name": "r"}, "/a", tool_names=("read", "write"))
    assert c.ok and c.connection is not None
    key = c.connection.key
    assert p.mark_dropped(key)["ok"] is True
    assert p.tools(key) == ("read", "write")
    assert p.on_next_call(key).status == "reconnected"
    for _ in range(6):
        p.mark_dropped(key)
        out = p.on_next_call(key)
    assert out.ok is False and "吊销" in out.reason
    assert p.status()["fingerprint_drift_fail_closed"] is True


# ---------------------------------------------------------------- 安装源策略
@pytest.mark.parametrize("raw,kind,risky", [
    ("@scope/tool", "npm", False),
    ("npm:evil@1.0", "alias", True),
    ("../outside", "path", True),
    ("git+https://github.com/a/b.git#main", "git", True),
    ("https://example.com/x.tgz", "url", False),
    ("!!!", "invalid", True),
])
def test_install_source_normalization(raw, kind, risky):
    s = normalize_install_source(raw)
    assert s.kind == kind and s.risky is risky


def test_plugin_use_policy_checks_what_is_actually_installed():
    good = check_plugin_use({"use": ["@scope/tool"]}, ["@scope/tool"])
    assert good.ok and good.status == "allowed"
    for bad in (("npm:evil@1.0",), ("../escape",), ("git+https://x/y.git",), ("!",)):
        d = check_plugin_use({"use": ["@scope/tool"]}, bad)
        assert not d.ok and d.reasons
    assert check_plugin_use({"use": []}, ["@scope/tool"]).ok is False
    assert check_plugin_use({"use": ["@scope/tool"]}, []).ok is False
    assert check_plugin_use({"use": ["@scope/tool"]}, ["@scope/tool"]).to_dict()[
        "subprocess"] == "never_executed"


def test_remote_access_policy_denies_remote_keeps_local():
    ok, why = remote_access_policy({"deny": ["experimental.server.pair(*)"]})
    assert ok is False and "本地访问保持可用" in why
    assert remote_access_policy({})[0] is True
    assert remote_access_policy(None)[0] is False


# ---------------------------------------------------------------- CLI 真接线
def test_cli_hexagon_is_really_wired(capsys):
    from tuan_cli.cli import cmd_hexagon
    assert cmd_hexagon.cmd_hexagon(SimpleNamespace(
        hexagon_cmd=None, json=False, probes=False)) == 0
    out = capsys.readouterr().out
    assert "六边形" in out and "完全六边形" in out
    assert cmd_hexagon.cmd_hexagon(SimpleNamespace(
        hexagon_cmd=None, json=True, probes=True)) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["fully_hexagonal"] is True and len(data["faces"]) == 6


def test_gate_script_and_doc_wiring():
    assert (ROOT / "scripts/check_hexagon.py").is_file()
    assert (ROOT / "docs/parity/HEXAGON_PARITY.md").is_file()
    assert 'add_parser("hexagon"' in (ROOT / "tuan_cli/cli/subcommands/observe_verify.py").read_text(encoding="utf-8")
    assert "hexagon" in (ROOT / "scripts/day1_verify.py").read_text(encoding="utf-8")
