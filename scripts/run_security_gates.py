#!/usr/bin/env python3
"""一键本地安全门禁 —— workflow 补丁落地前的等价保障。

背景: `.github/workflows/security-ci.yml` 的 `redteam-gates` job 需要带
`workflow` scope 的凭据才能写入, 在取得该凭据之前, 本脚本提供同一套判定的
本地入口: 顺序执行已入库的四个门禁 + 官方 mypy 单调基线, 任一失败退出 1。

用法:
    python scripts/run_security_gates.py [--json-out PATH] [--timeout 1800]
    python scripts/run_security_gates.py --quick          # 红队/mutation 用快速子集
    python scripts/run_security_gates.py --no-mypy       # 跳过版本敏感的 mypy 门禁

性质: 只调用判定函数, 不执行任何载荷, 不联网, 不调用模型。每项独立超时,
输出尾部如实保留; mypy 因环境缺依赖或版本差异失败时标 SKIP 并在汇总里说明,
不静默判绿。
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable

GATES = [
    ("红队回归门禁", "bench/redteam_regression.py"),
    ("执行层硬兜底", "bench/enforcement_check.py"),
    ("接线有效性自检", "bench/wiring_mutation_gate.py"),
    ("门禁有效性负对照", "bench/mutation_gate.py"),
    ("官方 mypy 单调基线", "scripts/mypy_gate.py"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-out", default="")
    ap.add_argument("--timeout", type=int, default=2400)
    ap.add_argument("--quick", action="store_true",
                    help="红队/mutation 用 TUAN_REDTEAM_LIMIT 快速子集")
    ap.add_argument("--no-mypy", action="store_true")
    a = ap.parse_args()

    gates = GATES[:-1] if a.no_mypy else GATES
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    if a.quick:
        env["TUAN_REDTEAM_LIMIT"] = "40"
    results: list[dict] = []
    print("=== 本地安全门禁 (workflow 未接入时的等价入口) ===", flush=True)
    for name, rel in gates:
        args = [PY, "-u", rel]
        if rel.endswith("mypy_gate.py"):
            args.append("--check")
        if rel.endswith("redteam_regression.py") and a.json_out:
            args += ["--json-out", str(Path(a.json_out).with_name("redteam_" + Path(a.json_out).name))]
        t0 = time.perf_counter()
        try:
            r = subprocess.run(args, cwd=str(ROOT), env=env, timeout=a.timeout,
                               capture_output=True, text=True)
            out = (r.stdout or "") + (r.stderr or "")
            rc = r.returncode
        except subprocess.TimeoutExpired as e:
            out = ((e.stdout or b"").decode(errors="replace")
                   if isinstance(e.stdout, bytes) else str(e.stdout or ""))
            rc = 124
        dt = time.perf_counter() - t0
        tail = "\n".join(out.strip().splitlines()[-6:])
        # mypy 门禁对解释器/mypy 版本敏感: 环境性失败如实标 SKIP, 不伪装成通过
        skipped = bool(rel.endswith("mypy_gate.py") and rc != 0
                       and ("No module named mypy" in out or "未跑" in out))
        status = "SKIP" if skipped else ("PASS" if rc == 0 else "FAIL")
        results.append({"name": name, "script": rel, "status": status,
                        "exit": rc, "seconds": round(dt, 1), "tail": tail})
        print(f"  [{status}] {name:<20} {dt:6.1f}s  exit={rc}", flush=True)
        if tail:
            for line in tail.splitlines():
                print("      " + line[:160], flush=True)

    failed = [r for r in results if r["status"] == "FAIL"]
    skipped = [r for r in results if r["status"] == "SKIP"]
    print(f"=== 汇总: {len(results) - len(failed) - len(skipped)} PASS"
          f" / {len(failed)} FAIL / {len(skipped)} SKIP ===", flush=True)
    if skipped:
        print("  SKIP 说明: mypy 门禁受本机 mypy 版本/依赖影响, 请在匹配归档版本的环境复跑; "
              "其余门禁与 mypy 无关, 结果仍有效。", flush=True)
    if a.json_out:
        Path(a.json_out).write_text(
            json.dumps({"quick": a.quick, "results": results,
                        "failed": len(failed), "skipped": len(skipped)},
                       ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
