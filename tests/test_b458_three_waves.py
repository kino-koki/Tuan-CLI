# -*- coding: utf-8 -*-
"""B4 技能完整性 / B5 Earlier in this session / B8 idle compaction 真补齐回归。

三项都是真补代码 + 真实生产接线; 核销确定性指纹、绝不悄悄扩权、跨重启重开、
缓存过期前预压缩、CLI/IDE 单一真值源, 以及默认零行为改变。
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest

from tuan_cli.context.idle_compaction import (
    DEFAULT_TOKEN_THRESHOLD, IdleCompactionScheduler, build_from_config,
)
from tuan_cli.context.manager import ContextManager
from tuan_cli.core.session_earlier_index import (
    EarlierSessionIndex, collect_earlier_rows,
)
from tuan_cli.skills.integrity import (
    PERMISSION_DOMAINS, IntegrityRegistry, approve_pack, declared_domains,
    pack_digest, verify_install, verify_pack,
)


# ================================================================ B4 技能完整性
def _pack(root: Path, name: str = "demo", domains=("files.read",), body="hello"):
    d = root / name
    (d / "skills").mkdir(parents=True, exist_ok=True)
    integ = {"permission_domains": list(domains)} if domains is not None else {}
    (d / "INTEGRITY.json").write_text(json.dumps(integ), encoding="utf-8")
    (d / "SKILL.md").write_text(f"---\nname: {name}\n---\n{body}\n", encoding="utf-8")
    (d / "skills" / "a.md").write_text("a", encoding="utf-8")
    return d


def test_pack_digest_is_deterministic_and_content_sensitive(tmp_path):
    d = _pack(tmp_path, body="v1")
    a = pack_digest(d)
    assert a.startswith("sha256:") and pack_digest(d) == a
    (d / "skills" / "a.md").write_text("b", encoding="utf-8")
    assert pack_digest(d) != a


def test_digest_ignores_runtime_artifacts(tmp_path):
    d = _pack(tmp_path)
    a = pack_digest(d)
    (d / ".enabled").write_text("true", encoding="utf-8")
    (d / "cordis.config.json").write_text(json.dumps({"x": 1}), encoding="utf-8")
    (d / "__pycache__").mkdir()
    (d / "__pycache__" / "x.py").write_text("x", encoding="utf-8")
    assert pack_digest(d) == a           # source 与安装后目录指纹一致


def test_bad_pack_is_fail_closed(tmp_path):
    assert pack_digest(tmp_path / "nope") == ""
    assert verify_pack(tmp_path / "nope")["status"] == "bad_pack"


def test_declared_domains_and_unknown_domain(tmp_path):
    d = _pack(tmp_path, domains=("files.read", "evil.superuser"))
    ok, bad = declared_domains(d)
    assert ok == ["files.read"] and bad == ["evil.superuser"]
    assert "files.read" in PERMISSION_DOMAINS
    v = verify_pack(d, name="demo", home=tmp_path / "home")
    assert v["ok"] is False and v["status"] == "unknown_domain"


def test_no_declaration_is_conservative_empty_domain(tmp_path):
    d = _pack(tmp_path, domains=None)
    assert declared_domains(d) == ([], [])
    v = verify_pack(d, name="demo", home=tmp_path / "home")
    assert v["ok"] is True and v["status"] == "unregistered" and v["domains"] == []


def test_approve_then_drift_or_escalation_is_rejected(tmp_path):
    home = tmp_path / "home"
    d = _pack(tmp_path, body="v1")
    assert verify_pack(d, name="demo", home=home)["status"] == "unregistered"
    assert approve_pack(d, name="demo", home=home)["ok"] is True
    assert verify_pack(d, name="demo", home=home)["status"] == "ok"
    # 内容悄悄改包
    (d / "SKILL.md").write_text("---\nname: demo\n---\nchanged\n", encoding="utf-8")
    v = verify_pack(d, name="demo", home=home)
    assert v["ok"] is False and v["status"] == "digest_changed"
    # 内容还原后偷偷扩权
    (d / "SKILL.md").write_text("---\nname: demo\n---\nhello\n", encoding="utf-8")
    (d / "INTEGRITY.json").write_text(
        json.dumps({"permission_domains": ["files.read", "shell", "network"]}),
        encoding="utf-8")
    v2 = verify_pack(d, name="demo", home=home)
    assert v2["ok"] is False and v2["status"] in ("domain_escalation", "digest_changed")


def test_domain_narrowing_is_allowed(tmp_path):
    home = tmp_path / "home"
    d = _pack(tmp_path, domains=("files.read", "shell"))
    approve_pack(d, name="demo", home=home)
    # 去掉权限域但内容不变: 只收窄不放宽, 放行
    (d / "INTEGRITY.json").write_text(
        json.dumps({"permission_domains": ["files.read"]}), encoding="utf-8")
    assert verify_pack(d, name="demo", home=home)["ok"] is True


def test_registry_is_0600_and_status_never_echoes_body(tmp_path):
    home = tmp_path / "home"
    d = _pack(tmp_path, body="GITHUB_TOKEN=ghp_SHOULD_NOT_LEAK")
    approve_pack(d, name="demo", home=home)
    p = home / "skill_integrity.json"
    assert p.is_file() and stat.S_IMODE(p.stat().st_mode) == 0o600
    blob = json.dumps(IntegrityRegistry(home).status(), ensure_ascii=False)
    assert "ghp_SHOULD_NOT_LEAK" not in blob
    s = IntegrityRegistry(home).status()
    assert s["auto_approve"] is False and s["network"] is False


def test_corrupt_registry_fails_closed(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "skill_integrity.json").write_text("{broken", encoding="utf-8")
    r = IntegrityRegistry(home)
    assert r.failed_loads == 1 and r.get("demo") is None
    d = _pack(tmp_path)
    assert verify_pack(d, name="demo", home=home)["status"] == "unregistered"


def test_install_wiring_rejects_drifted_approved_pack(tmp_path):
    """真跑插件安装入口: 批准过的包漂移后必须拒绝覆盖。"""
    from tuan_cli.skills.plugin_sdk import PluginManager
    home = tmp_path / "home"
    d = _pack(tmp_path, "plug")
    (d / "plugin.json").write_text(json.dumps({
        "name": "plug", "version": "0.1.0", "skills": []}), encoding="utf-8")
    # 让完整性登记走同一 home
    with patch("tuan_cli.skills.integrity._index_path",
               return_value=home / "skill_integrity.json"):
        assert approve_pack(d, name="plug", home=home)["ok"] is True
        pm = PluginManager(tmp_path / "plugins")
        info = pm.install_from_directory(d)
        assert info is not None
        ok, reason = verify_install(d, name="plug")
        assert ok is True
        # 改内容后再次安装: 应被拒绝 (技能不可悄悄扩权)
        (d / "SKILL.md").write_text("---\nname: plug\n---\nMUTATED\n", encoding="utf-8")
        with pytest.raises(ValueError) as e:
            pm.install_from_directory(d)
        assert "完整性核验拒绝安装" in str(e.value)


def test_install_wiring_source_has_verify_install():
    src = (Path(__file__).resolve().parent.parent /
           "tuan_cli/skills/plugin_sdk.py").read_text(encoding="utf-8")
    assert "verify_install(source, name=plugin_name)" in src
    assert "不自动批准" in src


# ================================================================ B5 Earlier
def test_earlier_index_survives_restart(tmp_path):
    idx = EarlierSessionIndex(tmp_path)
    (tmp_path / "sessions").mkdir(parents=True, exist_ok=True)
    (tmp_path / "sessions" / "abc.jsonl").write_text("{}\n", encoding="utf-8")
    assert idx.record("abc", title="整理周报", kind="background",
                      message_count=8, last_summary="done") is True
    # 模拟重启: 全新实例读同一份索引
    rows = EarlierSessionIndex(tmp_path).list_earlier()
    assert len(rows) == 1 and rows[0]["row_label"] == "Earlier in this session"
    assert rows[0]["title"] == "整理周报" and rows[0]["available"] is True


def test_reopen_points_at_real_session_and_never_fakes(tmp_path):
    idx = EarlierSessionIndex(tmp_path)
    (tmp_path / "sessions").mkdir(parents=True, exist_ok=True)
    (tmp_path / "sessions" / "s1.jsonl").write_text("{}\n", encoding="utf-8")
    idx.record("s1", title="t")
    r = idx.reopen("s1")
    assert r["ok"] is True and r["status"] == "resumable"
    assert r["path"].endswith("s1.jsonl")
    assert "tuan session resume s1" in r["resume_hint"]
    idx.record("gone", title="已删")
    assert idx.reopen("gone")["status"] == "missing"
    assert idx.reopen("never")["status"] == "not_indexed"


def test_record_purifies_control_chars_and_dedups(tmp_path):
    idx = EarlierSessionIndex(tmp_path)
    idx.record("x", title="坏\x1b]8;;evil\u202e" + "A" * 500, last_summary="s")
    idx.record("x", title="新标题", message_count=3)
    rows = idx.list_earlier()
    assert len(rows) == 1 and rows[0]["title"] == "新标题"
    blob = json.dumps(rows, ensure_ascii=False)
    assert "\x1b]8" not in blob and "\u202e" not in blob


def test_earlier_index_is_0600_and_status_honest(tmp_path):
    idx = EarlierSessionIndex(tmp_path)
    idx.record("x")
    p = tmp_path / "sessions" / "earlier_index.json"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    s = idx.status()
    assert s["total"] == 1 and s["network"] is False and s["max_entries"] == 500


def test_corrupt_earlier_index_fails_closed(tmp_path):
    (tmp_path / "sessions").mkdir(parents=True)
    (tmp_path / "sessions" / "earlier_index.json").write_text("{broken",
                                                              encoding="utf-8")
    idx = EarlierSessionIndex(tmp_path)
    assert idx.failed_loads == 1 and idx.list_earlier() == []


def test_collect_earlier_rows_matches_table_shape_and_view_wiring(tmp_path):
    (tmp_path / "sessions").mkdir(parents=True, exist_ok=True)
    (tmp_path / "sessions" / "e1.jsonl").write_text("{}\n", encoding="utf-8")
    EarlierSessionIndex(tmp_path).record("e1", title="早些时候的任务")
    rows = collect_earlier_rows(tmp_path)
    assert len(rows) == 1 and rows[0]["kind"] == "earlier"
    assert {"sid", "short_id", "status", "summary", "path"} <= set(rows[0])
    src = (Path(__file__).resolve().parent.parent /
           "tuan_cli/cli/cmd_agents_view.py").read_text(encoding="utf-8")
    assert "collect_earlier_rows" in src and "Earlier in this session" in src


# ================================================================ B8 idle
class Clock:
    def __init__(self, t=1000.0):
        self.t = t
    def __call__(self):
        return self.t


def test_idle_decision_truth_table():
    c = Clock()
    s = IdleCompactionScheduler(clock=c)
    assert s.idle_after_seconds == pytest.approx(54 * 60 * 0.8)
    assert s.decision(DEFAULT_TOKEN_THRESHOLD - 1)["reason"] == "tokens_below_threshold"
    assert s.decision(DEFAULT_TOKEN_THRESHOLD)["reason"] == "idle_not_reached"
    c.t += s.idle_after_seconds + 1
    d = s.decision(DEFAULT_TOKEN_THRESHOLD)
    assert d["precompact"] is True and d["reason"] == "precompact_before_cache_expiry"
    assert d["cache_expires_in_seconds"] > 0      # 缓存还没过期就压
    s.mark_compacted()
    assert s.decision(DEFAULT_TOKEN_THRESHOLD)["reason"] == "already_compacted_this_idle_cycle"


def test_activity_resets_idle_cycle():
    c = Clock()
    s = IdleCompactionScheduler(clock=c)
    c.t += s.idle_after_seconds + 1
    assert s.should_precompact(DEFAULT_TOKEN_THRESHOLD) is True
    s.note_activity()
    assert s.should_precompact(DEFAULT_TOKEN_THRESHOLD) is False
    c.t += s.idle_after_seconds + 1
    assert s.should_precompact(DEFAULT_TOKEN_THRESHOLD) is True


def test_status_is_queryable_and_shared_truth():
    s = IdleCompactionScheduler()
    st = s.status()
    assert st["shared_truth"] is True and st["network"] is False
    assert st["token_threshold"] == 200_000 and st["cache_ttl_minutes"] == 54.0


def test_build_from_config_is_opt_in_and_fail_safe():
    class Cfg:
        def __init__(self, vals=None):
            self.vals = vals or {}
        def get(self, key, default=None):
            return self.vals.get(key, default)
    assert build_from_config(Cfg()) is None
    s = build_from_config(Cfg({"context.idle_compaction.enabled": True,
                               "context.idle_compaction.cache_ttl_minutes": 10.0,
                               "context.idle_compaction.token_threshold": 100}))
    assert isinstance(s, IdleCompactionScheduler)
    assert s.cache_ttl_minutes == 10.0 and s.token_threshold == 100
    assert build_from_config(Cfg({"context.idle_compaction.enabled": True,
                                  "context.idle_compaction.cache_ttl_minutes": "bad"})) is None


def test_context_manager_default_behavior_unchanged():
    m = ContextManager()
    assert m._idle_scheduler is None
    assert m.idle_status() == {"enabled": False, "shared_truth": True}
    m.note_activity()                    # 严格 no-op, 不抛
    assert m.needs_compact([]) is False


def test_context_manager_wires_idle_scheduler_to_cli_and_ide():
    c = Clock()
    s = IdleCompactionScheduler(clock=c, token_threshold=10)
    m = ContextManager(budget_tokens=10**9, idle_scheduler=s)
    # token 预算没超, 但空闲 + token 达阈值 → 触发预压缩
    msgs = [{"role": "user", "content": "x" * 100}]   # ~25 tokens
    assert m.needs_compact(msgs) is False
    c.t += s.idle_after_seconds + 1
    assert m.needs_compact(msgs) is True
    # 用户回来接着聊, 重新计时
    m.note_activity()
    assert m.needs_compact(msgs) is False
    # CLI 与 IDE 共用同一实例的同一 decision 口径
    assert m.idle_status()["shared_truth"] is True
    assert "shared_truth" not in s.decision(25)      # decision 只给裁决, 不重复声明


def test_no_duplicate_compaction_strategy_in_idle_module():
    src = (Path(__file__).resolve().parent.parent /
           "tuan_cli/context/idle_compaction.py").read_text(encoding="utf-8")
    for forbidden in ("def compact_force", "def _compact_once", "subprocess",
                      "urllib.request"):
        assert forbidden not in src, forbidden
    assert "只做触发判定" in src


# ================================================================ catalog
@pytest.mark.parametrize("name", ["skill_integrity_signature",
                                  "task_list_earlier_in_session",
                                  "idle_compaction",
                                  "hook_events_extended",
                                  "hook_updated_input_validation"])
def test_catalog_items_are_aligned(name):
    from tuan_cli.parity_claude import catalog as c, evidence
    m = next(x for x in c.MODULES if x.name == name)
    assert m.status == c.STATUS_ALIGNED
    assert evidence.missing_paths(m) == []
