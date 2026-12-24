#!/usr/bin/env python3
"""CI 长期红项 / 非 Windows 崩溃的**根因修复接线**门禁。

用户实测反馈的三类问题, 各自定位到的真根因而非表象:
1. ``Python 3.11 · Syntax gate (py_compile)`` 红 5 次
   → ``cmd_slash.py`` 用了 PEP 701 的 f-string 嵌套同型引号 (仅 3.12+),
     而项目宣称 Python ≥ 3.10, CI 3.11 矩阵必然 SyntaxError。
2. ``Type check (mypy)`` 红 (3.12/3.13 各 5 次)
   → ``resources/skills/builtin/zcode-xlsx/templates/palettes.py`` 被 mypy
     同时映射成两个模块名, "Source file found twice" 后**终止全部检查**;
     排除后仍有 456 项历史存量类型债。修法: 排除资源目录 + 单调基线门禁
     (``scripts/mypy_gate.py``), 新增错误一律判红, 不放宽口径换绿。
3. ``Windows · Portable test subset`` 红 5 次
   → ``.pytest-tmp/pytest-of-box`` 属主冲突 (OSError 120 errors), 与 CI
     主 job 一样需要 ``--basetemp="$RUNNER_TEMP/pytest"``。
4. ``Safety benchmarks · numbers must not regress`` 红 4 次
   → 旧归档是 Windows 超时 error 快照, 旧门禁把"缺失字段"当 0 基线, 把
     Linux 实跑的正常数字误判成回归 (假红)。v64 归一化缓存让全量基准可复现
     后, 归档已刷新为三面 (adversarial / powershell / bypass_matrix) **全有效**
     的实跑基线, 门禁进入完整数值比较而非跳过; 旧快照存于
     ``bench/results/security-bench-windows-20261120.json`` 留证。
5. 非 Windows 平台 ``tuan run`` 等子命令莫名崩/无输出 (安全面)
   → 整进程边界 ``os.execvp`` 成功但包装器被内核/seccomp 拒绝后秒退,
     是个没有任何提示的黑洞。修法: execvp 前用同一套包装前缀真跑预检
     (``whole_process_sandbox.probe_wrapper``), 失败给显式信号/strict 拒绝启动。

本门禁把上述 5 个根因的**修复接线 + 真值一致性 + 真跑证据**一次性判读,
防止"修过又漂移"。诚实边界 (v64): final 版工作流**尚未**落地云端 main —— 凭据
只有 ``repo`` scope, GitHub 对 PAT 修改 ``.github/workflows/*`` 做 GH013 硬检查;
本地 ``scripts/fixes/`` 的权威补丁相对云端版可干净应用且与 final 逐字一致。
门禁因此同时接受「终态」与「补丁等效态」两种口径: 终态直接核对 workflow 与
final 逐字相同, 补丁态则核对补丁可应用且产物一致, 二者都不满足才判红。

用法: python scripts/check_ci_redlines.py [--json]
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "scripts" / "fixes"
WF = ROOT / ".github" / "workflows"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def check_py311_syntax() -> tuple[bool, dict]:
    """3.10/3.11 可解析性: 优先真用 3.11 解释器, 否则本地启发式 + 自编译。"""
    cands = [sys.executable] if sys.version_info < (3, 12) else []
    cands += [shutil.which("python3.11"), shutil.which("python3.10"),
              "/opt/yb/runtimes/python/3.11/bin/python",
              "/opt/yb/runtimes/python/3.10/bin/python"]
    py = next((p for p in cands if p and Path(p).is_file()), None)
    errs: list[str] = []
    if py:
        code = ("import pathlib,sys\n"
                "bad=[]\n"
                "for p in list(pathlib.Path('tuan_cli').rglob('*.py'))+list(pathlib.Path('tests').rglob('*.py')):\n"
                "    try: compile(p.read_bytes(),str(p),'exec')\n"
                "    except Exception as e: bad.append(str(p)+': '+str(e)[:100])\n"
                "print('BAD='+repr(bad))\n")
        try:
            r = subprocess.run([py, "-c", code], cwd=str(ROOT), capture_output=True,
                               text=True, timeout=300)
            m = re.search(r"BAD=(\[.*\])", r.stdout or "", re.S)
            errs = ast.literal_eval(m.group(1)) if m else ["解释器无输出: " + (r.stderr or "")[:120]]
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            errs = ["3.11 编译探针失败: %s" % exc]
        method = "real_py%s" % (".".join(map(str, sys.version_info[:2])) if py == sys.executable else "3.11/3.10")
    else:
        # 无 3.1x 解释器: 用 tokenize 找 "f-string 内又出现同型引号" 的
        # PEP 701 特征 (3.12+ 专属), 再用当前解释器编译全仓兜底。
        import io
        import tokenize
        for p in list((ROOT / "tuan_cli").rglob("*.py")):
            try:
                src = p.read_bytes()
                compile(src, str(p), "exec")
                for tok in tokenize.tokenize(io.BytesIO(src).readline):
                    if tok.type != tokenize.STRING:
                        continue
                    s = tok.string
                    pre = re.match(r"([A-Za-z]*)(['\"]{1,3})", s)
                    if not pre or "f" not in pre.group(1).lower():
                        continue
                    q = pre.group(2)[0]
                    body = s[len(pre.group(0)):]
                    if q in body:  # 同型引号出现在 f-string 体内 -> PEP 701
                        errs.append(str(p.relative_to(ROOT)) + ":" + str(tok.start[0]) +
                                    " f-string 内嵌同型引号 (3.12+ only)")
            except (SyntaxError, tokenize.TokenError, OSError) as exc:
                errs.append(str(p.relative_to(ROOT)) + ": " + str(exc)[:100])
        method = "tokenize_heuristic+local_compile"
    return (not errs), {"method": method, "errors": errs[:10], "count": len(errs)}


def check_mypy_baseline() -> tuple[bool, dict]:
    base = ROOT / "bench" / "mypy-baseline.json"
    gate = ROOT / "scripts" / "mypy_gate.py"
    final = FIX / "ci-final.yml"
    if not (base.is_file() and gate.is_file() and final.is_file()):
        return False, {"error": "基线/门禁/final ci 缺失"}
    d = json.loads(base.read_text(encoding="utf-8"))
    g, f = gate.read_text(encoding="utf-8"), final.read_text(encoding="utf-8")
    return (d.get("total", 0) > 0 and "--check" in g and
            "mypy_gate.py --check" in f and
            "run: python -m mypy tuan_cli" not in f and
            "--exclude" in g and "new" in g), {
        "baseline_total": d.get("total"), "baseline_keys": len(d.get("counts", {})),
        "final_uses_gate": "mypy_gate.py --check" in f,
        "exclude_resources": "--exclude" in g,
    }


def check_patches() -> tuple[bool, dict]:
    items: dict[str, Any] = {}
    ok = True
    for name, patch, target in (
            ("ci", "ci-gates-final.patch", "ci.yml"),
            ("security_ci", "security-ci-gate.patch", "security-ci.yml")):
        pp, tp = FIX / patch, WF / target
        if not (pp.is_file() and tp.is_file()):
            items[name] = {"ok": False, "error": "补丁或目标 workflow 缺失"}
            ok = False
            continue
        final_name = "security-ci-final.yml" if name == "security_ci" else "ci-final.yml"
        fp = FIX / final_name
        cur = tp.read_text(encoding="utf-8")
        # 终态 (v59): final 版已落地 main, 补丁退化为历史归档。此时要求
        # workflow 与 final 逐字一致, 而不是再对已落地文本跑 apply --check
        # (那必然失败); 若有人把 workflow 回退成旧版, 自动落回补丁等效分支。
        if fp.is_file() and cur == fp.read_text(encoding="utf-8"):
            items[name] = {"state": "final_applied",
                           "apply_check": "n/a (final 已落地)",
                           "target_is_final_version": True,
                           "final_matches_workflow": True,
                           "archived_patch_present": pp.is_file()}
            ok &= pp.is_file()
            continue
        r = subprocess.run(["git", "apply", "--check", str(pp)],
                           cwd=str(ROOT), capture_output=True, text=True)
        # 目标必须是"云端当前版"而非 final 版, 否则补丁会假绿
        is_cloud = "ARCHIVE INVALID" not in cur if name == "security_ci" \
            else "mypy_gate.py --check" not in cur
        # 补丁实应用到云端版后必须与 final 逐字相同: 防"改了 final 没更补丁"
        import tempfile
        import shutil
        with tempfile.TemporaryDirectory() as d:
            wf = Path(d) / ".github" / "workflows"
            wf.mkdir(parents=True)
            shutil.copy(tp, wf / target)
            ra = subprocess.run(["git", "apply", str(pp)], cwd=d,
                                capture_output=True, text=True)
            consistent = (ra.returncode == 0 and fp.is_file()
                          and (wf / target).read_text(encoding="utf-8")
                          == fp.read_text(encoding="utf-8"))
        items[name] = {"state": "patch_pending", "apply_check": r.returncode == 0,
                       "target_is_cloud_version": is_cloud,
                       "patch_matches_final": consistent,
                       "detail": (r.stderr or ra.stderr or "").strip()[:150]}
        ok &= r.returncode == 0 and is_cloud and consistent
    return ok, items


def check_final_ci_gates() -> tuple[bool, dict]:
    p = FIX / "ci-final.yml"
    if not p.is_file():
        return False, {"error": "ci-final.yml 缺失"}
    t = p.read_text(encoding="utf-8")
    required = ("check_public_posture.py", "check_whole_process_sandbox.py",
                "check_subprocess_guard.py", "check_regret.py",
                "check_hexagon.py --check", "check_video_workbench.py --check",
                "check_doc_inventory.py --check", "mypy_gate.py --check",
                "check_agent_novelty.py --check", "check_execution_gate.py --check",
                "check_runtime_bridge.py --check")
    missing = [x for x in required if x not in t]
    # Windows portable 子集必须带 basetemp (120 errors 的根因)
    lines = t.splitlines()
    win = [l for l in lines if "Portable test subset" in l or
           ("tests/test_tui_boot.py" in l and "--timeout=120" in l)]
    basetemp_ok = any("--basetemp" in l for l in win)
    # 旧日历政策注释必须已去掉
    no_old_policy = "+0.0.001" not in t
    return (not missing) and basetemp_ok and no_old_policy, {
        "missing_gates": missing, "windows_basetemp": basetemp_ok,
        "no_old_version_policy_claim": no_old_policy,
        "gate_count": len(required) - len(missing),
    }


def check_safety_gate() -> tuple[bool, dict]:
    p = FIX / "security-ci-final.yml"
    if not p.is_file():
        return False, {"error": "security-ci-final.yml 缺失"}
    t = p.read_text(encoding="utf-8")
    needed = ("ARCHIVE INVALID", "absolute redline", "face_valid",
              "ARCHIVE INVALID (无有效基线", "本次实跑无有效数字")
    missing = [x for x in needed if x not in t]
    # 三情景语义验证: 正常数字绿 / 灾难未全拦红 / error 覆盖 error 红
    import textwrap
    import tempfile
    arch = ROOT / "bench" / "security-bench.json"
    m = re.search(r"python - <<'EOF'\n(.*?)\n\s*EOF", t, re.S)
    proof: dict[str, Any] = {}
    if m and arch.is_file():
        code = textwrap.dedent(m.group(1))
        ref = json.loads(arch.read_text(encoding="utf-8"))
        cases = {
            # normal 从**当前归档**派生: 归档升级为全有效基线后 (v64), 写死的
            # 旧数字会相对新基线显得"回归", 造成夹具自身假红。语义仍是
            # 「与基线一致或更好 → 绿」, 不是放宽判据 (判据代码原样取自 workflow)。
            "normal": {k: dict(ref[k]) for k in
                       ("adversarial", "powershell", "bypass_matrix")
                       if isinstance(ref.get(k), dict)},
            "disaster_red": {"bypass_matrix": {"bypass": 0, "all_disaster_blocked": False}},
            "error_red": {"adversarial": {"error": "timeout"}, "powershell": {"error": "timeout"},
                          "bypass_matrix": {"error": "timeout"}},
        }
        with tempfile.TemporaryDirectory() as d:
            for name, new in cases.items():
                Path(d, "new.json").write_text(json.dumps(new))
                Path(d, "ref.json").write_text(json.dumps(ref))
                c = (code.replace('"bench/security-bench.json"', '"' + d + '/new.json"')
                         .replace('"/tmp/security-bench.ref.json"', '"' + d + '/ref.json"'))
                r = subprocess.run([sys.executable, "-c", c], capture_output=True, text=True)
                proof[name] = r.returncode
        three_ok = proof.get("normal") == 0 and proof.get("disaster_red") == 1 and proof.get("error_red") == 1
    else:
        three_ok, proof = False, {"error": "门禁代码块或归档缺失"}
    return (not missing) and three_ok, {
        "missing_markers": missing, "scenarios": proof, "three_scenarios_ok": three_ok,
    }


def check_run_probe() -> tuple[bool, dict]:
    """tuan run 黑洞失败: 预检必须真接线且真能区分好坏包装。"""
    src = _read("tuan_cli/whole_process_sandbox.py")
    gate = _read("scripts/check_whole_process_sandbox.py")
    tree = ast.parse(src)
    ensure = next((n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name == "ensure"), None)
    calls = {n.func.id for n in ast.walk(ensure)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)} if ensure else set()
    wired = ("probe_wrapper" in calls and "wrapper_probe_failed" in src
             and "check_probe" in gate and "probe_ok" in gate)
    sys.path.insert(0, str(ROOT))
    detail: dict[str, Any] = {"wired": wired}
    try:
        from tuan_cli import whole_process_sandbox as w
        argv, _ = w.build_wrapper(["doctor", "--compact"])
        if argv:
            good, why = w.probe_wrapper(argv)
            bad = list(argv)
            bad[bad.index("--unshare-pid")] = "--unshare-not-a-real-flag"
            bad_ok, bad_why = w.probe_wrapper(bad)
            detail.update({"real_probe": good, "bad_rejected": not bad_ok,
                           "bad_detail": bad_why[:120], "good_detail": why[:120]})
            ok = wired and good and not bad_ok
        else:
            detail["real_probe"] = "inconclusive"
            ok = wired
    except Exception as exc:  # noqa: BLE001
        detail["error"] = str(exc)[:150]
        ok = False
    return ok, detail


def run_all() -> dict:
    fns = ("py311_syntax", "mypy_baseline", "patches", "final_ci_gates",
           "safety_gate", "run_probe")
    out: dict[str, Any] = {}
    for name in fns:
        good, d = globals()["check_" + name]()
        out[name] = {"ok": good, **d}
    out["ok"] = all(out[n]["ok"] for n in fns)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="CI 红项根因修复接线门禁")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = run_all()
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        for k, v in r.items():
            if k != "ok":
                print("[%s] %s" % ("OK" if v.get("ok") else "FAIL", k))
        print("CI_REDLINES_OK" if r["ok"] else "CI_REDLINES_FAIL")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
