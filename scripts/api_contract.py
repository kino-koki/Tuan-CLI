#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API 冻结契约门禁 (CI / 本地 / doctor 共用的命令行入口)。

    python scripts/api_contract.py --check      # 只读门禁; 破坏性改动 exit 3
    python scripts/api_contract.py --update     # 显式推进基线 + 重生成端点文档
    python scripts/api_contract.py --json       # 打印现场契约 (CI 消费)
    python scripts/api_contract.py --report     # 打印兼容性体检报告
    python scripts/api_contract.py --diff        # 人类可读差异 (PR review 用)
    python scripts/api_contract.py --deprecations   # 列出弃用登记
    python scripts/api_contract.py --deprecate web_api "POST /api/old" \
        --since 0.5.5 --remove-in 0.6.0 --reason "..." --changelog "CHANGELOG.md [0.6.0]"

判定口径 (与 docs/API_FREEZE.md 一致):
    * 新增端点/导出/键/方法 -> 允许 (只增不改), 在输出里列出;
    * 删除或改签名 -> breaking, --check 直接红;
    * docs/API_FREEZE.md 声明冻结但实现没导出 -> 也红 (声明与实现漂移);
    * docs/API_ENDPOINTS.md 与快照不一致 -> 也红 (文档漂移)。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.api_contract import (  # noqa: E402
    _flat,
    BASELINE,
    ENDPOINTS_DOC,
    DEPRECATIONS,
    PACKAGE_EXPORTS_FROZEN,
    SAFETY_REDLINE_FROZEN,
    check_endpoints_doc,
    collect_contract,
    compare_contract,
    deprecation_window_satisfied,
    load_baseline,
    load_deprecations,
    save_deprecations,
    version_tuple,
    render_endpoints_doc,
    save_baseline,
)


def declaration_drift(contract: dict[str, Any]) -> list[str]:
    """核对 docs/API_FREEZE.md 的自然语言声明与真实实现是否一致。

    历史问题: 冻结声明第 1 节写了 Kernel/Plugin/plugin/... 五个符号,
    但 ``tuan_cli/__init__.py`` 的 ``__all__`` 只有三个 —— 文档说冻结了,
    代码根本没导出。冻结前必须把这类「纸面契约」全部对齐。
    """
    problems: list[str] = []
    exports = set(contract["faces"]["package_exports"])
    for name in PACKAGE_EXPORTS_FROZEN:
        if name not in exports:
            problems.append(
                f"docs/API_FREEZE.md 声明冻结导出 `{name}`, 但 tuan_cli.__all__ "
                f"没有它 (声明与实现漂移)")
    redline = {sig.split("(", 1)[0]
               for sig in contract["faces"]["safety_redline"]}
    for name in SAFETY_REDLINE_FROZEN:
        if name not in redline:
            problems.append(
                f"docs/API_FREEZE.md 声明冻结判定函数 `{name}`, 但实现里没有")
    freeze_doc = ROOT / "docs" / "API_FREEZE.md"
    if freeze_doc.is_file():
        text = freeze_doc.read_text(encoding="utf-8")
        for marker in ("包级导出", "安全引擎判定函数", "Web API", "契约快照"):
            if marker not in text:
                problems.append(f"docs/API_FREEZE.md 缺少章节标记: {marker}")
    else:
        problems.append("docs/API_FREEZE.md 缺失")
    return problems


def cmd_update() -> int:
    contract = collect_contract(ROOT)
    path = save_baseline(contract, ROOT)
    doc = ROOT / ENDPOINTS_DOC
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(render_endpoints_doc(contract), encoding="utf-8")
    flat = {k: len(v) for k, v in contract["faces"].items()
            if isinstance(v, list)}
    flat["cli_surface"] = (len(contract["faces"]["cli_surface"]["slash_commands"]),
                           len(contract["faces"]["cli_surface"]["subcommands"]))
    print(f"基线已更新: {path.relative_to(ROOT)}")
    print(f"端点文档: {ENDPOINTS_DOC}")
    for k, v in sorted(flat.items()):
        print(f"  {k:20s} {v}")
    drift = declaration_drift(contract)
    if drift:
        print("\n⚠️  声明漂移 (基线已写, 但 --check 仍会红):")
        for p in drift:
            print("  -", p)
        return 3
    return 0


def cmd_deprecate(face: str, item: str, since: str, remove_in: str,
                  reason: str, changelog: str) -> int:
    """登记一条弃用: 这是删除冻结条目前的唯一合法入口。"""
    contract = collect_contract(ROOT)
    from tuan_cli.api_contract import _flat  # noqa: PLC0415 - 内部摊平复用
    faces = _flat(contract["faces"])
    if face not in faces:
        print(f"未知契约面 {face!r}; 可选: {', '.join(sorted(faces))}")
        return 3
    if item not in faces[face]:
        print(f"契约面 {face} 里没有 {item!r} —— 只能登记**现存**条目的弃用")
        return 3
    since = since or contract["server_version"]
    if not reason or not changelog:
        print("--reason 与 --changelog 必填 (没有公告的弃用不算数)")
        return 3
    try:
        s, r, cur = (version_tuple(since), version_tuple(remove_in),
                     version_tuple(contract["server_version"]))
    except ValueError as exc:
        print(f"版本号非法: {exc}")
        return 3
    if not (s < cur < r or (s == cur and r > cur)):
        print(f"since({since}) 必须 <= 当前版本 {contract['server_version']} "
              f"< remove_in({remove_in})")
        return 3
    if (r[0], r[1]) <= (s[0], s[1]):
        print("remove_in 必须至少跨一个小版本 (如 0.5.x -> 0.6.0)")
        return 3
    data = load_deprecations(ROOT)
    for e in data.get("entries", []):
        if e.get("face") == face and e.get("item") == item:
            print(f"已登记过: {face} / {item} (since={e.get('since')})")
            return 3
    data.setdefault("schema_version", 1)
    data.setdefault("entries", []).append({
        "face": face, "item": item, "since": since, "remove_in": remove_in,
        "reason": reason, "changelog": changelog,
    })
    path = save_deprecations(data, ROOT)
    print(f"已登记弃用 -> {path.relative_to(ROOT)}")
    print(f"  {face}: {item}")
    print(f"  since={since} → remove_in={remove_in} (至少跨一个小版本)")
    print("  下一步: 在代码里发 DeprecationWarning + CHANGELOG 公告;")
    print(f"  到 {remove_in} 之后删除该条目并跑 --update 才不会让门禁变红。")
    return 0


def cmd_deprecations() -> int:
    data = load_deprecations(ROOT)
    entries = data.get("entries", [])
    contract = collect_contract(ROOT)
    ver = contract["server_version"]
    print(f"弃用登记: {DEPRECATIONS} | 当前版本 {ver} | {len(entries)} 条")
    for e in entries:
        ok = deprecation_window_satisfied(e, ver)
        print(f"  {'[可移除]' if ok else '[窗口未满]'} {e.get('face')}: "
              f"{e.get('item')}  since={e.get('since')} "
              f"remove_in={e.get('remove_in')}")
        print(f"      reason: {e.get('reason')}")
        print(f"      changelog: {e.get('changelog')}")
    return 0


def cmd_diff() -> int:
    """打印基线 vs 现场的人类可读差异表, 供 PR review 直接粘贴。

    与 ``--check`` 同源, 但只做诊断 (始终 exit 0): 破坏性改动由 --check
    判红, 这里负责让人一眼看清「多了什么、少了什么、哪些是按窗口移除」。
    """
    try:
        current = collect_contract(ROOT)
        baseline = load_baseline(ROOT)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"无法生成差异报告: {exc}")
        return 0
    report = compare_contract(
        current, baseline, deprecations=load_deprecations(ROOT),
        current_version=current["server_version"])
    cur, base = _flat(current["faces"]), _flat(baseline["faces"])
    lines = [
        "# API 契约差异 (基线 vs 现场)",
        "",
        f"- 版本: {baseline.get('server_version')} → {current['server_version']}"
        f" | API v{current['api_version']} | schema v{current['schema_version']}",
        f"- 契约面: {len(baseline['faces'])} → {len(current['faces'])}"
        f" | 条目: {sum(len(v) for v in base.values())} → "
        f"{sum(len(v) for v in cur.values())}",
        f"- 判定: {'兼容 (只增不改)' if report['ok'] else '**存在破坏性改动**'}",
        "",
        "| 契约面 | 基线 | 现场 | 新增 | 删除 | 按窗口移除 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    permitted: dict[str, set[str]] = {}
    for face, item in report.get("deprecated_pairs", []):
        permitted.setdefault(face, set()).add(item)
    for name in sorted(set(base) | set(cur)):
        b, c = set(base.get(name, [])), set(cur.get(name, []))
        added, removed = c - b, b - c
        allowed = removed & permitted.get(name, set())
        unpermitted = removed - allowed
        flag = " ⚠️" if unpermitted else ""
        lines.append(f"| `{name}` | {len(b)} | {len(c)} | {len(added)} | "
                     f"{len(removed)}{flag} | {len(allowed)} |")
    lines += ["", "## 新增", ""]
    lines += [f"- {x}" for x in report["additions"]] or ["- （无）"]
    lines += ["", "## 删除 / 改签名 (破坏性, 除非已走弃用窗口)", ""]
    lines += [f"- {x}" for x in report["breaking"]] or ["- （无）"]
    if report["deprecated_removals"]:
        lines += ["", "## 按弃用窗口移除", ""]
        lines += [f"- {x}" for x in report["deprecated_removals"]]
    print("\n".join(lines))
    return 0


def cmd_check(as_json: bool = False) -> int:
    try:
        current = collect_contract(ROOT)
        baseline = load_baseline(ROOT)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        msg = f"契约收集/读取失败: {exc}"
        print(json.dumps({"ok": False, "breaking": [msg]},
                         ensure_ascii=False) if as_json else msg)
        return 3
    report = compare_contract(
        current, baseline,
        deprecations=load_deprecations(ROOT),
        current_version=current["server_version"])
    report["doc_drift"] = check_endpoints_doc(current, ROOT)
    report["declaration_drift"] = declaration_drift(current)
    report["ok"] = (report["ok"] and not report["doc_drift"]
                    and not report["declaration_drift"])
    if as_json:
        print(json.dumps({k: report[k] for k in
                          ("ok", "breaking", "additions", "doc_drift",
                           "declaration_drift", "unchanged")},
                         ensure_ascii=False, indent=2))
    else:
        print("API 冻结契约门禁")
        print(f"  基线: {BASELINE} | schema v{baseline['schema_version']} "
              f"| API v{current['api_version']}")
        print(f"  未变条目: {report['unchanged']} | 新增: {len(report['additions'])}"
              f" | 按弃用窗口移除: {len(report['deprecated_removals'])}"
              f" | 弃用登记: {len(load_deprecations(ROOT).get('entries', []))} 条")
        if report["additions"]:
            for a in report["additions"][:12]:
                print("    +", a)
            if len(report["additions"]) > 12:
                print(f"    ... 另有 {len(report['additions']) - 12} 条")
        for label, key in (("破坏性改动", "breaking"),
                           ("文档漂移", "doc_drift"),
                           ("声明漂移", "declaration_drift")):
            if report[key]:
                print(f"  {label}:")
                for p in report[key]:
                    print("    -", p)
        print("  " + ("[green]契约门禁通过[/green]" if report["ok"]
                      else "契约门禁失败 (删除/改签名需走 deprecation window)"))
    return 0 if report["ok"] else 3


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="只读门禁 (默认)")
    g.add_argument("--update", action="store_true", help="显式推进基线")
    g.add_argument("--json", action="store_true", help="打印现场契约 JSON")
    g.add_argument("--report", action="store_true", help="打印兼容性体检报告")
    g.add_argument("--deprecations", action="store_true", help="列出弃用登记")
    g.add_argument("--diff", action="store_true", help="打印人类可读差异 (PR review)")
    g.add_argument("--deprecate", nargs=2, metavar=("FACE", "ITEM"),
                   help="登记弃用 (删除冻结条目前的唯一合法入口)")
    ap.add_argument("--as-json", action="store_true", help="--check 输出 JSON")
    ap.add_argument("--since", default="", help="弃用起始版本 (默认当前版本)")
    ap.add_argument("--remove-in", default="", help="允许移除的最早版本")
    ap.add_argument("--reason", default="", help="弃用原因 (必填)")
    ap.add_argument("--changelog", default="", help="CHANGELOG 公告锚点 (必填)")
    args = ap.parse_args(argv)
    if args.update:
        return cmd_update()
    if args.deprecate:
        return cmd_deprecate(args.deprecate[0], args.deprecate[1], args.since,
                             args.remove_in, args.reason, args.changelog)
    if args.deprecations:
        return cmd_deprecations()
    if args.diff:
        return cmd_diff()
    if args.json:
        print(json.dumps(collect_contract(ROOT), ensure_ascii=False, indent=2))
        return 0
    if args.report:
        from tuan_cli.api_contract import compatibility_report
        print(json.dumps(compatibility_report(ROOT), ensure_ascii=False, indent=2))
        return 0
    return cmd_check(as_json=args.as_json)


if __name__ == "__main__":
    raise SystemExit(main())
