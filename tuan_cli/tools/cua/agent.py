# -*- coding: utf-8 -*-
"""CuaAgent：v2 运行时的门面，保留旧调用接口。"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from .protocol import Command, parse_line, parse_stream
from .router import route
from .interrupt import InterruptController
from .perception import Perception
from .frame_diff import FrameDifferencer
from .vision_fallback import VisionFallback
from .safety_gate import SafetyGate
from .executor import Executor, MODES
from .overlay import Overlay
from .ledger import UndoLedger
from .policy import PolicyEngine
from .runtime import Runtime, RuntimeReport
from .experience import ExperienceLoop

@dataclass
class HandleResult:
    path: str
    report: Optional[RuntimeReport] = None
    latency_ms: float = 0.0
    detail: str = ""
    commands: list[Command] = field(default_factory=list)
    # v75: 运行结果卡 (做成没有 / 卡在哪 / 下一步怎么走), 见 experience.py
    outcome: Any = None

class CuaAgent:
    def __init__(self, mode: str = "background", *,
                 planner: Optional[Callable[[str, Any], Iterable[str]]] = None,
                 capture: Any = None, ax_provider: Any = None,
                 ocr_provider: Any = None, vision_backend: Any = None,
                 backend: Any = None, ax_click: Any = None,
                 threshold_px: int = 6, pause_seconds: float = 3.0,
                 max_actions: int = 300,
                 bus: Any = None, confirm: Any = None,
                 strict_egress: bool = False, ledger_capacity: int = 200,
                 probe: Any = None,
                 history_capacity: int = 200,
                 bleed_sink: Optional[Callable[[str, str], Any]] = None) -> None:
        self.controller = InterruptController(threshold_px=threshold_px)
        from .bus import EventBus
        self.bus = bus or EventBus()
        self.overlay = Overlay()
        self.perception = Perception(capture=capture, ax_provider=ax_provider,
                                     ocr_provider=ocr_provider)
        self.differ = FrameDifferencer()
        self.vision = VisionFallback(vision_backend)
        self.ledger = UndoLedger(capacity=ledger_capacity)
        self.gate = SafetyGate(confirm=confirm or self._confirm,
                               pause_seconds=pause_seconds, max_actions=max_actions,
                               policy=PolicyEngine(confirm_pause=pause_seconds,
                                                   strict_egress=strict_egress),
                               ledger=self.ledger, bus=self.bus)
        self.executor = Executor(mode=mode, backend=backend,
                                 ax_click=ax_click, overlay=self.overlay)
        # 兼容旧 planner 签名 (text, observation) -> chunks
        self._legacy_planner = planner
        self.auto_confirm = True
        self.history: list[HandleResult] = []
        # 与上游 ledger_capacity(200) 同口径：历史有界，避免长驻 agent 无上限增长
        self.history_capacity = max(1, int(history_capacity))
        self.runtime = Runtime(bus=self.bus, controller=self.controller,
                               perception=self.perception, differ=self.differ,
                               vision=self.vision, gate=self.gate,
                               executor=self.executor, overlay=self.overlay,
                               planner=None, probe=probe)
        # v75: 体验闭环默认接线 —— 结果卡 / 恢复手册 / 续跑检查点。
        # 只观测与建议, 不改轨迹、不改闸门、不重放有副作用动作。
        self.experience = ExperienceLoop().attach(self)
        # v80: 可选安全姿态联动 (例如 core.execution_gate.observe_bleed);
        # 不传时 CUA 证据质量恶化只在本层留痕, 不碰核心执行链。
        self.experience.bleed_sink = bleed_sink

    def _confirm(self, cmd: Command, reason: str) -> bool:
        return bool(self.auto_confirm)

    @property
    def planner(self):
        return getattr(self, "_planner_obj", None)

    @planner.setter
    def planner(self, value):
        self._planner_obj = value
        self.runtime.planner = value

    def _adapt_planner(self, text: str, ctx: Any):
        """把旧式 callable planner 适配成 v2 Planner 协议。"""
        from .planner_providers import ScriptedPlanner
        if self._legacy_planner is None:
            return None
        chunks = self._legacy_planner(text, ctx)
        return ScriptedPlanner(chunks if not isinstance(chunks, str) else [chunks])

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode: {mode}")
        self.executor.mode = mode

    def handle(self, text: str, *, epoch: Optional[int] = None,
               auto_contract: bool = False,
               preflight: bool = False) -> HandleResult:
        t0 = time.monotonic()
        # v77: 可选的自然语言契约自动编译; 默认 False 时逐字保持旧行为
        if auto_contract:
            self.experience.compile_and_set(text)
        # v82: 契约作用域对账 (旧目标的尺子不得判本轮达成)
        self.experience.check_scope(text)
        # v80: 开工前可行性对账。impossible 时**不进入 runtime** ——
        # trace 为空是真实的"零动作", 不是把失败包装成成功。
        pf = self.experience.run_preflight(text) if preflight else None
        if pf is not None and pf["status"] == "impossible":
            from .runtime import RuntimeReport
            rep = RuntimeReport(path="blocked", reason="preflight_impossible",
                                total_ms=(time.monotonic()-t0)*1000)
            out = HandleResult("blocked", rep, (time.monotonic()-t0)*1000,
                               _detail_of(rep), [])
            out.outcome = self.experience.debrief(text, out)
            out.detail = self.experience.render_detail(out, out.detail)
            self.history.append(out)
            if len(self.history) > self.history_capacity:
                del self.history[:len(self.history) - self.history_capacity]
            return out
        if self._legacy_planner is not None:
            ctx = self.runtime.observe(reason="planner_context")
            self.runtime.planner = self._adapt_planner(text, ctx)
        rep = self.runtime.handle(text, epoch=epoch)
        # 真实缺陷修复：commands 此前只覆盖 shortcut 与 vision 两条路径，
        # planner / 文本编号 / 视觉桥接等流式规划产生的动作全部返回空列表，
        # 导致上层（MCP/ACP/回放/影响半径）拿不到实际执行的命令。
        # RuntimeReport.trace 是进入执行器流水线的统一真实来源：一律以它为准。
        cmds = []
        for item in rep.trace:
            c = parse_line(str(item.get("cmd", "")))
            if c:
                cmds.append(c)
        if not cmds and rep.path == "shortcut":
            r = route(text)
            if r:
                cmds = list(r.commands)
        path = rep.path
        if rep.reason in ("cannot_locate_conservative_block", "no_planner_configured"):
            path = "blocked"          # 无后端/无规划器即保守拒绝，不做盲点
        out = HandleResult(path, rep, (time.monotonic()-t0)*1000,
                           _detail_of(rep), cmds)
        # v75: 消费真实 trace / 效果校验 / 闸门审计, 产出可判定结论;
        # 原路径描述保留为前缀, 追加结论与可执行下一步。
        out.outcome = self.experience.debrief(text, out)
        out.detail = self.experience.render_detail(out, out.detail)
        self.history.append(out)
        if len(self.history) > self.history_capacity:
            del self.history[:len(self.history) - self.history_capacity]
        return out

    # --- MCP 风格直调 ---
    def observe(self) -> dict:
        o = self.runtime.observe(force=True, reason="mcp_observe")
        # v76: 用户主动取屏也是一次真实观测, 应推进目标契约证据
        if self.experience.contract is not None:
            self.experience.contract.note(o)
        return {"reason": o.reason, "app": o.app, "structured": o.structured,
                "ax_count": len(o.ax_tree), "ocr_count": len(o.ocr),
                "has_frame": o.frame is not None}

    def act(self, line: str) -> dict:
        c = parse_line(line)
        if c is None:
            return {"ok": False, "error": "不可解析命令"}
        ep = self.controller.epoch()
        d = self.gate.check(c, ep, self.executor.mode)
        if not d.allowed:
            return {"ok": False, "error": d.reason, "alternative": d.alternative}
        r = self.executor.execute(c, ep, self.controller)
        return {"ok": r.ok, "detail": r.detail, "mode": r.mode}

    def stop(self, reason: str = "mcp_stop") -> dict:
        # v75: 停机前落续跑检查点, 别把上一轮上下文直接丢掉
        self.experience.checkpoint(reason=reason, hint="resume")
        return self.runtime.interrupt(reason)

    def override(self, text: str) -> dict:
        # v75: 插话切新计划前落检查点 (只记摘要, 不重放)
        self.experience.checkpoint(goal=text, reason="epoch_invalid",
                                   hint="在新 epoch 下重新规划: " + str(text))
        return self.runtime.override(text)

    def resume(self) -> dict:
        """v75: advisory 续跑 —— 刷新无副作用观察 + 给续跑提示, 不重放动作。"""
        return self.experience.resume()

    def set_contract(self, criteria: list, *, stall_after: int = 3):
        """v76: 启用可选任务契约 (屏幕证据完成条件); 不调用时行为不变。

        criteria 为 ``task_contract.Criterion`` 列表; 返回 ProgressLedger。
        """
        return self.experience.set_contract(list(criteria), stall_after=stall_after)

    def compile_contract(self, goal: str) -> dict:
        """v77: 只编译不执行, 返回可复核的 Compilation.to_dict() (含 applied)。"""
        return self.experience.compile_and_set(goal)

    def enable_freshness(self, *, max_age_s: float = 5.0,
                         max_gated: int = 3) -> dict:
        """v80: 启用观测新鲜度门控 (证据 TTL / 连续旧观测上限)。"""
        return self.experience.enable_freshness(
            max_age_s=max_age_s, max_gated=max_gated).report()

    def preflight(self, goal: str = "") -> dict:
        """v80: 开工前能力对账 (只读, 不改运行时)。"""
        return self.experience.run_preflight(goal)

    def freshness(self) -> dict:
        """v80: 观测新鲜度读数 (只读)。"""
        f = self.experience.freshness
        return f.report() if f is not None else {"name": "observation_freshness",
                                                 "enabled": False}

    def enable_fusion(self, *, min_corroboration: int = 2) -> dict:
        """v79: 启用跨通道印证门控 (OCR/控件树/帧互相印证才许证实契约)。"""
        return self.experience.enable_fusion(
            min_corroboration=min_corroboration).report()

    def handoff(self) -> dict:
        """v79: 只读会话移交包; 可离线复核, 绝不重放任何命令。"""
        return self.experience.handoff()

    def effort(self) -> dict:
        """v79: 动作预算与徒劳归因 (只读)。"""
        return self.experience.effort.report()

    def confirm_viewport(self) -> dict:
        """v78: 显式确认已回到目标界面并重置漂移基线 (不重放、不放宽契约)。

        重置后仍需本次屏幕证据重新证实契约条件; 基线绝不自动更新。
        """
        obs = self.runtime.observe(force=True, reason="viewport_confirm")
        baseline = self.experience.drift.reset_baseline(obs)
        return {"ok": True, "baseline": baseline,
                "note": "漂移基线已显式重置; 切走期间观测不会补签为达成证据"}

    def undo(self, epoch: Optional[int] = None) -> dict:
        return self.gate.undo_last(epoch=epoch)

    def impact(self, text: str) -> dict:
        self.overlay.clear()
        r = route(text)
        cmds = list(r.commands) if r else parse_stream(text)
        shapes = self.overlay.impact_preview(cmds)
        return {"commands": [c.to_line() for c in cmds],
                "shapes": [s.data for s in shapes],
                "mode": self.executor.mode}

    def audit(self) -> list[dict]:
        return self.gate.export()

    def status(self) -> dict:
        s = self.runtime.snapshot()
        # v75: 体验层结果卡与检查点进统一状态出口
        s["experience"] = self.experience.report()
        return s

def _detail_of(rep: RuntimeReport) -> str:
    if rep.path == "shortcut":
        return "固定动作本地短路，不截屏不调模型"
    if rep.path == "vision":
        return "单帧定位（结构化优先 / VLM 兜底）"
    if rep.path == "planner":
        return "逐行流式执行 + 四队列 + 抢占状态机"
    return rep.reason
