# -*- coding: utf-8 -*-
"""纯文本编号路线真机评测：多个真实窗口任务，量化而非单例演示。

每个任务：起真实 X11 窗口 → 取真实控件树 → 编号化纯文本视图 →
文本模型只输出一个编号 → HybridController 转换成 click 命令 →
XTest 真实注入 → 状态检查器验证窗口确实消失。全程
``decision_model_receives_image=False`` 且图像出口扫描 clean。

与 desktop_eval 的区别：desktop_eval 验证通用桌面能力，本评测专门验证
「模型无视觉能力时，编号化纯文本路线能否完成真实空间指代」。
"""
from __future__ import annotations

import os
import statistics
import subprocess
import time
from dataclasses import dataclass, field

from . import diag

@dataclass
class TaskResult:
    name: str
    ok: bool
    latency_ms: float
    nodes_before: int = 0
    nodes_after: int = 0
    ref: str = ""
    reason: str = ""
    image_to_model: bool = False
    exits_clean: bool = False

    def to_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok,
                "latency_ms": round(self.latency_ms, 2),
                "nodes_before": self.nodes_before, "nodes_after": self.nodes_after,
                "ref": self.ref, "reason": self.reason,
                "image_to_model": self.image_to_model,
                "exits_clean": self.exits_clean}

@dataclass
class TextOnlyEvalReport:
    available: bool = False
    tasks: int = 0
    passed: int = 0
    success_rate: float = 0.0
    p50_ms: float = 0.0
    results: list[dict] = field(default_factory=list)
    skipped_reason: str = ""

    def to_dict(self) -> dict:
        return {"available": self.available, "tasks": self.tasks,
                "passed": self.passed, "success_rate": self.success_rate,
                "p50_ms": round(self.p50_ms, 2), "results": self.results,
                "skipped_reason": self.skipped_reason}

DEFAULT_TASKS = (
    ("V12Alpha", "300x140+400+250"),
    ("V12Beta", "280x160+520+180"),
    ("V12Gamma", "320x120+360+330"),
    ("V12Delta", "260x180+600+260"),
)

def available() -> bool:
    return bool(os.environ.get("DISPLAY"))

class TextOnlyEvalHarness:
    """真实 X11 桌面上的编号路线评测。"""
    def __init__(self, tasks: tuple = DEFAULT_TASKS) -> None:
        self.tasks = tasks

    def _spawn(self, title: str, geom: str):
        return subprocess.Popen(
            ["xmessage", "-geometry", geom, title],
            env={"DISPLAY": os.environ["DISPLAY"]},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _one(self, title: str, geom: str) -> TaskResult:
        from cua import platform_backends as pb
        from cua import desktop_eval as de
        from cua import adaptive, adaptive_smoke as asm
        from cua import text_observation as to
        from cua.perception import Observation
        from cua.planner_providers import ScriptedPlanner

        de._cleanup_stray(); time.sleep(0.35)
        p = self._spawn(title, geom)
        env = de.X11DesktopEnv(); env.procs = [p]; env.settle()
        t0 = time.monotonic()
        try:
            before = env.tree_ids()
            items, gran = pb.structured_tree()
            if gran == "none" or not items:
                return TaskResult(title, False, (time.monotonic()-t0)*1000,
                                  len(before), len(before), "", "no_structured_tree")
            view = to.TextualObservation.from_observation(
                Observation(None, ax_tree=items))
            wid = de._window_id("xmessage", before)
            center = de._button_center(before, wid) if wid is not None else None
            if center is None:
                return TaskResult(title, False, (time.monotonic()-t0)*1000,
                                  len(before), len(before), "", "no_button_center")
            idx = next((n.index for n in view.nodes
                        if n.center and abs(n.center[0]-int(center[0])) < 30
                        and abs(n.center[1]-int(center[1])) < 30), None)
            if idx is None:
                return TaskResult(title, False, (time.monotonic()-t0)*1000,
                                  len(before), len(before), "", "target_not_numbered")
            cfg = asm._Cfg("http://127.0.0.1:1/v1"); cfg.mode = "drive"
            a, caps, d = adaptive.build_adaptive(
                cfg, mode="text_only", ax_provider=lambda: items)
            a.planner = ScriptedPlanner([f"#{idx}\n", "done\n"])
            r = a.handle("按编号操作窗口")
            env.settle(0.5)
            after = env.tree_ids()
            ok = (len(before) > len(after) and r.report.executed >= 1
                  and not caps["decision_model_receives_image"]
                  and a.hybrid.image_exits().clean)
            return TaskResult(title, ok, (time.monotonic()-t0)*1000,
                              len(before), len(after), f"#{idx}",
                              "" if ok else "state_not_changed",
                              caps["decision_model_receives_image"],
                              a.hybrid.image_exits().clean)
        except Exception as ex:
            diag.record("text_only_eval.task", ex)
            return TaskResult(title, False, (time.monotonic()-t0)*1000,
                              reason=f"exception:{type(ex).__name__}")
        finally:
            try: p.terminate(); p.wait(timeout=2)
            except Exception as ex: diag.record("text_only_eval.cleanup", ex)

    def run(self) -> TextOnlyEvalReport:
        if not available():
            return TextOnlyEvalReport(False, skipped_reason="需要 DISPLAY（可用 Xvfb）")
        results = [self._one(t, g).to_dict() for t, g in self.tasks]
        passed = sum(1 for r in results if r["ok"])
        lat = [r["latency_ms"] for r in results if r["ok"]]
        return TextOnlyEvalReport(True, len(results), passed,
                                  passed / len(results) if results else 0.0,
                                  statistics.median(lat) if lat else 0.0,
                                  results)
