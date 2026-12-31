#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命名规范门禁：禁止「字母+数字」工程化迭代文件名。

与根目录 ``NAMING_POLICY.md`` 配套。纯 stdlib、纯只读、不联网。

    python scripts/check_naming.py --check    # CI 门禁 (默认)
    python scripts/check_naming.py --json     # 机器可读

判据（与规范第 1 节一致）：名字里出现递增序号，且去掉序号后仍指向同一职责。
领域语义数字（样本量、参数量、流程阶段、版本/日期史料标识）不在此列，
以 ``EXEMPT`` 精确路径清单白名单化；白名单只豁免既有资产，**不豁免新增文件**。

两层检查：
  1. 全仓硬扫描：任何命中 PAT 且不在 EXEMPT 的路径直接判红（收敛后基线为 0）；
  2. 新增文件闸门：git 已暂存的新增 + 未跟踪文件里出现迭代名一律判红，
     即使路径落在白名单目录内也不放行，杜绝「本地随便编」漏进提交。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ITER_WORDS = (
    "v", "r", "l", "p", "q", "t", "w", "k",
    "ver", "rev", "iter", "round", "phase", "step", "pass",
    "sprint", "loop", "draft", "patch", "fix", "run", "bench",
    "upgrade", "trial", "take", "try", "spin", "wave",
)
PAT = re.compile(
    r"(?:^|[_.\-/])(" + "|".join(ITER_WORDS) + r")[-_]?(\d{1,4})([a-z]?)"
    r"(?=[_.\-/]|$)", re.IGNORECASE)
DIR_PAT = re.compile(
    r"^(?:" + "|".join(ITER_WORDS) + r")[-_]?\d{1,4}[a-z]?(?:[_.\-/]|$)",
    re.IGNORECASE)

# 领域语义数字 / 上游技能约定：逐条写明理由，禁止笼统目录级豁免
EXEMPT: dict[str, str] = {
    "bench/safety_bench_10k.py": "样本量语义（10k 对抗样本），数字是评测口径不是轮次",
}
for _i, _slug in enumerate(
        ["dependencies", "context", "mocking", "assertions", "output"], 1):
    EXEMPT[f"tuan_cli/resources/skills/builtin/codearts-generate-java-ut/"
           f"references/phase-{_i}-{_slug}.md"] = (
        "内置技能资源包的流程阶段名，各阶段职责不同且属上游约定；资源数据不参与交付命名")

SKIP_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "dist", "build", ".idea", ".vscode",
    "site-packages", "tuan_cli.egg-info",
}


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def scan_tree() -> list[str]:
    out: list[str] = []
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        base = Path(dp)
        for name in dns + fns:
            rel = _rel(base / name)
            if rel in EXEMPT:
                continue
            if PAT.search(name) or DIR_PAT.search(name):
                out.append(rel)
    return sorted(out)


def new_files() -> list[str]:
    """已暂存新增 + 未跟踪文件（本地开发闸门）。"""
    out: set[str] = set()
    for cmd in (["git", "diff", "--cached", "--name-only", "--diff-filter=A"],
                ["git", "ls-files", "--others", "--exclude-standard"]):
        try:
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                               timeout=30, check=False)
            for line in r.stdout.splitlines():
                name = line.strip()
                if name:
                    out.add(name)
        except (OSError, subprocess.SubprocessError):
            continue
    return sorted(out)


def check() -> dict:
    tree = scan_tree()
    fresh = new_files()
    new_bad = [p for p in fresh
               if p not in EXEMPT and (PAT.search(Path(p).name)
                                       or DIR_PAT.search(Path(p).name))]
    return {
        "ok": not tree and not new_bad,
        "tree_violations": tree,
        "tree_violation_count": len(tree),
        "new_files_checked": len(fresh),
        "new_violations": new_bad,
        "exempt_count": len(EXEMPT),
        "policy": "NAMING_POLICY.md",
        "migration_map": "docs/NAMING_MIGRATION.md",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="命名规范门禁（只读）")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    v = check()
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=2))
        return 0 if v["ok"] else 1
    print(f"命名门禁: 全仓命中 {v['tree_violation_count']} · "
          f"新增文件检查 {v['new_files_checked']} · 精确豁免 {v['exempt_count']}")
    for p in v["tree_violations"][:40]:
        print("  全仓违规:", p)
    for p in v["new_violations"][:40]:
        print("  新增违规:", p)
    if not v["ok"]:
        print("\n按 NAMING_POLICY.md：本地迭代随便编，推送只留一份；名字说职责，不说轮次。")
        return 1
    print("PASS: 零迭代名、零新增违规。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
