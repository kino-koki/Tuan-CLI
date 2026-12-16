#!/usr/bin/env python3
"""六边形融合矩阵门禁 (只读)。

用法::

    python scripts/check_hexagon.py           # 可读态势
    python scripts/check_hexagon.py --json    # 机器可读
    python scripts/check_hexagon.py --check  # CI 门禁

判红规则: ``matrix.validate()`` 非空，或 8 项硬判据任一为假。
门禁不修改任何状态、不联网、不生成上游证据。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.parity_hexagon import matrix  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    r = matrix.report()
    failed = [k for k, v in r["criteria"].items() if not v]
    ok = r["fully_hexagonal"] and not r["validate"]
    if args.json:
        print(json.dumps({"ok": ok, "failed_criteria": failed,
                          "validate": r["validate"],
                          "fully_hexagonal": r["fully_hexagonal"],
                          "faces": [{"face": x["face"], "score": x["score"]}
                                    for x in r["faces"]],
                          "anchors": [u["version"] for u in r["anchors"]["upstreams"]]},
                         ensure_ascii=False, indent=2))
    else:
        print("hexagon: " + ("OK (真正的六边形)" if ok else "FAIL"))
        print(f"  upstreams : {', '.join(u['version'] for u in r['anchors']['upstreams'])}")
        print(f"  modules   : {r['total_modules']} / faces {r['face_count']} / "
              f"score_spread {r['score_spread']:.4f}")
        for x in r["faces"]:
            print(f"  {x['face']:<22} score={x['score']:.2f} "
                  f"ahead={x['counts']['ahead']} "
                  f"probe={'OK' if x['probe_ok'] else 'FAIL'}")
        if failed:
            print("  未满足判据: " + ", ".join(failed))
        for p in r["validate"]:
            print("  - " + p)
    if args.check:
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
