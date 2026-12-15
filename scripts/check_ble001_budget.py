#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2-1: 冻结 ``noqa: BLE001`` 存量, 只许降不许升。

清单 B19 指出宽异常吞掉是批量注入的存量 (1,723 处, 另有成对模板注释),
且历史上用 7 个 ``_fix_silent_except_*`` 一次性脚本反复发作。本门禁**不做
一把梭收敛**, 只保证「新增一处即 CI 变红」, 给分批治理一个不会倒退的起点。

用法:
    python scripts/check_ble001_budget.py --emit    # 重算并写入基线
    python scripts/check_ble001_budget.py --check   # 只校验 (默认)

基线是 ``scripts/ble001_budget.json``, 记录各类计数与统计口径, 由脚本生成,
不要手改。下降不自动改写基线 (CI 不应产生 diff), 只打印提示, 由维护者
在收敛一轮后显式 ``--emit`` 推进。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "scripts" / "ble001_budget.json"
SCAN_ROOT = ROOT / "tuan_cli"
EXCLUDE_DIRS = {"__pycache__", ".git"}

NEEDLES = {
    "ble001": "noqa: BLE001",
    "design_degrade_comment": "设计内降级, 不改控制流",
    "ignored_comment": "非致命异常已忽略",
    "except_noqa": "except Exception:  # noqa",
}


def count() -> dict[str, int]:
    out = {k: 0 for k in NEEDLES}
    out["py_files"] = 0
    for dp, dns, fns in os.walk(SCAN_ROOT):
        dns[:] = [d for d in dns if d not in EXCLUDE_DIRS]
        for fn in fns:
            if not fn.endswith(".py"):
                continue
            out["py_files"] += 1
            s = (Path(dp) / fn).read_text(encoding="utf-8", errors="replace")
            for k, needle in NEEDLES.items():
                out[k] += s.count(needle)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--emit", action="store_true", help="重算并写基线")
    ap.add_argument("--check", action="store_true", help="只校验 (默认)")
    args = ap.parse_args()
    cur = count()
    if args.emit:
        TARGET.write_text(json.dumps(
            {"scope": "tuan_cli/**/*.py (排除 __pycache__)",
             "needles": NEEDLES, **cur},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"baseline -> {TARGET.relative_to(ROOT)}: {cur['ble001']} 处 BLE001")
        return 0
    if not TARGET.exists():
        print("基线不存在, 先运行 python scripts/check_ble001_budget.py --emit")
        return 1
    base = json.loads(TARGET.read_text(encoding="utf-8"))
    bad = []
    for k in NEEDLES:
        b, c = int(base.get(k, 0)), cur[k]
        if c > b:
            bad.append(f"{k}: {b} -> {c} (+{c-b}, 新增宽异常吞掉)")
    if bad:
        print("BLE001 预算上升, 请改用具体异常类型或显式登记:")
        for line in bad:
            print("  " + line)
        return 1
    drops = [f"{k}: {base.get(k,0)} -> {cur[k]}" for k in NEEDLES
             if cur[k] < int(base.get(k, 0))]
    print(f"OK: BLE001 预算未上升 ({cur['ble001']} 处, 基线 {base.get('ble001')} 处)")
    if drops:
        print("已下降 (" + "; ".join(drops) +
              "); 收敛一轮后可运行 --emit 推进基线")
    return 0


if __name__ == "__main__":
    sys.exit(main())
