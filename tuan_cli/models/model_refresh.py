# -*- coding: utf-8 -*-
"""模型清单对账：区分「新增 / 下架 / 退役改名」，可离线核对 + 联网拉取。

与 official_sync 的分工:
- official_sync: 只管「拉官方 /v1/models 并合并进 local_catalog」(增量为王, 不删)。
- 本模块(model_refresh): 负责**对账与口径**——把「本地/精选清单」与「实时清单」
  逐供应商比对, 产出 added / removed / retained / retired_hits 四态, 并对
  **已下架(退役)模型名**给出「替代模型」提示(如 deepseek-chat → deepseek-flash)。

诚实边界:
- 沙盒无外网时 `reconcile()` 用本地精选清单对照 RETIRED_MODELS 做**静态对账**
  (能查出"你清单里还挂着已退役名"), 不伪造"实时最新";
- `live=False` 源码来源标为 curated; 只有真正拉到 /v1/models 才标 live 并给 added。
- 版本号以各供应商官方为准; 精选清单可能领先/滞后于公开稳定版, 对账只报差异不擅改。

"多次确认": `cross_check()` 对同一清单连做多项一致性校验(退役名残留 / 重复项 /
格式规范 / 默认项有效性), 产出 issues 列表, 供 `tuan models reconcile --strict`
在 CI 里把关——这就是"确认多次"的可复现落地, 而非口头保证。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import model_lists

# 已退役/下架模型名 → {replacement, since, note}。来源: 各厂官方发布记录(联网核实)。
RETIRED_MODELS: dict[str, dict[str, str]] = {
    "deepseek-chat": {"replacement": "deepseek-flash", "since": "2026-07-24",
                      "note": "DeepSeek 旧名停用, 临时路由到 V4.1-Flash, 请用 deepseek-flash"},
    "deepseek-reasoner": {"replacement": "deepseek-flash", "since": "2026-07-24",
                          "note": "DeepSeek 旧名停用, 请用 deepseek-flash(带 thinking)"},
    "deepseek-v4-flash": {"replacement": "deepseek-flash", "since": "2026-09-10",
                          "note": "路由到 DeepSeek-V4.1-Flash, 请用 deepseek-flash"},
    "deepseek-v4-flash-vision-exp": {"replacement": "deepseek-flash", "since": "2026-09-10",
                                     "note": "实验版退役, 能力并入 deepseek-flash"},
}

# 扩展的官方 OpenAI 兼容 /models 端点(公开可列, 无需 Key 或支持匿名列)。
# 需 Key 的端点(deepseek/openai/anthropic 等)不列此处, 由带 Key 的 sync 走官方 SDK。
PUBLIC_MODEL_ENDPOINTS: dict[str, dict[str, str]] = {
    "openrouter": {"url": "https://openrouter.ai/api/v1/models", "parse": "data[].id"},
    "siliconflow": {"url": "https://api.siliconflow.cn/v1/models", "parse": "data[].id"},
    "modelscope": {"url": "https://api-inference.modelscope.cn/v1/models", "parse": "data[].id"},
    "tokenhub": {"url": "https://tokenhub.example/v1/models", "parse": "data[].id"},
    "liquid": {"url": "https://api.liquid.ai/v1/models", "parse": "models[].id"},
    "sakana": {"url": "https://api.sakana.ai/v1/models", "parse": "data[].id"},
}


def _strip_label(m: str) -> str:
    return m.split("|")[0] if isinstance(m, str) else m


def curated_lists() -> Dict[str, List[str]]:
    """返回精选清单(去掉 |free/|paid 标注的模型 ID 映射)。"""
    out: dict[str, list[str]] = {}
    for prov, lst in (model_lists.MODEL_LISTS or {}).items():
        out[prov] = [_strip_label(m) for m in lst if isinstance(m, str)]
    return out


def check_retired(providers: Optional[List[str]] = None) -> dict[str, list[dict]]:
    """扫描精选清单, 找出仍在用的**已退役**模型名(静态对账, 无需联网)。"""
    lists = curated_lists()
    scope = providers or list(lists.keys())
    hits: dict[str, list[dict]] = {}
    for prov in scope:
        for mid in lists.get(prov, []):
            if mid in RETIRED_MODELS:
                hits.setdefault(prov, []).append(
                    {"model": mid, **RETIRED_MODELS[mid]})
    return hits


def reconcile(live: Optional[Dict[str, List[str]]] = None,
              *, providers: Optional[List[str]] = None) -> dict[str, Any]:
    """对账: live(实时拉取的 {prov:[id]}) 与精选清单比对。

    live=None 时做**离线静态对账**: 只报 retired_hits 与 curated 计数, 不伪造 added/removed。
    传 live 时: added=实时有/精选无; removed=精选有/实时无(并标注是否属已知退役);
    retained=两者都有。
    """
    curated = curated_lists()
    scope = providers or sorted(set(curated) | set(live or {}))
    per: dict[str, dict[str, Any]] = {}
    for prov in scope:
        cur = set(curated.get(prov, []))
        liv = set((live or {}).get(prov, []))
        retired_hits = [{"model": m, **RETIRED_MODELS[m]}
                        for m in sorted(cur) if m in RETIRED_MODELS]
        # v69: entry 的值混合 int / list / str, 旧注解 dict[str, dict[str, Any]]
        # 与真实形状不符, 造成 8 项 dict-item/assignment 幻影报错。
        entry: dict[str, Any] = {
            "curated_count": len(cur),
            "retired_hits": retired_hits,
            "source": "live" if (live and prov in live) else "curated",
        }
        if live and prov in live:
            added = sorted(liv - cur)
            removed = sorted(cur - liv)
            entry["live_count"] = len(liv)
            entry["added"] = added
            entry["removed"] = [
                {"model": m, "known_retired": m in RETIRED_MODELS,
                 **({k: v for k, v in RETIRED_MODELS[m].items()}
                    if m in RETIRED_MODELS else {})}
                for m in removed]
            entry["retained"] = sorted(cur & liv)
        per[prov] = entry
    summary = {
        "providers": len(scope),
        "live_providers": sum(1 for p in scope if per[p].get("source") == "live"),
        "retired_total": sum(len(per[p].get("retired_hits", [])) for p in scope),
        "mode": "live+curated" if live else "offline-static",
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    return {"summary": summary, "providers": per,
            "retired_catalog": RETIRED_MODELS,
            "endpoints": PUBLIC_MODEL_ENDPOINTS}


# ----------------------------------------------------------------------
# "多次确认": 对同一清单连做多项一致性校验, 产出 issues, 可进 CI 把关。
# ----------------------------------------------------------------------
def cross_check(providers: Optional[List[str]] = None) -> dict[str, Any]:
    """对精选清单做多项一致性校验(纯离线, 可复现)。

    检查项:
    1. retired_residue: 清单里仍挂着已退役名 (error)
    2. duplicate: 同供应商内去标注后重复 (warn)
    3. malformed: 空名/非字符串/含空白 (warn)
    4. default_valid: 每家第一项(推荐默认)非空且非已退役 (warn)

    返回 {"ok": bool, "issues": [...], "checked_providers": n, "ts": ...}。
    ok=False 仅当存在 error 级 issue(retired_residue); warn 不阻断。
    """
    raw = model_lists.MODEL_LISTS or {}
    scope = providers or list(raw.keys())
    issues: list[dict] = []
    for prov in scope:
        lst = raw.get(prov, [])
        seen: dict[str, int] = {}
        for idx, m in enumerate(lst):
            if not isinstance(m, str) or not m.strip():
                issues.append({"level": "warn", "type": "malformed",
                               "provider": prov, "index": idx, "value": m})
                continue
            base = _strip_label(m)
            if base in RETIRED_MODELS:
                issues.append({"level": "error", "type": "retired_residue",
                               "provider": prov, "model": base,
                               "replacement": RETIRED_MODELS[base].get("replacement")})
            seen[base] = seen.get(base, 0) + 1
            if " " in base.strip():
                issues.append({"level": "warn", "type": "malformed",
                               "provider": prov, "model": base,
                               "note": "模型 ID 含空白, 可能是误录"})
        for base, cnt in seen.items():
            if cnt > 1:
                issues.append({"level": "warn", "type": "duplicate",
                               "provider": prov, "model": base, "count": cnt})
        # 默认项(第一项)有效性
        if lst:
            first = _strip_label(lst[0]) if isinstance(lst[0], str) else ""
            if not first:
                issues.append({"level": "warn", "type": "default_valid",
                               "provider": prov, "note": "推荐默认(首项)为空"})
            elif first in RETIRED_MODELS:
                issues.append({"level": "error", "type": "default_retired",
                               "provider": prov, "model": first,
                               "replacement": RETIRED_MODELS[first].get("replacement")})
    errors = [i for i in issues if i.get("level") == "error"]
    return {"ok": len(errors) == 0, "issues": issues,
            "error_count": len(errors),
            "warn_count": len([i for i in issues if i.get("level") == "warn"]),
            "checked_providers": len(scope),
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def render_report(rec: dict[str, Any]) -> str:
    """把对账结果渲染成可读 Markdown(可直接进 docs/)。"""
    s = rec.get("summary", {})
    lines = ["# 模型清单对账报告", "",
             f"- 模式: {s.get('mode')}",
             f"- 供应商数: {s.get('providers')} (live {s.get('live_providers')})",
             f"- 退役名残留: {s.get('retired_total')}",
             f"- 生成时间: {s.get('ts')}", ""]
    for prov, e in (rec.get("providers") or {}).items():
        lines.append(f"## {prov}  (curated {e.get('curated_count')}"
                     f"{'/ live ' + str(e.get('live_count')) if e.get('live_count') else ''})")
        for h in e.get("retired_hits", []):
            lines.append(f"  - [退役残留] {h.get('model')} → {h.get('replacement')}")
        for a in e.get("added", []) or []:
            lines.append(f"  - [新增] {a}")
        for r in e.get("removed", []) or []:
            tag = "已知退役" if r.get("known_retired") else "实时已无"
            lines.append(f"  - [移除/{tag}] {r.get('model')}")
        if not (e.get("retired_hits") or e.get("added") or e.get("removed")):
            lines.append("  - (无差异)")
        lines.append("")
    return "\n".join(lines)


def to_json(rec: dict[str, Any]) -> str:
    return json.dumps(rec, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    import sys
    if "--strict" in sys.argv:
        r = cross_check()
        print(to_json(r))
        sys.exit(0 if r["ok"] else 1)
    print(to_json(reconcile()))
