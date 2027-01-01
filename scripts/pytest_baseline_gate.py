#!/usr/bin/env python3
"""pytest 单调基线门禁 —— 与 ``mypy_gate.py`` 同款棘轮 (ratchet)。

背景
----
main 的 CI 此前在 ``Type check`` 步骤即判红, ``Test suite`` 从未真正跑完;
前置红灯清掉后暴露出 120 个测试文件 / 400+ 项「测试期望 vs 当前实现」的历史
漂移 (大量是其它分支在制品的冻结期望, 实现尚未合入 main)。这些不在本分支
的改动范围, 也不该靠跳过测试 / 静音步骤掩盖。

判据 (不放宽)
-------------
1. **真跑**全套 ``pytest tests/``, 按 ``(python 版本, 文件)`` 聚合
   ``FAILED`` / ``ERROR`` 计数, 与显式基线比对;
2. 任何**新增或增加**的失败判红; 减少只提示 ``--update`` 推进, 不自动降基线;
3. pytest 异常退出 (rc 不在 0/1)、无短摘要、无基线版本 → fail-closed 判红;
4. 基线把历史债**如实记录并锁死**: CI 转绿不等于历史债消失, 只是不再增长,
   且每一笔都可见、收敛时必须显式 ``--update``。

用法::

    python scripts/pytest_baseline_gate.py --check   # CI 门禁 (rc=1 判红)
    python scripts/pytest_baseline_gate.py --update # 显式推进基线 (人工确认)
    python scripts/pytest_baseline_gate.py --json   # 机器可读

纯 stdlib, 基线落 ``bench/pytest-baseline.json``。
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "bench" / "pytest-baseline.json"
PY_VER = "%d.%d" % sys.version_info[:2]
# path::test 或 path (ERROR 行)
FAIL = re.compile(r"^(?:FAILED|ERROR) (?P<path>[^\s:]+)")
SUMMARY = re.compile(r"\d+ (?:failed|passed)")
NOTICE_BATCHES = 8  # GitHub 每 step 注解上限 10, 留余量给失败注解


def pytest_cmd() -> list[str]:
    base = os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()
    return [sys.executable, "-m", "pytest", "tests/", "-q",
            "--timeout=120", "--basetemp=%s" % (str(Path(base) / "pytest"),)]


def parse(raw: str) -> tuple[collections.Counter, int]:
    """从 pytest 输出解析 (按文件聚合的失败计数, 短摘要里的 failed 数)。"""
    counts: collections.Counter = collections.Counter()
    for line in raw.splitlines():
        m = FAIL.match(line)
        if m:
            counts[m.group("path")] += 1
    summary = 0
    for line in raw.splitlines():
        # 短摘要行形如 "453 failed, 13833 passed, 99 skipped in 912.71s";
        # error/xfail 单独计, 所以只用它的存在性证明 pytest 真跑完,
        # 不用它和 FAILED/ERROR 行数做硬相等 (那会把合法 error 误判成结构异常)。
        if SUMMARY.search(line) and (" in " in line or "passed" in line):
            summary = int(re.search(r"(\d+) failed", line).group(1)) \
                if re.search(r"(\d+) failed", line) else 0
    return counts, summary


def update_allowed(base: dict[str, int] | None, counts: collections.Counter,
                   structural: bool) -> tuple[bool, dict[str, int]]:
    """``--update`` 只允许收敛, 不许把新增/增加的失败写进基线。

    没有这道闸, ``--update`` 就是棘轮的旁路: 任何新增失败跑一次 update
    都会被合法化进基线, 与 ``--check`` 的判据自相矛盾。
    """
    if base is None:
        # bootstrap: 首次为该版本建基线; 但 pytest 没跑完时不许把残缺分布写成基线
        return (not structural), {}
    new = {f: c - int(base.get(f, 0)) for f, c in counts.items()
           if c > int(base.get(f, 0))}
    return (not structural and not new), new


def collect() -> tuple[collections.Counter, int, int, str]:
    """真跑 pytest, 返回 (计数, 摘要 failed 数, 进程 rc, 原始输出)。"""
    r = subprocess.run(pytest_cmd(), cwd=str(ROOT), capture_output=True,
                       text=True, errors="replace", timeout=3600)
    raw = (r.stdout or "") + (r.stderr or "")
    counts, summary = parse(raw)
    return counts, summary, r.returncode, raw


def load_base() -> dict[str, dict[str, int]]:
    if not BASELINE.is_file():
        return {}
    d = json.loads(BASELINE.read_text(encoding="utf-8"))
    return {k: {str(f): int(n) for f, n in v.items()}
            for k, v in d.get("python", {}).items()}


def failure_annotation(py_ver: str, new: dict[str, int], structural: bool,
                       rc: int) -> str:
    """判红时给出可诊断的 annotation, 不必去翻可能被策略拦截的 job 日志。

    ``--check`` 的结构化 JSON 只落在 step 输出里; CI 面板默认只显示
    "Process completed with exit code 1", 维护者看不到到底哪个文件新增了失败。
    """
    body = "; ".join("%s +%d" % (f, n) for f, n in sorted(new.items())) or "none"
    return ("::error::PYTEST_RATCHET python=%s new=%s structural=%s rc=%s"
            % (py_ver, body[:1800], structural, rc))


def bootstrap_notices(counts: collections.Counter) -> None:
    """无基线时把完整分布分 9 条 notice 输出, 供 CI 侧收集成基线。"""
    items = sorted(counts.items())
    n = max(1, (len(items) + NOTICE_BATCHES - 1) // NOTICE_BATCHES)
    for b in range(NOTICE_BATCHES):
        chunk = items[b * n:(b + 1) * n]
        if not chunk:
            break
        body = "; ".join("%s=%d" % (f, c) for f, c in chunk)
        print("::notice::PYTEST_BOOTSTRAP %s batch=%d files=%d | %s"
              % (PY_VER, b, len(chunk), body))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="pytest 单调基线门禁")
    ap.add_argument("--check", action="store_true", help="判红新增失败 (CI 用)")
    ap.add_argument("--update", action="store_true", help="显式推进基线 (需人工确认)")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args(argv)
    counts, summary, rc, raw = collect()
    tail = raw[-2000:]
    # fail-closed: 异常退出 / 无短摘要 / 计数与摘要不一致
    structural = (rc not in (0, 1)
                  or bool(counts) and not SUMMARY.search(raw[-3000:]))
    base = load_base().get(PY_VER)
    if a.update:
        allowed, new = update_allowed(base, counts, structural)
        if not allowed:
            print("PYTEST_BASELINE_UPDATE_REFUSED python=%s new=%s structural=%s"
                  % (PY_VER, json.dumps(new, ensure_ascii=False)[:800], structural))
            print("::error::--update 只允许收敛; 新增/增加的失败不得写入基线")
            return 1
        full = load_base()
        full[PY_VER] = dict(sorted(counts.items()))
        payload = {
            "note": "pytest 历史存量基线 (按 python 版本 × 文件聚合); 新增/增加判红, 减少需显式 --update",
            "python": {k: dict(sorted(v.items())) for k, v in sorted(full.items())},
        }
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        # 推进数字必须可审计: 旧失败数 -> 新失败数, 以及本次收敛掉多少项。
        old_failed = sum(int(v) for v in (base or {}).values())
        converged = sum(1 for f, n in (base or {}).items()
                        if int(counts.get(f, 0)) < int(n))
        print("PYTEST_BASELINE_UPDATED python=%s files=%d failed=%d "
              "baseline=%d->%d converged=%d rc=%d"
              % (PY_VER, len(counts), summary, old_failed, summary,
                 converged, rc))
        return 0
    if base is None:
        bootstrap_notices(counts)
        print("PYTEST_GATE_FAIL: python=%s 无基线 (fail-closed); 分布见 bootstrap notices"
              % PY_VER)
        return 1
    new = {f: c - int(base.get(f, 0)) for f, c in counts.items()
           if c > int(base.get(f, 0))}
    dropped = sorted(f for f in base if int(base[f]) > int(counts.get(f, 0)))
    ok = not new and not structural
    out = {"ok": ok, "python": PY_VER, "total_failed": summary,
           "baseline_failed": sum(int(v) for v in base.values()),
           "new": new, "dropped": dropped[:20], "rc": rc,
           "structural": structural, "raw_tail": tail[-400:]}
    if a.json or a.check:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    if not ok:
        print(failure_annotation(PY_VER, new, structural, rc))
        print("PYTEST_GATE_FAIL: 新增/增加失败 %s" % json.dumps(new, ensure_ascii=False)[:800])
        return 1
    # 收敛过程必须在 CI 日志里可见: 逐项列出可用 --update 推进的文件,
    # 而不是只在 OK 行给一个数量。基线 diff + 这份日志共同构成审计轨迹。
    for i in range(0, len(dropped), 15):
        chunk = dropped[i:i + 15]
        print("::notice::PYTEST_CONVERGED python=%s batch=%d | %s"
              % (PY_VER, i // 15, "; ".join(
                  "%s %d->%d" % (f, int(base[f]), int(counts.get(f, 0)))
                  for f in chunk)))
    print("PYTEST_GATE_OK: python=%s %d 项历史存量, 0 新增 (减少 %d 项可用 --update 推进)"
          % (PY_VER, summary, len(dropped)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
