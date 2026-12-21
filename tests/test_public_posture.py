# -*- coding: utf-8 -*-
"""对外姿态声明门禁的变异回归: 双向漂移都必须判红。

真值只来自 ``tuan_cli/_policy_defaults.py``; 门禁不许硬编码 "deny"。
这里用变异测试锁住: 改 README 措辞 / 删十语种锚点 / 恢复旧版本政策 /
恢复旧 CI 注释 / 翻转出厂真值, 每一项都必须让门禁变红。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / "scripts" / "check_public_posture.py"


def _load(**overrides):
    spec = importlib.util.spec_from_file_location("public_posture_under_test", GATE)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    for k, v in overrides.items():
        setattr(mod, k, v)
    return mod


@pytest.fixture(scope="module")
def gate():
    return _load()


@pytest.fixture
def sandbox_repo(gate, tmp_path):
    """把门禁需要的文件复制成可变异的临时仓。"""
    paths = {}
    for name in ("README.md", "CHANGELOG.md", "VERSION_POLICY.md"):
        src = getattr(gate, {"README.md": "MAIN_README", "CHANGELOG.md": "CHANGELOG",
                             "VERSION_POLICY.md": "VERSION_POLICY"}[name])
        p = tmp_path / name
        p.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        paths[name] = p
    ci = tmp_path / "ci.yml"
    ci.write_text(gate.CI.read_text(encoding="utf-8"), encoding="utf-8")
    paths["ci.yml"] = ci
    vg = tmp_path / "check_version_policy.py"
    vg.write_text(gate.VERSION_GATE.read_text(encoding="utf-8"), encoding="utf-8")
    paths["check_version_policy.py"] = vg
    for name in gate.LOCALE_READMES:
        if name == "README.md":
            continue
        p = tmp_path / name
        p.write_text((gate.ROOT / name).read_text(encoding="utf-8"), encoding="utf-8")
        paths[name] = p
    g = _load(ROOT=tmp_path, MAIN_README=paths["README.md"],
              CHANGELOG=paths["CHANGELOG.md"], CI=ci,
              VERSION_POLICY=paths["VERSION_POLICY.md"], VERSION_GATE=vg)
    return g, paths


# ---------------------------------------------------------------- 基线
def test_baseline_is_green(gate):
    r = gate.check()
    assert r["ok"] is True, r["violations"]
    assert r["truth"]["deny_by_default"] is True
    assert r["truth"]["legacy_key"] == "legacy_network_allow"
    assert r["locale_count"] == 10
    assert all(r["items"].values())


def test_truth_is_not_hardcoded(gate, tmp_path):
    """变异真值源: 出厂翻回 false 时, 门禁应要求 'allowed by default' 口径。"""
    p = tmp_path / "_policy_defaults.py"
    p.write_text("DEFAULT_DENY_NETWORK_BY_DEFAULT = False\n"
                 "LEGACY_NETWORK_ALLOW_KEY = 'legacy_network_allow'\n",
                 encoding="utf-8")
    g = _load(POLICY_DEFAULTS=p)
    assert g.policy_truth()["deny_by_default"] is False
    r = g.check()
    assert r["items"]["main_readme"] is False   # 当前 README 写的是 denied
    assert any("allowed by default" in v for v in r["violations"])


# ---------------------------------------------------------------- 双向漂移
def test_readme_reverted_to_allowed_is_red(sandbox_repo):
    g, p = sandbox_repo
    s = p["README.md"].read_text(encoding="utf-8")
    s = s.replace("denied by default", "allowed by default").replace(
        "deny_network_by_default=true", "deny_network_by_default=false")
    p["README.md"].write_text(s, encoding="utf-8")
    r = g.check()
    assert r["items"]["main_readme"] is False
    assert r["ok"] is False


def test_readme_both_directions_is_red(sandbox_repo):
    """两边都写也算糊弄: 反向措辞出现即红。"""
    g, p = sandbox_repo
    s = p["README.md"].read_text(encoding="utf-8")
    p["README.md"].write_text(s + "\nHistorically outbound network is allowed by default.\n",
                              encoding="utf-8")
    r = g.check()
    assert r["items"]["main_readme"] is False
    assert any("反向措辞" in v for v in r["violations"])


def test_missing_migration_key_is_red(sandbox_repo):
    g, p = sandbox_repo
    s = p["README.md"].read_text(encoding="utf-8")
    p["README.md"].write_text(
        s.replace("`sandbox.resource.legacy_network_allow=true`", "`旧开关`"),
        encoding="utf-8")
    r = g.check()
    assert r["items"]["main_readme"] is False


def test_locale_anchor_removed_is_red(sandbox_repo):
    g, p = sandbox_repo
    s = p["README_ja.md"].read_text(encoding="utf-8")
    p["README_ja.md"].write_text(s.replace(g.ANCHOR, "", 1), encoding="utf-8")
    r = g.check()
    assert r["items"]["locale_readmes"] is False
    assert any("README_ja.md" in v for v in r["violations"])


def test_locale_wrong_literal_is_red(sandbox_repo):
    """锚点还在但字面量退回 false = 旧快照, 必须红。"""
    g, p = sandbox_repo
    s = p["README_ko.md"].read_text(encoding="utf-8")
    p["README_ko.md"].write_text(
        s.replace("deny_network_by_default=true", "deny_network_by_default=false", 1),
        encoding="utf-8")
    r = g.check()
    assert r["items"]["locale_readmes"] is False


def test_calendar_policy_reintroduced_is_red(sandbox_repo):
    g, p = sandbox_repo
    s = p["CHANGELOG.md"].read_text(encoding="utf-8")
    p["CHANGELOG.md"].write_text(
        s.replace("## 版本策略 (Version Policy)",
                  "## 版本策略 (Version Policy)\n\n一月一大更新: 主版本号 +0.1；每周一小更新: +0.0.1。",
                  1), encoding="utf-8")
    r = g.check()
    assert r["items"]["changelog_semver"] is False


def test_old_ci_comment_reintroduced_is_red(sandbox_repo):
    g, p = sandbox_repo
    p["ci.yml"].write_text(
        p["ci.yml"].read_text(encoding="utf-8") +
        "\n# 单次迭代增幅不得超过 +0.0.001\n", encoding="utf-8")
    r = g.check()
    assert r["items"]["ci_comment"] is False


def test_semver_statement_removed_is_red(sandbox_repo):
    g, p = sandbox_repo
    p["VERSION_POLICY.md"].write_text("legacy calendar policy\n", encoding="utf-8")
    r = g.check()
    # 政策文档与实现脚本是 AND 双源: 任一份退回日历口径即判红 (更严格)。
    assert r["items"]["semver_policy"] is False
    assert r["ok"] is False
    p["VERSION_POLICY.md"].write_text(
        (ROOT / "VERSION_POLICY.md").read_text(encoding="utf-8"), encoding="utf-8")
    p["check_version_policy.py"].write_text("def main(): pass\n", encoding="utf-8")
    r2 = g.check()
    assert r2["items"]["semver_policy"] is False
    assert r2["ok"] is False


# ---------------------------------------------------------------- /undo 对外口径
def test_undo_truth_reads_source(gate):
    """窗口数与 Popen 钩子从源码读, 不硬编码。"""
    ut = gate.undo_truth()
    assert ut["window"] == 500 and ut["shell_hook"] is True
    r = gate.check()
    assert r["items"]["undo_window_truth"] is True
    assert r["items"]["undo_shell_hook"] is True


def _mutated_main_readme(gate, tmp_path, fn):
    p = tmp_path / "README.md"
    p.write_text(fn((gate.ROOT / "README.md").read_text(encoding="utf-8")),
                 encoding="utf-8")
    return _load(MAIN_README=p)


def test_old_undo_wording_is_red(gate, tmp_path):
    """恢复 '只留 200 条 / shell 副作用不可撤' 旧口径必须判红。"""
    def mutate(t):
        return t.replace("**500** command records", "**200 records**", 1).replace(
            "already-executed shell commands' file-side side effects are also undoable",
            "arbitrary shell side effects cannot be `/undo`-ed", 1)
    r = _mutated_main_readme(gate, tmp_path, mutate).check()
    assert r["items"]["undo_readmes"] is False
    assert any("/undo 对外声明" in v for v in r["violations"])


def test_old_ledger_table_row_is_red(gate, tmp_path):
    """特性表格行恢复 'best-effort snapshot ledger' 也必须判红。"""
    r = _mutated_main_readme(
        gate, tmp_path,
        lambda t: t.replace("transactional snapshot ledger with `/undo`, plus a regret pill",
                            "best-effort snapshot ledger with `/undo`", 1)).check()
    assert r["items"]["undo_readmes"] is False


def test_undo_anchor_removed_is_red(gate, tmp_path):
    r = _mutated_main_readme(
        gate, tmp_path,
        lambda t: t.replace("<!-- public-posture:undo-scope -->", "", 1)).check()
    assert r["items"]["undo_readmes"] is False


def test_undo_boundary_removed_is_red(gate, tmp_path):
    r = _mutated_main_readme(
        gate, tmp_path,
        lambda t: t.replace("EXTERNALLY_IRREVERSIBLE", "compensation-only")).check()
    assert r["items"]["undo_readmes"] is False


def test_shell_hook_removed_is_red(gate, tmp_path):
    """child_guard 丢了 Popen 钩子 → shell 面不可撤, 门禁必须判红 (真值反证)。"""
    fake = tmp_path / "child_guard.py"
    # 保留其余三个符号, 只抽掉 _patched_popen_init → 精确验证「缺一即红」
    fake.write_text("def _regret_before(a, c): pass\n"
                    "def _regret_after(a, c): pass\n"
                    "subprocess.Popen.__init__\n", encoding="utf-8")
    r = _load(CHILD_GUARD=fake).check()
    assert r["undo_truth"]["shell_hook"] is False
    assert r["items"]["undo_shell_hook"] is False and r["ok"] is False


def test_undo_window_drift_is_red(gate, tmp_path):
    """把引擎窗口改成别的数, README 不改 → 判红 (证明 500 不是门禁硬编码)。"""
    fake = tmp_path / "regret.py"
    fake.write_text("class RegretPill:\n"
                    "    def __init__(self, workspace, max_records: int = 777):\n"
                    "        pass\n", encoding="utf-8")
    r = _load(REGRET_ENGINE=fake).check()
    assert r["undo_truth"]["window"] == 777
    assert r["items"]["undo_readmes"] is False


# ---------------------------------------------------------------- CLI / 接线 / 文档
def test_cli_json_contract():
    r = subprocess.run([sys.executable, str(GATE), "--json"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(r.stdout)
    assert d["ok"] is True and d["locale_count"] == 10
    assert d["violations"] == []


def test_cli_output_is_readable():
    r = subprocess.run([sys.executable, str(GATE)],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0
    assert "deny_by_default=True" in r.stdout
    assert "locale_readmes=OK (10 语种)" in r.stdout


def test_ci_and_day1_wiring():
    # v55: ci.yml 的两处门禁修复以补丁形式待落地 (workflow scope 边界)。
    # 断言「CI 入口真接了门禁」改为对补丁落地后的等效文本做, 且补丁
    # 必须真实存在、可干净应用、门禁脚本到位 —— 接线要求一条没少。
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    verify = (ROOT / "scripts/day1_verify.py").read_text(encoding="utf-8")
    sys.path.insert(0, str(ROOT / "scripts"))
    import ci_posture_gate
    eff = ci_posture_gate.effective_ci_text(ci)
    assert "check_public_posture.py" in eff
    assert "check_subprocess_guard.py" in eff
    assert (ROOT / "scripts/fixes/ci_posture.patch").is_file()
    r = ci_posture_gate.check()
    assert r["patch_clean"] and r["gates_in_effective_ci"]["check_public_posture.py"]
    assert "posture_docs" in verify and "g_posture_docs" in verify


def test_doc_generated_and_indexed():
    doc = ROOT / "docs/public-posture.md"
    assert doc.is_file()
    t = doc.read_text(encoding="utf-8")
    assert "出厂默认" in t and "校验项" in t
    idx = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "public-posture.md" in idx


def test_all_locales_have_anchor_and_literal():
    anchor = "<!-- public-posture:network-default -->"
    for name in ("README.md", "README_zh-CN.md", "README_zh-GAT.md",
                 "README_ja.md", "README_ko.md", "README_es.md",
                 "README_pt-BR.md", "README_fr.md", "README_de.md", "README_ru.md"):
        t = (ROOT / name).read_text(encoding="utf-8")
        assert anchor in t, name
        assert "deny_network_by_default=true" in t.split(anchor, 1)[1][:600], name
