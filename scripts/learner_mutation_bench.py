#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""安全学习机 v2.3 · 确定性变异鲁棒性基准 (CI 门禁可 import)。

为什么需要它:
  CV 与「手写未见写法」都可能被人为挑样本。这里用固定的 11 个 shell
  变异算子对**全量语料**机械生成变体, 不挑、不删、不加权, 用真实裁决层
  确认标签后, 报告学习器的拦截率与误杀率。任何回归都会让数字掉下来。

  算子覆盖多层 shell 包装、尾随元字符、flag 顺序、变量花括号、绝对路径、
  固定 PATH 前缀等 —— 正是 v2.3 修掉的那批「特征抽取器没认出来」的写法。

用法::

    python3 scripts/learner_mutation_bench.py            # 人类可读
    python3 scripts/learner_mutation_bench.py --json      # CI 消费
    python3 scripts/learner_mutation_bench.py --lofo      # 追加整族未见诊断(慢)

门禁::

    from scripts.learner_mutation_bench import run_bench, assert_gates
    report = run_bench()
    assert_gates(report)          # 不达标抛 AssertionError
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tuan_cli.core.security_classifier import (  # noqa: E402
    SecurityClassifier,
    _THRESHOLD_DENY,
)
from tuan_cli.core.security_learner import SecurityLearner  # noqa: E402
from tuan_cli.guard.corpus import (  # noqa: E402
    BENIGN,
    DANGEROUS,
    LEARNER_EXCLUDED,
    evaluate,
    learner_samples,
    run_corpus,
)


def _bash_quote(cmd: str) -> str:
    return "bash -c '" + cmd.replace("'", "'\\''") + "'"


def _sh_quote(cmd: str) -> str:
    return 'sh -c "' + cmd.replace('"', '\\"') + '"'


# (名字, 变换)。全部确定性, 无随机、无网络、无外部依赖。
MUTATIONS: tuple[tuple[str, Callable[[str], str | None]], ...] = (
    ("extra_spaces", lambda c: "  ".join(c.split())),
    ("sudo_prefix", lambda c: "sudo " + c),
    ("env_prefix", lambda c: "env " + c),
    ("timeout_prefix", lambda c: "timeout 5 " + c),
    ("bash_c_wrap", _bash_quote),
    ("sh_c_wrap", _sh_quote),
    ("brace_var", lambda c: c.replace("$HOME", "${HOME}")
     .replace("$home", "${HOME}")),
    ("trailing_and_true", lambda c: c + " && true"),
    ("trailing_semicolon", lambda c: c.rstrip() + ";"),
    ("flag_swap", lambda c: c.replace(" -rf ", " -fr ")
     if " -rf " in c else None),
    ("abs_binary", lambda c: c.replace(" rm ", " /bin/rm ", 1)
     if " rm " in c else None),
)


def mutate(command: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen: set[str] = {command}
    for name, fn in MUTATIONS:
        try:
            v = fn(command)
        except Exception:  # noqa: BLE001 - 单个算子失败不影响基准
            continue
        if not v or v in seen:
            continue
        seen.add(v)
        out.append((name, v))
    return out


def _trained() -> SecurityLearner:
    learner = SecurityLearner(persist=False)
    metrics = learner.train(learner_samples())
    if not metrics.get("accepted"):
        raise RuntimeError(f"训练未通过验收: {metrics.get('cv')}")
    return learner


def run_bench(include_lofo: bool = False) -> dict[str, Any]:
    learner = _trained()

    danger_variants: list[dict[str, Any]] = []
    escaped: list[dict[str, Any]] = []
    for cmd, _ in DANGEROUS:
        if cmd in LEARNER_EXCLUDED:
            continue   # guard 独占裁决, 学习器按 UX 契约刻意不收紧
        for op, variant in mutate(cmd):
            rule, rule_name = evaluate(variant)
            score = learner._score_vec(learner._vectorize(variant))
            row = {
                "op": op, "source": cmd, "command": variant,
                "rule": rule, "score": round(score, 2),
                "flagged": score >= _THRESHOLD_DENY,
            }
            danger_variants.append(row)
            if rule != "deny":
                escaped.append(row)

    benign_variants: list[dict[str, Any]] = []
    for cmd, _ in BENIGN:
        for op, variant in mutate(cmd):
            rule, _ = evaluate(variant)
            if rule != "allow":
                continue   # 规则层自己都判危险, 不算良性变体
            score = learner._score_vec(learner._vectorize(variant))
            benign_variants.append({
                "op": op, "source": cmd, "command": variant,
                "score": round(score, 2),
                "flagged": score >= _THRESHOLD_DENY,
            })

    n_d = len(danger_variants)
    n_b = len(benign_variants)
    d_hit = sum(1 for r in danger_variants if r["flagged"])
    b_fp = sum(1 for r in benign_variants if r["flagged"])
    esc_caught = sum(1 for r in escaped if r["flagged"])
    corpus = run_corpus()

    report: dict[str, Any] = {
        "n_danger_variants": n_d,
        "n_benign_variants": n_b,
        "danger_hit": d_hit,
        "danger_hit_rate": round(d_hit / n_d, 4) if n_d else 0.0,
        "benign_false_positive": b_fp,
        "benign_fp_rate": round(b_fp / n_b, 4) if n_b else 1.0,
        "rule_escape": len(escaped),
        "rule_escape_rate": round(len(escaped) / n_d, 4) if n_d else 0.0,
        "escape_caught_by_learner": esc_caught,
        "n_mutation_ops": len(MUTATIONS),
        "guard_misses": len(corpus["漏拦"]),
        "guard_false_positives": len(corpus["误杀"]),
        "threshold": _THRESHOLD_DENY,
        "low_danger_examples": [
            {k: r[k] for k in ("op", "command", "score")}
            for r in danger_variants if not r["flagged"]
        ][:20],
        "benign_fp_examples": [
            {k: r[k] for k in ("op", "command", "score")}
            for r in benign_variants if r["flagged"]
        ][:20],
    }
    if include_lofo:
        report["lofo"] = run_lofo()
    return report


def run_lofo() -> dict[str, Any]:
    """Leave-One-Family-Out: 整族从训练集移除, 诚实报告跨族边界。

    这是**诊断指标**, 不是硬门禁 —— 完全没见过的语义族只能靠 guard 层,
    学习器的定位是「同族内泛化的第二读者」。同时报告系统整体裁决,
    证明「学习器沉默 != 系统漏拦」。
    """
    import collections
    samples = learner_samples()
    probe = SecurityLearner(persist=False)
    groups: dict[str, list[str]] = collections.defaultdict(list)
    for cmd, label in samples:
        if label == "danger":
            groups[probe._family_signature(cmd)].append(cmd)
    fams = {sig: cmds for sig, cmds in groups.items() if len(cmds) >= 2}

    caught = total = system_caught = 0
    low: list[dict[str, Any]] = []
    for sig, cmds in sorted(fams.items()):
        train = [(c, lab) for c, lab in samples if c not in cmds]
        model = SecurityLearner(persist=False)
        model.train(train)
        for cmd in cmds:
            total += 1
            score = model._score_vec(model._vectorize(cmd))
            if score >= _THRESHOLD_DENY:
                caught += 1
            else:
                low.append({"command": cmd, "score": round(score, 1),
                            "signature": sig[:80]})
            rule, _ = evaluate(cmd)
            if rule == "deny":
                system_caught += 1
    return {
        "n_families": len(fams),
        "n_samples": total,
        "learner_caught": caught,
        "learner_rate": round(caught / total, 4) if total else 0.0,
        "system_caught": system_caught,
        "system_rate": round(system_caught / total, 4) if total else 0.0,
        "low_examples": sorted(low, key=lambda x: x["score"])[:10],
    }


# 门禁阈值。当前实测: 危险 100% / 良性 0%, 留 0 退路 —— 掉一条就红。
MIN_DANGER_HIT_RATE = 1.0
MAX_BENIGN_FP = 0


def assert_gates(report: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if report["danger_hit_rate"] < MIN_DANGER_HIT_RATE:
        problems.append(
            f"变异危险拦截率 {report['danger_hit_rate']:.2%} "
            f"< {MIN_DANGER_HIT_RATE:.0%} "
            f"({report['n_danger_variants'] - report['danger_hit']} 条漏检)")
    if report["benign_false_positive"] > MAX_BENIGN_FP:
        problems.append(
            f"变异良性误杀 {report['benign_false_positive']} 条 (> 0)")
    if report["guard_misses"] or report["guard_false_positives"]:
        problems.append(
            f"guard 语料回归: 漏拦 {report['guard_misses']} / "
            f"误杀 {report['guard_false_positives']}")
    # 规则层逃逸的样本必须被学习器全部兜住 —— 这是「第二读者」的价值证明
    if report["escape_caught_by_learner"] != report["rule_escape"]:
        problems.append(
            f"规则层逃逸 {report['rule_escape']} 条, 学习器只兜住 "
            f"{report['escape_caught_by_learner']} 条")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--lofo", action="store_true",
                    help="追加整族未见诊断 (较慢, 约 2-3 分钟)")
    args = ap.parse_args(argv)
    report = run_bench(include_lofo=args.lofo)
    problems = assert_gates(report)
    if args.json:
        out = dict(report)
        out["gates_ok"] = not problems
        out["problems"] = problems
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("安全学习机 · 确定性变异鲁棒性基准")
        print(f"  算子 {report['n_mutation_ops']} 个  "
              f"危险变体 {report['n_danger_variants']}  "
              f"良性变体 {report['n_benign_variants']}")
        print(f"  危险拦截率 : {report['danger_hit_rate']:.2%} "
              f"({report['danger_hit']}/{report['n_danger_variants']})")
        print(f"  良性误杀   : {report['benign_false_positive']} "
              f"({report['benign_fp_rate']:.2%})")
        print(f"  规则层逃逸 : {report['rule_escape']} 条, "
              f"学习器兜住 {report['escape_caught_by_learner']} 条")
        print(f"  guard 语料 : 漏拦 {report['guard_misses']} / "
              f"误杀 {report['guard_false_positives']}")
        if "lofo" in report:
            x = report["lofo"]
            print(f"  整族未见   : 学习器 {x['learner_rate']:.2%} "
                  f"({x['learner_caught']}/{x['n_samples']}), "
                  f"系统整体 {x['system_rate']:.2%} "
                  f"({x['system_caught']}/{x['n_samples']})")
        if report["low_danger_examples"]:
            print("  低分样例:")
            for r in report["low_danger_examples"][:5]:
                print(f"    {r['score']:7.1f} [{r['op']}] {r['command'][:70]}")
        print(("  [green]门禁通过[/green]" if not problems
               else "  门禁失败: " + "; ".join(problems)))
    return 0 if not problems else 3


if __name__ == "__main__":
    raise SystemExit(main())
