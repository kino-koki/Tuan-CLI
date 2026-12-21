"""六边形判据：六个面都无短板、都有超越点、且彼此均衡。

**「什么时候算真正的六边形」写死在代码里**::

    fully_hexagonal = (
        gaps_zero                       # 没有任何一面留缺口
        and all_probes_ok               # 六面运行时探针全绿
        and every_face_has_ahead        # 每面至少一个比上游更强的真实现
        and min_face_modules            # 每面至少 5 个可核验模块
        and ahead_spread                # 超越点不堆在某一面 (1..3 每面)
        and balanced                    # 六面得分极差 <= 0.15
        and upstream_coverage           # 三上游锚点齐全且各面都有覆盖
        and evidence_paths_ok          # 证据路径逐个真实存在
    )

分数含义（雷达图六条边）::

    face_score = 0.6 * 非 gap 模块占比
               + 0.2 * (该面有 ahead)
               + 0.2 * (该面探针通过)

不靠改状态定义凑数：每个 ahead 必须指向真实实现 + 运行时探针；
``adapted`` 的边界逐条登记在 ``adapted_boundaries`` 里显式呈现。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from . import catalog, probes, upstream

log = __import__("logging").getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MIN_MODULES_PER_FACE = 5
MAX_AHEAD_PER_FACE = 3
MAX_SPREAD = 0.15
MIN_MODULES_PER_UPSTREAM = 4


def face_rows(probe_results: Dict[str, probes.ProbeResult] | None = None
              ) -> List[Dict[str, Any]]:
    pr = probe_results if probe_results is not None else probes.probe_all()
    rows: List[Dict[str, Any]] = []
    for key, label, origin in catalog.FACES:
        mods = tuple(m for m in catalog.MODULES if m.face == key)
        total = len(mods)
        counts = {s: sum(1 for m in mods if m.status == s)
                  for s in catalog.STATUSES}
        non_gap = total - counts[catalog.STATUS_GAP]
        has_ahead = counts[catalog.STATUS_AHEAD] > 0
        probe_ok = bool(pr.get(key) and pr[key].ok)
        score = round(0.6 * (non_gap / total if total else 0)
                      + 0.2 * (1 if has_ahead else 0)
                      + 0.2 * (1 if probe_ok else 0), 4)
        rows.append({
            "face": key, "label": label, "origin": origin,
            "total": total, "counts": counts, "non_gap": non_gap,
            "has_ahead": has_ahead, "probe_ok": probe_ok, "score": score,
            "adapted": counts[catalog.STATUS_ADAPTED],
            "modules": [m.name for m in mods],
        })
    return rows


def summary() -> Dict[str, Any]:
    pr = probes.probe_all()
    rows = face_rows(pr)
    gaps = sum(1 for m in catalog.MODULES if m.status == catalog.STATUS_GAP)
    probes_ok = all(r.ok for r in pr.values())
    every_ahead = all(r["has_ahead"] for r in rows)
    min_mods = all(r["total"] >= MIN_MODULES_PER_FACE for r in rows)
    ahead_counts = [r["counts"][catalog.STATUS_AHEAD] for r in rows]
    spread = (min(ahead_counts) >= 1 and max(ahead_counts) <= MAX_AHEAD_PER_FACE)
    scores = [r["score"] for r in rows]
    balanced = (max(scores) - min(scores)) <= MAX_SPREAD
    up_counts = {u.key: sum(1 for m in catalog.MODULES
                            if u.key in str(m.upstream).split("+"))
                 for u in upstream.UPSTREAMS}
    coverage = (len(upstream.UPSTREAMS) == 3
                and all(v >= MIN_MODULES_PER_UPSTREAM for v in up_counts.values()))
    path_problems = catalog.validate_paths(REPO_ROOT)
    registry_problems = probes.validate_registry()

    criteria = {
        "gaps_zero": gaps == 0,
        "all_probes_ok": probes_ok,
        "every_face_has_ahead": every_ahead,
        "min_face_modules": min_mods,
        "ahead_spread": spread,
        "balanced": balanced,
        "upstream_coverage": coverage,
        "evidence_paths_ok": not path_problems and not registry_problems,
    }
    return {
        "anchors": upstream.anchors(),
        "faces": rows,
        "by_status": {s: sum(1 for m in catalog.MODULES if m.status == s)
                      for s in catalog.STATUSES},
        "total_modules": len(catalog.MODULES),
        "face_count": len(catalog.FACE_KEYS),
        "ahead_per_face": dict(zip(catalog.FACE_KEYS, ahead_counts)),
        "upstream_module_counts": up_counts,
        "score_spread": round(max(scores) - min(scores), 4),
        "adapted_boundaries": [dict(x) for x in catalog.adapted_boundaries()],
        "probes": {k: v.to_dict() for k, v in pr.items()},
        "criteria": criteria,
        "fully_hexagonal": all(criteria.values()),
        "problems": path_problems + registry_problems,
    }


def validate() -> List[str]:
    """返回问题描述列表；空列表 = 六边形矩阵与接线自洽。"""
    s = summary()
    out: List[str] = list(s["problems"])
    if sum(s["by_status"].values()) != s["total_modules"]:
        out.append("状态计数之和 != 模块总数")
    if sum(r["total"] for r in s["faces"]) != s["total_modules"]:
        out.append("六面模块数之和 != 模块总数")
    if len(s["faces"]) != s["face_count"]:
        out.append("面数不等于六")
    for r in s["faces"]:
        if r["counts"][catalog.STATUS_GAP]:
            out.append(f"{r['face']} 面仍有 gap")
        if not r["has_ahead"]:
            out.append(f"{r['face']} 面没有 ahead 真实现")
        if not r["probe_ok"]:
            out.append(f"{r['face']} 面运行时探针未通过")
    if len(probes.PROBES) != len(catalog.FACE_KEYS):
        out.append("探针数不等于面数")
    return out


def report() -> Dict[str, Any]:
    """给 CLI / CI 的完整可核验报告。"""
    s = summary()
    s["validate"] = validate()
    return s


__all__ = ["face_rows", "summary", "validate", "report",
           "MIN_MODULES_PER_FACE", "MAX_SPREAD"]
