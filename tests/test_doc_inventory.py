# -*- coding: utf-8 -*-
"""全仓文档清单 / 索引零漂移门禁回归。

纪律与其余门禁一致: 不 mock 掉被测面; 用临时副本做变异, 证明「删索引项 /
造失效链接 / 改清单」都会判红, 而不是门禁自己空转报绿。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_doc_inventory.py"


def run(*args: str, cwd: Path = ROOT):
    # 变异测试跑在临时副本里: 必须用副本自己的脚本, 否则 ROOT 仍指向主仓,
    # 变异根本没被读到 (门禁会空转报绿)。
    script = SCRIPT if cwd == ROOT else cwd / "scripts" / "check_doc_inventory.py"
    return subprocess.run([sys.executable, str(script), *args], cwd=str(cwd),
                          capture_output=True, text=True, timeout=120)


def test_inventory_gate_is_green():
    r = run("--check")
    assert r.returncode == 0, r.stdout
    assert "零漂移" in r.stdout
    j = json.loads(run("--json").stdout)
    assert j["ok"] is True
    assert j["total_docs"] >= 150
    assert j["docs_md"] >= 70
    assert j["index_links"] >= 90
    assert not (j["index_missing"] or j["index_broken"]
                or j["locale_missing"] or j["root_entry_missing"]
                or j["inventory_drift"])


def test_inventory_lists_every_real_doc():
    """清单逐份列出全仓叙述性文档（不含技能资源数据）。"""
    body = (ROOT / "docs" / "DOC_INVENTORY.md").read_text(encoding="utf-8")
    sys.path.insert(0, str(ROOT))
    import scripts.check_doc_inventory as ci  # noqa: E402
    for f in ci.expected_files():
        assert f"`{f}`" in body, f
    assert "请勿手改" in body and "零漂移自检" in body


def test_docs_index_covers_all_docs_markdown():
    """docs/README.md 必须引用 docs/ 下每份 .md（含归档与生成物）。"""
    sys.path.insert(0, str(ROOT))
    import scripts.check_doc_inventory as ci  # noqa: E402
    idx = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    targets = ci.index_targets(idx)
    docs_md = [f for f in ci.expected_files() if f.startswith("docs/")
               and f.endswith(".md") and f != "docs/README.md"]
    assert all(f in targets for f in docs_md), [f for f in docs_md if f not in targets]
    assert all((ROOT / t).exists() for t in targets)


def test_ten_locales_and_root_entries_listed():
    idx = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    sys.path.insert(0, str(ROOT))
    import scripts.check_doc_inventory as ci  # noqa: E402
    for name in ci.LOCALE_READMES:
        assert name in idx, name
    for name in ci.ROOT_ENTRY_DOCS:
        assert name in idx, name


def test_public_posture_anchor_survives_lively_readmes():
    """生动性段落不得破坏十语种锚点与真值字面量。"""
    anchor = "<!-- public-posture:network-default -->"
    sys.path.insert(0, str(ROOT))
    import scripts.check_doc_inventory as ci  # noqa: E402
    for name in ci.LOCALE_READMES:
        t = (ROOT / name).read_text(encoding="utf-8")
        assert anchor in t, name
        assert "deny_network_by_default=true" in t.split(anchor, 1)[1][:600], name
        assert "allowed by default" not in t, name


def test_lively_section_exists_in_all_ten_locales():
    """十语种都有本地化的开场短章（不是干瘪骨架）。"""
    heads = {
        "README.md": "## What it feels like",
        "README_zh-CN.md": "## 这一版的手感",
        "README_zh-GAT.md": "## 這一版的手感",
        "README_ja.md": "## この版の手触り",
        "README_ko.md": "## 이 버전의 촉감",
        "README_de.md": "## Wie sich diese Version anfühlt",
        "README_es.md": "## Cómo se siente esta versión",
        "README_fr.md": "## Ce que cette version a dans le ventre",
        "README_pt-BR.md": "## Como esta versão se sente",
        "README_ru.md": "## Как ощущается эта версия",
    }
    for name, head in heads.items():
        t = (ROOT / name).read_text(encoding="utf-8")
        assert head in t, name
        # 短章必须落在首个内容章节之前, 且指向真实可跑的入口
        assert "tuan hexagon" in t and "tuan doctor --compact" in t, name
        assert "/undo" in t, name


def _copy_tree(tmp: Path) -> Path:
    """最小可用副本: 只搬门禁要读的目录/文件, 不复制几十万行源码。"""
    dst = tmp / "repo"
    (dst / "scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "scripts" / "check_doc_inventory.py", dst / "scripts")
    shutil.copytree(ROOT / "docs", dst / "docs")
    sys.path.insert(0, str(ROOT))
    import scripts.check_doc_inventory as ci  # noqa: E402
    names = set(ci.LOCALE_READMES) | set(ci.ROOT_ENTRY_DOCS) | {
        "SECURITY.md", "pyproject.toml"}
    for name in sorted(names):
        if (ROOT / name).exists():
            shutil.copy2(ROOT / name, dst / name)
    gh = ROOT / ".github" / "SECURITY.md"
    if gh.exists():
        (dst / ".github").mkdir(exist_ok=True)
        shutil.copy2(gh, dst / ".github" / "SECURITY.md")
    return dst


def test_mutation_missing_index_entry_turns_gate_red():
    with tempfile.TemporaryDirectory() as td:
        dst = _copy_tree(Path(td))
        idx = dst / "docs" / "README.md"
        s = idx.read_text(encoding="utf-8").replace(
            "[threat_model.md](threat_model.md)", "~removed~", 1)
        idx.write_text(s, encoding="utf-8")
        r = run("--check", cwd=dst)
        assert r.returncode == 1
        assert "docs/threat_model.md" in r.stdout


def test_mutation_broken_index_link_turns_gate_red():
    with tempfile.TemporaryDirectory() as td:
        dst = _copy_tree(Path(td))
        idx = dst / "docs" / "README.md"
        idx.write_text(idx.read_text(encoding="utf-8").replace(
            "[FAST-IO.md](FAST-IO.md)", "[FAST-IO.md](not-here.md)", 1), encoding="utf-8")
        r = run("--check", cwd=dst)
        assert r.returncode == 1
        assert "docs/not-here.md" in r.stdout


def test_mutation_inventory_drift_turns_gate_red():
    with tempfile.TemporaryDirectory() as td:
        dst = _copy_tree(Path(td))
        inv = dst / "docs" / "DOC_INVENTORY.md"
        inv.write_text(inv.read_text(encoding="utf-8").replace(
            "`docs/threat_model.md`", "`docs/REMOVED.md`", 1), encoding="utf-8")
        r = run("--check", cwd=dst)
        assert r.returncode == 1
        assert "清单漂移" in r.stdout


def test_emit_repairs_and_check_passes():
    """--emit 能把漂移修复成自洽清单（一次成，不需要跑两遍）。"""
    with tempfile.TemporaryDirectory() as td:
        dst = _copy_tree(Path(td))
        (dst / "docs" / "DOC_INVENTORY.md").unlink()
        assert run("--check", cwd=dst).returncode == 1
        assert run("--emit", cwd=dst).returncode == 0
        assert run("--check", cwd=dst).returncode == 0


def test_day1_and_ci_wiring():
    assert "docs" in (ROOT / "scripts" / "day1_verify.py").read_text(encoding="utf-8")
    assert "check_doc_inventory.py --check" in (
        ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
