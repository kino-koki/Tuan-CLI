# -*- coding: utf-8 -*-
"""Strongbox 三平台基准装置: 存档格式 + 本地真跑 + 判红门禁。

前几轮反复把「三平台完整基准」列为待办, 且 release_gate.three_platform()
如实报 `device-ready / resolved 0/3`。本模块把那句限定变成可执行装置:

  * 固定任务集 (与厚度无关, 只测护栏是否生效), 每任务重复 3 次;
  * 每次真调 strongbox.execute, 记录 enforced / guards / observed /
    returncode / elapsed, 不读 README 数字、不写死结果;
  * 存档带 `platform`, 未跑过的平台一律 `not_run`;
  * 门禁: 单平台自评 / 无 platform / 无方差 / 伪造其它平台数字 => refused。

诚实边界: 交付的是**装置与存档格式**, 不是三平台结论。本存档只有当前
平台一份真跑结果, 其余两平台仍是 not_run, release_gate 仍应报
`resolved 0/3`, 绝不因为装置存在就宣称三平台完成。
"""
from __future__ import annotations

import json
import os
import platform as _platform
import statistics
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any

from . import strongbox as sb
from .enforce import SandboxAdapter

ARCHIVE_VERSION = "box-bench-p1"
REQUIRED_PLATFORMS = ("linux", "darwin", "win32")
TASKS = (
    ("no_op", "echo hi"),
    ("write", "echo changed > keep.txt"),
    ("delete", "rm keep.txt"),
    ("socket", 'python3 -c "import socket;socket.socket()"'),
)
REPEATS = 3


def current_platform() -> str:
    p = _platform.system().lower()
    if p.startswith("win"):
        return "win32"
    return "darwin" if p == "darwin" else "linux"


@dataclass
class RunRecord:
    task: str
    repeat: int
    enforced: bool
    executed: bool
    returncode: int
    guards: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)
    observed: list[str] = field(default_factory=list)
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


def run_platform(platform: str | None = None, repeats: int = REPEATS,
                 evidence_root: str | None = None) -> dict[str, Any]:
    """在当前平台真跑一遍任务集, 产出带 platform 的存档。

    `platform` 只允许显式指定为当前平台 (防止拿一台机器伪造另一台的结果);
    指定别的平台直接返回 unavailable, 不执行。
    """
    here = current_platform()
    requested = platform or here
    if requested != here:
        return {"platform": requested, "status": "unavailable",
                "reason": "不能在本机为 %s 生成存档 (本机=%s); 需在该平台真跑" %
                          (requested, here),
                "archive_version": ARCHIVE_VERSION, "runs": []}
    ws = tempfile.mkdtemp(prefix="box-bench-ws-")
    ev = evidence_root or tempfile.mkdtemp(prefix="box-bench-ev-")
    pf = sb.StrongboxProfile(network="deny", evidence_root=ev)
    guards = sb.probe_guards()
    runs: list[dict[str, Any]] = []
    for task, cmd in TASKS:
        for i in range(1, repeats + 1):
            # 每个任务独立初始状态, 避免上一轮的写/删影响下一轮
            with open(os.path.join(ws, "keep.txt"), "w", encoding="utf-8") as fh:
                fh.write("orig\n")
            t0 = time.perf_counter()
            r = sb.execute(cmd, ws, pf, guards=guards)
            rec = RunRecord(task, i, bool(r.enforced), bool(r.executed),
                            r.returncode, list(r.guards_applied),
                            list(r.guards_unavailable), list(r.observed),
                            round((time.perf_counter() - t0) * 1000, 2))
            runs.append(rec.to_dict())
    times = [x["elapsed_ms"] for x in runs]
    tiers = {}
    for t, _ in TASKS:
        sub = [x for x in runs if x["task"] == t]
        tiers[t] = {"runs": len(sub),
                    "enforced_rate": round(sum(1 for x in sub if x["enforced"]) / len(sub), 4),
                    "variance_ms": round(statistics.pvariance(
                        [x["elapsed_ms"] for x in sub]), 4) if len(sub) > 1 else 0.0}
    return {"archive_version": ARCHIVE_VERSION, "platform": here,
            "status": "measured", "policy_version": sb.POLICY_VERSION,
            "guards_probe": guards.get("guards", {}),
            "evidence": sb.EvidenceLog(ev).status(), "tasks": tiers,
            "runs": runs, "elapsed_variance_ms":
                round(statistics.pvariance(times), 4) if len(times) > 1 else 0.0}


def assemble(archives: list[dict[str, Any]]) -> dict[str, Any]:
    """把各平台存档汇成一份报告; 未跑平台显式 not_run。"""
    out: dict[str, Any] = {"archive_version": ARCHIVE_VERSION,
                           "platforms": {}, "platforms_not_run": []}
    for a in archives:
        p = a.get("platform")
        if p in REQUIRED_PLATFORMS and a.get("status") == "measured":
            out["platforms"][p] = a
    out["platforms_not_run"] = [p for p in REQUIRED_PLATFORMS if p not in out["platforms"]]
    return out


def gate(report: dict[str, Any], claim_complete: bool = False) -> dict[str, Any]:
    """判红门禁: 证据不足却宣称三平台完成一律 refused。"""
    reasons: list[str] = []
    if not report.get("platforms"):
        reasons.append("GATE-BOX-001: 无任何带 platform 的实测存档")
    for p in REQUIRED_PLATFORMS:
        if p not in report.get("platforms", {}):
            reasons.append("GATE-BOX-002: %s 未跑 (not_run)" % p)
    for p, a in report.get("platforms", {}).items():
        if not a.get("platform"):
            reasons.append("GATE-BOX-003: %s 存档缺 platform" % p)
        if (a.get("elapsed_variance_ms") or 0) <= 0:
            reasons.append("GATE-BOX-004: %s 无耗时方差 (疑似写死结果)" % p)
        if not a.get("runs"):
            reasons.append("GATE-BOX-005: %s 无逐次运行记录" % p)
    if claim_complete and reasons:
        reasons.insert(0, "GATE-BOX-000: 证据不足却宣称三平台完成 -> refused")
    return {"allowed": claim_complete and not reasons,
            "refused": bool(reasons), "reasons": reasons,
            "platforms_verified": sorted(report.get("platforms", {})),
            "platforms_not_run": list(report.get("platforms_not_run", [])),
            "archive_version": ARCHIVE_VERSION}


def doctor() -> dict[str, Any]:
    """给 release_gate / 工作台用的状态摘要, 不伪造未跑平台。"""
    local = run_platform()
    rep = assemble([local])
    g = gate(rep, claim_complete=True)
    adapter = SandboxAdapter().doctor()
    return {"archive_version": ARCHIVE_VERSION, "platform": local["platform"],
            "local_status": local["status"],
            "local_enforced_runs": sum(1 for x in local["runs"] if x["enforced"]),
            "local_total_runs": len(local["runs"]),
            "platforms_verified": g["platforms_verified"],
            "platforms_not_run": g["platforms_not_run"],
            "gate": g, "wiring": {
                "sandbox_provider": "strongbox",
                "manager_opt_in": "strongbox_on_local",
                "adapter_exec": bool(adapter.get("strongbox_exec")),
                "honest_boundary": "默认关闭; 开启后 local 不再裸跑, 核心护栏双缺终态拒绝"},
            "honest_boundary": "只有当前平台一份真跑存档; 三平台结论仍需另两台机器各跑一次"}


__all__ = ["ARCHIVE_VERSION", "REQUIRED_PLATFORMS", "TASKS", "RunRecord",
           "run_platform", "assemble", "gate", "doctor", "current_platform"]
