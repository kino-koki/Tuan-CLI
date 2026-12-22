# -*- coding: utf-8 -*-
"""CI 终态 (v59) 回归: final 版落地 / action 版本 / 安全口径 / 发布可验证性。

历史背景: 早期凭据缺 ``workflow`` scope, ``ci.yml`` 的修复只能以
``scripts/fixes/`` 下的补丁形式「待应用」; 本项目长期靠补丁等效门禁维持真值。
v59 带 workflow scope 的凭据把 final 版推上 main 后, 这些测试锁住「不再回退」:
workflow 与 final 逐字一致、门禁报终态、action 版本跟住 dependabot、
安全文档的出厂默认值与单一真源同向、发布资产具备可复核的证明材料。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _gate(name):
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    import importlib
    return importlib.import_module(name)


# ---------------------------------------------------------------- final 已落地
def test_workflows_match_final_byte_for_byte():
    for wf, final in ((".github/workflows/ci.yml", "scripts/fixes/ci-final.yml"),
                      (".github/workflows/security-ci.yml",
                       "scripts/fixes/security-ci-final.yml")):
        assert _read(wf) == _read(final), wf


def test_ci_posture_gate_reports_final_state():
    g = _gate("ci_posture_gate")
    r = g.check()
    assert r["ok"] is True, r["violations"]
    assert r["state"] == "final_applied"
    assert r["remote_apply_required"] is False
    assert r["patch_clean"] and r["final_matches_patch"]
    assert r["effective_ci_ok"] and all(r["gates_in_effective_ci"].values())


def test_effective_ci_text_is_idempotent_on_final():
    """已落地文本不该再被当作补丁基线去解析 (否则必抛上下文漂移)。"""
    g = _gate("ci_posture_gate")
    cur = _read(".github/workflows/ci.yml")
    assert g.effective_ci_text(cur) == cur
    assert g.equivalent_ok(cur)


def test_ci_redlines_patches_in_terminal_state():
    g = _gate("check_ci_redlines")
    ok, items = g.check_patches()
    assert ok, items
    assert all(v["state"] == "final_applied" and v["final_matches_workflow"]
               and v["archived_patch_present"] for v in items.values()), items


def test_ci_final_gates_and_windows_basetemp():
    g = _gate("check_ci_redlines")
    ok, detail = g.check_final_ci_gates()
    assert ok, detail
    ci = _read(".github/workflows/ci.yml")
    for gate in ("check_public_posture.py", "check_subprocess_guard.py",
                 "check_whole_process_sandbox.py", "check_regret.py",
                 "check_hexagon.py --check", "check_video_workbench.py --check",
                 "check_doc_inventory.py --check", "mypy_gate.py --check"):
        assert gate in ci
    assert "--basetemp=\"$RUNNER_TEMP/pytest\"" in ci
    assert "+0.0.001" not in ci


# ---------------------------------------------------------------- dependabot 建议已吸收
def test_workflow_actions_not_stale():
    """三个 open dependabot 项 (setup-python 5→7 / upload 4→7 / download 4→8)。"""
    rels = (".github/workflows/ci.yml", ".github/workflows/security-ci.yml",
            ".github/workflows/publish.yml", "scripts/fixes/ci-final.yml",
            "scripts/fixes/security-ci-final.yml")
    for rel in rels:
        t = _read(rel)
        assert "actions/setup-python@v5" not in t, rel
        assert "actions/upload-artifact@v4" not in t, rel
        assert "actions/download-artifact@v4" not in t, rel
    assert "actions/setup-python@v7" in _read(".github/workflows/ci.yml")
    assert "actions/download-artifact@v8" in _read(".github/workflows/publish.yml")


# ---------------------------------------------------------------- 出厂默认值口径
def test_policy_truth_is_deny_by_default():
    t = _read("tuan_cli/_policy_defaults.py")
    assert "DEFAULT_DENY_NETWORK_BY_DEFAULT: bool = True" in t
    assert "LEGACY_NETWORK_ALLOW_KEY" in t


def test_security_docs_do_not_claim_default_allow():
    zh = _read("SECURITY.md")
    policy = _read(".github/SECURITY.md")
    assert "出网默认拒绝" in zh and "deny_network_by_default=true" in zh
    assert "出厂为 `true`" in policy and "默认**拒绝出网**" in policy
    for name, t in (("SECURITY.md", zh), (".github/SECURITY.md", policy)):
        assert "默认允许出网" not in t, name
        assert "出厂为 `false`" not in t, name
        assert "legacy_network_allow" in t, name


def test_security_en_current_sections_are_deny_by_default():
    """只校验现行架构段; 历史轮次记录里的 'remains false' 是时点陈述, 不改。"""
    lines = _read("SECURITY_EN.md").splitlines()
    assert "factory **true**" in lines[53]
    assert "The switch is ON by default" in lines[89]


# ---------------------------------------------------------------- 发布资产可验证
def test_release_has_checksums_and_attestation():
    p = _read(".github/workflows/publish.yml")
    assert "id-token: write" in p
    assert "actions/attest-build-provenance@" in p
    assert "subject-path: 'dist/*'" in p
    assert "sha256sum * > ../SHA256SUMS.txt" in p
    assert "name: checksums" in p
    assert "checksums/SHA256SUMS.txt" in p
    # 摘要文件不能落进 dist/, 否则 pypi job 会把非分发文件一起上传
    assert "sha256sum * > SHA256SUMS.txt" not in p


def test_disclosure_no_longer_claims_unsigned_only():
    t = _read(".github/SECURITY.md")
    assert "build provenance attestation" in t
    assert "gh attestation verify" in t
    assert "无签名 / 无 sigstore" not in t
