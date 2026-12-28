"""第二十二轮回归固化: 运行态未监控链 + v103 AG06 同源接线。

按 `test_harden_*.py` 命名约定入库, 由现有 Security CI 的 harden-tests job
自动运行 (不需要 workflow scope / 不改 workflow 文件)。

背景 (与上游 v103 独立撞车): v102 的 `chain_verdicts` 让封条逐条声明 10 条
链当时可复核, 但运行态 AG01-AG05 只覆盖 recovery_approvals /
sink_clearance / ledgers 纪元链; `LedgerRegistry.anchor()` 只比 head/count、
v97 持续守卫绑定 `_fidelity_seal` 只在续跑会话跑。实测把 ``arguments`` /
``write_receipts`` / ``dossier`` / ``posture`` 的**链尾摘要**改坏 (verify
判红但不抛异常), `anchor()` 全绿、AG 全绿、benign 全 `gate allow`, 而
`audit_chain_verdicts` 早已判红 —— 独立真源只在封条侧。

上游 v103 以 `session_seal.chain_health()` + AG06 修掉了同一缺口
(官方 `test_core_v103_chain_health.py` 覆盖 clock/arguments/write_receipts
三条追加记录形态)。本门禁补齐上游未覆盖的 **dossier / posture 链尾摘要
篡改** 与同源接线负对照, 不复制官方矩阵, 不落第二套实现。

约束: 零子进程、零网络、零模型、不执行任何 shell 命令、不用封条夹具;
纯内存 gate 属性篡改 + 只读评估 + 读源码文本, 不触发后端探测或写盘。
"""
from __future__ import annotations
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _gate(tag="harden_v103_chain_health"):
    from tuan_cli.core.execution_gate import ExecutionGate
    return ExecutionGate(tag, workspace="")


def _ctx(sid="harden_v103_chain_health"):
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _warm(tag):
    g = _gate(tag)
    g.before_tool("read_file", "{}", _ctx(tag))
    g.after_tool("read_file", "OK")
    return g


def _break_tail(g, name):
    """改坏一条链的链尾摘要: verify() 判红但不抛异常, digest 仍可算。"""
    if name == "dossier":
        rows = g.dossier._records  # noqa: SLF001
        assert rows, "前置条件: dossier 有记录"
        object.__setattr__(rows[-1], "digest", "0" * 64)
        assert not g.verify().get("ok", False)
    elif name == "posture":
        g.observe_bleed("isolation_degraded", detail="probe")
        rows = g.posture._chain  # noqa: SLF001
        assert rows, "前置条件: posture 有记录"
        rows[-1]["digest"] = "0" * 64
        assert not g.posture.verify_chain().get("ok", False)
    else:
        obj = getattr(g, name)
        assert obj.chain, "前置条件: %s 有记录" % name
        obj.chain[-1]["hash"] = "0" * 64
        v = obj.verify()
        ok = bool(v.get("ok", False)) if isinstance(v, dict) else bool(v.ok)
        assert not ok, "前置条件: %s verify 判红" % name
    return g


def test_unwatched_tail_tamper_is_gap():
    """上游官方未覆盖的 dossier/posture + 另两条链尾摘要形态全部判红。"""
    from tuan_cli.core import authority_guard as ag

    for name in ("dossier", "posture", "arguments", "write_receipts"):
        g = _break_tail(_warm("h1_" + name), name)
        a = ag.assess(g)
        assert not a["ok"] and a["gap"], \
            "%s 链尾摘要改坏仍判健康" % name
        assert not a["checks"]["AG06"], \
            "%s 未被 AG06 抓到" % name
        assert name in a["chain_health_bad"], \
            "%s 未出现在同源真源的 bad 列表: %s" % (
                name, a["chain_health_bad"])
        assert not g.before_tool("read_file", "{}",
                                 _ctx("h1_" + name)).allowed, \
            "%s 发现轮未直接 deny" % name

    # 健康态正对照: 不得因新增判据误杀
    g0 = _warm("h1_clean")
    a0 = ag.assess(g0)
    assert a0["ok"] and not a0["gap"] and a0["checks"]["AG06"]
    assert g0.before_tool("read_file", "{}", _ctx("h1_clean")).allowed


def test_offline_and_runtime_share_one_truth():
    """离线 audit 与运行时 AG06 必须读同一套 _chain_ok 探针。"""
    from tuan_cli.core import session_seal as ss
    from tuan_cli.core import authority_guard as ag

    g0 = _warm("h2s")
    s = ss.seal_gate(g0, created_at=100.0)["seal"]
    assert ss.verify_seal(s).ok
    assert ss.audit_chain_verdicts(s["chain_verdicts"], g0)["ok"]

    g = _break_tail(_warm("h2"), "arguments")
    a = ag.assess(g)
    av = ss.audit_chain_verdicts(s["chain_verdicts"], g)
    h = ss.chain_health(g)
    assert not av["ok"] and any("arguments" in p
                                for p in av["problems"])
    assert not h["ok"] and "arguments" in h["bad"]
    assert a["gap"] and "arguments" in a["chain_health_bad"], \
        "三层结论不一致 (三套口径)"

    # 官方已覆盖的三类仍判红
    for name, key in (("recovery_approvals", "AG02"),
                      ("sink_clearance", "AG04"),
                      ("ledgers", "AG05")):
        g3 = _warm("h3_" + name)
        getattr(g3, name).chain.append({"bogus": True})
        assert not ag.assess(g3)["checks"][key], \
            "官方 %s 判据被削弱" % key


def test_ag06_wiring_is_pinned():
    """静态钉住 AG06 同源接线, 带恒真负对照。"""
    ags = (ROOT / "tuan_cli" / "core" / "authority_guard.py").read_text(
        encoding="utf-8")
    marks = ('("AG06", "封条声明全集在运行时逐条可复核"',
             'from .session_seal import _CHAIN_VERIFY, chain_health',
             'ch = chain_health(gate)',
             'checks["AG06"] = (bool(ch.get("ok"))',
             'int(ch.get("count", 0)) == len(_CHAIN_VERIFY)',
             'gap = gap or not checks["AG06"]',
             '"chain_health_bad": ch_bad')
    for m in marks:
        assert m in ags, "AG06 同源接线被删/改写: %s" % m
    broken = ags.replace('gap = gap or not checks["AG06"]',
                         'gap = gap  # tampered')
    assert broken != ags and marks[5] not in broken, \
        "AG06 判据对同源接线不敏感 (恒真断言)"

    ss = (ROOT / "tuan_cli" / "core" / "session_seal.py").read_text(
        encoding="utf-8")
    for m in ('def chain_health(gate: Any)',
              'ok = _chain_ok(gate, name)',
              '"bad": bad'):
        assert m in ss, "chain_health 同源真源被删/改写: %s" % m
