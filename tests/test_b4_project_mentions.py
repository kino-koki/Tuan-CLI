# -*- coding: utf-8 -*-
"""B4 claude_md_memory 真补齐回归: 项目指令 @ 提及 + 大文件覆盖保护 + 真接线。"""
from __future__ import annotations

from pathlib import Path

import pytest

from tuan_cli.memory.project_mentions import (
    ExpandResult, expand_project_mentions, write_project_memory,
)


def _ws(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------- 展开真值
def test_expand_normal_mention(tmp_path):
    ws = _ws(tmp_path, {"docs/rules.md": "RULE-ALPHA"})
    r = expand_project_mentions("见 @docs/rules.md 说明", workspace=ws)
    assert isinstance(r, ExpandResult)
    assert r.expanded == 1 and r.rejected == 0 and "RULE-ALPHA" in r.text
    assert "[引用文件: docs/rules.md]" in r.text
    assert r.mentions[0].resolved == str((ws / "docs/rules.md").resolve())
    assert r.to_dict()["network"] is False


def test_email_and_session_mention_untouched(tmp_path):
    ws = _ws(tmp_path, {"a.md": "X"})
    r = expand_project_mentions("mail a@b.com ; @#sess-1 ; @@a.md ; @a.md",
                                workspace=ws)
    assert "a@b.com" in r.text and "@#sess-1" in r.text
    assert "@@a.md" in r.text
    assert r.expanded == 1


@pytest.mark.parametrize("raw", ["@../outside.md", "@/etc/passwd", "@C:/x.md",
                                 "@.env", "@id_rsa", "@cert.pem",
                                 "@.git/config", "@node_modules/x.md"])
def test_unsafe_mentions_rejected(tmp_path, raw):
    (tmp_path / "outside.md").parent  # 确保 ws 存在
    (tmp_path.parent / "outside.md").write_text("SECRET", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET", encoding="utf-8")
    r = expand_project_mentions(raw, workspace=tmp_path)
    assert r.expanded == 0, raw
    assert r.rejected == 1 and "已拒绝 @ 引用" in r.text
    assert "SECRET" not in r.text


def test_missing_file_and_unknown_root(tmp_path):
    r = expand_project_mentions("@nope.md", workspace=tmp_path)
    assert r.rejected == 1 and "文件不存在或越界" in r.mentions[0].reason


def test_explicit_allowed_root(tmp_path):
    ext = tmp_path.parent / "ext_root"
    ext.mkdir(exist_ok=True)
    (ext / "shared.md").write_text("SHARED", encoding="utf-8")
    r = expand_project_mentions("@shared.md", workspace=tmp_path,
                                allowed_roots=[ext])
    assert r.expanded == 1 and "SHARED" in r.text


def test_cycle_and_recursion_depth(tmp_path):
    ws = _ws(tmp_path, {"a.md": "@b.md", "b.md": "@a.md"})
    r = expand_project_mentions("@a.md", workspace=ws, max_depth=2)
    assert r.expanded >= 2 and any("循环引用" in m.reason for m in r.mentions)
    assert len(r.mentions) <= 32


def test_size_caps_and_truncation(tmp_path):
    ws = _ws(tmp_path, {"big.md": "A" * 5000})
    r = expand_project_mentions("@big.md", workspace=ws,
                                max_file_bytes=100, max_total_bytes=100)
    assert r.truncated is True and "过大已截断" in r.text
    assert r.total_bytes <= 100


def test_empty_text_is_identity():
    r = expand_project_mentions("", workspace=".")
    assert r.text == "" and r.mentions == []


# ---------------------------------------------------------------- 写入保护
def test_write_creates_then_refuses_overwrite(tmp_path):
    p = tmp_path / "TUAN.md"
    assert write_project_memory(p, "hello")["ok"] is True
    assert write_project_memory(p, "again")["status"] == "exists_no_overwrite"
    assert p.read_text(encoding="utf-8") == "hello"
    assert write_project_memory(p, "\nmore", append=True)["status"] == "appended"
    assert "hello" in p.read_text(encoding="utf-8") and "more" in p.read_text(encoding="utf-8")


def test_large_file_overwrite_protection(tmp_path):
    p = tmp_path / "CLAUDE.md"
    p.write_text("B" * 100, encoding="utf-8")
    r = write_project_memory(p, "NEW", max_bytes=80, overwrite=True)
    assert r["status"] == "large_file_refused" and r["bytes"] == 100
    assert p.read_text(encoding="utf-8") == "B" * 100
    assert write_project_memory(p, "x", max_bytes=80, append=True)["status"] == "large_file_refused"


def test_size_limit_on_new_content(tmp_path):
    p = tmp_path / "m.md"
    assert write_project_memory(p, "X" * 200, max_bytes=100)["status"] == "size_limit"
    assert not p.exists()


# ---------------------------------------------------------------- 真接线
def test_prompt_dynamic_wiring_expands_mentions(tmp_path, monkeypatch):
    from tuan_cli.core import prompts
    ws = _ws(tmp_path, {"TUAN.md": "PROJECT-INSTRUCTION",
                        "docs/x.md": "EXPANDED-BODY"})
    (ws / "TUAN.md").write_text("见 @docs/x.md", encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(prompts, "_USER_GLOBAL_AGENTS", home / "none" / "AGENTS.md")
    out = prompts.build_system_prompt_dynamic(
        home, str(ws), project_doc_max_bytes=32768,
        memory_notes_enabled=False, skill_limit=0)
    assert "PROJECT-BODY" not in out
    assert "EXPANDED-BODY" in out and "[引用文件: docs/x.md]" in out


def test_prompt_wiring_can_be_disabled(tmp_path, monkeypatch):
    from tuan_cli.core import prompts
    ws = _ws(tmp_path, {"TUAN.md": "见 @docs/x.md", "docs/x.md": "EXPANDED-BODY"})
    home = tmp_path / "home"; home.mkdir()
    monkeypatch.setattr(prompts, "_USER_GLOBAL_AGENTS", home / "none" / "AGENTS.md")

    class Cfg:
        def get(self, k, d=None):
            return {"prompt.expand_project_mentions": False}.get(k, d)
    out = prompts.build_system_prompt_dynamic(
        home, str(ws), config=Cfg(), memory_notes_enabled=False, skill_limit=0)
    assert "EXPANDED-BODY" not in out and "@docs/x.md" in out


def test_discover_project_instructions_multi_layer_still_works(tmp_path, monkeypatch):
    """既有 CLAUDE.md 语义等价多层记忆未被破坏 (全局→祖先→工作区)。"""
    from tuan_cli.core import prompts
    home = tmp_path / "home"; home.mkdir()
    (home / "AGENTS.md").write_text("GLOBAL-LAYER", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("ROOT-LAYER", encoding="utf-8")
    (tmp_path / ".git").mkdir()          # 最近 git 仓库根, 让祖先层被收录
    sub = tmp_path / "sub"; sub.mkdir()
    monkeypatch.setattr(prompts, "_USER_GLOBAL_AGENTS", home / "none" / "AGENTS.md")
    out = prompts._discover_project_instructions(str(sub), home=home)
    assert "GLOBAL-LAYER" in out and "ROOT-LAYER" in out
