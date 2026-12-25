#!/usr/bin/env python3
"""CUA 体验闭环门禁 (v75) —— 结果卡 / 恢复手册 / 卡住诊断 / 续跑检查点。

四个「此前没做成可运行闭环」的体验方向:

1. ``run_outcome``    : 一次 handle 给得出 achieved/partial/blocked/stalled/
                        cancelled 结论 + evidence, 而不是静态路径文案
2. ``recovery``       : deny/定位失败/预算耗尽/中断 映射成具体可执行的
                        NextBestAction (command/config/human/resume)
3. ``stall_diagnosis``: 把 EffectVerifier 的 no_change/ambiguous 送进
                        用户可见出口, 连续无效动作自动诊断为 stalled
4. ``checkpoint``     : override/stop 前落可续跑摘要, resume 只刷新无
                        副作用观察, 不重放已执行动作

判据不放宽: 每个方向真跑 CuaAgent, 正例必须绿、负例必须红; 变异探针
证明结论确实消费了真实 trace / 效果记录, 而不是靠字符串猜。

用法::
    python scripts/check_cua_experience.py           # 可读
    python scripts/check_cua_experience.py --json    # 机器可读
    python scripts/check_cua_experience.py --check   # CI 门禁 (rc=1 判红)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.tools.cua.agent import CuaAgent  # noqa: E402
from tuan_cli.tools.cua.action_effect import EffectVerifier  # noqa: E402
from tuan_cli.tools.cua.experience import (  # noqa: E402
    ACHIEVED, BLOCKED, CANCELLED, PARTIAL, STALLED, ExperienceLoop, playbook)
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner  # noqa: E402
from tuan_cli.tools.cua.protocol import parse_line  # noqa: E402


def _agent(**kw: Any) -> CuaAgent:
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _static_frame(data: bytes = b"STATIC-CUA-FRAME") -> SimpleNamespace:
    return SimpleNamespace(ax_tree=[], ocr=[],
                           frame=SimpleNamespace(data=data))


def probe_outcomes() -> dict[str, Any]:
    """正常终态必须给结论, 且 detail 真的消费了结论而非静态文案。"""
    a = _agent()
    r = a.handle("往下滚")
    o = r.outcome
    shortcut_ok = (o is not None and o.status == ACHIEVED
                   and "已达成" in r.detail
                   and "固定动作本地短路" in r.detail
                   and o.evidence.get("commands", 0) > 0
                   and "trace_tail" in o.evidence)
    b = _agent()
    b.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    r2 = b.handle("执行一段流式")
    planner_ok = (r2.outcome.status == ACHIEVED
                  and r2.outcome.evidence.get("reason") == "done"
                  and "已达成" in r2.detail)
    # 负例: 报告缺失 (没有 trace/效果/闸门) 时不得谎称达成
    loop = ExperienceLoop().attach(b)
    empty = loop.debrief("空报告", SimpleNamespace(report=None))
    no_report_red = empty.status == BLOCKED and empty.next_best is not None
    # status() 统一出口
    st = b.status().get("experience") or {}
    status_ok = bool(st.get("latest")) and st["latest"]["status"] in (
        ACHIEVED, PARTIAL, BLOCKED, STALLED, CANCELLED)
    return {"shortcut_debrief": shortcut_ok, "planner_done_end": planner_ok,
            "no_report_red": no_report_red, "status_export": status_ok,
            "ok": shortcut_ok and planner_ok and no_report_red and status_ok}


def probe_recovery() -> dict[str, Any]:
    """闸门拒绝必须回溯真实 deny 原因并给具体替代, 不是兜底文案。"""
    a = _agent(confirm=lambda c, r: False, strict_egress=True)
    a.planner = ScriptedPlanner(['open https://example.com\n', 'done\n'])
    r = a.handle("执行一段复杂编排")
    o = r.outcome
    real = o.evidence.get("block_reason", "")
    nb = o.next_best
    # "done" 是 runtime 正常收尾标记, 不能遮蔽 "用户未确认敏感动作"
    traced = (o.status == BLOCKED and "用户未确认" in real
              and real != "done" and "被阻断: 用户未确认" in r.detail)
    concrete = (nb is not None and nb.kind == "human"
                and "安全替代" in nb.action and bool(nb.safe)
                and "dry-run" in nb.action)
    # 手册覆盖各真实原因, 未知原因保守兜底
    keys = ("cannot_locate_conservative_block", "no_planner_configured",
            "动作预算耗尽", "动作速率限制", "probe_block", "no_change",
            "ambiguous", "interrupted_during_confirm", "stop", "epoch_invalid")
    covered = all(playbook(k).action and playbook(k).source != "fallback" for k in keys)
    unknown = playbook("从没见过的原因")
    fallback_ok = unknown.source == "fallback" and unknown.safe \
        and unknown.action == "observe"
    return {"deny_reason_traced": traced, "concrete_alternative": concrete,
            "playbook_coverage": covered, "unknown_fallback": fallback_ok,
            "ok": traced and concrete and covered and fallback_ok}


def probe_stall() -> dict[str, Any]:
    """效果记录必须真正改变结论: no_change 连续 -> stalled; ambiguous -> partial。"""
    a = _agent()
    eff = EffectVerifier().attach(a)
    obs = _static_frame()
    eff.note(parse_line("observe"), obs)      # 首个: not_applicable
    eff.note(parse_line("click 1 1"), obs)    # no_change #1
    eff.note(parse_line("click 1 1"), obs)    # no_change #2
    r = a.handle("往下滚")
    o = r.outcome
    stalled_ok = (o.status == STALLED
                  and o.evidence["effect"]["streak"] >= 2
                  and o.next_best is not None
                  and o.next_best.action == "observe"
                  and "卡住" in r.detail and "下一步[command]" in r.detail)
    # 负例: 同一份效果记录若被清空, 不得再判 stalled (证明不是字符串猜的)
    saved = eff.stats, eff._streak, eff.records
    eff.stats = {"checks": 0, "confirmed": 0, "no_change": 0,
                 "ambiguous": 0, "escalations": 0, "suggestions": 0}
    eff._streak = 0
    eff.records = []
    r2 = a.handle("往下滚")
    cleared_red = r2.outcome.status != STALLED
    eff.stats, eff._streak, eff.records = saved
    # dry-run 无真实帧: 效果不可判定 -> partial + config 建议, 不许假成功
    c = _agent()
    eff2 = EffectVerifier().attach(c)
    no_frame = SimpleNamespace(ax_tree=[], ocr=[], frame=None)
    eff2.note(parse_line("observe"), no_frame)
    eff2.note(parse_line("click 1 1"), no_frame)
    r3 = c.handle("往下滚")
    ambiguous_ok = (r3.outcome.status == PARTIAL
                    and r3.outcome.evidence["effect"]["ambiguous"] >= 1
                    and r3.outcome.next_best is not None
                    and r3.outcome.next_best.kind == "config")
    return {"stalled_diagnosis": stalled_ok, "cleared_effect_red": cleared_red,
            "no_frame_not_achieved": ambiguous_ok,
            "ok": stalled_ok and cleared_red and ambiguous_ok}


def probe_checkpoint() -> dict[str, Any]:
    """override/stop 落检查点; resume advisory 且不重放有副作用动作。"""
    a = _agent()
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    a.handle("执行一段流式")
    a.override("改成点取消")
    cp = a.experience.checkpoints[-1]
    cp_ok = (len(cp.done_lines) >= 1 and cp.reason == "epoch_invalid"
             and bool(cp.resume_hint) and cp.replay_safe is False)
    res = a.resume()
    resume_ok = (bool(res.get("ok")) and res.get("mode") == "advisory"
                 and res.get("replayed") == 0
                 and bool(res.get("refreshed_observation"))
                 and "不自动重放" in str(res.get("note", "")))
    # stop 也落检查点
    a.stop("user")
    stop_cp = a.experience.checkpoints[-1]
    stop_ok = stop_cp.reason == "user" and stop_cp.replay_safe is False
    # 负例: 无检查点时 resume 必须如实判 False
    fresh = _agent()
    negative = fresh.resume()
    no_cp_red = negative.get("ok") is False and negative.get("replayed") == 0
    return {"checkpoint_on_override": cp_ok, "advisory_resume": resume_ok,
            "checkpoint_on_stop": stop_ok, "no_checkpoint_red": no_cp_red,
            "ok": cp_ok and resume_ok and stop_ok and no_cp_red}


def probe_wiring() -> dict[str, Any]:
    def read(rel: str) -> str:
        p = ROOT / rel
        return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import ci_posture_gate
        ci_ok = ("check_cua_experience.py" in read("scripts/fixes/ci-final.yml")
                 and ci_posture_gate.equivalent_ok(read(".github/workflows/ci.yml")))
    except Exception:  # noqa: BLE001 - 门禁自身异常一律 fail-closed
        ci_ok = False
    checks = {
        "module": (ROOT / "tuan_cli/tools/cua/experience.py").is_file(),
        "agent_wired": ("ExperienceLoop().attach(self)" in
                        read("tuan_cli/tools/cua/agent.py")
                        and "experience.debrief" in read("tuan_cli/tools/cua/agent.py")),
        "gate_script": (ROOT / "scripts/check_cua_experience.py").is_file(),
        "tests": (ROOT / "tests/test_cua_v75_experience.py").is_file(),
        "docs": (ROOT / "docs/cua-experience.md").is_file()
                and "cua-experience.md" in read("docs/README.md"),
        "day1_group": "g_experience" in read("scripts/day1_verify.py"),
        "cua_ci_step": "check_cua_experience.py" in read("scripts/cua_ci.sh"),
        "ci_gate": ci_ok,
        "readme": "Run Outcome" in read("README.md"),
        "readme_zh": "运行结果卡" in read("README_zh-CN.md"),
        "changelog": "v75" in read("CHANGELOG.md"),
    }
    checks["ok"] = all(v for k, v in checks.items() if k != "ok")
    return checks


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    ap = argparse.ArgumentParser(description="CUA 体验闭环门禁")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(args)
    r = {"outcomes": probe_outcomes(), "recovery": probe_recovery(),
         "stall": probe_stall(), "checkpoint": probe_checkpoint(),
         "wiring": probe_wiring()}
    missing = [k for k, v in r.items() if not v.get("ok")]
    r["ok"] = not missing
    r["missing"] = missing
    if a.json or a.check:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        for k, v in r.items():
            if k in ("ok", "missing"):
                continue
            print("[%s] %s: %s" % ("OK" if v.get("ok") else "FAIL", k,
                  ", ".join(x for x, ok in v.items() if x != "ok" and ok is False)
                  or "all probes green"))
        print("CUA_EXPERIENCE_OK" if r["ok"] else "CUA_EXPERIENCE_FAIL: " + ", ".join(missing))
    if a.check:
        return 0 if r["ok"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
