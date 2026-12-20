# -*- coding: utf-8 -*-
"""长程驱动 loop 模式测试 —— LoopGuard / LoopDriver / DriveStore。

覆盖:
  * LoopGuard: 错误循环 (输出停滞/动作停滞/振荡) vs 正确 loop (产物增长/指标推进/
    完成标记) 的判别, 以及纠偏指令生成。
  * LoopDriver: 时间硬上限 / 预算硬上限 / 取消 / 纠偏升级 / 完成标记 五条收尾路径,
    以及产物基线差集 (新增文件才计产物, 缓存抖动不计)。
  * DriveStore: manifest 创建/更新/读取/列表/取消请求的往返一致。

设计约束: 全部用 stub agent + 可注入 clock, 不依赖真实模型 / 网络 / 长时间等待。
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from tuan_cli.core.loop_guard import (
    LoopCheck,
    LoopGuard,
    LoopVerdict,
    TurnObservation,
    output_signature,
)
from tuan_cli.core.loop_driver import LoopDriver
from tuan_cli.core.drive_store import DriveStore


# ---------------------------------------------------------------------------
# stub agent: 可编程脚本 + 可选成本, 不依赖真实模型
# ---------------------------------------------------------------------------

class _StubAgent:
    def __init__(self, script=None, workspace=".", cost_per_turn=0.0):
        self.script = list(script or [])
        self.i = 0
        self.workspace = workspace
        self.cancel_event = threading.Event()
        self.turn_count = 0
        self._cost = 0.0
        self.cost_per_turn = cost_per_turn

    def run(self, prompt, stream=False, on_tool=None, session_id=None, **kw):
        self.turn_count += 1
        self._cost += self.cost_per_turn
        out = self.script[min(self.i, len(self.script) - 1)] if self.script else ""
        self.i += 1
        return out

    def _estimate_total_cost(self):
        return self._cost


# ---------------------------------------------------------------------------
# LoopGuard —— 输出签名 / 判别
# ---------------------------------------------------------------------------

class TestOutputSignature:
    def test_whitespace_and_punct_normalized(self):
        # 措辞微调 (空白/标点不同) 但语义相同 → 同一签名 (复读检测的关键)
        a = output_signature("我继续尝试, 同样的方法。")
        b = output_signature("我继续尝试同样的方法")
        assert a == b

    def test_different_content_differs(self):
        assert output_signature("第一步做 A") != output_signature("第二步做 B")

    def test_empty_safe(self):
        assert output_signature("") == ""


class TestLoopGuardVerdicts:
    def test_done_marker_wins(self):
        g = LoopGuard()
        c = g.observe(TurnObservation(output="【已完成】一切搞定"))
        assert c.verdict is LoopVerdict.DONE

    def test_identical_output_stuck(self):
        g = LoopGuard(identical_output_threshold=3)
        verdicts = [g.observe(TurnObservation(output="原地重复同样的尝试。")).verdict
                    for _ in range(4)]
        assert verdicts[-1] is LoopVerdict.STUCK
        assert verdicts[:2] == [LoopVerdict.OK, LoopVerdict.OK]

    def test_stuck_carries_correction_hint(self):
        g = LoopGuard(identical_output_threshold=2)
        g.observe(TurnObservation(output="重复。"))
        c = g.observe(TurnObservation(output="重复。"))
        assert c.needs_correction
        assert c.correction_hint  # 有可注入的纠偏指令

    def test_growing_artifacts_is_progress_not_stuck(self):
        # 即使文本相似, 产物在长 → PROGRESS (正确 loop, 不误杀)
        g = LoopGuard(identical_output_threshold=2)
        c = LoopCheck(LoopVerdict.OK)
        for _ in range(5):
            c = g.observe(TurnObservation(output="生成了产物。", new_artifacts=1))
        assert c.verdict is LoopVerdict.PROGRESS
        assert not c.needs_correction

    def test_advancing_metric_is_progress(self):
        g = LoopGuard(identical_output_threshold=5)
        c = LoopCheck(LoopVerdict.OK)
        for i in range(5):
            c = g.observe(TurnObservation(output=f"step {i}", progress_metric=float(i)))
        assert c.verdict is LoopVerdict.PROGRESS

    def test_oscillation_detected(self):
        g = LoopGuard(identical_output_threshold=99)  # 关掉停滞, 只看振荡
        seq = ["方案A", "方案B", "方案A", "方案B"]
        c = LoopCheck(LoopVerdict.OK)
        for s in seq:
            c = g.observe(TurnObservation(output=s))
        assert c.verdict is LoopVerdict.OSCILLATING

    def test_correction_prompt_includes_goal(self):
        g = LoopGuard(identical_output_threshold=2)
        g.observe(TurnObservation(output="重复。"))
        c = g.observe(TurnObservation(output="重复。"))
        prompt = g.correction_prompt(c, "重构 src 模块")
        assert "重构 src 模块" in prompt
        assert c.signals  # 带命中信号


# ---------------------------------------------------------------------------
# LoopDriver —— 五条收尾路径 + 产物基线
# ---------------------------------------------------------------------------

class TestLoopDriverPaths:
    def test_done_marker_finishes(self, tmp_path):
        agent = _StubAgent(["a", "b", "【已完成】ok"], workspace=str(tmp_path))
        r = LoopDriver(agent, "g", workspace=str(tmp_path),
                       guard=LoopGuard(identical_output_threshold=3)).run()
        assert r.status == "done"
        assert r.iterations == 3

    def test_stuck_escalates_after_corrections(self, tmp_path):
        agent = _StubAgent(["原地重复同样的尝试。"], workspace=str(tmp_path))
        r = LoopDriver(agent, "g", workspace=str(tmp_path), max_corrections=3,
                       guard=LoopGuard(identical_output_threshold=3)).run()
        assert r.status == "escalated"
        assert r.corrections >= 1

    def test_time_deadline_graceful(self, tmp_path):
        agent = _StubAgent([f"step {i} approach {i}" for i in range(500)],
                           workspace=str(tmp_path))
        # 本测试专注验证「时间上限」路径: 关掉 no-action 检测 (stub 零工具零产物
        # 会提前触发它), 让循环跑到 deadline 而非被纠偏升级。
        # v53: 旧写法靠 0.18s 真实时限竞速, 但 guard 的「动作停滞」路径 (stub
        # 零工具, identical_action_threshold=3) 会先连续纠偏到 escalated。按本文件
        # 设计约束改用可注入 clock: 首轮后时刻越过上限, 确定性命中 deadline 分支。
        class _Clock:
            def __init__(self): self.n = 0
            def __call__(self):
                self.n += 1
                return 0.0 if self.n <= 2 else 7200.0
        r = LoopDriver(agent, "g", workspace=str(tmp_path), max_hours=0.00005,
                       guard=LoopGuard(identical_output_threshold=3,
                                       no_action_threshold=10**9),
                   clock=_Clock()).run()
        assert r.status == "deadline"

    def test_budget_over_limit(self, tmp_path):
        agent = _StubAgent(workspace=str(tmp_path), cost_per_turn=0.5)
        r = LoopDriver(agent, "g", workspace=str(tmp_path), max_hours=1, max_cost=1.0,
                       guard=LoopGuard(identical_output_threshold=3)).run()
        assert r.status == "over_budget"

    def test_cancel_event(self, tmp_path):
        agent = _StubAgent(["继续。"] * 1000, workspace=str(tmp_path))
        agent.cancel_event.set()
        r = LoopDriver(agent, "g", workspace=str(tmp_path),
                       guard=LoopGuard(identical_output_threshold=3)).run()
        assert r.status == "cancelled"

    def test_max_turns_safety_net(self, tmp_path):
        agent = _StubAgent([f"step {i} new {i}" for i in range(1000)],
                           workspace=str(tmp_path))
        # 专注验证「轮次上限」路径: 关掉 no-action 检测 (stub 零工具零产物会提前
        # 触发它), 让循环跑到 max_turns 而非被纠偏升级。
        r = LoopDriver(agent, "g", workspace=str(tmp_path), max_hours=1, max_turns=10,
                       guard=LoopGuard(identical_output_threshold=3,
                                       no_action_threshold=10**9)).run()
        assert r.status == "max_turns"
        assert r.iterations == 10


class TestLoopDriverArtifacts:
    def test_new_files_count_as_progress(self, tmp_path):
        # 每轮写一个新文件 → 即便文本相似也不判卡死 (跑到 max_turns 而非 escalated)
        class _Prod(_StubAgent):
            def run(self, prompt, stream=False, on_tool=None, session_id=None, **kw):
                self.turn_count += 1
                (tmp_path / f"out_{self.turn_count}.txt").write_text("x")
                return f"产物 {self.turn_count}"

        r = LoopDriver(_Prod(workspace=str(tmp_path)), "g", workspace=str(tmp_path),
                       max_hours=1, max_turns=20,
                       guard=LoopGuard(identical_output_threshold=3)).run()
        assert r.status == "max_turns"
        assert r.corrections == 0  # 产物在长 → 不纠偏

    def test_noise_dirs_not_counted(self, tmp_path):
        # __pycache__ 等噪声目录里的新文件不算产物 (防缓存抖动伪造推进)
        noise = tmp_path / "__pycache__"
        noise.mkdir()
        g = LoopDriver(_StubAgent(["x"], workspace=str(tmp_path)),
                       "g", workspace=str(tmp_path), max_hours=1, max_turns=1,
                       guard=LoopGuard(identical_output_threshold=3))
        before = g._snapshot_artifacts()
        (noise / "junk.pyc").write_text("junk")
        gained = g._snapshot_artifacts()
        assert gained == 0
        assert before == 0

    def test_state_cb_receives_each_turn(self, tmp_path):
        seen = []
        agent = _StubAgent(["a", "b", "【已完成】"], workspace=str(tmp_path))
        LoopDriver(agent, "g", workspace=str(tmp_path), state_cb=seen.append,
                   guard=LoopGuard(identical_output_threshold=3)).run()
        assert any(s.get("phase") == "start" for s in seen)
        assert any(s.get("phase") == "end" for s in seen)


# ---------------------------------------------------------------------------
# DriveStore —— manifest 往返
# ---------------------------------------------------------------------------

class TestDriveStore:
    def test_create_update_roundtrip(self, tmp_path):
        s = DriveStore(tmp_path)
        s.create("drive-abc", "重构 src", str(tmp_path), max_hours=8)
        s.update("drive-abc", iterations=5, verdict="stuck", phase="correct")
        d = s.get("drive-abc")
        assert d["goal"] == "重构 src"
        assert d["iterations"] == 5
        assert d["verdict"] == "stuck"

    def test_list_sorted_and_scoped(self, tmp_path):
        s = DriveStore(tmp_path)
        s.create("drive-1", "a", str(tmp_path))
        s.create("drive-2", "b", str(tmp_path))
        ids = {x["drive_id"] for x in s.list()}
        assert ids == {"drive-1", "drive-2"}

    def test_request_cancel_terminal_noop(self, tmp_path):
        s = DriveStore(tmp_path)
        s.create("drive-x", "g", str(tmp_path))
        s.update("drive-x", status="done")
        assert s.request_cancel("drive-x") is False  # 终态无需取消
        s.update("drive-x", status="running")
        assert s.request_cancel("drive-x") is True
        assert s.get("drive-x")["status"] == "cancel_requested"

    def test_missing_returns_none(self, tmp_path):
        assert DriveStore(tmp_path).get("drive-nope") is None

    def test_max_cost_roundtrip(self, tmp_path):
        s = DriveStore(tmp_path)
        s.create("drive-c1", "g", str(tmp_path), max_cost=15.0)
        assert s.get("drive-c1")["max_cost"] == 15.0
        s.create("drive-c2", "g", str(tmp_path))  # 默认不限
        assert s.get("drive-c2")["max_cost"] is None


# ---------------------------------------------------------------------------
# DriveStore —— 中断恢复 (recoverable / mark_recovered)
# ---------------------------------------------------------------------------

class TestDriveStoreRecovery:
    def test_recoverable_detects_dead_worker(self, tmp_path):
        s = DriveStore(tmp_path)
        # running + 死 pid → 可续跑
        s.create("drive-dead", "g", str(tmp_path))
        s.update("drive-dead", status="running", pid=999999)  # 几乎不可能存活
        assert "drive-dead" in s.recoverable()

    def test_recoverable_ignores_terminal(self, tmp_path):
        s = DriveStore(tmp_path)
        s.create("drive-done", "g", str(tmp_path))
        s.update("drive-done", status="done", pid=999999)  # 终态, 不可续跑
        assert "drive-done" not in s.recoverable()

    def test_mark_recovered_preserves_progress(self, tmp_path):
        s = DriveStore(tmp_path)
        s.create("drive-r", "g", str(tmp_path))
        s.update("drive-r", status="running", pid=1, iterations=42, corrections=3)
        s.mark_recovered("drive-r", pid=1234)
        d = s.get("drive-r")
        assert d["status"] == "running"
        assert d["pid"] == 1234
        assert d["iterations"] == 42  # 进度保留, 不重置
        assert d["corrections"] == 3


class TestLoopDriverResume:
    def test_resume_from_changes_initial_prompt(self, tmp_path):
        """resume_from 使首轮 prompt 变成「续跑」语义 (非从头)。"""
        captured = {}

        class _Cap(_StubAgent):
            def run(self, prompt, stream=False, on_tool=None, session_id=None, **kw):
                if "prompts" not in captured:
                    captured["prompts"] = []
                captured["prompts"].append(prompt)
                return "【已完成】"

        agent = _Cap(workspace=str(tmp_path))
        LoopDriver(agent, "重构 src", workspace=str(tmp_path),
                   resume_from={"iterations": 42, "corrections": 3},
                   guard=LoopGuard()).run()
        first = captured["prompts"][0]
        assert "中断续跑" in first
        assert "42" in first          # 告知上次进度
        assert "重构 src" in first    # 仍带目标

    def test_no_resume_from_is_fresh_start(self, tmp_path):
        captured = {}

        class _Cap(_StubAgent):
            def run(self, prompt, stream=False, on_tool=None, session_id=None, **kw):
                captured.setdefault("prompts", []).append(prompt)
                return "【已完成】"

        agent = _Cap(workspace=str(tmp_path))
        LoopDriver(agent, "重构 src", workspace=str(tmp_path), guard=LoopGuard()).run()
        assert "长程自主驱动模式" in captured["prompts"][0]
        assert "中断续跑" not in captured["prompts"][0]


# ---------------------------------------------------------------------------
# LoopGuard —— 无动作停滞 (光说不做检测)
# ---------------------------------------------------------------------------

class TestNoActionStall:
    def test_all_talk_no_action_detected(self):
        """措辞递变但零工具零产物 → 连续 N 轮后判 STUCK (抓"积极偷懒")。"""
        g = LoopGuard(no_action_threshold=4)
        c = LoopCheck(LoopVerdict.OK)
        for i in range(6):
            c = g.observe(TurnObservation(
                output=f"第{i}步我会去处理，请稍等。",  # 签名递变, 骗过输出停滞
                tool_calls=[], new_artifacts=0))
        assert c.verdict is LoopVerdict.STUCK
        assert "no_action" in c.signals
        assert c.needs_correction

    def test_tool_calls_exempt_from_no_action(self):
        """有工具调用 → 不误判 no_action (真在动手)。"""
        g = LoopGuard(no_action_threshold=4)
        c = LoopCheck(LoopVerdict.OK)
        for i in range(6):
            c = g.observe(TurnObservation(
                output=f"分析第{i}步 {i * 7}。",
                tool_calls=[("read_file", {"path": f"f{i}"})], new_artifacts=0))
        assert c.verdict is not LoopVerdict.STUCK or "no_action" not in c.signals

    def test_artifacts_exempt_from_no_action(self):
        """有产物产出 → PROGRESS (在推进), 不判 no_action。"""
        g = LoopGuard(no_action_threshold=4)
        c = LoopCheck(LoopVerdict.OK)
        for i in range(6):
            c = g.observe(TurnObservation(output=f"产出 {i}。",
                                          tool_calls=[], new_artifacts=1))
        assert c.verdict is LoopVerdict.PROGRESS

    def test_no_action_correction_tells_model_to_act(self):
        """纠偏指令引导模型动手 (而非继续描述)。"""
        g = LoopGuard(no_action_threshold=2)
        for i in range(3):
            c = g.observe(TurnObservation(output=f"计划第{i}步。", tool_calls=[],
                                          new_artifacts=0))
        assert c.needs_correction
        assert "动手" in c.correction_hint or "调用" in c.correction_hint


# ---------------------------------------------------------------------------
# /drive start 参数解析 (--hours / --cost / 安全夹紧)
# ---------------------------------------------------------------------------

class TestParseStart:
    def test_parse_hours_and_cost(self):
        from tuan_cli.cli.cmd_drive import _parse_start

        h, c, goal = _parse_start("--hours 8 --cost 20 重构 src")
        assert (h, c, goal) == (8.0, 20.0, "重构 src")

    def test_parse_defaults(self):
        from tuan_cli.cli.cmd_drive import _parse_start

        h, c, goal = _parse_start("做个东西")
        assert h == 24.0       # 默认 24h
        assert c is None       # 默认费用不限
        assert goal == "做个东西"

    def test_parse_cost_only_keeps_default_hours(self):
        from tuan_cli.cli.cmd_drive import _parse_start

        h, c, goal = _parse_start("--cost 5 修 bug")
        assert h == 24.0
        assert c == 5.0
        assert goal == "修 bug"

    def test_hours_clamped_to_24(self):
        from tuan_cli.cli.cmd_drive import _parse_start

        h, _, _ = _parse_start("--hours 999 目标")
        assert h == 24.0  # 夹紧到产品上限
