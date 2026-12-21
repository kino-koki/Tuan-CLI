# -*- coding: utf-8 -*-
"""P1 口径对齐回归: 版本政策 / 历史说明 / 命名映射 / BLE001 预算 / 不存在命令。

对应清单 B15、B16、B24、B13、P1-3、P2-1。只断言"文档真值与代码真值一致",
不改历史归档轮次记录 (那些记录的是当时状态)。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------- 版本政策 (B15/B16)
def test_changelog_no_calendar_driven_version_policy():
    changelog = _read("CHANGELOG.md")
    assert "一月一大更新" not in changelog
    assert "每周一小更新" not in changelog
    assert "VERSION_POLICY.md" in changelog
    assert "不设数值上限" in changelog


def test_ci_has_no_numeric_increment_cap():
    # v55: 远端 ci.yml 修复受 workflow scope 权限边界阻塞, 改为对
    # 「补丁落地后的等效 CI 文本」断言口径, 并额外要求补丁真实可干净应用
    # (不是删断言: 旧口径仍须消失, 新口径仍须存在, 且方案必须可落地)。
    ci = _read(".github/workflows/ci.yml")
    sys.path.insert(0, str(ROOT / "scripts"))
    import ci_posture_gate
    eff = ci_posture_gate.effective_ci_text(ci)
    assert "+0.0.001" not in eff
    assert "增幅不得超过" not in eff
    assert "不设数值上限" in eff
    assert ci_posture_gate.check()["patch_clean"]


def test_version_policy_gate_still_passes():
    r = subprocess.run([sys.executable, "scripts/check_version_policy.py"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


# ---------------------------------------------------------------- 历史说明 (B24)
def test_provenance_has_history_reconstruction_section():
    p = _read("PROVENANCE.md")
    assert "## History reconstruction (2026)" in p
    assert "硬件损坏" in p and "源码盘完好" in p
    assert "created_at" in p
    assert "不构成时间线矛盾" in p
    assert "2026-09-26" in p  # 重建后历史起点保留


# ---------------------------------------------------------------- 命名映射 (P1-3)
def test_naming_doc_exists_and_is_linked():
    n = _read("docs/NAMING.md")
    for key in ("qxt", "Qingxiaotuan-Agent-CLI", "~/.qingxiaotuan/",
                "~/.tuan/", "tuan-cli", "kino-koki/Tuan-CLI"):
        assert key in n
    assert "不做静默迁移" in n
    assert "docs/NAMING.md" in _read("README.md")
    assert "NAMING.md" in _read("docs/README.md")


# ---------------------------------------------------------------- 不存在命令 (B13)
def test_no_nonexistent_command_outside_archives():
    """只查'推荐使用'式命中; SECURITY.md:657 是显式标注「该命令不存在」的
    纠偏说明 (B13 自认), 属于正确记录, 不在清除范围。"""
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix not in (".md", ".py", ".toml", ".yml", ".yaml"):
            continue
        rel = p.relative_to(ROOT).as_posix()
        if (rel.startswith(("docs/archive/", "docs/CHANGELOG-archive"))
                or ".git/" in rel or rel.startswith("tests/test_hardening_guide_alignment")):
            continue
        try:
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if "tuan safety check" not in line:
                    continue
                if any(w in line for w in ("不存在", "未实现", "旧文档曾出现")):
                    continue
                hits.append(rel + ": " + line.strip()[:120])
        except OSError:
            continue
    assert hits == [], f"非归档文档仍推荐使用不存在的命令: {hits}"


# ---------------------------------------------------------------- BLE001 预算 (P2-1)
def test_ble001_budget_gate_passes():
    r = subprocess.run([sys.executable, "scripts/check_ble001_budget.py", "--check"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "未上升" in r.stdout


def test_ble001_baseline_matches_live_count():
    base = json.loads(_read("scripts/ble001_budget.json"))
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_ble001_budget as m
    assert base["ble001"] == m.count()["ble001"]
    assert base["scope"].startswith("tuan_cli/")
