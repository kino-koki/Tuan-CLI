# -*- coding: utf-8 -*-
"""「完善其他地方」自检: python -m tuan_cli.org.selftest"""
from __future__ import annotations

from .bench import run_all
from . import Organization


def main() -> None:
    r = run_all()
    print("== 完善其他地方 bench (org-completion-p0-1) ==")
    for s in r["suites"]:
        mark = "OK " if not s["failed"] else "FAIL"
        print("  %s %-24s %d/%d %s" % (mark, s["suite"], s["passed"], s["total"],
                                        "" if not s["failed"] else str(s["failed_items"])))
    print("  TOTAL %d/%d" % (r["passed"], r["total"]))
    d = Organization().doctor()
    print("\n== doctor ==")
    print("  组织层", d["org"]["chart"]["agents"], "岗位 /",
          len(d["org"]["tiering"]["matrix"]), "工具 /",
          d["org"]["mycontext"]["generated"], "MyContext")
    print("  Office", d["office"].get("kind"), "区域", d["office"].get("regions"),
          "| 原生适配器", len(d["adapters"]["contract"]["adapters"]),
          "| 契约", d["adapters"]["contract"]["ok"])
    assert r["failed"] == 0, "bench 有失败项"
    print("\nOK: %d 组套件全通过" % len(r["suites"]))


if __name__ == "__main__":
    main()
