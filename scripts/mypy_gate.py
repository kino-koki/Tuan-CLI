#!/usr/bin/env python3
"""mypy 单调基线门禁: 历史类型债冻结, 新增错误一律判红。

为什么不是直接 ``python -m mypy tuan_cli``
------------------------------------------
1. ``tuan_cli/resources/skills/builtin/**`` 是第三方技能资源脚本, 其中
   ``zcode-xlsx/templates/palettes.py`` 会被 mypy 同时映射成 ``palettes``
   与 ``templates.palettes`` 两个模块名, 报 "Source file found twice" 后
   **直接终止检查** (errors prevented further checking) —— 掩盖了后面真实的
   类型面。故显式排除 ``tuan_cli/resources/`` (不改运行期行为)。
2. 排除后现场仍有历史存量错误 (分布在 142 个文件)。一次清零不现实, 也不该
   靠放宽门禁换绿: 本脚本把存量按 ``(文件, 错误码)`` 聚合冻成基线,
   **任何新增错误判红**, 减少只能通过显式 ``--update`` 推进基线并留痕。
   行号漂移不影响判据, 与项目「不许靠改口径凑数」的纪律一致。

用法: python scripts/mypy_gate.py --check | --update | --json
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "bench" / "mypy-baseline.json"
EXCLUDE = "tuan_cli/resources/"
# path:line: error: msg  [code]
ERR = re.compile(r"^(?P<path>[^:]+):(?P<line>\d+): error: .*\[(?P<code>[a-z-]+)\]\s*$")


def collect() -> tuple[collections.Counter, str]:
    """真跑 mypy, 返回 (按 (文件, 错误码) 聚合的计数, 原始输出尾部)。"""
    r = subprocess.run(
        [sys.executable, "-m", "mypy", "tuan_cli", "--exclude", EXCLUDE,
         "--show-error-codes", "--no-error-summary", "--cache-dir=/tmp/tuan-mypy-cache"],
        cwd=str(ROOT), capture_output=True, text=True, errors="replace",
        timeout=1800,
    )
    counts: collections.Counter = collections.Counter()
    for line in (r.stdout or "").splitlines():
        m = ERR.match(line)
        if m:
            counts[f"{m.group('path')}|{m.group('code')}"] += 1
    return counts, (r.stdout or "")[-2000:] + (r.stderr or "")[-500:]


def key_of(k: str) -> str:
    return k


def main() -> int:
    ap = argparse.ArgumentParser(description="mypy 单调基线门禁")
    ap.add_argument("--check", action="store_true", help="判红新增类型错误 (CI 用)")
    ap.add_argument("--update", action="store_true", help="显式推进基线 (需人工确认)")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args()
    cur, raw = collect()
    base: dict[str, Any] = {}
    if BASELINE.is_file():
        base = json.loads(BASELINE.read_text(encoding="utf-8")).get("counts", {})
    new = {k: v - int(base.get(k, 0)) for k, v in cur.items()
           if v > int(base.get(k, 0))}
    dropped = sorted(k for k in base if int(base[k]) > int(cur.get(k, 0)))
    total = sum(cur.values())
    if a.update:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps({
            "note": "mypy 历史存量基线 (按 文件|错误码 聚合); 新增错误判红, 减少需显式 --update",
            "exclude": EXCLUDE, "total": total, "counts": dict(sorted(cur.items())),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("MYPY_BASELINE_UPDATED total=%d dropped=%d" % (total, len(dropped)))
        return 0
    ok = not new and bool(cur)  # 空结果说明 mypy 没真跑 (异常), 不判绿
    if a.json:
        print(json.dumps({"ok": ok, "total": total,
                          "baseline_total": sum(int(v) for v in base.values()),
                          "new": new, "dropped": dropped[:20]},
                         ensure_ascii=False, indent=2))
    elif ok:
        print("MYPY_GATE_OK: %d 项历史存量, 0 新增 (减少 %d 项可用 --update 推进)"
              % (total, len(dropped)))
    else:
        print("MYPY_GATE_FAIL: 新增/未跑 %s" % json.dumps({"new": new,
              "total": total, "raw_tail": raw[-400:]}, ensure_ascii=False)[:1200])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
