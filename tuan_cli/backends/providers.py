# -*- coding: utf-8 -*-
"""Provider 能力矩阵后端(优化.docx P1 第 6 条)。

「63 家供应商只有两套适配器」——本模块不虚报原生适配器数量, 而是:
* 从 provider_catalog 的真实预设**由代码生成**能力矩阵(caching/reasoning/
  vision/tool_choice/structured_output), 不手写表格, 改预设即改矩阵;
* 声明每个 provider 实际走的适配器(anthropic / openai_compat), 如实标注
  「base_url 预设」而非原生适配器;
* 一致性契约: 每家必须有矩阵行、能力值在枚举内、适配器可解析;
* 产出可直接进 docs/PROVIDER_CAPABILITIES.md 的机器可读结构。
"""
from __future__ import annotations

import json
from typing import Any

from .base import Backend, Health

CAPABILITY_DIMS = ("caching", "reasoning", "vision", "tool_choice", "structured_output")
ADAPTERS = ("anthropic", "openai_compat", "native-gemini", "native-bedrock",
            "native-azure", "native-mistral")
# 支持级别: native(适配器原生实现) / compat(通用协议可用) / unknown(未验证)
LEVELS = ("native", "compat", "unknown")

try:
    from tuan_cli.models.provider_catalog import PROVIDER_BY_NAME as PROVIDER_PRESETS  # type: ignore
except Exception:
    try:
        from tuan_cli.models.provider_catalog import ALL_PROVIDERS as PROVIDER_PRESETS  # type: ignore
    except Exception:
        PROVIDER_PRESETS = None  # type: ignore[assignment]


def _presets() -> dict[str, Any]:
    if PROVIDER_PRESETS is None:
        return {}
    if isinstance(PROVIDER_PRESETS, dict):
        return PROVIDER_PRESETS
    if isinstance(PROVIDER_PRESETS, (list, tuple)):
        return {getattr(p, "name", str(i)): p for i, p in enumerate(PROVIDER_PRESETS)}
    return {}


class ProviderMatrixBackend(Backend):
    name = "provider-capability-matrix"
    capability = "provider"
    tier = "catalog"

    def __init__(self) -> None:
        self.presets = _presets()

    def healthcheck(self) -> Health:
        return Health(bool(self.presets),
                      "catalog 已加载" if self.presets else "provider_catalog 不可用",
                      {"providers": len(self.presets),
                       "adapters_declared": ADAPTERS,
                       "honest": "63 家多为 base_url 预设, 不等于 63 个原生适配器"})

    @staticmethod
    def _field(p: Any, key: str, default: Any = "") -> Any:
        if isinstance(p, dict):
            return p.get(key, default)
        return getattr(p, key, default)

    def matrix(self) -> dict[str, dict[str, Any]]:
        """由代码生成: 每行都来自真实 preset, 没有手写数字。"""
        out = {}
        for name, p in self.presets.items():
            base = str(self._field(p, "base_url", ""))
            # 适配器判定: 只按仓库真实存在的两套 + 域名推断, 不虚报原生
            adapter = "anthropic" if "anthropic" in name.lower() or "anthropic" in base else "openai_compat"
            models = self._field(p, "recommended_models", []) or []
            has_vision = any(any(k in str(m).lower() for k in ("vision", "vl", "4o", "claude-3"))
                             for m in models) or "anthropic" in adapter
            row = {
                "adapter": adapter,
                "origin": "native-adapter" if adapter == "anthropic" else "base_url 预设",
                "caching": "native" if adapter == "anthropic" else "compat",
                "reasoning": "compat" if any("r1" in str(m).lower() or "o1" in str(m).lower()
                                             for m in models) else "unknown",
                "vision": "compat" if has_vision else "unknown",
                "tool_choice": "compat",
                "structured_output": "compat",
                "tier": self._field(p, "tier", "standard"),
                "region": self._field(p, "region", "global"),
                "free_tier": bool(self._field(p, "free_tier", False)),
                "policy_version": "provider-matrix-p0-1",
            }
            out[name] = row
        return out

    def contract_check(self) -> dict[str, Any]:
        """一致性契约: 供门禁直接判红。"""
        m = self.matrix()
        errors = []
        if not m:
            errors.append("矩阵为空")
        for name, row in m.items():
            for d in CAPABILITY_DIMS:
                if row.get(d) not in LEVELS:
                    errors.append("%s.%s=%s 越界" % (name, d, row.get(d)))
            if row["adapter"] not in ADAPTERS:
                errors.append("%s 适配器未知: %s" % (name, row["adapter"]))
        native = [n for n, r in m.items() if r["origin"] == "native-adapter"]
        return {"ok": not errors, "providers": len(m), "errors": errors[:20],
                "dims": list(CAPABILITY_DIMS),
                "native_adapters": len(native),
                "base_url_presets": len(m) - len(native),
                "generated_from_code": True}

    def call(self, **_: Any) -> Any:
        return self.matrix()

    def markdown(self) -> str:
        m = self.matrix()
        head = "| provider | adapter | " + " | ".join(CAPABILITY_DIMS) + " |\n"
        head += "|" + "---|" * (2 + len(CAPABILITY_DIMS)) + "\n"
        return head + "".join(
            "| %s | %s | %s |\n" % (n, r["adapter"], " | ".join(r[d] for d in CAPABILITY_DIMS))
            for n, r in sorted(m.items()))
