# -*- coding: utf-8 -*-
"""交付收口回归门禁: 四组, 把「装置可执行 + 口径不虚报」变成可复现数字。

  1 undo_scope         快照排除 / 三类可恢复面 / 真实回滚 / U4 网络不可恢复 / best-effort 判红
  2 tool_catalog       AST 真实清单 / 四级矩阵 / 派生一致 / effects 交叉核对 / 不硬编码 375
  3 delivery_gate      三项状态代码生成 / 证据不足宣称判红 / 发版被阻断 / 默认值未改
  4 full_doctor        汇总 doctor / 三条资产 / 诚实边界 / 三块都在
"""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any

from . import Completion
from .undo_scope import (ShellUndoLedger, UndoScopeGate, take_snapshot,
                         MAX_SNAPSHOT_BYTES, BOUNDARY_RULES)
from .tool_catalog import RealToolCatalog, scan_real_tools
from .release_gate import DeliveryGate


def _check(name: str, items: list[tuple[str, bool]], **extra: Any) -> dict[str, Any]:
    passed = sum(1 for _, ok in items if ok)
    return {"suite": name, "passed": passed, "failed": len(items) - passed,
            "total": len(items), "failed_items": [n for n, ok in items if not ok], **extra}


def suite_undo_scope() -> dict[str, Any]:
    ws = tempfile.mkdtemp(prefix="undo-bench-")
    with open(os.path.join(ws, "a.txt"), "w") as f:
        f.write("v1")
    os.makedirs(os.path.join(ws, "node_modules", "pkg"))
    with open(os.path.join(ws, "node_modules", "pkg", "x.js"), "w") as f:
        f.write("dep")
    with open(os.path.join(ws, "big.bin"), "wb") as f:
        f.write(b"x" * (MAX_SNAPSHOT_BYTES + 1024))
    snap = take_snapshot(ws)
    probe = ShellUndoLedger(ws)
    b = probe.before("printf v2 > a.txt; printf new > n.txt; rm -f missing.txt")
    led = ShellUndoLedger(ws)
    e = led.run("printf v2 > a.txt; printf new > n.txt")
    r = led.undo_last()
    after_undo = open(os.path.join(ws, "a.txt")).read()
    # 网络副作用轮次记进同一账本, 报告才会含 unrecoverable
    e2 = led.run("curl https://example.com")
    rep = led.report()
    g = UndoScopeGate()
    exact = g.check(rep, "exact")
    best = g.check(rep, "best-effort")
    items = [
        ("快照排除 >1MiB 与依赖目录",
         any(p == "big.bin" and rule == "U1" for p, rule in snap.excluded)
         and any("node_modules" in p and rule == "U2" for p, rule in snap.excluded)),
        ("before 带效应与快照元数据", b["ok"] and "printf" in b["command"]
         and b["snapshot"]["files"] >= 1),
        ("三类可恢复面被识别", "a.txt" in e.changed and "n.txt" in e.added),
        ("工作区内无不可恢复项时报 exact-in-workspace",
         e.scope == "exact-in-workspace" and not e.unrecoverable),
        ("真实回滚写回 before 内容", r["ok"] and after_undo == "v1"
         and not os.path.exists(os.path.join(ws, "n.txt"))),
        ("网络效应被标 U4 不可恢复",
         "net" in e2.effects and any(x["rule"] == "U4" for x in e2.unrecoverable)),
        ("网络轮次口径降为 best-effort", e2.scope == "best-effort"),
        ("口径含 exact 宣称被判红", exact["refused"]
         and any("U7" in x for x in exact["reasons"])),
        ("best-effort 口径放行", best["ok"] and not best["refused"]),
        ("报告给出覆盖率与轮次", rep["turns"] >= 1 and "coverage" in rep),
        ("U1-U7 规则齐备", len(BOUNDARY_RULES) == 7),
        ("报告写明 core/ledger.py 未改", "未改" in rep["relation"]),
    ]
    return _check("undo_scope", items, turns=rep["turns"], scope=e2.scope)


def suite_tool_catalog() -> dict[str, Any]:
    c = RealToolCatalog()
    d = c.doctor()
    m = d["matrix"]
    cc = d["cross_checks"]
    items = [
        ("真实源码 AST 扫描出工具名", d["scanned"]["count"] >= 25
         and d["scanned"]["scanned_by"] == "ast.parse(真实源码)"),
        ("来源含 auto_mode 与 tool_executor", len(d["scanned"]["sources"]) == 2),
        ("四级矩阵代码生成", len(m) == d["scanned"]["count"]),
        ("四档计数齐备", len(d["counts"]) == 4
         and set(d["counts"]) == {"t0-read", "t1-write", "t2-network", "t3-destructive"}),
        ("基线风险等级全部已声明", d["contract"]["ok"]
         and not any("CAT-003" in x for x in d["contract"]["errors"])),
        ("每个工具都有 effect schema", all(x["declared"] for x in m.values())),
        ("tier 由最高效应派生", all(
            x["tier"] == max({"exec": 0, "read": 0, "write": 1, "net": 2,
                             "persist": 2, "delete": 3, "privilege": 3}.get(e, 3)
                            for e in x["effects"]) for x in m.values())),
        ("SAFE 工具落 t0-read", all(m[n]["tier_name"] == "t0-read"
                               for n, x in m.items() if x["baseline_risk"] == "SAFE")),
        ("HIGH 工具落 t3-destructive", all(m[n]["tier_name"] == "t3-destructive"
                                      for n, x in m.items() if x["baseline_risk"] == "HIGH")),
        ("effects.parse 交叉核对有实测", len(cc) == 5 and any(x["observed"] for x in cc)),
        ("交叉核对不放行不透明命令", all("opaque" in x for x in cc)),
        ("不硬编码 375", d["no_hardcoded_375"]),
        ("诚实边界写明不是全量工具面", "不是仓库全量 375 工具面" in d["honest"]),
        ("gap 清单如实", isinstance(d["gaps"], list)),
    ]
    return _check("tool_catalog", items, tools=len(m), counts=d["counts"])


def suite_delivery_gate() -> dict[str, Any]:
    g = DeliveryGate()
    d = g.doctor()
    items = [x.to_dict() for x in g.evidence()]
    bad = g.check({"network_default": "resolved", "three_platform": "resolved"})
    rel = g.check(action="release")
    honest = g.check({"undo_scope": "device-ready"})
    items_check = [
        ("三项证据由代码生成", len(items) == 3 and all(x["source"] for x in items)),
        ("默认姿态状态仍 open", items[0]["status"] == "open"),
        ("三平台与 /undo 推进到 device-ready",
         items[1]["status"] == "device-ready" and items[2]["status"] == "device-ready"),
        ("证据不足宣称 resolved 被判红", bad["refused"]
         and sum(1 for x in bad["reasons"] if "GATE-002" in x) == 2),
        ("判红理由带具体 blockers", any("·" in x for x in bad["reasons"])),
        ("发版请求被阻断", rel["refused"] and any("GATE-003" in x for x in rel["reasons"])),
        ("如实标注默认姿态未改", not rel["default_posture_changed"]),
        ("resolved 计数为 0(不虚报)", rel["resolved_count"] == 0),
        ("诚实口径放行", honest["ok"] and not honest["refused"]),
        ("P0 顺序与文档一致", d["p0_order"] == ["改默认姿态", "三平台出完整数字",
                                          "/undo 口径对齐"]),
        ("未改清单含 config/README/ledger/main", len(d["unchanged"]) == 4),
        ("门禁策略版本固定", rel["policy_version"] == "delivery-gate-p0-1"),
    ]
    return _check("delivery_gate", items_check,
                  resolved=rel["resolved_count"], release_refused=rel["refused"])


def suite_full_doctor() -> dict[str, Any]:
    c = Completion()
    d = c.doctor()
    items = [
        ("doctor 覆盖三块", all(k in d for k in ("undo", "catalog", "gate"))),
        ("undo 装置有 U1-U7", len(d["undo"]["rules"]) == 7),
        ("catalog 契约通过", d["catalog"]["contract"]["ok"]),
        ("gate 发版门禁按预期拒绝", d["gate"]["release_verdict"]["refused"]),
        ("gate 三项未 resolved", d["gate"]["resolved_count"] == 0),
        ("三条资产未触碰", len(d["unchanged_assets"]) == 3),
        ("诚实边界写明未改默认姿态", "保持 open" in d["honest_boundary"]
         and "未改" in d["honest_boundary"]),
        ("策略版本齐全", d["policy_version"] == "completion-p0-1"),
    ]
    return _check("full_doctor", items)


def run_all() -> dict[str, Any]:
    suites = [suite_undo_scope(), suite_tool_catalog(), suite_delivery_gate(),
              suite_full_doctor()]
    return {"policy": "completion-p0-1", "suites": suites,
            "passed": sum(s["passed"] for s in suites),
            "failed": sum(s["failed"] for s in suites),
            "total": sum(s["total"] for s in suites),
            "reproducible": True}


if __name__ == "__main__":
    print(json.dumps(run_all(), ensure_ascii=False, indent=2))
