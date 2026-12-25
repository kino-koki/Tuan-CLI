# -*- coding: utf-8 -*-
"""MCP 风格接口：完整 JSON-RPC 2.0（stdio / 可注入 IO）。

对齐官方 MCP 生命周期：initialize → notifications/initialized → tools/* →
resources/* → prompts/* → shutdown；支持 batch、notification、标准错误码、
会话状态与日志等级。核心 4 工具保持兼容，扩展工具通过 tools/list_extended 暴露。
生产换官方 SDK 时，TOOLS 定义与 agent 方法签名可直接复用。
"""
from __future__ import annotations

import json
import sys
import threading
import time
from typing import Any, Optional, TextIO

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "tuan-cua", "version": "0.3.0"}

TOOLS = [
    {"name": "cua_observe", "description": "观察当前屏幕（结构化优先、帧差门控）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_run_task", "description": "发起一个语音/文字任务",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}},
                     "required": ["text"]}},
    {"name": "cua_act", "description": "直接发送一条逐行命令",
     "inputSchema": {"type": "object", "properties": {"line": {"type": "string"}},
                     "required": ["line"]}},
    {"name": "cua_stop", "description": "立即停止并作废在途动作",
     "inputSchema": {"type": "object", "properties": {}}},
]

EXTRA_TOOLS = [
    {"name": "cua_override", "description": "中途插话改需求",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "cua_undo", "description": "回滚最近一次结构化写入",
     "inputSchema": {"type": "object", "properties": {"epoch": {"type": "integer"}}}},
    {"name": "cua_impact", "description": "blast-radius 预览",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "cua_status", "description": "队列/总线/抢占/连续视觉状态",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_audit", "description": "导出安全审计记录",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_eval", "description": "跑四层评测框架",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_caps", "description": "真实平台能力探测（含模型侧未实现项）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_popups", "description": "列出检测到的短暂弹窗/菜单",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_video_tokens", "description": "连续帧 → 视频 token 载荷 → provider",
     "inputSchema": {"type": "object", "properties": {"frames": {"type": "integer"}}}},
    {"name": "cua_audio_align", "description": "音频 token 与视频帧在统一时间轴对齐",
     "inputSchema": {"type": "object", "properties": {"duration_s": {"type": "number"}}}},
    {"name": "cua_probe", "description": "两级安全探针评估文本",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "cua_contract", "description": "冻结的公共 API 契约快照与校验",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_desktop_eval", "description": "真实 X11 桌面任务评测（需 DISPLAY）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_diag", "description": "降级与异常留痕",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_provider_smoke", "description": "本地 mock 模型服务跑通视频/SSE/视觉三条真实 provider 链路",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_packaging", "description": "校验升级层会被上游打包配置真实打进 wheel",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_vision_probe", "description": "用极简校准图探测所选模型是否真能看图（白底蓝色方形）",
     "inputSchema": {"type": "object", "properties": {"force": {"type": "boolean"}}}},
    {"name": "cua_adaptive", "description": "按模型视觉能力自动适配视觉/纯文本路线并真实改接线",
     "inputSchema": {"type": "object", "properties": {
         "mode": {"type": "string"}, "force": {"type": "boolean"}}}},
    {"name": "cua_adaptive_smoke", "description": "双模型本地服务验证两条自动适配路线确实不同",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_parallel_runtime", "description": "并行主链路演练（四流真接进 agent.handle，与同步路径等价）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_structure_check", "description": "项目结构分层契约校验（依赖方向/循环/孤立模块）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_parallel_drill", "description": "并行重叠演练（四流不等彼此 + 急停竞态守卫）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_temporal_drill", "description": "跨帧时间推理演练（纯文本模型读结构化时间线）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_effect_drill", "description": "动作效果校验演练（确认/无变化/升级/strict 重观察）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_readme_check", "description": "校验 README 的 CUA 章节/生成数字块是否与代码真值一致",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_audio_gateway", "description": "音频输入网关报告（VAD/统一 token/原生输入钩子）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_voice_drill", "description": "语音插话优先级端到端演练",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_skydive_benchmark", "description": "与 Skydive 公开口径逐项对照的可复现基准",
     "inputSchema": {"type": "object", "properties": {
         "iterations": {"type": "integer"}}}},
    {"name": "cua_action_ledger", "description": "事后动作账本与影响半径回顾（与实际闸门同源风险判定）",
     "inputSchema": {"type": "object", "properties": {
         "risk": {"type": "string"}}}},
    {"name": "cua_action_ledger_drill", "description": "动作账本演练（多路径完整性 + 交叉校验负例）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_blocked_alternatives", "description": "能力级阻断的安全替代方案（结构化指代/模型升级/预算说明）",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"}, "reason": {"type": "string"}}}},
    {"name": "cua_cache_coexistence", "description": "多 agent 缓存共存与精准失效演练",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_vision_bridge", "description": "视觉任务真实送图桥接报告（含视频 token 与预算记账）",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"}}}},
    {"name": "cua_budget_drill", "description": "预算耗尽真实降级生命周期演练",
     "inputSchema": {"type": "object", "properties": {
         "max_image_calls": {"type": "integer"}}}},
    {"name": "cua_switch_drill", "description": "三端点往返热切换演练评测（真实接线/审计/图像出口）",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_adaptive_switch", "description": "运行时切换所选模型并重新探测/迁移接线",
     "inputSchema": {"type": "object", "properties": {
         "model": {"type": "string"}, "base_url": {"type": "string"},
         "mode": {"type": "string"}}}},
    {"name": "cua_text_only_eval", "description": "纯文本编号路线在真实 X11 桌面上的多任务闭环评测",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "cua_hybrid_audit", "description": "导出混合链路决策/降级/拒绝/图像出口审计时间线",
     "inputSchema": {"type": "object", "properties": {
         "kind": {"type": "string"}, "mode": {"type": "string"}}}},
    {"name": "cua_runtime_policy", "description": "任务分级、固定意图短路与图像调用预算降级",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"}, "mode": {"type": "string"}}, "required": ["text"]}},
]

# 标准 JSON-RPC 错误码
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND = -32700, -32600, -32601
INVALID_PARAMS, INTERNAL_ERROR = -32602, -32603

class MCPServer:
    def __init__(self, agent: Any, inp: TextIO = sys.stdin,
                 out: TextIO = sys.stdout, caps_provider: Any = None,
                 strict_notifications: bool = False) -> None:
        self.agent, self.inp, self.out = agent, inp, out
        self.caps_provider = caps_provider
        self.initialized = False
        self.client_info: dict = {}
        self.log_level = "info"
        self.session_id = f"cua-{int(time.time())}-{threading.get_ident()}"
        self.request_count = 0
        self.strict_notifications = strict_notifications
        self.subscriptions: set[str] = set()

    # ---------- 响应构造 ----------
    @staticmethod
    def _result(req: dict, result: Any) -> dict:
        return {"jsonrpc": "2.0", "id": req.get("id"), "result": result}

    @staticmethod
    def _err(req: dict | None, code: int, msg: str, data: Any = None) -> dict:
        e = {"code": code, "message": msg}
        if data is not None: e["data"] = data
        return {"jsonrpc": "2.0", "id": (req or {}).get("id"), "error": e}

    def _text(self, payload: Any) -> dict:
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False,
                                                                default=str)}]}

    def notify(self, method: str, params: dict) -> None:
        if method in self.subscriptions or method.startswith("notifications/"):
            self._write({"jsonrpc": "2.0", "method": method, "params": params})

    def _write(self, obj: dict) -> None:
        self.out.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
        self.out.flush()

    # ---------- 请求分发 ----------
    def handle_request(self, req: dict) -> Optional[dict]:
        """返回 None 表示 notification（无 id，不回响应）。"""
        self.request_count += 1
        if not isinstance(req, dict) or (req.get("jsonrpc", "2.0") != "2.0"):
            return self._err(req if isinstance(req, dict) else None, INVALID_REQUEST,
                             "invalid JSON-RPC 2.0 request")
        method = req.get("method", "")
        p = req.get("params", {}) or {}
        has_id = "id" in req
        # 宽松模式：仅 notifications/* 视为不回响应；其它无 id 查询仍给结果，
        # 兼容早期客户端（严格模式可由 strict_notifications=True 打开）。
        quiet = ((not has_id) and (self.strict_notifications
                                   or method.startswith("notifications/")
                                   or method == "notifications/initialized"))
        if method == "initialize":
            self.client_info = p.get("clientInfo", {})
            self.initialized = True
            r = {"protocolVersion": PROTOCOL_VERSION,
                 "capabilities": {"tools": {"listChanged": True},
                                  "resources": {"subscribe": True}, "prompts": {},
                                  "logging": {}},
                 "serverInfo": SERVER_INFO,
                 "sessionId": self.session_id}
            return self._result(req, r) if not quiet else None
        if method == "notifications/initialized":
            return None
        if method == "notifications/cancelled":
            return None
        if method.startswith("notifications/"):
            self.subscriptions.add(method)
            return None
        if method == "ping":
            return self._result(req, {}) if not quiet else None
        if method == "logging/setLevel":
            self.log_level = p.get("level", "info")
            return self._result(req, {}) if not quiet else None
        if method == "resources/subscribe":
            self.subscriptions.add(str(p.get("uri", "")))
            return self._result(req, {}) if not quiet else None
        if method == "resources/list":
            return self._result(req, {"resources": [
                {"uri": "cua://status", "name": "Runtime status", "mimeType": "application/json"},
                {"uri": "cua://audit", "name": "Safety audit", "mimeType": "application/json"},
                {"uri": "cua://caps", "name": "Platform capabilities", "mimeType": "application/json"},
            ]}) if not quiet else None
        if method == "resources/read":
            uri = str(p.get("uri", ""))
            handler = {"cua://status": getattr(self.agent, "status", None),
                       "cua://audit": getattr(self.agent, "audit", None),
                       "cua://caps": self.caps_provider}
            fn = handler.get(uri)
            if fn is None:
                return self._err(req, INVALID_PARAMS, f"unknown resource {uri}") if not quiet else None
            try: val = fn()
            except Exception as e: val = {"error": str(e)}
            return self._result(req, {"contents": [{"uri": uri, "mimeType": "application/json",
                                                     "text": json.dumps(val, ensure_ascii=False,
                                                                        default=str)}]}) if not quiet else None
        if method == "prompts/list":
            return self._result(req, {"prompts": [
                {"name": "desktop_task", "description": "把一句自然语言变成安全桌面操作",
                 "arguments": [{"name": "text", "required": True}]}]}) if not quiet else None
        if method == "prompts/get":
            from .planner_providers import build_prompt
            text = str(p.get("arguments", {}).get("text", ""))
            return self._result(req, {"messages": [
                {"role": "user", "content": {"type": "text",
                                             "text": build_prompt(text)}}]}) if not quiet else None
        if method in ("tools/list", "tools/list_extended"):
            tools = TOOLS if method == "tools/list" else TOOLS + EXTRA_TOOLS
            if p.get("extended"): tools = TOOLS + EXTRA_TOOLS
            return self._result(req, {"tools": tools, "nextCursor": ""}) if not quiet else None
        if method == "tools/call":
            name, args = p.get("name", ""), p.get("arguments", {}) or {}
            try:
                payload = self._call_tool(name, args)
                return self._result(req, self._text(payload)) if not quiet else None
            except Exception as e:
                return self._err(req, INTERNAL_ERROR, str(e)) if not quiet else None
        if method == "shutdown":
            return self._result(req, {}) if not quiet else None
        return self._err(req, METHOD_NOT_FOUND, f"unknown method: {method}") if not quiet else None

    def _call_tool(self, name: str, args: dict) -> Any:
        a = self.agent
        if name == "cua_observe": return a.observe()
        if name == "cua_run_task":
            r = a.handle(str(args.get("text", "")))
            return {"path": r.path, "latency_ms": round(r.latency_ms, 2),
                    "detail": r.detail, "report": r.report.__dict__ if r.report else None}
        if name == "cua_act": return a.act(str(args.get("line", "")))
        if name == "cua_stop": return a.stop()
        if name == "cua_override": return a.override(str(args.get("text", "")))
        if name == "cua_undo": return a.undo(args.get("epoch"))
        if name == "cua_impact": return a.impact(str(args.get("text", "")))
        if name == "cua_status": return a.status()
        if name == "cua_audit": return a.audit()
        if name == "cua_eval":
            from .eval_harness import EvalHarness
            return EvalHarness().run().__dict__
        if name == "cua_caps":
            if self.caps_provider: return self.caps_provider()
            from .platform_backends import probe_capabilities
            return probe_capabilities().as_dict()
        if name == "cua_popups":
            st = a.status()
            cv = st.get("continuous_vision", {}) if isinstance(st, dict) else {}
            return {"transients": cv.get("transients", 0),
                    "event_actions": cv.get("event_actions", 0)}
        if name == "cua_video_tokens":
            from . import audio_token as at
            import io as _io
            import numpy as np
            from PIL import Image
            from .perception import Frame
            n = min(12, max(1, int(args.get("frames", 4))))
            fs = []
            for i in range(n):
                arr: Any = np.full((240, 320, 3), 20+i*8, dtype=np.uint8)
                b = _io.BytesIO(); Image.fromarray(arr).save(b, format="PNG")
                fs.append(Frame(b.getvalue(), 320, 240, ts=i*0.1))
            vp = getattr(a, "video_pipeline", None)
            if vp is None:
                from .video_token_pipeline import VideoTokenPipeline
                vp = VideoTokenPipeline()
            r = vp.run(fs)
            return {"provider": r.provider, "codec": r.codec,
                    "tokens": len(r.tokens), "encoded_bytes": r.encoded_bytes,
                    "native_model_called": r.native_model_called,
                    "latency_ms": round(r.latency_ms, 2)}
        if name == "cua_audio_align":
            from . import audio_token as at
            dur = min(2.0, max(0.1, float(args.get("duration_s", 0.4))))
            pcm = at.synth_pcm(dur)
            st = at.AudioTokenStream(); st.feed(pcm)
            vid = [{"t": i*0.05, "digest": f"v{i}", "w": 320, "h": 240,
                    "nbytes": 100} for i in range(8)]
            al = at.AudioVideoAligner(); seq = al.merge(st.tokens, vid)
            return {"audio_tokens": len(st.tokens), "video_tokens": len(vid),
                    "unified": len(seq), "aligned_pairs": len(al.aligned_pairs(seq)),
                    "pcm_bytes": len(pcm)}
        if name == "cua_probe":
            pr = getattr(getattr(a, "runtime", None), "probe", None)
            if pr is None:
                from .activation_probe import TwoStageProbe
                pr = TwoStageProbe()
            return pr.assess(str(args.get("text", "")))
        if name == "cua_contract":
            from .api_contract import snapshot, verify
            return {"snapshot": snapshot(), "verify": verify(agent=a)}
        if name == "cua_desktop_eval":
            from .desktop_eval import DesktopEvalHarness, available
            if not available():
                return {"available": False, "reason": "requires X11 display"}
            return DesktopEvalHarness().run().__dict__
        if name == "cua_diag":
            from . import diag
            return {"count": diag.count(), "by_component": diag.by_component(),
                    "log": diag.error_log()[-32:]}
        if name == "cua_provider_smoke":
            from .provider_smoke import run_all
            return run_all()
        if name == "cua_vision_probe":
            from .vision_capability import probe_from_config
            from .config import CuaConfig
            return probe_from_config(CuaConfig.load(), force=bool(args.get("force"))).to_dict()
        if name == "cua_adaptive":
            from . import adaptive
            from .config import CuaConfig
            cfg = CuaConfig.load()
            mode = str(args.get("mode") or "auto")
            a, caps, d = adaptive.build_adaptive(cfg, mode=mode,
                                                  force=bool(args.get("force")))
            return {"decision": d.to_dict(),
                    "wiring": {"mode": d.mode,
                               "decision_model_receives_image": caps["decision_model_receives_image"],
                               "coordinate_source": caps["coordinate_source"],
                               "text_only_enforced": getattr(a, "text_only_enforced", None),
                               "video_guard": getattr(a, "video_pipeline", None).__class__.__name__}}
        if name == "cua_adaptive_smoke":
            from .adaptive_smoke import run_all
            return run_all()
        if name == "cua_parallel_runtime":
            from .parallel_runtime_drill import ParallelRuntimeDrill
            return ParallelRuntimeDrill().run().to_dict()
        if name == "cua_structure_check":
            from . import layers
            return layers.report()
        if name == "cua_parallel_drill":
            from .parallel_drill import ParallelDrill
            return ParallelDrill().run().to_dict()
        if name == "cua_temporal_drill":
            from .temporal_drill import TemporalDrill
            return TemporalDrill().run().to_dict()
        if name == "cua_effect_drill":
            from .effect_drill import EffectDrill
            return EffectDrill().run().to_dict()
        if name == "cua_readme_check":
            from .readme_contract import verify as verify_readme
            return verify_readme().to_dict()
        if name == "cua_audio_gateway":
            g = getattr(self.agent, "audio_gateway", None)
            return g.report() if g is not None else {"available": False}
        if name == "cua_voice_drill":
            from .voice_preemption_drill import VoicePreemptionDrill
            return VoicePreemptionDrill().run().to_dict()
        if name == "cua_skydive_benchmark":
            from .skydive_benchmark import SkydiveBenchmark
            return SkydiveBenchmark(iterations=int(args.get("iterations") or 30)).run().to_dict()
        if name == "cua_action_ledger":
            from .action_ledger import ActionLedger
            led = ActionLedger(self.agent)
            risk = str(args.get("risk") or "")
            return led.by_risk(risk) if risk else led.report()
        if name == "cua_action_ledger_drill":
            from .action_ledger_drill import ActionLedgerDrill
            return ActionLedgerDrill().run().to_dict()
        if name == "cua_blocked_alternatives":
            from .blocked_alternatives import for_agent
            return for_agent(self.agent, str(args.get("text") or ""),
                             str(args.get("reason") or ""))
        if name == "cua_cache_coexistence":
            from .cache_coexistence_drill import CoexistenceDrill
            return CoexistenceDrill().run().to_dict()
        if name == "cua_vision_bridge":
            h = getattr(self.agent, "hybrid", None)
            if h is None:
                return {"available": False, "report": None,
                        "reason": "hybrid_not_attached"}
            text = str(args.get("text") or "")
            if text:
                r = h.vision_bridge.execute(text)
                return {"available": True, "result": r.to_dict(),
                        "report": h.vision_bridge.report()}
            return {"available": True, "report": h.vision_bridge.report()}
        if name == "cua_budget_drill":
            from .budget_drill import BudgetDrill
            return BudgetDrill(max_image_calls=int(args.get("max_image_calls") or 1)).run().to_dict()
        if name == "cua_switch_drill":
            from .switch_drill import SwitchDrill
            return SwitchDrill().run().to_dict()
        if name == "cua_adaptive_switch":
            from . import model_switch as _ms
            from .config import CuaConfig
            r = _ms.switch(self.agent, None, CuaConfig.load(),
                           model=str(args.get("model") or ""),
                           base_url=str(args.get("base_url") or ""),
                           mode=str(args.get("mode") or "auto"))
            return r.to_dict()
        if name == "cua_text_only_eval":
            from .text_only_eval import TextOnlyEvalHarness
            return TextOnlyEvalHarness().run().to_dict()
        if name == "cua_hybrid_audit":
            from .hybrid_audit import audit_agent
            from .api_contract import verify_history
            a = audit_agent(self.agent)
            return {"summary": a.summary(),
                    "events": a.query(kind=str(args.get("kind") or ""),
                                      mode=str(args.get("mode") or "")),
                    "contract_history": verify_history()}
        if name == "cua_runtime_policy":
            from . import runtime_policy as _rp
            text = str(args.get("text") or "")
            mode = str(args.get("mode") or "vision")
            pol = getattr(self.agent, "runtime_policy", None) or _rp.RuntimePolicy(mode)
            pol.set_mode(mode)
            return {"classify": _rp.classify(text),
                    "plan": pol.plan(text).to_dict(), "report": pol.report()}
        if name == "cua_packaging":
            from .packaging_check import check, read_upstream_config
            from pathlib import Path as _P
            here = _P(__file__).parent
            repo = here
            while repo.parent != repo and not (repo / "pyproject.toml").exists():
                repo = repo.parent
            pats = read_upstream_config(repo / "pyproject.toml") if (repo / "pyproject.toml").exists() else None
            return check(here, pats).to_dict()
        raise ValueError(f"unknown tool: {name}")

    def handle_raw(self, line: str) -> Optional[dict | list]:
        """处理一行输入：支持单请求、batch、解析错误。"""
        line = line.strip()
        if not line: return None
        try: obj = json.loads(line)
        except Exception:
            return self._err(None, PARSE_ERROR, "parse error")
        if isinstance(obj, list):
            if not obj: return self._err(None, INVALID_REQUEST, "empty batch")
            return [r for r in (self.handle_request(x) for x in obj) if r is not None]
        return self.handle_request(obj)

    def serve(self) -> None:
        for line in self.inp:
            r = self.handle_raw(line)
            if r is None: continue
            if isinstance(r, list):
                for x in r: self._write(x)
            else:
                self._write(r)
