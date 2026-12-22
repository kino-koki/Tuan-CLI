#!/usr/bin/env python3
"""对外姿态声明门禁: 出厂默认值与 README/CHANGELOG/CI 注释不允许各说一套。

背景: 项目曾踩过「文档说已接入、门禁没入库」的双向误导; 本轮翻
``deny_network_by_default`` 出厂默认后, 云端对外快照 (README / CHANGELOG /
ci.yml 注释) 仍可能停在旧口径。代码真值改了而对外声明没改, 或反过来,
都属于"拿名字冒充能力"的同族问题。本门禁把**真值从单一源读出**, 逐项
校验对外声明, 让双向漂移在 CI 与 ``day1_verify`` 里直接变红。

真值源 (不硬编码):
  ``tuan_cli._policy_defaults.DEFAULT_DENY_NETWORK_BY_DEFAULT``
  ``tuan_cli._policy_defaults.LEGACY_NETWORK_ALLOW_KEY``

校验项:
 1. 主 README 网络默认段: 措辞与真值方向一致, 且写出键名/字面量/迁移开关;
 2. 十语种 README: 每个都有统一锚点 + 真值字面量 (机器可检, 不做自然语言匹配);
 3. CHANGELOG: 不再有日历驱动版本政策 (+0.1 / +0.0.1 等旧口径);
 4. ci.yml: 不再有 "单次增幅不得超过 +0.0.001" 旧注释, 且 final 版已落地
    或处于可应用的补丁等效态 (不允许 ci.yml 回退成旧版且补丁失配);
 5. VERSION_POLICY / check_version_policy: 仍写明"递增幅度不设上限";
 6. /undo 对外口径 vs 后悔药真值: 窗口数从 ``core/regret.py`` 的 AST 读出,
    shell 钩子从 ``child_guard.py`` 实检, 两份 README 不得残留
    "shell 副作用不可撤 / 只留 200 条" 旧口径, 且须写明外部不可逆边界。

脚本纯 stdlib, 用 AST / 文本读真值, 不 import 任何项目包 (不拉起 config/core,
不破坏冷启动)。用法::

    python scripts/check_public_posture.py            # 只读门禁
    python scripts/check_public_posture.py --json     # 机器可读
    python scripts/check_public_posture.py --doc      # 生成 docs/public-posture.md
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
MAIN_README = ROOT / "README.md"
CHANGELOG = ROOT / "CHANGELOG.md"
CI = ROOT / ".github/workflows/ci.yml"
VERSION_POLICY = ROOT / "VERSION_POLICY.md"
VERSION_GATE = ROOT / "scripts/check_version_policy.py"
POLICY_DEFAULTS = ROOT / "tuan_cli/_policy_defaults.py"

ANCHOR = "<!-- public-posture:network-default -->"
LOCALE_READMES = (
    "README.md", "README_zh-CN.md", "README_zh-GAT.md", "README_ja.md",
    "README_ko.md", "README_es.md", "README_pt-BR.md", "README_fr.md",
    "README_de.md", "README_ru.md",
)
# 日历驱动旧政策的特征串 (P1-4 已从 CHANGELOG 删除)。
CALENDAR_POLICY_MARKERS = ("+0.1", "+0.0.1", "一月一大更新", "每周一小更新")
OLD_CI_MARKER = "0.0.001"

# /undo 对外口径 (主英 + 中, 逐字命中即机器可检, 不做自然语言匹配)
UNDO_ANCHOR = "<!-- public-posture:undo-scope -->"
UNDO_READMES = ("README.md", "README_zh-CN.md")
REGRET_ENGINE = ROOT / "tuan_cli" / "core" / "regret.py"
CHILD_GUARD = ROOT / "tuan_cli" / "child_guard.py"
OLD_UNDO_MARKERS = ("200 records", "200 条", "cannot be `/undo`-ed",
                    "不可 `/undo`", "not byte-snapshotted", "不做字节快照",
                    "best-effort snapshot ledger", "快照账本（best-effort）")
UNDO_BOUNDARY_MARKERS = ("EXTERNALLY_IRREVERSIBLE",)


def undo_truth() -> dict[str, Any]:
    """从源码读后悔药真值, 不 import 项目包、不破坏冷启动轻路径。"""
    import ast
    window = None
    try:
        tree = ast.parse(_text(REGRET_ENGINE))
        for node in ast.walk(tree):
            if not (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == "__init__"):
                continue
            args, defs = node.args.args, node.args.defaults
            for a, d in zip(args[len(args) - len(defs):], defs):
                if a.arg == "max_records" and isinstance(d, ast.Constant) \
                        and isinstance(d.value, int):
                    window = d.value
    except (SyntaxError, ValueError):
        pass
    guard = _text(CHILD_GUARD)
    hooked = all(s in guard for s in (
        "_patched_popen_init", "subprocess.Popen.__init__",
        "_regret_before", "_regret_after"))
    return {"window": window, "shell_hook": hooked}


def policy_truth() -> dict[str, Any]:
    """从单一真源读常量 (不 import 整个包, 避免拉起 config/core)。"""
    spec = importlib.util.spec_from_file_location("_tuan_policy_truth", POLICY_DEFAULTS)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return {
        "deny_by_default": bool(m.DEFAULT_DENY_NETWORK_BY_DEFAULT),
        "legacy_key": str(m.LEGACY_NETWORK_ALLOW_KEY),
    }


def _text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def check() -> dict[str, Any]:
    truth = policy_truth()
    deny = truth["deny_by_default"]
    key = truth["legacy_key"]
    literal = "true" if deny else "false"
    direction = "denied by default" if deny else "allowed by default"
    vs: list[str] = []
    items: dict[str, bool] = {}

    # 1) 主 README 网络默认段
    r = _text(MAIN_README)
    want = ("Network default, stated plainly" in r and direction in r and
            f"deny_network_by_default={literal}" in r and
            f"sandbox.resource.{key}=true" in r)
    items["main_readme"] = want
    if not want:
        vs.append(f"README.md 网络默认段与真值不符 (期望 {direction} / "
                  f"deny_network_by_default={literal} / sandbox.resource.{key}=true)")
    # 反向措辞不能同时出现 (防"两边都写"糊弄)
    opposite = "allowed by default" if deny else "denied by default"
    if opposite in r:
        items["main_readme"] = False
        vs.append(f"README.md 仍含反向措辞 '{opposite}'")

    # 2) 十语种锚点 + 真值字面量
    missing: list[str] = []
    for name in LOCALE_READMES:
        t = _text(ROOT / name)
        block = t.split(ANCHOR, 1)[1][:600] if ANCHOR in t else ""
        ok = (ANCHOR in t and "deny_network_by_default=" + literal in block)
        if not ok:
            missing.append(name)
    items["locale_readmes"] = not missing
    if missing:
        vs.append("缺锚点或真值字面量: " + ", ".join(missing))

    # 3) CHANGELOG 旧日历政策
    c = _text(CHANGELOG)
    hits = [m for m in CALENDAR_POLICY_MARKERS if m in c[:2000]]
    items["changelog_semver"] = not hits
    if hits:
        vs.append("CHANGELOG 顶部残留日历驱动版本政策: " + ", ".join(hits))

    # 4) CI 权威版旧增幅注释 (v55 曾受 PAT 缺 workflow scope 限制, final 版
    #    以补丁形式待应用; v59 已落地, 两种状态都由 ci_posture_gate 判定)
    #    判定绑定到**传入的被检查文本**, 沙盒负例不会被「读自己仓库干净版」放跑。
    from _ci_pending import effective_ci_text
    ci, ci_source = effective_ci_text()
    import ci_posture_gate
    gate_ok = ci_posture_gate.equivalent_ok(_text(CI))
    items["ci_comment"] = (OLD_CI_MARKER not in ci and "stale" not in ci_source
                           and gate_ok)
    # v59 起 final 版已由带 workflow scope 的凭据落地; 若仓库处于"补丁待应用"
    # 等效态 (workflow scope 边界), 只要 ci_posture_gate 判定补丁方案有效、
    # 权威文本来源不是 stale, 就不把 CI 长期染红 —— 但绝不放宽到"回退也绿"。
    items["ci_final_applied"] = (not ci_posture_gate.check()["remote_apply_required"]
                                 or (gate_ok and "stale" not in ci_source))
    if not items["ci_final_applied"]:
        vs.append("ci.yml 回退且补丁方案失配 (final 未落地/不可应用), 需带 workflow scope 重新推送")
    if OLD_CI_MARKER in ci or "stale" in ci_source or not gate_ok:
        vs.append(f"CI 权威版残留旧口径 '{OLD_CI_MARKER}' / final 失配 "
                  f"({ci_source}) / 补丁等效门禁未通过 (gate_ok={gate_ok})")

    # 5) 版本政策仍为 SemVer 不设数值上限
    vp, vg = _text(VERSION_POLICY), _text(VERSION_GATE)
    semver = ("不设" in vp or "SemVer" in vp) and (
        "不设" in vg or "Semantic Versioning" in vg or "SemVer" in vg)
    items["semver_policy"] = bool(semver)
    if not semver:
        vs.append("VERSION_POLICY.md / check_version_policy.py 未再声明 SemVer 不设上限")

    # 6) /undo 对外口径 vs 后悔药真值 (双向漂移)
    ut = undo_truth()
    items["undo_window_truth"] = isinstance(ut["window"], int) and ut["window"] > 0
    if not items["undo_window_truth"]:
        vs.append("core/regret.py 读不出 RegretPill 的 max_records 真值")
    items["undo_shell_hook"] = ut["shell_hook"] is True
    if not items["undo_shell_hook"]:
        vs.append("child_guard.py 的 Popen 级后悔药钩子缺失 (shell 面不可撤)")
    bad_undo: list[str] = []
    for name in UNDO_READMES:
        t = _text(MAIN_README if name == "README.md" else ROOT / name)
        block = t.split(UNDO_ANCHOR, 1)[1][:1400] if UNDO_ANCHOR in t else ""
        stale = [m for m in OLD_UNDO_MARKERS if m in t]
        ok = (UNDO_ANCHOR in t and not stale
              and isinstance(ut["window"], int)
              and str(ut["window"]) in block
              and all(m in block for m in UNDO_BOUNDARY_MARKERS)
              and ("--pill-undo" in block or "tuan rewind" in block))
        if not ok:
            bad_undo.append(name + (" (旧口径: %s)" % ", ".join(stale) if stale else ""))
    items["undo_readmes"] = not bad_undo
    if bad_undo:
        vs.append("/undo 对外声明与后悔药真值漂移: " + ", ".join(bad_undo))

    return {
        "ok": all(items.values()),
        "truth": truth,
        "undo_truth": ut,
        "items": items,
        "locale_count": len(LOCALE_READMES),
        "ci_source": ci_source,
        "ci_patch_pending": ci_posture_gate.check()["remote_apply_required"],
        "ci_patch_gate_ok": gate_ok,
        "violations": vs,
    }


def doc_text(r: dict[str, Any]) -> str:
    t = r["truth"]
    lines = [
        "# 对外姿态声明门禁", "",
        "> 由 `python scripts/check_public_posture.py --doc` 生成, 请勿手改。",
        "> 真值来自 `tuan_cli/_policy_defaults.py`, 不硬编码。", "",
        f"- 出厂默认: `deny_network_by_default={str(t['deny_by_default']).lower()}`",
        f"- 迁移开关: `sandbox.resource.{t['legacy_key']}=true` (一次性, 带弃用警告)",
        f"- 覆盖 README 语种: {r['locale_count']} (统一锚点 `{ANCHOR}`)",
        f"- 后悔药窗口: `{r['undo_truth']['window']}` 条 / Popen 级 shell 钩子: "
        f"{'已接线' if r['undo_truth']['shell_hook'] else '缺失'} "
        f"(锚点 `{UNDO_ANCHOR}`)", "",
        "## 校验项", "",
    ]
    for k, ok in r["items"].items():
        lines.append(f"- {'✅' if ok else '❌'} `{k}`")
    lines += ["", "## 当前违规", ""]
    lines += ["- " + v for v in r["violations"]] or ["- 无"]
    if r.get("ci_patch_pending"):
        lines += ["", "> 注: `ci_comment` 为补丁等效态 —— 远端 ci.yml 仍待带 "
                  "workflow scope 应用 `scripts/fixes/ci-gates-final.patch` "
                  f"(当前权威文本: {r['ci_source']})。", ""]
    lines += ["", "对应指南: P0-3 (默认拒绝) / P1-4 (版本政策) / P1-5 (十语种口径)。", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="对外姿态声明门禁")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ap.add_argument("--doc", action="store_true", help="生成 docs/public-posture.md")
    a = ap.parse_args()
    r = check()
    if a.doc:
        p = ROOT / "docs" / "public-posture.md"
        p.write_text(doc_text(r), encoding="utf-8")
        print(f"已生成 -> {p}")
        return 0
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        it = r["items"]
        print(f"public posture gate: deny_by_default={r['truth']['deny_by_default']} | "
              f"main_readme={'OK' if it['main_readme'] else 'FAIL'} | "
              f"locale_readmes={'OK' if it['locale_readmes'] else 'FAIL'} "
              f"({r['locale_count']} 语种) | "
              f"changelog={'OK' if it['changelog_semver'] else 'FAIL'} | "
              f"ci={'OK' if it['ci_comment'] else 'FAIL'} ({r['ci_source']}) | "
              f"semver={'OK' if it['semver_policy'] else 'FAIL'} | "
              f"undo={'OK' if it['undo_readmes'] else 'FAIL'}")
        for v in r["violations"]:
            print("[FAIL] " + v)
        if r.get("ci_patch_pending"):
            print("[FAIL] ci.yml 回退成旧版: 需应用 scripts/fixes/ci-gates-final.patch "
                  "并带 workflow scope 推送; 落地口径已由 ci_posture_gate 校验")
        if r["ok"]:
            print("[OK] 出厂默认与对外声明一致 (双向漂移门禁通过)")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
