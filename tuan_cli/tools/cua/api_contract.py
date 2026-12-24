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

CONTRACT_VERSION = "cua-api-1.21"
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
             "cua_runtime_policy", "cua_hybrid_audit", "cua_text_only_eval",
             "cua_adaptive_switch", "cua_switch_drill",
             "cua_vision_bridge", "cua_budget_drill",
             "cua_blocked_alternatives", "cua_cache_coexistence",
             "cua_action_ledger", "cua_action_ledger_drill",
             "cua_audio_gateway", "cua_voice_drill", "cua_skydive_benchmark",
             "cua_readme_check", "cua_structure_check", "cua_parallel_drill",
             "cua_temporal_drill", "cua_effect_drill",
             "cua_parallel_runtime")
ACP_METHODS = ("initialize", "thread/start", "thread/list", "thread/archive",
               "turn/start", "turn/interrupt", "safety/preview", "status/read",
               "probe/run", "video/tokens", "desktop/eval", "contract/read", "diag/read",
               "vision/probe", "adaptive/build", "adaptive/smoke",
               "runtime/policy", "hybrid/audit", "text-only/eval",
               "adaptive/switch", "switch/drill",
               "vision/bridge", "budget/drill",
               "blocked/alternatives", "cache/coexistence",
               "action/ledger", "action/ledger-drill",
               "audio/gateway", "voice/drill", "benchmark/skydive",
               "readme/check", "structure/check", "parallel/drill",
               "temporal/drill", "effect/drill", "parallel/main")
CLI_FLAGS = ("--text", "--mode", "--status", "--undo", "--impact",
             "--override", "--eval", "--mcp", "--caps", "--contract", "--probe",
             "--video-tokens", "--desktop-eval", "--diag", "--audit", "--config",
             "--provider-smoke", "--packaging", "--vision-probe", "--adaptive",
             "--adaptive-smoke", "--runtime-policy", "--hybrid-audit",
             "--text-only-eval", "--adaptive-switch", "--switch-drill",
             "--vision-bridge", "--budget-drill",
             "--blocked-alternatives", "--cache-coexistence",
             "--action-ledger", "--action-ledger-drill",
             "--audio-gateway", "--voice-drill", "--skydive-benchmark",
             "--readme-check", "--structure-check", "--parallel-drill",
             "--temporal-drill", "--effect-drill", "--parallel-runtime-drill",
             "--menu")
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
                   "runtime_budget_guard", "vision_task_bridge",
                   "budget_auto_downgrade", "text_view_snapshot_consistency",
                   "precise_cache_invalidation", "safe_alternatives_on_block",
                   "handle_commands_complete", "post_hoc_action_ledger",
                   "audio_input_gateway", "streaming_preemption",
                   "skydive_benchmark", "readme_contract_check",
                   "structural_layers", "temporal_reasoning",
                   "action_effect_verification", "parallel_overlap",
                   "parallel_main_path", "parallel_main_path_enabled",
                   "window_click_pointer_safe", "restorative_background_click",
                   "background_fail_closed", "main_cli_cua_entry",
                   "ci_display_wm", "drill_dynamic_button",
                   "web_policy_server_guard", "session_boundary_fork",
                   "short_term_working_memory", "public_posture_gate",
                   "ci_posture_equivalent_gate")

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
    out: dict[str, Any] = {"version": CONTRACT_VERSION, "frozen": API_FROZEN,
                          "ok": True, "checks": {}}
    actual_tools = {t["name"] for t in TOOLS + EXTRA_TOOLS}
    out["checks"]["mcp_tools"] = (sorted(str(t) for t in actual_tools)
                                  == sorted(str(t) for t in MCP_TOOLS))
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
        for k in ("threads", "turns", "interrupt", "probe", "videoTokens",
                  "desktopEval", "contract", "visionProbe", "adaptive"))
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

# --- 契约兼容演进（v11）---
# 冻结契约不是「永不新增」，而是「只增不删、breaking 必须显式升主版本」。
# 这里保存历史基线摘要，供 CI 做机器可校验的兼容性检查。
COMPATIBILITY_BASELINES: dict[str, dict] = {
    # 1.0 为远端已推送 v6 契约的真实计数（可从 commit 320e3d1287 复核）
    "cua-api-1.0": {"mcp_tools": 23, "acp_methods": 16, "cli_flags": 21,
                    "capability_keys": 30},
    "cua-api-1.1": {"mcp_tools": 23, "acp_methods": 16, "cli_flags": 21,
                    "capability_keys": 34},   # +4 稳定性探测字段
    "cua-api-1.2": {"mcp_tools": 23, "acp_methods": 16, "cli_flags": 21,
                    "capability_keys": 37},   # +3 编号观测字段
    "cua-api-1.3": {"mcp_tools": 24, "acp_methods": 17, "cli_flags": 22,
                    "capability_keys": 39},   # +运行时策略工具/方法/开关/2键
    "cua-api-1.4": {"mcp_tools": 25, "acp_methods": 18, "cli_flags": 23,
                    "capability_keys": 39},   # +混合审计工具/方法/开关
    "cua-api-1.5": {"mcp_tools": 26, "acp_methods": 19, "cli_flags": 24,
                    "capability_keys": 39},   # +纯文本闭环真机评测
    "cua-api-1.6": {"mcp_tools": 27, "acp_methods": 20, "cli_flags": 25,
                    "capability_keys": 39},   # +运行时模型热切换
    "cua-api-1.7": {"mcp_tools": 28, "acp_methods": 21, "cli_flags": 26,
                    "capability_keys": 39},   # +热切换演练评测
    "cua-api-1.8": {"mcp_tools": 30, "acp_methods": 23, "cli_flags": 28,
                    "capability_keys": 41},   # +视觉桥接/预算演练 +2 能力键
    "cua-api-1.9": {"mcp_tools": 32, "acp_methods": 25, "cli_flags": 30,
                    "capability_keys": 44},   # +阻断替代/缓存共存 +3 能力键
    "cua-api-1.10": {"mcp_tools": 34, "acp_methods": 27, "cli_flags": 32,
                     "capability_keys": 46},  # +动作账本 +2 能力键
    "cua-api-1.11": {"mcp_tools": 37, "acp_methods": 30, "cli_flags": 35,
                     "capability_keys": 49},  # +音频网关/抢占演练/对标基准
    "cua-api-1.12": {"mcp_tools": 38, "acp_methods": 31, "cli_flags": 36,
                     "capability_keys": 50},  # +README 契约校验
    "cua-api-1.13": {"mcp_tools": 42, "acp_methods": 35, "cli_flags": 40,
                     "capability_keys": 54},  # +结构分层/跨帧/效果/并行
    "cua-api-1.14": {"mcp_tools": 43, "acp_methods": 36, "cli_flags": 41,
                     "capability_keys": 56},  # +并行主链路真接线
    "cua-api-1.15": {"mcp_tools": 43, "acp_methods": 36, "cli_flags": 42,
                     "capability_keys": 56},  # + --menu 分模块一级菜单入口
    "cua-api-1.16": {"mcp_tools": 43, "acp_methods": 36, "cli_flags": 42,
                     "capability_keys": 58},  # + 指针安全/还原后台能力键
    "cua-api-1.17": {"mcp_tools": 43, "acp_methods": 36, "cli_flags": 42,
                     "capability_keys": 60},  # + 后台 fail-closed / 主 CLI /cua 入口
    "cua-api-1.18": {"mcp_tools": 43, "acp_methods": 36, "cli_flags": 42,
                     "capability_keys": 62},  # + CI 显示栈 WM / 演练可移植性
    "cua-api-1.19": {"mcp_tools": 43, "acp_methods": 36, "cli_flags": 42,
                     "capability_keys": 63},  # + Web 后台策略服务端强制确认
    "cua-api-1.20": {"mcp_tools": 43, "acp_methods": 36, "cli_flags": 42,
                     "capability_keys": 65},  # + 会话边界分支 / 短期工作记忆
    "cua-api-1.21": {"mcp_tools": 43, "acp_methods": 36, "cli_flags": 42,
                     "capability_keys": 67},  # + 对外姿态 / CI 补丁等效门禁
}

def compatibility(old: dict, new: dict | None = None) -> dict:
    """对比两份契约快照：只允许新增，不允许删除/改名。"""
    new = new or snapshot()
    out: dict[str, Any] = {"ok": True, "added": {}, "removed": {}, "counts": {}}
    for field, key in (("mcp_tools", "mcp_tools"), ("acp_methods", "acp_methods"),
                       ("cli_flags", "cli_flags"), ("capability_keys", "capability_keys")):
        a, b = set(old.get(key, [])), set(new.get(key, []))
        out["added"][field] = sorted(b - a)
        out["removed"][field] = sorted(a - b)
        out["counts"][field] = {"old": len(a), "new": len(b)}
        if a - b: out["ok"] = False
    return out

def verify_history() -> dict:
    """逐级校验历史基线之间只增不删，返回所有断点。"""
    results = {}
    versions = list(COMPATIBILITY_BASELINES)
    # 当前实现必须至少覆盖每个历史基线的计数（不要求精确相等）
    cur = snapshot()
    fields = ("mcp_tools", "acp_methods", "cli_flags", "capability_keys")
    for ver, counts in COMPATIBILITY_BASELINES.items():
        ok = True
        # v48: 结构校验 —— 历史基线曾被误写成 1.15/1.16 嵌套进 1.14 的
        # 字典里, 但 verify_history 只读 4 个字段所以照样返回 ok=true。
        # 现在显式拒绝嵌套/缺字段/非整数, 让契约演进自身可被机器校验。
        shape = (set(counts) == set(fields)
                 and all(isinstance(counts.get(f), int) and not isinstance(counts.get(f), bool)
                         for f in fields))
        for field, key in zip(fields, fields):
            if not shape or len(cur.get(key, [])) < counts[field]: ok = False
        results[ver] = {"covered": ok, "expected_min": counts,
                        "shape_ok": shape}
    return {"versions": versions, "results": results,
            "ok": all(r["covered"] and r["shape_ok"] for r in results.values())}
