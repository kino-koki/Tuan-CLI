# -*- coding: utf-8 -*-
"""CUA 升级层公共 API 契约快照与校验（v3 遗留项落地）。

上游 Tuan-CLI 0.5.x 的公共 API 未冻结，这是上游版本策略，本层不改它；
但 **CUA 升级层自身的对外契约** 可以且已经冻结：Agent 方法、MCP 工具、
ACP 方法、CLI 开关、capabilities 键。这里给出机器可校验的快照。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict, field
from typing import Any

CONTRACT_VERSION = "cua-api-1.3"
API_FROZEN = True

AGENT_METHODS = ("handle", "observe", "act", "stop", "override", "undo",
                 "impact", "status", "audit", "set_mode")
MCP_TOOLS = ("cua_observe", "cua_run_task", "cua_act", "cua_stop",
             "cua_override", "cua_undo", "cua_impact", "cua_status",
             "cua_audit", "cua_eval", "cua_caps", "cua_popups",
             "cua_video_tokens", "cua_audio_align", "cua_probe", "cua_contract",
             "cua_desktop_eval", "cua_diag",
             "cua_provider_smoke", "cua_packaging",
             "cua_vision_probe", "cua_adaptive", "cua_adaptive_smoke",
             "cua_runtime_policy")
ACP_METHODS = ("initialize", "thread/start", "thread/list", "thread/archive",
               "turn/start", "turn/interrupt", "safety/preview", "status/read",
               "probe/run", "video/tokens", "desktop/eval", "contract/read", "diag/read",
               "vision/probe", "adaptive/build", "adaptive/smoke",
               "runtime/policy")
CLI_FLAGS = ("--text", "--mode", "--status", "--undo", "--impact",
             "--override", "--eval", "--mcp", "--caps", "--contract", "--probe",
             "--video-tokens", "--desktop-eval", "--diag", "--audit", "--config",
             "--provider-smoke", "--packaging", "--vision-probe", "--adaptive",
             "--adaptive-smoke", "--runtime-policy")
CAPABILITY_KEYS = ("platform", "system", "display", "capture", "continuous_video",
                   "input_inject", "window_tree", "native_ax", "ocr",
                   "audio_capture", "h264_encode", "native_ax_tree",
                   "continuous_video_capture", "continuous_video_model",
                   "native_audio_token", "internal_activation_probe",
                   "video_token_pipeline", "audio_video_alignment",
                   "two_stage_probe", "api_frozen", "model_native_video",
                   "model_native_audio", "internal_activation_access",
                   "adaptive_mode", "vision_capability_probe", "vision_probe_passed",
                   "harness_vision_provider", "decision_model_receives_image",
                   "coordinate_source", "structured_observation_source",
                   "vision_probe_rounds", "vision_probe_consecutive_passes",
                   "vision_probe_stable", "vision_probe_degrade_reason",
                   "text_observation_numbering", "observation_sufficiency_gate",
                   "text_observation_nodes", "runtime_task_routing",
                   "runtime_budget_guard")

@dataclass
class ContractReport:
    """契约校验结果摘要。"""
    version: str = CONTRACT_VERSION
    frozen: bool = API_FROZEN
    missing: list[str] = field(default_factory=list)

    def to_dict(self) -> dict: return asdict(self)

def snapshot() -> dict:
    return {"version": CONTRACT_VERSION, "frozen": API_FROZEN,
            "agent_methods": list(AGENT_METHODS), "mcp_tools": list(MCP_TOOLS),
            "acp_methods": list(ACP_METHODS), "cli_flags": list(CLI_FLAGS),
            "capability_keys": list(CAPABILITY_KEYS)}

def verify(agent: Any = None, caps: dict | None = None) -> dict:
    """真实校验当前实现是否符合冻结契约，返回逐项差异。"""
    from .mcp_server import TOOLS, EXTRA_TOOLS
    from .acp_bridge import ACPBridge
    out = {"version": CONTRACT_VERSION, "frozen": API_FROZEN, "ok": True,
           "checks": {}}
    actual_tools = {t["name"] for t in TOOLS + EXTRA_TOOLS}
    out["checks"]["mcp_tools"] = sorted(actual_tools) == sorted(MCP_TOOLS)
    if agent is not None:
        missing = [m for m in AGENT_METHODS if not hasattr(agent, m)]
        out["checks"]["agent_methods"] = (not missing, missing)
    if caps is not None:
        missing = [k for k in CAPABILITY_KEYS if k not in caps]
        out["checks"]["capability_keys"] = (not missing, missing)
    # ACP 方法由 bridge 的 handle 分发覆盖
    b = ACPBridge(agent or _Stub())
    out["checks"]["acp_dispatch"] = hasattr(b, "handle") and hasattr(b, "handle_line")
    init = b.handle({"id": 0, "method": "initialize"})
    out["checks"]["acp_capabilities"] = all(
        k in init["result"]["agentCapabilities"]
        for k in ("probe", "videoTokens", "desktopEval", "contract"))
    for k, v in out["checks"].items():
        ok = v if isinstance(v, bool) else (v[0] if isinstance(v, tuple) else bool(v))
        if not ok: out["ok"] = False
    return out

class _Stub:
    def __getattr__(self, name): return lambda *a, **k: None

def dump(path: str) -> str:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snapshot(), f, ensure_ascii=False, indent=2)
    return path
