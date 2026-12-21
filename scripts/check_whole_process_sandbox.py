#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""整进程 OS 边界门禁: 接线 AST 校验 + 真跑 A/B 证据 + 诚实边界。

判三件事 (任一不成立即判红):
1. CLI 主入口在任何子系统之前真的调用了 ``whole_process_sandbox.ensure``;
   doctor --compact 真的输出整进程姿态行。
2. 包装构造里内核边界参数齐全 (ro-bind / ns / setenv / Seatbelt profile),
   且**没有**把网络面吹成 OS 边界 (network_in_os_boundary 必须为 false)。
3. 真跑 A/B: 裸跑探针能写宿主根/读敏感目录, 经包装后同一探针被内核拒绝
   (EROFS / tmpfs 遮蔽 / namespace inode 变化)。能力不可用则如实 inconclusive。
4. 姿态覆盖矩阵: 真读 should_enter(), 验证"无配置 / Internet on / balanced"
   仍进入 OS 边界, 而显式 python_only / 显式禁用不进入。防止把文件面边界
   和网络开关重新耦合、或让首次启动(向导尚未运行)裸跑。

用法:
    python scripts/check_whole_process_sandbox.py            # 只读门禁
    python scripts/check_whole_process_sandbox.py --json     # 机器可读
"""
from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "tuan_cli" / "cli" / "__init__.py"
ENGINE = ROOT / "tuan_cli" / "whole_process_sandbox.py"
POSTURE = ROOT / "tuan_cli" / "core" / "runtime_posture.py"
DOCTOR = ROOT / "tuan_cli" / "cli" / "cmd_doctor.py"
DAY1 = ROOT / "scripts" / "day1_verify.py"

_PROBE = r'''
import json, sys
sys.path.insert(0, %(root)r)
from tuan_cli.whole_process_sandbox import boundary_probe
print(json.dumps(boundary_probe()))
'''


def _call_names(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute):
                out.add(f.attr)
            for kw in n.keywords or []:
                pass
        if isinstance(n, ast.ImportFrom) and n.module:
            out.add("from:" + n.module)
    return out


def check_wiring() -> tuple[bool, dict]:
    """接线必须是**实际调用**, 注释/docstring 里的字样不算。"""
    try:
        cli = ast.parse(CLI.read_text(encoding="utf-8"))
        posture = ast.parse(POSTURE.read_text(encoding="utf-8"))
        doctor = ast.parse(DOCTOR.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        return False, {"error": f"AST 读取失败: {exc}"}
    mains = [n for n in cli.body if isinstance(n, ast.FunctionDef) and n.name == "main"]
    if not mains:
        return False, {"error": "cli.main 未找到"}
    names = _call_names(mains[0])
    # ensure 的别名 _ensure_whole_sandbox 必须是**调用**
    cli_ok = ("from:tuan_cli.whole_process_sandbox" in names
              or any("whole_process_sandbox" in str(n.module or "")
                     for n in ast.walk(mains[0]) if isinstance(n, ast.ImportFrom))
              ) and "_ensure_whole_sandbox" in names
    posture_names = {n.name for n in posture.body if isinstance(n, ast.FunctionDef)}
    doc_names = _call_names(doctor)
    doctor_ok = ("whole_process_lines" in posture_names
                 and "_whole_lines" in doc_names)
    # 顺序: ensure 的调用必须在 net_gate.install 之前
    order_ok = False
    for n in ast.walk(mains[0]):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_ensure_whole_sandbox":
            order_ok = n.lineno < next((m.lineno for m in ast.walk(mains[0])
                                        if isinstance(m, ast.Call)
                                        and isinstance(m.func, ast.Name)
                                        and m.func.id == "_install_net_gate"), 10 ** 6)
    return cli_ok and doctor_ok and order_ok, {
        "cli_ensure_call": cli_ok, "doctor_line": doctor_ok,
        "ensure_before_net_gate": order_ok,
    }


def check_wrapper_contract() -> tuple[bool, dict]:
    sys.path.insert(0, str(ROOT))
    try:
        from tuan_cli import whole_process_sandbox as w
    except Exception as exc:
        return False, {"error": f"导入失败: {exc}"}
    cap = w.capability()
    argv, ev = w.build_wrapper(["doctor", "--compact"])
    if not argv:
        return (not cap["available"]), {"available": cap["available"],
                                        "reason": "无可用机制 (如实降级)"}
    text = " ".join(argv)
    if cap["platform"] == "linux":
        required = ("--ro-bind", "--bind", "--unshare-pid", "--unshare-ipc",
                    "--unshare-uts", "--setenv", "--dev")
        ok = all(x in text for x in required)
        # 诚实边界: 主进程包装刻意不 --unshare-net (供应商可达)
        honest = "--unshare-net" not in text
    else:
        ok = ("-f" in text and "sandbox-exec" in text)
        honest = "(deny network*)" not in (Path(ev.get("profile", "")).read_text(encoding="utf-8")
                                          if ev.get("profile") and Path(ev["profile"]).is_file() else "")
    boundary_ok = ev.get("network_in_os_boundary") is False
    return ok and honest and boundary_ok, {
        "platform": cap["platform"], "params_ok": ok,
        "network_honest": honest, "network_in_os_boundary": ev.get("network_in_os_boundary"),
        "mechanism": ev.get("mechanism"),
    }


def _run(argv: list[str]) -> dict:
    try:
        r = subprocess.run(argv, cwd=str(ROOT), capture_output=True,
                           text=True, timeout=60)
        return json.loads((r.stdout or "").strip().splitlines()[-1])
    except (OSError, ValueError, subprocess.TimeoutExpired, IndexError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def check_ab() -> tuple[bool, dict]:
    """真跑 A/B: 裸跑 vs 包装后跑同一探针。无能力如实 inconclusive 不判红。"""
    sys.path.insert(0, str(ROOT))
    try:
        from tuan_cli import whole_process_sandbox as w
    except Exception as exc:
        return False, {"error": f"导入失败: {exc}"}
    cap = w.capability()
    if not cap["available"]:
        return True, {"ab_proof": "inconclusive", "reason": "无可用 OS 机制"}
    code = _PROBE % {"root": str(ROOT)}
    plain = [sys.executable, "-c", code]
    import os
    import tempfile
    # 在临时 home 里造真实敏感目录, 让"遮蔽"有可判的内容/结构证据;
    # 不改用户真实 home, 也不逼实现去给不存在的目录伪造挂载。
    tmp = tempfile.TemporaryDirectory(prefix="wps-gate-")
    fake_home = Path(tmp.name) / "home"
    (fake_home / ".ssh").mkdir(parents=True)
    (fake_home / ".ssh" / "id_ed25519").write_text("MARKER", encoding="utf-8")
    (fake_home / "Documents").mkdir()
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = str(fake_home)
    try:
        wrapper, ev = w.build_wrapper([], inner=plain)
        if not wrapper:
            return False, {"error": "构造包装失败"}
        a = _run(plain)
        b = _run(wrapper)
    finally:
        if old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old_home
        tmp.cleanup()
    if "error" in a or "error" in b:
        return False, {"plain": a, "wrapped": b, "error": "探针进程失败"}
    a_write = str(a.get("host_root_write", ""))
    b_write = str(b.get("host_root_write", ""))
    if not a_write.startswith("WRITABLE"):
        # 裸机本来就写不了该位置: 拿不到 A/B 对照, 如实降级不判红
        return True, {"ab_proof": "inconclusive",
                      "reason": f"对照位不可写 ({a_write}), 无 A/B 证据"}
    write_ok = b_write.startswith("BLOCKED")
    # 隐私遮蔽: 结构证据 (tmpfs 挂载) + 内容证据 (条目数归零/不可读)
    shadows = b.get("tmpfs_shadows") or []
    struct_ok = (any(s.endswith("/.ssh") for s in shadows)
                 if cap["platform"] == "linux" else True)
    priv_ok = True
    for k in ("priv_.ssh", "priv_.aws", "priv_.config"):
        av, bv = str(a.get(k, "")), str(b.get(k, ""))
        if av.startswith("READABLE:") and av != "READABLE:0":
            priv_ok = priv_ok and (bv.startswith("BLOCKED") or bv == "READABLE:0")
    ns_ok = (cap["platform"] != "linux"
             or (a.get("mnt_ns") != b.get("mnt_ns") and a.get("pid_ns") != b.get("pid_ns")))
    proof = write_ok and ns_ok and struct_ok and priv_ok and bool(b.get("inside"))
    return proof, {"ab_proof": "true" if proof else "false",
                   "plain_root_write": a_write, "wrapped_root_write": b_write,
                   "root_write_blocked": write_ok, "ns_changed": ns_ok,
                   "tmpfs_shadows": shadows, "privacy_structure_ok": struct_ok,
                   "privacy_shadowed": priv_ok, "inside_in_wrapper": bool(b.get("inside")),
                   "plain_priv": {k: a.get(k) for k in ("priv_.ssh", "priv_.aws", "priv_.config")},
                   "wrapped_priv": {k: b.get(k) for k in ("priv_.ssh", "priv_.aws", "priv_.config")}}


def check_posture_matrix() -> tuple[bool, dict]:
    """真调 should_enter(): 无配置 / Internet on 不能成为"不进 OS 边界"的理由。

    用临时 TUAN_HOME 写真实 security_setup.json, 不碰用户配置; 环境用
    try/finally 恢复。能力不可用时如实 inconclusive, 不判红也不冒充已覆盖。
    """
    import os
    import tempfile

    sys.path.insert(0, str(ROOT))
    try:
        from tuan_cli import whole_process_sandbox as w
        from tuan_cli import security_setup as ss
    except Exception as exc:
        return False, {"error": f"导入失败: {exc}"}
    if not w.capability()["available"]:
        return True, {"matrix_proof": "inconclusive", "reason": "无可用 OS 机制"}

    # (配置改写, 额外环境变量); 配置为 None 表示"没有 security_setup.json"
    cases = {
        "no_setup_config": (None, None),
        "internet_on": (lambda cfg, s: cfg.update(internet_enabled=True), None),
        "balanced": (lambda cfg, s: cfg.update(
            profile=s.PROFILE_BALANCED, os_enforcement=s.OS_AUTO,
            privacy_scope=s.PRIVACY_CREDS), None),
        "python_only": (lambda cfg, s: cfg.update(os_enforcement=s.OS_PYTHON_ONLY), None),
        "explicit_disable": (None, {w.ENV_DISABLE: "1"}),
    }
    expected = {
        "no_setup_config": [True, "enter"],
        "internet_on": [True, "enter"],
        "balanced": [True, "enter"],
        "python_only": [False, "os_enforcement_not_auto"],
        "explicit_disable": [False, "disabled_by_env"],
    }
    env_keys = ("TUAN_HOME", w.ENV_DISABLE, w.ENV_INSIDE,
                w.ENV_HOST_MNT_NS, w.ENV_HOST_PID_NS, w.ENV_PROFILE)
    saved = {k: os.environ.get(k) for k in env_keys}
    tmp = tempfile.TemporaryDirectory(prefix="wps-matrix-")
    observed: dict[str, list] = {}
    try:
        for name, (mutate, extra) in cases.items():
            home = Path(tmp.name) / name
            home.mkdir(parents=True, exist_ok=True)
            os.environ["TUAN_HOME"] = str(home)
            for k in env_keys[1:]:
                os.environ.pop(k, None)
            for k, v in (extra or {}).items():
                os.environ[k] = v
            if mutate is not None:
                cfg = ss.default_profile(ss.PROFILE_STRICT)
                mutate(cfg, ss)
                # default_profile 是"待落盘模板"(completed_at=0.0), read_setup
                # 会把 0.0 判为未完成 -> None。这里必须真完成落盘, 否则每个
                # case 都偷偷走"无配置"分支, 矩阵会假绿。
                cfg["completed_at"] = __import__("time").time()
                ss.write_setup(cfg)
            observed[name] = list(w.should_enter())
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        tmp.cleanup()
    mismatch = {k: {"got": observed.get(k), "expected": v}
                for k, v in expected.items() if observed.get(k) != v}
    proof = not mismatch
    return proof, {"matrix_proof": "true" if proof else "false",
                   "observed": observed, "expected": expected,
                   "mismatches": mismatch,
                   "internet_gate_decoupled": w.status().get("internet_gate_decoupled") is True}


def check_probe() -> tuple[bool, dict]:
    """execvp 前的实跑预检必须真接线 + 真能区分好坏包装。

    防的正是 ``tuan run`` 等子命令的"黑洞失败": 包装器在 PATH 里但内核/
    seccomp 不给用时, execvp 成功而包装器秒退, 用户只看到莫名崩/无输出。
    """
    sys.path.insert(0, str(ROOT))
    try:
        from tuan_cli import whole_process_sandbox as w
    except Exception as exc:
        return False, {"error": f"导入失败: {exc}"}
    src = (ROOT / "tuan_cli" / "whole_process_sandbox.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    ensure_fn = next((n for n in tree.body
                      if isinstance(n, ast.FunctionDef) and n.name == "ensure"), None)
    if ensure_fn is None:
        return False, {"error": "ensure 未找到"}
    calls = {n.func.id for n in ast.walk(ensure_fn)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    wired = "probe_wrapper" in calls and "wrapper_probe_failed" in src
    cap = w.capability()
    argv, _ = w.build_wrapper(["doctor", "--compact"])
    if not cap["available"] or not argv:
        return wired, {"wired": wired, "probe_proof": "inconclusive",
                       "reason": "无可用 OS 机制"}
    good, detail = w.probe_wrapper(argv)
    bad = list(argv)
    try:
        bad[bad.index("--unshare-pid")] = "--unshare-not-a-real-flag"
    except ValueError:
        bad = ["sandbox-exec", "-f", "/nonexistent/tuan.sb"]
    bad_ok, bad_detail = w.probe_wrapper(bad)
    return wired and good and not bad_ok, {
        "wired": wired, "probe_proof": "true" if good and not bad_ok else "false",
        "good": detail[:200], "bad_rejected": not bad_ok, "bad_detail": bad_detail[:200],
    }


def run_all() -> dict:
    w_ok, w = check_wiring()
    c_ok, c = check_wrapper_contract()
    a_ok, a = check_ab()
    m_ok, m = check_posture_matrix()
    p_ok, p = check_probe()
    verdict = bool(w_ok and c_ok and a_ok and m_ok and p_ok)
    return {"ok": verdict, "wiring": w, "wrapper_contract": c, "ab": a,
            "posture_matrix": m, "probe": p, "wiring_ok": w_ok, "contract_ok": c_ok,
            "ab_ok": a_ok, "matrix_ok": m_ok, "probe_ok": p_ok}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="整进程 OS 边界门禁")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    r = run_all()
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        for k in ("wiring", "wrapper_contract", "ab", "posture_matrix", "probe"):
            print(f"[{k}] {json.dumps(r[k], ensure_ascii=False)}")
        print("WHOLE_PROCESS_SANDBOX_OK" if r["ok"] else "WHOLE_PROCESS_SANDBOX_FAIL")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
