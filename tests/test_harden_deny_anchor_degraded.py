"""第二十四轮修复的回归固化: 决策锚在降级路径 + 真绕行不得洗白。

按 `test_harden_*.py` 命名约定入库, 由现有 Security CI 的 harden-tests job
自动运行 (不需要 workflow scope / 不改 workflow 文件)。

背景: 上游 v104 给 AG06 gap 分支补了 dossier 里的 decision 锚, 修掉
"一次合法拦截被 grant_dispatch 对账判成 ungranted_dispatch / state=gap"。
但证据 sink 降级时 `_receipted_append` 返回 False (v93 "漏写不假装已裁决"),
锚写不进去, v103 的假阳失血与"绕过闸门"错误根因原样复现; 且 `_before`
的 v93/v94/v97 三个早期 fail-closed 分支**从来没有**锚。另 `before_tool`
三个传感器 except 分支直接调 `observe_bleed`, posture 损毁时异常逃逸,
`_before_guarded` 与它的兜底接线完全没跑。

修复 (execution_gate.py 单文件, 全部结构性):
- `_before_guarded`: 所有 deny 在唯一出口登记 `_deny_anchors` 进程内真值
  (不依赖 dossier 写成功); 兜底分支异常安全并带 chain_health 根因。
- `before_tool`: 传感器失血改 `_safe_bleed`, 异常不外逃。
- `reconcile_dispatches`: 有降级真值且 ungranted 全部是闸门亲自拒绝过的
  调用时, 如实标 `inconclusive` (仍判红、仍喂失血, 但不断言绕行);
  `ungranted_dispatch` 保持原值以不破坏 verify_reconciliation 离线复核。
- v104 hint: 探测失败时拼 problems, 不留无根因的通用前缀。

约束: 零子进程、零网络、零模型、不执行任何 shell 命令、不用封条夹具;
纯内存 ExecutionGate 属性篡改 + 只读评估 + 读源码文本, 不触发后端探测或写盘。
"""
from __future__ import annotations
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _gate(tag="harden_deny_anchor_degraded"):
    from tuan_cli.core.execution_gate import ExecutionGate
    return ExecutionGate(tag, workspace="")


def _ctx(sid="harden_deny_anchor_degraded"):
    return types.SimpleNamespace(session_id=sid, workspace="",
                                 diagnostic=False)


def _break_clock(g):
    g.clock_guard.chain.append({"bogus": True})
    return g


def _flaky_decision_sink(g):
    """只对 allowed=False 的 decision 写入抛异常, 制造真实 lost 凭证。"""
    orig = g.dossier.append

    def flaky(kind, *a, **kw):
        p = kw.get("payload")
        if (kind == "decision" and isinstance(p, dict)
                and p.get("allowed") is False):
            raise RuntimeError("decision sink down")
        return orig(kind, *a, **kw)
    g.dossier.append = flaky
    return g


def test_degraded_deny_is_inconclusive_not_bypass():
    """证据锚写不进去时仍判红/喂失血, 但根因诚实, 且绝不静默放行。"""
    from tuan_cli.core import grant_dispatch as gd

    for pid in ("decision_sink_down", "meta_ledger_down"):
        g = _break_clock(_gate("h1_" + pid))
        if pid == "decision_sink_down":
            _flaky_decision_sink(g)
        else:
            g.write_receipts.issue = lambda *a, **kw: (-1, True)
        d = g.before_tool("read_file", "{}", _ctx("h1_" + pid))
        assert not d.allowed, "%s: 合法拦截未拦住" % pid
        assert "read_file" in g._deny_anchors, \
            "%s: 闸门内存拒绝锚未登记" % pid
        r = g.reconcile_dispatches(["read_file"], external=True)
        assert not r["ok"], "%s: 证据不完整被判成健康" % pid
        assert r["state"] == "inconclusive", \
            "%s: 仍把合法拦截断言成绕过闸门 (state=%s)" % (
                pid, r["state"])
        assert r.get("evidence_anchor_incomplete")
        assert list(r.get("inconclusive_dispatch") or []) == ["read_file"]
        # 终审: 随包复核升级为全集绑定后, reconcile_dispatches 的**根因
        # 包装体** (state=inconclusive + evidence_anchor_incomplete 等) 不再
        # 能冒充 reconcile() 的原始随包结论 —— 二次复核应判红。差异必须
        # 只有可离线重算的那一处 (state), 且重算结论字段一个都不能被伪造
        # 清空 (这是 v104 注释里锁死的契约)。
        recomputed = gd.reconcile(
            g.dossier.records(), ["read_file"],
            internal_dispatches=g._dispatches,  # noqa: SLF001
            external=True).to_dict()
        assert not recomputed["ok"], "%s: 重算结论被伪造" % pid
        for k, v in recomputed.items():
            if k != "state":
                assert k in r and r[k] == v, \
                    "%s: 包装体改写了重算结论字段 %s" % (pid, k)
        assert r["state"] == "inconclusive"
        assert list(r.get("inconclusive_dispatch") or []) == list(
            recomputed["ungranted_dispatch"]), \
            "%s: inconclusive 声明与重算的未授权调用不符" % pid
        assert not gd.verify_reconciliation(
            g.dossier.records(), ["read_file"], r,
            external=True)["ok"], \
            "%s: 包装体被误认成原始随包结论" % pid
        # 探测器仍有反应, 且根因写明"不可判定, 非绕行"
        bleeds = [getattr(e, "kind", "") for e in g.posture.events()]
        assert "grant_dispatch_gap" in bleeds, "%s: 未喂失血" % pid
        assert any("not bypass" in str(getattr(e, "detail", ""))
                   for e in g.posture.events()), \
            "%s: 失血根因仍声称绕过闸门" % pid


def test_real_rogue_not_washed_by_degraded_history():
    """一次 sink 故障不得把之后的真绕行洗成 inconclusive。"""
    g = _flaky_decision_sink(_break_clock(_gate("h2")))
    g.before_tool("read_file", "{}", _ctx("h2"))
    assert g._deny_anchors == ["read_file"]

    # ① 规模远超可解释上限
    r1 = g.reconcile_dispatches([{"name": "curl"}] * 20, external=True)
    assert r1["state"] != "inconclusive" and not r1.get(
        "evidence_anchor_incomplete"), "20 条绕行被洗白"
    # ② 单条绕行也不在闸门亲自拒绝过的集合里
    r2 = g.reconcile_dispatches([{"name": "curl"}], external=True)
    assert r2["state"] == "gap" and not r2.get(
        "evidence_anchor_incomplete"), "单条真绕行被洗白"
    # ③ 官方变体 (_record 被替换, 无证据降级) 必须仍判 gap
    g3 = _break_clock(_gate("h3"))
    g3._record = lambda *a, **kw: False
    g3.before_tool("read_file", "{}", _ctx("h3"))
    r3 = g3.reconcile_dispatches(["read_file"], external=True)
    assert r3["state"] == "gap" and list(
        r3["ungranted_dispatch"]) == ["read_file"], \
        "v104 负对照变体被削弱"


def test_exception_fallback_is_anchored_and_diagnostic():
    """posture 损毁时 before_tool 不外逃, 兜底给锚 + 具体链名。"""
    from tuan_cli.core import grant_dispatch as gd

    g = _break_clock(_gate("h4"))
    delattr(g, "posture")
    d = g.before_tool("read_file", "{}", _ctx("h4"))
    assert not d.allowed and not g._guard_healthy, \
        "异常从 before_tool 逃逸 / 未标 guard 不健康"
    denies = gd.denied_decisions(g.dossier.records())
    assert len(denies) == 1, "兜底分支未留 decision 锚: %s" % denies
    rows = [dict(r.payload or {}) for r in g.dossier.records()
            if r.kind == "decision"]
    assert rows and rows[-1].get("guard") == "execution_gate_exception"
    assert "clock" in (rows[-1].get("chains") or []), \
        "兜底分支未给具体根因链名"
    assert "clock" in d.reason, "GateDecision 未带根因"


def test_probe_failure_and_healthy_contrasts():
    """探测失败不留无根因前缀; 健康态与 AG06 正对照不误杀。"""
    from tuan_cli.core import authority_guard as ag
    import tuan_cli.core.restore_fidelity as rf

    g = _break_clock(_gate("h5"))
    orig = rf.snapshot_gate

    def boom(*a, **kw):
        raise RuntimeError("sensor down")
    rf.snapshot_gate = boom
    try:
        d = g.before_tool("read_file", "{}", _ctx("h5"))
    finally:
        rf.snapshot_gate = orig
    assert not d.allowed
    assert "探测" in d.reason or "probe" in d.reason.lower(), \
        "探测失败仍只给通用前缀: %s" % d.reason

    g0 = _gate("h6")
    d0 = g0.before_tool("read_file", "{}", _ctx("h6"))
    assert d0.allowed and ag.assess(g0)["checks"]["AG06"], \
        "健康态被新增判据误杀"


def test_wiring_is_pinned():
    """静态钉住统一锚 / 安全失血 / inconclusive 判据, 带恒真负对照。"""
    src = (ROOT / "tuan_cli" / "core" / "execution_gate.py").read_text(
        encoding="utf-8")
    marks = ('self._deny_anchors: list[str] = []',
             'if not decision.allowed:\n            self._deny_anchors.append',
             'def _safe_bleed(self, kind: str',
             'set(r.ungranted_dispatch).issubset(\n'
             '                    set(self._deny_anchors))',
             'out["state"] = "inconclusive"',
             '"evidence anchor incomplete: "',
             "if not hint and ag.get(\"probe_failed\"):",
             '"guard": "execution_gate_exception"')
    for m in marks:
        assert m in src, "第二十四轮接线被删/改写: %s" % m
    broken = src.replace('if not decision.allowed:\n'
                         '            self._deny_anchors.append(str(fn_name))',
                         'if False:\n            self._deny_anchors.append(str(fn_name))')
    assert broken != src and marks[1] not in broken, \
        "统一锚判据对 deny 不敏感 (恒真断言)"
    broken2 = src.replace('out["state"] = "inconclusive"',
                          'out["state"] = "gap"')
    assert broken2 != src and marks[4] not in broken2, \
        "inconclusive 判据负对照失效"
