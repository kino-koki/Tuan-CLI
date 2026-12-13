# -*- coding: utf-8 -*-
"""协作空间自检: python -m tuan_cli.space.selftest

跑九组验收套件 + 打印 doctor, 无特权、纯标准库、可离线复现。
"""
from __future__ import annotations

import json

from .bench import run_all
from . import Space


def main() -> None:
    r = run_all()
    print("== 协作空间 bench (space-p0-1) ==")
    for s in r["suites"]:
        mark = "OK " if not s["failed"] else "FAIL"
        print("  %s %-24s %d/%d %s" % (mark, s["suite"], s["passed"], s["total"],
                                        "" if not s["failed"] else str(s["failed_items"])))
    print("  TOTAL %d/%d" % (r["passed"], r["total"]))
    s = Space("doctor-demo")
    s.add_member("planner", "Planner")
    s.add_member("human", "验收人", "human")
    print("\n== doctor ==")
    print(json.dumps(s.doctor(), ensure_ascii=False, indent=2))
    assert r["failed"] == 0, "bench 有失败项"
    print("\nOK: 九组套件全通过")


if __name__ == "__main__":
    main()
