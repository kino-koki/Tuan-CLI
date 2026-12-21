# -*- coding: utf-8 -*-
"""交付收口自检: python -m tuan_cli.completion.selftest"""
from __future__ import annotations

from .bench import run_all
from . import Completion


def main() -> None:
    r = run_all()
    print("== 交付收口 bench (completion-p0-1) ==")
    for s in r["suites"]:
        mark = "OK " if not s["failed"] else "FAIL"
        print("  %s %-24s %d/%d %s" % (mark, s["suite"], s["passed"], s["total"],
                                        "" if not s["failed"] else str(s["failed_items"])))
    print("  TOTAL %d/%d" % (r["passed"], r["total"]))
    d = Completion().doctor()
    print("\n== doctor ==")
    print("  /undo 规则", len(d["undo"]["rules"]), "| 真实工具", d["catalog"]["tools"],
          "| 四档", d["catalog"]["counts"])
    print("  P0 resolved", d["gate"]["resolved_count"], "/ 3",
          "| 发版门禁", "拒绝" if d["gate"]["release_verdict"]["refused"] else "通过")
    assert r["failed"] == 0, "bench 有失败项"
    print("\nOK: %d 组套件全通过" % len(r["suites"]))


if __name__ == "__main__":
    main()
