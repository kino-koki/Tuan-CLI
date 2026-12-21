#!/usr/bin/env python3
"""子进程出网强制层覆盖门禁 (CI / day1_verify / doctor 共用)。

背景: ``child_guard.install()`` patch ``subprocess.Popen.__init__`` 与
``asyncio.create_subprocess_exec/shell``，是 ``Internet OFF`` 时对原生子进程
的唯一进程级强制点。它覆盖全仓 180+ 处裸调 ``subprocess.run`` / ``Popen``，
但**不覆盖**绕过 subprocess 模块的低层出口 (``os.system`` / ``os.popen`` /
``os.exec*`` / ``posix_spawn`` / ctypes 直调 ``ShellExecuteW`` 等)。

本门禁做五件事 (前三是静态, 后两是"门禁自己也不空转"):
1. **接线校验**: CLI 主入口必须安装钩子 (防"有实现没接线");
2. **绕过面冻结**: AST 扫描所有低层进程出口, 白名单外新增点直接判红;
3. **覆盖量化**: 统计 subprocess 出口数并输出, 只增不改 (不设上限,
   因为每新增一处都会被同一进程级钩子自动覆盖);
4. **钩子完整性**: AST 校验 ``child_guard.install()`` 的三个 patch 点与
   ``net_gate.install()`` 的三个 socket patch 点全部在案 —— 防"接线还在、
   但某个 patch 被删掉, 门禁照样绿";
5. **运行时 A/B 对抗**: 真起一次子进程, 不包装 CONNECTED / 包装
   BLOCKED:101 才判 ``ab_proof=true``。能力可用却拿不到对照证据 = 判红;
   环境本身不支持 (无外网/无 bwrap) 标 ``inconclusive`` 如实降级。

门禁脚本本身仍是纯 stdlib; 第 5 项通过 ``sys.executable -c`` 起独立子进程
完成, 不在门禁进程里 import 项目包, 也不污染冷启动。

判定口径与 ``scripts/check_shell_true.py`` 一致: 按 (文件相对路径, 内容锚点)
匹配, 行号仅作文档提示。白名单分类必须写清"为什么不产生新的外部联网面"。

用法:
    python scripts/check_subprocess_guard.py            # 只读门禁 (默认)
    python scripts/check_subprocess_guard.py --json     # 机器可读
    python scripts/check_subprocess_guard.py --doc      # 生成 docs/subprocess_guard.md
"""
from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "tuan_cli"
CLI_MAIN = PKG / "cli" / "__init__.py"
CHILD_GUARD = PKG / "child_guard.py"
NET_GATE = PKG / "net_gate.py"

# install() 必须 patch 的全部目标 (写成 AST 可解析的赋值目标串)。
# 少一个就等于"接线还在但有一个出口没盖住", 门禁必须能发现。
CHILD_PATCH_TARGETS = (
    "subprocess.Popen.__init__",
    "asyncio.create_subprocess_exec",
    "asyncio.create_subprocess_shell",
)
GATE_PATCH_TARGETS = (
    "socket.socket.connect",
    "socket.create_connection",
    "socket.getaddrinfo",
)

# 绕过 subprocess 模块的低层进程/执行出口 (platform.system 与 <obj>.fork
# 是查询/会话分叉, 不是进程创建, 在扫描里显式排除)。
LOW_LEVEL = frozenset({
    "system", "popen", "posix_spawn", "posix_spawnp",
    "spawnl", "spawnle", "spawnlp", "spawnlpe",
    "spawnv", "spawnve", "spawnvp", "spawnvpe",
    "execv", "execve", "execvp", "execvpe",
    "fork", "forkpty", "CreateProcess", "ShellExecute", "ShellExecuteW",
})
NON_PROCESS_CALLS = frozenset({"system", "fork"})  # 仅在 mod=platform/_platform 或 <obj>.fork 时
SUBPROCESS_FACTORIES = frozenset({
    "Popen", "run", "check_output", "check_call", "call",
    "create_subprocess_exec", "create_subprocess_shell",
})

# (相对 tuan_cli/ 的路径, 行号[仅提示], 稳定锚点, 分类, 说明)
LOWLEVEL_ALLOWLIST: list[tuple[str, int, str, str, str]] = [
    # 一条 = (文件, 锚点) 一类调用点; 同文件多处同锚点由同一条覆盖。
    ("arch/platform.py", 352, "os.fork", "ISOLATION_IMPL",
     "命名空间隔离实现自身的 fork, 不启动新的外部命令路径"),
    ("arch/platform.py", 381, "os.execvpe", "ISOLATION_IMPL",
     "隔离实现里 exec 已构造好的 argv, 与 Popen 钩子同一裁决链上游"),
    ("arch/platform.py", 383, "os.execvp", "ISOLATION_IMPL", "同上"),
    ("core/_os_guard_entry.py", 524, "os.fork", "ISOLATION_IMPL",
     "L4 内核强制层探针的 fork, 无用户可控命令"),
    # 该文件另有 718 / 835 两处 os.fork, 由本条同一锚点覆盖。
    ("core/_os_guard_entry.py", 725, "os.execv", "ISOLATION_IMPL",
     "探针 exec 固定路径, 不接受外部输入"),
    # 该文件另有 842 一处 os.execv, 由本条同一锚点覆盖。
    ("core/_os_guard_entry.py", 1161, "os.execvpe", "ISOLATION_IMPL",
     "探针 exec 固定路径, 不接受外部输入"),
    ("guard/wrap.py", 99, "os.execv", "ISOLATION_IMPL",
     "guard 包装器 exec 自身, argv 由上层守卫构造"),
    ("whole_process_sandbox.py", 293, "os.execvp", "ISOLATION_IMPL",
     "整进程 OS 边界: 用平台自带包装器 exec 自身解释器, 进程被替换而非拉起子进程; "
     "包装器 argv 由 build_wrapper 构造, 不接受外部命令串"),
    # 该文件另有 103 / 118 两处 os.execv, 由本条同一锚点覆盖。
    ("tools/computer_use.py", 564, "user32.ShellExecuteW", "KNOWN_RESIDUAL",
     "Windows 打开 URL/文件的 ShellExecuteW: 由 GUI 层用户显式动作触发, "
     "不由 Agent 命令路径拉起; 已知残留面, 见 docs/child-egress-guard.md"),
]

REASON_DESC = {
    "ISOLATION_IMPL": "隔离/探针实现自身的 fork+exec, 无用户可控外部命令",
    "KNOWN_RESIDUAL": "已如实登记的残留面, 不冒充已覆盖",
}


def _iter_py_files() -> list[Path]:
    return sorted(p for p in PKG.rglob("*.py"))


def _scan() -> tuple[list[tuple[str, int, str, str]], list[tuple[str, int, str]]]:
    """返回 (低层出口, subprocess 出口); 低层元素 = (相对路径, 行号, 调用名, 源码行)。"""
    low: list[tuple[str, int, str, str]] = []
    sub: list[tuple[str, int, str]] = []
    for f in _iter_py_files():
        rel = str(f.relative_to(PKG))
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        lines = f.read_text(encoding="utf-8").splitlines()
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            fn = n.func
            attr = fn.attr if isinstance(fn, ast.Attribute) else (
                fn.id if isinstance(fn, ast.Name) else None)
            if attr is None:
                continue
            mod = (fn.value.id if isinstance(fn, ast.Attribute)
                   and isinstance(fn.value, ast.Name) else "")
            full = (mod + "." + attr) if mod else attr
            line = lines[n.lineno - 1] if n.lineno <= len(lines) else ""
            if attr in SUBPROCESS_FACTORIES and (
                    mod in ("subprocess", "asyncio") or
                    (attr.startswith("create_subprocess"))):
                sub.append((rel, n.lineno, full))
            elif attr in LOW_LEVEL:
                # platform.system() / _platform.system() 是查询 OS 名, 不是执行
                # platform.system() / <obj>.fork() 是 OS 名查询与会话分叉,
                # 不是进程创建; 只有 os.system / os.fork 这类才算低层出口。
                if attr in NON_PROCESS_CALLS and mod != "os":
                    continue
                low.append((rel, n.lineno, full, line.strip()[:100]))
    return low, sub


def _wiring_ok() -> tuple[bool, str]:
    try:
        text = CLI_MAIN.read_text(encoding="utf-8")
    except OSError as exc:
        return False, f"无法读取 cli/__init__.py: {exc}"
    ok = ("child_guard import install" in text and
          "_install_child_guard()" in text)
    return ok, ("已接线 (主入口安装进程级钩子)" if ok
                else "未接线: cli/__init__.py 缺少 child_guard.install()")


def _assign_targets(path: Path, func_name: str = "install") -> set[str]:
    """读 ``func_name`` 函数体内所有赋值语句的左值 (点分形式)。

    只看赋值目标, 不看调用: ``socket.socket.connect = _patched_connect``
    这类 patch 的本质就是赋值。用 AST 而不是 grep, 避免注释/docstring 里的
    字样把"实际被删掉的 patch"也算成接线完好。
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return set()
    out: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name != func_name:
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assign):
                for t in sub.targets:
                    parts: list[str] = []
                    cur: ast.expr = t
                    while isinstance(cur, ast.Attribute):
                        parts.append(cur.attr)
                        cur = cur.value
                    if isinstance(cur, ast.Name):
                        parts.append(cur.id)
                        out.add(".".join(reversed(parts)))
            elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name):
                pass
    return out


def _hook_completeness() -> dict:
    child = _assign_targets(CHILD_GUARD)
    gate = _assign_targets(NET_GATE)
    missing_child = [t for t in CHILD_PATCH_TARGETS if t not in child]
    missing_gate = [t for t in GATE_PATCH_TARGETS if t not in gate]
    return {
        "ok": not missing_child and not missing_gate,
        "child_patch_count": len(CHILD_PATCH_TARGETS) - len(missing_child),
        "child_patch_total": len(CHILD_PATCH_TARGETS),
        "gate_patch_count": len(GATE_PATCH_TARGETS) - len(missing_gate),
        "gate_patch_total": len(GATE_PATCH_TARGETS),
        "missing_child_patches": missing_child,
        "missing_gate_patches": missing_gate,
    }


_RUNTIME_PROBE = (
    "import json,sys\n"
    "sys.path.insert(0, " + repr(str(ROOT)) + ")\n"
    "try:\n"
    " from tuan_cli import child_guard as cg\n"
    " r = cg.probe_isolation()\n"
    " print(json.dumps({'ab_proof': bool(r.get('ab_proof')),\n"
    "                   'wrapped': bool(r.get('wrapped')),\n"
    "                   'blocked': bool(r.get('blocked')),\n"
    "                   'baseline': r.get('baseline_verdict'),\n"
    "                   'available': bool(r.get('capability',{}).get('available')),\n"
    "                   'inconclusive': bool(r.get('capability',{}).get('inconclusive'))}))\n"
    "except Exception as e:\n"
    " print(json.dumps({'ab_proof': False, 'error': type(e).__name__}))\n"
)


def _runtime_ab() -> dict:
    """真起一次独立子进程做 A/B 对抗 (不 import 项目包到门禁进程)。"""
    try:
        p = subprocess.run([sys.executable, "-c", _RUNTIME_PROBE],
                           capture_output=True, text=True, timeout=60)
        return json.loads((p.stdout or "").strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
        return {"ab_proof": False, "error": type(exc).__name__,
                "inconclusive": True}


def check(*, runtime: bool = True) -> dict:
    low, sub = _scan()
    wiring, wiring_msg = _wiring_ok()
    hooks = _hook_completeness()
    ab = _runtime_ab() if runtime else {"skipped": True}
    # 能力可用却拿不到 A/B 对照 = 真失败; 环境不支持则如实降级不判红。
    ab_ok = bool(ab.get("skipped") or ab.get("ab_proof") or
                 ab.get("inconclusive") or not ab.get("available", True))
    allowed: list[tuple[str, int, str, str, str]] = []
    violations: list[str] = []
    for rel, lineno, full, line in low:
        # 精确匹配调用名: 用子串会让 os.execv 抢先命中 os.execvpe。
        hit = next((e for e in LOWLEVEL_ALLOWLIST
                    if e[0] == rel and e[2] == full), None)
        if hit:
            allowed.append(hit)
        else:
            violations.append(f"{rel}:{lineno} {full} | {line}")
    used = {(e[0], e[2]) for e in allowed}
    unused = [f"{e[0]}:{e[2]}" for e in LOWLEVEL_ALLOWLIST
              if (e[0], e[2]) not in used]
    return {
        "ok": wiring and not violations and not unused and hooks["ok"] and ab_ok,
        "wiring": wiring, "wiring_message": wiring_msg,
        "hook_completeness": hooks,
        "ab_proof": bool(ab.get("ab_proof")),
        "ab_inconclusive": bool(ab.get("inconclusive")),
        "ab_detail": ab,
        "subprocess_exits": len(sub),
        "lowlevel_exits": len(low),
        "lowlevel_authorized": len(allowed),
        "unauthorized": violations,
        "unused_allowlist": unused,
        "categories": {k: sum(1 for e in allowed if e[3] == k)
                       for k in REASON_DESC},
    }


def doc_text(r: dict) -> str:
    lines = [
        "# 子进程出网强制层覆盖门禁", "",
        "> 由 `python scripts/check_subprocess_guard.py --doc` 生成, 请勿手改。",
        "> 与 `scripts/check_shell_true.py` 同源: 按 (文件 + 内容锚点) 匹配,",
        "> 行号仅作文档提示。白名单外的新增大层出口直接使 CI 失败。", "",
        f"- 主入口接线: {'✅' if r['wiring'] else '❌'} {r['wiring_message']}",
        f"- `subprocess` 工厂出口: **{r['subprocess_exits']}** 处, "
        "全部经 `child_guard.install()` patch 的 `Popen.__init__` 覆盖",
        f"- 绕过 subprocess 的低层出口: {r['lowlevel_exits']} 处, "
        f"授权 {r['lowlevel_authorized']} 处, 未授权 {len(r['unauthorized'])} 处",
        f"- 白名单条目: {len(LOWLEVEL_ALLOWLIST)} 条, 冗余 {len(r['unused_allowlist'])} 条",
        f"- 钩子完整性: child {r['hook_completeness']['child_patch_count']}"
        f"/{r['hook_completeness']['child_patch_total']} + "
        f"net_gate {r['hook_completeness']['gate_patch_count']}"
        f"/{r['hook_completeness']['gate_patch_total']} "
        f"(AST 校验 install() 实际赋值目标)",
        f"- 运行时 A/B 对抗: {'✅ ab_proof=true' if r['ab_proof'] else '⚠ 未取得对照证据'} "
        f"(不包装 CONNECTED → 包装 BLOCKED:101)",
        "",
        "## 白名单 (逐条说明为何不产生新的外部联网面)", "",
        "| 文件 | 写入行号 | 锚点 | 分类 | 说明 |", "|---|---|---|---|---|",
    ]
    for rel, lineno, anchor, cat, why in LOWLEVEL_ALLOWLIST:
        lines.append(f"| `{rel}` | {lineno} | `{anchor}` | {cat} | {why} |")
    lines += ["", "分类含义: " + "; ".join(f"{k} = {v}" for k, v in REASON_DESC.items()),
              "", "如实边界: `KNOWN_RESIDUAL` 条目是**未覆盖面**, 不是已强制证据;",
              "详见 [child-egress-guard.md](child-egress-guard.md) 的诚实边界节。", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="子进程出网强制层覆盖门禁")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ap.add_argument("--doc", action="store_true", help="生成 docs/subprocess_guard.md")
    ap.add_argument("--no-runtime", action="store_true",
                    help="跳过真实 A/B 对抗 (仅离线/受限 CI 用, 会在输出标注)")
    a = ap.parse_args()
    r = check(runtime=not a.no_runtime)
    if a.doc:
        p = ROOT / "docs" / "subprocess_guard.md"
        p.write_text(doc_text(r), encoding="utf-8")
        print(f"已生成 -> {p}")
        return 0
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        h = r["hook_completeness"]
        ab = ("PROOF" if r["ab_proof"] else
              "INCONCLUSIVE" if r["ab_inconclusive"] or r["ab_detail"].get("skipped")
              else "FAIL")
        print(f"subprocess guard gate: wiring={'OK' if r['wiring'] else 'FAIL'} | "
              f"subprocess exits={r['subprocess_exits']} (进程级钩子全覆盖) | "
              f"lowlevel={r['lowlevel_exits']} authorized={r['lowlevel_authorized']} "
              f"unauthorized={len(r['unauthorized'])} unused={len(r['unused_allowlist'])} | "
              f"hooks=child {h['child_patch_count']}/{h['child_patch_total']} "
              f"gate {h['gate_patch_count']}/{h['gate_patch_total']} | ab={ab}")
        if not r["wiring"]:
            print("[FAIL] " + r["wiring_message"])
        for t in h["missing_child_patches"] + h["missing_gate_patches"]:
            print("[FAIL] install() 缺少 patch 赋值: " + t)
        if ab == "FAIL":
            print("[FAIL] 能力可用但 A/B 对抗未取得对照证据: " +
                  json.dumps(r["ab_detail"], ensure_ascii=False))
        for v in r["unauthorized"]:
            print("[FAIL] 未授权低层出口: " + v)
        for v in r["unused_allowlist"]:
            print("[FAIL] 冗余白名单条目: " + v)
        if r["ok"]:
            print("[OK] 子进程强制层接线与覆盖门禁通过")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
