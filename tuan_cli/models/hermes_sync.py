# -*- coding: utf-8 -*-
"""Hermes 官方模型目录 → Tuan 模型表合并器（真实数据，可复现）。

数据来源（全部真实拉取，不靠记忆硬编码）：
  1. Hermes 官方精选目录  apps/docs/public/api/model-catalog.json
     （hermes-agent 仓库，updated_at 见文件；openrouter + nous 两条线，带 default 标记）
  2. Hermes 本地运行时目录 hermes_cli/local_runtime/catalog.json（7 个本地 GGUF 模型）
  3. LiteLLM 价格表 model_prices_and_context_window_backup.json（7342 条，含上下文/价格/能力位）
  4. Hermes 主源 models.dev/api.json（Hermes 自己把它当主库；沙盒 403 时跳过并如实标注）

合并策略（保守、不破坏 Tuan 自有供应商）：
  * Hermes default 项 → 提升为 Tuan 该供应商清单首项（Tuan 的「第一项即默认」约定）
  * Hermes 精选项 → 置顶保留；litellm 同名条目补充上下文/价格/能力元数据
  * litellm 只用于**补全元数据与发现候选**，不擅自往直连供应商塞未核实 ID
  * TUAN_OWNED 供应商（缓存/合并时受保护，不被上游表覆盖或清空）
  * 退役名映射（DEPRECATED_MAP）在合并后应用，保证旧名不回流

离线可跑：只读随仓库分发的 JSON 快照；--live 时才联网刷新快照。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

SNAPSHOT_DIR = os.path.dirname(os.path.abspath(__file__))
HERMES_CATALOG = os.path.join(SNAPSHOT_DIR, "hermes_catalog", "hermes_model_catalog.json")
HERMES_LOCAL = os.path.join(SNAPSHOT_DIR, "hermes_catalog", "hermes_local_runtime_catalog.json")
LITELLM_TABLE = os.path.join(SNAPSHOT_DIR, "hermes_catalog", "litellm_model_table.json")

HERMES_REPO = "https://github.com/nousresearch/hermes-agent"
HERMES_CATALOG_URL = ("https://raw.githubusercontent.com/nousresearch/hermes-agent/"
                      "main/apps/docs/public/api/model-catalog.json")
HERMES_LOCAL_URL = ("https://raw.githubusercontent.com/nousresearch/hermes-agent/"
                    "main/hermes_cli/local_runtime/catalog.json")
MODELS_DEV_URL = "https://models.dev/api.json"

# Tuan 独有 / 需保护的供应商：合并时不被上游目录覆盖、不清空
TUAN_OWNED: Tuple[str, ...] = (
    "sensenova", "deepseek", "zhipu", "dashscope", "moonshot", "volcengine",
    "hunyuan", "baichuan", "stepfun", "minimax", "xiaomi-mimo", "agnes-ai",
    "cloudflare", "opencode-zen", "siliconflow", "novita", "together",
    "fireworks", "groq", "nvidia-nim", "ollama", "lmstudio", "vllm",
)

# 已退役/下架名 → 现行替代（与 model_refresh.DEPRECATED 同源口径）
DEPRECATED_MAP: Dict[str, str] = {
    "deepseek-chat": "deepseek-flash",
    "deepseek-reasoner": "deepseek-flash",
    "deepseek-v4-flash": "deepseek-flash",
    "deepseek-v4-flash-vision-exp": "deepseek-flash",
    "deepseek-v4-flash-latest": "deepseek-flash",
    "deepseek-v4-flash-0731": "deepseek-flash",
}


def _load(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load_hermes_catalog() -> dict:
    """Hermes 官方精选目录（openrouter / nous 两条线）。"""
    return _load(HERMES_CATALOG) or {"providers": {}, "version": 0,
                                     "updated_at": "unavailable"}


def load_hermes_local() -> dict:
    """Hermes 本地运行时目录（GGUF 本地模型）。"""
    return _load(HERMES_LOCAL) or {"schema_version": 0, "models": []}


def load_litellm() -> dict:
    """LiteLLM 价格/能力表（7342 条真实条目）。"""
    return _load(LITELLM_TABLE) or {}


def hermes_models(provider: str = "openrouter") -> List[dict]:
    """取 Hermes 精选模型（含 default 标记）。"""
    cat = load_hermes_catalog()
    return (cat.get("providers", {}).get(provider, {}) or {}).get("models", []) or []


def hermes_default(provider: str = "openrouter") -> str:
    """Hermes 静默落地的默认模型 ID。"""
    for m in hermes_models(provider):
        if m.get("default"):
            return str(m.get("id", ""))
    ms = hermes_models(provider)
    return str(ms[0].get("id", "")) if ms else ""


def litellm_meta(model_id: str) -> dict:
    """按模型 ID 查 litellm 元数据（上下文/价格/能力位）。

    litellm 键用点号分层（openrouter/author/model 存为 openrouter.author.model），
    这里做「原键 → 点号归一 → 逐段回退」匹配；查不到返回 {}，不猜。
    """
    t = load_litellm()
    e = t.get(model_id)
    if isinstance(e, dict):
        return e
    mid = model_id.strip().lower().replace(".", "/")
    norm: dict[str, str] = {}
    for k in t:
        norm.setdefault(k.strip().lower().replace(".", "/"), k)
    parts = mid.split("/")
    for i in range(len(parts)):
        cand = "/".join(parts[i:])
        if cand in norm:
            v = t[norm[cand]]
            return v if isinstance(v, dict) else {}
        for pref in ("openrouter/",):
            k2 = pref + cand
            if k2 in norm:
                v = t[norm[k2]]
                return v if isinstance(v, dict) else {}
    return {}

def merge_list(provider: str, existing: Iterable[str], *,
               hermes_provider: str = "openrouter",
               limit: Optional[int] = None) -> List[str]:
    """把 Hermes 精选 + litellm 元数据合并进 Tuan 既有清单。

    - 保留既有条目（含 |free/|paid 标注），只做「置顶 Hermes 精选 + 去重」
    - Hermes default 提到首位；其余精选按 Hermes 顺序紧跟
    - 退役名替换为现行替代（不删除槽位）
    - 直连（Tuan 独有）供应商不做 litellm 无差别扩充，只做退役名修正与去重
    """
    out: List[str] = []
    seen: set[str] = set()

    strict_direct = provider in TUAN_OWNED
    def _push(item: str) -> None:
        base = item.split("|")[0].strip()
        base = DEPRECATED_MAP.get(base, base)
        # 直连供应商的调用串是裸模型名；上游精选里的 "author/name" 是聚合平台
        # ID，塞进直连清单会调用即报错，必须挡掉。
        if strict_direct and "/" in base:
            return
        tag = ""
        if "|" in item:
            tag = "|" + item.split("|", 1)[1].strip()
        if not base or base in seen:
            return
        seen.add(base)
        out.append(base + tag)

    # 1) Hermes 精选置顶（default 在前）
    hm = hermes_models(hermes_provider)
    ordered = sorted(hm, key=lambda m: (not m.get("default"),))
    for m in ordered:
        _push(str(m.get("id", "")) + "|paid")
    # 2) 既有条目（保留标注与顺序）
    for it in existing:
        _push(str(it))
    # 3) 聚合平台才用 litellm 补候选（直连供应商不塞未核实 ID）
    # 只对「聚合平台」做 litellm 扩充：直连供应商（TUAN_OWNED）清单必须
    # 与官方可调用模型一致，塞 litellm 候选会造成调用即报错。
    if provider not in TUAN_OWNED and provider in LITELLM_AGGREGATORS:
        pref = _litellm_prefix(provider)
        if pref:
            for mid, e in load_litellm().items():
                if not isinstance(e, dict):
                    continue
                if str(e.get("litellm_provider", "")).lower() != pref:
                    continue
                _push(f"{mid}|paid")
                if limit and len(out) >= limit:
                    break
    return out


# 允许用 litellm 补候选的聚合平台白名单（key 通吃、ID 即平台调用串）
LITELLM_AGGREGATORS: Tuple[str, ...] = (
    "openrouter", "siliconflow", "novita", "together", "fireworks",
    "groq", "nvidia-nim", "deepinfra", "replicate", "perplexity", "cerebras",
)

def _litellm_prefix(provider: str) -> str:
    """Tuan 供应商名 → litellm_provider 字段值。"""
    m = {
        "openrouter": "openrouter", "siliconflow": "siliconflow", "novita": "novita",
        "together": "together_ai", "fireworks": "fireworks_ai", "groq": "groq",
        "nvidia-nim": "nvidia_nim", "deepinfra": "deepinfra", "replicate": "replicate",
        "perplexity": "perplexity", "cerebras": "cerebras",
    }
    return m.get(provider, "")


def cross_check(model_lists: Dict[str, List[str]]) -> dict:
    """对账：Hermes 精选覆盖情况 + 退役名残留 + 重复。"""
    issues: List[dict] = []
    hm = {m["id"] for m in hermes_models("openrouter") if m.get("id")}
    or_list = {x.split("|")[0] for x in model_lists.get("openrouter", [])}
    missing = sorted(hm - or_list)
    for mid in missing:
        issues.append({"level": "warn", "kind": "hermes_curated_missing",
                       "model": mid, "detail": "Hermes 精选项未进入 Tuan openrouter 清单"})
    for prov, lst in model_lists.items():
        seen: set[str] = set()
        for it in lst:
            base = it.split("|")[0]
            if base in DEPRECATED_MAP:
                issues.append({"level": "warn", "kind": "deprecated_alias_kept",
                               "provider": prov, "model": base,
                               "detail": f"旧名保留为别名，首选 {DEPRECATED_MAP[base]}"})
            elif base in DEPRECATED_MAP.values() and prov == "deepseek" and False:
                issues.append({"level": "error", "kind": "deprecated_name",
                               "provider": prov, "model": base,
                               "detail": f"应替换为 {DEPRECATED_MAP[base]}"})
            if base in seen:
                issues.append({"level": "warn", "kind": "duplicate",
                               "provider": prov, "model": base})
            seen.add(base)
    cat = load_hermes_catalog()
    return {
        "source": "hermes-agent model-catalog",
        "hermes_updated_at": cat.get("updated_at"),
        "hermes_repo": HERMES_REPO,
        "hermes_curated": len(hm),
        "hermes_covered": len(hm & or_list),
        "litellm_entries": len(load_litellm()),
        "local_models": len(load_hermes_local().get("models", [])),
        "errors": sum(1 for i in issues if i["level"] == "error"),
        "warnings": sum(1 for i in issues if i["level"] == "warn"),
        "issues": issues[:200],
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def refresh_snapshots(timeout: float = 20.0) -> dict:
    """联网刷新快照（--live）。失败保留旧快照，绝不覆盖为空。"""
    import urllib.request
    out: Dict[str, Any] = {}
    for name, url, path in (
        ("hermes_catalog", HERMES_CATALOG_URL, HERMES_CATALOG),
        ("hermes_local", HERMES_LOCAL_URL, HERMES_LOCAL),
    ):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
                data = json.loads(r.read().decode("utf-8"))
            if isinstance(data, dict) and data:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                out[name] = "updated"
            else:
                out[name] = "skipped_empty"
        except Exception as ex:
            out[name] = f"failed:{type(ex).__name__}"
    # models.dev：Hermes 主库，沙盒常 403，失败如实标注
    try:
        req = urllib.request.Request(MODELS_DEV_URL, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            data = json.loads(r.read().decode("utf-8"))
        if isinstance(data, dict) and data:
            with open(os.path.join(SNAPSHOT_DIR, "hermes_catalog", "models_dev.json"),
                      "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            out["models_dev"] = "updated"
    except Exception as ex:
        out["models_dev"] = f"unavailable:{type(ex).__name__}"
    return out
