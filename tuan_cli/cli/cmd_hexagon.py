"""``tuan hexagon`` —— 三上游融合后的六边形能力态势（可核验，不靠口号）。

    tuan hexagon                 六面雷达 + 判据摘要
    tuan hexagon --json          完整结构化报告 (CI / 文档生成)
    tuan hexagon --probes        展开六面运行时探针明细

上游锚点、六面 30 模块与 8 项硬判据见 ``tuan_cli/parity_hexagon/`` 与
``docs/parity/HEXAGON_PARITY.md``。
"""
from __future__ import annotations

import json
from typing import Any


def cmd_hexagon(args: Any) -> int:
    from ..parity_hexagon import matrix

    report = matrix.report()
    wants_json = bool(getattr(args, "json", False))
    show_probes = bool(getattr(args, "probes", False))

    if wants_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 1 if report["validate"] else 0

    a = report["anchors"]
    print("[hexagon] Hermes / OpenCode / Codex 最新版融合态势")
    for u in a["upstreams"]:
        print(f"  锚点      : {u['name']} {u['version']} ({u['released']}, "
              f"{u['license']}, {len(u['highlights'])} 条要点)")
    print(f"  规模      : {report['face_count']} 个面 · "
          f"{report['total_modules']} 个模块 · {a['highlight_count']} 条上游要点 "
          f"(核实于 {a['verified_at']})")
    st = report["by_status"]
    print(f"  模块状态  : ahead {st['ahead']} · aligned {st['aligned']} · "
          f"adapted {st['adapted']} · gap {st['gap']}")

    print("\n  六面雷达:")
    for r in report["faces"]:
        c = r["counts"]
        bar = "█" * int(round(r["score"] * 10))
        print(f"    {r['label']:<8s} {r['score']:.2f} {bar:<10s} "
              f"ahead {c['ahead']} / aligned {c['aligned']} / "
              f"adapted {c['adapted']} · "
              f"探针 {'OK' if r['probe_ok'] else 'FAIL'}")
    print(f"  均衡度    : 得分极差 {report['score_spread']:.4f} · "
          f"每面 ahead {report['ahead_per_face']}")

    c = report["criteria"]
    print("  六边形判据: " + " · ".join(
        f"{k}={'✓' if v else '✗'}" for k, v in c.items()))
    missing = [k for k, v in c.items() if not v]
    print(f"  完全六边形: {'是' if report['fully_hexagonal'] else '否'} "
          f"(如实：未满足判据 {', '.join(missing) or '无'})")

    if show_probes:
        print("\n  六面运行时探针:")
        for face, r in report["probes"].items():
            mark = "OK" if r["ok"] else "UNVERIFIED"
            print(f"    [{mark:10s}] {face:22s} {r['detail']}")
            for chk in r["checks"]:
                print(f"        - {chk}")

    if report["adapted_boundaries"]:
        print(f"\n  等价融合边界 ({len(report['adapted_boundaries'])} 项, 不算短板):")
        for b in report["adapted_boundaries"]:
            note = " ".join(str(b["note"]).split())
            print(f"    - {b['module']}: {note[:120]}"
                  f"{'…' if len(note) > 120 else ''}")

    if report["validate"]:
        for p in report["validate"]:
            print(f"  !! 自检失败: {p}")
    else:
        print("  自检      : OK (证据路径 / 六面探针 / 八项判据 / 上游锚点)")
    print("\n  归属: NOTICE · docs/parity/HEXAGON_PARITY.md · "
          "tuan_cli/parity_hexagon/")
    return 1 if report["validate"] else 0


from .parser import _register_command  # noqa: E402

_register_command("cmd_hexagon", ".cmd_hexagon")
