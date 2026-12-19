#!/usr/bin/env python3
"""CLI 冷启动基准 —— 可复现地量出「加载」开销, 防止优化退化。

用法:
    python scripts/bench_cold_start.py
    python scripts/bench_cold_start.py --runs 7 --json

每个用例都在**干净子进程**里跑 (消除 sys.modules 缓存), 取 min 与中位数。
不做硬阈值断言: 不同 CI 机器的文件系统/CPU 差异很大, 硬阈值只会变成
flaky; 需要卡预算时用 ``--budget-ms`` 显式给一个上限并看退出码。
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CASES: dict[str, list[str]] = {
    "import tuan_cli": [sys.executable, "-c", "import tuan_cli"],
    "import tuan_cli.cli": [sys.executable, "-c", "import tuan_cli.cli"],
    "import cli.parser": [sys.executable, "-c", "import tuan_cli.cli.parser"],
    "--version": [sys.executable, "-m", "tuan_cli", "--version"],
    "--help": [sys.executable, "-m", "tuan_cli", "--help"],
}


def measure(cmd: list[str], runs: int) -> dict[str, float]:
    samples = []
    for _ in range(runs):
        t = time.perf_counter()
        r = subprocess.run(cmd, cwd=str(ROOT), stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        samples.append((time.perf_counter() - t) * 1000)
        if r.returncode != 0:
            return {"min_ms": -1.0, "median_ms": -1.0, "failed": 1.0}
    return {"min_ms": round(min(samples), 1),
            "median_ms": round(statistics.median(samples), 1)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5, help="每用例子进程次数 (默认 5)")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--budget-ms", type=float, default=0,
                    help="可选: --version 中位数上限, 超过则退出 1")
    args = ap.parse_args()

    out = {name: measure(cmd, max(1, args.runs)) for name, cmd in CASES.items()}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"冷启动基准 (每用例 {args.runs} 次干净子进程, cwd={ROOT.name})")
        for name, r in out.items():
            print(f"  {name:22s} min={r['min_ms']:7.1f} ms  median={r['median_ms']:7.1f} ms")
    failed = any(r.get("failed") for r in out.values())
    over = args.budget_ms > 0 and out["--version"]["median_ms"] > args.budget_ms
    return 1 if failed or over else 0


if __name__ == "__main__":
    sys.exit(main())
