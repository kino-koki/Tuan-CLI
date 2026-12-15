#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「异常即放行」全局扫描门禁。

回应 0.5.5 review：「把这次 fail-closed 当模板，全局扫一遍
``except: ... return allow`` 这类路径 —— 这类洞通常不止两处」。

做法:
  * AST 全量扫 tuan_cli/ 的 except 处理器, 找出**返回放行方向**的
    ``return`` (False / None / 0 / [] / {} / '' / 'allow' / 'safe' / 'none' /
    'benign' / 'pass' / 'ok' / 空容器)。
  * 安全判据模块清单 JUDGEMENT_FILES 内的命中一律需要解释:
    要么处理体带 fail-closed 标记 (拒绝/DENY/保守/按红线/按危险), 要么在
    EXEMPTIONS 里逐条登记理由 (设计内降级, 上层另有兜底)。
  * 其余模块只登记到清单, 不判红 —— 避免 533 处噪声淹没真问题。
  * ``--check``: 无未解释命中 exit 0, 否则 exit 1 (可进 CI)。
  * ``--emit``: 写 scripts/failopen_inventory.txt 供独立 review。

纯 stdlib。用法:
    python scripts/scan_failopen.py
    python scripts/scan_failopen.py --check --emit
"""
from __future__ import annotations

import ast
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tuan_cli"
INVENTORY = ROOT / "scripts" / "failopen_inventory.txt"

# 安全判据 / 审计链模块: 这些文件里的「异常 → 放行」需要逐条解释
JUDGEMENT_FILES = {
    "core/tool_executor.py", "core/security_learner.py", "core/command_guard.py",
    "core/security_policy.py", "core/path_safety.py", "core/security_alert.py",
    "core/security_classifier.py", "core/sandbox_provider.py", "core/sandbox.py",
    "ext/security_gate.py", "ext/safety_engine.py", "ext/safety_redline.py",
    "ext/safety_score.py", "ext/safety_normalize.py", "ext/security_policy.py",
    "ext/sandbox.py", "tools/permissions.py", "tools/permission_fusion.py",
    "ecs/planes.py", "ecs/engine.py", "ecs/enforce.py", "ecs/strongbox.py", "ecs/semantic_judge.py",
    "ecs/learner_adversarial.py", "ecs/box_bench.py",
    "effects/parse.py", "effects/policy.py", "effects/fusion.py",
    "sandbox/egress_allowlist.py", "sandbox/filters.py", "sandbox/manager.py",
    "sandbox/backends.py", "sandbox/isolation.py",
    "guard/policy.py", "harden/audit_export.py",
    "tools/mcp/security.py", "tools/mcp/sandbox.py",
}

# 处理体里出现这些词, 视为已按 fail-closed 处置
FC_MARKERS = ("fail_closed", "fail-closed", "保守拒绝", "安全降级拒绝", "按红线",
              "按危险", "DENY", "拒绝", "deny", "拦截", "不可用", "阻断")

ALLOW_LITERALS = {"false", "none", "0", "0.0", "[]", "{}", "()", "''", '""'}
ALLOW_NAMES = {"allow", "safe", "none", "benign", "pass", "ok", "permit", "low"}

# 设计内降级豁免 (逐条登记理由, 不是静默跳过)
EXEMPTIONS: dict[tuple[str, str], str] = {
    # ---- 解析/配置加载失败: 上层另有兜底, 不产生「判据通过」 ----
    ("core/tool_executor.py", "_parse_args"): "解析失败返回空 dict, 上层无参数可扫而非放行命令",
    ("core/tool_executor.py", "_sandbox_gate_check"): "返回 None 表示本层无裁决, 主闸门仍在",
    ("core/tool_executor.py", "_rate_overrides"): "读不到覆盖表则用默认速率, 不涉及判据放宽",
    ("core/tool_executor.py", "_auto_checkpoint"): "检查点失败不影响已通过的判据结果",
    ("core/security_learner.py", "_load_state"): "权重加载失败回退冷启动(静态规则权重), 已 warning 留痕",
    ("core/security_policy.py", "_pattern_matches"): "单条正则编译失败跳过该 pattern, 规则集其余判据继续",
    ("core/security_policy.py", "load_rules_from_yaml"): "YAML 解析失败返回 0 条规则并 log.error, 上层按「无规则」处理",
    ("ext/safety_normalize.py", "_expand_param_ops"): "参数展开失败返回 None 跳过该段, 上层 opaque 标记兜底",
    ("ext/safety_normalize.py", "_eval_one"): "参数展开失败返回 None 跳过该段, 上层 opaque 标记兜底",
    ("ext/safety_normalize.py", "_bounded_glob"): "失败返回空列表, 不引入新放行路径",
    ("ext/safety_redline.py", "_hex_to_text"): "解码失败返回 None, 上层保留原文继续完整扫描",
    ("ext/security_policy.py", "check_monthly_update"): "返回 0 条规则, 上层按「无规则」处理并留痕",
    ("effects/parse.py", "_tokenize"): "失败返回 None, 上层置 opaque=True 并升级判定",
    ("effects/parse.py", "_resolve"): "失败保留原词, 上层接着解析, 不放松后果清单",
    ("core/path_safety.py", "safe_join"): "异常返回 None, 调用方按「路径不可用」拒绝",
    # ---- False/None 本身就是拒绝方向或「未生效」, 不是放行 ----
    ("core/security_alert.py", "_run_with_timeout"): "返回 False 表示告警未发出, 非放行",
    ("core/security_alert.py", "read_recent"): "读不到历史返回空列表, 不改裁决",
    ("core/security_bus.py", "off"): "返回 False 表示未注销, 非放行",
    ("core/security_classifier.py", "learn"): "返回 False 表示学习未生效, 非放行",
    ("core/security_policy.py", "_pattern_matches_b"): "保留位",
    ("ecs/planes.py", "verify"): "畸形令牌/异常 -> False, 令牌无效是拒绝方向",
    ("harden/audit_export.py", "_push"): "推送失败返回 False 并 log.warning 留痕, 非放行",
    ("effects/policy.py", "_within"): "commonpath 跨盘 ValueError -> False 表示不在 root 内, 拒绝方向",
    ("ext/safety_score.py", "handle"): "返回 ok=False 的 JSON-RPC 错误响应, 非放行",
    ("ext/safety_redline.py", "_label_suppressed"): "异常返回 False = 不抑制该 label(更严), 拒绝方向",
    ("guard/policy.py", "_plain_target"): "realpath 异常 -> False 表示不算工作区内, 拒绝方向",
    ("guard/policy.py", "_recoverable_local_cleanup"): "异常/shlex 失败 -> False 表示不出口, 拒绝方向",
    ("sandbox/egress_allowlist.py", "normalize_domain"): "域名规范化异常 -> None, 白名单按不匹配(拒绝)处理",
    ("sandbox/backends.py", "_sh_ok"): "探测异常 -> False 表示后端不可用, 拒绝方向",
    ("sandbox/backends.py", "_bwrap_available"): "探测异常 -> False 表示后端不可用, 拒绝方向",
    ("sandbox/backends.py", "_hardened_available"): "HardenedBwrap 自检异常 -> False 表示后端不可用, 拒绝方向",
    ("sandbox/backends.py", "_microvm_available"): "MicroVM 档位探测异常 -> False 表示不可用, 拒绝方向",
    ("sandbox/manager.py", "_strongbox_enabled"): "opt-in 开关读不到按未开启(显式默认行为不变); 启用后 _execute_strongbox 核心护栏双缺即 terminal_refusal, 不降级裸跑",
    ("sandbox/backends.py", "_jobobject_available"): "探测异常 -> False 表示后端不可用, 拒绝方向",
    ("sandbox/backends.py", "_token_acl_available"): "探测异常 -> False 表示后端不可用, 拒绝方向",
    ("sandbox/filters.py", "_all_benign"): "异常 -> False 表示「非全良性」, 拒绝方向",
    ("sandbox/filters.py", "_scan_embedded_secrets"): "扫描器异常 -> None 表示无补充裁决, 既有判据继续",
    ("tools/mcp/sandbox.py", "_docker_available"): "探测异常 -> False 表示后端不可用, 拒绝方向",
}



def _allowish(node: ast.AST) -> bool:
    txt = ast.unparse(node).strip().lower()
    if txt in ALLOW_LITERALS or txt in ALLOW_NAMES:
        return True
    if isinstance(node, ast.Constant):
        return (node.value is False or node.value is None or node.value == 0
                or node.value == "" or (isinstance(node.value, str)
                                        and node.value.lower() in ALLOW_NAMES))
    if isinstance(node, (ast.List, ast.Dict, ast.Tuple)):
        return not (getattr(node, "elts", None) or getattr(node, "keys", None))
    return False


def _handler_text(handler: ast.ExceptHandler, src: list[str]) -> str:
    end = handler.end_lineno or handler.lineno
    return "\n".join(src[handler.lineno - 1:end])


def scan() -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for path in sorted(TARGET.rglob("*.py")):
        rel = path.relative_to(TARGET).as_posix()
        if "__pycache__" in rel:
            continue
        try:
            src = path.read_text(encoding="utf-8").splitlines()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse("\n".join(src))
        except (OSError, SyntaxError, UnicodeError):
            continue
        for fn in (n for n in ast.walk(tree)
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            for eh in (n for n in ast.walk(fn) if isinstance(n, ast.ExceptHandler)):
                body = _handler_text(eh, src)
                for st in ast.walk(eh):
                    if isinstance(st, ast.Return) and st.value is not None and _allowish(st.value):
                        judged = rel in JUDGEMENT_FILES
                        explained = (any(m in body for m in FC_MARKERS)
                                     or (rel, fn.name) in EXEMPTIONS)
                        out.append({"file": rel, "fn": fn.name, "line": eh.lineno,
                                    "ret": ast.unparse(st.value)[:60],
                                    "judged": judged, "explained": explained,
                                    "reason": EXEMPTIONS.get((rel, fn.name), "")})
    return out


def main(argv: list[str]) -> int:
    rows = scan()
    hits = [r for r in rows if r["judged"] and not r["explained"]]
    if "--emit" in argv:
        lines = ["# 异常即放行 全局清单 (scan_failopen.py)",
                 "# judged=安全判据模块  explained=已 fail-closed 或登记豁免", "",
                 "%-52s %-28s %6s %-8s %s" % ("file", "fn", "line", "judged", "explained/ret")]
        for r in rows:
            lines.append("%-52s %-28s %6s %-8s %-10s %s" %
                         (r["file"], r["fn"], r["line"], r["judged"],
                          "YES" if r["explained"] else "NO", r["ret"]))
        lines += ["", "TOTAL %d | 判据模块 %d | 未解释命中 %d" %
                  (len(rows), sum(1 for r in rows if r["judged"]), len(hits))]
        INVENTORY.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("inventory ->", INVENTORY.relative_to(ROOT))
    print("全局异常返回放行方向: %d | 安全判据模块: %d | 未解释命中: %d" %
          (len(rows), sum(1 for r in rows if r["judged"]), len(hits)))
    for r in hits:
        print("  UNRESOLVED %s:%s %s() -> %s" %
              (r["file"], r["line"], r["fn"], r["ret"]))
    if "--check" in argv and hits:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
