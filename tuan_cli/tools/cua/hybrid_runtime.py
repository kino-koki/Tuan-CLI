# -*- coding: utf-8 -*-
"""混合运行时控制器：把「按模型适配」真正接进 Runtime 主链路。

v8/v9 的编号观测、充分性门控、任务分级与预算此前只挂在 agent 上，
主链路 ``Runtime.handle`` 并不消费它们——那是标签，不是接线。本层补上
真实消费点，且默认 ``hybrid=None`` 时 Runtime 行为逐字不变：

  * ``before_handle``：text_only 下视觉必需任务直接 blocked 并留审计，
    不让文本模型猜 canvas / 动效 / 像素级拖拽；
  * ``augment_prompt``：把编号化纯文本清单注入 planner prompt，
    模型只需输出 ``#2`` 这类编号指代；
  * ``wrap_stream``：把模型输出的编号/名称引用增量转换成真实
    ``click x y`` 命令行，再交给既有 LineStreamParser 与安全闸门；
  * ``image_exits``：扫描 text_only 链路所有图像出口，给出可机器校验的
    泄漏报告（不假装扫描了模型内部，只扫本 harness 持有的出口）。

图像 token 全程不产生：``decision_model_receives_image`` 保持 false。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Optional

from . import diag
from . import runtime_policy as rp
from . import text_observation as to
from .perception import Observation

PROMPT_HEADER = ("\n【纯文本编号观测】以下是当前屏幕的结构化项（无图像）。\n"
                 "用 #编号 或名称指代目标，可直接输出一行如 #2；\n"
                 "其余命令行保持原有格式：\n")

_REF_LINE = re.compile(r"^\s*(?:#|\[)?\s*(\d+)\s*\]?\s*$|"
                       r"^\s*(?:click|点|选择)\s*#?(\d+)\s*$", re.I)

@dataclass
class LeakReport:
    """text_only 链路的图像出口扫描结果。"""
    mode: str = "text_only"
    clean: bool = True
    exits: dict = field(default_factory=dict)
    violations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"mode": self.mode, "clean": self.clean,
                "exits": self.exits, "violations": self.violations}

class TextReferencePlanner:
    """增量流转换器：编号/名称引用行 → click 命令行。

    保留原 planner 的惰性：逐块到达、逐行转换，不缓存整段生成结果。
    parse_line 会把 '#2' 当注释丢掉，所以必须在进解析器之前完成转换。
    """
    def __init__(self, chunks: Iterable[str],
                 view: to.TextualObservation,
                 locator: Optional[to.TextLocator] = None) -> None:
        self.chunks = chunks
        self.view = view
        self.locator = locator or to.TextLocator(view)
        self._buf = ""
        self.stats = {"chunks": 0, "refs": 0, "resolved": 0,
                      "rejected": 0, "passthrough": 0}

    def _convert(self, line: str) -> str:
        s = line.strip()
        if not s: return "\n"
        m = _REF_LINE.match(s)
        if m:
            self.stats["refs"] += 1
            idx = int(m.group(1) or m.group(2))
            node = self.view.by_index(idx)
            if node and node.center:
                self.stats["resolved"] += 1
                return f"click {node.center[0]} {node.center[1]}\n"
            self.stats["rejected"] += 1
            diag.record("hybrid.bad_reference", ValueError(f"#{idx} not in observation"))
            return "\n"
        # 名称指代：唯一命中且带几何信息才转换，避免歧义时乱点
        suf = self.view.sufficiency(s)
        if suf.sufficient and s and not re.match(r"^[a-z_]+\s", s, re.I):
            d = self.locator.locate(s)
            if d.ok:
                self.stats["refs"] += 1
                self.stats["resolved"] += 1
                return f"click {d.x} {d.y}\n"
        self.stats["passthrough"] += 1
        return line + "\n"

    def __iter__(self) -> Iterator[str]:
        for chunk in self.chunks:
            self.stats["chunks"] += 1
            self._buf += chunk
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                yield self._convert(line)
        if self._buf.strip():
            yield self._convert(self._buf)
            self._buf = ""

class HybridController:
    """挂到 Runtime.hybrid 上的真实控制器。"""
    def __init__(self, agent: Any, decision: Any = None) -> None:
        self.agent = agent
        self.decision = decision
        self.mode = getattr(decision, "mode", "text_only")
        self.policy = getattr(agent, "runtime_policy", None) or rp.RuntimePolicy(self.mode)
        self.locator = getattr(agent, "text_locator", None) or to.TextLocator()
        self.stats = {"before_handle": 0, "blocked_visual": 0,
                      "prompt_augmented": 0, "wraps": 0, "conversions": 0}
        self.events: list[dict] = []
        self._seq = 0

    def _event(self, kind: str, **kw) -> None:
        # 真实发生时刻与序号：审计时间线不能把全部事件压成采集时刻
        self._seq += 1
        e = {"ts": time.time(), "seq": self._seq,
             "kind": kind, "mode": self.mode, **kw}
        self.events.append(e)
        self.events = self.events[-128:]
        bus = getattr(self.agent, "bus", None)
        if bus is not None:
            try: bus.emit("audit", "hybrid_" + kind, e)
            except Exception as ex: diag.record("hybrid.emit", ex)

    def refresh(self, obs: Observation) -> to.TextualObservation:
        """每轮观测刷新编号视图；不触碰 obs.frame。"""
        view = to.TextualObservation.from_observation(obs)
        self.locator.refresh(obs)
        self.policy.set_mode(self.mode)
        return view

    def before_handle(self, text: str, rep: Any) -> bool:
        """返回 True 表示已处理完毕、Runtime 应直接收尾。"""
        self.stats["before_handle"] += 1
        p = self.policy.plan(text)
        if p.action == "cannot_perform":
            self.stats["blocked_visual"] += 1
            rep.path = "blocked"
            rep.reason = "text_only_requires_visual_observation"
            self._event("blocked_visual", text=text[:120],
                        reason=p.reason, task_class=p.task_class)
            return True
        if p.action == "vision_tool":
            self._event("vision_tool", text=text[:120], task_class=p.task_class)
        elif p.downgraded:
            self._event("downgrade", text=text[:120], reason=p.reason)
        return False

    def augment_prompt(self, prompt: str, ctx: Any = None) -> str:
        if self.mode != "text_only": return prompt
        obs = ctx if isinstance(ctx, Observation) else None
        view = self.refresh(obs) if obs is not None else self.locator.observation
        if not view.nodes: return prompt
        self.stats["prompt_augmented"] += 1
        return prompt + PROMPT_HEADER + view.render() + "\n"

    def wrap_stream(self, chunks: Iterable[str],
                    ctx: Any = None) -> Iterable[str]:
        if self.mode != "text_only": return chunks
        obs = ctx if isinstance(ctx, Observation) else None
        if obs is not None: self.refresh(obs)
        self.stats["wraps"] += 1
        wrapped = TextReferencePlanner(chunks, self.locator.observation, self.locator)
        self.stats["conversions"] += 1
        return wrapped

    def image_exits(self) -> LeakReport:
        """扫描本 harness 持有的图像出口，机器可校验而非口头承诺。"""
        a = self.agent
        rt = getattr(a, "runtime", None)
        exits = {
            "decision_model_receives_image": bool(
                (getattr(a, "adaptive_policy", None) or {}).get(
                    "decision_model_receives_image", False)),
            "vision_backend": getattr(getattr(getattr(rt, "vision", None),
                                               "backend", None), "name", None)
                               if getattr(getattr(rt, "vision", None), "backend", None)
                               else None,
            "video_pipeline": type(getattr(a, "video_pipeline", None)).__name__,
            "perception_capture": getattr(getattr(rt, "perception", None),
                                          "capture", None) is not None,
            # 实查最近观测是否含像素帧（而非硬编码 false）
            "observation_frame": self._recent_frames(),
            "frames_seen": self._frames_seen(),
        }
        violations = []
        if self.mode == "text_only":
            if exits["decision_model_receives_image"]:
                violations.append("decision_model_receives_image=true")
            if exits["vision_backend"] is not None:
                violations.append("vision_backend still attached")
            if exits["video_pipeline"] not in ("TextOnlyVideoGuard", "NoneType"):
                violations.append("video_pipeline not guarded")
        return LeakReport(self.mode, not violations, exits, violations)

    def _frames_seen(self) -> int:
        p = getattr(getattr(self.agent, "runtime", None), "perception", None)
        states = getattr(p, "states", None) or []
        return sum(1 for o in states if getattr(o, "frame", None) is not None)

    def _recent_frames(self) -> bool:
        return self._frames_seen() > 0

    def report(self) -> dict:
        return {"mode": self.mode, "stats": dict(self.stats),
                "policy": self.policy.report(),
                "locator": self.locator.report(),
                "image_exits": self.image_exits().to_dict(),
                "events": self.events[-16:]}

def attach(agent: Any, decision: Any = None) -> HybridController:
    """由 adaptive.apply 调用：把控制器真实挂到 Runtime 主链路。"""
    c = HybridController(agent, decision)
    agent.hybrid = c
    agent.runtime.hybrid = c
    return c
