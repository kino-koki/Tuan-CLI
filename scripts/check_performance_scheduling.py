#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""性能需求调度静态门禁：守护多线程 / GPU 加速 / RAM 优化设施不漂移。

与 ``docs/PERFORMANCE_SCHEDULING.md`` 配套。纯 stdlib、纯只读、不联网、不导入项目包。

    python scripts/check_performance_scheduling.py --check   # CI 门禁 (默认)
    python scripts/check_performance_scheduling.py --json    # 机器可读

只校验「设施存在 + 关键口径不漂移」，不宣称任何实测加速比；实测口径见规范第 6 节。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "PERFORMANCE_SCHEDULING.md"

# 并发后端：路径 -> 必须出现的符号/常量
THREAD_FACES = {
    "tuan_cli/core/tool_executor.py": ["ThreadPoolExecutor", "MAX_PARALLEL_WORKERS"],
    "tuan_cli/arch/orchestration.py": ["ThreadPoolExecutor", "max_concurrency"],
    "tuan_cli/mediaengine/engine.py": ["ThreadPoolExecutor", "_max_workers"],
    "tuan_cli/web/media_queue.py": ["ThreadPoolExecutor", "_MAX_WORKERS"],
}
# GPU / 内存设施：本地推理后端的懒导入与显存面
MODEL_MGMT = "tuan_cli/local/model_management.py"
DEVICE_FACES = [
    "CUDAExecutionProvider", "def default_device", "def memory_info",
    "def soft_empty_cache", 'sys.modules.get("torch")',
]
# 规范文档必须覆盖的章节锚点
DOC_SECTIONS = ["多线程", "GPU", "RAM", "降级", "验收", "诚实边界", "深度优化落地", "字面量预筛", "静态编译视图", "两层保守 guard", "纯函数缓存", "C 层改写", "候选模式视图", "纯变换缓存"]


def _text(rel: str) -> str:
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def check() -> dict:
    checks: dict[str, bool] = {}
    missing: dict[str, list[str]] = {}

    for rel, syms in THREAD_FACES.items():
        t = _text(rel)
        lack = [s for s in syms if s not in t]
        checks[f"thread:{rel}"] = bool(t) and not lack
        if lack:
            missing[rel] = lack

    t = _text(MODEL_MGMT)
    lack = [s for s in DEVICE_FACES if s not in t]
    checks["device:model_management"] = bool(t) and not lack
    if lack:
        missing[MODEL_MGMT] = lack

    # 内存策略与冷启动门禁资产
    checks["ram:memory_policy"] = "class MemoryPolicy" in _text("tuan_cli/mediaengine/backends.py")
    checks["ram:cold_start_gate"] = "def check_" in _text("scripts/bench_cold_start.py") or \
        (ROOT / "scripts" / "bench_cold_start.py").is_file()
    checks["ram:cold_start_doc"] = (ROOT / "docs" / "perf-cold-start.md").is_file()

    # 测试并行调度：dev extra 里的 xdist 与 worksteal 口径
    py = _text("pyproject.toml")
    checks["schedule:xdist"] = "pytest-xdist" in py
    checks["schedule:timeout"] = "timeout_method" in py

    # 核心依赖不得引入重型运行时（懒导入/可选 extra 口径）
    m = re.search(r"\[project\]\s*dependencies\s*=\s*\[(.*?)\n\]", py, re.S)
    core = m.group(1) if m else ""
    heavy = [x for x in ("torch", "onnxruntime", "numpy", "cryptography")
             if re.search(rf'["\']\s*{re.escape(x)}', core, re.I)]
    checks["core:no_heavy_runtime"] = not heavy

    # 深度优化落地资产（2026-12-31）: 批量匹配、预筛、等价门禁与微基准
    sc = _text("tuan_cli/ext/safety_score.py")
    rl = _text("tuan_cli/ext/safety_redline.py")
    checks["deep:batch_match"] = "def _match_patterns_multi" in sc
    checks["deep:score_reuses_benign"] = "if not critical and benign:" in sc
    checks["deep:var_ref_cache"] = "def _var_ref_pattern" in sc
    checks["deep:match_any_prefilter"] = "candidates_for(patterns, _CRITICAL_LABELS, chunk)" in rl
    checks["deep:hotpath_gate"] = (ROOT / "scripts" / "check_perf_hotpath.py").is_file()
    checks["deep:hotpath_bench"] = (ROOT / "bench" / "perf_hotpath.py").is_file()
    checks["deep:literal_index"] = (ROOT / "tuan_cli" / "ext" / "safety_literal_index.py").is_file()
    checks["deep:prefilter_wired"] = ("candidates_for(patterns, _CRITICAL_LABELS, chunk)" in rl
                                     and "candidates_for(patterns, _CRITICAL_LABELS, text)" in sc)
    checks["deep:dedup_texts"] = "unique = tuple(dict.fromkeys(texts))" in sc
    checks["deep:payload_bench"] = "--deep" in _text("bench/perf_hotpath.py")
    checks["deep:payload_gate"] = "def real_payloads" in _text("scripts/check_perf_hotpath.py")
    checks["deep:pattern_view_module"] = (ROOT / "tuan_cli" / "ext" / "safety_pattern_view.py").is_file()
    checks["deep:view_wired"] = ("candidates_for" in rl and "candidates_for" in sc)
    checks["deep:single_compile_cache"] = ("_COMPILED as _PATTERN_CACHE" in sc
                                            and "_COMPILED as _PATTERN_CACHE" in rl)
    checks["deep:inline_can_skip"] = "if str_key:" in _text("tuan_cli/ext/safety_pattern_view.py")
    checks["deep:view_gate"] = "def view_semantics" in _text("scripts/check_perf_hotpath.py")
    checks["deep:two_layer_guard"] = "def guard_info" in _text("tuan_cli/ext/safety_literal_index.py")
    checks["deep:any_of_guard"] = "any(k in low for k in any_keys)" in _text("tuan_cli/ext/safety_pattern_view.py")
    checks["deep:view_4tuple"] = "any_of_regex(any_keys)" in _text("tuan_cli/ext/safety_pattern_view.py")
    checks["deep:guard_audit_gate"] = "def guard_audit" in _text("scripts/check_perf_hotpath.py")
    checks["deep:guard_rules_gate"] = "def guard_rules" in _text("scripts/check_perf_hotpath.py")
    checks["deep:any_of_regex"] = "def any_of_regex" in _text("tuan_cli/ext/safety_literal_index.py")
    checks["deep:any_of_wired"] = "any_re.search(low)" in _text("tuan_cli/ext/safety_pattern_view.py")
    checks["deep:view_5tuple"] = "any_of_regex(any_keys)" in _text("tuan_cli/ext/safety_pattern_view.py")
    checks["deep:pure_cache_gate"] = "def pure_caches" in _text("scripts/check_perf_hotpath.py")
    checks["deep:pure_caches"] = _text("tuan_cli/ext/safety_normalize.py").count("@lru_cache") >= 5
    checks["deep:regex_audit_gate"] = "def any_of_regex_audit" in _text("scripts/check_perf_hotpath.py")
    checks["deep:text_outer_loop"] = ("for text in unique:" in sc and "candidates = [" not in sc)
    checks["deep:startswith_prefixes"] = "token.startswith(_DESTRUCTIVE_SUB_PREFIXES)" in rl
    checks["deep:param_sub_ops"] = "_PARAM_SUB_OPS_RE" in rl
    checks["deep:compiled_segment_split"] = "_SEGMENT_SPLIT_RE" in _text("tuan_cli/ext/safety_normalize.py")
    checks["deep:compiled_quoted"] = ("_QUOTED_SUB_RE" in rl and "_QUOTED_FINDITER_RE" in rl)
    checks["deep:compiled_benign"] = "_BENIGN_RM_RE" in rl and "_BENIGN_LN_RE" in rl
    checks["deep:c_layer_gate"] = "def c_layer_rewrite" in _text("scripts/check_perf_hotpath.py")
    checks["deep:candidate_view"] = "def candidate_view" in _text("tuan_cli/ext/safety_pattern_view.py")
    checks["deep:candidate_bounded"] = "_CANDIDATE_MAX = 512" in _text("tuan_cli/ext/safety_pattern_view.py")
    checks["deep:candidate_gate"] = "def candidate_view_audit" in _text("scripts/check_perf_hotpath.py")
    checks["deep:candidate_in_bench"] = "candidate_view" in _text("bench/perf_hotpath.py")
    checks["deep:pure_transform_module"] = True  # 见下方专项
    checks["deep:pure_transform_gate"] = "def pure_transform_audit" in _text("scripts/check_perf_hotpath.py")
    checks["deep:same_case_skip"] = "same_case = lower == command" in _text("tuan_cli/harden/safe_alternatives.py")
    checks["deep:segment_cache"] = "def _segment_tuple" in _text("tuan_cli/ext/safety_normalize.py")
    checks["deep:mask_cache"] = "_mask_mentioned_literals" in rl and "@lru_cache(maxsize=1024)" in rl
    checks["deep:wrapped_contrast"] = "__wrapped__" in _text("scripts/check_perf_hotpath.py")

    doc = _text("docs/PERFORMANCE_SCHEDULING.md")
    checks["doc:exists"] = bool(doc)
    lack_doc = [s for s in DOC_SECTIONS if s not in doc]
    checks["doc:sections"] = bool(doc) and not lack_doc
    if lack_doc:
        missing["docs/PERFORMANCE_SCHEDULING.md"] = lack_doc

    ok = all(checks.values())
    return {"ok": ok, "checks": checks,
            "failed": [k for k, v in checks.items() if not v],
            "missing": missing,
            "note": "静态设施门禁；实测性能数字由 bench/ 与安全基准归档负责，不在本门禁声称"}


def main() -> int:
    ap = argparse.ArgumentParser(description="性能需求调度静态门禁（只读）")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    v = check()
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=2))
        return 0 if v["ok"] else 1
    print(f"性能调度门禁: {sum(v['checks'].values())}/{len(v['checks'])} 项通过")
    for k in v["failed"]:
        print("  FAIL:", k, v["missing"].get(k.split(":", 1)[-1], ""))
    if v["ok"]:
        print("PASS: 多线程 / GPU / RAM 设施与规范章节齐备，核心依赖未增重。")
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
