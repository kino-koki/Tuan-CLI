# -*- coding: utf-8 -*-
"""全后端自检: python -m tuan_cli.backends.selftest

九组验收 + 统一 doctor 摘要。无特权、纯标准库、可离线复现。
"""
from __future__ import annotations

import json

from .bench import run_all
from . import doctor


def main() -> None:
    r = run_all()
    print("== 全后端 bench (backends-p0-1) ==")
    for s in r["suites"]:
        mark = "OK " if not s["failed"] else "FAIL"
        print("  %s %-26s %d/%d %s" % (mark, s["suite"], s["passed"], s["total"],
                                        "" if not s["failed"] else str(s["failed_items"])))
    print("  TOTAL %d/%d" % (r["passed"], r["total"]))
    d = doctor()
    print("\n== doctor ==")
    print("  后端数", d["count"], "| 链路", list(d["chains"]),
          "| 首选档位", {k: v["selected"] for k, v in d["chains"].items()})
    print("  工作流 handler", len(d["workflow_handlers"]),
          "| 离线 LLM", d["offline_llm"],
          "| API 路由", d["api"]["routes"] and len(d["api"]["routes"]))
    print("  Provider 契约", d["providers_contract"]["providers"], "家",
          "| 原生适配器", d["providers_contract"]["native_adapters"],
          "| base_url 预设", d["providers_contract"]["base_url_presets"])
    print("  审计失败", d["audit"]["audit_failures"], "| 密码学", d["crypto"]["health"]["reason"])
    assert r["failed"] == 0, "bench 有失败项"
    print("\nOK: 九组套件全通过")


if __name__ == "__main__":
    main()
