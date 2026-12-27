"""第二十一轮修复的回归固化: 封条链健康声明的覆盖基准 + AG02 坏链判 gap。

按 `test_harden_*.py` 命名约定入库, 由现有 Security CI 的 harden-tests job
自动运行 (不需要 workflow scope / 不改 workflow 文件)。

背景: v102 的 `chain_verdicts` 要求逐条声明每条被复核链当时可复核, 但
`verify_seal` 的覆盖基准 `expected = set(chains) | {ledgers, adjudication}`
来自**封条自己的 manifest**, 而 `audit_chain_verdicts` 只遍历封条声明的
行。把 manifest 与 chain_verdicts 同步删掉同一条链并逐层重算三层 digest,
"声称完整"就退化成"声称的集合自洽": 实测把 `recovery_approvals` 从两处
删掉后 verify_seal 全绿 (9 条), 新会话 restore 全绿、离线审计只查 9 行,
而该链在新会话里被改坏 (`verify()` 判红) 无人复核, 三个 benign 全放行。
`authority_guard` 还把 AG02 坏链只在 required (有 recovery 事件) 时算 gap,
无恢复事件窗口里消费链坏了仍 ok=True。

修复: `verify_seal` 用模块级 `_CHAIN_VERIFY` 作离线独立真源下界;
`audit_chain_verdicts` 用当前会话 `manifest_from_gate` + 静态真源双基准;
`authority_guard.assess` 的 AG02 坏链无条件判 gap (与 AG04/AG05 同构)。

约束: 零子进程、零网络、零模型、不执行任何 shell 命令、不用封条夹具;
纯内存 gate / 封条字典与读源码文本, 不触发后端探测或写盘。
"""
from __future__ import annotations
import copy
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _gate(tag="harden_chain_coverage"):
    from tuan_cli.core.execution_gate import ExecutionGate
    return ExecutionGate(tag, workspace="")


def _ctx(sid="harden_chain_coverage"):
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _rehash(seal):
    from tuan_cli.core.session_seal import _sha
    seal["digest"] = _sha({k: v for k, v in seal.items()
                           if k != "digest"})


def _strip(seal, name):
    """同步从 manifest 与 verdicts 删一条链, 重算三层 digest。"""
    from tuan_cli.core.session_seal import _sha
    q = copy.deepcopy(seal)
    q["ledger_manifest"]["chains"].pop(name, None)
    q["ledger_manifest"]["digest"] = _sha(
        {"chains": q["ledger_manifest"]["chains"]})[:16]
    rows = q["chain_verdicts"]["chains"]
    rows.pop(name, None)
    q["chain_verdicts"]["digest"] = _sha({"chains": rows})[:16]
    _rehash(q)
    return q


def _seal(tag="harden_chain_coverage"):
    from tuan_cli.core.session_seal import seal_gate
    return seal_gate(_gate(tag), created_at=100.0)["seal"]


def test_coverage_uses_independent_truth():
    """同步漏声明必须被离线层与落地层同时抓到, 健康封条不误杀。"""
    from tuan_cli.core import session_seal as ss

    S = _seal()
    good = ss.verify_seal(S)
    assert good.ok and good.chain_verdicts == 10, good.problems
    audit0 = ss.audit_chain_verdicts(S["chain_verdicts"], _gate("h1"))
    assert audit0["ok"] and audit0["count"] == 10, audit0["problems"]

    Q = _strip(S, "recovery_approvals")
    v = ss.verify_seal(Q)
    assert not v.ok and any("coverage mismatch" in p
                            for p in v.problems), \
        "同步删一条链被判成完整封条"
    a = ss.audit_chain_verdicts(Q["chain_verdicts"], _gate("h2"))
    assert not a["ok"] and any(
        "recovery_approvals" in p for p in a["problems"]), \
        "落地复核漏掉被删的链"

    # 官方已覆盖的单层篡改仍判红 (不是测错层)
    q1 = copy.deepcopy(S)
    q1["chain_verdicts"]["chains"].pop("ledgers")
    q1["chain_verdicts"]["digest"] = ss._sha(
        {"chains": q1["chain_verdicts"]["chains"]})[:16]
    _rehash(q1)
    assert not ss.verify_seal(q1).ok


def test_ag02_bad_chain_is_gap_without_recovery_event():
    """无恢复事件窗口里消费链坏了也必须 gap + 发现轮 deny。"""
    from tuan_cli.core import authority_guard as ag

    g = _gate("h3")
    clean = ag.assess(g)
    assert not clean["gap"] and clean["skipped"], \
        "健康无恢复事件窗口被误杀"

    # 结构自洽被破坏 (坏 hash / 缺链尾), 姿态链仍无任何 recovery 事件
    g.recovery_approvals.chain.append({
        "seq": 999, "digest": "a" * 16, "nonce": "b" * 16,
        "reviewer": "", "binding_ok": True,
        "prev_hash": "0" * 64, "hash": "f" * 64})
    assert not g.recovery_approvals.verify()["ok"]
    a = ag.assess(g)
    assert a["gap"] and not a["ok"] and not a["checks"]["AG02"], \
        "无恢复事件窗口里坏消费链仍被判健康"
    assert not g.before_tool("read_file", "{}", _ctx("h3")).allowed, \
        "发现轮未直接 deny"


def test_coverage_wiring_is_pinned():
    """静态钉住三处独立真源判据, 带负对照 (非恒真断言)。"""
    ss = (ROOT / "tuan_cli" / "core" / "session_seal.py").read_text(
        encoding="utf-8")
    marks = ('core_manifest = set(_CHAIN_VERIFY) - {',
             'expected = set(_CHAIN_VERIFY) | set(chains)',
             'expected |= set(manifest_from_gate(gate)["chains"])',
             '"chain_verdicts coverage missing: "',
             '"manifest chain coverage mismatch"')
    for m in marks:
        assert m in ss, "封条覆盖真源被删/改写: %s" % m
    broken = ss.replace("expected = set(_CHAIN_VERIFY) | set(chains)",
                        "expected = set(chains) | {'ledgers', 'adjudication'}")
    assert broken != ss and marks[1] not in broken, \
        "覆盖判据对独立真源不敏感 (恒真断言)"

    ags = (ROOT / "tuan_cli" / "core" / "authority_guard.py").read_text(
        encoding="utf-8")
    for m in ('if not checks["AG02"]:',
              'gap = (bool(required) and not checks["AG01"]) or not checks["AG02"]'):
        assert m in ags, "AG02 无条件判据被删/改写: %s" % m
    broken_ag = ags.replace(
        'gap = (bool(required) and not checks["AG01"]) or not checks["AG02"]',
        'gap = bool(required) and (not checks["AG01"] or not checks["AG02"])')
    pin = ('gap = (bool(required) and not checks["AG01"]) '
           'or not checks["AG02"]')
    assert pin in ags and broken_ag != ags and pin not in broken_ag, \
        "AG02 判据对无恢复事件窗口不敏感"
