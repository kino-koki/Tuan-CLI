# -*- coding: utf-8 -*-
"""热切换演练：同一 agent 实例在多个真实本地模型端点间往返切换的可复现评测。

起 3 个真实 OpenAI 兼容 HTTP 服务（视觉 / 纯文本 / 抖动），按序列切换：
vision → text_only → flaky text_only → vision。每一步校验真实接线、能力字段、
审计事件与图像出口，而不是只看「决策字符串变了」。无 DISPLAY 也可跑：
纯文本步骤额外用脚本化 planner 输出编号引用，验证转换后进执行器的命令链路。

用途：CI 里一键复现「按所选模型自动适配」的完整生命周期，含缓存清理、
后端恢复、护栏迁移、抖动判定与审计时间线连续性。
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import adaptive, adaptive_smoke as asm
from . import model_switch as ms
from . import probe_stability as ps
from . import vision_capability as vc
from . import diag

GOOD = "这是纯白色背景上的一个蓝色方形。"
NO_IMG = "我看不到图片，只能处理文字，无法描述图像内容。"

class _DrillHTTPServer(ThreadingHTTPServer):
    """演练端点服务: replies / requests 显式声明, 不再动态挂到基类实例。"""
    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.replies: list[str] = []
        self.requests: list[dict[str, Any]] = []

class _Handler(BaseHTTPRequestHandler):
    server: _DrillHTTPServer  # v66: 覆盖基类 BaseServer 标注, 消除 7 项 attr-defined
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        self.server.requests.append(body)
        replies = self.server.replies
        i = min(len(self.server.requests) - 1, len(replies) - 1)
        raw = json.dumps({"choices": [{"message": {"content": replies[i]}}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers(); self.wfile.write(raw)

class _Endpoint:
    def __init__(self, label: str, *replies):
        self.label = label
        self.httpd = _DrillHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.replies = list(replies) or [GOOD]
        self.httpd.requests = []
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    @property
    def base_url(self): return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
    @property
    def calls(self): return len(self.httpd.requests)
    def start(self) -> "_Endpoint": self.t.start(); return self
    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close(); self.t.join(timeout=2)

@dataclass
class DrillStep:
    label: str
    model: str
    endpoint: str
    expected_mode: str
    actual_mode: str = ""
    ok: bool = False
    checks: dict = field(default_factory=dict)
    reason: str = ""

    def to_dict(self) -> dict:
        return {"label": self.label, "model": self.model, "endpoint": self.endpoint,
                "expected_mode": self.expected_mode, "actual_mode": self.actual_mode,
                "ok": self.ok, "checks": self.checks, "reason": self.reason}

@dataclass
class DrillReport:
    steps: list[dict] = field(default_factory=list)
    all_ok: bool = False
    transitions: int = 0
    audit_events: int = 0
    audit_timeline_ordered: bool = False
    image_exit_violations: list[str] = field(default_factory=list)
    endpoint_calls: dict = field(default_factory=dict)
    numbered_command_routed: bool = False
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        return {"steps": self.steps, "all_ok": self.all_ok,
                "transitions": self.transitions, "audit_events": self.audit_events,
                "audit_timeline_ordered": self.audit_timeline_ordered,
                "image_exit_violations": self.image_exit_violations,
                "endpoint_calls": self.endpoint_calls,
                "numbered_command_routed": self.numbered_command_routed,
                "elapsed_ms": round(self.elapsed_ms, 2)}

def _items():
    return [{"name": "保存", "box": {"x": 100, "y": 30, "w": 40, "h": 20}},
            {"name": "TreeTarget", "center": [550, 320]}]

class SwitchDrill:
    """多端点往返切换演练。"""
    def __init__(self) -> None:
        self.endpoints: list[_Endpoint] = []

    def _spawn(self, label: str, *replies) -> _Endpoint:
        ep = _Endpoint(label, *replies).start()
        self.endpoints.append(ep)
        return ep

    def _step(self, label: str, model: str, ep: _Endpoint, expected: str,
              agent: Any, caps: dict, cfg: Any, first: bool = False) -> DrillStep:
        st = DrillStep(label, model, ep.label, expected)
        try:
            if first:
                from .backends import build_agent
                cfg.model = model; cfg.base_url = ep.base_url
                cfg.vision_base_url = ep.base_url
                a, c = build_agent(config=cfg, ax_provider=lambda: _items())
                a.adaptive_config = cfg
                d = adaptive.decide(cfg, force=True)
                adaptive.apply(a, c, d)
                # 把演练用的 agent/caps 回填给调用方
                self._agent, self._caps = a, c
                agent, caps = a, c
                out = None
            else:
                out = ms.switch(agent, caps, cfg, model=model, base_url=ep.base_url)
            mode = getattr(getattr(agent, "adaptive_decision", None), "mode", "")
            st.actual_mode = mode
            h = getattr(agent, "hybrid", None)
            st.checks = {
                "mode": mode == expected,
                "image_flag": bool(caps["decision_model_receives_image"]) == (expected == "vision"),
                "video_guard": (type(getattr(agent, "video_pipeline", None)).__name__
                                == "TextOnlyVideoGuard") == (expected == "text_only"),
                "vision_backend": bool(getattr(getattr(agent.runtime, "vision", None),
                                               "backend", None)) == (expected == "vision"),
                "coordinator": getattr(h, "mode", None) == expected,
                "image_exits_clean": bool(h and h.image_exits().clean),
                "text_nodes": caps["text_observation_nodes"] == (2 if expected == "text_only" else 0),
                "switch_ok": bool(out.ok) if out is not None else True,
            }
            st.reason = out.reason if out is not None else "initial_build"
            st.ok = all(st.checks.values())
        except Exception as ex:
            diag.record("switch_drill.step", ex)
            st.reason = f"exception:{type(ex).__name__}"
            st.ok = False
        return st

    def run(self) -> DrillReport:
        t0 = time.monotonic()
        rep = DrillReport()
        ps.CACHE.clear(); vc.CACHE.clear()
        good = self._spawn("vision_endpoint", GOOD)
        bad = self._spawn("text_endpoint", NO_IMG)
        flaky = self._spawn("flaky_endpoint", GOOD, NO_IMG)
        try:
            cfg = asm._Cfg(good.base_url)
            cfg.vision_model = "probe-vision"
            cfg.vision_probe_rounds = 2
            cfg.vision_probe_timeout = 5.0
            cfg.vision_base_url = good.base_url
            seq = [
                ("initial_vision", "vision-model", good, "vision", True),
                ("to_text_only", "text-model", bad, "text_only", False),
                ("to_flaky", "flaky-model", flaky, "text_only", False),
                ("back_to_vision", "vision-model-2", good, "vision", False),
            ]
            agent: Any = None; caps: dict = {}
            for label, model, ep, expected, first in seq:
                st = self._step(label, model, ep, expected, agent, caps, cfg, first)
                if first:
                    agent, caps = self._agent, self._caps
                rep.steps.append(st.to_dict())
            rep.transitions = len(seq) - 1
            rep.all_ok = all(s["ok"] for s in rep.steps)
            h = getattr(agent, "hybrid", None)
            if h is not None:
                rep.audit_events = len(h.events)
                ts = [e.get("ts", 0) for e in h.events]
                rep.audit_timeline_ordered = all(b >= a for a, b in zip(ts, ts[1:]))
                rep.image_exit_violations = h.image_exits().violations
            rep.endpoint_calls = {e.label: e.calls for e in self.endpoints}
            # 抖动端点必须判 flaky，且不能用「偶尔答对」开图
            flaky_step = rep.steps[2]
            rep.steps[2]["checks"]["flaky_model_did_not_upgrade"] = (
                flaky_step["actual_mode"] == "text_only" and flaky.calls == 2)
            rep.all_ok = all(s["ok"] for s in rep.steps) and all(
                v for s in rep.steps for v in s["checks"].values())
            # 纯文本编号命令链路：切回 text_only 后跑一次真实转换
            ms.switch(agent, caps, cfg, model="drill-text", base_url=bad.base_url)
            from .planner_providers import ScriptedPlanner
            agent.planner = ScriptedPlanner(["#2\n", "done\n"])
            r = agent.handle("按编号操作窗口")
            # dry-run 下执行器按设计跳过，但命令必须真实路由到执行器并留痕
            trace = r.report.trace if r.report is not None else []
            rep.numbered_command_routed = any(
                t.get("cmd") == "click 550 320" and t.get("ok") for t in trace)
            rep.all_ok = rep.all_ok and rep.numbered_command_routed
            # v66: hybrid 缺失时旧写法会 AttributeError 被外层吞掉,
            # 改成如实记 0, 不伪造也不崩演练。
            _hybrid = getattr(agent, "hybrid", None)
            rep.audit_events = len(getattr(_hybrid, "events", []))
            rep.elapsed_ms = (time.monotonic() - t0) * 1000
            return rep
        finally:
            for e in self.endpoints: e.stop()
