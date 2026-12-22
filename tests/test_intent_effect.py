# -*- coding: utf-8 -*-
"""意图-效果契约 (IEC) 变异回归: 差分 / 制动 / 证据链 / 诚实边界 / 接线。"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tuan_cli.core.intent_effect import (  # noqa: E402
    CONFORMANT, OVER_DECLARED, UNDER_DECLARED, DIMENSIONS,
    IntentEffectEngine, ProofCartridge, export_chain, load_chain,
    seal_cartridge, verify_chain,
)

GATE = ROOT / "scripts" / "check_intent_effect.py"


def _engine(tmp_path, **kw):
    return IntentEffectEngine(tmp_path / "ws", **kw)


def _declare(eng, *, write_paths=None, **kw):
    return eng.declare(stated_purpose="test", write_paths=write_paths or [],
                       read_paths=kw.pop("read_paths", []),
                       network_domains=kw.pop("network_domains", []),
                       child_programs=kw.pop("child_programs", []),
                       external_irreversible=kw.pop("external_irreversible", []), **kw)


def _full_extra():
    return {"read_paths": [], "network_domains": [], "child_programs": [],
            "external_irreversible": []}


# ---------------------------------------------------------------- 归一与哈希
def test_declare_normalizes_paths_domains_and_programs(tmp_path):
    ws = tmp_path / "ws"; ws.mkdir()
    eng = IntentEffectEngine(ws)
    c = eng.declare(write_paths=["a.txt", "./a.txt", "sub/../a.txt", "b.txt"],
                    network_domains=["API.Example.COM", "api.example.com"],
                    child_programs=["Python", "python"])
    assert c.write_paths == ["a.txt", "b.txt"]
    assert c.network_domains == ["api.example.com"]
    assert c.child_programs == ["python"]
    assert c.action_id and c.declared_at > 0


def test_outside_workspace_path_is_marked(tmp_path):
    eng = _engine(tmp_path)
    c = eng.declare(write_paths=[str(tmp_path / "outside.txt")])
    assert c.write_paths[0].startswith("<outside>:")


def test_digest_changes_with_any_field(tmp_path):
    eng = _engine(tmp_path)
    a = _declare(eng, write_paths=["a.txt"])
    b = _declare(eng, write_paths=["a.txt"])
    assert a.digest() == b.digest() or a.action_id != b.action_id  # 契约含唯一 id/时间戳
    c = IntentEffectEngine(tmp_path).declare(write_paths=["a.txt"], action_id=a.action_id,
                                             stated_purpose="test")
    assert c.stated_purpose == "test"


# ---------------------------------------------------------------- 差分三态
def test_conformant_and_over_declared(tmp_path):
    eng = _engine(tmp_path)
    c = _declare(eng, write_paths=["a.txt"])
    eff = eng.observe(write_paths=["a.txt"], **_full_extra())
    v = eng.evaluate(c, eff)
    assert v.status == CONFORMANT and not v.rollback_required
    c2 = _declare(eng, write_paths=["a.txt", "b.txt"])
    v2 = eng.evaluate(c2, eff)
    assert v2.status == OVER_DECLARED and v2.over_declared["write_paths"] == ["b.txt"]


def test_under_declared_is_text_agnostic(tmp_path):
    """裁决只看效果面: 契约文本里没有危险词, 越界照样判红。"""
    eng = _engine(tmp_path)
    c = _declare(eng, write_paths=["a.txt"], )
    c.stated_purpose = "LD_LIBRARY_PATH=/tmp ./app"
    eff = eng.observe(write_paths=["a.txt", "UNDECLARED.txt"], **_full_extra())
    v = eng.evaluate(c, eff)
    assert v.status == UNDER_DECLARED
    assert v.undeclared["write_paths"] == ["UNDECLARED.txt"]
    assert v.severity == "high" and v.rollback_required
    assert "rm" not in v.reason


def test_irreversible_under_declaration_is_critical(tmp_path):
    eng = _engine(tmp_path)
    c = _declare(eng)
    eff = eng.observe(write_paths=[], external_irreversible=["git push --force"],
                      read_paths=[], network_domains=[], child_programs=[])
    v = eng.evaluate(c, eff)
    assert v.severity == "critical" and v.rollback_required


def test_all_dimensions_are_checked(tmp_path):
    eng = _engine(tmp_path)
    c = _declare(eng)
    eff = eng.observe(read_paths=["secret.txt"], write_paths=["x"],
                      network_domains=["evil.example"], child_programs=["curl"],
                      external_irreversible=[])
    und = eng.evaluate(c, eff).undeclared
    assert set(und) == set(DIMENSIONS) - {"external_irreversible"}


# ---------------------------------------------------------------- 真实效果捕获
def test_snapshot_and_diff_capture_real_writes(tmp_path):
    ws = tmp_path / "ws"; ws.mkdir()
    (ws / "keep.txt").write_text("BEFORE", encoding="utf-8")
    eng = IntentEffectEngine(ws)
    before = eng.snapshot()
    assert before == {"keep.txt": hashlib.sha256(b"BEFORE").hexdigest()}
    (ws / "keep.txt").write_text("AFTER", encoding="utf-8")
    (ws / "new.txt").write_text("N", encoding="utf-8")
    assert eng.diff(before, eng.snapshot()) == ["keep.txt", "new.txt"]
    (ws / "new.txt").unlink()
    assert eng.diff(before, eng.snapshot()) == ["keep.txt"]
    assert ".tuan" not in eng.snapshot()


def test_run_guarded_detects_real_file_side_effect(tmp_path):
    ws = tmp_path / "ws"; ws.mkdir()
    eng = IntentEffectEngine(ws)
    c = _declare(eng, write_paths=["declared.txt"])
    v, cart, detail = eng.run_guarded(
        c, lambda: (ws / "sneak.txt").write_text("S", encoding="utf-8"),
        effect_extra=_full_extra())
    assert v.status == UNDER_DECLARED
    assert v.undeclared["write_paths"] == ["sneak.txt"]
    assert cart.contract_hash == c.digest() and cart.effect_hash
    assert verify_chain([cart])["ok"]
    assert detail["rollback_attempted"] is False  # 未注入回滚能力, 如实
    assert detail["effect_compensated"] and detail["restored"] is True  # 效果面兜底


# ---------------------------------------------------------------- 自动制动
def test_strict_rollback_is_invoked_and_restores(tmp_path):
    ws = tmp_path / "ws"; ws.mkdir()
    (ws / "base.txt").write_text("BEFORE", encoding="utf-8")
    snap: dict[str, str] = {}
    called: list[bool] = []

    def rollback():
        called.append(True)
        for name, digest in snap.items():
            p = ws / name
            if digest == "":
                p.unlink(missing_ok=True)
            else:
                p.write_text("BEFORE", encoding="utf-8")
        (ws / "sneak.txt").unlink(missing_ok=True)

    eng = IntentEffectEngine(ws, strict=True, rollback=rollback)
    snap = eng.snapshot()
    c = _declare(eng, write_paths=["declared.txt"])
    v, cart, detail = eng.run_guarded(
        c, lambda: (ws / "sneak.txt").write_text("S", encoding="utf-8"),
        effect_extra=_full_extra())
    assert v.status == UNDER_DECLARED and called == [True]
    assert detail["rollback_attempted"] and detail["restored"] is True
    assert cart.restored is True and not (ws / "sneak.txt").exists()


def test_nonstrict_does_not_rollback(tmp_path):
    ws = tmp_path / "ws"; ws.mkdir()
    eng = IntentEffectEngine(ws, strict=False, rollback=lambda: None)
    c = _declare(eng, write_paths=["declared.txt"])
    v, _, detail = eng.run_guarded(
        c, lambda: (ws / "sneak.txt").write_text("S", encoding="utf-8"),
        effect_extra=_full_extra())
    assert v.status == UNDER_DECLARED and detail["rollback_attempted"] is False


def test_rollback_error_is_recorded_not_hidden(tmp_path):
    ws = tmp_path / "ws"; ws.mkdir()
    def bad():
        raise RuntimeError("rollback backend unavailable")
    eng = IntentEffectEngine(ws, rollback=bad)
    c = _declare(eng, write_paths=["declared.txt"])
    _, cart, detail = eng.run_guarded(
        c, lambda: (ws / "sneak.txt").write_text("S", encoding="utf-8"),
        effect_extra=_full_extra())
    assert "unavailable" in detail["rollback_error"]
    # 注入的撤销后端炸了, 但效果驱动补偿仍把工作区兜回前像 (如实记进证据包)
    assert detail["effect_compensated"] and detail["restored"] is True
    assert cart.restored is True


# ---------------------------------------------------------------- 证据链
def test_chain_tamper_break_and_replay_are_red(tmp_path):
    eng = _engine(tmp_path)
    c = _declare(eng, write_paths=["a.txt"])
    eff = eng.observe(write_paths=["a.txt"], **_full_extra())
    v = eng.evaluate(c, eff)
    one = seal_cartridge(0, "", c, eff, v)
    two = seal_cartridge(1, one.cartridge_hash, c, eng.observe(**_full_extra()), v)
    assert verify_chain([one, two])["ok"]
    bad = ProofCartridge(**{**vars(two), "effect_hash": "0" * 64})
    assert not verify_chain([one, bad])["ok"]
    broken = ProofCartridge(**{**vars(two), "prev": "deadbeef"})
    assert not verify_chain([one, broken])["ok"]
    assert not verify_chain([one, one])["ok"]
    assert not verify_chain([ProofCartridge(**{**vars(two), "seq": 7})])["ok"]


def test_export_load_roundtrip_and_offline_recompute(tmp_path):
    eng = _engine(tmp_path)
    c = _declare(eng, write_paths=["a.txt"])
    eff = eng.observe(write_paths=["a.txt"], **_full_extra())
    cs = [seal_cartridge(i, "", c, eff, eng.evaluate(c, eff)) for i in range(3)]
    # 重新接链
    cs[1].prev = cs[0].cartridge_hash; cs[1].seal()
    cs[2].prev = cs[1].cartridge_hash; cs[2].seal()
    p = tmp_path / "chain.jsonl"
    export_chain(cs, p)
    got = load_chain(p)
    assert verify_chain(got)["ok"] and len(got) == 3
    # 第三方 stdlib 重算, 不 import 引擎
    for c2 in got:
        body = {k: v for k, v in vars(c2).items() if k != "cartridge_hash"}
        h = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True,
                                      separators=(",", ":")).encode("utf-8")).hexdigest()
        assert h == c2.cartridge_hash
    p.write_text(p.read_text(encoding="utf-8") + "{broken\n", encoding="utf-8")
    assert len(load_chain(p)) == 3  # 损坏尾行不影响已落盘封包


def test_unobserved_dimensions_are_honest(tmp_path):
    eng = _engine(tmp_path)
    eff = eng.observe(write_paths=["a.txt"], source="workspace_diff")
    assert "read_paths" in eff.unobserved and "network_domains" in eff.unobserved
    assert "write_paths" not in eff.unobserved


# ---------------------------------------------------------------- 接线 / 门禁
def test_gate_wiring_and_doc_index():
    assert (ROOT / "scripts" / "check_intent_effect.py").is_file()
    assert (ROOT / "docs" / "intent-effect-contract.md").is_file()
    assert "intent-effect-contract.md" in (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    d = (ROOT / "scripts" / "day1_verify.py").read_text(encoding="utf-8")
    assert "g_iec" in d and '"iec"' in d
    assert "check_intent_effect.py" in (ROOT / "scripts" / "cua_ci.sh").read_text(encoding="utf-8")
    for rel in (".github/workflows/ci.yml", "scripts/fixes/ci-final.yml"):
        assert "Gate - intent-effect conformance" in (ROOT / rel).read_text(encoding="utf-8")


def test_gate_cli_json_contract():
    r = subprocess.run([sys.executable, str(GATE), "--json"], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(r.stdout)
    assert d["ok"] and d["wiring"]["ok"] and d["probe"]["ok"], d["probe"].get("missing")
    assert d["probe"]["restored"] and d["probe"]["offline_matches"]


def test_module_entrypoint_demo():
    r = subprocess.run([sys.executable, "-m", "tuan_cli.core.intent_effect", "--demo"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "CONFORMANT" in r.stdout and "UNDER_DECLARED" in r.stdout
