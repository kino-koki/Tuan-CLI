# -*- coding: utf-8 -*-
"""ACP / Codex app-server 风格双向 JSON-RPC 桥。

让 VSCode / Zed / JetBrains 的 ACP 客户端以「线程 + turn」方式驱动桌面 Agent，
与 Tuan-CLI 已有的 ACP 生态对齐。事件以 notification 形式流式推出。
"""
from __future__ import annotations

import itertools
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

@dataclass
class Thread:
    id: int
    title: str = ""
    created: float = field(default_factory=time.monotonic)
    turns: list[dict] = field(default_factory=list)
    active: bool = True

class ACPBridge:
    def __init__(self, agent: Any, emit: Optional[Callable[[dict], None]] = None) -> None:
        self.agent = agent
        self.emit = emit or (lambda x: None)
        self._tid = itertools.count(1)
        self._uid = itertools.count(1)
        self.threads: dict[int, Thread] = {}
        self.initialized = False
        self.client_caps: dict = {}
        self.stats = {"requests": 0, "turns": 0, "events": 0, "interrupts": 0}

    def _event(self, method: str, params: dict) -> None:
        self.stats["events"] += 1
        self.emit({"jsonrpc": "2.0", "method": method, "params": params})

    def _ok(self, rid: Any, result: Any) -> dict:
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def _err(self, rid: Any, code: int, msg: str) -> dict:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": msg}}

    def handle(self, req: dict) -> Optional[dict]:
        self.stats["requests"] += 1
        rid, m, p = req.get("id"), req.get("method", ""), req.get("params", {}) or {}
        if m == "initialize":
            self.initialized = True; self.client_caps = p.get("capabilities", {})
            return self._ok(rid, {"protocolVersion": 1,
                                  "agentCapabilities": {"threads": True, "turns": True,
                                                        "interrupt": True, "streaming": True,
                                                        "safetyPreview": True, "probe": True,
                                                        "videoTokens": True, "desktopEval": True,
                                                        "contract": True, "visionProbe": True,
                                                        "adaptive": True}})
        if m == "thread/start":
            t = Thread(next(self._tid), str(p.get("title", "")))
            self.threads[t.id] = t
            self._event("thread/started", {"threadId": t.id, "title": t.title})
            return self._ok(rid, {"threadId": t.id})
        if m == "thread/list":
            return self._ok(rid, {"threads": [{"id": t.id, "title": t.title,
                                               "active": t.active} for t in self.threads.values()]})
        if m == "thread/archive":
            # v72: 与下方 turn/start 的 t 不同形状 (Thread|None vs Thread), 改名隔离。
            archived = self.threads.get(int(p.get("threadId", -1)))
            if archived: archived.active = False
            return self._ok(rid, {"ok": bool(archived)})
        if m == "turn/start":
            tid = int(p.get("threadId", -1))
            t = self.threads.get(tid)
            if not t: return self._err(rid, -32602, "unknown threadId")
            uid = next(self._uid)
            text = str(p.get("text", ""))
            self._event("turn/started", {"threadId": tid, "turnId": uid})
            r = self.agent.handle(text)
            rep = r.report
            item = {"turnId": uid, "path": r.path, "reason": rep.reason if rep else "",
                    "commands": rep.commands if rep else 0,
                    "executed": rep.executed if rep else 0,
                    "denied": rep.denied if rep else 0,
                    "latency_ms": round(r.latency_ms, 2)}
            t.turns.append(item); self.stats["turns"] += 1
            for tr in (rep.trace if rep else []):
                self._event("item/completed", {"threadId": tid, "turnId": uid,
                                               "item": tr})
            self._event("turn/completed", {"threadId": tid, "turnId": uid,
                                           "status": item["reason"]})
            return self._ok(rid, item)
        if m == "turn/interrupt":
            self.stats["interrupts"] += 1
            out = self.agent.stop("acp_interrupt")
            self._event("turn/interrupted", {"threadId": p.get("threadId"),
                                             "reason": "acp_interrupt"})
            return self._ok(rid, out)
        if m == "safety/preview":
            return self._ok(rid, self.agent.impact(str(p.get("text", ""))))
        if m == "status/read":
            return self._ok(rid, self.agent.status())
        if m == "probe/run":
            pr = getattr(getattr(self.agent, "runtime", None), "probe", None)
            if pr is None:
                from .activation_probe import TwoStageProbe
                pr = TwoStageProbe()
            return self._ok(rid, pr.assess(str(p.get("text", ""))))
        if m == "video/tokens":
            from .mcp_server import MCPServer
            srv = MCPServer(self.agent, __import__('io').StringIO(''), __import__('io').StringIO(''))
            return self._ok(rid, srv._call_tool("cua_video_tokens",
                                                {"frames": p.get("frames", 4)}))
        if m == "desktop/eval":
            from .desktop_eval import DesktopEvalHarness, available
            if not available(): return self._ok(rid, {"available": False})
            return self._ok(rid, DesktopEvalHarness().run().__dict__)
        if m == "contract/read":
            from .api_contract import snapshot, verify
            return self._ok(rid, {"snapshot": snapshot(), "verify": verify()})
        if m == "vision/probe":
            from .vision_capability import probe_from_config
            from .config import CuaConfig
            return self._ok(rid, probe_from_config(CuaConfig.load(),
                            force=bool(p.get("force"))).to_dict())
        if m == "adaptive/build":
            from . import adaptive
            from .config import CuaConfig
            a, caps, d = adaptive.build_adaptive(CuaConfig.load(),
                            mode=str(p.get("mode") or "auto"),
                            force=bool(p.get("force")))
            return self._ok(rid, {"mode": d.mode, "probe": d.probe.to_dict(),
                                  "capabilities": d.capabilities,
                                  "text_only_enforced": getattr(a, "text_only_enforced", None)})
        if m == "adaptive/smoke":
            from .adaptive_smoke import run_all
            return self._ok(rid, run_all())
        if m == "parallel/main":
            from .parallel_runtime_drill import ParallelRuntimeDrill
            return self._ok(rid, ParallelRuntimeDrill().run().to_dict())
        if m == "structure/check":
            from . import layers
            return self._ok(rid, layers.report())
        if m == "parallel/drill":
            from .parallel_drill import ParallelDrill
            return self._ok(rid, ParallelDrill().run().to_dict())
        if m == "temporal/drill":
            from .temporal_drill import TemporalDrill
            return self._ok(rid, TemporalDrill().run().to_dict())
        if m == "effect/drill":
            from .effect_drill import EffectDrill
            return self._ok(rid, EffectDrill().run().to_dict())
        if m == "readme/check":
            from .readme_contract import verify as verify_readme
            return self._ok(rid, verify_readme().to_dict())
        if m == "audio/gateway":
            g = getattr(self.agent, "audio_gateway", None)
            return self._ok(rid, g.report() if g is not None else {"available": False})
        if m == "voice/drill":
            from .voice_preemption_drill import VoicePreemptionDrill
            return self._ok(rid, VoicePreemptionDrill().run().to_dict())
        if m == "benchmark/skydive":
            from .skydive_benchmark import SkydiveBenchmark
            return self._ok(rid, SkydiveBenchmark(
                iterations=int(p.get("iterations") or 30)).run().to_dict())
        if m == "action/ledger":
            from .action_ledger import ActionLedger
            led = ActionLedger(self.agent)
            risk = str(p.get("risk") or "")
            return self._ok(rid, led.by_risk(risk) if risk else led.report())
        if m == "action/ledger-drill":
            from .action_ledger_drill import ActionLedgerDrill
            return self._ok(rid, ActionLedgerDrill().run().to_dict())
        if m == "blocked/alternatives":
            from .blocked_alternatives import for_agent
            return self._ok(rid, for_agent(self.agent,
                                           str(p.get("text") or ""),
                                           str(p.get("reason") or "")))
        if m == "cache/coexistence":
            from .cache_coexistence_drill import CoexistenceDrill
            return self._ok(rid, CoexistenceDrill().run().to_dict())
        if m == "vision/bridge":
            h = getattr(self.agent, "hybrid", None)
            if h is None: return self._ok(rid, {"available": False})
            return self._ok(rid, {"available": True,
                                  "report": h.vision_bridge.report()})
        if m == "budget/drill":
            from .budget_drill import BudgetDrill
            return self._ok(rid, BudgetDrill(
                max_image_calls=int(p.get("max_image_calls") or 1)).run().to_dict())
        if m == "switch/drill":
            from .switch_drill import SwitchDrill
            return self._ok(rid, SwitchDrill().run().to_dict())
        if m == "adaptive/switch":
            from . import model_switch as _ms
            from .config import CuaConfig
            r = _ms.switch(self.agent, None, CuaConfig.load(),
                           model=str(p.get("model") or ""),
                           base_url=str(p.get("base_url") or ""),
                           mode=str(p.get("mode") or "auto"))
            return self._ok(rid, r.to_dict())
        if m == "text-only/eval":
            from .text_only_eval import TextOnlyEvalHarness
            return self._ok(rid, TextOnlyEvalHarness().run().to_dict())
        if m == "hybrid/audit":
            from .hybrid_audit import audit_agent
            a = audit_agent(self.agent)
            return self._ok(rid, {"summary": a.summary(),
                                  "events": a.query(kind=str(p.get("kind") or ""),
                                                    mode=str(p.get("mode") or ""))})
        if m == "runtime/policy":
            from . import runtime_policy as _rp
            pol = getattr(self.agent, "runtime_policy", None) or _rp.RuntimePolicy(
                str(p.get("mode") or "vision"))
            pol.set_mode(str(p.get("mode") or "vision"))
            text = str(p.get("text", ""))
            return self._ok(rid, {"classify": _rp.classify(text),
                                  "plan": pol.plan(text).to_dict(),
                                  "report": pol.report()})
        if m == "diag/read":
            from . import diag
            return self._ok(rid, {"count": diag.count(), "log": diag.error_log()[-32:]})
        if m.startswith("notifications/"):
            return None
        return self._err(rid, -32601, f"unknown method: {m}")

    def handle_line(self, line: str) -> Optional[dict]:
        try: return self.handle(json.loads(line))
        except Exception: return self._err(None, -32700, "parse error")
