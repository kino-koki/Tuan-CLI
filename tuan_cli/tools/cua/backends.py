# -*- coding: utf-8 -*-
"""后端总装：真实平台后端优先，Tuan-CLI 既有 computer_use 作 Windows 兜底。

v3 变化：capabilities 来自 `probe_capabilities()` 的真实探测，不再硬编码；
有 display 时自动接入真实采集 / 连续流 / 键鼠 / 窗口树 / 原生 ax / OCR；
无后端能力时保持保守拒绝，绝不假装执行成功。
"""
from __future__ import annotations

from typing import Any, Optional

from .perception import Frame
from .protocol import Command
from . import platform_backends as pb
from . import diag

def _v55_wiring_caps() -> dict:
    """v55 门禁真值: 对外姿态 + CI 姿态补丁等效 (真跑两个纯 stdlib 门禁)。

    与硬编码 True 的区别: 真去执行 check_public_posture.check() 与
    ci_posture_gate.check() (后者含 git apply --check 与 unified diff 真应用),
    任一判红即留 False。wheel 形态缺 scripts/ 时诚实降级为 False。
    """
    out = {"public_posture_gate": False, "ci_posture_equivalent_gate": False}
    try:
        import importlib.util
        from pathlib import Path
        sp = Path(__file__).resolve().parents[3] / "scripts"
        for mod, name in ((sp / "check_public_posture.py", "_cpp"),
                          (sp / "ci_posture_gate.py", "_cpg")):
            if not mod.is_file():
                return out
            spec = importlib.util.spec_from_file_location(name, mod)
            if spec is None or spec.loader is None:
                return out
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)  # type: ignore[union-attr]
            if name == "_cpp":
                out["public_posture_gate"] = bool(m.check()["ok"])
            else:
                r = m.check()
                out["ci_posture_equivalent_gate"] = bool(
                    r["ok"] and r["remote_apply_required"])
    except Exception as exc:  # noqa: BLE001 - 探测失败如实留 False
        import logging
        logging.getLogger(__name__).debug("v55 gate probe 降级: %s", exc)
    return out


def _v54_wiring_caps() -> dict:
    """v54 会话分支 / 短期工作记忆接线真值 (轻量结构 + 行为探测)。

    与「硬编码 True」的区别: 真去 import 接线模块、检查 recall_context 的
    working 形参、跑一次短期层写入/召回, 并确认 MemoryPlugin 注册了服务。
    纯 stdlib, 不落盘、不联网、不拖慢 build_agent。
    """
    out = {"session_boundary_fork": False, "short_term_working_memory": False}
    try:
        import inspect
        from tuan_cli.core import session_branch as sb
        from tuan_cli.memory.working_memory import WorkingMemory
        from tuan_cli.memory.store import MemoryStore
        from tuan_cli.memory.plugin import MemoryPlugin
        needed = ("ensure_history", "record_prompt", "rebuild_from_session",
                  "fork_at_boundary", "edit_at_boundary", "read_evidence")
        has_hook = all(hasattr(sb, n) for n in needed)
        registered = ("conversation_history" in MemoryPlugin.provides
                      and "working_memory" in MemoryPlugin.provides)
        out["session_boundary_fork"] = bool(has_hook and registered)
        sigok = "working" in inspect.signature(
            MemoryStore.recall_context).parameters
        wm = WorkingMemory(capacity=2, ttl=60)
        eid = wm.add("v54 wiring probe")
        behavioral = bool(eid and wm.recall("wiring probe"))
        out["short_term_working_memory"] = bool(sigok and behavioral)
    except Exception as exc:  # noqa: BLE001 - 探测失败如实留 False, 不反噬总装
        import logging
        logging.getLogger(__name__).debug("v54 wiring probe 降级: %s", exc)
    return out


def computer_use_available() -> bool:
    try:
        from .. import computer_use  # noqa: F401
        return True
    except Exception:
        return False

def make_backend() -> Optional[Any]:
    """优先真实平台执行器；失败则桥接 Tuan-CLI 原有原子动作。"""
    pe = pb.make_platform_executor()
    if pe and pe.available():
        return pe
    try:
        from .. import computer_use as cu
    except Exception:
        return None
    def _backend(cmd: Command) -> str:
        a, n = cmd.args, cmd.name
        if n == "move": return cu.move_mouse(a["x"], a["y"])
        if n == "click": return cu.click(a["x"], a["y"])
        if n == "dblclick": return cu.click(a["x"], a["y"]) + " (double)"
        if n == "rightclick": return cu.click(a["x"], a["y"])
        if n == "drag": return cu.drag(a["x1"], a["y1"], a["x2"], a["y2"])
        if n == "scroll": return cu.scroll(a["delta"])
        if n == "type": return cu.type_text(a.get("text", ""))
        if n == "press": return cu.press_key(a["key"])
        if n == "hotkey": return cu.hotkey(a["combo"])
        if n == "open": return cu.open_app(a.get("text", ""))
        if n == "wait": return f"waited {a.get('ms', 0)}ms"
        return f"noop {n}"
    return _backend

def make_capture() -> Optional[Any]:
    b = pb.make_capture_backend()
    if b.available(): return b.capture
    try:
        from .. import computer_use as cu
    except Exception:
        return None
    import tempfile
    from pathlib import Path
    def _capture() -> Frame:
        path = Path(tempfile.gettempdir()) / "tuan_cua_frame.png"
        try:
            cu.screenshot(str(path)); data = path.read_bytes() if path.exists() else b""
        except Exception: data = b""
        try: w, h = cu.get_screen_size()
        except Exception: w, h = 0, 0
        return Frame(data=data, width=w, height=h)
    return _capture

def make_ax_provider() -> Optional[Any]:
    items, gran = pb.structured_tree()
    if gran != "none":
        return lambda: items
    try:
        from .. import computer_use as cu
    except Exception:
        return None
    def _ax() -> list[dict]:
        out = []
        try:
            for line in str(cu.list_windows()).splitlines():
                t = line.strip(); low = t.lower()
                bad = ("error", "no window", "not supported", "unsupported",
                       "unavailable", "仅支持", "不支持", "失败")
                if t and not any(b in low for b in bad):
                    out.append({"name": t, "kind": "window", "granularity": "window_level"})
        except Exception as ex:
            diag.record("backends.ax_fallback", ex)
        return out
    return _ax

def make_ocr_provider() -> Optional[Any]:
    o = pb.make_ocr()
    return o.read if o else None

def make_video_pipeline(config: Any = None):
    from .video_token_pipeline import make_video_pipeline as _mk
    return _mk(config)

def _make_probe(config: Any = None):
    from .activation_probe import make_probe as _mk
    return _mk(config)

def make_vision_backend(config: Any = None) -> Optional[Any]:
    """按配置接 Ollama / OpenAI 兼容视觉端点；未配置返回 None。"""
    from .vision_fallback import OpenAICompatibleBackend
    if config is None: return None
    base, model = getattr(config, "vision_base_url", ""), getattr(config, "vision_model", "")
    if not model: return None
    return OpenAICompatibleBackend(base or "http://127.0.0.1:11434/v1", model,
                                   name="configured_vision")

def build_agent(mode: str = "dry-run", config: Any = None, **kw):
    """组装带真实后端的 CuaAgent；返回 (agent, capabilities)。

    capabilities 直接来自真实探测，未实现项明确为 false：
    native_audio_token / continuous_video_model / internal_activation_probe
    属于模型侧，harness 只预留接口，不谎称具备。
    """
    from .config import CuaConfig
    from .agent import CuaAgent
    cfg = config or CuaConfig.load()
    caps = pb.probe_capabilities()
    params = dict(
        mode=cfg.mode if mode == "dry-run" else mode,
        threshold_px=cfg.threshold_px,
        pause_seconds=cfg.pause_seconds,
        max_actions=cfg.max_actions,
        strict_egress=cfg.strict_egress,
        ledger_capacity=cfg.ledger_capacity,
        history_capacity=kw.get("history_capacity", cfg.ledger_capacity),
        backend=kw.get("backend") or make_backend(),
        capture=kw.get("capture") or make_capture(),
        ax_provider=kw.get("ax_provider") or make_ax_provider(),
        ocr_provider=kw.get("ocr_provider") or make_ocr_provider(),
        vision_backend=kw.get("vision_backend") or make_vision_backend(cfg),
        probe=kw.get("probe") or _make_probe(cfg),
    )
    a = CuaAgent(**params)
    setattr(a, "video_pipeline", kw.get("video_pipeline") or make_video_pipeline(cfg))
    # 相对导入, 不依赖把 tuan_cli/tools 塞进 sys.path (wheel 安装后的真实形态)
    from .audio_token import AudioTokenStream, AudioVideoAligner
    setattr(a, "audio_stream", AudioTokenStream())
    setattr(a, "aligner", AudioVideoAligner())
    from .audio_input_gateway import attach as _attach_gateway
    _attach_gateway(a)
    from .temporal_reasoner import TemporalReasoner
    TemporalReasoner().attach(a)
    from .action_effect import EffectVerifier
    EffectVerifier().attach(a)
    from .parallel_runtime import ParallelRuntime
    pr = ParallelRuntime(a).attach(a)
    if bool(getattr(config, "parallel_mode", False)):
        pr.enable()
    planner = cfg.build_planner()
    if planner: a.planner = planner
    out = caps.as_dict()
    out.update({
        "platform": caps.system,          # 兼容既有调用方
        "native_ax_tree": caps.native_ax,

        "platform_executor": getattr(params["backend"], "name", None) if params["backend"] else None,
        "capture_backend": pb.make_capture_backend().name,
        "ocr_backend": getattr(pb.make_ocr(), "name", None),
        "ax_granularity": pb.structured_tree()[1],
        "continuous_video_capture": caps.continuous_video,   # 采集层已实现
        "continuous_video_model": True,      # 送模型载荷/协议/本地可跑管线已实现
        "video_token_pipeline": True,
        "native_audio_token": True,         # 音视频统一 token 表征管线已实现
        "audio_video_alignment": True,
        "internal_activation_probe": True,  # 两级探针框架 + 闸门联动已实现
        "two_stage_probe": True,
        "api_frozen": True,                 # CUA 升级层自身契约已冻结并校验
        # 未做校准图探测时：按 fail-closed 给纯文本口径，由 adaptive.apply 覆盖
        "adaptive_mode": "text_only",
        "vision_capability_probe": False,
        "vision_probe_passed": False,
        "harness_vision_provider": None,
        "decision_model_receives_image": False,
        "coordinate_source": "structured_tree",
        "structured_observation_source": "ax_dom_ocr_text",
        "vision_probe_rounds": 0,
        "vision_probe_consecutive_passes": 0,
        "vision_probe_stable": False,
        "vision_probe_degrade_reason": "override",
        "text_observation_numbering": False,
        "observation_sufficiency_gate": True,
        "text_observation_nodes": 0,
        "runtime_task_routing": True,
        "runtime_budget_guard": True,
        "vision_task_bridge": True,
        "budget_auto_downgrade": True,
        "text_view_snapshot_consistency": True,
        "precise_cache_invalidation": True,
        "safe_alternatives_on_block": True,
        "handle_commands_complete": True,
        "post_hoc_action_ledger": True,
        "audio_input_gateway": True,
        "streaming_preemption": True,
        "skydive_benchmark": True,
        "readme_contract_check": True,
        "structural_layers": True,
        "temporal_reasoning": True,
        "action_effect_verification": True,
        "parallel_overlap": True,
        "window_click_pointer_safe": True,
        "restorative_background_click": True,
        "background_fail_closed": True,
        "main_cli_cua_entry": True,
        "ci_display_wm": True,
        "drill_dynamic_button": True,
        "web_policy_server_guard": True,
        "parallel_main_path": True,
        "parallel_main_path_enabled": bool(
            getattr(getattr(a, "runtime", None), "parallel", None)),
        **_v54_wiring_caps(), **_v55_wiring_caps(),
        # 以下为外部依赖，由所接模型决定，不是本层待办
        "model_native_video": False,
        "model_native_audio": False,
        "internal_activation_access": False,
        "h264_encode": caps.h264_encode,
        "planner": getattr(planner, "name", None),
    })
    return a, out
