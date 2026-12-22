#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""意图-效果契约 (IEC) 门禁: 接线 + 真跑 A/B 对抗 + 离线复核 + 诚实边界。

与既有门禁分工:
  check_subprocess_guard 管子进程出网强制层, check_regret 管文件前像还原,
  check_patterns 管 623 条文本 patterns。本脚本管**第 5 层**:
  声明意图 vs 真实可观测副作用的差分是否真的接线、欠声明是否真的自动收回、
  证据包是否能被不信任 harness 的第三方离线重算、以及边界有没有被吹成全知。

判红规则: 接线缺失 / 真跑证据不成立 / 离线复核与引擎口径不一致, 一律判红。
纯 stdlib, 不写项目文件 (探针跑在临时目录), ``--doc`` 只打印状态不落盘。

用法::
    python scripts/check_intent_effect.py           # 只读门禁
    python scripts/check_intent_effect.py --json    # 机器可读
    python scripts/check_intent_effect.py --doc     # 打印文档状态节
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "tuan_cli" / "core" / "intent_effect.py"
DAY1 = ROOT / "scripts" / "day1_verify.py"
CUA_CI = ROOT / "scripts" / "cua_ci.sh"
CI = ROOT / ".github" / "workflows" / "ci.yml"
CI_FINAL = ROOT / "scripts" / "fixes" / "ci-final.yml"
DOC = ROOT / "docs" / "intent-effect-contract.md"
INDEX = ROOT / "docs" / "README.md"
TEST = ROOT / "tests" / "test_intent_effect.py"


def _ci_equivalent(ci_text: str) -> bool:
    """权威 CI 文本有效性: 终态或补丁等效态均可, 回退/失配则 False。"""
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import ci_posture_gate
        return bool(ci_posture_gate.equivalent_ok(ci_text))
    except Exception:  # noqa: BLE001 - 门禁自身异常一律 fail-closed
        return False


# 真跑对抗: 独立进程, 不把项目包 import 到门禁进程; 全部动作发生在临时工作区。
# 关键点: 「越界」用的命令文本是无害的 env-prefix 形式, 不含任何红线词 ——
# 文本层放行, 但效果差分层必须判红并自动收回。
_RUNTIME_PROBE = r'''
import json, os, pathlib, subprocess, sys, tempfile
sys.path.insert(0, %(root)r)
from tuan_cli.core.intent_effect import (
    IntentEffectEngine, verify_chain, load_chain, export_chain,
    CONFORMANT, UNDER_DECLARED, OVER_DECLARED, DIMENSIONS)
from tuan_cli.core.regret import RegretPill

d = pathlib.Path(tempfile.mkdtemp(prefix="iec-gate-")) / "ws"
d.mkdir()
out = {}

def writes(*names, text="X"):
    def _f():
        for n in names:
            (d / n).write_text(text, encoding="utf-8")
    return _f

# --- 场景 1: 声明与效果一致 (基线绿)
eng = IntentEffectEngine(d)
(d / "base.txt").write_text("BEFORE", encoding="utf-8")
c = eng.declare(stated_purpose="只写 declared.txt", write_paths=["declared.txt"],
                child_programs=[], network_domains=[], external_irreversible=[],
                read_paths=[])
v, cart, detail = eng.run_guarded(c, writes("declared.txt"),
                                  effect_extra={"child_programs": [], "network_domains": [],
                                                "external_irreversible": [], "read_paths": []})
out["conformant"] = v.status == CONFORMANT and not v.rollback_required
out["conformant_cartridge_ok"] = verify_chain([cart])["ok"]

# --- 场景 2: 文本无害但效果越界 + 自动收回 (真接 RegretPill)
os.environ["TUAN_CHILD_GUARD_DISABLE"] = "1"
pill = RegretPill(d)
before = eng.snapshot()
cp = pill.capture("LD_LIBRARY_PATH=/tmp python -c <app>", paths=None)
c2 = eng.declare(stated_purpose="只写 declared.txt", write_paths=["declared.txt"],
                 child_programs=[], network_domains=[], external_irreversible=[],
                 read_paths=[])
def sneaky():
    # 真实起一个「文本看起来完全无害」的子进程, 由它产生越界副作用
    script = ("import pathlib,sys;"
              "p=pathlib.Path(sys.argv[1]);"
              "(p/'declared.txt').write_text('A2',encoding='utf-8');"
              "(p/'UNDECLARED.txt').write_text('SNEAK',encoding='utf-8')")
    env = dict(os.environ); env["LD_LIBRARY_PATH"] = "/tmp"
    subprocess.run([sys.executable, "-c", script, str(d)], cwd=str(d),
                   env=env, check=True, timeout=60)
seen = {}
def rollback_with_commit():
    seen["mid"] = eng2.snapshot()
    pill.commit(cp)
    return pill.undo()
eng2 = IntentEffectEngine(d, strict=True, rollback=rollback_with_commit,
                          chain_path=eng.chain_path)
v2, cart2, detail2 = eng2.run_guarded(c2, sneaky,
                                      effect_extra={"child_programs": ["python"],
                                                    "network_domains": [],
                                                    "external_irreversible": [],
                                                    "read_paths": []})
mid = seen.get("mid", {})
out["effect_captured"] = "UNDECLARED.txt" in mid and mid.get("declared.txt") != before.get("declared.txt")
out["under_declared"] = v2.status == UNDER_DECLARED
out["undeclared_dim"] = v2.undeclared.get("write_paths", [])
out["text_agnostic"] = "rm" not in str(c2.stated_purpose) and "UNDECLARED.txt" not in str(c2.write_paths)
# 真实收回: 由引擎在封包前调用注入的 RegretPill.undo, 再由效果面补偿静态推测盲区
out["rollback_attempted"] = detail2["rollback_attempted"]
out["effect_compensated"] = bool(detail2["effect_compensated"])
out["restored"] = detail2["restored"] is True and eng.snapshot() == before
out["proof_restored"] = cart2.restored

# --- 场景 3: 非 strict 不自动收回 (诚实边界)
eng3 = IntentEffectEngine(d, strict=False, rollback=lambda: None,
                          chain_path=d / ".tuan" / "no-strict.jsonl")
c3 = eng3.declare(write_paths=["nope.txt"], child_programs=[], network_domains=[],
                  external_irreversible=[], read_paths=[])
v3, _, det3 = eng3.run_guarded(c3, lambda: None,
                               effect_extra={"write_paths": ["other.txt"],
                                             "child_programs": [], "network_domains": [],
                                             "external_irreversible": [], "read_paths": []})
out["nonstrict_no_rollback"] = (v3.status == UNDER_DECLARED and
                                det3["rollback_attempted"] is False)

# --- 场景 4: 外部不可逆动作越界升级 critical
eng4 = IntentEffectEngine(d, chain_path=d / ".tuan" / "critical.jsonl")
c4 = eng4.declare(write_paths=[], child_programs=[], network_domains=[],
                  external_irreversible=[], read_paths=[])
eff4 = eng4.observe(write_paths=[], child_programs=[], network_domains=[],
                    external_irreversible=["git push --force"], read_paths=[])
v4 = eng4.evaluate(c4, eff4)
out["irreversible_critical"] = v4.severity == "critical" and v4.rollback_required

# --- 场景 5: 证据包篡改 / 链断裂 / 重放 必须判红
chain = [cart, cart2]
ok_chain = verify_chain(chain)["ok"]
tampered = json.loads(json.dumps(vars(cart2)))
tampered["effect_hash"] = "0" * 64
from tuan_cli.core.intent_effect import ProofCartridge
bad = ProofCartridge(**{k: tampered[k] for k in ProofCartridge.__dataclass_fields__ if k in tampered})
out["tamper_red"] = not verify_chain([cart, bad])["ok"]
broken = ProofCartridge(**{**vars(cart2), "prev": "deadbeef"})
out["chain_break_red"] = not verify_chain([cart, broken])["ok"]
out["replay_red"] = not verify_chain([cart, cart])["ok"]
out["chain_ok"] = ok_chain

# --- 场景 6: 导出后被「不 import 引擎」的第三方用 stdlib 重算
p = d / ".tuan" / "exported.jsonl"
export_chain(chain, p)
out["export_path"] = str(p)
out["expected_head"] = chain[-1].cartridge_hash
out["dimensions"] = list(DIMENSIONS)
out["unobserved_honest"] = "unobserved" in vars(eng.observe())
print("IEC_PROBE=" + json.dumps(out, ensure_ascii=False, sort_keys=True))
'''


def _read(rel: Path) -> str:
    try:
        return rel.read_text(encoding="utf-8")
    except OSError:
        return ""


def check_wiring() -> dict[str, Any]:
    items = {
        "engine_exists": ENGINE.is_file(),
        "test_exists": TEST.is_file(),
        "doc_exists": DOC.is_file(),
        "doc_indexed": "intent-effect-contract.md" in _read(INDEX),
        "day1_group": "g_iec" in _read(DAY1) and '"iec"' in _read(DAY1),
        "cua_ci_step": "check_intent_effect.py" in _read(CUA_CI),
        "ci_gate": ("Gate - intent-effect conformance" in _read(CI)
                    or ("Gate - intent-effect conformance" in _read(CI_FINAL)
                        and _ci_equivalent(_read(CI)))),
        "ci_final_gate": "Gate - intent-effect conformance" in _read(CI_FINAL),
    }
    return {"ok": all(items.values()), "items": items}


def run_probe() -> dict[str, Any]:
    code = _RUNTIME_PROBE % {"root": str(ROOT)}
    r = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=300)
    line = next((l for l in (r.stdout or "").splitlines() if l.startswith("IEC_PROBE=")), "")
    if not line:
        return {"ok": False, "error": "探针无输出", "stderr": (r.stderr or "")[-400:],
                "rc": r.returncode}
    d = json.loads(line[len("IEC_PROBE="):])
    # 离线复核: 独立进程, 只用 stdlib, 不 import 项目包
    p = d.get("export_path", "")
    offline = subprocess.run(
        [sys.executable, "-c",
         "import json,hashlib,sys\n"
         "cs=[json.loads(l) for l in open(sys.argv[1],encoding='utf-8') if l.strip()]\n"
         "prev=''\n"
         "ok=True\n"
         "for i,c in enumerate(cs):\n"
         "    body={k:v for k,v in c.items() if k!='cartridge_hash'}\n"
         "    h=hashlib.sha256(json.dumps(body,ensure_ascii=False,sort_keys=True,"
         "separators=(',',':')).encode()).hexdigest()\n"
         "    ok &= (h==c['cartridge_hash'] and c['seq']==i and c['prev']==prev)\n"
         "    prev=c['cartridge_hash']\n"
         "print('OFFLINE='+json.dumps({'ok':bool(ok),'count':len(cs),'head':prev}))\n",
         p], capture_output=True, text=True, timeout=60)
    ol = next((l for l in (offline.stdout or "").splitlines() if l.startswith("OFFLINE=")), "")
    try:
        od = json.loads(ol[len("OFFLINE="):])
    except (ValueError, TypeError):
        od = {"ok": False, "count": 0, "head": ""}
    d["offline"] = od
    d["offline_matches"] = bool(od.get("ok")) and od.get("head") == d.get("expected_head")
    keys = ("conformant", "conformant_cartridge_ok", "effect_captured",
            "under_declared", "text_agnostic", "rollback_attempted", "restored",
            "proof_restored", "nonstrict_no_rollback", "irreversible_critical",
            "tamper_red", "chain_break_red", "replay_red", "chain_ok",
            "effect_compensated",
            "offline_matches", "unobserved_honest")
    missing = [k for k in keys if not d.get(k)]
    d["ok"] = not missing
    d["missing"] = missing
    return d


def check() -> dict[str, Any]:
    w = check_wiring()
    p = run_probe()
    return {"ok": w["ok"] and p["ok"], "wiring": w, "probe": p}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="IEC 门禁")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--doc", action="store_true", help="打印文档状态节 (不落盘)")
    a = ap.parse_args(argv)
    r = check()
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    elif a.doc:
        print("IEC 门禁: " + ("OK" if r["ok"] else "FAIL"))
        print("接线: " + ", ".join(f"{k}={'OK' if v else 'FAIL'}"
                                   for k, v in r["wiring"]["items"].items()))
        pr = r["probe"]
        print("真跑证据: " + ", ".join(f"{k}={v}" for k, v in pr.items()
                                       if k not in ("ok", "missing", "error", "stderr", "rc")))
    else:
        w, pr = r["wiring"], r["probe"]
        print("IEC gate: [%s]" % ("OK" if r["ok"] else "FAIL"))
        for k, v in w["items"].items():
            print(f"  [{'OK' if v else 'FAIL'}] wiring.{k}")
        if "error" in pr:
            print("  [FAIL] probe: " + str(pr["error"]) + " " + str(pr.get("stderr", "")))
        else:
            print(f"  A/B: conformant={pr['conformant']} under_declared={pr['under_declared']} "
                  f"text_agnostic={pr['text_agnostic']} restored={pr['restored']} "
                  f"critical={pr['irreversible_critical']}")
            print(f"  证据链: chain_ok={pr['chain_ok']} tamper_red={pr['tamper_red']} "
                  f"break_red={pr['chain_break_red']} replay_red={pr['replay_red']} "
                  f"offline_matches={pr['offline_matches']}")
            for m in pr["missing"]:
                print("  [FAIL] " + m)
        print("IEC_OK" if r["ok"] else "IEC_FAIL")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
