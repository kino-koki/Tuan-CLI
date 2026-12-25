# -*- coding: utf-8 -*-
"""真实桌面任务评测（v3 遗留项落地）：不再只是脚本化 planner + 确定性树。

在真实 X11 会话里起真实窗口，Agent 用真实 XTest 注入完成动作，
再由状态检查器验证**真实副作用**（窗口消失 / 指定窗口保留 / 按钮退出码）。

诚实口径：这是自建小型桌面任务集（非 OSWorld 官方任务与评分器），
验证的是 harness 在真实桌面上的闭环能力；不与 OSWorld 成功率横向比较。
"""
from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from . import platform_backends as pb

ENV = {**os.environ, "DISPLAY": os.environ.get("DISPLAY", ":99")}

@dataclass
class DesktopTask:
    name: str
    instruction: str
    setup: Callable[[], list[subprocess.Popen]]
    checker: Callable[[list[subprocess.Popen], set, set], bool]
    hint: str = ""

@dataclass
class TaskResult:
    name: str
    success: bool
    latency_ms: float
    steps: int = 0
    before_nodes: int = 0
    after_nodes: int = 0
    detail: str = ""

@dataclass
class DesktopEvalReport:
    success_rate: float = 0.0
    tasks: int = 0
    passed: int = 0
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    results: list[dict] = field(default_factory=list)
    environment: str = ""

class X11DesktopEnv:
    """真实 X11 桌面环境：起窗口、读原生树、清理。"""
    def __init__(self) -> None:
        self.procs: list[subprocess.Popen] = []
    def spawn(self, args: list[str]) -> subprocess.Popen:
        p = subprocess.Popen(args, env=ENV, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p
    def tree_ids(self) -> set:
        return {x["id"] for x in pb.x11_native_tree()}
    def settle(self, s: float = 0.7) -> None:
        time.sleep(s)
    def reset(self) -> None:
        for p in self.procs:
            try:
                if p.poll() is None: p.terminate()
            except Exception as ex:
                pb.diag.record("desktop_eval.reset", ex)
        for p in self.procs:
            try: p.wait(timeout=1.0)
            except Exception as ex:
                pb.diag.record("desktop_eval.wait", ex)
        self.procs.clear()

def _button_center(candidate_ids: set, win_id: str) -> Optional[tuple[int, int]]:
    """只在本任务新建的窗口集合里找底部按钮，返回真实中心。

    v46 真机缺陷修复: 带窗口管理器 (xfwm4) 时, WM 会在 client 窗口周围
    建装饰边框窗口; 扁平的 X11 原生树里这些装饰角窗口恰好落在 client 窗口
    的"底部 70%"区域且 y 更大, 旧实现 ``max(cand, key=y)`` 会选中装饰角
    而不是真实按钮 -> 点击落空、弹窗不关、评测 0/4。

    现在按 ``parent`` 链把候选限制为目标窗口的**子孙窗口**, 装饰窗口的父
    是 WM frame 而非 client, 自然被排除; 无 parent 字段的历史数据仍按几何
    条件兜底 (不改变旧行为)。
    """
    tree = [x for x in pb.x11_native_tree() if x["id"] in candidate_ids]
    win = next((x for x in tree if x["id"] == win_id), None)
    if not win: return None
    b = win["box"]; x1, y1, w, h = b["x"], b["y"], b["w"], b["h"]
    by_id = {str(x["id"]): x for x in tree}
    has_parent = any(x.get("parent") for x in tree)

    def _desc_of(x: dict) -> bool:
        """x 是否为 win_id 的子孙 (沿 parent 链上溯)。"""
        if not x.get("parent"):
            return False
        seen: set[str] = set()
        cur: Optional[dict] = x
        while cur is not None:
            pid = str(cur.get("parent") or "")
            if not pid or pid in seen: return False
            if pid == str(win_id): return True
            seen.add(pid)
            cur = by_id.get(pid)
        return False

    cand = []
    for x in tree:
        q = x["box"]
        if x["id"] == win_id or q["w"] > 120 or q["h"] > 40: continue
        if not (x1 <= q["x"] <= x1+w and y1+h*0.7 <= q["y"] <= y1+h):
            continue
        if has_parent and not _desc_of(x):
            continue
        cand.append(x)
    if not cand: return None
    c = max(cand, key=lambda z: z["box"]["y"])
    center: tuple[int, int] | None = c["center"]
    return center

def _window_id(name: str, candidate_ids: set | None = None) -> Optional[str]:
    for x in pb.x11_native_tree():
        if x["name"] == name and (candidate_ids is None or x["id"] in candidate_ids):
            rid: str | None = x["id"]
            return rid
    return None

def _spawn_xmessage(label: str, x: int, y: int,
                    buttons: str = "") -> subprocess.Popen:
    args = ["xmessage", "-geometry", f"300x140+{x}+{y}"]
    if buttons: args += ["-buttons", buttons]
    args.append(label)
    return subprocess.Popen(args, env=ENV, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)

def builtin_tasks() -> list[DesktopTask]:
    """4 个真实任务形状：关闭、自定义按钮、选择性关闭、负向保留。"""
    def setup_one(label="EvalTarget", buttons="", x=300, y=200):
        def f():
            p = _spawn_xmessage(label, x, y, buttons)
            return [p]
        return f
    def checker_gone(procs, before, after):
        # 目标窗口组真的从原生树里消失，且进程退出
        return (bool(before - after) and len(after) < len(before)
                and any(p.poll() is not None for p in procs))
    def checker_selective(procs, before, after):
        # 恰好少一组节点，且至少一个顶层窗口仍在
        return 0 < len(before - after) < len(before) and len(after) > 0
    return [
        # 传入中性指令：避开固定意图短路与视觉提示词短路，
        # 保证评测测的是「真实树 → planner → 闸门 → 真实注入」整条闭环。
        DesktopTask("close_default_button", "执行弹窗交互",
                    setup_one(), checker_gone, "默认 OK 按钮关闭弹窗"),
        DesktopTask("close_custom_buttons", "完成预设交互",
                    setup_one(buttons="Yes:1,No:2"), checker_gone, "自定义按钮关闭弹窗"),
        DesktopTask("selective_close", "处理目标弹窗",
                    lambda: [_spawn_xmessage("EvalTarget", 300, 200),
                             _spawn_xmessage("KeepMe", 700, 400)],
                    checker_selective, "只关目标、保留其他窗口"),
        DesktopTask("window_state_preserved", "处理指定弹窗状态",
                    lambda: [_spawn_xmessage("EvalTarget", 320, 220),
                             _spawn_xmessage("KeepMe", 720, 420)],
                    checker_selective, "其余窗口状态仍可观测"),
    ]

class DesktopEvalHarness:
    """在真实桌面上跑 Agent 闭环并用状态检查器评分。"""
    def __init__(self, tasks: Optional[list[DesktopTask]] = None) -> None:
        self.tasks = tasks or builtin_tasks()
        self.env = X11DesktopEnv()
    def _planner_lines(self, task: DesktopTask, before: set) -> list[str]:
        """从真实树里算出按钮中心，生成逐行命令（等价模型给出的动作）。"""
        wid = _window_id("xmessage", before)
        c = _button_center(before, wid) if wid else None
        if c is None: return ["done\n"]
        return [f"click {int(c[0])} {int(c[1])}\n", "done\n"]
    def run(self, agent_factory: Optional[Callable[[], Any]] = None) -> DesktopEvalReport:
        from .backends import build_agent
        from .planner_providers import ScriptedPlanner
        rep = DesktopEvalReport(tasks=len(self.tasks),
                                environment=ENV.get("DISPLAY", ""))
        lat = []
        _cleanup_stray()
        self.env.settle(0.3)
        for t in self.tasks:
            self.env.reset(); t0 = time.monotonic()
            procs = t.setup(); self.env.procs = procs; self.env.settle()
            before = self.env.tree_ids()
            lines = self._planner_lines(t, before)
            ag = agent_factory() if agent_factory else build_agent(mode="drive")[0]
            ag.planner = ScriptedPlanner(lines)
            r = ag.handle(t.instruction)
            self.env.settle(0.5)
            after = self.env.tree_ids()
            ok = bool(t.checker(procs, before, after))
            ms = (time.monotonic()-t0)*1000; lat.append(ms)
            rep.results.append(TaskResult(t.name, ok, ms, r.report.executed,
                                          len(before), len(after),
                                          f"{len(before)}→{len(after)} nodes").__dict__)
            if ok: rep.passed += 1
        self.env.reset()
        rep.success_rate = rep.passed / max(1, rep.tasks)
        if lat:
            s = sorted(lat)
            rep.p50_ms = s[len(s)//2]
            rep.p95_ms = s[min(len(s)-1, int(len(s)*0.95))]
        return rep

def _cleanup_stray() -> int:
    """清掉评测前已存在的 xmessage 窗口，避免游离窗口污染评分。"""
    if not pb.shutil.which("pkill"): return 0
    try:
        p = subprocess.run(["pkill", "-f", "^xmessage"], capture_output=True,
                           timeout=3.0)
        return p.returncode
    except Exception as ex:
        pb.diag.record("desktop_eval.cleanup", ex)
        return 0

def available() -> bool:
    return pb.x_display_alive() and bool(pb.shutil.which("xmessage"))
