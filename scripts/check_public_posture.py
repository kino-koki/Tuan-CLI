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
 4. ci.yml: 不再有 "单次增幅不得超过 +0.0.001" 旧注释;
 5. VERSION_POLICY / check_version_policy: 仍写明"递增幅度不设上限"。

脚本纯 stdlib, 只 import 零依赖的 ``_policy_defaults`` (不拉起 config/core,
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

    # 4) ci.yml 旧增幅注释
    ci = _text(CI)
    items["ci_comment"] = OLD_CI_MARKER not in ci
    if OLD_CI_MARKER in ci:
        vs.append(f"ci.yml 残留旧口径 '{OLD_CI_MARKER}'")

    # 5) 版本政策仍为 SemVer 不设数值上限
    vp, vg = _text(VERSION_POLICY), _text(VERSION_GATE)
    semver = ("不设" in vp or "SemVer" in vp) and (
        "不设" in vg or "Semantic Versioning" in vg or "SemVer" in vg)
    items["semver_policy"] = bool(semver)
    if not semver:
        vs.append("VERSION_POLICY.md / check_version_policy.py 未再声明 SemVer 不设上限")

    return {
        "ok": all(items.values()),
        "truth": truth,
        "items": items,
        "locale_count": len(LOCALE_READMES),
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
        f"- 覆盖 README 语种: {r['locale_count']} (统一锚点 `{ANCHOR}`)", "",
        "## 校验项", "",
    ]
    for k, ok in r["items"].items():
        lines.append(f"- {'✅' if ok else '❌'} `{k}`")
    lines += ["", "## 当前违规", ""]
    lines += ["- " + v for v in r["violations"]] or ["- 无"]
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
              f"ci={'OK' if it['ci_comment'] else 'FAIL'} | "
              f"semver={'OK' if it['semver_policy'] else 'FAIL'}")
        for v in r["violations"]:
            print("[FAIL] " + v)
        if r["ok"]:
            print("[OK] 出厂默认与对外声明一致 (双向漂移门禁通过)")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
