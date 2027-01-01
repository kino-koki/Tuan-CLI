"""CI 姿态门禁 (v55 补丁方案 → v59 终态) —— 把 workflow 真值变成可校验事实。

背景: 项目 PAT 曾缺 ``workflow`` scope, ``.github/workflows/ci.yml`` 改动被
GitHub 以 GH013 拒绝; 权威 final 版因此先落在 ``scripts/fixes/ci-final.yml``,
由 ``scripts/fixes/ci-gates-final.patch`` 一键应用。v59 起带 workflow scope 的
凭据已把 final 版推上 ``main``, 本门禁随之从「补丁等效判定」切换为「终态
一致性判定」, 同时保留旧分支以兼容回退/历史 checkout, 不删任何校验项:

1. ``patch_clean``: 未落地时真 ``git apply --check`` 验证补丁可干净应用;
   已落地 (含 final 锚点) 时无待应用补丁, 改校验 final 与 ci.yml 逐字一致;
2. ``effective_ci_text``: 在内存里**真应用** unified diff (上下文行/删除行逐行
   与源文件比对, 不符即抛错), 得到「补丁落地后」文本; 已落地时幂等返回原文,
   支持传入任意 ``ci_text``, 负例不会被「门禁读自己仓库的 ci.yml」放跑;
3. ``final_matches_patch``: ``ci-final.yml`` 必须与落地结果一致, 防两份真值漂移;
4. ``effective_ci_ok``: 落地文本不再含旧口径 ``0.0.001``, 写明「不设数值上限」,
   含 final 锚点 ``mypy_gate.py --check``;
5. ``gates_in_effective_ci``: final 版关键门禁步骤逐个到位 (含 Test suite
   的 pytest 棘轮), 且对应脚本真实存在;
6. ``remote_apply_required``: 终态为 False; 若 ci.yml 回退成旧版则如实标 True。

纯 stdlib, 不 import 项目包, 不写文件, 不联网; ``--json`` 结构化输出。

用法::

    python scripts/ci_posture_gate.py           # 可读
    python scripts/ci_posture_gate.py --json    # CI 断言
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"
PATCH = ROOT / "scripts" / "fixes" / "ci-gates-final.patch"
FINAL = ROOT / "scripts" / "fixes" / "ci-final.yml"
OLD_MARKER = "0.0.001"
SEMWER_MARKER = "不设数值上限"
FINAL_ANCHOR = "mypy_gate.py --check"
REQUIRED_GATES = (
    ("check_public_posture.py", ROOT / "scripts" / "check_public_posture.py"),
    ("check_subprocess_guard.py", ROOT / "scripts" / "check_subprocess_guard.py"),
    ("mypy_gate.py", ROOT / "scripts" / "mypy_gate.py"),
    ("check_whole_process_sandbox.py", ROOT / "scripts" / "check_whole_process_sandbox.py"),
    ("check_agent_novelty.py", ROOT / "scripts" / "check_agent_novelty.py"),
    ("check_execution_gate.py", ROOT / "scripts" / "check_execution_gate.py"),
    ("check_runtime_bridge.py", ROOT / "scripts" / "check_runtime_bridge.py"),
    ("pytest_baseline_gate.py", ROOT / "scripts" / "pytest_baseline_gate.py"),
)
REQUIRED_STEPS = (
    "Gate - public posture declarations",
    "Gate - subprocess egress guard coverage",
    "Gate - whole-process OS boundary",
    "Gate - agent novelty (lease / delegation / rehearsal / posture)",
    "Gate - execution gate (posture brake / lease / dossier)",
    "Gate - runtime signal bridge (auto brake / concurrency)",
    "Test suite",
)

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def effective_ci_text(src: str | None = None, patch: str | None = None) -> str:
    """在内存里应用 unified diff, 返回补丁落地后的 ci.yml 文本。

    只处理本仓库补丁用到的 hunk 语法 (' ' 上下文 / '-' 删除 / '+' 新增),
    与 `git apply` 的语义一致; 上下文/删除行逐行与源文件比对, 不符即抛错。
    `src` 由调用方传入 —— 判定必须**绑定到被检查文本**, 否则沙盒负例
    (往 ci.yml 追加旧注释) 会被门禁读自己仓库的干净版本而永远判不红。
    """
    src_lines = (src if src is not None else CI.read_text(encoding="utf-8")).splitlines()
    raw_src = src if src is not None else CI.read_text(encoding="utf-8")
    # 终态幂等: ci.yml 已是 final 版时补丁无需再应用, 直接返回被检查文本,
    # 避免把「已落地」误判成「补丁上下文漂移」而抛 ValueError。
    if FINAL_ANCHOR in raw_src:
        return raw_src
    diff_lines = (patch if patch is not None else
                  PATCH.read_text(encoding="utf-8")).splitlines()
    out: list[str] = []
    src_idx = 0
    i = 0
    while i < len(diff_lines):
        line = diff_lines[i]
        m = _HUNK.match(line)
        if not m:
            i += 1
            continue
        start = int(m.group(1)) - 1
        out.extend(src_lines[src_idx:start])
        src_idx = start
        i += 1
        while i < len(diff_lines) and not _HUNK.match(diff_lines[i]):
            l = diff_lines[i]
            if l.startswith("diff ") or l.startswith("--- ") or l.startswith("+++ "):
                break
            if l.startswith(" "):
                want = l[1:]
                if src_idx >= len(src_lines) or src_lines[src_idx] != want:
                    raise ValueError(
                        f"补丁上下文漂移 (src line {src_idx + 1}): "
                        f"期望 {want!r}, 实际 "
                        f"{src_lines[src_idx] if src_idx < len(src_lines) else None!r}")
                out.append(want)
                src_idx += 1
            elif l.startswith("-"):
                if src_idx >= len(src_lines) or src_lines[src_idx] != l[1:]:
                    raise ValueError(f"补丁删除行与源文件不符 (line {src_idx + 1})")
                src_idx += 1
            elif l.startswith("+"):
                out.append(l[1:])
            elif l.startswith("\\"):
                pass  # "\ No newline at end of file"
            i += 1
    out.extend(src_lines[src_idx:])
    return "\n".join(out) + "\n"


def patch_clean() -> bool:
    """用真实 git apply --check 验证 final 补丁可干净应用 (不写文件)。"""
    try:
        r = subprocess.run(
            ["git", "apply", "--check", str(PATCH.relative_to(ROOT))],
            cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _final_text() -> str:
    return FINAL.read_text(encoding="utf-8") if FINAL.is_file() else ""


def evaluate(ci_text: str, patch_text: str | None = None,
             final_text: str | None = None,
             *, git_check: bool = False) -> dict[str, Any]:
    """对**传入的** ci.yml 文本做终态/补丁等效判定 (核心: 负例有效性)。"""
    patch_text = patch_text if patch_text is not None else (
        PATCH.read_text(encoding="utf-8") if PATCH.is_file() else "")
    final_text = final_text if final_text is not None else _final_text()
    already_applied = FINAL_ANCHOR in ci_text
    eff = ci_text
    applies = True
    if not already_applied:
        try:
            eff = effective_ci_text(ci_text, patch_text)
        except (OSError, ValueError):
            applies = False
    # 终态: 没有待应用补丁, 「可应用性」改判为「ci.yml 与 final 逐字一致」;
    # 旧态: 仍用真实 git apply --check 卡住补丁失配。
    clean = final_text.strip() == ci_text.strip() if (already_applied and git_check) \
        else (patch_clean() if git_check else applies)
    final_matches = bool(final_text) and final_text.strip() == eff.strip()
    eff_ok = (OLD_MARKER not in eff and SEMWER_MARKER in eff
              and "增幅不得超过" not in eff and FINAL_ANCHOR in eff and applies)
    gates_present = {name: p.is_file() for name, p in REQUIRED_GATES}
    gates_in_eff = {name: (name in eff) for name, _ in REQUIRED_GATES}
    steps_in_eff = {step: (step in eff) for step in REQUIRED_STEPS}
    violations: list[str] = []
    if not clean:
        violations.append("ci.yml 与 ci-final.yml 终态漂移 (或补丁无法干净应用)"
                          if already_applied else
                          "ci-gates-final.patch 无法干净应用到当前 ci.yml")
    if not final_matches:
        violations.append("ci-final.yml 与落地结果漂移 (两份真值不一致)")
    if not eff_ok:
        violations.append("补丁落地后的 ci.yml 仍不满足版本政策口径 / final 锚点")
    for name, present in gates_present.items():
        if not present:
            violations.append(f"门禁脚本缺失: {name}")
    for name, in_eff in gates_in_eff.items():
        if not in_eff:
            violations.append(f"CI 入口未接 {name}")
    for step, in_eff in steps_in_eff.items():
        if not in_eff:
            violations.append(f"CI 步骤缺失: {step}")
    return {
        "ok": not violations,
        "already_applied_remote": already_applied,
        "remote_apply_required": not already_applied,
        "patch_clean": clean,
        "final_matches_patch": final_matches,
        "effective_ci_ok": eff_ok,
        "ci_comment_ok": eff_ok,
        "gates_present": gates_present,
        "gates_in_effective_ci": gates_in_eff,
        "steps_in_effective_ci": steps_in_eff,
        "state": "final_applied" if already_applied else "patch_pending",
        "patch": str(PATCH.relative_to(ROOT)),
        "final": str(FINAL.relative_to(ROOT)),
        "violations": violations,
        "boundary": ("终态: final 版已落地 main, 本门禁卡 ci.yml 与 ci-final.yml "
                     "逐字一致 + 全部门禁步骤到位; 历史补丁保留作归档"
                     if already_applied else
                     "workflow scope: 远端 ci.yml 需带 workflow scope 的 token "
                     "或网页端应用 ci-gates-final.patch; 本门禁校验的是补丁的"
                     "有效性、final 一致性与落地口径"),
    }


def check() -> dict[str, Any]:
    return evaluate(CI.read_text(encoding="utf-8"), git_check=True)


def equivalent_ok(ci_text: str | None = None) -> bool:
    """给 check_public_posture 用的单一真源判定 (传入被检查的 ci.yml 文本)。"""
    try:
        text = ci_text if ci_text is not None else CI.read_text(encoding="utf-8")
        return bool(evaluate(text)["ok"])
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    r = check()
    if "--json" in args:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        state = "OK" if r["ok"] else "FAIL"
        print(f"CI posture gate: [{state}] "
              f"patch_clean={r['patch_clean']} "
              f"final_matches_patch={r['final_matches_patch']} "
              f"effective_ci_ok={r['effective_ci_ok']} "
              f"gates={sum(r['gates_in_effective_ci'].values())}/"
              f"{len(r['gates_in_effective_ci'])}")
        if r["remote_apply_required"]:
            print("[PENDING] " + r["boundary"])
        for v in r["violations"]:
            print("[FAIL] " + v)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
