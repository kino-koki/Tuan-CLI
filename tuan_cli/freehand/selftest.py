# -*- coding: utf-8 -*-
"""Freehand 借鉴层自检: python -m tuan_cli.freehand.selftest"""
from __future__ import annotations

from .bench import run_all
from . import ThinHarness


def main() -> None:
    r = run_all()
    print("== Freehand 借鉴层 bench (freehand-p0-1) ==")
    for s in r["suites"]:
        mark = "OK " if not s["failed"] else "FAIL"
        print("  %s %-24s %d/%d %s" % (mark, s["suite"], s["passed"], s["total"],
                                        "" if not s["failed"] else str(s["failed_items"])))
    print("  TOTAL %d/%d" % (r["passed"], r["total"]))
    d = ThinHarness(enable_ecs=False).doctor()
    mi, hp = d["model_interface"], d["host_posture"]
    print("\n== doctor ==")
    print("  模型可见面: %d 词 / ~%d token / %d 工具 / 提醒 %d / 阈值压缩 %s" % (
        d["prompt_audit"]["words"], mi["est_prefix_tokens"], mi["tool_count"],
        mi["runtime_reminders"], mi["threshold_compaction"]))
    print("  宿主强制面: 六项", hp["verify"]["ok"], "| ECS", hp["ecs_linked"],
          "| 审计", hp["audit_linked"], "| 档位", hp["execution_chain"][:2])
    print("  人侧已核", d["human_side"]["present"], "/", len(d["human_side"]["matrix"]),
          "| 厚度", hp["policy"]["version"])
    print("  模式正交", d["mode"]["compatible"], "兼容 /", d["mode"]["blocked"], "拦截",
          "| 分界线存档", len(d["boundary"]["aggregate_preview"]), "档",
          "| stub 自评被门禁判红", d["boundary"]["gate"]["refused"])
    assert r["failed"] == 0, "bench 有失败项"
    print("\nOK: %d 组套件全通过" % len(r["suites"]))


if __name__ == "__main__":
    main()
