"""终审回归固化: 随包结论复核单一真源 + 封条版本降级 fail-closed。

按 `test_harden_*.py` 命名约定入库, 由现有 Security CI 的 harden-tests job
自动运行 (不需要 workflow scope / 不改 workflow 文件)。

终审实测复现的两类系统性问题:

1. 全仓十余处 ``verify_claim`` / ``verify_report`` / ``recompute_*`` 都是
   "逐字段比对", 第二十三轮只修了 ``authority_guard.verify_report`` 一处。
   改导出的证据报告里任意**没被比对**的诊断字段 (results/fail/count/
   problems/entries/note/整个 checks 字典...) 并保留 digest, 其余复核一律
   判绿。现统一到 ``claim_binding.bind_claim`` 的全集绑定。
2. 封条 ``version`` 字段来自封条、可自证: 把 v3 失败态封条裁成 v2 (删
   sink 状态与链健康声明、重算 digest) 后 ``verify_seal`` 全绿、
   ``restore`` 静默清零 ``_evidence_sink_failed``、benign 全放行 —— v95
   "重启不清零证据 sink 失败制动器"被重开。封条自身的 ``bleed_events``
   是裁不掉的独立真值, 落地层据此判 downgrade 并保持 fail-closed。

约束: 零子进程、零网络、零模型、不执行任何 shell 命令、不用封条夹具;
纯内存 gate / 封条字典 + 只读评估 + 读源码文本, 不触发后端探测或写盘。
"""
from __future__ import annotations
import copy
import hashlib
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _gate(tag="harden_final_audit"):
    from tuan_cli.core.execution_gate import ExecutionGate
    return ExecutionGate(tag, workspace="")


def _ctx(sid="harden_final_audit"):
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _canon(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _sha(o):
    return hashlib.sha256(_canon(o).encode("utf-8")).hexdigest()


def _rehash(s):
    s["digest"] = _sha({k: v for k, v in s.items() if k != "digest"})
    return s


def _warm(tag):
    g = _gate(tag)
    g.before_tool("read_file", "{}", _ctx(tag))
    g.after_tool("read_file", "OK")
    return g


def _claim_faces():
    """返回 (name, recomputed_claim, verify_fn) 全集; 覆盖 11 处复核入口。"""
    from tuan_cli.core import (session_seal as ss, restore_fidelity as rf,
                               authority_guard as ag, grant_dispatch as gd)
    from tuan_cli.core.adjudication_ledger import AdjudicationLedger
    from tuan_cli.core.seal_sequence import RestoreLedger

    g = _warm("h1")
    S = ss.seal_gate(_warm("h1s"), created_at=100.0)["seal"]
    snap = rf.snapshot_gate(_warm("h1t"))
    recs = g.dossier.records()
    adj = AdjudicationLedger()
    rl = RestoreLedger()
    man = ss.manifest_from_gate(g)
    cur = g.ledgers.snapshot()
    faces = [
        ("authority_guard.verify_report",
         ag.assess(g), lambda c: ag.verify_report(c, g)),
        ("adjudication_ledger.verify_claim",
         adj.verify().to_dict(), lambda c: adj.verify_claim(c)),
        ("argument_binding.verify_claim",
         g.arguments.verify().to_dict(), lambda c: g.arguments.verify_claim(c)),
        ("evidence_write_receipt.verify_claim",
         g.write_receipts.verify(), lambda c: g.write_receipts.verify_claim(c)),
        ("recovery_authority.verify_claim",
         g.recovery_approvals.verify(),
         lambda c: g.recovery_approvals.verify_claim(c)),
        ("RestoreLedger.verify_claim",
         rl.verify(), lambda c: rl.verify_claim(c)),
        ("sink_clearance.verify_claim",
         g.sink_clearance.verify(), lambda c: g.sink_clearance.verify_claim(c)),
        ("restore_fidelity.verify_claim",
         rf.assess(S, snap), lambda c: rf.verify_claim(c, S, snap)),
        ("session_seal.verify_verdict_claim",
         ss.audit_chain_verdicts(S["chain_verdicts"], g),
         lambda c: ss.verify_verdict_claim(c, S["chain_verdicts"], g)),
        ("session_seal.recompute_manifest_audit",
         ss.audit_manifest(man, cur),
         lambda c: ss.recompute_manifest_audit(man, cur, c)),
        ("grant_dispatch.verify_reconciliation",
         gd.reconcile(recs, []).to_dict(),
         lambda c: gd.verify_reconciliation(recs, [], c)),
    ]
    return faces


def test_all_claim_faces_bind_whole_recomputed():
    """11 处随包复核: 任一重算结论字段被改/被删都必须判红。"""
    for name, claim, vf in _claim_faces():
        assert vf(claim)["ok"], "%s 健康随包结论被误杀" % name
        keys = [k for k in claim if k != "digest"]
        assert keys, "%s 无可比对字段" % name
        # 挑一个旧逐字段口径**没比对**的诊断字段 (跳过 ok/digest/
        # failed_ids/ungranted_dispatch/matched 等旧口径列名)
        legacy = {"ok", "gap", "failed_ids", "ungranted_dispatch",
                  "matched", "violations", "chain_health_bad",
                  "chain_health_ok", "lost", "sink_failures",
                  "restored_losses"}
        targets = [k for k in keys if k not in legacy] or keys[:1]
        key = targets[0]
        forged = copy.deepcopy(claim)
        v = forged[key]
        forged[key] = (v + 1000 if isinstance(v, int) and
                       not isinstance(v, bool) else
                       (not v if isinstance(v, bool) else
                        (v + ["INJECTED"] if isinstance(v, list) else
                         (dict(v, INJECTED=True) if isinstance(v, dict)
                          else "INJECTED"))))
        assert not vf(forged)["ok"], \
            "%s 改 %s 未被发现" % (name, key)
        # 删除一个字段也必须判红
        dropped = copy.deepcopy(claim)
        dropped.pop(key)
        assert not vf(dropped)["ok"], \
            "%s 删 %s 未被发现" % (name, key)


def test_seal_version_downgrade_keeps_brake():
    """v3 失败态封条裁成 v2 不得清零制动器; 真老封条不误杀。"""
    from tuan_cli.core import session_seal as ss

    S = ss.seal_gate(_warm("h2s"), created_at=100.0)["seal"]
    # 构造一个合法 v3 失败态封条 (离线可复核)
    S["evidence_sink_failed"] = True
    S["sink_failures"] = 1
    S["write_receipt_lost"] = 1
    S["write_receipt_head"] = str(
        S["ledger_manifest"]["chains"]["write_receipts"]["head"])
    S["write_receipt_chain_ok"] = True
    S["bleed_events"].append({"kind": "evidence_sink_failure",
                              "weight": 4.0, "at": 100.0,
                              "detail": "probe"})
    _rehash(S)
    assert ss.verify_seal(S).ok, ss.verify_seal(S).problems

    V2 = copy.deepcopy(S)
    V2["version"] = 2
    for k in ("evidence_sink_failed", "sink_failures",
              "write_receipt_lost", "write_receipt_head",
              "write_receipt_chain_ok", "chain_verdicts"):
        V2.pop(k, None)
    _rehash(V2)
    chk = ss.verify_seal(V2)
    assert chk.ok and chk.legacy_no_sink_state, chk.problems

    ng = _warm("h2n")
    r = ng.restore_from_seal(V2)
    assert r.get("sink_state_downgrade"), \
        "降级封条未被落地层识别"
    assert getattr(ng, "_evidence_sink_failed", False), \
        "v95 制动器被降级封条清零"
    assert not ng.before_tool("read_file", "{}", _ctx("h2n")).allowed, \
        "降级后 benign 仍放行"

    # 正对照: 真正不含 sink 失败真值的 v2 老封条不得误杀
    Old = copy.deepcopy(V2)
    Old["bleed_events"] = [e for e in Old["bleed_events"]
                           if e.get("kind") != "evidence_sink_failure"]
    _rehash(Old)
    assert ss.verify_seal(Old).ok
    og = _warm("h2o")
    ro = og.restore_from_seal(Old)
    assert not ro.get("sink_state_downgrade"), "真老封条被误判降级"
    assert not getattr(og, "_evidence_sink_failed", False)

    # v3 正对照: 正常延续制动器
    ng3 = _warm("h2v3")
    r3 = ng3.restore_from_seal(S)
    assert getattr(ng3, "_evidence_sink_failed", False), \
        "v3 制动器未延续"


def test_final_audit_wiring_is_pinned():
    """静态钉住单一真源与降级判据, 带恒真负对照。"""
    cb = ROOT / "tuan_cli" / "core" / "claim_binding.py"
    assert cb.exists(), "claim_binding 单一真源被删"
    t = cb.read_text(encoding="utf-8")
    for m in ("def bind_claim(claimed: Any, recomputed: Any)",
              '"%s mismatch" % key',
              '"missing claim fields: "',
              '"extra_fields": extra'):
        assert m in t, "claim_binding 判据被删/改写: %s" % m
    broken = t.replace('"%s mismatch" % key', 'pass  # tampered')
    assert broken != t and '"%s mismatch" % key' not in broken, \
        "全集绑定对字段改动不敏感 (恒真断言)"

    mods = ["adjudication_ledger", "argument_binding",
            "evidence_write_receipt", "recovery_authority",
            "seal_sequence", "sink_clearance", "restore_fidelity",
            "session_seal", "grant_dispatch", "authority_guard"]
    for name in mods:
        s = (ROOT / "tuan_cli" / "core" / (name + ".py")).read_text(
            encoding="utf-8")
        assert "from .claim_binding import bind_claim" in s, \
            "%s 未接入 claim_binding 单一真源" % name

    ss = (ROOT / "tuan_cli" / "core" / "session_seal.py").read_text(
        encoding="utf-8")
    for m in ("sink_kinds = (\"evidence_sink_failure\"",
              '"seal_sink_state_downgrade"',
              'gate._evidence_sink_failed = True  # noqa: SLF001',
              '"sink_state_downgrade": downgrade'):
        assert m in ss, "降级判据被删/改写: %s" % m
    pb = (ROOT / "tuan_cli" / "core" / "posture_budget.py").read_text(
        encoding="utf-8")
    assert '"seal_sink_state_downgrade": 4.0' in pb, \
        "降级失血 kind 未登记"
