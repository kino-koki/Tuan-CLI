#!/usr/bin/env python3
"""许可证姿态门禁 (v57): MITNC-1.0 单一真源 + 第三方声明不回漂。

背景: 项目换证到 ``MIT + NO CLAUDE License (MITNC-1.0)``
(``LicenseRef-MITNC-1.0``, 权威正文来自 https://github.com/the-shop/mitnc)。
自定义许可证最怕两件事: 正文被"顺手改一句"却没人发现, 以及**为了换证把
第三方 MIT/Apache 声明一起改成 MITNC**(后者会歪曲上游权利, 是法律风险)。

本门禁做四层校验 (纯 stdlib, 不 import 项目包, 不联网, 不写文件):
1. **正文完整**: LICENSE 的版权行规范化回权威模板的
   ``Copyright (c) 2026 The Shop`` 后, sha256 必须等于权威正文哈希 ——
   只存一个哈希, 不重复存全文; 删 Section 2 或改一个字都判红。
2. **元数据同源**: pyproject PEP 639 ``license`` / ``license-files``、
   sbom.spdx.json 本项目两个包的 ``licenseConcluded`` 与
   ``hasExtractedLicensingInfos`` 都指向 ``LicenseRef-MITNC-1.0``。
3. **对外声明**: 主 README 与全部语言 README 头部标 MITNC-1.0,
   主 README License 段写明 SPDX 标识与 source-available 口径。
4. **第三方不回漂**: NOTICE 的 Kimi Code MIT 声明、
   THIRD_PARTY_LICENSES 索引的 MIT/Apache 列与上游 LICENSE 文本保持原样;
   本项目 license 字段绝不允许回退成裸 "MIT"。

用法::

    python scripts/check_license_posture.py           # 可读
    python scripts/check_license_posture.py --json    # CI 断言
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LICENSE = ROOT / "LICENSE"
PYPROJECT = ROOT / "pyproject.toml"
SBOM = ROOT / "sbom.spdx.json"
NOTICE = ROOT / "NOTICE"
THIRD_INDEX = ROOT / "THIRD_PARTY_LICENSES" / "README.md"
KIMI_LICENSE = ROOT / "THIRD_PARTY_LICENSES" / "Kimi-Code-LICENSE.txt"

SPDX_ID = "LicenseRef-MITNC-1.0"
# the-shop/mitnc LICENSE (main, pushed 2026-12-19) 原样正文的 sha256。
# 当前仓库 LICENSE 的版权行会被规范化回 "Copyright (c) 2026 The Shop" 再比。
CANONICAL_SHA256 = "2090f6c6012b88de074e5c60de0a0fcd54bccae4b6250be747ebe0e90c9dfb71"
CANONICAL_COPYRIGHT = "Copyright (c) 2026 The Shop"
TEXT_ANCHORS = (
    "MIT + NO CLAUDE License (MITNC-1.0)",
    "SPDX-License-Identifier: LicenseRef-MITNC-1.0",
    "1. NOTICE AND FLOW-DOWN.",
    "2. NO CLAUDE EXCLUSION AND RESERVATION OF RIGHTS.",
    '"Excluded Party" means:',
    "(b) Excluded Uses.",
    "3. DISCLAIMER.",
)


def _text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def _locale_readmes() -> list[Path]:
    return sorted(ROOT.glob("README_*.md"))


def evaluate(root: Path | None = None) -> dict[str, Any]:
    """对给定根目录判定 (默认本仓库); 便于变异回归构造沙盒负例。"""
    r = root or ROOT
    g = lambda rel: r / rel  # noqa: E731
    lic = _text(g("LICENSE"))
    # 版权行规范化: 允许本仓库改版权人, 正文其余一字不改。
    normalized = re.sub(r"^Copyright \(c\) .*$", CANONICAL_COPYRIGHT,
                        lic, count=1, flags=re.MULTILINE)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    text_ok = digest == CANONICAL_SHA256 and all(a in lic for a in TEXT_ANCHORS)

    # pyproject: 用简单键值解析, 不依赖 tomllib (3.10 无 tomllib)
    pp = _text(g("pyproject.toml"))
    m = re.search(r'^license\s*=\s*"([^"]+)"', pp, re.MULTILINE)
    license_field = m.group(1) if m else ""
    mf = re.search(r'^license-files\s*=\s*\[([^\]]*)\]', pp, re.MULTILINE)
    license_files = mf.group(1) if mf else ""
    pp_ok = license_field == SPDX_ID and "LICENSE" in license_files

    sbom_ok = False
    sbom_pkgs: dict[str, str] = {}
    try:
        sb = json.loads(_text(g("sbom.spdx.json")))
        sbom_pkgs = {str(p.get("name")): str(p.get("licenseConcluded"))
                     for p in sb.get("packages", []) if p.get("name")}
        extracted = [e.get("licenseId") for e in
                     sb.get("hasExtractedLicensingInfos", [])]
        sbom_ok = (all(sbom_pkgs.get(n) == SPDX_ID
                       for n in ("tuan_cli", "tuan-cli"))
                   and SPDX_ID in extracted)
    except (ValueError, TypeError, AttributeError):
        pass

    main_readme = _text(g("README.md"))
    locales = _locale_readmes() if r == ROOT else sorted(r.glob("README_*.md"))
    locale_head_ok = all("MITNC-1.0" in _text(p).splitlines()[6] or
                         "MITNC-1.0" in "\n".join(_text(p).splitlines()[:12])
                         for p in locales)
    main_ok = ("MITNC-1.0" in "\n".join(main_readme.splitlines()[:12])
               and SPDX_ID in main_readme
               and "Source-available, not OSI open source" in main_readme)

    # 第三方声明: 换证绝不能改上游许可事实
    notice = _text(g("NOTICE"))
    third_idx = _text(g("THIRD_PARTY_LICENSES/README.md"))
    kimi = _text(g("THIRD_PARTY_LICENSES/Kimi-Code-LICENSE.txt"))
    # 精确词边界 + 数量下限: "License:  MITNC-1.0" 不能算作 "License:  MIT",
    # 也不能靠 NOTICE 里另几处 MIT 掩盖第一处被误改成 MITNC。
    mit_decls = len(re.findall(r"License:\s+MIT\b", notice))
    third_ok = (mit_decls >= 6 and "License:  MITNC" not in notice
                and "| MIT |" in third_idx
                and "Apache License 2.0" in third_idx
                and "MIT License" in kimi[:200])

    checks = {
        "license_text_canonical": text_ok,
        "pyproject_pep639": pp_ok,
        "sbom_license_concluded": sbom_ok,
        "main_readme_statement": main_ok,
        "locale_readme_headers": locale_head_ok,
        "third_party_declarations_intact": third_ok,
        "no_plain_mit_project_license": license_field != "MIT",
    }
    violations = [f"门禁项未通过: {k}" for k, v in checks.items() if not v]
    return {
        "ok": not violations,
        "spdx": SPDX_ID,
        "canonical_sha256": CANONICAL_SHA256,
        "license_sha256_normalized": digest,
        "license_bytes": len(lic.encode("utf-8")),
        "license_field": license_field,
        "license_files": license_files,
        "sbom_project_packages": {k: sbom_pkgs.get(k)
                                  for k in ("tuan_cli", "tuan-cli")},
        "locale_readmes": len(locales),
        "checks": checks,
        "violations": violations,
        "note": ("MITNC-1.0 is source-available, not OSI open source; "
                 "third-party MIT/Apache material keeps its own licenses"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ap.add_argument("--root", default=None, help="检查指定根目录 (变异回归用)")
    args = ap.parse_args(argv)
    r = evaluate(Path(args.root) if args.root else None)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"license posture gate: [{'OK' if r['ok'] else 'FAIL'}] "
              f"spdx={r['spdx']} canonical={r['checks']['license_text_canonical']} "
              f"pyproject={r['checks']['pyproject_pep639']} "
              f"sbom={r['checks']['sbom_license_concluded']} "
              f"locales={r['locale_readmes']} "
              f"third_party={r['checks']['third_party_declarations_intact']}")
        for v in r["violations"]:
            print("[FAIL] " + v)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
