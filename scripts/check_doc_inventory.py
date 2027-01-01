#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全仓文档清单 + 索引零漂移门禁。

与 ``check_doc_alignment.py``（数字断言）分工: 本脚本管**文档存在性**——
找出全仓库每一份叙述性文档，保证

  1. ``docs/`` 下每份 ``.md`` 都被 ``docs/README.md`` 索引引用（零遗漏）；
  2. 索引里的相对链接都指向真实文件（零失效）；
  3. 十语种 README 与根级对外文档都在索引或入口清单里；
  4. 生成物 ``docs/DOC_INVENTORY.md`` 与现场逐行一致（零漂移）。

生成/校验::

    python scripts/check_doc_inventory.py --emit    # 重生成清单
    python scripts/check_doc_inventory.py --check   # CI 门禁 (默认)
    python scripts/check_doc_inventory.py --json    # 机器可读

清单本身由 ``--emit`` 生成, 禁止手改; 索引 ``docs/README.md`` 是人工维护的
唯一入口, 由 ``--check`` 判红逼着它跟上新增文档。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
INDEX = DOCS / "README.md"
INVENTORY = DOCS / "DOC_INVENTORY.md"
LOCALE_READMES = (
    "README.md", "README_zh-CN.md", "README_zh-GAT.md", "README_ja.md",
    "README_ko.md", "README_es.md", "README_pt-BR.md", "README_fr.md",
    "README_de.md", "README_ru.md",
)
ROOT_ENTRY_DOCS = (
    "ARCHITECTURE.md", "ARCHITECTURE_EN.md", "CHANGELOG.md",
    "CODE_OF_CONDUCT.md", "CONTRIBUTING.md", "PROVENANCE.md",
    "SECURITY.md", "SECURITY_EN.md", "TODO-2026-12-08.md", "TUAN.md",
    "VERSION_FAQ.md", "VERSION_POLICY.md",
    "NAMING_POLICY.md", "ENGINEERING_RECORD.md",
)
# 不算叙述性文档的目录/后缀（缓存、构建产物、包元数据、资源数据）
SKIP_PARTS = frozenset({
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "node_modules", ".venv", "tuan_cli.egg-info", "site-packages",
})
# 由脚本生成的文档：清单里标注，但仍参与索引覆盖校验
GENERATED = {
    "docs/DOC_ALIGNMENT.md": "scripts/check_doc_alignment.py --emit",
    "docs/public-posture.md": "scripts/check_public_posture.py --doc",
    "docs/shell_true_whitelist.md": "scripts/check_shell_true.py --doc",
    "docs/subprocess_guard.md": "scripts/check_subprocess_guard.py --doc",
    "docs/capability_wiring.md": "scripts/check_capability_wiring.py --emit",
    "docs/DOC_INVENTORY.md": "scripts/check_doc_inventory.py --emit",
    "docs/wallclock-assertion-inventory.md": "scripts/wallclock_inventory.py --emit",
}
SUFFIXES = (".md", ".mdx", ".txt", ".rst")


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def scan() -> list[str]:
    out: list[str] = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in SUFFIXES:
            continue
        rel = _rel(p)
        parts = set(rel.split("/"))
        if parts & SKIP_PARTS:
            continue
        # 技能/资源数据文件不是叙述文档（历史盘点同一口径）
        if rel.startswith("tuan_cli/resources/"):
            continue
        out.append(rel)
    return sorted(out)


def expected_files() -> list[str]:
    """现场文档 + 清单自身（即使尚未落盘，也算应有条目，避免首次 emit 自指漂移）。"""
    files = set(scan())
    files.add("docs/DOC_INVENTORY.md")
    return sorted(files)


def group(rel: str) -> str:
    if rel.startswith("docs/parity/"):
        return "对标矩阵"
    if rel.startswith("docs/archive/"):
        return "历史归档"
    if rel.startswith("docs/preview/"):
        return "Web 工作台预览"
    if rel.startswith("docs/slogans/"):
        return "标语 / 运行时事件"
    if rel.startswith("docs/"):
        return "docs/ 说明"
    if rel.startswith("wiki/"):
        return "wiki 概念百科"
    if rel.startswith("tuan_cli/"):
        return "包内说明"
    if rel.startswith(".github/") or rel.startswith("scripts/"):
        return "治理 / 脚本"
    if rel in LOCALE_READMES:
        return "对外入口（十语种 README）"
    if rel.startswith("THIRD_PARTY_LICENSES/") or rel.startswith("bench/") \
            or rel.startswith("examples/") or rel.startswith("ide/"):
        return "许可 / 基准 / 示例 / IDE"
    return "根级入口"


def index_targets(text: str) -> set[str]:
    """索引里所有 Markdown 相对链接的目标（相对 docs/ 解析）。"""
    out: set[str] = set()
    for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
        t = target.split("#", 1)[0].strip()
        if not t or "://" in t or t.startswith("mailto:"):
            continue
        # 链接相对 docs/README.md 所在目录
        out.add((DOCS / t).resolve().relative_to(ROOT.resolve()).as_posix())
    # 注: 只认 Markdown 链接, 不把正文里反引号提到的文件名当链接目标
    # (`` `.baseline_failures.txt` `` 这类是历史叙述, 不是索引项)。
    return out


def validate() -> dict:
    files = expected_files()
    idx = INDEX.read_text(encoding="utf-8") if INDEX.exists() else ""
    targets = index_targets(idx)
    docs_md = sorted(f for f in files if f.startswith("docs/") and f.endswith(".md"))
    missing = [f for f in docs_md if f != "docs/README.md" and f not in targets]
    broken = sorted(t for t in targets if not (ROOT / t).exists())
    missing_locale = [f for f in LOCALE_READMES if (ROOT / f).exists()
                      and f not in idx and f"docs/{f}" not in targets]
    missing_root = [f for f in ROOT_ENTRY_DOCS if (ROOT / f).exists()
                    and f not in idx and f"../{f}" not in idx]
    drift: list[str] = []
    if INVENTORY.exists():
        body = INVENTORY.read_text(encoding="utf-8")
        for f in files:
            if f"`{f}`" not in body:
                drift.append(f)
    else:
        drift = ["清单不存在 (需 --emit)"]
    return {
        "ok": not (missing or broken or missing_locale or missing_root or drift),
        "total_docs": len(files),
        "by_group": {k: len(v) for k, v in _by_group(files).items()},
        "docs_md": len(docs_md),
        "index_links": len(targets),
        "index_missing": missing,
        "index_broken": broken,
        "locale_missing": missing_locale,
        "root_entry_missing": missing_root,
        "inventory_drift": drift,
        "generated": {k: v for k, v in GENERATED.items() if (ROOT / k).exists()},
    }


def _by_group(files: list[str]) -> dict[str, list[str]]:
    d: dict[str, list[str]] = defaultdict(list)
    for f in files:
        d[group(f)].append(f)
    return dict(sorted(d.items()))


def emit() -> str:
    files = expected_files()
    v = validate()
    lines = [
        "# 全仓文档清单", "",
        "> 由 `python scripts/check_doc_inventory.py --emit` 生成, 请勿手改。",
        "> 门禁 `scripts/check_doc_inventory.py --check` 校验清单与现场一致、",
        "> `docs/README.md` 索引对 `docs/` 下每份 `.md` 零遗漏、零失效链接。",
        "",
        f"现场共 **{len(files)}** 份叙述性文档（`tuan_cli/resources/` 技能数据、"
        "缓存与包元数据按历史盘点口径不计入）。", "",
        "| 分区 | 份数 |", "|---|---:|",
    ]
    for k, vs in _by_group(files).items():
        lines.append(f"| {k} | {len(vs)} |")
    lines += ["", "## 生成物（随门禁更新，勿手改）", "",
              "| 文档 | 生成器 |", "|---|---|"]
    for f, g in sorted(GENERATED.items()):
        if (ROOT / f).exists():
            lines.append(f"| `{f}` | `{g}` |")
    lines += ["", "## 逐份清单", ""]
    for k, vs in _by_group(files).items():
        lines += [f"### {k}（{len(vs)}）", ""]
        for f in vs:
            tag = " · 生成物" if f in GENERATED else ""
            first = ""
            try:
                for line in (ROOT / f).read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.strip():
                        first = line.strip().lstrip("# ").strip()[:84]
                        break
            except OSError:
                pass
            lines.append(f"- `{f}`{tag}" + (f" — {first}" if first and not first.startswith("```") else ""))
        lines.append("")
    lines += ["## 零漂移自检", "",
              f"- 索引相对链接：{v['index_links']} 个，失效 {len(v['index_broken'])} 个",
              f"- `docs/` 下 `.md`：{v['docs_md']} 份，未索引 {len(v['index_missing'])} 份",
              f"- 十语种 README 入口遗漏：{len(v['locale_missing'])} 份",
              f"- 根级对外文档遗漏：{len(v['root_entry_missing'])} 份",
              ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--emit", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    v = validate()
    if a.emit:
        INVENTORY.write_text(emit(), encoding="utf-8")
        print(f"inventory -> {INVENTORY.relative_to(ROOT)}: {v['total_docs']} 份文档")
        return 0
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=2))
        return 0 if v["ok"] else 1
    print(f"文档清单: {v['total_docs']} 份 · docs/ md {v['docs_md']} 份 · "
          f"索引链接 {v['index_links']} 个")
    for key, label in (("index_missing", "索引遗漏"), ("index_broken", "失效链接"),
                       ("locale_missing", "语种入口遗漏"),
                       ("root_entry_missing", "根级入口遗漏"),
                       ("inventory_drift", "清单漂移")):
        for x in v[key]:
            print(f"  {label}: {x}")
    if v["ok"]:
        print("OK: 全仓文档零漂移 (索引零遗漏 / 链接零失效 / 清单一致)")
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
