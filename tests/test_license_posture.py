# -*- coding: utf-8 -*-
"""v57: MITNC-1.0 换证门禁的变异回归 (每项都必须能判红)。"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from scripts.check_license_posture import CANONICAL_SHA256, SPDX_ID, evaluate

ROOT = Path(__file__).resolve().parent.parent
COPY = (
    "LICENSE", "pyproject.toml", "sbom.spdx.json", "README.md", "NOTICE",
    "THIRD_PARTY_LICENSES/README.md", "THIRD_PARTY_LICENSES/Kimi-Code-LICENSE.txt",
)


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    for rel in COPY:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)
    for p in ROOT.glob("README_*.md"):
        shutil.copy2(p, tmp_path / p.name)
    return tmp_path


def _mutate(root: Path, rel: str, old: str, new: str) -> None:
    p = root / rel
    s = p.read_text(encoding="utf-8")
    assert old in s, f"变异锚点不存在: {rel} {old!r}"
    p.write_text(s.replace(old, new, 1), encoding="utf-8")


def test_baseline_is_green(sandbox: Path) -> None:
    r = evaluate(sandbox)
    assert r["ok"] and not r["violations"], r
    assert r["spdx"] == SPDX_ID


def test_license_body_edit_is_red(sandbox: Path) -> None:
    """正文改一个字 (删掉 Excluded Party 核心定义) 必须判红。"""
    _mutate(sandbox, "LICENSE", '"Excluded Party" means:', '"Friendly Party" means:')
    r = evaluate(sandbox)
    assert not r["ok"] and not r["checks"]["license_text_canonical"]
    assert r["license_sha256_normalized"] != CANONICAL_SHA256


def test_copyright_line_change_is_allowed(sandbox: Path) -> None:
    """版权人是唯一允许的差异: 换版权行不判红。"""
    _mutate(sandbox, "LICENSE", "Copyright (c) 2026 kino-koki",
            "Copyright (c) 2026 another-holder")
    assert evaluate(sandbox)["checks"]["license_text_canonical"]


def test_pyproject_revert_to_mit_is_red(sandbox: Path) -> None:
    _mutate(sandbox, "pyproject.toml", f'license = "{SPDX_ID}"', 'license = "MIT"')
    r = evaluate(sandbox)
    assert not r["ok"]
    assert not r["checks"]["pyproject_pep639"]
    assert not r["checks"]["no_plain_mit_project_license"]


def test_sbom_drift_is_red(sandbox: Path) -> None:
    p = sandbox / "sbom.spdx.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    for pkg in d["packages"]:
        if pkg.get("name") == "tuan_cli":
            pkg["licenseConcluded"] = "MIT"
    p.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    r = evaluate(sandbox)
    assert not r["ok"] and not r["checks"]["sbom_license_concluded"]


def test_locale_header_drift_is_red(sandbox: Path) -> None:
    _mutate(sandbox, "README_ja.md", "· MITNC-1.0 ·", "· MIT ·")
    r = evaluate(sandbox)
    assert not r["ok"] and not r["checks"]["locale_readme_headers"]


def test_main_readme_revert_is_red(sandbox: Path) -> None:
    _mutate(sandbox, "README.md", "· MITNC-1.0 ·", "· MIT ·")
    r = evaluate(sandbox)
    assert not r["ok"] and not r["checks"]["main_readme_statement"]


def test_third_party_mit_must_stay_mit(sandbox: Path) -> None:
    """把第三方声明一起改成 MITNC 属于歪曲上游权利, 必须判红。"""
    _mutate(sandbox, "NOTICE", "License:  MIT", "License:  MITNC-1.0")
    r = evaluate(sandbox)
    assert not r["ok"] and not r["checks"]["third_party_declarations_intact"]


def test_real_repo_is_green() -> None:
    r = evaluate()
    assert r["ok"], r["violations"]
    assert r["checks"]["third_party_declarations_intact"]
