#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行姿态信号桥门禁 (v63) —— 证明「安全子系统失血 → 自动制动」不是口号。

v62 把 ExecutionGate 接进了 ToolExecutor 主链, 但姿态预算的触发口只有显式的
``observe_bleed`` —— 真实审计写失败 / 隔离降级不会自动流进来, 制动器等于空转。
v63 的 ``ingest_runtime_signals`` 从 ``core/runtime_posture`` 的**只读探测**搬运
增量。本门禁通过 monkeypatch 真实信号源 (而不是手敲 observe_bleed) 验证:

* 正常读数为 0 → 不产生误报、不收紧;
* 审计失败计数上升 → 姿态自动升级并**真的拦住 ToolExecutor 的 dispatch**;
* 水位去重 → 同一计数不会被重复计入失血预算;
* 探测抛错 → fail-soft, 不伪造成失血;
* 决策证明包仍可离线复核, 且 ``--verify`` CLI 与内存链结论一致;
* 并发裁决不撕裂证明包 (只读并行路径的真实形态)。

用法::
    python scripts/check_runtime_bridge.py --json
    python scripts/check_runtime_bridge.py --check   # CI (rc=1 判红)
"""
from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import tempfile
import threading
import types
from pathlib import Path
from typing import Any

logging.disable(logging.CRITICAL)
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.core import runtime_posture as rp  # noqa: E402
from tuan_cli.core.execution_gate import ExecutionGate  # noqa: E402
from tuan_cli.core.tool_executor import ToolExecutor  # noqa: E402


def _read(rel: str) -> str:
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def probe_wiring() -> dict[str, Any]:
    txt = _read("tuan_cli/core/execution_gate.py")
    items = {
        "bridge_method": "def ingest_runtime_signals" in txt,
        "runtime_posture_source": "from . import runtime_posture" in txt,
        "called_in_before_tool": ("self.ingest_runtime_signals(" in txt
                                 and "每次裁决前同步真实安全子系统读数" in txt),
        "watermark_dedup": "_signal_watermark" in txt and "_signals_seen" in txt,
        "reentrant_lock": "threading.RLock" in txt and "with self._lock" in txt,
        "throttled_backend_probe": "_signal_probe_interval" in txt,
        "fail_soft": "探测失败一律返回空" in txt,
        "offline_cli": "--verify" in _read("tuan_cli/core/decision_dossier.py"),
        "gate_script": (ROOT / "scripts/check_runtime_bridge.py").is_file(),
        "tests": (ROOT / "tests/test_runtime_bridge.py").is_file(),
        "docs": (ROOT / "docs/runtime-bridge.md").is_file()
            and "runtime-bridge.md" in _read("docs/README.md"),
        "day1_group": '"bridge"' in _read("scripts/day1_verify.py"),
        "cua_ci_step": "check_runtime_bridge.py" in _read("scripts/cua_ci.sh"),
        "ci_gate": "check_runtime_bridge.py" in _read(".github/workflows/ci.yml")
            or ("check_runtime_bridge.py" in _read("scripts/fixes/ci-final.yml")
                and _ci_equivalent(_read(".github/workflows/ci.yml"))),
        "changelog": "v63" in _read("CHANGELOG.md"),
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


def probe_real_brake() -> dict[str, Any]:
    """真跑 ToolExecutor: 信号源涨了 → 不碰 observe_bleed → dispatch 自动被拦。"""
    class Reg:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def dispatch(self, name: str, args: Any, ctx: Any) -> str:
            self.calls.append(name)
            return "OK"

    orig = (rp.audit_failures, rp.audit_replayed, rp.audit_dropped,
            rp.effective_isolation_backend)
    counter = {"n": 0}
    try:
        rp.audit_failures = lambda: counter["n"]
        rp.audit_replayed = lambda: 0
        rp.audit_dropped = lambda: 0
        rp.effective_isolation_backend = lambda: ("bwrap", True, "auto")

        reg = Reg()
        msgs: list[dict[str, Any]] = []
        ctx = types.SimpleNamespace(session_id="s-bridge", workspace="",
                                    diagnostic=False)
        ex = ToolExecutor(registry=reg, messages=msgs)

        def call() -> None:
            ex.execute_batch([{"id": "t", "function": {
                "name": "custom_probe", "arguments": "{}"}}], ctx)

        r: dict[str, Any] = {}
        call()
        gate = ex._execution_gate  # noqa: SLF001
        r["clean_no_false_bleed"] = (reg.calls == ["custom_probe"]
                                     and gate.posture.posture == "normal"
                                     and gate.verify()["ok"])

        # 真实信号源上涨: 审计写失败 2 次 (权重 3, 一次即 >= degraded_at=4? 不,
        # 一次 3 分 < 4; 两次 = 6 >= 4 → degraded)。这里用 2 验证自动升级。
        counter["n"] = 2
        call()
        r["auto_degraded"] = gate.posture.posture == "degraded"
        r["brake_without_manual_observe"] = ("执行决策闸门拦截" in str(msgs[-1]["content"])
                                             and reg.calls == ["custom_probe"]
                                             and msgs[-1]["status"] == "denied")
        r["signals_seen"] = any("audit_write_failed" in s for s in gate.signals_seen)

        # 水位去重: 计数不变, 再来一次不应再追加失血 / 姿态记录
        n_posture_records = len([x for x in gate.dossier.records()
                                 if x.kind == "posture_change"])
        call()
        r["watermark_dedup"] = len([x for x in gate.dossier.records()
                                    if x.kind == "posture_change"]) == n_posture_records

        # 计数继续涨 → 继续升级到 fail_closed (3+3+4 >= 9)
        counter["n"] = 3
        call()
        r["escalates_to_fail_closed"] = gate.posture.posture == "fail_closed"
        ctx.diagnostic = True
        call()
        r["fail_closed_allows_diagnostic"] = str(msgs[-1]["content"]) == "OK"
        ctx.diagnostic = False

        r["dossier_ok"] = bool(gate.verify()["ok"])
        # 离线 CLI 复核
        with tempfile.TemporaryDirectory() as d:
            p = str(Path(d) / "dossier.jsonl")
            gate.dossier.export(p)
            v = subprocess.run([sys.executable, "-m",
                                "tuan_cli.core.decision_dossier", "--verify", p,
                                "--session", "s-bridge"],
                               cwd=str(ROOT), capture_output=True, text=True,
                               timeout=120)
        r["offline_cli_ok"] = v.returncode == 0 and "DOSSIER_VERIFY_OK" in v.stdout
    finally:
        (rp.audit_failures, rp.audit_replayed, rp.audit_dropped,
         rp.effective_isolation_backend) = orig
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def probe_fail_soft_and_concurrency() -> dict[str, Any]:
    orig = (rp.audit_failures, rp.audit_replayed, rp.audit_dropped,
            rp.effective_isolation_backend)
    try:
        def boom() -> int:
            raise RuntimeError("probe unavailable")

        rp.audit_failures = boom
        rp.audit_replayed = boom
        rp.audit_dropped = boom
        rp.effective_isolation_backend = lambda: ("bwrap", True, "auto")
        g = ExecutionGate("s-failsoft", workspace="")
        ctx = types.SimpleNamespace(session_id="s-failsoft", workspace="",
                                    diagnostic=False)
        d = g.before_tool("custom_probe", "{}", ctx)
        r: dict[str, Any] = {
            "probe_error_not_faked_as_bleed": (d.allowed and d.posture == "normal"
                                               and not g.signals_seen),
        }
        # 并发裁决: 16 线程同时 before_tool + after_tool, 证明包不得撕裂
        concurrency_gate = ExecutionGate("s-par", workspace="")
        errs: list[str] = []

        def worker(i: int) -> None:
            try:
                v = concurrency_gate.before_tool("read_file", "{}", ctx)
                if not v.allowed:
                    errs.append("unexpected deny")
                concurrency_gate.after_tool("read_file", "OK")
            except Exception as exc:  # noqa: BLE001
                errs.append(type(exc).__name__)

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        recs = concurrency_gate.dossier.records()
        decisions = sum(1 for x in recs if x.kind == "decision")
        effects = sum(1 for x in recs if x.kind == "effect")
        r["concurrent_no_error"] = not errs
        r["concurrent_counts"] = decisions == 16 and effects == 16
        r["concurrent_chain_ok"] = bool(concurrency_gate.verify()["ok"])
    finally:
        (rp.audit_failures, rp.audit_replayed, rp.audit_dropped,
         rp.effective_isolation_backend) = orig
    r["ok"] = all(v for k, v in r.items() if k != "ok")
    return r


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="运行姿态信号桥门禁")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    r = {"wiring": probe_wiring(), "real_brake": probe_real_brake(),
         "fail_soft_concurrency": probe_fail_soft_and_concurrency()}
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
        print("RUNTIME_BRIDGE_OK" if r["ok"] else "RUNTIME_BRIDGE_FAIL: " + ", ".join(missing))
    return (0 if r["ok"] else 1) if a.check else 0


if __name__ == "__main__":
    raise SystemExit(main())
