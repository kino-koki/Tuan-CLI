# -*- coding: utf-8 -*-
"""命令行入口：python -m cua.cli --text '往下滚' --mode drive"""
from __future__ import annotations

import argparse
import json

from .config import CuaConfig, from_config
from .executor import MODES
from .mcp_server import MCPServer
from .eval_harness import EvalHarness

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="tuan-cua")
    ap.add_argument("--text", default="")
    ap.add_argument("--mode", choices=MODES, default=None)
    ap.add_argument("--impact", action="store_true")
    ap.add_argument("--mcp", action="store_true")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--undo", action="store_true")
    ap.add_argument("--override", default="")
    ap.add_argument("--eval", action="store_true")
    ap.add_argument("--caps", action="store_true")
    ap.add_argument("--contract", action="store_true")
    ap.add_argument("--probe", default="")
    ap.add_argument("--video-tokens", action="store_true")
    ap.add_argument("--desktop-eval", action="store_true")
    ap.add_argument("--diag", action="store_true")
    ap.add_argument("--provider-smoke", action="store_true")
    ap.add_argument("--packaging", action="store_true")
    ap.add_argument("--vision-probe", action="store_true")
    ap.add_argument("--adaptive", nargs="?", const="auto", default="",
                    help="auto | vision | text_only")
    ap.add_argument("--adaptive-smoke", action="store_true")
    ap.add_argument("--parallel-runtime-drill", action="store_true",
                    help="并行主链路演练（agent.handle 走四流且与同步路径等价）")
    ap.add_argument("--effect-drill", action="store_true",
                    help="动作效果校验演练（确认/无变化/升级/strict 重观察）")
    ap.add_argument("--temporal-drill", action="store_true",
                    help="跨帧时间推理演练（纯文本模型读结构化时间线）")
    ap.add_argument("--parallel-drill", action="store_true",
                    help="并行重叠演练（四流不等彼此 + 急停竞态守卫）")
    ap.add_argument("--structure-check", action="store_true",
                    help="项目结构分层契约校验（依赖方向/循环/孤立/覆盖）")
    ap.add_argument("--readme-check", action="store_true",
                    help="校验 README 的 CUA 章节/生成块与代码真值一致")
    ap.add_argument("--skydive-benchmark", action="store_true",
                    help="与 Skydive 公开口径逐项对照的可复现基准（含口径差异说明）")
    ap.add_argument("--voice-drill", action="store_true",
                    help="语音插话优先级端到端演练")
    ap.add_argument("--audio-gateway", action="store_true",
                    help="音频输入网关报告（VAD/统一 token/钩子）")
    ap.add_argument("--action-ledger-drill", action="store_true",
                    help="动作账本演练：多路径命令完整性 + 交叉校验负例")
    ap.add_argument("--action-ledger", action="store_true",
                    help="导出事后动作账本与影响半径回顾")
    ap.add_argument("--cache-coexistence", action="store_true",
                    help="多 agent 缓存共存/精准失效演练（真实本地端点）")
    ap.add_argument("--blocked-alternatives", action="store_true",
                    help="导出能力级阻断的安全替代方案")
    ap.add_argument("--vision-bridge", default="",
                    help="视觉任务真实送图桥接报告（可给 text 执行一次）")
    ap.add_argument("--budget-drill", action="store_true",
                    help="预算耗尽真实降级生命周期演练")
    ap.add_argument("--switch-drill", action="store_true",
                    help="三端点往返热切换演练评测（本地真实 HTTP 服务）")
    ap.add_argument("--adaptive-switch", default="",
                    help="把当前 harness 热切换到指定模型并重新探测接线")
    ap.add_argument("--base-url", default="", help="配合 --adaptive-switch 的端点")
    ap.add_argument("--text-only-eval", action="store_true",
                    help="纯文本编号路线真机评测（需 DISPLAY）")
    ap.add_argument("--hybrid-audit", action="store_true",
                    help="导出混合链路决策/降级/拒绝/图像出口审计")
    ap.add_argument("--runtime-policy", default="",
                    help="给出文本的任务分级与预算路由决策")
    ap.add_argument("--config", default="")
    ap.add_argument("--menu", nargs="?", const="render", default="",
                    help="分模块一级菜单: render(默认) | table | json | check")
    a = ap.parse_args(argv)
    if a.menu:
        # v46: 分模块一级菜单 CLI 入口 (此前只有 TUI Ctrl-G 与渲染函数,
        # v41 的回归测试却要求 --menu, 一直红). 放在构建 agent 之前,
        # 菜单是纯数据/纯函数, 不依赖 X11 或模型后端。
        try:
            from tuan_cli.tui import main_menu as _mm
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": "main_menu 不可用: " + repr(exc)},
                             ensure_ascii=False))
            return 1
        mode = a.menu
        if mode == "render":
            print(_mm.render())
        elif mode == "table":
            print(_mm.render_table())
        elif mode == "json":
            print(json.dumps({"modules": _mm.list_modules(),
                              "cross_check": _mm.cross_check()},
                             ensure_ascii=False, indent=2))
        elif mode == "check":
            r = _mm.cross_check()
            print(json.dumps(r, ensure_ascii=False, indent=2))
            return 0 if r["ok"] and r["error_count"] == 0 else 1
        else:
            print(json.dumps({"ok": False,
                              "error": "未知 --menu 模式: " + str(mode),
                              "choices": ["render", "table", "json", "check"]},
                             ensure_ascii=False))
            return 1
        return 0
    cfg = CuaConfig.load(a.config) if a.config else CuaConfig.load()
    agent, cfg = from_config(cfg, **({"mode": a.mode} if a.mode else {}))
    if a.mcp:
        MCPServer(agent).serve(); return 0
    if a.caps:
        from .backends import build_agent as _ba
        print(json.dumps(_ba(mode=a.mode or cfg.mode)[1], ensure_ascii=False, indent=2)); return 0
    if a.contract:
        from .api_contract import snapshot, verify
        print(json.dumps({"snapshot": snapshot(), "verify": verify(agent=agent)},
                         ensure_ascii=False, indent=2)); return 0
    if a.probe:
        from .mcp_server import MCPServer as _MS
        import io as _io
        r = _MS(agent, _io.StringIO(''), _io.StringIO(''))._call_tool(
            "cua_probe", {"text": a.probe})
        print(json.dumps(r, ensure_ascii=False, indent=2)); return 0
    if a.video_tokens:
        import io as _io
        from .mcp_server import MCPServer as _MS
        r = _MS(agent, _io.StringIO(''), _io.StringIO(''))._call_tool(
            "cua_video_tokens", {"frames": 4})
        print(json.dumps(r, ensure_ascii=False, indent=2)); return 0
    if a.desktop_eval:
        from .desktop_eval import DesktopEvalHarness, available
        print(json.dumps(DesktopEvalHarness().run().__dict__ if available()
                         else {"available": False}, ensure_ascii=False, indent=2)); return 0
    if a.diag:
        from . import diag
        print(json.dumps({"count": diag.count(), "by_component": diag.by_component(),
                          "log": diag.error_log()[-32:]}, ensure_ascii=False, indent=2)); return 0
    if a.vision_probe:
        from .vision_capability import probe_from_config
        print(json.dumps(probe_from_config(cfg, force=True).to_dict(),
                         ensure_ascii=False, indent=2)); return 0
    if a.adaptive:
        from . import adaptive
        a2, caps, d = adaptive.build_adaptive(cfg, mode=a.adaptive)
        print(json.dumps({"mode": d.mode, "reason": d.reason,
                          "probe": d.probe.to_dict(), "capabilities": d.capabilities,
                          "wiring": {"text_only_enforced": a2.text_only_enforced,
                                     "video_guard": a2.video_pipeline.__class__.__name__}},
                         ensure_ascii=False, indent=2)); return 0
    if a.structure_check:
        from . import structure_check as sc
        r = sc.report()
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1
    if a.parallel_runtime_drill:
        from .parallel_runtime_drill import ParallelRuntimeDrill
        print(json.dumps(ParallelRuntimeDrill().run().to_dict(),
                         ensure_ascii=False, indent=2))
        return 0
    if a.effect_drill:
        from .effect_drill import EffectDrill
        print(json.dumps(EffectDrill().run().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if a.temporal_drill:
        from .temporal_drill import TemporalDrill
        print(json.dumps(TemporalDrill().run().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if a.parallel_drill:
        from .parallel_drill import ParallelDrill
        print(json.dumps(ParallelDrill().run().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if a.readme_check:
        from .readme_contract import verify as verify_readme
        chk = verify_readme()
        print(json.dumps(chk.to_dict(), ensure_ascii=False, indent=2))
        return 0 if chk.ok else 1
    if a.skydive_benchmark:
        from .skydive_benchmark import SkydiveBenchmark
        print(json.dumps(SkydiveBenchmark().run().to_dict(),
                         ensure_ascii=False, indent=2))
        return 0
    if a.voice_drill:
        from .voice_preemption_drill import VoicePreemptionDrill
        print(json.dumps(VoicePreemptionDrill().run().to_dict(),
                         ensure_ascii=False, indent=2))
        return 0
    if a.audio_gateway:
        from . import adaptive
        a2, caps2, d0 = adaptive.build_adaptive(cfg, mode="text_only")
        print(json.dumps(a2.audio_gateway.report(), ensure_ascii=False, indent=2))
        return 0
    if a.action_ledger_drill:
        from .action_ledger_drill import ActionLedgerDrill
        print(json.dumps(ActionLedgerDrill().run().to_dict(),
                         ensure_ascii=False, indent=2))
        return 0
    if a.action_ledger:
        from . import adaptive
        from .action_ledger import ActionLedger
        a2, caps2, d0 = adaptive.build_adaptive(cfg, mode="text_only")
        a2.handle("向下滚动")
        print(json.dumps(ActionLedger(a2).report(), ensure_ascii=False, indent=2))
        return 0
    if a.cache_coexistence:
        from .cache_coexistence_drill import CoexistenceDrill
        print(json.dumps(CoexistenceDrill().run().to_dict(),
                         ensure_ascii=False, indent=2))
        return 0
    if a.blocked_alternatives:
        from . import adaptive
        from .blocked_alternatives import for_agent
        a2, caps2, d0 = adaptive.build_adaptive(cfg, mode="text_only")
        print(json.dumps(for_agent(a2, "canvas 上的动效"),
                         ensure_ascii=False, indent=2))
        return 0
    if a.budget_drill:
        from .budget_drill import BudgetDrill
        print(json.dumps(BudgetDrill().run().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if a.vision_bridge:
        from . import adaptive, model_switch as _ms
        a2, caps2, d0 = adaptive.build_adaptive(cfg, mode="vision")
        h = a2.hybrid
        out = {"report": h.vision_bridge.report()}
        if a.vision_bridge != "report":
            out["result"] = h.vision_bridge.execute(a.vision_bridge).to_dict()
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if a.switch_drill:
        from .switch_drill import SwitchDrill
        print(json.dumps(SwitchDrill().run().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if a.adaptive_switch:
        from . import adaptive, model_switch as _ms
        a2, caps2, d0 = adaptive.build_adaptive(cfg, force=True)
        sw = _ms.switch(a2, caps2, cfg, model=a.adaptive_switch,
                        base_url=a.base_url)
        print(json.dumps({"initial": d0.to_dict(), "switch": sw.to_dict()},
                         ensure_ascii=False, indent=2))
        return 0
    if a.text_only_eval:
        from .text_only_eval import TextOnlyEvalHarness
        print(json.dumps(TextOnlyEvalHarness().run().to_dict(),
                         ensure_ascii=False, indent=2)); return 0
    if a.hybrid_audit:
        from .hybrid_audit import audit_agent
        from .api_contract import verify_history
        d = json.loads(audit_agent(agent).to_json())
        d["contract_history"] = verify_history()
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0
    if a.runtime_policy:
        from . import runtime_policy as _rp
        pol = _rp.RuntimePolicy(mode="vision")
        print(json.dumps({"classify": _rp.classify(a.runtime_policy),
                          "vision_mode": pol.plan(a.runtime_policy).to_dict(),
                          "text_only_mode": _rp.RuntimePolicy("text_only").plan(
                              a.runtime_policy).to_dict(),
                          "report": pol.report()}, ensure_ascii=False, indent=2))
        return 0
    if a.adaptive_smoke:
        from .adaptive_smoke import run_all
        print(json.dumps(run_all(), ensure_ascii=False, indent=2)); return 0
    if a.provider_smoke:
        from .provider_smoke import run_all
        print(json.dumps(run_all(), ensure_ascii=False, indent=2)); return 0
    if a.packaging:
        import io as _io
        from .mcp_server import MCPServer as _MS
        from .agent import CuaAgent as _CA
        r = _MS(_CA(), _io.StringIO(''), _io.StringIO(''))._call_tool(
            "cua_packaging", {})
        print(json.dumps(r, ensure_ascii=False, indent=2)); return 0
    if a.eval:
        print(json.dumps(EvalHarness().run().__dict__, ensure_ascii=False, indent=2)); return 0
    if a.impact:
        print(json.dumps(agent.impact(a.text), ensure_ascii=False, indent=2)); return 0
    if a.status:
        print(json.dumps(agent.status(), ensure_ascii=False, indent=2)); return 0
    if a.undo:
        print(json.dumps(agent.undo(), ensure_ascii=False, indent=2)); return 0
    if a.override:
        print(json.dumps(agent.override(a.override), ensure_ascii=False, indent=2)); return 0
    r = agent.handle(a.text)
    print(json.dumps({"path": r.path, "latency_ms": round(r.latency_ms, 2),
                      "detail": r.detail, "report": r.report.__dict__ if r.report else None},
                     ensure_ascii=False, indent=2))
    if a.audit:
        print(json.dumps(agent.audit(), ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
