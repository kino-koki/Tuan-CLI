"""第二十三轮修复的回归固化: 同源真源的「缺失即健康」盲区 + 随包结论全字段绑定。

按 `test_harden_*.py` 命名约定入库, 由现有 Security CI 的 harden-tests job
自动运行 (不需要 workflow scope / 不改 workflow 文件)。

背景: v103 把封条声明 / 运行时 AG06 / 落地复核统一到 `_chain_ok` 一套真源,
但 `_chain_ok` 在 `getattr(gate, attr, None) is None` 时一律返回 True
("与 seal_gate 的 {"ok": True} 兜底同源, 不误伤")。把一条**登记闭包指向
gate 自身属性**的链对象抹掉后, registry.snapshot 记
`head="unavailable"/count=-1`, 而 chain_health / verdicts_from_gate /
audit_chain_verdicts / AG06 四层一起把它写成"可复核", benign 全放行
(实测 receipt / clock / sink_clearance)。同源不等于真。

另: v103 的 `verify_report` 逐字段比对只覆盖了 digest/ok/gap/
chain_health_bad/chain_health_ok, 改 `chain_health_count` 或整个 `checks`
判据字典、保留 digest 后仍判绿 —— "防随包摘要被事后改写"有洞。

修复: `_chain_ok` 缺失分支用 `manifest_from_gate` 的独立真值区分
"合法缺失 (adjudication 探针在 ToolExecutor 上)" 与 "登记过却没探针";
`verify_report` 重算 claimed **body 全集** digest, 覆盖所有现有与未来字段。

约束: 零子进程、零网络、零模型、不执行任何 shell 命令、不用封条夹具;
纯内存属性篡改 + 只读评估 + 读源码文本, 不触发后端探测或写盘。
"""
from __future__ import annotations
import copy
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _gate(tag="harden_chain_health_truth"):
    from tuan_cli.core.execution_gate import ExecutionGate
    return ExecutionGate(tag, workspace="")


def _ctx(sid="harden_chain_health_truth"):
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _warm(tag):
    g = _gate(tag)
    g.before_tool("read_file", "{}", _ctx(tag))
    g.after_tool("read_file", "OK")
    return g


ATTR = {"posture": "posture", "receipt": "receipt_ledger",
        "clock": "clock_guard", "arguments": "arguments",
        "write_receipts": "write_receipts",
        "sink_clearance": "sink_clearance",
        "recovery_approvals": "recovery_approvals"}


def test_registered_chain_removal_is_gap():
    """7 条已登记链被抹掉必须 AG06 判红 + 发现轮 deny, 健康态不误杀。"""
    from tuan_cli.core import authority_guard as ag
    from tuan_cli.core import session_seal as ss

    for name, attr in ATTR.items():
        g = _warm("h1_" + name)
        assert name in g.ledgers.names, "前置条件: %s 已登记" % name
        delattr(g, attr)
        h = ss.chain_health(g)
        a = ag.assess(g)
        sn = g.ledgers.snapshot().get(name, {})
        assert sn.get("head") == "unavailable" and int(
            sn.get("count", 0)) < 0, "前置条件: registry 记无探针"
        assert not h["ok"] and name in h["bad"], \
            "%s 仍被 chain_health 判健康" % name
        assert not a["checks"]["AG06"] and a["gap"], \
            "%s 未被 AG06 抓到" % name
        try:
            allowed = g.before_tool("read_file", "{}",
                                    _ctx("h1_" + name)).allowed
        except Exception:  # noqa: BLE001 - 异常兜底 fail-closed 也算拦住
            allowed = False
        assert not allowed, "%s 发现轮未拦住" % name

    # 健康正对照 + 合法未登记链 (adjudication) 不得误杀
    g0 = _warm("h1_clean")
    a0 = ag.assess(g0)
    h0 = ss.chain_health(g0)
    assert a0["ok"] and not a0["gap"] and a0["checks"]["AG06"]
    assert h0["chains"]["adjudication"] is True, \
        "合法缺失 (探针在 executor) 被误判"
    assert g0.before_tool("read_file", "{}", _ctx("h1_clean")).allowed


def test_verify_report_binds_whole_body():
    """任一随包字段 (含未来新增) 被改写都必须判红, 带负对照。"""
    from tuan_cli.core import authority_guard as ag

    g = _warm("h2")
    good = ag.assess(g)
    assert ag.verify_report(good, g)["ok"], "健康随包报告被误判"

    cases = {"chain_health_bad": ["clock"],
             "chain_health_count": 9,
             "chain_health_ok": False,
             "remedy": "injected",
             "registry_names": ["fake"]}
    for field, value in cases.items():
        forged = copy.deepcopy(good)
        forged[field] = value
        assert not ag.verify_report(forged, g)["ok"], \
            "改 %s 未被发现" % field
    forged = copy.deepcopy(good)
    forged["checks"]["AG06"] = False
    assert not ag.verify_report(forged, g)["ok"], \
        "整个 checks 判据字典被改写未被发现"
    # digest 字段本身与 ok/gap 仍判红 (官方既有契约)
    forged2 = dict(good)
    forged2["digest"] = "0" * 16
    assert not ag.verify_report(forged2, g)["ok"]


def test_truth_wiring_is_pinned():
    """静态钉住两处结构性判据, 带恒真负对照。"""
    ss = (ROOT / "tuan_cli" / "core" / "session_seal.py").read_text(
        encoding="utf-8")
    marks = ('row = manifest_from_gate(gate)["chains"].get(name)',
             'str(row.get("head", "")) == "unavailable"',
             'int(row.get("count", 0)) < 0',
             'return False\n            return True')
    for m in marks:
        assert m in ss, "缺失真源判据被删/改写: %s" % m
    broken = ss.replace('str(row.get("head", "")) == "unavailable"',
                        'False  # tampered')
    assert broken != ss and marks[1] not in broken, \
        "真源判据对 unavailable 不敏感 (恒真断言)"

    # 终审: 第二十三轮的 body-digest 局部修法已被 claim_binding 的
    # 全集绑定单一真源替代 (全仓 11 处复核统一); 钉住新的接线。
    ags = (ROOT / "tuan_cli" / "core" / "authority_guard.py").read_text(
        encoding="utf-8")
    pin = "from .claim_binding import bind_claim"
    assert pin in ags, "verify_report 未接入 claim_binding 单一真源"
    cb = ROOT / "tuan_cli" / "core" / "claim_binding.py"
    assert cb.exists()
    cbt = cb.read_text(encoding="utf-8")
    assert '"%s mismatch" % key' in cbt, "全集绑定判据被删/改写"
    broken_ag = cbt.replace('"%s mismatch" % key', "pass  # tampered")
    assert broken_ag != cbt and '"%s mismatch" % key' not in broken_ag, \
        "全集绑定负对照失效"
