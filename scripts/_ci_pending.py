#!/usr/bin/env python3
"""CI 权威真值读取 (供 posture / regret 等门禁共用)。

背景: 项目 PAT 曾缺 ``workflow`` scope, ``.github/workflows/*.yml`` 的改动无法
推送, 权威 final 版曾落在 ``scripts/fixes/`` 由网页端应用。v59 起 final 版已
落地 main, 下面第 1 条成为常态路径; 第 2/3 条保留作回退兜底, 保证门禁不会
因为"没推上"就放宽口径, 也不会对着一份过期的云端版判红掩盖真实修复。

规则:
1. 若当前 ``ci.yml`` 已是 final 版 (含锚点 ``mypy_gate.py --check``), 直接用它;
2. 否则用 ``scripts/fixes/ci-final.yml``, 但**必须**同时验证补丁相对当前
   ``ci.yml`` ``git apply --check`` 通过 (即云端版确实是补丁的基线);
3. 两条件都不满足 -> 回退当前 ci.yml 并标 source="stale_ci", 让调用方判红。

返回 (文本, 来源标注), 来源标注会进门禁输出, 如实显示"待网页端应用"。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"
FINAL = ROOT / "scripts" / "fixes" / "ci-final.yml"
PATCH = ROOT / "scripts" / "fixes" / "ci-gates-final.patch"
ANCHOR = "mypy_gate.py --check"


def effective_ci_text() -> tuple[str, str]:
    cur = CI.read_text(encoding="utf-8") if CI.is_file() else ""
    if ANCHOR in cur:
        return cur, "ci.yml (final 已上线)"
    if FINAL.is_file() and PATCH.is_file():
        ft = FINAL.read_text(encoding="utf-8")
        if ANCHOR in ft:
            r = subprocess.run(["git", "apply", "--check", str(PATCH)],
                               cwd=str(ROOT), capture_output=True, text=True)
            if r.returncode == 0:
                return ft, "scripts/fixes/ci-final.yml (待网页端应用补丁)"
    return cur, "stale ci.yml (final 缺失或补丁已失配)"
