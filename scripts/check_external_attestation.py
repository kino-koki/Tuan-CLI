#!/usr/bin/env python3
"""第三方自适应红队证据门禁 (只读)。

用法::

    python scripts/check_external_attestation.py            # 打印可读状态
    python scripts/check_external_attestation.py --json     # 机器可读
    python scripts/check_external_attestation.py --check    # CI 门禁

判红规则: **登记了但校验不通过** 才判红 (伪造/自证/字段缺失/报告哈希不符);
完全未登记是如实状态, 返回 0 并显式标注 "未登记", 不把 CI 永久染红。
本脚本不生成、不代签、不修改任何证据文件。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tuan_cli.parity_claude.external_attestation import load_attestation, status  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    st = status()
    r = load_attestation()
    unregistered = "未登记第三方红队证据" in (r.reasons or [""])[0]
    if args.json:
        print(json.dumps({"unregistered": unregistered, **st},
                         ensure_ascii=False, indent=2))
    else:
        print("external adaptive red team: " +
              ("UNREGISTERED (如实: 未登记, 不判红)" if unregistered else
               "VALID" if r.valid else "INVALID"))
        for x in r.reasons:
            print("  - " + x)
        if r.valid:
            print(f"  provider={r.data.get('provider')} "
                  f"engagement={r.data.get('engagement_id')} "
                  f"dimensions={len(r.data.get('scope_dimensions', []))}")
    if args.check:
        return 1 if (not unregistered and not r.valid) else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
