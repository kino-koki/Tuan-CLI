"""冻结评审 D 组三个契约面: 工具协议 / 持久化格式 / 生态桥接。

对应 ``docs/API_FREEZE_REVIEW.md`` D1–D3。补齐后 ROADMAP §2 的
「1.0 全部冻结」才不再是一句空话: 这些面现在也有快照、也有删除检测。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.api_contract import (  # noqa: E402
    FACES,
    collect_contract,
    compare_contract,
    compatibility_report,
    load_baseline,
)

NEW_FACES = ("tool_protocol", "persistence_formats", "ecosystem_bridge")


@pytest.fixture(scope="module")
def contract():
    return collect_contract(ROOT)


# ------------------------------------------------------------------ 面完整性
def test_all_nine_faces_present(contract):
    assert len(FACES) == 9
    assert set(contract["faces"]) == set(FACES)
    for name in NEW_FACES:
        items = contract["faces"][name]
        assert isinstance(items, list) and len(items) >= 12, name
        assert items == sorted(items), f"{name} 未排序"


def test_baseline_contains_new_faces():
    base = load_baseline(ROOT)
    for name in NEW_FACES:
        assert name in base["faces"], f"基线缺 {name}"
        assert base["faces"][name] == collect_contract(ROOT)["faces"][name]


def test_total_item_count(contract):
    total = sum(len(v) if isinstance(v, list)
                else sum(len(x) for x in v.values())
                for v in contract["faces"].values())
    # v45: 契约总量随合法新增端点演进 (cua web 层 + mediaengine 端点进基线),
    # 不再写死数字 —— 断言「现场收集与已推进基线总量一致」并可复现真值。
    # 2026-12-19 --update 后真值 716 (由基线现场算出, 不写死)。
    base_total = sum(len(v) if isinstance(v, list)
                     else sum(len(x) for x in v.values())
                     for v in load_baseline(ROOT)["faces"].values())
    assert total == base_total, (total, base_total)
    assert len(contract["faces"]["tool_protocol"]) == 282
    assert len(contract["faces"]["persistence_formats"]) == 19
    assert len(contract["faces"]["ecosystem_bridge"]) == 15


def test_new_faces_extraction_is_deterministic(contract):
    again = collect_contract(ROOT)
    assert again["faces"]["tool_protocol"] == contract["faces"]["tool_protocol"]
    assert again["faces"]["persistence_formats"] == contract["faces"]["persistence_formats"]
    assert again["faces"]["ecosystem_bridge"] == contract["faces"]["ecosystem_bridge"]


# ------------------------------------------------------------------ 工具协议
def test_tool_protocol_covers_core_and_deferred(contract):
    tools = set(contract["faces"]["tool_protocol"])
    for name in ("read_file", "write_file", "run_shell", "ask_user", "tool_search"):
        assert f"core_tool:{name}" in tools
    for name in ("ext_diff", "sandbox_run", "pipeline_run", "image_generate"):
        assert f"deferred_tool:{name}" in tools
    for mode in ("minimal", "standard", "full"):
        assert f"exposure:{mode}" in tools
    assert "default_exposure:standard" in tools


def test_tool_protocol_values_match_runtime(contract):
    """快照里的 core/deferred 必须与 tiers.py 运行时集合完全一致。"""
    from tuan_cli.tools.tiers import CORE_TOOLS, DEFERRED_TOOLS, EXPOSURE_MODES
    items = set(contract["faces"]["tool_protocol"])
    assert items >= {f"core_tool:{x}" for x in CORE_TOOLS}
    assert items >= {f"deferred_tool:{x}" for x in DEFERRED_TOOLS}
    assert items >= {f"exposure:{x}" for x in EXPOSURE_MODES}
    assert len(CORE_TOOLS) + len(DEFERRED_TOOLS) + len(EXPOSURE_MODES) + 1 == 282


def test_deleting_tool_name_is_breaking(contract):
    cur = json.loads(json.dumps(contract))
    victim = "core_tool:run_shell"
    cur["faces"]["tool_protocol"].remove(victim)
    r = compare_contract(cur, load_baseline(ROOT))
    assert not r["ok"]
    assert any(victim in x for x in r["breaking"])


# ------------------------------------------------------------------ 持久化格式
def test_persistence_formats_cover_three_files(contract):
    items = set(contract["faces"]["persistence_formats"])
    assert {"session.jsonl:ts", "session.jsonl:type"} <= items
    for key in ("seq", "ts", "action", "input_summary", "prev_hash", "record_hash"):
        assert f"audit.jsonl:{key}" in items
    for key in ("id", "title", "created", "messages"):
        assert f"web_sessions.json:{key}" in items
    # 内存结构里的运行时/派生字段不是落盘格式, 不应进快照
    assert not any(x.endswith(":lock") or x.endswith(":agent") for x in items)
    assert "web_sessions.json:forked_from" not in items


def test_audit_record_to_dict_matches_snapshot(contract):
    from tuan_cli.core.security_auditor import AuditRecord
    rec = AuditRecord(seq=1, ts=0.0, module="m", action="allow",
                      severity="none", input_summary="")
    snap = {x.split(":", 1)[1]
            for x in contract["faces"]["persistence_formats"]
            if x.startswith("audit.jsonl:")}
    assert set(rec.to_dict()) == snap


def test_deleting_persistence_field_is_breaking(contract):
    cur = json.loads(json.dumps(contract))
    victim = "audit.jsonl:record_hash"
    cur["faces"]["persistence_formats"].remove(victim)
    r = compare_contract(cur, load_baseline(ROOT))
    assert not r["ok"]
    assert any("record_hash" in x for x in r["breaking"])


def test_runtime_object_fields_excluded_by_serializable():
    """_serializable 只保留 4 个落盘字段; forked_from 也不落盘。

    实测发现: 内存里的 _SESSIONS[sid] 带 forked_from, 但 save_sessions()
    经 _serializable 后该字段被丢弃。快照口径因此改为以 _serializable
    为准, 而不是以内存结构为准。
    """
    from tuan_cli.web._common import _serializable
    out = _serializable({"id": "x", "title": "t", "created": 1,
                         "messages": [], "lock": object(), "agent": object(),
                         "forked_from": "parent"})
    assert set(out) == {"id", "messages", "title", "created"}
    assert "forked_from" not in out


# ------------------------------------------------------------------ 生态桥接
def test_ecosystem_bridge_covers_constants(contract):
    items = set(contract["faces"]["ecosystem_bridge"])
    for entry in ("const:CLAUDE_HOME_NAME=.claude",
                  "const:CLAUDE_AGENTS=agents",
                  "const:CLAUDE_MCP_CONFIG=.mcp.json",
                  "const:CLAUDE_MCP_ROOT_KEY=mcpServers",
                  "const:MCP_SERVERS_KEY=mcp.servers",
                  "const:HERMES_SOUL=SOUL.md",
                  "file:skills_bridge.py:SKILL.md"):
        assert entry in items


def test_ecosystem_constants_are_single_source():
    """魔数收敛: 桥接模块复用 detect.py 常量, 不再散落硬编码。"""
    from tuan_cli.ecosystem.detect import (
        CLAUDE_MCP_CONFIG, CLAUDE_MCP_ROOT_KEY, MCP_SERVERS_KEY)
    assert (CLAUDE_MCP_CONFIG, CLAUDE_MCP_ROOT_KEY, MCP_SERVERS_KEY) == (
        ".mcp.json", "mcpServers", "mcp.servers")
    for rel in ("tuan_cli/ecosystem/mcp_import.py",
                "tuan_cli/cli/cmd_ecosystem.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert '".mcp.json"' not in text, f"{rel} 仍有 .mcp.json 硬编码"
        assert '"mcp.servers"' not in text, f"{rel} 仍有 mcp.servers 硬编码"
        assert '"mcpServers"' not in text, f"{rel} 仍有 mcpServers 硬编码"


def test_deleting_ecosystem_constant_is_breaking(contract):
    cur = json.loads(json.dumps(contract))
    victim = "const:CLAUDE_MCP_CONFIG=.mcp.json"
    cur["faces"]["ecosystem_bridge"].remove(victim)
    r = compare_contract(cur, load_baseline(ROOT))
    assert not r["ok"]
    assert any(victim in x for x in r["breaking"])


def test_renaming_ecosystem_constant_value_is_breaking(contract):
    """改目录/文件名同样算破坏性 (旧资产读不到)。"""
    cur = json.loads(json.dumps(contract))
    items = cur["faces"]["ecosystem_bridge"]
    idx = items.index("const:CLAUDE_HOME_NAME=.claude")
    items[idx] = "const:CLAUDE_HOME_NAME=.claude2"
    r = compare_contract(cur, load_baseline(ROOT))
    assert not r["ok"]


# ------------------------------------------------------------------ 兼容与体检
def test_existing_six_faces_unchanged(contract):
    base = load_baseline(ROOT)
    for name in ("web_api", "package_exports", "config_schema",
                 "plugin_contract", "safety_redline", "cli_surface"):
        assert contract["faces"][name] == base["faces"][name]


def test_additions_are_allowed_for_new_faces_only(contract):
    cur = json.loads(json.dumps(contract))
    cur["faces"]["tool_protocol"].append("core_tool:future_tool")
    cur["faces"]["ecosystem_bridge"].append("file:future.py:FUTURE.md")
    r = compare_contract(cur, load_baseline(ROOT))
    assert r["ok"] is True
    assert len(r["additions"]) == 2


def test_compatibility_report_still_green():
    r = compatibility_report(ROOT)
    assert r["ok"] is True
    assert r["breaking"] == []
    assert r["doc_drift"] == []
