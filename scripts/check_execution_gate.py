#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""执行决策闸门门禁 —— 真接进 ToolExecutor 主链路的 A/B 对抗 + 决策证明包复核。

与其它门禁的区别: 这里**真的构造 ToolExecutor 并跑 execute_batch**, 而不是只
检查文件里有没有字符串。判红条件包含「拦截时 registry.dispatch 未被调用」这类
运行时证据, 防「门禁绿但主链没接线」的纸面注册。

用法::
    python scripts/check_execution_gate.py --json
    python scripts/check_execution_gate.py --check   # CI 门禁 (rc=1 判红)
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
import types
from pathlib import Path
from typing import Any

# 项目内 log.warning 会污染 --json 的 stdout/stderr 合并流; 门禁要纯 JSON。
logging.disable(logging.CRITICAL)

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.core.decision_dossier import (  # noqa: E402
    DecisionDossier, DecisionRecord, verify_dossier)
from tuan_cli.core.capability_lease import LeaseScope  # noqa: E402


def _read(rel: str) -> str:
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def probe_wiring() -> dict[str, Any]:
    txt = _read("tuan_cli/core/tool_executor.py")
    items = {
        "gate_module": _read("tuan_cli/core/execution_gate.py").startswith("# -*-"),
        "dossier_module": _read("tuan_cli/core/decision_dossier.py").startswith("# -*-"),
        "lazy_gate": "def _execution_gate_obj" in txt and "self._execution_gate" in txt,
        "serial_check": txt.count("self._execution_gate_check(") >= 2,
        "parallel_check": "_run_one" in txt and txt.count(
            "self._execution_gate_check(") >= 2,
        "effect_receipt": txt.count("self._execution_gate_after(") >= 2,
        "fail_closed": "fail-closed 拒绝" in txt,
        "gate_script": (ROOT / "scripts/check_execution_gate.py").is_file(),
        "tests": (ROOT / "tests/test_execution_gate.py").is_file(),
        "docs": (ROOT / "docs/execution-gate.md").is_file()
            and "execution-gate.md" in _read("docs/README.md"),
        "day1_group": '"execgate"' in _read("scripts/day1_verify.py"),
        "cua_ci_step": "check_execution_gate.py" in _read("scripts/cua_ci.sh"),
        "ci_gate": "check_execution_gate.py" in _read(".github/workflows/ci.yml")
            or ("check_execution_gate.py" in _read("scripts/fixes/ci-final.yml")
                and _ci_equivalent(_read(".github/workflows/ci.yml"))),
        "changelog": "v62" in _read("CHANGELOG.md"),
    }
    items["ok"] = all(v for k, v in items.items() if k != "ok")
    return items


def _ci_equivalent(ci_text: str) -> bool:
    p = str(ROOT / "scripts")
    if p not in sys.path:
        sys.path.insert(0, p)
    try:
        import ci_posture_gate
        return bool(ci_posture_gate.equivalent_ok(ci_text))
    except Exception:  # noqa: BLE001
        return False


def probe_runtime() -> dict[str, Any]:
    """真跑 ToolExecutor: 正常放行 → 姿态降级拦截 → fail-closed 诊断例外 →
    显式恢复 → 租约过期拒绝; 全程核对 registry 调用与证明包因果。"""
    from tuan_cli.core.tool_executor import ToolExecutor

    class _Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    reg = _Reg()
    msgs: list[dict[str, Any]] = []
    ctx = types.SimpleNamespace(session_id="s-gate", workspace="",
                                diagnostic=False)
    ex = ToolExecutor(registry=reg, messages=msgs)

    def call(name: str = "probe") -> str:
        ex.execute_batch([{"id": "t1", "function": {"name": name,
                                                    "arguments": "{}"}}], ctx)
        return str(msgs[-1]["content"]) if msgs else ""

    r: dict[str, Any] = {}
    out1 = call()
    gate = ex._execution_gate  # noqa: SLF001 - 门禁读内部闸门状态做真值核对
    r["gate_constructed"] = gate is not None and gate is not False
    r["normal_allows"] = out1 == "OK" and reg.calls == ["probe"]
    recs = gate.dossier.records() if r["gate_constructed"] else []
    r["decision_and_effect"] = ({"decision", "effect"} <=
                                {x.kind for x in recs})
    r["dossier_ok"] = bool(gate.verify()["ok"]) if r["gate_constructed"] else False

    # 姿态降级: 失血信号来自真实 observe 口 (不是直接改字段)
    gate.observe_bleed("audit_write_failed")
    gate.observe_bleed("probe_timeout")
    r["posture_degraded"] = gate.posture.posture == "degraded"
    out2 = call()
    r["degraded_blocks"] = ("执行决策闸门拦截" in out2
                            and reg.calls == ["probe"]  # dispatch 没有被调用
                            and msgs[-1]["status"] == "denied")
    # degraded 下 benign 工具仍放行 (is_benign 由工具名判定)
    out3 = call("read_file")
    r["degraded_allows_benign"] = out3 == "OK" and "read_file" in reg.calls

    gate.observe_bleed("guard_unwired")
    gate.observe_bleed("isolation_degraded")
    r["posture_fail_closed"] = gate.posture.posture == "fail_closed"
    out4 = call("read_file")
    r["fail_closed_blocks_benign"] = "执行决策闸门拦截" in out4
    ctx.diagnostic = True
    out5 = call("read_file")
    r["fail_closed_allows_diagnostic"] = out5 == "OK"
    ctx.diagnostic = False

    # 恢复必须显式
    gate.recover(reason="人工复核: 审计写入恢复", reviewer="kino-koki",
                    evidence={"audit_write_ok": True, "probe_ok": True, "guard_wired": True,
                       "isolation_backend": "engine", "isolation_ok": True,
                       "evidence_chain_ok": True, "audit_replay_count": 0,
                       "audit_drop_count": 0, "freshness_state": "fresh",
                       "perception_health_status": "healthy",
                       "capability_status": "ready"})
    out6 = call()
    r["recover_allows"] = out6 == "OK" and gate.posture.posture == "normal"
    r["dossier_ok_after"] = bool(gate.verify()["ok"])

    # 租约: 只对显式颁发过的 capability 生效, 过期拒绝且提示续租
    scope = LeaseScope(goal_digest="", workspace="")
    gate.issue_lease("Bash", scope, ttl_s=100, idle_s=100, max_uses=10)
    before = len(reg.calls)
    out7 = call("run_shell")  # args {} -> 无命令, 兜底红线不命中
    r["lease_active_allows"] = out7 == "OK" and len(reg.calls) == before + 1
    # 直接把租约状态推到过期 (使用注入的时钟不可用 -> 通过 reclaim 的 ttl 语义)
    lease = next(iter(gate.leases.active()))
    gate.leases._transition(lease, "expired", "ttl exceeded (gate probe)")  # noqa: SLF001
    before2 = len(reg.calls)
    out8 = call("run_shell")
    r["lease_expired_denied"] = ("执行决策闸门拦截" in out8
                                 and "续租" in out8
                                 and len(reg.calls) == before2)

    # 离线导出复核
    with tempfile.TemporaryDirectory() as d:
        p = str(Path(d) / "dossier.jsonl")
        gate.dossier.export(p)
        offline = verify_dossier(DecisionDossier.load(p), session_id="s-gate")
    r["offline_matches"] = bool(offline["ok"]) and offline["head"] == gate.dossier.head
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def probe_dossier_negative() -> dict[str, Any]:
    """决策证明包负例: 篡改 / 断链 / 乱序 / 回填 / 重放 / 跨会话 / 孤儿效果。"""
    d = DecisionDossier("s1")
    d.append("decision", tool="t", payload={"allowed": True}, ts=1.0)
    d.append("effect", tool="t", payload={"status": "ok"}, ts=2.0)
    d.append("decision", tool="u", payload={"allowed": True}, ts=3.0)
    rs = d.records()
    good = verify_dossier(rs, session_id="s1")
    tam = list(rs)
    tam[1] = DecisionRecord(**{**tam[1].body(), "payload": {"status": "forged"}})
    back = list(rs)
    back[1] = DecisionRecord(**{**back[1].body(), "ts": 0.5})
    orphan = [DecisionRecord(**{**x.body(), "ts": x.ts}) for x in rs
              if not (x.tool == "t" and x.kind == "decision")]
    r = {
        "good_ok": bool(good["ok"]),
        "tamper_red": not verify_dossier(tam)["ok"],
        "chain_break_red": not verify_dossier(rs[:-1] + [rs[0]])["ok"],
        "reorder_red": not verify_dossier(list(reversed(rs)))["ok"],
        "backfill_red": not verify_dossier(back)["ok"],
        "replay_red": not verify_dossier(rs + [rs[-1]])["ok"],
        "cross_session_red": not verify_dossier(rs, session_id="other")["ok"],
        "orphan_effect_red": not verify_dossier(orphan)["ok"],
        "unknown_kind_rejected": d.append("made_up_kind", tool="t") is None,
        "backdated_rejected": d.append("effect", tool="t", ts=0.1) is None,
    }
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="执行决策闸门门禁")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    r = {"wiring": probe_wiring(), "runtime": probe_runtime(),
         "dossier_negative": probe_dossier_negative()}
    missing = [k for k, v in r.items() if not v.get("ok")]
    r["ok"] = not missing
    r["missing"] = missing
    if a.json or a.check:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        for k, v in r.items():
            if k in ("ok", "missing"):
                continue
            print("[%s] %s: %s" % ("OK" if v.get("ok") else "FAIL", k,
                  ", ".join(x for x, ok in v.items() if x != "ok" and ok is False) or "green"))
        print("EXECUTION_GATE_OK" if r["ok"] else "EXECUTION_GATE_FAIL: " + ", ".join(missing))
    return (0 if r["ok"] else 1) if a.check else 0


if __name__ == "__main__":
    raise SystemExit(main())
